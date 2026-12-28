"""The tie between an install and an account: when it is made, and that
leaving `standard` really cuts it."""

import json
from types import SimpleNamespace

import pytest

from plexora.telemetry import config, identity, link, report


class FakeClient:
    def __init__(self):
        self.links, self.unlinks = [], []
        self.answer = dict(linked=True, level_max="standard", account_level="standard",
                           consent_required=False, reason=None)
        self.reachable = True

    def _reply(self, **changes):
        return SimpleNamespace(**{**self.answer, **changes, **(
            {} if self.reachable else {"reason": "unreachable", "linked": False})})

    def link_analytics(self, product, install_id, level, app_version, consent,
                       notice_version=2, internal=False):
        self.links.append(dict(install_id=install_id, level=level, consent=consent,
                               notice_version=notice_version, internal=internal))
        return self._reply()

    def unlink_analytics(self, product, install_id):
        self.unlinks.append(install_id)
        return self._reply(linked=False)


@pytest.fixture
def linked(telemetry_enabled, monkeypatch):
    t, _fake = telemetry_enabled
    monkeypatch.delenv("PLEXORA_TELEMETRY")
    client = FakeClient()
    state = SimpleNamespace(certificate="BIOC1.x", license_id="lic_1")
    monkeypatch.setattr(link, "_client_override", (SimpleNamespace(), state))
    monkeypatch.setattr(link, "_library_override", client)
    # The tests call `sync` themselves, on this thread.
    monkeypatch.setattr(link, "sync_soon", lambda _telemetry: None)
    t.start(None, "terminal", upload=False)
    t._ready.wait(5)
    t.queue.set_state("server", {"level_max": "standard", "consent_required": False})
    return t, client


def test_nothing_is_asked_before_the_notice_is_answered(linked):
    t, client = linked
    t.reconfigure()
    assert t.mode == "anonymous" and link.sync(t) == "none" and client.links == []
    report.notice_seen()
    assert t.mode == "standard" and link.sync(t) == "linked"
    assert client.links == [dict(install_id=identity.install_id(), level="standard",
                                 consent="notice", notice_version=2, internal=False)]
    assert link.sync(t) == "fresh" and len(client.links) == 1


@pytest.mark.parametrize("mode", ["off", "anonymous", "diagnostics"])
def test_no_other_level_asks(linked, mode):
    t, client = linked
    report.set_mode(mode)
    assert link.sync(t, force=True) == "none" and client.links == []


def test_a_choice_says_it_is_one(linked):
    t, client = linked
    t.queue.set_state("server", {"level_max": "standard", "consent_required": True})
    report.set_mode("standard")
    link.sync(t)
    assert client.links[0]["consent"] == "explicit"


@pytest.mark.parametrize("mode", ["anonymous", "off"])
def test_leaving_standard_unlinks_and_becomes_a_new_install(linked, mode):
    t, client = linked
    report.set_mode("standard")
    link.sync(t)
    old, old_session = identity.install_id(), identity.session_id()
    t.count("tool.summary", "open", tool="roi")
    report.set_mode(mode)
    assert link.sync(t, force=True) == "unlinked"
    assert client.unlinks == [old] and link.pending() == []
    assert identity.install_id() != old and identity.session_id() != old_session
    if mode == "anonymous":
        t.sync()
        assert old not in json.dumps(report.preview()) and len(client.links) == 1


def test_an_unlink_that_could_not_be_sent_waits(linked):
    t, client = linked
    report.set_mode("standard")
    link.sync(t)
    old = identity.install_id()
    client.reachable = False
    report.set_mode("off")
    assert link.sync(t, force=True) == "failed" and link.pending() == [old]
    client.reachable = True
    assert link.sync(t, force=True) == "unlinked" and link.pending() == []


