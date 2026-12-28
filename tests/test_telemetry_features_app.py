"""AI chat and sessions, licensing, tutorials: what each counts, once, and that
no code, key, message, tutorial or account is in it. And the website's half of
the account link (plexora/browser/account.py)."""

import json
import types

import pytest

import plexora
from plexora.agent.policy import Policy
from plexora.ai.harness import usage as ai_usage
from plexora.server import licence_usage
from tests.ai_harness_fixtures import FakeGateway, Reply
from tests.test_ai_chat import _destructive_brain, caps, make_runner, scripted  # noqa: F401 - fixture


@pytest.fixture()
def on(telemetry_enabled, monkeypatch):
    t, _fake = telemetry_enabled
    monkeypatch.setenv("PLEXORA_TELEMETRY", "standard")
    t.start(plexora.app, "terminal", upload=False)
    for module in (ai_usage, licence_usage):
        module._reset_for_tests()
    yield t
    for module in (ai_usage, licence_usage):
        module._reset_for_tests()


def rows(t, event):
    t.sync()
    t.sync()
    counters, records = t.queue.snapshot(limit=100000)
    return ([(json.loads(row[3]), row[5]) for row in counters if row[1] == event]
            + [(json.loads(row[-2]), 1) for row in records if row[-3] == event])


def uses(t, feature):
    return sum(n for dims, n in rows(t, "feature.use") if dims["feature"] == feature)


def runs(t, feature):
    return [dims["outcome"] for dims, n in rows(t, "feature.run") for _ in range(n) if dims["feature"] == feature]


def frictions(t):
    return sorted((d["feature"], d["kind"]) for d, n in rows(t, "feature.friction") for _ in range(n))


def moves(t, flow):
    return sorted((d["from"], d["to"], n) for d, n in rows(t, "feature.flow") if d["flow"] == flow)


def told(t):
    return sorted((d["algorithm"], d["outcome"], d["reason"]) for d, _n in rows(t, "algorithm.decision"))


@pytest.fixture()
def client():
    with plexora.app.test_client() as c:
        yield c


# -- Plexora AI ----------------------------------------------------------------------------


def events_of(runner, text, on_event=None):
    """One turn as the service runs it: every event recorded in the conversation."""
    cid = runner.conversation_id

    def record(event):
        runner.store.append_event(cid, event)
        if on_event:
            on_event(event)

    runner.run_turn(text, (), record)
    runner.store.append_event(cid, {"event": "turn_finished", "state": "idle"})


def test_a_turn_is_one_run_and_its_tools_came_from_the_app(caps, tmp_path, on):  # noqa: F811
    brain = scripted(Reply("", [{"name": "tc_read", "input": {"key": "SECRET"}}]), Reply("done"))
    with FakeGateway(brain) as gateway:
        runner, _store = make_runner(gateway, tmp_path)
        events_of(runner, "What is SECRET?")
    assert runs(on, "ai.chat.turn") == ["ok"]
    transports = {d["transport"] for d, _n in rows(on, "capability.summary") if "transport" in d}
    assert transports == {"web"}, transports
    assert on.call_source.get() is None
    assert "SECRET" not in json.dumps([rows(on, e) for e in ("feature.run", "feature.use", "capability.summary")])


@pytest.mark.parametrize("approve", [True, False])
def test_an_approval_is_one_gesture_and_one_decision(caps, tmp_path, on, approve):  # noqa: F811
    from spatialagents.approvals import decide

    with FakeGateway(_destructive_brain()) as gateway:
        runner, store = make_runner(gateway, tmp_path)

        def answer(event):
            if event["event"] == "approval_requested":
                decide(store, runner.conversation_id, event["approval_id"], approve)

        events_of(runner, "delete region 3", on_event=answer)
    assert (uses(on, "ai.action.approve"), uses(on, "ai.action.deny")) == ((1, 0) if approve else (0, 1))
    assert told(on) == [("ai.action", "accepted", "approved") if approve else ("ai.action", "rejected", "denied")]
    assert runs(on, "ai.chat.turn") == ["ok"]


def test_a_stopped_turn_is_cancelled_and_one_without_credit_is_refused(caps, tmp_path, on):  # noqa: F811
    from plexora.ai.harness.conversations import ChatService

    with FakeGateway(_destructive_brain()) as gateway:
        runner, store = make_runner(gateway, tmp_path / "a")
        events_of(runner, "delete", on_event=lambda e: e["event"] == "approval_requested" and
                  ChatService(store).control(runner.conversation_id, "stop"))
    assert runs(on, "ai.chat.turn") == ["cancelled"]
    assert uses(on, "ai.action.deny") == 0, "a stop answers no approval"
    with FakeGateway(scripted(Reply("hi"))) as gateway:
        runner, _store = make_runner(gateway, tmp_path / "b")
        gateway.fail_with = [(402, "insufficient_credits")]
        events_of(runner, "hello")
    assert sorted(runs(on, "ai.chat.turn")) == ["cancelled", "refused"]


