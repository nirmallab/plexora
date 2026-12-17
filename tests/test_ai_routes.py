"""`/ai/v1` and the `ai.*` capabilities: Plexora AI runs inside the server.

The gateway is `FakeGateway`, reached the way the app reaches the real one
(`BIOCOGNIA_AI_GATEWAY`, `BIOCOGNIA_AI_TOKEN`); the model is the scripted oracle
of each workflow's session tests. What is pinned: the routes are guarded by
the `ai` entitlement and this machine; a run started over HTTP is an
`ai.run_session` job that drives a real session to the end, with receipts in
the audit log; an open tab hears the session's events and the harness's own
(the quote, usage per packet, a pause for credit with what to resume); a
credit pause resumes over HTTP; the balance carries the estimate the panel
shows before a start; control pauses and stops the run's session.
"""

import json

import pytest

import plexora
from plexora.agent import AgentSession, invoke, jobs, registry
from plexora.agent.errors import AgentError
from plexora.server.models import viewer_sessions as vs
from tests.ai_harness_fixtures import FakeGateway
from tests.qc_fixtures import make_qc_project
from tests.test_qc_session import QCOracle, rois_of

FAST = {"map_cell_um": 25.0}


@pytest.fixture
def client():
    vs._reset_for_tests()
    with plexora.app.test_client() as test_client:
        yield test_client
    vs._reset_for_tests()


@pytest.fixture
def scene(tmp_path):
    registry.discover(["roi", "qc"])
    return make_qc_project(tmp_path, artifacts=("saturation", "fold"))


@pytest.fixture
def gateway(scene, monkeypatch):
    oracle = QCOracle(scene)

    def brain(packet, body):
        return oracle.answer(packet, body["context"]["session_id"])

    with FakeGateway(brain) as fake:
        monkeypatch.setenv("BIOCOGNIA_AI_GATEWAY", fake.url)
        monkeypatch.setenv("BIOCOGNIA_AI_TOKEN", "BIOCAI1.test")
        monkeypatch.delenv("BIOCOGNIA_AI_DEV", raising=False)
        yield fake


def _tab(client, project="qcsynth"):
    answer = client.post("/agent/v1/viewer/sessions", json={"project": project, "client": "browser"})
    return answer.get_json()["session"]["view_id"]


def _events(client, view_id):
    polled = client.get(f"/agent/v1/viewer/sessions/{view_id}/commands?after=0&after_event=0&wait=0")
    return [e for e in polled.get_json()["events"] if str(e["kind"]).endswith(".session")]


def _start(client, **body):
    answer = client.post("/ai/v1/runs", json={"kind": "qc", "project": "qcsynth", "start_options": FAST,
                                              **body})
    assert answer.status_code == 201, answer.get_json()
    return answer.get_json()


# -- the guards ----------------------------------------------------------------------------


def test_every_route_needs_the_ai_entitlement(client):
    for method, path in (("post", "/ai/v1/runs"), ("get", "/ai/v1/runs"), ("get", "/ai/v1/runs/air_x"),
                         ("post", "/ai/v1/runs/air_x/control"), ("get", "/ai/v1/balance"),
                         ("get", "/ai/v1/resumable?project=x")):
        answer = getattr(client, method)(path, json={} if method == "post" else None)
        assert answer.status_code == 403, (path, answer.status_code)
        body = answer.get_json()
        assert body["success"] is False and "ai" in json.dumps(body)


@pytest.mark.pro
def test_a_neighbour_on_the_network_is_refused(client):
    answer = client.get("/ai/v1/runs", environ_base={"REMOTE_ADDR": "10.1.2.3"})
    assert answer.status_code == 403
    assert "this machine" in answer.get_json()["error"]


