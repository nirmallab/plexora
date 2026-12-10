"""Plexora's own agent harness, end to end against a stand-in gateway.

The model is the scripted Oracle from `test_gating_session.py`, answering the
packets the harness sends it; the gateway is `FakeGateway`, which streams the
real wire format and emulates a prompt cache. What is pinned: a session is
gated with no external agent; one structured call per packet; rolling
workers; a byte-stable prefix the cache actually reads; credit refusals pause
rather than fail, and a paused session resumes; the user's own pause parks
the run instead of ending it; invalid answers get one repair
turn; the dev route and the run quote are used as asked.
"""

import json
import threading
import time

import pytest
from spatialagents.orchestrator import Blackboard, Scheduler, TaskGraph
from spatialagents.wire import Usage, text_block, with_breakpoints

from plexora.agent import AgentSession, invoke, registry
from plexora.ai import tasks
from plexora.ai.harness import cache_plan, prefix, schema
from plexora.ai.harness.decision import GatingOptions, GatingRun, run_many
from plexora.ai.harness.gateway import GatewayClient, GatewayError, TokenSource
from plexora.ai.harness.trace import TraceStore
from tests.ai_harness_fixtures import FakeGateway, _tokens, after_first_per_schema, answer_schemas
from tests.autogate_fixtures import make_gating_project
from tests.test_gating_session import Oracle

MARKERS = ("CD3", "CD8", "CD20")
#: Hard enough that the session goes past the T1 strips (t2/t3/t4 packets).
HARD = ("CD3", "CD8", "CD20", "CD4", "FOXP3")


def client(gateway, **kw):
    return GatewayClient(gateway.url, tokens=TokenSource("BIOCAI1.test"), sleep=lambda s: None, **kw)


def oracle_brain(info):
    oracle = Oracle(info)

    def brain(packet, body):
        return oracle.answer(packet)
    return brain


# -- pieces that need no licence ------------------------------------------------------


def test_the_prefix_is_byte_stable_and_carries_nothing_volatile():
    first, second = prefix.gating_prefix(), prefix.gating_prefix()
    assert first == second
    assert cache_plan.fingerprint(first) == cache_plan.fingerprint(second)
    text = json.dumps(first)
    assert "session" not in prefix.IDENTITY.lower() or "gs_" not in text
    assert str(time.gmtime().tm_year) not in prefix.IDENTITY
    # Exactly one explicit breakpoint, on the last block.
    marks = [i for i, block in enumerate(first) if "cache_control" in block]
    assert marks == [len(first) - 1]
    assert cache_plan.expected_tokens(first) > 1024     # long enough to be cacheable at all


def test_every_answer_kind_has_a_provider_ready_schema():
    from plexora.plugins.gating.server.autogate import answers

    for kind in answers.BY_KIND:
        s = schema.for_kind(kind)
        assert s is not None, kind
        dumped = json.dumps(s)
        for banned in ('"$ref"', '"minimum"', '"maximum"', '"maxLength"', '"title"'):
            assert banned not in dumped, (kind, banned)

        def closed(node):
            if isinstance(node, dict):
                if node.get("type") == "object" or "properties" in node:
                    assert node.get("additionalProperties") is False, kind
                for v in node.values():
                    closed(v)
            elif isinstance(node, list):
                for v in node:
                    closed(v)
        closed(s)


@pytest.mark.parametrize("workflow", ["gating", "qc"])
def test_every_required_field_is_a_property_the_model_can_send(workflow):
    # A field named like a schema keyword (t2_confirm's `plausibility.pattern`)
    # was once dropped from `properties` but left `required`: no answer could pass.
    def walk(node, kind):
        if isinstance(node, dict):
            if isinstance(node.get("properties"), dict):
                missing = set(node.get("required") or ()) - set(node["properties"])
                assert not missing, (workflow, kind, missing)
            for v in node.values():
                walk(v, kind)
        elif isinstance(node, list):
            for v in node:
                walk(v, kind)

    # Everything that can be sent: each kind's, each form's, each task's.
    for label, sent in schema.sendable():
        if label.startswith(f"{workflow}:"):
            walk(sent, label)
    pattern = schema.for_kind("t2_confirm")["properties"]["pattern"]
    assert "membrane" in pattern["enum"]


def test_the_cache_monitor_calls_a_warm_call_that_misses_the_prefix_a_miss():
    monitor = cache_plan.CacheMonitor()
    assert monitor.observe("fp", 5000, Usage(cache_write_5m=5200, input_uncached=10), warm=False) == "cold"
    assert monitor.observe("fp", 5000, Usage(cache_read=5100, cache_write_5m=300), warm=True) == "hit"
    assert monitor.observe("fp", 5000, Usage(cache_write_5m=5400), warm=True) == "miss"
    # A new worker on a prefix another worker already wrote must read it.
    assert monitor.observe("fp", 5000, Usage(cache_read=5000), warm=False) == "hit"
    assert monitor.counts == {"cold": 1, "hit": 2, "miss": 1, "uncached": 0}


def test_the_cache_monitor_grades_against_the_size_the_provider_reports_not_the_estimate():
    # The characters estimate overstates a dense prefix, and an OpenAI-style cache
    # reads in 128-token blocks: 4608 of an estimated 6239 is the whole prefix.
    monitor = cache_plan.CacheMonitor()
    assert monitor.observe("fp", 6239, Usage(input_uncached=6400), warm=False) == "cold"
    assert monitor.observe("fp", 6239, Usage(cache_read=4608, input_uncached=1800), warm=True) == "hit"
    assert monitor.observe("fp", 6239, Usage(cache_read=4608, input_uncached=2100), warm=True) == "hit"
    # Once a size is known, losing most of it is a miss again.
    assert monitor.observe("fp", 6239, Usage(cache_read=1024, input_uncached=5600), warm=True) == "miss"
    assert monitor.observe("fp", 6239, Usage(input_uncached=6700), warm=True) == "miss"


def test_a_provider_that_never_reports_caching_is_uncached_not_a_miss_per_call(caplog):
    monitor = cache_plan.CacheMonitor()
    assert monitor.observe("fp", 6239, Usage(input_uncached=6400), warm=False) == "cold"
    with caplog.at_level("INFO", logger="plexora.ai.harness"):
        assert monitor.observe("fp", 6239, Usage(input_uncached=6500), warm=True) == "uncached"
        assert monitor.observe("fp", 6239, Usage(input_uncached=6600), warm=True) == "uncached"
    assert not [r for r in caplog.records if r.levelname == "WARNING"]
    assert sum("not reported" in r.getMessage() for r in caplog.records) == 1
    assert monitor.counts["uncached"] == 2


def test_a_template_sized_read_is_not_a_cached_prefix_and_a_best_effort_cache_warns_once(caplog):
    # SayGM's TEE models, run air_8c856d5fd8e6: every call reports 4-7 tokens
    # cached (the chat template), and now and then the whole prompt.
    monitor = cache_plan.CacheMonitor()
    assert monitor.observe("fp", 6000, Usage(input_uncached=5650, cache_read=5), warm=False) == "cold"
    with caplog.at_level("INFO", logger="plexora.ai.harness"):
        # Only the template, ever: the provider is not caching this prefix, not missing it.
        assert monitor.observe("fp", 6000, Usage(input_uncached=7260, cache_read=6), warm=True) == "uncached"
        assert monitor.observe("fp", 6000, Usage(input_uncached=109, cache_read=6696), warm=True) == "hit"
        assert monitor.observe("fp", 6000, Usage(input_uncached=8690, cache_read=4), warm=True) == "miss"
        assert monitor.observe("fp", 6000, Usage(input_uncached=8890, cache_read=5), warm=True) == "miss"
    # A warm call's read includes its history, so it never sets the prefix size.
    assert "fp" not in monitor.cached
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and "read 4 of ~6000" in warnings[0], warnings
    assert monitor.counts == {"cold": 1, "hit": 1, "miss": 2, "uncached": 1}


def test_a_read_of_prefix_and_history_does_not_raise_the_learned_prefix_size():
    monitor = cache_plan.CacheMonitor()
    assert monitor.observe("fp", 6000, Usage(input_uncached=50, cache_write_5m=7000), warm=False) == "cold"
    # The same worker reads the prefix and its first turn: a hit, and no size learned.
    assert monitor.observe("fp", 6000, Usage(input_uncached=40, cache_read=7000, cache_write_5m=900),
                           warm=True) == "hit"
    assert "fp" not in monitor.cached
    # A new worker reads only the system prompt: that is the prefix's size.
    assert monitor.observe("fp", 6000, Usage(input_uncached=1500, cache_read=4600), warm=False) == "hit"
    assert monitor.cached["fp"] == 4600
    # Later warm reads of prefix and history leave it there.
    assert monitor.observe("fp", 6000, Usage(cache_read=9000, cache_write_5m=800), warm=True) == "hit"
    assert monitor.cached["fp"] == 4600


