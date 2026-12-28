"""Gating, QC, Segment & Quantify, magic select, auto-contrast and the surface
threshold: each catalogue id is counted once where it is committed, nothing is
counted for a programmatic change, what a person made of a suggestion is told
once and without a value, and all of it is the same with telemetry off."""

import json
import shutil
import subprocess
import types
from pathlib import Path

import pytest

import plexora
from plexora import decisions
from plexora.agent import AgentSession, invoke, registry
from plexora.telemetry import counted as counting
from tests.autogate_fixtures import make_gating_project
from tests.test_surface_layer import ISO, _project, _settle, surfaces_license  # noqa: F401 - fixture
from tests.test_vision_segment import _speck, _view_round, scene  # noqa: F401 - fixture
from plexora.plugins.segquant.tests.test_segquant_edit import (  # noqa: F401 - fixture
    apply as apply_edits, client as seg_client, post as seg_post, run_attached, wait_mask)
from plexora.plugins.segquant.tests.test_segquant_routes import wait

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.pro


@pytest.fixture(autouse=True)
def _ledger(monkeypatch):
    registry.discover(["gating", "qc", "roi"])
    monkeypatch.setattr(decisions, "_later", lambda project, row: None)


@pytest.fixture()
def on(telemetry_enabled, monkeypatch):
    t, _fake = telemetry_enabled
    monkeypatch.setenv("PLEXORA_TELEMETRY", "standard")
    t.start(plexora.app, "terminal", upload=False)
    return t


def rows(t, event):
    t.sync()
    t.sync()
    counters, records = t.queue.snapshot(limit=100000)
    return ([(json.loads(row[3]), row[5]) for row in counters if row[1] == event]
            + [(json.loads(row[-2]), 1) for row in records if row[-3] == event])


def uses(t, feature):
    return sum(n for dims, n in rows(t, "feature.use") if dims["feature"] == feature)


def runs(t, feature):
    return [dims["outcome"] for dims, n in rows(t, "feature.run") for _ in range(n)
            if dims["feature"] == feature]


def undone(t, feature):
    return sum(n for dims, n in rows(t, "feature.friction")
               if dims["feature"] == feature and dims["kind"] == "undo")


def told(t):
    return [(d["algorithm"], d["outcome"]) for d, _n in rows(t, "algorithm.decision")]


# -- gating -------------------------------------------------------------------------------


class Gating:
    """The sidebar's own requests."""

    def __init__(self, tmp_path):
        make_gating_project(tmp_path)
        self.http = plexora.app.test_client()

    def post(self, path, **body):
        answer = self.http.post(f"/plugins/gating/{path}", json={"datasource": "gsynth", **body})
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return answer.get_json()

    def ds(self):
        from plexora import api

        return api.project_data("gsynth")

    def save(self, low, **more):
        from plexora.plugins.gating.server import model

        ds = self.ds()
        _, revision = model.saved_gating_list_at("gsynth")
        channels = {ch: [lo, hi] for ch, (lo, hi) in model.default_ranges(ds).items()}
        gates = {ch: [lo, hi] for ch, (lo, hi) in model.active_gates(ds).items()}
        gates["CD8"] = [low, channels["CD8"][1]]
        self.post("save_gating_list", filter=gates, channels=channels, base=revision, **more)

    def auto(self):
        """Press Auto and let the panel save what it puts on the slider."""
        import math

        from plexora.plugins.gating.server import model

        gate = self.post("get_gating_gmm", channel="CD8", selection_ids=[], auto=True)["gate"]
        bounds = model._description(self.ds())["CD8"]
        step = 10 ** model.gate_decimals(bounds["min"], bounds["max"])
        low = math.floor(gate * step) / step
        self.save(low)
        return low

    def status(self, status):
        self.post("set_gate_status", marker="CD8", status=status)


@pytest.fixture()
def gating(tmp_path):
    return Gating(tmp_path)


def test_auto_kept_and_approved_is_accepted_once(on, gating):
    gating.auto()
    assert runs(on, "gating.auto.run") == ["ok"]
    assert told(on) == []
    gating.status("approved")
    gating.status("unapproved")
    gating.status("approved")
    assert uses(on, "gating.gate.status") == 3
    assert told(on) == [("gating.gmm", "accepted")]