def test_the_ai_capabilities_are_registered_pro_and_the_run_is_a_job():
    registry.register_core()
    described = {d["name"]: d for d in registry.describe()}
    for name in ("ai.run_session", "ai.run_status", "ai.run_control", "ai.balance"):
        assert described[name]["entitlement"] == "ai" and described[name]["plan"] == "pro", name
    assert described["ai.run_session"]["execution"] == "job"
    assert described["ai.run_session"]["permission"] == "reversible_write"
    assert described["ai.run_status"]["permission"] == "read"
    refused = invoke(AgentSession(), "ai_run_status", {})
    assert not refused["ok"] and refused["error"]["code"] == "license_required"


@pytest.mark.pro
def test_an_unknown_run_is_invalid_input():
    registry.register_core()
    answer = invoke(AgentSession(), "ai_run_status", {"run_id": "air_000000000000"})
    assert not answer["ok"] and answer["error"]["code"] == "invalid_input"


# -- runs ----------------------------------------------------------------------------------


@pytest.mark.pro
def test_the_balance_carries_an_estimate_for_the_open_project(client, gateway, scene):
    body = client.get("/ai/v1/balance?project=qcsynth&kind=qc").get_json()
    assert body["success"] and body["available_micro"] == gateway.credits
    estimate = body["estimates"]["qc"]
    assert estimate["unit"] == "channel" and estimate["units"] == len(scene["channels"])
    assert estimate["credits"] == 12 * len(scene["channels"]) and estimate["affordable"]
    # The estimate is the run's quote, a ceiling, from the organisation's one
    # wallet: what a conversation repeats to the person.
    assert "up to that many credits" in body["charging"]
    assert "never more than the quote" in body["charging"]
    both = client.get("/ai/v1/balance?project=qcsynth").get_json()["estimates"]
    assert set(both) == {"gating", "contrast", "qc", "qc_gating"} and both["gating"]["unit"] == "marker"
    # QC then gating in one run: both quotes together, counted in markers.
    together = both["qc_gating"]
    assert together["credits"] == both["qc"]["credits"] + both["gating"]["credits"]
    assert together["units"] == both["gating"]["units"] and together["unit"] == "marker"
    assert together["channels_checked"] == both["qc"]["units"]
    alone = client.get("/ai/v1/balance?project=qcsynth&kind=qc_gating").get_json()["estimates"]
    assert set(alone) == {"qc_gating"} and alone["qc_gating"]["credits"] == together["credits"]
    picked = client.get("/ai/v1/balance?project=qcsynth&kind=qc&channels=DAPI,CD3").get_json()
    assert picked["estimates"]["qc"]["units"] == 2


@pytest.mark.pro
def test_an_estimate_adds_the_gateways_once_per_run_part(client, gateway, scene, monkeypatch):
    """The gateway quotes a run its once-per-run part (a panel's planning and
    partner review; QC's visual pass and final review) plus each unit
    (biocognia-platform catalog.quoteMicro, 2026-12-02): runs went past an
    estimate of units alone. The launcher's estimate is that quote, so a run
    fits within what the user was shown; a gateway without the part adds none."""
    from plexora.ai.harness.gateway import GatewayClient

    real = GatewayClient.pricing

    def with_base(self):
        prices = real(self)
        for name, base in (("gating", 40), ("qc", 20)):
            prices["features"][name]["base_credits"] = base
        return prices

    plain = client.get("/ai/v1/balance?project=qcsynth").get_json()
    monkeypatch.setattr(GatewayClient, "pricing", with_base)
    body = client.get("/ai/v1/balance?project=qcsynth").get_json()
    estimates = body["estimates"]
    assert body["features"]["gating"]["base_credits"] == 40
    channels = len(scene["channels"])
    assert estimates["qc"]["credits"] == 20 + 12 * channels == plain["estimates"]["qc"]["credits"] + 20
    for kind, per in (("gating", 25), ("contrast", 25)):
        units = estimates[kind]["units"]
        assert estimates[kind]["credits"] == (40 + per * units if units else 0), (kind, estimates[kind])
    assert estimates["qc_gating"]["credits"] == estimates["qc"]["credits"] + estimates["gating"]["credits"]