def test_with_breakpoints_marks_the_newest_turn_and_the_previous_user_turn_on_a_copy():
    history = [{"role": "user", "content": [{"type": "image", "source": {}}, text_block("packet 1")]},
               {"role": "assistant", "content": [text_block("answer 1")]},
               {"role": "user", "content": [text_block("packet 2")]}]
    before = json.dumps(history)
    sent = with_breakpoints(history)
    assert json.dumps(history) == before                      # the stored history is untouched
    marked = [(i, j) for i, m in enumerate(sent) for j, b in enumerate(m["content"]) if "cache_control" in b]
    assert marked == [(0, 1), (2, 0)]
    assert with_breakpoints([]) == []
    one = with_breakpoints([{"role": "user", "content": [text_block("only")]}])
    assert one[0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert with_breakpoints([{"role": "user", "content": "plain"}]) == [{"role": "user", "content": "plain"}]


def test_a_workers_known_last_call_does_not_write_its_newest_turn():
    history = [{"role": "user", "content": [text_block("packet 1")]},
               {"role": "assistant", "content": [text_block("answer 1")]},
               {"role": "user", "content": [text_block("packet 2")]}]
    sent = with_breakpoints(history, final=True)
    marked = [i for i, m in enumerate(sent) for b in m["content"] if "cache_control" in b]
    assert marked == [0]                       # it reads what the last call wrote, writes nothing new
    assert with_breakpoints(history[:1], final=True) == history[:1]


def _run(tmp_path, **options):
    """A run that is never started: for its packet-level helpers."""
    gateway = GatewayClient("http://127.0.0.1:9", tokens=TokenSource("BIOCAI1.test"), sleep=lambda s: None)
    return GatingRun(GatingOptions(project="gsynth", **options), gateway=gateway,
                     trace=TraceStore(tmp_path / "t.sqlite"))


def test_an_answer_may_take_its_tasks_output_cap_not_a_fixed_4096(tmp_path):
    run = _run(tmp_path)
    assert run._max_tokens({"kind": "t2_confirm"}) == tasks.tasks()["gating.image_inspection"].max_tokens
    assert run._max_tokens({"kind": "no_such_kind"}) == 16_000
    assert _run(tmp_path, max_tokens=2048)._max_tokens({"kind": "t2_confirm"}) == 2048


def test_the_kinds_of_one_task_are_sent_one_schema():
    # On Anthropic the schema is part of the cached prefix: a t2 and a t3
    # packet with two schemas were two prefixes, and a worker moving from one
    # to the other re-wrote its whole history (2026-10-03 benchmark).
    for task in ("gating.image_inspection", "gating.threshold_evaluation"):
        kinds = [k for k in tasks.tasks()[task].kinds if k in schema._models("gating")]
        assert len(kinds) > 1, task
        sent = {json.dumps(schema.for_packet(k, task), sort_keys=True) for k in kinds}
        assert len(sent) == 1, task
        shared = schema.for_packet(kinds[0], task)
        assert set(shared["properties"]["kind"]["enum"]) == set(kinds)
        assert set(shared["required"]) <= {"kind"} | set.intersection(
            *(set(schema.model_schema(k)["required"]) for k in kinds))
        for kind in kinds:                     # every kind's own fields can be said
            assert set(schema.model_schema(kind)["properties"]) <= set(shared["properties"])
    # A task with one kind, or no task, keeps the kind's own schema.
    assert schema.for_packet("display_setup", "gating.display") == schema.for_kind("display_setup")
    assert schema.for_packet("t2_confirm", None) == schema.for_kind("t2_confirm")


def test_an_answer_with_forms_is_sent_only_the_form_its_packet_asks_for():
    """QC's artifact_confirm is one candidate's fields, or `verdicts` by label
    for a batch. Both at once was a schema the provider would not compile
    (2026-10-28, "Schema is too complex"), and every QC run that reached a
    confirm stopped there. Each packet is now sent its own form; the answer
    is validated against the whole model, as it always was."""
    from plexora.plugins.qc.server.answers import ArtifactConfirmAnswer

    task = "qc.artifact_inspection"
    one = schema.for_packet("artifact_confirm", task, "qc", {"evidence": {"candidate": {"id": "x"}}})
    many = schema.for_packet("artifact_confirm", task, "qc", {"evidence": {"candidates": [{}, {}]}})
    assert "verdicts" not in one["properties"] and one["required"] == ["verdict"]
    assert "anyOf" not in one["properties"]["verdict"]          # required, so never null
    assert set(many["properties"]) == {"kind", "verdicts"} and many["required"] == ["verdicts"]
    # Both forms at once are never sent.
    assert schema.for_kind("artifact_confirm", "qc") is None
    assert schema.for_packet("artifact_confirm", task, "qc") is None
    # Each form's answer is one the model takes, and judges the same cells.
    source = schema.model_schema("artifact_confirm", "qc")
    single = schema.decode({"kind": "artifact_confirm", "verdict": "artifact",
                            "artifact_class": "tissue_fold", "severity": "moderate"}, source)
    batch = schema.decode({"kind": "artifact_confirm", "verdicts": [
        {"key": "c9", "value": {"verdict": "not_artifact"}},
        {"key": "c10", "value": {"verdict": "artifact", "artifact_class": "debris_or_foreign_object"}}]},
        source)
    assert ArtifactConfirmAnswer.model_validate(single).judgments(["c1"])["c1"].artifact_class == \
        "tissue_fold"
    judged = ArtifactConfirmAnswer.model_validate(batch).judgments(["c9", "c10"])
    assert judged["c9"].verdict == "not_artifact" and judged["c10"].verdict == "artifact"


def test_every_schema_sent_stays_inside_what_the_provider_compiles():
    """The documented limits (24 optional, 16 unions) are not the provider's
    only ones: artifact_confirm's 17 and 10 were refused. A schema past
    `schema.VERIFIED` -- the largest the provider has compiled -- must be
    shown to compile (tools/ai_schema_check.py) before the envelope is raised."""
    sent = dict(schema.sendable())
    assert {"qc:artifact_confirm:one", "qc:artifact_confirm:many", "gating:task:gating.planning"} <= set(sent)
    for label, s in sent.items():
        counts = schema.complexity(s)
        assert counts["optional"] <= schema.VERIFIED["optional"], (label, counts)
        assert counts["unions"] <= schema.VERIFIED["unions"], (label, counts)


def test_a_schema_the_provider_will_not_compile_is_asked_for_in_words(monkeypatch):
    """The safety net: a schema refused anyway is sent once more in words,
    and never again as a schema -- the run goes on, and the answer is
    validated against the same model."""
    import dataclasses

    from spatialagents import gateway as agent_gateway
    from spatialagents.wire import ModelRequest, ModelResponse

    monkeypatch.setattr(schema, "_REFUSED", set())
    seen = []

    def provider(self, request, *, idempotency_key, on_delta=None, on_retry=None):
        seen.append((request, idempotency_key))
        if request.output_schema is not None:
            raise GatewayError('The provider refused this request: {"type":"error","error":{"type":'
                               '"invalid_request_error","message":"Schema is too complex."}}',
                               code="provider_rejected", status=400)
        return ModelResponse(text='{"verdict": "artifact"}', stop_reason="end_turn", usage=Usage())

    monkeypatch.setattr(agent_gateway.GatewayClient, "messages", provider)
    client = GatewayClient("http://127.0.0.1:9", tokens=TokenSource("BIOCAI1.test"), sleep=lambda s: None)
    packet = {"evidence": {"candidate": {"id": "x"}}}
    form = schema.for_packet("artifact_confirm", "qc.artifact_inspection", "qc", packet)
    request = ModelRequest(capability="vision_judgement", system=[], output_schema=form,
                           messages=[{"role": "user", "content": [text_block("the packet")]}],
                           context={"feature": "qc"}, task="qc.artifact_inspection")
    assert client.messages(request, idempotency_key="air_1.pk_0006.1").text == '{"verdict": "artifact"}'
    (first, _), (second, key) = seen
    assert first.output_schema is form and second.output_schema is None
    assert key == "air_1.pk_0006.1.words"              # a call of its own, not a replay
    words = second.messages[-1]["content"][-1]["text"]
    assert words.startswith(schema.IN_WORDS) and json.loads(words[len(schema.IN_WORDS):]) == form
    assert request.messages[-1]["content"] == [text_block("the packet")]     # the caller's turn is its own
    # Remembered: the packet asks in words from now on (`_content`), and the
    # client never sends that schema again.
    assert schema.for_packet("artifact_confirm", "qc.artifact_inspection", "qc", packet) is None
    client.messages(request, idempotency_key="air_1.pk_0007.1")
    assert len(seen) == 3 and seen[-1][0].output_schema is None
    # Any other refusal is the caller's, as ever.
    def refuse(self, request, **kwargs):
        raise GatewayError("The provider refused this request: prompt is too long",
                           code="provider_rejected", status=400)

    monkeypatch.setattr(agent_gateway.GatewayClient, "messages", refuse)
    other = dataclasses.replace(request, output_schema=schema.for_kind("score_review", "qc"))
    with pytest.raises(GatewayError):
        client.messages(other, idempotency_key="air_1.pk_0008.1")


def test_another_kinds_empty_fields_are_dropped_before_validation(tmp_path):
    from spatialagents.wire import ModelResponse

    run = _run(tmp_path)
    answer = {"kind": "qc_confirm", "verdict": "real_signal", "notes": "", "rows": None,
              "verdicts": [], "pattern": None}
    got, problem = run._validate({"kind": "qc_confirm"}, ModelResponse(text=json.dumps(answer),
                                                                        stop_reason="end_turn", usage=Usage()))
    assert problem is None, problem
    assert "rows" not in got and "verdicts" not in got
    # Another kind's field is dropped even when filled (a non-strict provider may fill it);
    # a field no kind has is still refused.
    answer["pattern"] = "membrane"
    got, problem = run._validate({"kind": "qc_confirm"}, ModelResponse(text=json.dumps(answer),
                                                                        stop_reason="end_turn", usage=Usage()))
    assert problem is None and "pattern" not in got
    answer["made_up"] = 1
    _, problem = run._validate({"kind": "qc_confirm"}, ModelResponse(text=json.dumps(answer),
                                                                      stop_reason="end_turn", usage=Usage()))
    assert problem and "made_up" in problem


def test_a_sibling_kind_is_read_as_the_packets_own(tmp_path):
    from spatialagents.wire import ModelResponse

    run = _run(tmp_path)
    said = {"kind": "t2_confirm", "verdict": "real_signal"}       # a qc_confirm answer, named t2
    got, problem = run._validate({"kind": "qc_confirm"}, ModelResponse(text=json.dumps(said),
                                                                        stop_reason="end_turn", usage=Usage()))
    assert problem is None and got["kind"] == "qc_confirm"
    # A kind of another task is not coerced.
    said["kind"] = "t4_candidates"
    _, problem = run._validate({"kind": "qc_confirm"}, ModelResponse(text=json.dumps(said),
                                                                      stop_reason="end_turn", usage=Usage()))
    assert problem == "kind must be 'qc_confirm'"


def test_a_long_note_is_cut_not_refused():
    from pydantic import TypeAdapter

    from plexora.plugins.gating.server.autogate import answers

    long = "The positives are nuclear and sit in the tumour nests. " * 10
    answer = TypeAdapter(answers.Answer).validate_python(
        {"kind": "qc_confirm", "verdict": "real_signal", "notes": long})
    assert len(answer.notes) <= 300 and answer.notes.endswith(".")
    assert answers.schema_for("qc_confirm")["properties"]["notes"]["description"].count("300")


def test_a_worker_never_carries_one_tasks_history_into_another(tmp_path):
    run = _run(tmp_path, units_per_worker=4)
    lane = run.lanes[0]
    lane.worker.packets, lane.worker.units, lane.worker.task = 2, {"CD3"}, "gating.image_inspection"
    first = lane.worker
    run._rotate_if_due({"kind": "t3_biological", "units": [{"marker": "CD3"}]}, lane)
    assert lane.worker is first                # same task, same marker: same worker
    run._rotate_if_due({"kind": "t4_candidates", "units": [{"marker": "CD3"}]}, lane)
    assert lane.worker is not first and lane.worker.packets == 0


def test_a_workers_last_call_is_known_only_when_it_fills(tmp_path):
    run = _run(tmp_path, max_packets_per_worker=3)
    w = run.lanes[0].worker
    w.packets = 1
    assert not run._last_in_worker(w)
    w.packets = 2
    assert run._last_in_worker(w)


def test_a_units_last_look_is_its_workers_last_call(tmp_path):
    # The engine marks a look that spends its units' budget (`last_for_units`):
    # with a worker per unit, nothing reads that turn again, so it is not cached.
    run = _run(tmp_path)
    w = run.lanes[0].worker
    assert not run._last_in_worker(w)
    w.last_hint = True
    assert run._last_in_worker(w)
    assert not _run(tmp_path, units_per_worker=2)._last_in_worker(
        type(w)(0)) and run._last_in_worker(w)


class _PingGateway:
    """What `_keep_warm` sends, answered with the usage a test sets."""

    def __init__(self, usage):
        self.usage, self.sent = usage, []

    def messages(self, request, *, idempotency_key, **_):
        from spatialagents.wire import ModelResponse

        self.sent.append((request, idempotency_key))
        return ModelResponse(text="", stop_reason="max_tokens", usage=self.usage, charged_micro=40)


def test_a_waiting_run_keeps_its_prompt_cache_warm_and_stops_when_it_would_not_pay(tmp_path):
    import time as _time

    from spatialagents.wire import ModelRequest, Usage

    run = _run(tmp_path)
    lane = run.lanes[0]
    hit = Usage(input_uncached=10, cache_read=12_000, output_tokens=1)
    run.gateway = _PingGateway(hit)
    assert not run._keep_warm(lane)                        # nothing sent yet: nothing to keep
    lane.last_request = ModelRequest(capability="vision_judgement", system=[], messages=[],
                                     max_tokens=4096, output_schema={"type": "object"},
                                     context={"feature": "gating"}, task="gating.threshold_evaluation")
    lane.last_input_tokens = 12_010
    lane.last_call_at = _time.monotonic() - 100
    assert not run._keep_warm(lane)                        # well inside the five minutes
    lane.last_call_at = _time.monotonic() - 250
    assert run._keep_warm(lane)
    request, key = run.gateway.sent[-1]
    assert request.max_tokens == 1 and request.context["workflow"] == "keep_warm"
    assert request.output_schema == {"type": "object"} and request.task == lane.last_request.task
    assert key.endswith(".keep_warm.1") and run.charged == 40
    assert not run._keep_warm(lane)                        # the ping restarted the five minutes
    for _ in range(5):
        lane.last_call_at = _time.monotonic() - 250
        run._keep_warm(lane)
    assert lane.pings == run.o.keep_warm == 3              # a long pause lets it lapse
    lane.pings, lane.last_call_at = 0, _time.monotonic() - 320
    assert not run._keep_warm(lane)                        # already expired: a ping would write
    # A ping that had to write found the cache gone: no more pings on the lane.
    run.gateway = _PingGateway(Usage(input_uncached=10, cache_write_5m=12_000))
    lane.last_call_at = _time.monotonic() - 250
    assert run._keep_warm(lane) and lane.warm_off
    lane.last_call_at = _time.monotonic() - 250
    assert not run._keep_warm(lane)
    calls = run.trace.calls(run.run_id) if hasattr(run.trace, "calls") else None
    assert calls is None or all(c["kind"] == "keep_warm" for c in calls)


def test_an_open_circuit_is_waited_out_once_then_the_run_pauses():
    from plexora.ai.harness.decision import PAUSE_CODES
    from spatialagents.wire import ModelRequest

    request = ModelRequest(capability="vision_judgement", system=[{"type": "text", "text": "s"}],
                           messages=[{"role": "user", "content": [{"type": "text", "text": "hi"}]}])
    with FakeGateway(lambda packet, body: {"kind": "x"}) as gateway:
        retries = []
        gateway.fail_with = [(503, "circuit_open")]
        response = client(gateway).messages(request, idempotency_key="circ-0001",
                                            on_retry=lambda n, exc: retries.append((n, exc.code)))
        assert response.attempts == 2 and retries == [(1, "circuit_open")]
        gateway.fail_with = [(503, "circuit_open")] * 3
        with pytest.raises(GatewayError) as caught:
            client(gateway).messages(request, idempotency_key="circ-0002")
        assert caught.value.code == "circuit_open"
        assert len(gateway.fail_with) == 1            # two tries, not six
    # What the gateway sends today: the old code, with the circuit in `details`.
    said = GatewayError("rested", code="provider_unavailable", retry_after=20,
                        detail={"failure": "circuit_open", "circuit_open_s": 20})
    assert said.circuit_open and said.retryable
    assert not GatewayError("x", code="provider_unavailable", detail={"failure": "upstream_5xx"}).circuit_open
    # A provider still down (or still rate limiting, as free models do) after every retry pauses the
    # run, resumable, instead of failing it.
    assert {"circuit_open", "provider_unavailable", "provider_rate_limited"} <= set(PAUSE_CODES)


@pytest.mark.pro
def test_each_call_reads_its_history_from_cache_through_rolling_breakpoints(gating, tmp_path, monkeypatch):
    from plexora.ai.harness import decision

    # Every packet in a shared worker: a solo kind's call is its worker's
    # last, and marks nothing new (tests/test_ai_token_dedup.py).
    monkeypatch.setattr(decision.GATING, "solo_kinds", frozenset())
    oracle = Oracle(gating)
    spoiled = {"done": False}

    def brain(packet, body):
        last = body["request"]["messages"][-1]["content"][-1]["text"]
        if not spoiled["done"] and not last.startswith("That answer"):
            spoiled["done"] = True
            return "this is not json"                            # one repair turn
        return oracle.answer(packet)

    with FakeGateway(brain) as gateway:
        # No worker fills up, so no call is a worker's known last (which marks one turn fewer).
        summary = GatingRun(GatingOptions(project="gsynth", units_per_worker=10, max_packets_per_worker=100),
                            gateway=client(gateway), trace=TraceStore(tmp_path / "t.sqlite")).run()
    assert summary["status"] == "done", summary
    for call in gateway.calls:
        request = call["body"]["request"]
        messages = request["messages"]
        marks = [(i, j) for i, m in enumerate(messages) for j, b in enumerate(m["content"])
                 if "cache_control" in b]
        system_marks = sum("cache_control" in b for b in request["system"])
        assert system_marks + len(marks) <= 4
        assert (len(messages) - 1, len(messages[-1]["content"]) - 1) in marks
        earlier = [i for i in range(len(messages) - 1) if messages[i]["role"] == "user"]
        if earlier:
            assert (earlier[-1], len(messages[earlier[-1]]["content"]) - 1) in marks
    # The repair call marks the repair message, the packet before it as well.
    repair = gateway.calls[1]["body"]["request"]["messages"]
    assert repair[-1]["content"][-1]["text"].startswith("That answer is not valid")
    assert "cache_control" in repair[-1]["content"][-1] and "cache_control" in repair[-3]["content"][-1]
    # Warm calls read more than the system prompt: their own earlier turns too.
    system = _tokens(gateway.calls[0]["body"]["request"]["system"])
    warm = [c for c in gateway.calls[1:] if len(c["body"]["request"]["messages"]) > 1]
    assert warm and all(c["usage"]["cache_read"] > system for c in warm), \
        [(c["usage"], len(c["body"]["request"]["messages"])) for c in gateway.calls]


def test_the_client_retries_an_outage_with_the_same_key_and_never_retries_credit():
    with FakeGateway(lambda packet, body: {"kind": "x"}) as gateway:
        gateway.fail_with = [(503, "provider_unavailable"), (429, "provider_rate_limited")]
        from spatialagents.wire import ModelRequest

        request = ModelRequest(capability="vision_judgement", system=[{"type": "text", "text": "s"}],
                               messages=[{"role": "user", "content": [{"type": "text", "text": "hi"}]}])
        response = client(gateway).messages(request, idempotency_key="k-123456")
        assert response.json() == {"kind": "x"}
        assert response.usage.output_tokens >= 1
        assert [c["idempotency_key"] for c in gateway.calls] == ["k-123456"]

        gateway.fail_with = [(402, "insufficient_credits")]
        with pytest.raises(GatewayError) as caught:
            client(gateway).messages(request, idempotency_key="k-654321")
        assert caught.value.code == "insufficient_credits"
        assert len(gateway.calls) == 1


def test_a_call_names_its_product_task_and_no_capability():
    """The gateway routes by `plexora.<module>.<task>` alone: a capability
    class is not on the wire, and a kind no task maps is the module's default."""
    with FakeGateway(lambda packet, body: {"kind": "x"}) as gateway:
        from spatialagents.wire import ModelRequest

        request = ModelRequest(capability="vision_judgement", system=[], task="qc.blur",
                               messages=[{"role": "user", "content": "hi"}])
        gc = client(gateway)
        response = gc.messages(request, idempotency_key="task-00001")
        body = gateway.calls[-1]["body"]
        assert body["task"] == "plexora.qc.blur" and "capability" not in body
        assert (response.model, response.provider) == ("approved-model-a", "provider-x")
        unmapped = ModelRequest(capability="vision_judgement", system=[], task=None,
                                context={"feature": "gating"},
                                messages=[{"role": "user", "content": "hi"}])
        gc.messages(unmapped, idempotency_key="task-00002")
        assert gateway.calls[-1]["body"]["task"] == "plexora.gating.default"


def test_the_trace_gains_the_task_columns_on_an_older_database(tmp_path):
    import sqlite3

    path = tmp_path / "trace.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE model_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, "
                   "worker INTEGER NOT NULL, seq INTEGER NOT NULL, packet_id TEXT, kind TEXT, capability TEXT, "
                   "prefix_fp TEXT, verdict TEXT, input_uncached INTEGER, cache_read INTEGER, cache_write INTEGER, "
                   "output_tokens INTEGER, price_micro INTEGER, charged_micro INTEGER, cost_micro INTEGER, "
                   "gateway_request_id TEXT, latency_ms INTEGER, valid INTEGER, at REAL NOT NULL)")
    store = TraceStore(path)
    TraceStore(path)                                    # twice is harmless
    store.call("r1", kind="t4_candidates", task="gating.threshold_evaluation", model="m", provider="p",
               attempts=2, problem="notes: too long")
    row = store.calls("r1")[0]
    assert row["task"] == "gating.threshold_evaluation"
    assert (row["attempts"], row["problem"]) == (2, "notes: too long")


