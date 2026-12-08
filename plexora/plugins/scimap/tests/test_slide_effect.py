"""The slide effect check (owner, 2026-12-06): SCIMAP Pro's `pp.detectBatchEffect` after Check quality, and after
Clustering on its clusters; the verdict on the run, the offer to insert Batch correction before Clustering, the
notes per recommendation, the guided Batch correction stage and the notebook summary's attention row.

The plan, the offers and the rail are tested without SCIMAP Pro; the report is read back through SCIMAP Pro's own
`report` once, on a small table with one image's background lifted."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import adapter, gates, guide, install, notebooks, results, slide, tools, workflow

STATIC = Path(__file__).resolve().parents[1] / "static"
WORK = {"markers": ["CD3", "CD8", "CD20"], "image_column": "imageid", "images": ["a", "b", "c"],
        "columns": [{"name": "km", "kind": "category", "n": 3}], "raw": True, "x_logged": False, "exists": True,
        "data_mode": "imaging", "layers": ["X", "log"], "uns": []}


@pytest.fixture
def engine(monkeypatch):
    """A SCIMAP Pro with pp.detectBatchEffect (taking `condition`) and the cluster-name calls."""
    have = {"pp.detectBatchEffect", "tl.nameClusters", "sc.rankFeatures"}
    params = {("pp.detectBatchEffect", "condition"), ("tl.nameClusters", "rankLabel")}
    monkeypatch.setattr(install, "has_function", lambda key: key in have)
    monkeypatch.setattr(install, "has_param", lambda key, name: (key, name) in params)
    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: False if f == "quality_checks" else real(f))
    monkeypatch.setattr(tools, "compare_prefill", lambda document, work, roles: {"by": None})
    return have


def _digest(verdict="strong", recommendation="integrate", **extra):
    found = {"verdict": verdict, "recommendation": recommendation, "n_images": 4, "n_judged": 4,
             "flagged": ["c"] if verdict in ("strong", "some") else [], "markers": ["CD3", "CD8", "CD20"],
             "mixing": 0.4, "background": True, "splits": [], "specific": 0, "nested": False, **extra}
    found["headline"] = results.slide_headline(found)
    found["why"] = "why"
    return found


def _cell(cid, tool, found=None, state="done", params=None, data_id=None):
    run = {"status": "done", "run_id": f"r_{cid}", "effective": {"label": cid}} if state == "done" else None
    if run is not None and found is not None:
        run["slide_effect"] = found
    cell = {"id": cid, "tool": tool, "params": dict(params or {}), "run": run, "state": state, "created_at": 1}
    if data_id:
        cell["data_id"] = data_id
    return cell


def _notes(cells, flow=None):
    doc = {"id": "nb", "cells": cells}
    return slide.notes(doc, lambda c: {**WORK, "obsm": []}, flow)


# -- the calls --------------------------------------------------------------------------------------------------


def test_check_quality_runs_the_check_after_itself(engine):
    eff = tools.effective("quality", {}, WORK, {"cells": [{"id": "q", "tool": "quality", "params": {}}]}, "q")
    check = [s for s in eff["after"] if s["key"] == "pp.detectBatchEffect"]
    assert len(check) == 1 and check[0]["role"] == "slide" and check[0]["optional"] is True
    assert check[0]["label"] == tools.slide_label(eff["label"]) == eff["checks"]["slide"]
    assert check[0]["kwargs"] == {"imageId": "imageid", "label": check[0]["label"]}
    assert f"uns:{check[0]['label']}" in check[0]["writes"]


def test_the_condition_is_compare_groups_proposal_and_never_a_batch_column(engine, monkeypatch):
    monkeypatch.setattr(tools, "compare_prefill", lambda document, work, roles: {"by": "condition"})
    call = tools.slide_call({}, WORK, "q", "imageid", roles={})
    assert call["kwargs"]["condition"] == "condition"
    monkeypatch.setattr(tools, "compare_prefill", lambda document, work, roles: {"by": "slide"})
    assert "condition" not in tools.slide_call({}, WORK, "q", "imageid", roles={})["kwargs"]


def test_no_check_without_the_function_and_not_assessed_on_one_image(engine, monkeypatch):
    doc = {"cells": [{"id": "q", "tool": "quality", "params": {}}]}
    one = {**WORK, "images": ["a"]}
    eff = tools.effective("quality", {}, one, doc, "q")
    assert not [s for s in eff.get("after") or () if s["key"] == "pp.detectBatchEffect"]
    assert eff["checks"]["slide_skipped"] == "one image"
    said = results.slide_not_assessed()
    assert said["verdict"] == "not assessed" and said["headline"] == {"strong": "Slide effect: not assessed", "rest": ""}
    # A SCIMAP Pro without it: nothing run, nothing said.
    monkeypatch.setattr(install, "has_function", lambda key: False)
    eff = tools.effective("quality", {}, WORK, doc, "q")
    assert not [s for s in eff.get("after") or () if s["key"] == "pp.detectBatchEffect"]
    assert "slide" not in eff["checks"] and "slide_skipped" not in eff["checks"]
    assert tools.slide_call(doc, WORK, "q", "imageid", roles={}) is None


def test_clustering_checks_its_clusters_after_the_names_and_skips_mixing_check_quality_measured(engine, monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"km": "clusters"})
    doc = {"cells": [_cell("q", "quality", _digest()), {"id": "c1", "tool": "cluster", "params": {}}]}
    eff = tools.effective("cluster", {"method": "kmeans", "k": 3, "label": "km"}, WORK, doc, "c1")
    keys = [s["key"] for s in eff["after"]]
    assert keys.index("tl.nameClusters") < keys.index("pp.detectBatchEffect")
    check = eff["after"][keys.index("pp.detectBatchEffect")]
    assert check["kwargs"]["groupBy"] == "km" and check["kwargs"]["mixing"] is False
    # No Check quality verdict: the mixing is measured here.
    doc = {"cells": [{"id": "c1", "tool": "cluster", "params": {}}]}
    eff = tools.effective("cluster", {"method": "kmeans", "k": 3, "label": "km"}, WORK, doc, "c1")
    assert "mixing" not in [s for s in eff["after"] if s["key"] == "pp.detectBatchEffect"][0]["kwargs"]


def test_clustering_on_corrected_values_makes_no_check(engine, monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"km": "clusters"})
    monkeypatch.setattr(tools, "representation", lambda p, document, work: "integrate_harmony_imageid")
    doc = {"cells": [{"id": "c1", "tool": "cluster", "params": {}}]}
    try:
        eff = tools.effective("cluster", {"method": "kmeans", "k": 3, "label": "km"}, WORK, doc, "c1")
    except ValueError:
        pytest.skip("a corrected input needs a stored representation here")
    assert not [s for s in eff.get("after") or () if s["key"] == "pp.detectBatchEffect"]


class _Job:
    cancel_requested = False

    def say(self, _text):
        pass


def test_an_optional_check_that_fails_never_fails_the_step(monkeypatch):
    ran = []

    def execute(path, key, kwargs, **kw):
        ran.append(key)
        if key == "pp.detectBatchEffect":
            raise RuntimeError("no")
        return {"outputs": []}

    monkeypatch.setattr(adapter, "execute", execute)
    eff = {"key": "sp.filterSpatialOutliers", "kwargs": {}, "label": "q",
           "after": [{"key": "pp.detectBatchEffect", "kwargs": {}, "label": "q_slide", "optional": True}]}
    outcome, _ = notebooks._calls({"path": "x.h5ad"}, eff, {}, "r1", _Job(), [])  # noqa: SLF001
    assert ran == ["sp.filterSpatialOutliers", "pp.detectBatchEffect"]
    assert outcome["skipped_after"] == ["q_slide"]
    eff["after"][0]["optional"] = False
    with pytest.raises(RuntimeError):
        notebooks._calls({"path": "x.h5ad"}, eff, {}, "r1", _Job(), [])  # noqa: SLF001


# -- the report --------------------------------------------------------------------------------------------------


def _report(verdict="strong", recommendation="integrate"):
    images = pd.DataFrame({"cells": [900, 800, 700], "judged": [True, True, True], "shift": [0.01, 0.02, 0.58],
                           "direction": [-0.01, 0.0, 0.57], "markersShifted": [0, 0, 3],
                           "topMarkers": ["", "", "CD20 +0.61, CD45 +0.60, KI67 +0.60"],
                           "mixing": [0.8, 0.79, 0.05], "specificClusters": [0, 0, 1]},
                          index=pd.Index(["a", "b", "c"], name="image"))
    markers = pd.DataFrame({"background": [1.0] * 4, "range": [1.0] * 4, "spread": [0.3, 0.1, 0.2, 0.0],
                            "imagesShifted": [1, 1, 1, 0], "judged": [True] * 4},
                           index=pd.Index(["CD3", "CD20", "CD45", "DAPI"], name="marker"))
    return {"verdict": verdict, "recommendation": recommendation, "reasons": ["Background is shifted.", "Mixing."],
            "images": images, "markers": markers, "clusters": None,
            "splits": [{"name": "T cell", "clusters": {"3": "a, b", "7": "c"}}],
            "summary": {"nImages": 3, "nJudged": 3, "mixing": 0.55, "backgroundJudged": True, "specificClusters": 1,
                        "conditionNested": False, "flaggedImages": ["c"]},
            "params": {"groupBy": "km", "condition": ""}}


def test_the_report_reads_as_the_verdict_the_images_and_markers_involved_and_one_short_line():
    found = results.slide_record(_report())
    assert found["verdict"] == "strong" and found["recommendation"] == "integrate"
    assert found["flagged"] == ["c"] and found["n_judged"] == 3
    # The flagged image's own drivers first, then the other shifted markers by spread; never an unshifted one.
    assert found["markers"] == ["CD20", "CD45", "KI67", "CD3"]
    assert found["headline"] == {"strong": "Slide effect: strong",
                                 "rest": " in 1 of 3 images (background shifted in CD20, CD45…)"}
    assert found["why"].startswith("Negative cells read brighter in c; 1 suggested name split by image")
    assert found["splits"] == [{"name": "T cell", "clusters": {"3": "a, b", "7": "c"}}]
    assert found["group_by"] == "km" and found["condition"] is None
    assert [r["image"] for r in found["images"]] == ["a", "b", "c"] and found["images"][2]["mixing"] == 0.05
    kept = slide.digest_of(found)
    assert "images" not in kept and "marker_rows" not in kept and kept["headline"] == found["headline"]


def test_a_clean_report_says_none_across_the_images():
    report = _report("none", "none")
    report["summary"] = {**report["summary"], "flaggedImages": [], "mixing": 1.02, "specificClusters": 0}
    report["splits"] = []
    report["markers"]["imagesShifted"] = 0
    found = results.slide_record(report)
    assert found["headline"] == {"strong": "Slide effect: none", "rest": " across 3 images"}
    assert found["why"] == "Backgrounds agree; images mix well (1.02, where 1 is fully mixed)."


def test_scimap_pro_writes_what_the_page_reads(tmp_path):
    sm = pytest.importorskip("scimappro")
    if not hasattr(getattr(sm, "pp", None), "detectBatchEffect"):
        pytest.skip("SCIMAP Pro has no pp.detectBatchEffect")
    import anndata as ad

    rng = np.random.default_rng(0)
    n, markers = 700, [f"M{i}" for i in range(8)]
    blocks, images = [], []
    for i, image in enumerate(("a", "b", "c", "d")):
        x = rng.gamma(1.5, 0.6, (n, len(markers))) + (rng.random((n, len(markers))) < 0.3) * rng.gamma(4, 1.5,
                                                                                                          (n, len(markers)))
        blocks.append(x + (1.5 if image == "d" else 0.0))
        images += [image] * n
    table = ad.AnnData(np.vstack(blocks).astype(np.float32),
                       obs=pd.DataFrame({"imageid": pd.Categorical(images)}, index=[str(i) for i in range(4 * n)]),
                       var=pd.DataFrame(index=markers))
    sm.pp.detectBatchEffect(table, imageId="imageid", label="q_slide", verbose=False, progress=False)
    path = tmp_path / "t.h5ad"
    table.write_h5ad(path)
    found = results.slide_effect(str(path), "q_slide")
    assert found["verdict"] in results.SLIDE_RANK and found["n_judged"] == 4
    assert found["headline"]["strong"] == f"Slide effect: {found['verdict']}"
    assert len(found["images"]) == 4 and all(r["image"] in "abcd" for r in found["images"])
    if found["verdict"] in ("strong", "some"):
        assert "d" in found["flagged"]
    assert results.slide_effect(str(path), "missing") is None


# -- the offers --------------------------------------------------------------------------------------------------


def test_a_correction_is_offered_before_clustering_when_clustering_is_coming():
    said = _notes([_cell("p", "prepare"), _cell("q", "quality", _digest()), _cell("k", "cluster", state="idle")])
    offer = said["q"]["offer"]
    assert offer["tool"] == "batch" and offer["before"] == "k" and offer["label"] == slide.OFFER_LABEL
    assert said["q"]["attention"] == "Slide effect: strong"
    assert said["k"]["kind"] == "before" and said["k"]["offer"]["before"] == "k"
    assert said["k"]["text"] == "Check quality found a strong slide effect in 1 of 4 images."
    # "some" asks for it too when the recommendation is integrate; "none" never.
    assert "offer" in _notes([_cell("q", "quality", _digest("some")), _cell("k", "cluster", state="idle")])["q"]
    clean = _notes([_cell("q", "quality", _digest("none", "none")), _cell("k", "cluster", state="idle")])
    assert "offer" not in clean["q"] and "k" not in clean and "attention" not in clean["q"]


def test_no_offer_without_clustering_coming_or_once_a_correction_is_there():
    assert "offer" not in _notes([_cell("q", "quality", _digest())])["q"]
    said = _notes([_cell("q", "quality", _digest()), _cell("b", "batch", state="idle"), _cell("k", "cluster", state="idle")])
    assert "offer" not in said["q"] and "k" not in said
    corrected = {"use": "integrate_harmony_imageid"}
    work = {**WORK, "obsm": ["integrate_harmony_imageid"]}
    doc = {"id": "nb", "cells": [_cell("q", "quality", _digest()),
                                 _cell("k", "cluster", state="idle", params=corrected)]}
    import plexora.plugins.scimap.server.tools as T

    reps = T.corrected_reps
    T.corrected_reps = lambda document, w: ["integrate_harmony_imageid"]
    try:
        said = slide.notes(doc, lambda c: work, None)
    finally:
        T.corrected_reps = reps
    assert "offer" not in said["q"] and "k" not in said


def test_guided_offers_it_when_the_rail_is_about_to_suggest_clustering():
    stages = [{"id": "quality", "tool": "quality", "status": "done"},
              {"id": "identity", "tool": None, "status": "current",
               "choose": {"chosen": None, "options": [{"id": "gating", "tool": "gate"},
                                                      {"id": "clustering", "tool": "cluster"}]}}]
    flow = {"mode": "guided", "current": "identity", "stages": stages}
    assert "offer" in _notes([_cell("q", "quality", _digest())], flow)["q"]
    stages[1]["choose"]["chosen"] = "gating"
    assert "offer" not in _notes([_cell("q", "quality", _digest())], flow)["q"]
    # On its own Batch correction stage the rail's Next says it: no second prompt.
    flow = {"mode": "guided", "current": "batch", "stages": [{"id": "batch", "tool": "batch", "status": "current"}]}
    assert "offer" not in _notes([_cell("q", "quality", _digest())], flow)["q"]


def test_each_recommendation_says_its_own_thing():
    cells = lambda found: [_cell("q", "quality", found), _cell("k", "cluster", state="idle")]  # noqa: E731
    gated = _notes(cells(_digest(recommendation="per_image_gates")))
    assert "offer" not in gated["q"] and gated["q"]["note"] == {"tone": "info", "text": slide.GATES_NOTE}
    assert "attention" not in gated["q"] and "k" not in gated
    nested = _notes(cells(_digest(recommendation="keep_image_factor", nested=True)))
    note = nested["q"]["note"]
    assert "offer" not in nested["q"] and note["tone"] == "warn" and note["text"] == slide.CONDITION_NOTE
    # Correcting is still possible, never the default: a quiet second choice.
    assert note["anyway"]["label"] == slide.ANYWAY_LABEL and note["anyway"]["tool"] == "batch"
    assert "k" not in nested


def test_clustering_warns_only_when_its_own_check_escalates():
    split = [{"name": "T cell", "clusters": {"3": "a", "7": "c"}}]
    said = _notes([_cell("q", "quality", _digest("none", "none")),
                   _cell("k", "cluster", _digest("some", splits=split))])
    assert said["k"]["kind"] == "cluster" and said["k"]["splits"] == split and said["k"]["offer"]["before"] == "k"
    # The same verdict as Check quality's: nothing new.
    said = _notes([_cell("q", "quality", _digest()), _cell("k", "cluster", _digest(splits=split))])
    assert "k" not in said
    # A higher verdict with nothing from the clusters (the mixing was skipped): not an escalation.
    said = _notes([_cell("q", "quality", _digest("some")), _cell("k", "cluster", _digest())])
    assert "k" not in said
    # No Check quality at all: an image-specific cluster is new.
    said = _notes([_cell("k", "cluster", _digest(specific=1))])
    assert said["k"]["kind"] == "cluster" and said["k"]["attention"] == "Slide effect: strong"


# -- the guided rail ---------------------------------------------------------------------------------------------


def _wdoc(found):
    cells = [_cell("p", "prepare"), _cell("q", "quality", found)]
    return {"id": "nb", "context": {"kind": "project", "id": "a", "name": "a", "projects": ["a", "b", "c"]},
            "working": {"path": "/tmp/x.h5ad"}, "cells": cells,
            "workflow": {"mode": "guided", "guide": "imaging-first-analysis", "status": "active", "choices": {},
                         "skipped": [], "reached": 0, "started_at": 1}}


def _stages(doc):
    # Check quality is done when its flags column exists.
    work = {**WORK, "n_cells": 1000, "columns": [{"name": "q", "kind": "category", "n": 3}]}
    bits = {"availability": {}, "roles": {"q": "flags"}, "data_type": {"mode": "imaging"}, "cells": doc["cells"]}
    return workflow.stages(doc, work, bits)


def test_a_strong_effect_puts_batch_correction_next_with_its_reason(monkeypatch):
    monkeypatch.setattr(workflow, "_cached_check", lambda document, cell: None)
    listed = _stages(_wdoc(_digest()))
    ids = [s["id"] for s in listed]
    assert ids.index("quality") + 1 == ids.index("batch") < ids.index("identity")
    batch = listed[ids.index("batch")]
    assert batch["status"] == "current" and batch["tool"] == "batch"
    assert batch["summary"] == ("Slide effect: strong in 1 of 4 images (background shifted in CD3, CD8…). "
                                "Correct it before clustering.")
    assert listed[ids.index("identity")]["status"] == "locked"


def test_no_batch_stage_without_a_strong_effect_to_correct(monkeypatch):
    monkeypatch.setattr(workflow, "_cached_check", lambda document, cell: None)
    for found in (_digest("none", "none"), _digest("some"), _digest(recommendation="keep_image_factor"), None):
        ids = [s["id"] for s in _stages(_wdoc(found))]
        assert "batch" not in ids and ids[ids.index("quality") + 1] == "identity"


def test_the_guide_checks_the_predicate():
    checker = guide._Checker("x") if hasattr(guide, "_Checker") else None  # noqa: SLF001
    if checker is None:
        assert guide.validate_all() == []
        return
    checker.pred({"slide_effect": {"verdict": ["strong"], "recommendation": ["integrate"]}}, "w", None, None)
    checker.pred({"slide_effect": {"verdict": ["huge"]}}, "w", None, None)
    assert len(checker.errors) == 1


def test_the_guided_check_line_never_says_looks_fine_beside_a_slide_effect():
    body = {"n_cells": 1000, "flagged": 10, "slide_effect": _digest()}
    line = workflow.check_line("quality", body)
    assert line["tone"] == "warn" and line["text"].startswith("Check this first: slide effect strong in 1 of 4 images.")
    body["slide_effect"] = _digest("none", "none")
    assert workflow.check_line("quality", body)["tone"] == "ok"


# -- the page ----------------------------------------------------------------------------------------------------


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


_ATTENTION = r"""
global.window = { ScimapDom: { h() { return {}; }, icon() {} } };
global.document = { createElement: () => ({}) };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const rows = window.ScimapFollow.attention([
    { id: "p", tool: "prepare", state: "done" },
    { id: "q", tool: "quality", state: "done", slide_note: { attention: "Slide effect: strong" } },
    { id: "k", tool: "cluster", state: "failed", slide_note: { attention: "Slide effect: strong" } },
], { quality: { name: "Check quality" }, cluster: { name: "Clustering" } });
process.stdout.write(JSON.stringify(rows.map((r) => [r.id, r.why, r.index])));
"""


def test_needs_attention_lists_a_strong_slide_effect_linking_to_check_quality():
    got = _node(_ATTENTION, str(STATIC / "scimapFollow.js"))
    # A failed step says Failed first; the slide effect is its own row on Check quality.
    assert got == [["q", "Slide effect: strong", 2], ["k", "Failed", 3]]


# -- a condition on its own images: correct by a slide column instead (coordinator, 2026-12-06) -------------------


_SLIDES = {"condition": ["A", "A", "B", "B"] * 50, "slide": ["S1", "S2", "S1", "S2"] * 50,
           "batch": ["i1", "i2", "i3", "i4"] * 50, "patient_slide": ["P1", "P2", "P1", "P2"] * 50}


def _slide_work(*names):
    return {**WORK, "columns": [{"name": n, "kind": "category", "n": 2} for n in names]}


def test_a_slide_column_holding_every_condition_is_the_one_to_correct_by(monkeypatch):
    monkeypatch.setattr(tools, "columns_for", lambda role, roles, work=None: ["imageid", "slide", "batch"])
    read = lambda column: _SLIDES[column]  # noqa: E731
    assert slide.by_column("p", _slide_work("slide", "batch"), {}, "condition", read=read) == "slide"
    # `batch` copies the image (one condition per level): correcting by it would erase the condition too.
    monkeypatch.setattr(tools, "columns_for", lambda role, roles, work=None: ["imageid", "batch"])
    assert slide.by_column("p", _slide_work("batch"), {}, "condition", read=read) is None
    # A column Batch correction does not offer, or no condition: none.
    monkeypatch.setattr(tools, "columns_for", lambda role, roles, work=None: ["imageid"])
    assert slide.by_column("p", _slide_work("slide"), {}, "condition", read=read) is None
    assert slide.by_column("p", _slide_work("slide"), {}, None, read=read) is None


def test_the_offer_corrects_by_that_column_and_the_warning_goes():
    found = _digest(recommendation="keep_image_factor", nested=True, by_column="slide")
    said = _notes([_cell("q", "quality", found), _cell("k", "cluster", state="idle")])
    offer = said["q"]["offer"]
    assert offer["label"] == "Run batch correction by slide" and offer["params"] == {"by": "slide"}
    assert offer["before"] == "k" and "note" not in said["q"]
    assert said["k"]["offer"]["params"] == {"by": "slide"}
    # Without such a column: the one-line warning, the correction by image only as the quiet second choice.
    found = _digest(recommendation="keep_image_factor", nested=True, by_column=None)
    said = _notes([_cell("q", "quality", found), _cell("k", "cluster", state="idle")])
    assert said["q"]["note"]["text"] == slide.CONDITION_NOTE and "offer" not in said["q"] and "k" not in said
    assert slide.CONDITION_NOTE.count(".") == 1 and "condition" in slide.CONDITION_NOTE
    assert said["q"]["note"]["anyway"]["params"] == {}
    assert "by_column" in slide.digest_of({**found, "by_column": "slide"})


def test_a_slide_column_ranked_first_never_takes_the_conditions_place(monkeypatch):
    monkeypatch.setattr(tools, "compare_prefill", lambda document, work, roles: {"by": "slide"})
    tallies = {"slide": ({"S1": 2, "S2": 2}, {"S1": {"a", "c"}, "S2": {"b", "d"}}),
               "condition": ({"A": 2, "B": 2}, {"A": {"a", "b"}, "B": {"c", "d"}})}
    monkeypatch.setattr(tools, "_tallies", lambda document, work, roles: (list(tallies), tallies, list(tallies)))
    assert tools.slide_condition({}, WORK, {}) == "condition"


# -- Check quality's leave-out bar ---------------------------------------------------------------------------------


def test_flagged_by_reads_cell_labels_never_a_batch_column_else_the_image(monkeypatch):
    work = {**WORK, "columns": [{"name": "imageid", "kind": "category"}, {"name": "batch", "kind": "category"},
                                {"name": "q", "kind": "category"}]}
    monkeypatch.setattr(tools, "column_roles", lambda document, w: {"batch": "labels", "q": "flags"})
    assert notebooks._types_column({"cells": []}, work, exclude="q") == "imageid"  # noqa: SLF001
    assert notebooks._types_title("imageid", work) == "Image"  # noqa: SLF001
    monkeypatch.setattr(tools, "column_roles", lambda document, w: {"batch": "labels", "km": "clusters"})
    assert notebooks._types_column({"cells": []}, work, exclude="q") == "km"  # noqa: SLF001
    report = results.by_type_report({"a": {"keep": 90, "edge": 10}, "b": {"keep": 95, "edge": 5}}, "imageid",
                                    title="Image")
    assert report["column_title"] == "Image" and report["by"] == "image"


def test_a_plain_batch_column_is_never_called_batch_correction():
    from plexora.plugins.scimap.server import headlines

    assert headlines.column_title("batch") == "batch"
    assert headlines.column_title("integrate_harmony_imageid") == "Harmony-corrected values"