@pytest.mark.pro
def test_a_run_started_over_http_qcs_the_image_and_the_tab_hears_it(client, gateway, scene):
    view = _tab(client)
    started = _start(client)
    assert started["run_id"] == "air_" + started["job_id"].removeprefix("job_")
    jobs.drain(240)
    run = client.get(f"/ai/v1/runs/{started['run_id']}").get_json()
    assert run["success"] and run["status"] == "done", run
    assert run["kind"] == "qc" and run["session_id"].startswith("qs")
    assert run["usage"]["model_calls"] == len(gateway.calls) > 0
    assert run["usage"]["verdicts"].get("miss", 0) == 0
    assert 0 < run["usage"]["cache_read_share"] <= 1
    assert run["job"]["status"] == "done"
    assert gateway.runs["run_1"]["feature"] == "qc" and gateway.runs["run_1"]["status"] == "finished"
    assert rois_of(AgentSession())
    # The same run by its job id, and in the list.
    assert client.get(f"/ai/v1/runs/{started['job_id']}").get_json()["run_id"] == started["run_id"]
    listed = client.get("/ai/v1/runs").get_json()["runs"]
    assert started["run_id"] in [r["run_id"] for r in listed]

    events = _events(client, view)
    names = [e["payload"]["event"] for e in events]
    assert "started" in names and "issued" in names and "finished" in names       # the session's own
    assert "ai_run" in names and "ai_usage" in names and "ai_finished" in names    # the harness's
    usage = [e["payload"] for e in events if e["payload"]["event"] == "ai_usage"]
    # Packets answered together are told in either order: the count is the
    # highest one heard, and the finished event carries it.
    assert max(u["usage"]["packets"] for u in usage) == run["summary"]["packets"]
    finished = [e["payload"] for e in events if e["payload"]["event"] == "ai_finished"]
    assert finished[-1]["usage"]["packets"] == run["summary"]["packets"]
    assert all(e["kind"] == "qc.session" and e["payload"]["control"]["url"].endswith("/control")
               for e in events)
    quoted = next(e["payload"] for e in events if e["payload"]["event"] == "ai_run")
    assert quoted["quote_credits"] == 12 * len(scene["channels"])

    # Receipts: the run's operation and the session's writes are in the audit.
    from plexora.agent.audit import AuditLog

    lines = [line for line in AuditLog().tail(500) if line.get("capability")]
    capabilities = {line["capability"] for line in lines}
    assert "ai.run_session" in capabilities and "qc.session_start" in capabilities


@pytest.mark.pro
def test_a_credit_pause_tells_the_tab_and_resumes_over_http(client, gateway):
    view = _tab(client)
    original = gateway._messages

    def broke_after_one(handler, body):
        if len(gateway.calls) >= 1 and not getattr(gateway, "topped_up", False):
            return handler._json(402, {"error": {"code": "insufficient_credits", "message": "top up",
                                                 "details": {"top_up_url": "https://example.test/top"}}})
        return original(handler, body)
    gateway._messages = broke_after_one
    started = _start(client)
    jobs.drain(240)
    run = client.get(f"/ai/v1/runs/{started['run_id']}").get_json()
    assert run["status"] == "paused" and run["reason"] == "insufficient_credits", run
    paused = [e["payload"] for e in _events(client, view) if e["payload"]["event"] == "ai_paused"]
    assert paused and paused[0]["reason"] == "insufficient_credits"
    assert paused[0]["top_up_url"] == "https://example.test/top"
    assert paused[0]["resume"] == {"kind": "qc", "project": "qcsynth", "resume_session": run["session_id"]}

    # Control reaches the paused session: still paused, then a stop and back.
    controlled = client.post(f"/ai/v1/runs/{started['run_id']}/control", json={"action": "pause"})
    assert controlled.status_code == 200 and controlled.get_json()["control"]["paused"] is True
    assert client.post(f"/ai/v1/runs/{started['run_id']}/control",
                       json={"action": "jump"}).status_code == 400

    gateway.topped_up = True
    resumed = _start(client, **paused[0]["resume"])
    jobs.drain(240)
    second = client.get(f"/ai/v1/runs/{resumed['run_id']}").get_json()
    assert second["status"] == "done", second
    assert second["session_id"] == run["session_id"] and len(gateway.runs) == 1
    assert gateway.runs["run_1"]["status"] == "finished"

    # The card goes on from what the session had spent, not from zero: the
    # resume says the first run's total at once, and every later count adds
    # this run's to it (its own `charged_*` stay the run's, for billing).
    first = run["usage"]
    events = [e["payload"] for e in _events(client, view)]
    told = next(e for e in events if e["event"] == "ai_run" and e.get("resumed"))
    assert told["usage"]["session_charged_micro"] == first["charged_micro"] > 0
    assert told["usage"]["session_packets"] >= 1 and told["usage"]["packets"] == 0
    last = [e for e in events if e["event"] == "ai_usage" and e.get("run_id") == resumed["run_id"]][-1]["usage"]
    assert last["session_charged_micro"] == first["charged_micro"] + last["charged_micro"]
    assert last["session_packets"] == told["usage"]["session_packets"] + last["packets"]


