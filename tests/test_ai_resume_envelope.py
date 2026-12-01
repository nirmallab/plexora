"""Resuming an AutoQC run, and what a run's call envelope is spent on
(LSP35766A, 2026-12-01).

A 32-lane QC run paused `run_envelope_exceeded`: the gateway lets a QC run
make 3 calls per channel + 10 (163 for 51 channels), and 39 of them had gone
on keep-warm pings from idle lanes. Resume then stood still at "resuming":
its lane 0 was told `busy` -- every candidate left waited on packets the
paused run's lane13, lane17 and lane23 still held -- and the scheduler starts
the other lanes only after lane 0's first model call. And had it moved, it
was reattached to the spent gateway run, whose first call is refused.

Pinned here:
- a lane with nothing to call lets the other lanes start (`_release_stagger`);
- keep-warm pings take at most a share of a declared run's calls
  (`_ping_affordable`);
- a resume reattaches only to a gateway run that can take calls; a spent one
  is closed (its hold released) and the resume is quoted afresh.
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from plexora.agent import AgentSession, invoke, registry
from plexora.ai.harness import decision
from plexora.ai.harness.decision import QCOptions, QCRun
from plexora.ai.harness.gateway import GatewayClient, GatewayError, TokenSource
from plexora.ai.harness.trace import TraceStore
from tests.ai_harness_fixtures import FakeGateway
from tests.qc_fixtures import make_qc_project
from tests.test_qc_session import QCOracle, ok, start

FAST = {"map_cell_um": 25.0}


def client(gateway):
    return GatewayClient(gateway.url, tokens=TokenSource("BIOCAI1.test"), sleep=lambda s: None)


def qc_brain(info):
    oracle = QCOracle(info)

    def brain(packet, body):
        if packet is None:                    # a keep-warm ping
            return {"kind": "noop"}
        return oracle.answer(packet, body["context"]["session_id"])
    return brain


@pytest.fixture
def scene(tmp_path):
    registry.discover(["roi", "qc"])
    return make_qc_project(tmp_path, artifacts=("saturation", "fold"))


# -- pieces --------------------------------------------------------------------------


class _Stub:
    """A gateway answering `GET /v1/ai/runs/<id>` with `run`, recording closes."""

    dev = False

    def __init__(self, run=None, fail=False):
        self.run, self.fail, self.finished, self.started = run, fail, [], []

    def json(self, method, path, body=None):
        if self.fail:
            raise GatewayError("no", code="not_found")
        return dict(self.run)

    def finish_run(self, run_id):
        self.finished.append(run_id)
        return {"run_id": run_id, "status": "finished"}


def _paused_row(trace, session_id, reason, *, status="paused", run_id="air_prior"):
    trace.start_run(run_id, "qc", project="p", session_id=session_id)
    trace.update_run(run_id, gateway_run_id="run_1")
    if status != "running":
        trace.finish_run(run_id, status, {"reason": reason})


def _qc_run(tmp_path, gateway, session_id="qs_x"):
    run = QCRun(QCOptions(project="p"), gateway=gateway, trace=TraceStore(tmp_path / "t.sqlite"))
    run.session_id = session_id
    return run


def test_a_lane_with_nothing_to_call_lets_the_other_lanes_start(tmp_path):
    run = _qc_run(tmp_path, _Stub())
    lane = run.lanes[0]
    warmed = []
    lane.on_first_call = lambda: warmed.append(1)
    run._release_stagger(lane)
    run._release_stagger(lane)
    assert warmed == [1] and lane.on_first_call is None


def test_pings_take_at_most_a_share_of_the_runs_calls(tmp_path):
    run = _qc_run(tmp_path, _Stub())
    run.gateway_run = None
    assert run._ping_affordable()                      # undeclared: no envelope to spend
    run.gateway_run = {"run_id": "run_1"}
    assert run._ping_affordable()                      # the envelope not yet told
    run.gateway_run = {"run_id": "run_1", "envelope_calls": 163, "calls": 20}
    assert run._ping_affordable()
    run.keep_warm_pings = 8                            # 5 % of 163
    assert not run._ping_affordable()
    run.keep_warm_pings = 0
    run.gateway_run["calls"] = 140                     # 23 left: within the reserve (15 %)
    assert not run._ping_affordable()
    run.gateway_run = {"run_id": "run_1", "envelope_calls": 13, "calls": 2}
    assert run._ping_affordable()                      # a small run still gets one
    run.keep_warm_pings = 1
    assert not run._ping_affordable()


def test_a_ping_the_envelope_cannot_spare_is_not_sent(tmp_path):
    from spatialagents.wire import ModelRequest, ModelResponse, Usage

    class _Pings:
        dev = False

        def __init__(self):
            self.sent = []

        def messages(self, request, *, idempotency_key, **_):
            self.sent.append(request)
            return ModelResponse(text="", stop_reason="max_tokens", charged_micro=40,
                                 usage=Usage(input_uncached=10, cache_read=12_000, output_tokens=1))

    gateway = _Pings()
    run = _qc_run(tmp_path, gateway)
    lane = run.lanes[0]
    lane.last_request = ModelRequest(capability="vision_judgement", system=[], messages=[],
                                     max_tokens=4096, output_schema={"type": "object"},
                                     context={"feature": "qc"}, task="qc.artifact_inspection")
    lane.last_input_tokens = 12_010
    run.gateway_run = {"run_id": "run_1", "envelope_calls": 163, "calls": 150}
    lane.last_call_at = time.monotonic() - 250
    assert not run._keep_warm(lane) and gateway.sent == []
    run.gateway_run["calls"] = 40
    assert run._keep_warm(lane) and len(gateway.sent) == 1


def test_a_resume_reattaches_to_a_gateway_run_with_calls_left(tmp_path):
    later = time.time() + 3600
    stub = _Stub({"status": "open", "calls": 100, "envelope_calls": 163, "expires_at": later})
    run = _qc_run(tmp_path, stub)
    _paused_row(run.trace, "qs_x", "insufficient_credits")
    assert run._open_gateway_run() == {"run_id": "run_1"}
    assert stub.finished == [] and not getattr(run, "spent_run", None)


@pytest.mark.parametrize("told", [
    {"status": "open", "calls": 163, "envelope_calls": 163},          # every call spent
    {"status": "closed", "calls": 20, "envelope_calls": 163},         # closed
    {"status": "open", "calls": 20, "envelope_calls": 163, "expires_at": 1},   # out of time
])
def test_a_resume_closes_a_spent_gateway_run_instead_of_reattaching(tmp_path, told):
    stub = _Stub({"expires_at": time.time() + 3600, **told})
    run = _qc_run(tmp_path, stub)
    _paused_row(run.trace, "qs_x", "run_envelope_exceeded")
    assert run._open_gateway_run() is None
    assert stub.finished == ["run_1"] and run.spent_run == "run_1"


def test_without_the_gateways_word_the_pause_reason_decides(tmp_path):
    stub = _Stub(fail=True)
    run = _qc_run(tmp_path, stub)
    _paused_row(run.trace, "qs_x", "run_envelope_exceeded")
    assert run._open_gateway_run() is None and stub.finished == ["run_1"]

    stub = _Stub(fail=True)
    run = _qc_run(tmp_path, stub, session_id="qs_y")
    _paused_row(run.trace, "qs_y", "insufficient_credits", run_id="air_prior_y")
    assert run._open_gateway_run() == {"run_id": "run_1"} and stub.finished == []


def test_a_run_cut_off_by_a_restart_is_resumed_like_a_paused_one(tmp_path):
    """Its trace row still says `running`, its job is gone: its gateway run
    was never closed, and is checked like a paused run's."""
    stub = _Stub({"status": "open", "calls": 163, "envelope_calls": 163,
                  "expires_at": time.time() + 3600})
    run = _qc_run(tmp_path, stub)
    _paused_row(run.trace, "qs_x", None, status="running", run_id="air_gone")
    assert run._open_gateway_run() is None and stub.finished == ["run_1"]