def test_the_dev_flag_uses_the_dev_route_and_may_name_a_model():
    with FakeGateway(lambda packet, body: {"ok": True}) as gateway:
        from spatialagents.wire import ModelRequest

        request = ModelRequest(capability="vision_judgement", system=[], model="claude-sonnet-5",
                               messages=[{"role": "user", "content": "hi"}])
        dev = client(gateway, dev=True).messages(request, idempotency_key="dev-000001")
        assert gateway.calls[-1]["path"] == "/v1/ai/dev/messages"
        assert gateway.calls[-1]["body"]["model"] == "claude-sonnet-5"
        assert dev.billing == "dev" and dev.cost_micro == dev.price_micro
        client(gateway).messages(request, idempotency_key="paid-00001")
        assert gateway.calls[-1]["path"] == "/v1/ai/messages"
        assert "model" not in gateway.calls[-1]["body"]


# -- the orchestrator --------------------------------------------------------------------


def test_the_scheduler_runs_independent_tasks_in_parallel_and_respects_dependencies():
    graph = TaskGraph()
    order, lock = [], threading.Lock()
    barrier = threading.Barrier(3, timeout=5)

    def leaf(name):
        def run(ctx):
            barrier.wait()                      # all three must be running at once
            with lock:
                order.append(name)
            return name.upper()
        return run

    a, b, c = (graph.add(n, leaf(n)) for n in ("a", "b", "c"))

    def join(ctx):
        with lock:
            order.append("join")
        return [ctx.result_of(t) for t in (a, b, c)]

    graph.add("join", join, depends_on=[a, b, c])
    result = Scheduler(graph, max_parallel=3).run()
    assert result["done"] == 4 and result["peak_parallel"] == 3
    assert order[-1] == "join"
    assert graph.tasks["join"].result == ["A", "B", "C"]