@pytest.mark.pro
def test_a_session_that_stopped_part_way_is_offered_back_until_it_is_finished(client, gateway):
    """The launcher's "Continue where it stopped": a run that ended before its
    session did (here a credit pause; equally Plexora closing mid-run) is
    listed with what resumes it, and once resumed to the end, nothing is."""
    assert client.get("/ai/v1/resumable?project=qcsynth").get_json()["resumable"] == []
    original = gateway._messages

    def broke_after_one(handler, body):
        if len(gateway.calls) >= 1 and not getattr(gateway, "topped_up", False):
            return handler._json(402, {"error": {"code": "insufficient_credits", "message": "top up"}})
        return original(handler, body)
    gateway._messages = broke_after_one
    started = _start(client)
    jobs.drain(240)
    run = client.get(f"/ai/v1/runs/{started['run_id']}").get_json()
    assert run["status"] == "paused", run

    offered = client.get("/ai/v1/resumable?project=qcsynth").get_json()
    assert offered["success"] and len(offered["resumable"]) == 1
    entry = offered["resumable"][0]
    assert entry["kind"] == "qc" and entry["session_id"] == run["session_id"]
    assert entry["status"] == "paused" and entry["reason"] == "insufficient_credits"
    assert entry["progress"]["units_total"] > 0
    assert entry["resume"] == {"kind": "qc", "project": "qcsynth", "resume_session": run["session_id"]}
    # A project that is not one, or none, is a refusal.
    assert client.get("/ai/v1/resumable?project=elsewhere").status_code == 404
    assert client.get("/ai/v1/resumable").status_code == 400

    gateway.topped_up = True
    resumed = _start(client, **entry["resume"])
    jobs.drain(240)
    assert client.get(f"/ai/v1/runs/{resumed['run_id']}").get_json()["status"] == "done"
    assert client.get("/ai/v1/resumable?project=qcsynth").get_json()["resumable"] == []


