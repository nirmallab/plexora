"""Thresholding's client and routes for automatic gating.

The client checks run `tests/js/gating_agent_probe.mjs` (the real listeners and
controller methods); the route checks drive the Flask routes the panel calls:
a locked gate survives the sidebar's own save, provenance is readable, and a
mirrored session can be paused or taken over from the tab.
"""

import csv
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

#: These exercise Pro (AI) capabilities, so they run with a test licence
#: installed; what Free refuses is tests/test_licensing_enforcement.py's job.
pytestmark = pytest.mark.pro

REPO_ROOT = Path(__file__).resolve().parents[4]
PROBE = REPO_ROOT / "tests" / "js" / "gating_agent_probe.mjs"

CHECKS = [
    "a preview moves the slider and draws, without a save event",
    "the previewed gate never enters the list the sidebar saves",
    "a user's own move ends the preview",
    "a preview on a marker the panel cannot gate is refused, not ignored",
    "a locked gate reverted by the server is re-read and said out loud",
    "provenance reads as a few words",
    "the pill offers Take over only; pause and resume live in the agent panel",
    "the pill shows only in the mirrored tab, and in a dataset run says which image the agent "
    "is gating",
    "a restore puts the marker and the stored gate back",
    "a failed or empty marker reads as a gate at the maximum",
    "a first look tries a gate well off, closes in on a cell, and ends on the agent's",
    "while it waits, a look moves the view and never the gate",
    "a gate is moved slowly enough to watch the cells change",
    "markers are not shown with the same moves; a marker always with its own",
    "a later look refines from where the slider is",
    "a look with a show is acknowledged at once, then played a frame at a time",
    "a newer look, or a hand on the gate, ends the one playing",
    "a gate the session writes while a look plays is the gate the page saves",
    "a look playing is put back on the slider once the gates are re-read",
    "a look says how long its moves take, and has made them by then",
    "a later look at a marker goes on from where its last one ended",
    "an agent moving the panel to a marker saves nothing",
    "re-reading the saved gates keeps the marker on screen",
    "a marker an automatic run gated keeps its dot when its gate is gone",
    "a save's echo arriving before its answer does not reload the gates",
    "a gate moved while the saved gates are read is saved, not dropped",
    "a gate waiting behind a slow save is sent when the page leaves",
    "with smooth motion off, the gate is set at once",
]


@pytest.fixture(scope="module")
def probe():
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    return subprocess.run(["node", str(PROBE)], capture_output=True, text=True, cwd=REPO_ROOT,
                          timeout=120)


def test_the_agent_probe_passes(probe):
    assert probe.returncode == 0, f"{probe.stdout}\n{probe.stderr}"


@pytest.mark.parametrize("line", CHECKS)
def test_each_check_ran(probe, line):
    assert f"PASS {line}" in probe.stdout


def test_no_check_was_quietly_dropped(probe):
    assert probe.stdout.count("PASS ") == len(CHECKS)


# -- routes ---------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    import plexora
    from tests.autogate_fixtures import make_gating_project

    make_gating_project(tmp_path, grid=8, size=384)
    return plexora.app.test_client()


def _save(client, gates, **extra):
    return client.post("/plugins/gating/save_gating_list", data=json.dumps({
        "datasource": "gsynth", "filter": {},
        "channels": {name: list(value) for name, value in gates.items()}, **extra}))


def _saved(name="gsynth"):
    from plexora.plugins.gating.server import model

    return {row["channel"]: row["gate_start"] for row in model.get_saved_gating_list(name)}


def test_a_locked_gate_survives_the_sidebars_save(client):
    assert _save(client, {"CD8": (120.0, 5000.0), "CD3": (80.0, 5000.0)}).status_code == 200
    locked = client.post("/plugins/gating/set_gate_status", data=json.dumps({
        "datasource": "gsynth", "marker": "CD8", "status": "locked"}))
    assert locked.get_json()["status"] == "locked"
    answer = _save(client, {"CD8": (40.0, 5000.0), "CD3": (90.0, 5000.0)}).get_json()
    assert answer["reverted"] == ["CD8"]
    assert _saved() == {"CD8": 120.0, "CD3": 90.0}
    provenance = client.get("/plugins/gating/get_gate_provenance?datasource=gsynth").get_json()
    assert provenance["provenance"]["CD8"]["status"] == "locked"
    unlocked = client.post("/plugins/gating/set_gate_status", data=json.dumps({
        "datasource": "gsynth", "marker": "CD8", "status": "unlocked"}))
    assert unlocked.get_json()["status"] != "locked"
    assert _save(client, {"CD8": (40.0, 5000.0)}).get_json()["reverted"] == []