def test_a_failed_task_cancels_hard_dependents_but_not_soft_ones():
    graph = TaskGraph()
    bad = graph.add("bad", lambda ctx: 1 / 0)
    graph.add("hard", lambda ctx: "never", depends_on=[bad])
    graph.add("soft", lambda ctx: ctx.result_of("bad"), soft=[bad])
    result = Scheduler(graph).run()
    states = {k: v["state"] for k, v in result["tasks"].items()}
    assert states == {"bad": "failed", "hard": "cancelled", "soft": "done"}
    assert graph.tasks["soft"].result is None


def test_tasks_spawn_children_and_wait_on_the_blackboard():
    graph = TaskGraph()
    board = Blackboard()

    def parent(ctx):
        for i in range(3):
            ctx.spawn(lambda c, i=i: c.board.post(f"part:{i}", i * i, by=c.task.id), task_id=f"child{i}")
        return "spawned"

    graph.add("parent", parent)
    graph.add("reduce", lambda ctx: sum(ctx.board.facts("part:").values()), depends_on=["parent"],
              ready_when=lambda b: len(b.facts("part:")) == 3)
    result = Scheduler(graph, board=board, max_parallel=4).run()
    assert result["done"] == 5
    assert graph.tasks["reduce"].result == 0 + 1 + 4
    assert graph.tasks["child1"].parent == "parent" and graph.tasks["child1"].depth == 1