@pytest.mark.pro
def test_a_run_cut_off_by_a_restart_is_offered_and_a_live_one_is_not(monkeypatch):
    """A row left `running` is Plexora closing mid-run when its job is no
    longer alive (offered, `interrupted`), and the agent panel's to show while
    it is (not offered)."""
    from plexora.ai.harness import capabilities as caps

    rows = [{"run_id": "air_aaa", "kind": "gating", "project": "p", "session_id": "gs_1",
             "status": "running", "started_at": 2.0, "finished_at": None, "summary_json": None}]

    class Trace:
        def runs(self, limit=20):
            return rows

    class Store:
        def exists(self, session_id):
            return True

        def load(self, session_id):
            return {"state": "deciding", "units": {"m1": {"state": "accepted"}, "m2": {"state": "pending"}}}

        def control(self, session_id):
            return {}

    from plexora.plugins.gating.server.autogate import engine

    monkeypatch.setattr(engine, "store", lambda: Store())
    states = {"job_aaa": {"status": "interrupted",
                          "error": {"message": "the process running this job stopped"}}}
    monkeypatch.setattr(jobs, "store", lambda: type("J", (), {"get": lambda s, j: states.get(j)})())
    offered = caps.resumable_sessions("p", trace=Trace())
    assert [o["status"] for o in offered] == ["interrupted"]
    assert offered[0]["progress"]["units_done"] == 1 and offered[0]["progress"]["units_total"] == 2
    assert "stopped" in offered[0]["reason"]
    states["job_aaa"] = {"status": "running"}
    assert caps.resumable_sessions("p", trace=Trace()) == []
    # A finished session is never offered, whatever its last run said.
    states["job_aaa"] = {"status": "interrupted"}
    monkeypatch.setattr(Store, "load", lambda self, s: {"state": "done", "units": {}})
    assert caps.resumable_sessions("p", trace=Trace()) == []


@pytest.mark.pro
def test_a_running_run_carries_the_snapshot_a_reloaded_tab_rebuilds_its_card_from(client, gateway):
    original = gateway._messages
    seen = {}

    def look_mid_run(handler, body):
        if not seen:
            other = plexora.app.test_client()        # the reloaded tab, while a model call is out
            runs = other.get("/ai/v1/runs").get_json()["runs"]
            seen.update(other.get(f"/ai/v1/runs/{runs[0]['run_id']}").get_json())
        return original(handler, body)
    gateway._messages = look_mid_run
    started = _start(client)
    jobs.drain(240)
    assert seen["status"] == "running", seen
    live = seen["session"]
    assert live["session_id"] == seen["session_id"]
    assert live["control"]["url"].endswith(f"agent_session/{seen['session_id']}/control")
    assert live["phase"] and live["paused"] is False and live["stopped"] is False
    # Whether this tab is the one mirrored into, and who paused it.
    assert "viewer_attached" in live and "view_id" in live and "paused_by" in live
    assert live["progress"]["units_total"] > 0 and live["progress"]["by_type"]["channel"]["total"] > 0
    done = client.get(f"/ai/v1/runs/{started['run_id']}").get_json()
    assert "session" not in done                     # only a running run has one


@pytest.mark.pro
def test_stop_through_control_ends_the_session_at_its_next_packet(client, gateway):
    original = gateway._messages
    state = {"stopped": False}

    def stop_on_second(handler, body):
        if len(gateway.calls) == 1 and not state["stopped"]:
            state["stopped"] = True
            other = plexora.app.test_client()        # the user, from another thread
            runs = other.get("/ai/v1/runs").get_json()["runs"]
            answer = other.post(f"/ai/v1/runs/{runs[0]['run_id']}/control", json={"action": "stop"})
            assert answer.status_code == 200, answer.get_json()
            assert answer.get_json()["control"]["stopped"] is True
        return original(handler, body)
    gateway._messages = stop_on_second
    started = _start(client, parallel_markers=1)
    jobs.drain(240)
    run = client.get(f"/ai/v1/runs/{started['run_id']}").get_json()
    assert state["stopped"] and run["status"] == "stopped", run
    assert len(gateway.calls) == 2, [c["packet_id"] for c in gateway.calls]