def test_a_cut_off_resume_of_a_spent_run_is_known_spent_without_the_gateway(tmp_path):
    """The LSP35766A case: a run paused `run_envelope_exceeded`; its resume
    reattached to the same gateway run and was cut off by a restart, leaving
    no reason of its own. With the gateway not saying, the earlier pause on
    that gateway run does."""
    stub = _Stub(fail=True)
    run = _qc_run(tmp_path, stub)
    _paused_row(run.trace, "qs_x", "run_envelope_exceeded", run_id="air_first")
    time.sleep(0.01)
    _paused_row(run.trace, "qs_x", None, status="running", run_id="air_resume")
    assert run._open_gateway_run() is None
    assert stub.finished == ["run_1"] and run.spent_run == "run_1"


# -- end to end ---------------------------------------------------------------------------


@pytest.mark.pro
def test_a_resume_after_the_envelope_is_spent_is_quoted_afresh_and_finishes(scene, tmp_path):
    with FakeGateway(qc_brain(scene)) as gateway:
        trace = TraceStore(tmp_path / "trace.sqlite")
        original = gateway._messages

        def envelope_of_two(handler, body):
            run = gateway.runs.get((body.get("context") or {}).get("run_id") or "")
            if run is not None and run["run_id"] == "run_1" and run["calls"] >= 2:
                return handler._json(402, {"error": {"code": "run_envelope_exceeded",
                                                     "message": "This run has used every call "
                                                                "its quote pays for."}})
            return original(handler, body)
        gateway._messages = envelope_of_two
        first = QCRun(QCOptions(project="qcsynth", start_options=dict(FAST)),
                      gateway=client(gateway), trace=trace).run()
        assert first["status"] == "paused" and first["reason"] == "run_envelope_exceeded"
        assert gateway.runs["run_1"]["status"] == "open"

        events = []
        second = QCRun(QCOptions(project="qcsynth", resume_session=first["session_id"]),
                       gateway=client(gateway), trace=trace, on_event=events.append).run()
    assert second["status"] == "done", second
    # The spent run was closed (its hold back in the wallet), and the rest
    # quoted afresh, for the session's channels, and finished.
    assert gateway.runs["run_1"]["status"] == "finished"
    assert gateway.runs["run_2"]["status"] == "finished"
    assert gateway.runs["run_2"]["units"] == len(scene["channels"])
    resumed = [c for c in gateway.calls if c.get("packet_id")][2:]
    assert resumed and all(c["body"]["context"]["run_id"] == "run_2" for c in resumed)
    quoted = [e for e in events if e["event"] == "quoted"]
    assert quoted and quoted[0]["run"] == "run_2" and quoted[0]["replaces"] == "run_1"