def test_spawning_is_bounded_by_depth_and_the_first_task_warms_before_the_rest():
    graph = TaskGraph()
    started = []

    def deep(ctx):
        ctx.spawn(lambda c: c.spawn(lambda d: d.spawn(lambda e: None)))
    graph.add("root", deep)
    result = Scheduler(graph, max_depth=2).run()
    assert result["failed"] == 1                   # the third level was refused

    graph = TaskGraph()

    def work(name):
        def run(ctx):
            started.append((name, time.monotonic()))
            time.sleep(0.15)
            ctx.warm()
        return run
    for n in ("first", "second", "third"):
        graph.add(n, work(n))
    Scheduler(graph, max_parallel=3, stagger_first=True).run()
    times = dict(started)
    assert times["second"] - times["first"] >= 0.1 and times["third"] - times["first"] >= 0.1


# -- end to end ------------------------------------------------------------------------


@pytest.fixture
def gating(tmp_path):
    registry.discover(["gating"])
    return make_gating_project(tmp_path, markers=MARKERS)


def _final_units(session_id):
    status = invoke(AgentSession(), "gating_session_status",
                    {"detail": "full", "session_id": session_id})
    assert status["ok"], status
    return {u["marker"]: u for u in status["result"]["units"]}


@pytest.fixture
def hard(tmp_path):
    registry.discover(["gating"])
    return make_gating_project(tmp_path, grid=32, size=1280, markers=HARD)


def _assert_every_marker_gated(final):
    """No marker ends without a gate: accepted, or written at the best gate its
    looks reached and marked for review. CD4 is hard on purpose (its
    populations overlap): the panel's looks move its gate far from the scored
    start (219 to 130, against a best split near 101), its own `flip_share`
    check fails on that move, and a gate failing its own checks goes to review
    (`Engine.finalize`), written all the same."""
    from plexora.plugins.gating.server import model

    ds = AgentSession().data("gsynth")
    for marker, unit in final.items():
        assert unit.get("final") is not None, unit
        assert model.get_gate(ds, marker)["low"] == pytest.approx(unit["final"]), unit
        if unit["state"] == "manual_review_recommended":
            assert marker == "CD4" and unit["confidence"] == "manual_review", unit
        else:
            assert unit["state"] in ("accepted", "accepted_low_confidence"), unit


@pytest.mark.pro
def test_the_harness_gates_a_project_with_no_external_agent(hard, tmp_path):
    with FakeGateway(oracle_brain(hard)) as gateway:
        trace = TraceStore(tmp_path / "trace.sqlite")
        events = []
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway), trace=trace,
                            on_event=events.append).run()
    assert summary["status"] == "done", summary
    final = _final_units(summary["session_id"])
    assert set(final) == set(HARD)
    _assert_every_marker_gated(final)
    kinds = {json.loads(c["body"]["request"]["messages"][-1]["content"][-1]["text"])["kind"]
             for c in gateway.calls}
    assert "t1_strip" in kinds and len(kinds) >= 2, kinds

    # One structured call per packet, through a declared run, never a model id.
    assert summary["model_calls"] == summary["packets"] == len(gateway.calls)
    assert summary["invalid_answers"] == 0
    for call in gateway.calls:
        body = call["body"]
        assert "model" not in body
        assert "capability" not in body
        # Each packet names its task, so the gateway can serve each with its own model
        # (a cell panel read again, by the task of that reading: `evidence.check`).
        shown = json.loads(body["request"]["messages"][-1]["content"][-1]["text"])
        kind, check = shown["kind"], (shown.get("evidence") or {}).get("check")
        assert body["task"] == tasks.wire_id(tasks.task_for("gating", kind, check=check),
                                             module="gating"), (kind, check)
        assert body["request"]["output_schema"]["additionalProperties"] is False
        assert body["context"]["run_id"] == "run_1"
        assert body["context"]["session_id"] == summary["session_id"]
        assert "answer_schema" not in body["request"]["messages"][-1]["content"][-1]["text"]
    assert len({c["idempotency_key"] for c in gateway.calls}) == len(gateway.calls)
    assert gateway.runs["run_1"]["status"] == "finished"
    assert gateway.runs["run_1"]["units"] == len(HARD)

    # Rolling workers (one marker each by default): a worker's later packets
    # only ever concern the markers its first packet did.
    assert summary["workers"] >= 2
    for call in gateway.calls:
        packets = [json.loads(m["content"][-1]["text"]) for m in call["body"]["request"]["messages"]
                   if m["role"] == "user"]
        first = {u["marker"] for u in packets[0]["units"]}
        for packet in packets[1:]:
            assert {u["marker"] for u in packet["units"]} <= first
        assert len(packets) <= 8

    # The prefix is identical on every call, and from the second call under
    # an answer schema on the cache reads it (the provider keys it on the
    # schema); there is no miss anywhere.
    systems = {json.dumps(c["body"]["request"]["system"], sort_keys=True) for c in gateway.calls}
    assert len(systems) == 1
    assert summary["cache"]["verdicts"]["miss"] == 0
    assert summary["cache"]["verdicts"]["cold"] == len(answer_schemas(gateway.calls))
    for call in after_first_per_schema(gateway.calls):
        assert call["usage"]["cache_read"] >= cache_plan.expected_tokens(prefix.gating_prefix()) * 0.8
    # A worker's later packets also read its earlier packets from cache (the
    # moving breakpoint on the newest message), so only the new packet is written.
    later = [c for c in gateway.calls if len(c["body"]["request"]["messages"]) >= 3]
    assert later, "no worker answered a second packet"
    for call in later:
        # Everything up to the previous call's newest message comes from cache.
        before = call["body"]["request"]["messages"][:-2]
        system = call["body"]["request"]["system"]
        assert call["usage"]["cache_read"] >= _tokens(system) + sum(_tokens(m) for m in before)

    # The local trace has every call, linked by gateway request id.
    report = trace.cache_report(summary["run_id"])
    assert report["calls"] == len(gateway.calls) and report["verdicts"].get("miss", 0) == 0
    assert all(c["gateway_request_id"] for c in trace.calls(summary["run_id"]))
    # ...and what the gateway says served each one, by its own names.
    assert {(c["model"], c["provider"]) for c in trace.calls(summary["run_id"])} == {("approved-model-a", "provider-x")}
    assert "gating.image_inspection" in {c["task"] for c in trace.calls(summary["run_id"])}
    assert [e["event"] for e in events][:2] == ["started", "quoted"]


@pytest.mark.pro
def test_running_out_of_credit_pauses_the_session_and_it_resumes(hard, tmp_path):
    with FakeGateway(oracle_brain(hard)) as gateway:
        trace = TraceStore(tmp_path / "trace.sqlite")
        gateway.fail_with = []
        original = gateway._messages

        def broke_after_two(handler, body):
            if len(gateway.calls) >= 2 and not getattr(gateway, "topped_up", False):
                return handler._json(402, {"error": {"code": "insufficient_credits", "message": "top up"}})
            return original(handler, body)
        gateway._messages = broke_after_two
        first = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway), trace=trace).run()
        assert first["status"] == "paused" and first["reason"] == "insufficient_credits"
        held = invoke(AgentSession(), "gating_next", {"session_id": first["session_id"], "wait_s": 0})
        assert held["result"]["state"] == "paused"

        gateway.topped_up = True
        invoke(AgentSession(), "gating_session_status", {"session_id": first["session_id"], "pause": False})
        second = GatingRun(GatingOptions(project="gsynth", resume_session=first["session_id"], declare_run=False),
                           gateway=client(gateway), trace=trace).run()
    assert second["status"] == "done", second
    final = _final_units(first["session_id"])
    assert set(final) == set(HARD)
    _assert_every_marker_gated(final)