def test_an_undone_action_is_an_undo(on):
    ai_usage.event("c1", {"event": "undone", "operation_id": "op_SECRET"})
    assert uses(on, "ai.action.undo") == 1 and frictions(on) == [("ai.action.approve", "undo")]
    assert told(on) == [("ai.action", "reverted", "undone")]


@pytest.mark.parametrize("summary,outcome", [
    ({"status": "done"}, "ok"), ({"status": "failed", "reason": "boom"}, "failed"),
    ({"status": "paused", "reason": "insufficient_credits"}, "refused"),
    ({"status": "stopped", "reason": "cancelled"}, "cancelled")])
def test_a_session_ends_as_one_run(monkeypatch, on, summary, outcome):
    from plexora.ai.harness import capabilities, decision

    monkeypatch.setitem(decision.RUNS, "contrast",
                        lambda *a, **k: types.SimpleNamespace(run=lambda: dict(summary)))
    monkeypatch.setattr(capabilities, "_Relay", lambda call, inp: types.SimpleNamespace(job_id="j"))
    call = types.SimpleNamespace(session=None, policy=Policy(), audit=None, link=None, notify=None,
                                 check_cancelled=lambda: None)
    inp = capabilities.RunInput(project="SECRET", kind="contrast", markers=["CD3", "CD8"])
    capabilities._run_one(call, inp, None, "air_1")
    assert runs(on, "ai.session.run") == [outcome]
    assert "SECRET" not in json.dumps(rows(on, "feature.run"))


def test_a_session_that_raises_or_is_cancelled_is_told_and_still_raises(monkeypatch, on):
    from plexora.agent.jobs import JobCancelled
    from plexora.ai.harness import capabilities, decision

    monkeypatch.setattr(capabilities, "_Relay", lambda call, inp: types.SimpleNamespace(job_id="j"))
    call = types.SimpleNamespace(session=None, policy=Policy(), audit=None, link=None, notify=None,
                                 check_cancelled=lambda: None)
    for exc in (JobCancelled(), RuntimeError("x")):
        def run(exc=exc):
            raise exc

        monkeypatch.setitem(decision.RUNS, "qc", lambda *a, **k: types.SimpleNamespace(run=run))
        with pytest.raises(type(exc)):
            capabilities._run_one(call, capabilities.RunInput(project="p", kind="qc"), None, "air_1")
    assert sorted(runs(on, "ai.session.run")) == ["cancelled", "failed"]


# -- licensing -------------------------------------------------------------------------------


def test_each_activation_route_is_one_run(client, license_service, on, monkeypatch):
    linked = []
    from plexora.telemetry import link

    monkeypatch.setattr(link, "sync_soon", linked.append)
    assert client.post("/settings/license/activate", json={"credential": "BIOC-AAAA-BBBB"}).status_code == 200
    assert runs(on, "app.licence.activate") == ["ok"] and len(linked) == 1
    license_service.script("/v1/activate", 409, {"error": {"code": "device_limit", "message": "x"}})
    client.post("/settings/license/activate", json={"credential": "BIOC-AAAA-BBBB"})
    assert sorted(runs(on, "app.licence.activate")) == ["ok", "refused"] and len(linked) == 1
    client.post("/settings/license/refresh", json={})
    assert len(linked) == 2 and len(runs(on, "app.licence.activate")) == 2, "a refresh is no activation"
    assert "BIOC-" not in json.dumps([rows(on, e) for e in ("feature.run", "feature.flow", "feature.use")])


def test_a_sign_in_is_told_when_it_is_answered(client, license_service, on):
    started = client.post("/settings/license/connect", json={}).get_json()
    poll = lambda: client.post("/settings/license/connect/poll", json={"code": started["code"]})  # noqa: E731
    assert poll().get_json()["pending"] is True and runs(on, "app.licence.activate") == []
    assert poll().get_json()["pending"] is False
    assert runs(on, "app.licence.activate") == ["ok"]
    assert moves(on, "activation") == [("approve", "completed", 1), ("open", "start", 1), ("start", "approve", 1)]


def test_a_sign_in_never_answered_is_abandoned(client, license_service, on):
    client.post("/settings/license/connect", json={})
    licence_usage.give_up()
    licence_usage.give_up()
    assert runs(on, "app.licence.activate") == ["abandoned"]
    assert moves(on, "activation") == [("open", "start", 1), ("start", "abandoned", 1)]