@pytest.mark.pro
def test_a_resume_whose_first_lane_is_busy_starts_the_others(scene, tmp_path):
    """Packets held by lane1..lane6 of a run that stopped, lane 0 told busy:
    the state the resumed LSP35766A run never left."""
    session = AgentSession()
    started = start(session)
    session_id = started["session_id"]
    held = 0
    for i in range(1, 8):
        out = ok(invoke(session, "qc_next", {"session_id": session_id, "wait_s": 0,
                                             "reader": f"lane{i}", "parallel": 8}))
        if out["state"] != "decision":
            break
        held += 1
    lane0 = ok(invoke(session, "qc_next", {"session_id": session_id, "wait_s": 0, "parallel": 8}))
    assert held >= 1 and lane0["state"] == "busy", (held, lane0["state"])

    outcome = {}
    with FakeGateway(qc_brain(scene)) as gateway:
        trace = TraceStore(tmp_path / "trace.sqlite")

        def resume():
            outcome["summary"] = QCRun(
                QCOptions(project="qcsynth", resume_session=session_id, parallel_markers=8),
                gateway=client(gateway), trace=trace).run()
        worker = threading.Thread(target=resume, daemon=True)
        worker.start()
        worker.join(240)
        if worker.is_alive():
            invoke(AgentSession(), "qc_session_status", {"session_id": session_id, "pause": True})
            pytest.fail("the resumed run stood still: its lanes were never started")
    summary = outcome["summary"]
    assert summary["status"] == "done", summary
    assert summary["model_calls"] >= held