@pytest.mark.pro
def test_an_answer_cut_off_mid_stream_stops_the_run_resumably(hard, tmp_path, monkeypatch):
    """The gateway accepts a call and then goes silent, every time it is asked
    again (`decision.INTERRUPTED_RETRIES` retries, then one more): the run
    stops on `interrupted` with the reason for the viewer, not on a bare
    TimeoutError, and a resume finishes the session. (A single break is
    asked again and the run goes on: test_a_stream_that_breaks_mid_answer_...)"""
    from spatialagents import gateway as agent_gateway

    from plexora.ai.harness import decision

    monkeypatch.setattr(agent_gateway, "CALL_TIMEOUT", 2)
    monkeypatch.setattr(decision, "INTERRUPTED_WAIT_S", (0.0, 0.0))
    with FakeGateway(oracle_brain(hard)) as gateway:
        trace = TraceStore(tmp_path / "trace.sqlite")
        original = gateway._messages
        cuts = {"n": 0}

        def silent_after_two(handler, body):
            if len(gateway.calls) >= 2 and cuts["n"] <= decision.INTERRUPTED_RETRIES:
                cuts["n"] += 1
                handler.send_response(200)
                handler.send_header("Content-Type", "text/event-stream")
                handler.end_headers()
                handler.wfile.write(b"event: biocognia.accepted\ndata: {}\n\n")
                handler.wfile.flush()
                time.sleep(3)                         # past the call's read timeout
                return None
            return original(handler, body)
        gateway._messages = silent_after_two
        events = []
        first = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway), trace=trace,
                          on_event=events.append).run()
        assert first["reason"] == "interrupted", first
        said = [e for e in events if e["event"] == "paused"]
        assert said and said[-1]["reason"] == "interrupted" and "went silent" in said[-1]["message"]

        second = GatingRun(GatingOptions(project="gsynth", resume_session=first["session_id"]),
                           gateway=client(gateway), trace=trace).run()
    assert second["status"] == "done", second
    assert set(_final_units(first["session_id"])) == set(HARD)


def _pausing_brain(info, act, *, on_call=1):
    """The Oracle, with the session paused by `act(store, session_id)` while
    the `on_call`th model call is out. The first by default: on the easy
    three-marker image one T1 strip may decide everything, so a second call
    is not certain (whether it comes depends on how far the bulk pass got)."""
    from plexora.plugins.gating.server.autogate import engine

    oracle = Oracle(info)
    seen = {"n": 0}

    def brain(packet, body):
        seen["n"] += 1
        if seen["n"] == on_call:
            act(engine.store(), body["context"]["session_id"])
        return oracle.answer(packet)
    return brain


def _resume_later(store, session_id, delay=0.4):
    threading.Timer(delay, lambda: store.set_control(session_id, paused=False,
                                                     paused_by=None)).start()


@pytest.mark.pro
def test_a_viewer_pause_parks_the_run_and_the_answer_is_applied_once(gating, tmp_path, monkeypatch):
    from plexora.ai.harness import decision

    monkeypatch.setattr(decision, "PARK_POLL_S", 0.05)

    def pause(store, session_id):
        store.set_control(session_id, paused=True, paused_by="viewer")
        _resume_later(store, session_id)

    events = []
    with FakeGateway(_pausing_brain(gating, pause)) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite"), on_event=events.append).run()
    assert summary["status"] == "done", summary
    # The answer held while parked went in once: no second model call for it.
    assert summary["model_calls"] == summary["packets"] == len(gateway.calls)
    packet_ids = [c["packet_id"] for c in gateway.calls]
    assert len(packet_ids) == len(set(packet_ids))
    names = [e["event"] for e in events]
    assert "parked" in names and "paused" not in names
    assert len({e["run_id"] for e in events}) == 1


def _note_or_oracle(info):
    """The Oracle, and a plain reading of a note for the note's interpreter."""
    oracle = Oracle(info)

    def brain(packet, body):
        if body["context"].get("agent") == "context_interpreter":
            return {"normalized_text": "A tonsil sample.", "context": {"tissue": "tonsil"},
                    "markers_mentioned": [], "gating_scope": {"mode": "all_markers",
                                                              "requested_markers": []},
                    "corrected_terms": {}, "ambiguities": [], "confidence": "high"}
        return oracle.answer(packet)
    return brain


@pytest.mark.pro
def test_a_viewer_run_collects_the_set_up_before_any_model_is_called(gating, tmp_path, monkeypatch):
    """2026-10-15: the run went on while the set-up form was still open, its
    model answered "X, log1p off" for the user, and the user's own answer
    then switched the matrix under the run. Now the run collects the set-up
    first: it waits for the form -- no session, no quote, not even the note
    sent to a model -- and only then interprets the note, starts and gates."""
    from plexora.ai.harness import decision
    from plexora.server.models.project import Project

    roles = ("role:cell_id", "role:x", "role:y", "role:image_id")
    Project.mutate("gsynth", lambda p: p.patch(confirmed=tuple(k for k in p.confirmed
                                                               if k not in roles)))
    monkeypatch.setattr(decision, "SETUP_POLL_S", 0.05)
    seen = {}
    events = []
    with FakeGateway(_note_or_oracle(gating)) as gateway:
        def finish_the_form():
            # What the model was asked while the form was up: nothing.
            seen["calls"] = len(gateway.calls)
            seen["sessions"] = [e.get("session_id") for e in events]
            Project.mutate("gsynth", lambda p: p.with_confirmed(roles))
        threading.Timer(0.5, finish_the_form).start()
        summary = GatingRun(GatingOptions(project="gsynth", context="tonsil sample"),
                            gateway=client(gateway), trace=TraceStore(tmp_path / "t.sqlite"),
                            on_event=events.append).run()
    assert summary["status"] == "done", summary
    assert seen["calls"] == 0 and not any(seen["sessions"])
    names = [e["event"] for e in events]
    assert names.index("waiting_for_setup") < names.index("setup_done") < names.index("started")
    waiting = next(e for e in events if e["event"] == "waiting_for_setup")
    assert set(waiting["setup"]["unconfirmed"]) == set(roles)
    assert waiting["session_id"] is None
    # The note was read once the form was finished, as the first call.
    assert gateway.calls[0]["body"]["context"]["agent"] == "context_interpreter"
    kinds = {json.loads(c["body"]["request"]["messages"][-1]["content"][-1]["text"])["kind"]
             for c in gateway.calls[1:]}
    assert "expression_setup" not in kinds
    assert gateway.runs["run_1"]["units"] == len(MARKERS)


@pytest.mark.pro
def test_an_unclear_matrix_alone_is_read_by_a_model_before_the_session(gating, tmp_path, monkeypatch):
    """Everything else settled, the values readable but their shape unclear:
    one cheap call reads the numbers, the reading is checked and applied,
    and the session records it as the model's -- the first call of the run."""
    from plexora.plugins.gating import capabilities_session as cs
    from plexora.server.models.project import Project

    Project.mutate("gsynth", lambda p: p.patch(confirmed=tuple(
        k for k in p.confirmed if k != "features")))

    def unclear(call, images):
        if "features" in call.session.project(images[0]).confirmed:
            return {"status": "confirmed"}, []
        return {"status": "pending", "projects": images, "applied": [], "source_kind": "csv",
                "current": {"features_layer": "X", "features_log": False, "confirmed": False},
                "options": [{"value": "X", "label": "X", "kind": "log_like",
                             "stats": {"n": 8000, "p99_9": 16.0, "shape": {"says": "unclear"}}}],
                "recommendation": {"choice": None, "confidence": "ask", "ambiguous": True,
                                   "why": "unclear shape"}, "rule": "r"}, []

    monkeypatch.setattr(cs, "_expression_check", unclear)
    oracle = Oracle(gating)

    def brain(packet, body):
        if body["context"].get("agent") == "expression_reader":
            return {"verdict": "raw", "why": "long upper tails"}
        return oracle.answer(packet)

    with FakeGateway(brain) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite")).run()
    assert summary["status"] == "done", summary
    assert gateway.calls[0]["body"]["context"]["agent"] == "expression_reader"
    assert gateway.calls[0]["body"]["task"] == "plexora.gating.planning"
    record = invoke(AgentSession(), "gating_session_status",
                    {"detail": "full", "session_id": summary["session_id"]})
    applied = record["result"]["expression"]["applied"]
    assert applied[0]["basis"] == "inferred" and applied[0]["choice"]["features_log"] is True
    assert "long upper tails" in applied[0]["why"]