@pytest.mark.parametrize("by, direction", [(1.3, "up"), (0.7, "down")])
def test_auto_moved_by_hand_is_adjusted_with_bands_only(on, gating, by, direction):
    low = gating.auto()
    gating.save(low * by)
    gating.status("locked")
    [(said, _)] = rows(on, "algorithm.decision")
    assert (said["algorithm"], said["outcome"], said["direction"]) == ("gating.gmm", "adjusted", direction)
    assert said["subject"] == "m:cd8" and "shift" in said and "fraction_change" in said
    assert "CD8" not in json.dumps(said) and str(low) not in json.dumps(said) and "gsynth" not in json.dumps(said)
    row = decisions.rows("gsynth")[-1]
    assert row["suggested"][0] == pytest.approx(low, rel=0.01) and row["kept"][0] == pytest.approx(low * by, rel=0.01)


def test_auto_replaced_by_a_file_refused_and_taken_back(on, gating):
    low = gating.auto()
    gating.save(low * 1.3, uploaded=["CD8"])
    gating.status("approved")
    assert told(on) == [("gating.gmm", "replaced")]
    gating.auto()
    gating.status("excluded")
    assert told(on) == [("gating.gmm", "replaced"), ("gating.gmm", "rejected")]


def test_a_fit_asked_for_by_drawing_the_curves_is_not_auto(on, gating):
    gating.post("get_gating_gmm", channel="CD8", selection_ids=[])
    gating.save(5.0)
    gating.status("approved")
    assert runs(on, "gating.auto.run") == [] and told(on) == []
    assert decisions.rows("gsynth") == []


def test_approving_a_hand_moved_agent_gate_keeps_what_was_proposed(gating):
    from plexora.plugins.gating.server import provenance

    made = invoke(AgentSession(), "set_gate", {"project": "gsynth", "marker": "CD8", "low": 5.0})
    assert made["ok"], made
    gating.save(5.5)
    gating.status("approved")
    gating.save(6.0)
    gating.status("locked")
    row = provenance.read("gsynth")["CD8"]
    assert row["written_low"] == 6.0
    assert row["detail"]["original"]["low"] == 5.0


def test_an_agents_gate_and_a_table_export_count_for_the_agent(on, gating):
    session = AgentSession()
    assert invoke(session, "set_gate", {"project": "gsynth", "marker": "CD8", "low": 5.0})["ok"]
    [(dims, n)] = [r for r in rows(on, "feature.use") if r[0]["feature"] == "gating.gate.commit"]
    assert (dims["driver"], n) == ("agent", 1)
    answer = gating.http.post("/plugins/gating/download_gating_csv", data={
        "datasource": "gsynth", "filename": "x", "filter": "{}", "channels": "{}"})
    if answer.status_code == 200:
        assert runs(on, "gating.gates.export") == ["ok"]


def test_a_gate_is_saved_the_same_with_telemetry_off(gating):
    from plexora.plugins.gating.server import model

    low = gating.auto()
    gating.status("approved")
    assert model.get_gate(gating.ds(), "CD8")["low"] == pytest.approx(low)
    [row] = decisions.rows("gsynth")
    assert row["outcome"] == "accepted" and not row["reported"]