def test_provenance_carries_a_gates_review_record(client):
    from plexora.plugins.gating.server import provenance

    review = {"version": 1, "marker": "CD8", "notes": "Decided by 2 blind looks.",
              "supporting": [{"marker": "CD3", "channel": "CD3", "kind": "parent_child"}],
              "uncertainty": [], "needs_review": False}
    provenance.record("gsynth", "CD8", method="ai_panel", status="accepted",
                      state="accepted", confidence="moderate",
                      detail={"reason": "accepted at T2", "flags": ["pileup"],
                              "condition": {"within": "CD45", "n_positive_outside": 4,
                                            "relation": "subset"},
                              "review": review})
    provenance.record("gsynth", "CD3", method="ai_accepted", status="accepted",
                      detail={"reason": "an older row"})
    rows = client.get("/plugins/gating/get_gate_provenance?datasource=gsynth") \
        .get_json()["provenance"]
    assert rows["CD8"]["review"] == review
    assert rows["CD8"]["reason"] == "accepted at T2" and rows["CD8"]["flags"] == ["pileup"]
    assert rows["CD8"]["condition"] == {"within": "CD45", "n_positive_outside": 4}
    assert rows["CD3"]["review"] is None and rows["CD3"]["reason"] == "an older row"


def test_a_page_holding_an_older_list_saves_only_what_it_changed(client):
    # ImageLSP23362, 2026-10-30: a session wrote Ki-67's gate, and a page
    # still holding the list from before saved its whole list back over it.
    from plexora import api
    from plexora.plugins.gating.server import model

    assert _save(client, {"CD8": (120.0, 5000.0), "CD3": (80.0, 5000.0)}).status_code == 200
    page = client.get("/plugins/gating/get_saved_gating_list?datasource=gsynth")
    base = page.headers["X-Gating-Revision"]
    assert {row["channel"]: row["gate_start"] for row in page.get_json()} \
        == {"CD8": 120.0, "CD3": 80.0}
    # The session writes CD8 and CD20 (a marker the page has no row for).
    ds = api.project_data("gsynth")
    model.set_gate(ds, "CD8", 333.0, 5000.0)
    full = model.default_ranges(ds)["CD20"]
    model.set_gate(ds, "CD20", 444.0, full[1])
    # The page moves CD3 and saves its whole list: CD8 as it was handed, and
    # CD20 seeded at its full range by browsing to it.
    answer = _save(client, {"CD8": (120.0, 5000.0), "CD3": (95.0, 5000.0), "CD20": full},
                   base=base).get_json()
    saved = _saved()
    assert (saved["CD8"], saved["CD3"], saved["CD20"]) == (333.0, 95.0, 444.0)
    assert answer["revision"] == model.revision(ds)
    # Saving from that revision, the page's own change of CD8 is taken.
    _save(client, {"CD8": (150.0, 5000.0), "CD3": (95.0, 5000.0), "CD20": (444.0, full[1])},
          base=answer["revision"])
    assert _saved()["CD8"] == 150.0


def test_a_save_from_a_list_the_server_never_handed_out_is_taken_whole(client):
    # A page older than the server (restarted since): saved as it always was.
    from plexora import api
    from plexora.plugins.gating.server import model

    _save(client, {"CD8": (120.0, 5000.0)})
    model.set_gate(api.project_data("gsynth"), "CD8", 333.0, 5000.0)
    _save(client, {"CD8": (120.0, 5000.0)}, base="0123456789abcdef")
    assert _saved()["CD8"] == 120.0
    _save(client, {"CD8": (130.0, 5000.0)})
    assert _saved()["CD8"] == 130.0


def test_gate_versions_are_kept_and_downloaded_a_column_each(client):
    from plexora import api
    from plexora.plugins.gating.server import model, provenance

    def save():
        return client.post("/plugins/gating/save_version",
                           data=json.dumps({"datasource": "gsynth"})).get_json()

    assert save() == {"saved": False, "reason": "no gate to keep"}
    _save(client, {"CD8": (120.0, 5000.0), "CD3": (80.0, 5000.0)})
    first = save()
    assert (first["saved"], first["new"], first["version"], first["by"]) == (True, True, 1, "User")
    # The same gates again: nothing new, and one version is no second file.
    assert save()["new"] is False
    form = {"datasource": "gsynth", "filename": "g"}
    assert client.post("/plugins/gating/download_gate_versions_csv", data=form).status_code == 404
    # An agent writes CD20 and moves CD8: a second version, the agent's
    # only when it set every gate (CD3 is still the user's).
    ds = api.project_data("gsynth")
    for marker, low in (("CD20", 300.0), ("CD8", 140.0)):
        model.set_gate(ds, marker, low, 5000.0)
        provenance.record("gsynth", marker, status="accepted", method="ai_panel",
                          written_low=low, written_high=5000.0, session_id="gs_9")
    second = save()
    assert (second["new"], second["version"], second["by"]) == (True, 2, "User")
    listed = client.get("/plugins/gating/gate_versions?datasource=gsynth").get_json()["versions"]
    assert [v["version"] for v in listed] == [1, 2]
    assert [v["n_gates"] for v in listed] == [2, 3]
    assert listed[0]["label"].startswith("User 20")
    response = client.post("/plugins/gating/download_gate_versions_csv", data=form)
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))
    assert list(rows[0]) == ["marker", listed[0]["label"], listed[1]["label"]]
    by_marker = {row["marker"]: row for row in rows}
    assert [m for m in by_marker] == [m for m in ds.table.markers if m in by_marker]
    assert by_marker["CD8"][listed[0]["label"]] == "120.0"
    assert by_marker["CD8"][listed[1]["label"]] == "140.0"
    assert by_marker["CD20"][listed[0]["label"]] == ""
    # A run's own version is labelled the agent's.
    model.set_gate(ds, "CD3", 90.0, 5000.0)
    assert model.save_version(ds, model.GATED_BY_AI, session_id="gs_9")["by"] == "Plexora AI"
    assert model.gate_versions("gsynth")[-1]["session_id"] == "gs_9"