@pytest.mark.pro
def test_a_stop_with_several_looks_out_asks_nothing_issued_after_it(client, gateway):
    """With lanes, the looks already out when the user stops may still reach
    the model (a reply streaming is cut); no packet the session would have
    issued after the stop ever does, and the run ends stopped."""
    from plexora.plugins.qc.server.engine import store

    original = gateway._messages
    state = {"stopped": False, "issued": None}

    def stop_on_second(handler, body):
        if len(gateway.calls) == 1 and not state["stopped"]:
            state["stopped"] = True
            other = plexora.app.test_client()
            runs = other.get("/ai/v1/runs").get_json()["runs"]
            answer = other.post(f"/ai/v1/runs/{runs[0]['run_id']}/control", json={"action": "stop"})
            assert answer.status_code == 200, answer.get_json()
            # Under the session's lock: a packet another lane is issuing at
            # this moment is counted once it is saved.
            st = store()
            with st.lock(runs[0]["session_id"]):
                state["issued"] = int(st.load(runs[0]["session_id"]).get("packet_seq") or 0)
        return original(handler, body)
    gateway._messages = stop_on_second
    started = _start(client, parallel_markers=4)
    jobs.drain(240)
    run = client.get(f"/ai/v1/runs/{started['run_id']}").get_json()
    assert state["stopped"] and run["status"] == "stopped", run
    asked = [int(c["packet_id"].split("_")[1]) for c in gateway.calls if c.get("packet_id")]
    assert asked and max(asked) <= state["issued"], (asked, state["issued"])


def test_the_harness_tells_a_tab_on_any_image_of_a_dataset_session(client):
    """A dataset's session is followed in whichever of its images the tab
    shows: the harness's own events (`ai_usage`, `ai_paused`, `ai_finished`)
    reach a tab switched to another image than the run was launched from,
    as the session's own events do -- and the launching tab still hears them."""
    from types import SimpleNamespace

    from plexora.ai.harness import capabilities
    from plexora.plugins.gating.server.autogate import engine

    engine.store().create({"session_id": "gs_relay", "images": ["img_a", "img_b"]})
    launched, switched, elsewhere = _tab(client, "img_a"), _tab(client, "img_b"), _tab(client, "img_c")
    call = SimpleNamespace(notify=vs.publish, job={"job_id": "job_relay"},
                           progress=lambda *args: None)
    relay = capabilities._Relay(call, capabilities.RunInput(kind="gating", project="img_a"))
    relay({"event": "answered", "session_id": "gs_relay", "usage": {"packets": 1}})
    relay({"event": "finished", "session_id": "gs_relay", "status": "done", "usage": {"packets": 1}})
    for view in (launched, switched):
        events = [e["payload"] for e in _events(client, view)]
        assert [e["event"] for e in events] == ["ai_usage", "ai_finished"], view
        assert events[-1]["session_id"] == "gs_relay" and events[-1]["status"] == "done"
        assert events[-1]["resume"]["project"] == "img_a"
    assert _events(client, elsewhere) == []


@pytest.mark.pro
def test_a_gating_run_over_http_gates_every_marker(client, tmp_path, monkeypatch):
    from tests.autogate_fixtures import make_gating_project
    from tests.test_gating_session import Oracle

    registry.discover(["gating"])
    info = make_gating_project(tmp_path, markers=("CD3", "CD8"))
    oracle = Oracle(info)
    with FakeGateway(lambda packet, body: oracle.answer(packet)) as fake:
        monkeypatch.setenv("BIOCOGNIA_AI_GATEWAY", fake.url)
        monkeypatch.setenv("BIOCOGNIA_AI_TOKEN", "BIOCAI1.test")
        estimate = client.get("/ai/v1/balance?project=gsynth&kind=gating").get_json()["estimates"]
        units = estimate["gating"]["units"]
        assert units >= 2 and estimate["gating"]["credits"] == 25 * units
        answer = client.post("/ai/v1/runs", json={"kind": "gating", "datasource": "gsynth"})
        assert answer.status_code == 201, answer.get_json()
        jobs.drain(240)
        run = client.get(f"/ai/v1/runs/{answer.get_json()['run_id']}").get_json()
    assert run["status"] == "done", run
    assert fake.runs["run_1"]["feature"] == "gating", fake.runs
    assert fake.runs["run_1"]["units"] == units, (units, fake.runs)
    status = invoke(AgentSession(), "gating_session_status",
                    {"detail": "full", "session_id": run["session_id"]})
    states = {u["marker"]: u["state"] for u in status["result"]["units"]}
    assert all(s in ("accepted", "accepted_low_confidence") for s in states.values()), states