@pytest.mark.pro
def test_a_stop_while_the_form_is_up_ends_the_run_before_anything_started(gating, tmp_path,
                                                                          monkeypatch):
    from plexora.ai.harness import decision
    from plexora.ai.harness.decision import Stopped
    from plexora.server.models.project import Project

    Project.mutate("gsynth", lambda p: p.patch(confirmed=tuple(
        k for k in p.confirmed if k != "role:image_id")))
    monkeypatch.setattr(decision, "SETUP_POLL_S", 0.05)
    polls = {"n": 0}

    def check():
        polls["n"] += 1
        if polls["n"] > 3:                # the form closed unfinished: the panel stops the run
            raise Stopped("cancelled")

    with FakeGateway(oracle_brain(gating)) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite"), check=check).run()
    assert summary["status"] == "stopped"
    assert summary["reason"] == "the set-up was not finished, so nothing was started"
    assert summary["session_id"] is None and not gateway.calls and not gateway.runs


@pytest.mark.pro
def test_a_command_line_run_fails_on_an_unfinished_set_up_saying_what(gating, tmp_path, monkeypatch):
    import dataclasses

    from plexora.server.models.project import Project

    # Unanswered: a table of numbers is one image by default (owner 2026-12-10), so that is held off here,
    # as for a table with a text column that could name images.
    monkeypatch.setattr(Project, "_one_image_by_default", lambda self: self)
    Project.mutate("gsynth", lambda p: p.patch(
        dataset=dataclasses.replace(p.dataset, single_image=False)))
    with FakeGateway(oracle_brain(gating)) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth", on_setup="fail"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite")).run()
    assert summary["status"] == "failed"
    assert "Image ID column is not set" in summary["reason"], summary["reason"]
    assert not summary["reason"].startswith("RuntimeError")
    assert not gateway.calls and summary["session_id"] is None


def test_the_command_line_names_a_matrix_with_log1p():
    from types import SimpleNamespace

    from plexora.ai.harness.cli import _expression

    def args(**kw):
        return SimpleNamespace(**{"matrix": None, "log1p": None, **kw})

    assert _expression(args()) is None
    assert _expression(args(log1p="on")) == {"features_layer": "X", "features_log": True,
                                             "basis": "user", "why": "named on the command line"}
    assert _expression(args(matrix="mean_raw", log1p="on"))["features_layer"] == "layer:mean_raw"
    assert _expression(args(matrix="layer:log", log1p="off"))["features_log"] is False
    with pytest.raises(ValueError, match="--log1p"):
        _expression(args(matrix="X"))


@pytest.mark.pro
def test_take_over_parks_the_run_detached_and_resume_goes_on_in_the_background(gating, tmp_path,
                                                                                monkeypatch):
    from plexora.agent.sessions import control as session_control
    from plexora.ai.harness import decision
    from plexora.plugins.gating.capabilities_session import record_limit_answers
    from plexora.plugins.gating.server.autogate import engine, schemas

    monkeypatch.setattr(decision, "PARK_POLL_S", 0.05)
    told = []

    def take_over(store, session_id):
        session_control.handle(store, session_id, {"action": "take_over"},
                               tell_tabs=lambda event, record=None, **p: told.append((event, p)),
                               summary_of=engine.summary_of,
                               record_limit_answers=record_limit_answers,
                               limit_decisions=schemas.LIMIT_DECISIONS)
        assert store.control(session_id)["viewer_detached"] is True
        _resume_later(store, session_id)

    with FakeGateway(_pausing_brain(gating, take_over)) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite")).run()
    assert summary["status"] == "done", summary
    assert summary["model_calls"] == summary["packets"] == len(gateway.calls)
    event, payload = told[0]
    assert event == "control" and payload["taken_over"] is True
    assert payload["paused"] is True and payload["viewer_attached"] is False
    # Resume does not re-attach: the run finished in the background.
    assert engine.store().control(summary["session_id"])["viewer_detached"] is True


def _answer_limits(decision):
    """An on_event that answers every limit question "continue" a moment
    after the run says it waits on one, as the viewer's card would."""
    from plexora.plugins.gating.server.autogate import engine

    events = []

    def answer(session_id, requests):
        keys = {engine.unit_key(r["project"], r["marker"]): decision for r in requests}
        engine.store().update_control(session_id, lambda control: {"limit_answers": {
            **(control.get("limit_answers") or {}), **keys}})

    def on_event(event):
        events.append(event)
        if event["event"] == "waiting_for_user":
            threading.Timer(0.2, answer, (event["session_id"], event.get("requests") or [])).start()
    return events, on_event


@pytest.mark.pro
def test_a_viewer_run_waits_for_the_answer_to_a_limit_question(hard, tmp_path, monkeypatch):
    """LSP35766A (2026-12-01): once every marker left was asked whether to go
    on, the run ended `waiting_for_user`, and the user's six "continue" an hour
    later reached nobody. A run from the viewer now waits for the answer and
    goes on from it, on the same gateway run."""
    from plexora.ai.harness import decision

    monkeypatch.setattr(decision, "PARK_POLL_S", 0.05)
    start = {"budget": {"packets": 1, "images": 2}, "on_limit": "ask", "max_extensions": 1}
    events, on_event = _answer_limits("continue")
    with FakeGateway(oracle_brain(hard)) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth", start_options=start),
                            gateway=client(gateway), trace=TraceStore(tmp_path / "t.sqlite"),
                            on_event=on_event).run()
        runs = len(gateway.runs)
    assert summary["status"] == "done", summary
    assert "waiting_for_user" in [e["event"] for e in events]
    assert runs == 1
    from plexora.plugins.gating.server.autogate import engine

    final = engine.store().load(summary["session_id"])["units"]
    granted = [k for k, u in final.items()
               if any(entry.get("by") == "user" for entry in u.get("limit_log") or ())]
    assert granted, {k: u.get("limit_log") for k, u in final.items()}


@pytest.mark.pro
def test_a_command_line_run_ends_at_a_limit_question_kept_open(hard, tmp_path):
    """With nobody to ask (`on_setup: fail`), the run ends there as before:
    `waiting_for_user`, its gateway run kept open for a resume."""
    start = {"budget": {"packets": 1, "images": 2}, "on_limit": "ask"}
    with FakeGateway(oracle_brain(hard)) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth", start_options=start, on_setup="fail"),
                            gateway=client(gateway), trace=TraceStore(tmp_path / "t.sqlite")).run()
    assert summary["status"] == "waiting_for_user", summary


@pytest.mark.pro
def test_a_stop_while_parked_ends_the_run_with_no_further_call(gating, tmp_path, monkeypatch):
    from plexora.ai.harness import decision

    monkeypatch.setattr(decision, "PARK_POLL_S", 0.05)

    def pause_then_stop(store, session_id):
        store.set_control(session_id, paused=True, paused_by="viewer")
        threading.Timer(0.4, lambda: store.set_control(session_id, stopped=True,
                                                       stopped_by="viewer", paused=False)).start()

    with FakeGateway(_pausing_brain(gating, pause_then_stop)) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite")).run()
        calls = len(gateway.calls)
    assert summary["status"] == "stopped", summary
    assert calls == 1


@pytest.mark.pro
def test_an_invalid_answer_gets_one_repair_turn_inside_its_worker(gating, tmp_path):
    oracle = Oracle(gating)
    spoiled = {"done": False}

    def brain(packet, body):
        last = body["request"]["messages"][-1]["content"][-1]["text"]
        if not spoiled["done"] and not last.startswith("That answer"):
            spoiled["done"] = True
            return "this is not json"
        return oracle.answer(packet)

    with FakeGateway(brain) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite")).run()
    assert summary["status"] == "done", summary
    assert summary["invalid_answers"] == 1
    assert summary["model_calls"] == summary["packets"] + 1
    repair = gateway.calls[1]["body"]["request"]["messages"]
    assert repair[-1]["content"][0]["text"].startswith("That answer is not valid")
    assert repair[-2]["role"] == "assistant"
    # The trace says why it was refused, and the harness's own tool calls are timed.
    store = TraceStore(tmp_path / "t.sqlite")
    refused = [c for c in store.calls(summary["run_id"]) if c["valid"] == 0]
    assert len(refused) == 1 and refused[0]["problem"] == "the reply was not JSON"
    tools = store.tool_calls(summary["run_id"])
    assert {"gating_session_start", "gating_answer"} <= {t["tool"] for t in tools}
    assert all(t["source"] == "local" for t in tools)
    report = store.cache_report(summary["run_id"])
    assert report["packets"] == summary["packets"] and report["fresh_share"] > 0