def test_a_lock_is_told_on_the_feature_it_stands_before(client, on):
    post = lambda **body: client.post("/license/usage", json=body).status_code  # noqa: E731
    assert post(event="locked", feature="ai:chat") == 204
    assert post(event="lock_clicked", feature="ai:chat") == 204
    assert post(event="checkout") == 204
    assert frictions(on) == [("ai.chat.turn", "lock_clicked"), ("ai.chat.turn", "lock_shown")]
    assert (uses(on, "app.locked.open"), uses(on, "app.checkout.open")) == (1, 1)
    # A word that is no feature is not passed on; the lock is still a lock.
    post(event="locked", feature="plugin:SECRET")
    post(event="activation", outcome="ok", seconds=3)
    assert len(frictions(on)) == 2 and uses(on, "app.locked.open") == 2
    assert runs(on, "app.licence.activate") == [], "only the website's page makes activations"
    assert "SECRET" not in json.dumps([rows(on, e) for e in ("feature.use", "feature.friction")])


def test_every_entitlement_names_a_feature_of_the_catalogue():
    from plexora.telemetry import catalogue

    assert set(licence_usage.BY_ENTITLEMENT.values()) <= set(catalogue.FEATURES)


def test_licensing_with_telemetry_off(client, license_service):
    assert client.post("/settings/license/activate", json={"credential": "BIOC-AAAA-BBBB"}).status_code == 200
    assert client.post("/license/usage", json={"event": "locked", "feature": "ai"}).status_code == 204
    with pytest.raises(ValueError), licence_usage.activation():
        raise ValueError("the caller's own error comes through")


# -- tutorials --------------------------------------------------------------------------------


def test_a_tutorial_started_finished_and_left(client, on):
    put = lambda *ops: client.put("/tutorials", json={"ops": list(ops)}).status_code  # noqa: E731
    guide = {"guide": "core.getting-started"}
    assert put({"op": "start", **guide}) == 200
    assert put({"op": "mark", **guide, "step": "move/core.getting-started/zoom", "s": "done", "at": 5}) == 200
    assert (uses(on, "app.tutorial.start"), uses(on, "app.tutorial.finish")) == (1, 0)
    put({"op": "exit", **guide, "finished": True})
    put({"op": "restart", **guide}, {"op": "start", **guide})
    put({"op": "exit", **guide})
    assert put({"op": "start", "guide": "core.nothing"}) == 404
    assert [uses(on, f"app.tutorial.{e}") for e in ("start", "finish", "skip")] == [2, 1, 1]
    assert "getting" not in json.dumps(rows(on, "feature.use"))


# -- the website's account link -----------------------------------------------------------------


@pytest.fixture()
def website(telemetry_enabled, monkeypatch):
    from plexora.browser import account
    from plexora.browser import telemetry as web
    from plexora.telemetry import report

    t, _fake = telemetry_enabled
    monkeypatch.delenv("PLEXORA_TELEMETRY")
    monkeypatch.setattr(web, "_kept", True)
    held = types.SimpleNamespace(certificate="BIOC1.x", license_id="lic_1", licensed=True, source="cache")
    monkeypatch.setattr(account, "_held", lambda: held)
    t.start(None, "terminal", upload=False)
    t._ready.wait(5)
    t.queue.set_state("server", {"level_max": "standard", "consent_required": False})
    report.notice_seen()
    return t


def test_the_website_links_once_and_obeys_the_accounts_limit(website):
    from plexora.browser.account import turn
    from plexora.telemetry import config, identity

    due = turn(website, {})["link"]
    assert (due["install_id"], due["level"], due["notice_version"]) == (identity.install_id(), "standard", 2)
    done = turn(website, {"install_id": due["install_id"], "linked": True, "organization_level": "standard",
                          "account_level": "standard"})
    assert done["link"] is None and done["unlink"] == [] and done["mode"] == "standard"
    assert turn(website, {})["link"] is None, "confirmed once a day, not at every page"
    assert config.MODES


def test_leaving_standard_closes_the_link_and_takes_a_new_install_id(website):
    from plexora.browser.account import turn
    from plexora.telemetry import config, identity

    first = turn(website, {})["link"]["install_id"]
    turn(website, {"install_id": first, "linked": True})
    config.write_prefs(mode="anonymous")
    website.reconfigure()
    said = turn(website, {})
    assert said["link"] is None and said["unlink"] == [first] and identity.install_id() != first
    assert turn(website, {})["unlink"] == [first], "until the platform was told"
    assert turn(website, {"unlinked": [first]})["unlink"] == []


def test_a_tab_that_does_not_keep_the_queue_does_nothing(website, monkeypatch):
    from plexora.browser import telemetry as web
    from plexora.browser.account import turn

    monkeypatch.setattr(web, "_kept", False)
    said = turn(website, {})
    assert (said["kept"], said["link"], said["unlink"]) == (False, None, [])


def test_the_route_is_the_websites_only(client):
    assert client.post("/telemetry/account", json={}).status_code == 404