@pytest.mark.pro
@pytest.mark.parametrize("reached", [(None, None), ("running", "running"), ("done", "done")])
def test_stopping_a_run_with_no_session_says_so_when_the_cancel_reached_nothing(
        tmp_path, monkeypatch, reached):
    """A run still at its set-up is stopped by cancelling its job. When that
    job is gone, finished or running in another process the cancel reaches
    nothing, and the answer must not claim `stopped` (audit lead ai-mcp-5)."""
    from plexora.ai.harness import trace as trace_mod

    registry.register_core()
    store = trace_mod.TraceStore(tmp_path / "t.sqlite")
    store.start_run("air_aaaaaaaaaaaa", "gating", project="p", session_id=None)
    monkeypatch.setattr(trace_mod, "TraceStore", lambda *a, **k: store)
    asked = []

    class Jobs:
        def cancel(self, job_id):
            asked.append(job_id)
            return reached

    monkeypatch.setattr(jobs, "store", lambda: Jobs())
    answer = invoke(AgentSession(), "ai_run_control", {"run_id": "air_aaaaaaaaaaaa", "action": "stop"})
    assert asked == ["job_aaaaaaaaaaaa"]
    assert not answer["ok"] and answer["error"]["code"] == "conflict", answer

    asked.clear()
    reached = ("running", "cancelling")
    monkeypatch.setattr(jobs, "store", lambda: type("J", (), {"cancel": lambda s, j: reached})())
    answer = invoke(AgentSession(), "ai_run_control", {"run_id": "air_aaaaaaaaaaaa", "action": "stop"})
    assert answer["ok"] and answer["result"]["control"]["stopped"] is True, answer


def test_a_qc_gating_run_qcs_first_and_gates_only_once_qc_is_done(monkeypatch):
    from types import SimpleNamespace

    from plexora.ai.harness import capabilities as caps

    ran = []

    def one(call, inp, gateway, run_id):
        ran.append((inp.kind, run_id, inp.context, dict(inp.start_options or {})))
        status = outcome.get(inp.kind, "done")
        return {"status": status, "charged_credits": 10.0 if inp.kind == "qc" else 25.5}, \
            SimpleNamespace(job_id="job_x")

    monkeypatch.setattr(caps, "_run_one", one)
    monkeypatch.setattr(caps, "_gateway", lambda dev: object())
    call = SimpleNamespace(job={"job_id": "job_x"})
    inp = caps.RunInput(kind="qc_gating", project="p", context="colorectal cancer",
                        start_options={"mirror": True, "view_id": "v1", "markers_without_channel": "skip"})
    outcome = {}
    out = caps.run_session(call, inp)
    assert [r[0] for r in ran] == ["qc", "gating"]
    assert ran[0][1] == "air_x" and ran[1][1] == "air_x_gating"
    # The note is gating's; QC takes only the launcher's shared options.
    assert ran[0][2] is None and ran[1][2] == "colorectal cancer"
    assert ran[0][3] == {"mirror": True, "view_id": "v1"} and "markers_without_channel" in ran[1][3]
    assert out["qc"]["status"] == "done" and out["gating"]["status"] == "done"
    assert out["charged_credits"] == 35.5
    # QC that did not finish: gating never starts.
    ran.clear()
    outcome = {"qc": "paused"}
    out = caps.run_session(call, inp)
    assert [r[0] for r in ran] == ["qc"] and out["gating"] is None and "gating did not start" in out["reason"]
    with pytest.raises(AgentError):
        caps.run_session(call, inp.model_copy(update={"resume_session": "qs_1"}))