@pytest.mark.pro
def test_an_answer_that_stalls_in_blank_space_is_cut_off_and_repaired(gating, tmp_path, caplog):
    # SayGM, run air_582df209dfec: `"rows":` and then whitespace to max_tokens.
    oracle = Oracle(gating)
    stalled = {"done": False}

    def brain(packet, body):
        last = body["request"]["messages"][-1]["content"][-1]["text"]
        if not stalled["done"] and not last.startswith("That answer"):
            stalled["done"] = True
            return '{"kind": "t2_confirm", "rows": ' + "\n  " * 2000
        return oracle.answer(packet)

    with caplog.at_level("WARNING", logger="plexora.ai.harness"), FakeGateway(brain) as gateway:
        summary = GatingRun(GatingOptions(project="gsynth"), gateway=client(gateway),
                            trace=TraceStore(tmp_path / "t.sqlite")).run()
    assert summary["status"] == "done", summary
    assert summary["invalid_answers"] == 1
    assert any("ran on in blank space" in r.getMessage() for r in caplog.records)
    repair = gateway.calls[1]["body"]["request"]["messages"]
    assert "stalled in blank space" in repair[-1]["content"][0]["text"]
    assert len(repair[-2]["content"][0]["text"]) < 100      # the blank run is not sent back


@pytest.mark.pro
def test_several_projects_are_gated_in_parallel_with_one_prefix_write(tmp_path):
    registry.discover(["gating"])
    infos = {name: make_gating_project(tmp_path, name=name, markers=("CD3", "CD8"), seed=i)
             for i, name in enumerate(("gsa", "gsb", "gsc"))}

    def brain(packet, body):
        project = packet["units"][0]["project"] if packet["units"] \
            else packet["evidence"]["project"]
        return Oracle(infos[project]).answer(packet)

    with FakeGateway(brain) as gateway:
        report = run_many(list(infos), GatingOptions(project=""), gateway=client(gateway), parallel=3,
                          trace=TraceStore(tmp_path / "t.sqlite"))
    assert report["done"] == 3 and report["failed"] == 0, report
    assert report["peak_parallel"] >= 2
    # The system prompt was written to the cache once per answer schema (the
    # provider keys it on the schema), by the first call under it, whatever
    # project asked.
    writes = [c for c in gateway.calls if c["usage"]["cache_read"] == 0]
    assert len(writes) == len(answer_schemas(gateway.calls))
    for summary in report["sessions"].values():
        assert summary["cache"]["verdicts"]["miss"] == 0


def test_a_session_another_run_is_answering_is_not_resumed_twice(tmp_path):
    """Two in-app runs resuming one paused session would pay for every
    packet twice and close the shared gateway run under each other: the
    second is refused before anything is asked of a model or the session."""
    from plexora.ai.harness import decision

    with FakeGateway(lambda packet, body: {}) as gateway:
        trace = TraceStore(tmp_path / "trace.sqlite")
        assert decision._claim_session("gs_busy", "air_first") is None
        try:
            second = GatingRun(GatingOptions(project="gsynth", resume_session="gs_busy"),
                               gateway=client(gateway), trace=trace).run()
        finally:
            decision._release_session("gs_busy", "air_first")
        assert second["status"] == "failed" and "already" in second["reason"], second
        assert gateway.calls == []
        # Released: the session is free again, and the refused run held nothing.
        assert decision._claim_session("gs_busy", "air_third") is None
        decision._release_session("gs_busy", "air_third")


def test_a_stream_that_breaks_mid_answer_is_asked_again_before_the_run_stops(monkeypatch):
    """A dropped connection (`interrupted`) used to stop the session and wait
    for the user's Resume. It is asked again -- each try a new attempt, so a
    new idempotency key -- and only a third break in a row stops the run."""
    from plexora.ai.harness import decision

    monkeypatch.setattr(decision, "INTERRUPTED_WAIT_S", (0.0, 0.0))
    monkeypatch.setattr(decision._work, "wait", lambda seconds: None)

    class Flaky:
        def __init__(self, breaks):
            self.breaks, self.keys = breaks, []

        def messages(self, request, *, idempotency_key, on_delta=None, on_retry=None):
            self.keys.append((idempotency_key, request.context.get("attempt")))
            if len(self.keys) <= self.breaks:
                raise GatewayError("The connection to the gateway broke mid-answer.", code="interrupted")
            return "answer"

    def run_with(gateway):
        run = object.__new__(GatingRun)
        run.gateway, run.run_id, run.wf = gateway, "air_t", decision.GATING
        run.attempts, run._lock, run.check = {"pk_1": 1}, threading.Lock(), (lambda: None)
        run.events = []
        run._emit = lambda event, **fields: run.events.append((event, fields))
        return run

    from spatialagents.wire import ModelRequest

    request = ModelRequest(capability="c", system=[], messages=[], max_tokens=10,
                           context={"attempt": 1})
    twice = Flaky(2)
    run = run_with(twice)
    assert run._send(request, "pk_1", 1, None) == "answer"
    assert [k for k, _ in twice.keys] == ["air_t.pk_1.1", "air_t.pk_1.2", "air_t.pk_1.3"]
    assert [a for _, a in twice.keys] == [1, 2, 3]
    assert [e for e, _ in run.events] == ["retry", "retry"]
    # A third break in a row, or any other refusal, stops the run as before.
    with pytest.raises(GatewayError):
        run_with(Flaky(3))._send(request, "pk_1", 1, None)

    class Broke(Flaky):
        def messages(self, request, **kwargs):
            raise GatewayError("no credit", code="insufficient_credits")
    with pytest.raises(GatewayError) as refused:
        run_with(Broke(0))._send(request, "pk_1", 1, None)
    assert refused.value.code == "insufficient_credits"


def test_a_stain_reading_is_two_words_and_a_sentence_yet_old_readings_still_read():
    """b015 LSP35766A (2026-11-24): with `expectation` and `observed` in the
    answer, half the stain readings ran to the 16,000-token limit. The schema
    the model is sent asks for structure, verdict and why only; a stored or
    bench reading that has the other two is still taken (and clipped)."""
    from plexora.ai.harness.decision import WORKFLOWS
    from plexora.plugins.gating.server.autogate.answers import StainCheckAnswer as GatingStain
    from plexora.plugins.qc.server.answers import StainCheckAnswer as QCStain
    from plexora.plugins.qc.server.stain import QUESTION

    for workflow, task in (("qc", "qc.stain_check"), ("gating", "gating.stain_reader")):
        sent = WORKFLOWS[workflow].schema_for("stain_check", task, {"kind": "stain_check"})
        assert "expectation" not in sent["properties"] and "observed" not in sent["properties"]
        assert set(sent["required"]) == {"structure", "verdict", "why"}
    for model in (QCStain, GatingStain):
        old = model.model_validate({"kind": "stain_check", "expectation": "x" * 500, "observed": "seen",
                                    "structure": "yes", "verdict": "real", "why": "Clear."})
        assert len(old.expectation) == 300 and old.observed == "seen"
        new = model.model_validate({"kind": "stain_check", "structure": "no", "verdict": "failed",
                                    "why": "Haze."})
        assert new.expectation == "" and new.observed == ""
    assert "(`expectation`)" not in QUESTION and "`why` (one sentence) only" in QUESTION


def test_a_reply_that_runs_on_is_cut_and_one_out_of_budget_says_why():
    """A reply past REPLY_CHAR_CAP characters is cut off rather than paid to
    the output limit; one that hit the limit says whether any answer text was
    written (reasoning that used the budget) -- in the trace and to the model."""
    from spatialagents.wire import ModelResponse

    from plexora.ai.harness import decision

    guard = decision._runaway_guard()
    with pytest.raises(decision._Runaway) as cut:
        for _ in range(decision.REPLY_CHAR_CAP // 100 + 1):
            guard('{"why": "' + "a" * 91 + '"')
    assert cut.value.why == "long" and len(cut.value.text) >= decision.REPLY_CHAR_CAP
    short = decision._runaway_guard()
    short('{"kind": "stain_check", "verdict": "real"}')      # an answer is never cut

    run = object.__new__(GatingRun)
    packet = {"kind": "stain_check", "packet_id": "pk_1"}
    _, long = run._validate(packet, ModelResponse(text="{...", stop_reason="runaway_long", usage=Usage()))
    assert "ran past" in long
    _, thought = run._validate(packet, ModelResponse(text="", stop_reason="max_tokens", usage=Usage()))
    assert "before any answer was written" in thought and "reason briefly" in thought
    _, ran = run._validate(packet, ModelResponse(text='{"why": "aaaa', stop_reason="max_tokens",
                                                 usage=Usage()))
    assert "before the JSON object was finished" in ran
    _, other = run._validate(packet, ModelResponse(text="no", stop_reason="end_turn", usage=Usage()))
    assert other == "the reply was not JSON"