def test_a_status_the_panel_does_not_offer_is_refused(client):
    refused = client.post("/plugins/gating/set_gate_status", data=json.dumps({
        "datasource": "gsynth", "marker": "CD8", "status": "deleted"}))
    assert refused.status_code == 400


def test_a_mirrored_session_is_paused_and_taken_over_from_the_tab(client):
    from plexora.agent import AgentSession, invoke, jobs, registry
    from plexora.plugins.gating.server.autogate import provenance

    registry.discover(["gating"])
    session = AgentSession()
    started = invoke(session, "gating_session_start", {"scope": "project",
                                                       "project": "gsynth"})
    assert started["ok"], started
    sid = started["result"]["session_id"]
    jobs.drain(60)
    paused = client.post(f"/plugins/gating/agent_session/{sid}/control",
                         data=json.dumps({"action": "pause"})).get_json()
    assert paused["control"]["paused"] is True
    answer = invoke(session, "gating_next", {"session_id": sid})
    assert answer["ok"] and answer["result"]["state"] == "paused"
    client.post(f"/plugins/gating/agent_session/{sid}/control",
                data=json.dumps({"action": "resume"}))
    taken = client.post(f"/plugins/gating/agent_session/{sid}/control", data=json.dumps({
        "action": "take_over", "marker": "CD8", "datasource": "gsynth"})).get_json()
    assert taken["control"]["paused"] is True and "CD8" in taken["control"]["locked_markers"]
    assert provenance.status_of("gsynth", "CD8") == "locked"
    missing = client.post("/plugins/gating/agent_session/gs_nope/control",
                          data=json.dumps({"action": "pause"}))
    assert missing.status_code == 404


def test_the_tab_detaches_and_reattaches_a_running_session(client, monkeypatch):
    """Continue in background / Watch in viewer: the session's control says
    whether it mirrors, the record is set to send again, and every `control`
    event the tabs are told carries the whole picture."""
    from plexora.agent import AgentSession, invoke, jobs, registry
    from plexora.agent.sessions import control as session_control
    from plexora.plugins.gating.server import routes
    from plexora.plugins.gating.server.autogate import engine

    registry.discover(["gating"])
    started = invoke(AgentSession(), "gating_session_start", {"scope": "project",
                                                              "project": "gsynth"})
    assert started["ok"], started
    sid = started["result"]["session_id"]
    jobs.drain(60)
    told = []
    monkeypatch.setattr(routes, "_tell_tabs",
                        lambda session_id, event, record=None, **payload: told.append(
                            (event, payload)))
    replays = []
    monkeypatch.setattr(session_control, "replayer",
                        lambda *a, **k: lambda *args: replays.append(args))

    def post(**body):
        return client.post(f"/plugins/gating/agent_session/{sid}/control",
                           data=json.dumps(body)).get_json()

    # No tab here, so the mirror is off: a pause must not tell the tabs the
    # session is attached just because nobody detached it.
    assert engine.store().load(sid)["mirror"]["status"] == "off"
    post(action="pause")
    assert told[-1][0] == "control" and told[-1][1]["viewer_attached"] is False
    post(action="resume")
    detached = post(action="detach_viewer")
    assert detached["control"]["viewer_detached"] is True
    event, payload = told[-1]
    assert event == "control" and payload["viewer_attached"] is False
    assert payload["paused"] is False and "view_id" in payload
    attached = post(action="attach_viewer", view_id="v_tab")
    assert attached["control"]["viewer_detached"] is False
    mirror = engine.store().load(sid)["mirror"]
    assert mirror["enabled"] is True and mirror["status"] == "pending"
    assert mirror["view_id"] == "v_tab"
    assert told[-1][1]["viewer_attached"] is True and told[-1][1]["view_id"] == "v_tab"
    assert len(replays) == 1 and replays[0][0] == sid
    taken = post(action="take_over")
    assert taken["control"]["paused"] is True and taken["control"]["viewer_detached"] is True
    event, payload = told[-1]
    assert event == "control" and payload["taken_over"] is True
    assert payload["viewer_attached"] is False and payload["paused_by"] == "viewer"
    resumed = post(action="resume")
    assert resumed["control"]["paused"] is False
    assert resumed["control"]["viewer_detached"] is True        # resume never re-attaches