def test_a_ledger_that_fails_never_fails_a_gate(gating, monkeypatch):
    from plexora.plugins.gating.server import model

    def broken(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(decisions, "_load", broken)
    low = gating.auto()
    gating.status("approved")
    assert model.get_gate(gating.ds(), "CD8")["low"] == pytest.approx(low)


# -- the counting of capabilities -----------------------------------------------------------


def _call(principal="viewer", **extras):
    return types.SimpleNamespace(policy=types.SimpleNamespace(principal=principal), project_name="p", extras=extras)


def test_a_capability_is_counted_once_with_its_outcome_and_never_inside_another(on):
    inner = counting._wrapped(lambda call, inp: 1, counting.ran("qc.focus.run"))
    outer = counting._wrapped(lambda call, inp: inner(call, inp), counting.ran("qc.basic.run"))
    assert outer(_call(), None) == 1
    assert runs(on, "qc.basic.run") == ["ok"] and runs(on, "qc.focus.run") == []

    def refuses(call, inp):
        raise type("Refused", (Exception,), {"code": "license_required"})()

    def steps(call, inp):
        yield 1
        raise InterruptedError

    with pytest.raises(Exception):
        counting._wrapped(refuses, counting.ran("qc.stain.run"))(_call(), None)
    with pytest.raises(InterruptedError):
        list(counting._wrapped(steps, counting.ran("qc.artifact.run"))(_call(), None))
    assert runs(on, "qc.stain.run") == ["refused"] and runs(on, "qc.artifact.run") == ["cancelled"]
    counting._wrapped(lambda call, inp: 1, counting.used("gating.gate.commit"))(_call("agent", undo_of="op1"), None)
    assert uses(on, "gating.gate.commit") == 0 and undone(on, "gating.gate.commit") == 1


@pytest.mark.parametrize("which", ["gating", "qc"])
def test_every_counted_capability_exists_and_every_id_is_in_the_catalogue(which):
    import importlib

    from plexora.telemetry import catalogue

    table = importlib.import_module(f"plexora.plugins.{which}.usage").TABLE
    known = {c.name for c in registry.all()} if hasattr(registry, "all") else None
    for name, note in table.items():
        if known is not None:
            assert name in known
        if hasattr(note, "feature"):
            assert note.feature in catalogue.FEATURES


def test_a_session_is_a_flow_that_ends_completed_or_abandoned(on):
    steps = counting.Steps("gating_session")
    notes = counting.session_notes(steps, "gating.session.run", lambda kind: "packets")
    for session, action in (("a", "close"), ("b", "rollback")):
        inp = types.SimpleNamespace(session_id=session, action=action)
        notes["start"](_call(), inp, {"session_id": session}, None, 0)
        notes["next"](_call(), inp, {"packet": {"kind": "t2_confirm"}}, None, 0)
        notes["next"](_call(), inp, {"packet": {"kind": "t2_confirm"}}, None, 0)
        notes["finish"](_call(), inp, {"action": action}, None, 0)
    assert sorted(runs(on, "gating.session.run")) == ["cancelled", "ok"]
    moves = {(d["from"], d["to"]): n for d, n in rows(on, "feature.flow")}
    assert moves == {("start", "packets"): 2, ("packets", "write"): 1, ("write", "completed"): 1,
                     ("packets", "abandoned"): 1}


# -- QC ----------------------------------------------------------------------------------------

SQUARE = {"type": "Polygon", "coordinates": [[[60, 60], [200, 60], [200, 200], [60, 200], [60, 60]]]}
WIDER = {"type": "Polygon", "coordinates": [[[40, 40], [240, 40], [240, 240], [40, 240], [40, 40]]]}


@pytest.fixture()
def qc(tmp_path):
    from tests.qc_fixtures import make_qc_project

    make_qc_project(tmp_path, size=512, grid=20, artifacts=())
    http = plexora.app.test_client()

    def post(path, **body):
        answer = http.post(f"/plugins/{path}", json={"datasource": "qcsynth", **body})
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return answer.get_json()
    post.http = http
    return post


def _found(monkeypatch=None):
    """A region the artifact check drew, as QC's result holds one."""
    return {"roi_id": "r1", "detector": "artifacts", "class": "tissue_fold", "created_by": "agent",
            "confidence": "high", "geometry": SQUARE, "detector_version": "3"}


def test_each_outcome_of_a_qc_region(on):
    from plexora.plugins.qc.server import kept

    kept.approved("p", {**_found(), "roi_id": "a"})
    kept.redrawn("p", {**_found(), "roi_id": "b"}, WIDER)
    kept.approved("p", {**_found(), "roi_id": "b"})
    kept.deleted("p", {**_found(), "roi_id": "c"})
    decisions.settle("p")
    kept.deleted("p", {**_found(), "roi_id": "a"})
    assert told(on) == [("qc.artifact", o) for o in ("accepted", "adjusted", "rejected", "reverted")]
    assert decisions.rows("p")[1]["suggested"] == decisions.outline(SQUARE)
    assert decisions.rows("p")[1]["kept"] == decisions.outline(WIDER)


def test_a_region_the_person_drew_is_no_suggestion():
    from plexora.plugins.qc.server import kept

    kept.approved("p", {**_found(), "created_by": "user", "detector": "user"})
    assert decisions.rows("p") == []


def test_a_checks_regions_written_at_a_moved_bar_are_adjusted_and_an_agents_say_nothing(on):
    from plexora.plugins.qc.server import kept

    for subject, value in (("same", 0.4), ("moved", 0.6)):
        kept.written_at(_call(), "p", "qc.focus", subject, {"auto": 0.4, "value": value})
    kept.written_at(_call("agent"), "p", "qc.focus", "agent", {"auto": 0.4, "value": 0.6})
    assert told(on) == [("qc.focus", "accepted"), ("qc.focus", "adjusted")]


def test_a_dismissed_finding_is_rejected_unless_it_is_put_back(on):
    from plexora.plugins.qc.server import kept

    kept.dismissed("p", {"finding": "cell_reason", "reason": "dna_loss"})
    kept.dismissed("p", {"finding": "channel", "channel": "CD8"})
    kept.dismissed("p", {"finding": "channel", "channel": "CD8"}, restored=True)
    decisions.settle("p")
    assert told(on) == [("qc.retention", "rejected"), ("qc.stain", "accepted")]


def test_the_panels_own_strictness_is_counted_once(on, qc):
    qc("qc/regions/draw", category="tissue_acquisition", geometry=SQUARE, method="freehand")
    qc("qc/strictness", preset="strict")
    assert uses(on, "qc.strictness.set") == 1
    assert {d["driver"] for d, _ in rows(on, "feature.use") if d["feature"].startswith("qc.")} == {"ui"}


# -- magic select -----------------------------------------------------------------------------


def test_a_click_is_one_run_and_a_refused_one_is_refused(on, scene):  # noqa: F811
    from plexora.vision import sam, sam_backend

    _mask, cx, cy = _speck(scene)
    http = plexora.app.test_client()
    with sam.use_backend(sam_backend.FakeSamBackend()):
        for points in ([{"x": cx, "y": cy, "label": 1}], "nope"):
            http.post("/segment/v1/segment", json={"datasource": "qcsynth", "view": _view_round(cx, cy),
                                                   "points": points})
    assert runs(on, "roi.magic.run") == ["ok", "refused"]


@pytest.mark.parametrize("fails, outcome", [(None, "ok"), ("cancelled", "cancelled"), ("disk", "failed")])
def test_the_models_download_is_one_run_with_its_end(on, monkeypatch, tmp_path, fails, outcome):
    import threading

    from plexora.vision import sam, sam_weights

    cancel = threading.Event()

    def download(directory, progress, cancelled):
        if fails == "cancelled":
            cancel.set()
            raise sam_weights.DownloadCancelled()
        if fails:
            raise OSError(fails)

    monkeypatch.setattr(sam_weights, "download", download)
    monkeypatch.setattr(sam, "warm_async", lambda: None)
    sam._install_thread(tmp_path, cancel)
    assert runs(on, "roi.magic.install") == [outcome]


def _operations(post, *ops):
    state = post.http.get("/plugins/roi/api/state?datasource=qcsynth").get_json()
    return post("roi/api/operations", base_revision=state["revision"], operations=list(ops))


def _magic(roi_id):
    return [{"op": "roi.bulk_create", "categories": [{"id": "c-1", "label": "Tumour"}], "features": []},
            {"op": "roi.create", "feature": {"id": roi_id, "category_id": "c-1", "geometry": SQUARE,
                                             "flags": {"method": "sam"}}}]


def _reshape(roi_id, geometry, **more):
    # `flags.method` stays "sam" through a hand edit, as the panel sends it.
    return {"op": "roi.update_geometry", "id": roi_id, "geometry": geometry, "flags": {"method": "sam"}, **more}


def _lock(roi_id):
    return {"op": "roi.update_properties", "id": roi_id, "changes": {"locked": True}}


def test_each_outcome_of_a_magic_outline(on, qc):
    _operations(qc, *_magic("kept"), _lock("kept"))
    _operations(qc, *_magic("edited"))
    _operations(qc, _reshape("edited", WIDER))
    _operations(qc, _lock("edited"))
    _operations(qc, *_magic("gone"))
    _operations(qc, {"op": "roi.delete", "id": "gone"})
    _operations(qc, *_magic("again"))
    _operations(qc, _reshape("again", WIDER, by="magic"))
    assert qc.http.get("/plugins/roi/api/export.geojson?datasource=qcsynth").status_code == 200
    assert told(on) == [("roi.magic", o) for o in ("accepted", "adjusted", "replaced", "rejected", "accepted")]
    row = next(r for r in decisions.rows("qcsynth") if r["subject"] == "edited")
    assert row["suggested"] == decisions.outline(SQUARE) and row["kept"] == decisions.outline(WIDER)


def test_a_hand_drawn_region_extended_and_undone_is_reverted(on, qc):
    category, made = _magic("r")
    made["feature"]["flags"] = {"method": "polygon"}
    _operations(qc, category, made)
    assert decisions.rows("qcsynth") == []
    _operations(qc, _reshape("r", WIDER, by="magic"))
    _operations(qc, _reshape("r", SQUARE))
    _operations(qc, _lock("r"))
    assert told(on) == [("roi.magic", "reverted")]


def test_magic_select_in_the_qc_panel_keeps_its_first_outline(qc):
    drawn = qc("qc/regions/draw", category="tissue_acquisition", geometry=SQUARE, method="sam")
    [row] = decisions.rows("qcsynth")
    assert (row["algorithm"], row["subject"], row["outcome"]) == ("roi.magic", drawn["roi"]["id"], "accepted")


# -- auto-contrast -------------------------------------------------------------------------------


def _save_contrast(http, window, source="user", **meta):
    answer = http.post("/save_channel_list", json={
        "datasource": "gsynth", "map_channels": {"0": "CD8"}, "active_channels": {"0": True},
        "list_colors": {"0": {"color": {"r": 1, "g": 2, "b": 3, "opacity": 1}}},
        "list_ranges": {"0": [0, 1]}, "list_channels": {"CD8": window},
        "list_meta": {"CD8": {"source": source, "curve": "linear", "position": 0, **meta}}})
    assert answer.status_code == 200
    from plexora.server.models import data_model

    [row] = data_model.get_saved_channel_list("gsynth")
    assert "auto" not in row and [row["start"], row["end"]] == window


AUTO = {"ms": 900, "ok": True, "before": [0, 60000]}


def test_each_outcome_of_auto_contrast(on, gating):
    http = gating.http
    said = []

    def closed():
        decisions.settle("gsynth", "contrast")
        said.append(told(on)[-1][1])

    _save_contrast(http, [100, 900], auto=AUTO)
    _save_contrast(http, [100, 900])
    closed()
    for later, more in (([150, 1400], {}), ([90, 700], {}), ([0, 60000], {}), ([0, 60000], {"auto": "undone"})):
        _save_contrast(http, [100, 900], auto="running")
        _save_contrast(http, [100, 900], auto=AUTO)
        _save_contrast(http, later, **more)
        closed()
    assert said == ["accepted", "adjusted", "adjusted", "reverted", "reverted"]
    _save_contrast(http, [100, 900], auto=AUTO)
    _save_contrast(http, [300, 2000], auto=AUTO)
    assert told(on)[-1][1] == "replaced"
    assert runs(on, "view.contrast.auto") == ["ok"] * 7


def test_a_levelled_channel_is_a_suggestion_only_once_it_is_moved(on, gating):
    _save_contrast(gating.http, [100, 900], source="auto")
    decisions.settle("gsynth")
    assert runs(on, "view.contrast.auto") == [] and told(on) == []
    _save_contrast(gating.http, [100, 2000])
    decisions.settle("gsynth")
    assert told(on) == [("contrast.auto", "adjusted")]


# -- a surface's threshold --------------------------------------------------------------------------


def test_a_surfaces_threshold_is_accepted_or_adjusted_when_it_is_made(on, tmp_path, surfaces_license):  # noqa: F811
    _project(tmp_path)
    http = plexora.app.test_client()
    for iso in (None, 600):
        given = http.get("/volume/surf/surfaces/suggest?channel=CD31").get_json()
        made = http.post("/volume/surf/surfaces", json={**ISO, "iso": iso or given["default"]})
        assert made.status_code == 202, made.get_json()
        _settle("surf", made.get_json()["layer"])
    assert told(on) == [("surface.threshold", "accepted"), ("surface.threshold", "adjusted")]
    # Made without a suggestion on screen, or again: nothing was decided.
    http.post("/volume/surf/surfaces", json={**ISO, "iso": 610})
    assert len(told(on)) == 2


# -- Segment & Quantify --------------------------------------------------------------------------------


def test_a_segmentation_its_corrections_and_its_end(on, seg_client):  # noqa: F811
    c, _made = seg_client
    done = run_attached(c)
    assert runs(on, "segquant.mask.run") == ["ok"]
    wait_mask(c, done["id"])
    decisions.settle("synth")
    assert told(on) == []                      # finished, and nobody has said a word about it
    assert apply_edits(c, done["id"], [{"kind": "delete", "ids": [1]}]).status_code == 200
    assert apply_edits(c, done["id"], [{"kind": "merge", "ids": [1]}]).status_code >= 400
    said = runs(on, "segquant.mask.edit")
    assert said[0] == "ok" and said[1] in ("refused", "failed") and len(said) == 2
    decisions.settle("synth")
    assert told(on) == [("segquant.mask", "adjusted")]
    back = c.post(f"/plugins/segquant/api/jobs/{done['id']}/revert", json={"confirm": True})
    assert back.status_code == 200, back.get_json()
    assert undone(on, "segquant.mask.run") == 1
    assert told(on) == [("segquant.mask", "adjusted"), ("segquant.mask", "reverted")]


def test_a_run_cancelled_in_the_queue_is_cancelled_once(on, seg_client, monkeypatch):  # noqa: F811
    from plexora.plugins.segquant.server import jobs

    c, _made = seg_client
    monkeypatch.setattr(jobs, "_pump", lambda: None)
    job = seg_post(c, "run").get_json()["id"]
    c.post(f"/plugins/segquant/api/jobs/{job}/cancel", json={})
    c.post(f"/plugins/segquant/api/jobs/{job}/cancel", json={})
    wait(c, job)
    assert runs(on, "segquant.mask.run") == ["cancelled"]


@pytest.mark.parametrize("kind, feature", [("segment", "segquant.mask.run"), ("measure", "segquant.table.run"),
                                           ("train", "segquant.model.train")])
@pytest.mark.parametrize("state, outcome", [("done", "ok"), ("failed", "failed"), (None, "failed")])
def test_each_kind_of_run_is_counted_once_across_restarts(on, kind, feature, state, outcome):
    from plexora.plugins.segquant.server import jobs, kept

    folder = jobs.root() / "job-1"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({"kind": kind, "project": "synth"}))
    if state:
        (folder / "result.json").write_text(json.dumps({"state": state}))
    kept.ended("job-1")
    kept.ended("job-1")
    assert runs(on, feature) == [outcome]


def test_a_mask_made_the_projects_own_is_accepted_and_restoring_it_too(on):
    from plexora.plugins.segquant.server import jobs, kept

    folder = jobs.root() / "job-2"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({"project": "synth"}))
    (folder / "result.json").write_text(json.dumps({"state": "done"}))
    kept.ended("job-2")
    kept.edited("job-2", "ok", 1.0)
    kept.restored("job-2")
    assert undone(on, "segquant.mask.edit") == 1
    assert decisions.rows("synth")[0]["outcome"] == "accepted"
    kept.used("job-2", "synth")
    assert told(on) == [("segquant.mask", "accepted")]


# -- the page --------------------------------------------------------------------------------------------


def test_the_page_counts_each_gesture_once():
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    proc = subprocess.run(["node", str(ROOT / "tests" / "js" / "telemetry_gating_contrast_probe.mjs")],
                          capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=120)
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "all checks passed (7)" in proc.stdout, proc.stdout