@pytest.mark.parametrize("key,source", [("level_max", "organization"), ("account_level", "account")])
def test_the_platform_can_lower_the_level(linked, key, source):
    t, client = linked
    report.set_mode("standard")
    client.answer = {**client.answer, "linked": False, key: "anonymous"}
    link.sync(t)
    assert (t.mode, t.resolved.source) == ("anonymous", source)
    # ... and stays asked-once: not linked and withdrawn over and over.
    link.sync(t)
    assert len(client.links) == 1


def test_a_pause_is_not_a_withdrawal(linked):
    t, client = linked
    report.set_mode("standard")
    link.sync(t)
    before = identity.install_id()
    assert report.pause(7)["source"] == "paused"
    assert link.sync(t, force=True) == "none" and client.unlinks == []
    assert identity.install_id() == before
    assert report.pause(0)["mode"] == "standard"


def test_the_library_has_the_calls_this_module_makes():
    import inspect

    from biocognia import client

    if not hasattr(client, "link_analytics"):
        pytest.skip("the installed biocognia is older than the link")
    known = list(inspect.signature(client.link_analytics).parameters)
    assert known[:5] == ["product", "install_id", "level", "app_version", "consent"]
    assert {"notice_version", "internal"} <= set(known)
    assert list(inspect.signature(client.unlink_analytics).parameters)[:2] == ["product", "install_id"]


def test_a_choice_made_in_scimap_pro_is_honoured(linked, monkeypatch, tmp_path):
    usage_policy = pytest.importorskip("biocognia.usage_policy")
    monkeypatch.setenv("BIOCOGNIA_DIR", str(tmp_path / "bioc"))
    report.set_mode("standard")
    assert usage_policy.read_preference()["level"] == "standard"
    usage_policy.write_preference(level="off", explicit=True)
    assert config.resolve(server={}).mode == "off"
    assert report.set_mode("anonymous")["mode"] == "anonymous"


def test_no_licence_no_question(linked, monkeypatch):
    t, client = linked
    monkeypatch.setattr(link, "_client_override", None)
    report.set_mode("standard")
    assert link.sync(t) == "none" and client.links == []


def test_milestones_are_told_once_and_only_at_standard(linked):
    t, _client = linked
    t.sync()
    told = lambda: [r for r in t.queue.snapshot()[1] if r[2] == "app.milestone"]  # noqa: E731
    assert told() == []
    report.set_mode("standard")
    t.use("gating.gate.commit")
    t.use("gating.gate.commit")
    t.sync()
    t.sync()
    names = sorted(json.loads(r[3])["milestone"] for r in told())
    assert names == ["first_action", "first_run"]


def test_a_run_reports_how_it_ended(linked):
    t, _client = linked
    report.set_mode("standard")
    with pytest.raises(MemoryError):
        with t.running("segquant.mask.run", cells=12345):
            raise MemoryError("/Users/alice/slide.tif")
    with t.driving("agent"), t.running("segquant.mask.run") as op:
        op.outcome = "cancelled"
    t.sync()
    runs = [json.loads(r[3]) for r in t.queue.snapshot()[1] if r[2] == "feature.run"]
    assert runs[0]["outcome"] == "failed" and runs[0]["out_of_memory"] and runs[0]["cells"] == "10k"
    assert runs[1]["outcome"] == "cancelled" and runs[1]["driver"] == "agent" and runs[1]["repeat"]
    assert "alice" not in json.dumps(runs)


def test_decisions_follow_their_switch(linked):
    t, _client = linked
    report.set_mode("standard")
    t.decision("gating.auto", "adjusted", shift="1-5", direction="up")
    t.sync()
    report.set_switches(feedback=False)
    t.decision("gating.auto", "accepted")
    t.sync()
    found = [json.loads(r[3]) for r in t.queue.snapshot()[1] if r[2] == "algorithm.decision"]
    assert [d["outcome"] for d in found] == ["adjusted"]


def test_scripted_runs_are_one_install(monkeypatch, tmp_path):
    monkeypatch.setattr(identity.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setenv("PLEXORA_AUTOMATION", "1")
    assert identity.run_class() == "automation"
    first = identity.install_id()
    config.write_prefs(install_id=None)
    assert identity.install_id() == first
