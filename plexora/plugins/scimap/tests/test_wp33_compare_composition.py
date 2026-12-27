"""WP33: Compare groups and Cell composition.

- A type absent from one arm is said in points, never as a fold against the
  pseudocount: "absent in ctrl (0 of 4 images), 4.7% in trt"; one effect scale
  per sentence (COMPUTATIONAL-R5-02, c07_compare_zero).
- Compare offers a per-image Spatial distance or Cell-cell interaction result
  between conditions, with the same replicate gate (BIOLOGIST-08).
- Its refusal says what can still be done and names a one-group column
  plainly (BEGINNER-R5-06, POWER-USER-R5-06, QA-R5-17); below 3 per group the
  blocked row adds the step anyway as a description: no test, no p, no fold
  (owner D14, UX-R5-19).
- Cell composition groups by the confirmed condition, never a QC column or an
  unconfirmed "batch"; on a cohort the bars read "P01 · reactive", ordered by
  condition, with "No test: 2 reactive vs 1 hyperplasia images" (PRINCIPLES-08,
  PRINCIPLES-24, BIOLOGIST-R5-11); cells per mm² of tissue (BIOLOGIST-10); a
  Cell types step's named states, within each type (BIOLOGIST-09).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import adapter, figures, headlines, notebooks, results, tools, views
from plexora.plugins.scimap.server.adapter import RunError

pytest.importorskip("scimappro")


@pytest.fixture
def roles(monkeypatch):
    now = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    return now


def _rows(monkeypatch, rows):
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)


def _work(path=None, images=(), columns=(), **extra):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["m0"], "data_mode": "imaging",
            "columns": [{"name": n, "kind": "category", "n": k} for n, k in columns], **extra}


def _write(path, obs):
    import anndata as ad

    obs = obs.reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in obs.columns:
        if obs[c].dtype == object:
            obs[c] = obs[c].astype("category")
    ad.AnnData(X=np.ones((len(obs), 1), dtype="float32"), obs=obs, var=pd.DataFrame(index=["m0"])).write_h5ad(path)
    return str(path)


def _run(path, eff):
    for step in eff.get("before") or ():
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    if eff.get("key"):
        adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])


# -- c07_compare_zero ---------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def zero(tmp_path_factory):
    """4 v 4 images of 2,000 cells; Treg in no control image, about 5% of each treated one."""
    rng = np.random.default_rng(7)
    frames = []
    for arm in ("ctrl", "trt"):
        for i in range(4):
            k = 0 if arm == "ctrl" else int(round(2000 * 0.05 * (0.9 + 0.2 * rng.random())))
            t = int((2000 - k) * (0.4 + 0.05 * rng.random()))
            labels = ["Treg"] * k + ["T"] * t + ["B"] * (2000 - k - t)
            frames.append(pd.DataFrame({"imageid": f"{arm}{i}", "condition": arm, "ct": labels,
                                        "X_centroid": rng.uniform(0, 500, 2000),
                                        "Y_centroid": rng.uniform(0, 500, 2000)}))
    path = tmp_path_factory.mktemp("zero") / "zero.h5ad"
    return _write(path, pd.concat(frames))


def _zero_setup(monkeypatch, roles, zero):
    images = [f"{a}{i}" for a in ("ctrl", "trt") for i in range(4)]
    _rows(monkeypatch, {img: {"condition": img[:-1]} for img in images})
    roles.update({"ct": "labels", "condition": "samples"})
    return _work(zero, images, [("ct", 3), ("condition", 2)])


def test_computational_r5_02_c07_compare_zero_says_absent_never_189x(monkeypatch, roles, zero):
    work = _zero_setup(monkeypatch, roles, zero)
    eff = tools.effective("compare", {"by": "condition", "reference": "ctrl", "source": "ct"}, work, {"cells": []}, "c1")
    _run(zero, eff)
    body = results.summarize("compare", eff, zero, work)
    head = body["headline"]["strong"] + body["headline"]["rest"]
    assert body["headline"]["strong"].startswith("Treg: absent in ctrl (0 of 4 images), ")
    assert "% in trt" in body["headline"]["strong"]
    # No fold against the pseudocount anywhere: not "189x", not a fold for Treg at all.
    assert "Treg: " in head and not any(tok.endswith("x") and tok[:-1].replace(",", "").replace(".", "").isdigit()
                                        and float(tok[:-1].replace(",", "")) > 20 for tok in head.split())
    assert body["contract"]["no_fold"] == ["Treg"]
    # One effect scale per sentence: the lead is in points, so the rest of it is too.
    assert "then " in head and " points" in head.split("then ", 1)[1].split(". ")[0]
    assert "x" not in head.split("then ", 1)[1].split(". ")[0]
    # The table: Treg first, its fold and interval empty, a note saying why.
    cols = [c["key"] for c in body["table"]["columns"]]
    treg = body["table"]["rows"][0]
    assert treg[0] == "Treg" and treg[cols.index("effect")] is None and treg[cols.index("lo")] is None
    assert treg[cols.index("note")].startswith("No fold: absent in ctrl (0 of 4 images)")


def test_computational_r5_02_a_fold_lead_keeps_folds_and_names_absent_types_without_one():
    rows = [{"feature": "T", "effect": 1.2, "effectType": "log2ShareRatio", "floor_arm": "", "share_difference": 9.0},
            {"feature": "B", "effect": -0.5, "effectType": "log2ShareRatio", "floor_arm": "", "share_difference": -3.0},
            {"feature": "Treg", "effect": float("nan"), "effectType": "log2ShareRatio", "floor_arm": "both",
             "share_difference": 0.01}]
    made = headlines.compare(rows, {"groups": ["ctrl", "trt"], "reference": "ctrl", "canReachAlpha": True,
                                    "minP": 0.01, "nPerGroup": [4, 4]})
    text = made["headline"]["strong"] + made["headline"]["rest"]
    assert made["headline"]["strong"].startswith("T: 2.3x the share in trt vs ctrl")
    assert "then B 0.71x" in text and "Treg" not in text.split(".")[0]


# -- BIOLOGIST-08: a spatial result between conditions -----------------------------------------------------


@pytest.fixture(scope="module")
def spaced(tmp_path_factory):
    """3 v 3 images; in the treated ones T cells sit next to B cells."""
    rng = np.random.default_rng(3)
    frames = []
    for arm in ("ctrl", "trt"):
        for i in range(3):
            n = 600
            x, y = rng.uniform(0, 600, n), rng.uniform(0, 600, n)
            ct = np.where(x < 300, "T", "B") if arm == "ctrl" else rng.choice(["T", "B"], n)
            frames.append(pd.DataFrame({"imageid": f"{arm}{i}", "condition": arm, "ct": ct,
                                        "X_centroid": x, "Y_centroid": y}))
    path = tmp_path_factory.mktemp("spaced") / "spaced.h5ad"
    return _write(path, pd.concat(frames))


def test_biologist_08_compare_offers_a_distance_result_between_conditions(monkeypatch, spaced):
    images = [f"{a}{i}" for a in ("ctrl", "trt") for i in range(3)]
    adapter.execute(spaced, "sp.spatialDistance", {"phenotype": "ct", "imageId": "imageid",
                                                   "label": "spatialDistance"}, label="spatialDistance")
    _rows(monkeypatch, {img: {"condition": img[:-1]} for img in images})
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["condition"])
    work = _work(spaced, images, [("ct", 2), ("condition", 2)], uns=["spatialDistance", "spatialDistance_samples"])
    done = {"id": "c_d", "tool": "distance", "run": {"status": "done", "effective": {
        "label": "spatialDistance", "inputs": {"source": "ct"}}}}
    document = {"cells": [done]}
    # The distance step's per-image table is a result Compare can read; it is not a column of cells.
    found = tools.column_roles(document, work)
    assert found.get("spatialDistance") == "result" and "spatialDistance" not in tools.columns_for("labels", found)
    assert tools.columns_for("result", found) == ["spatialDistance"]
    field = {f["name"]: f for f in tools.TOOLS["compare"]["fields"]}
    assert ["result", "A spatial result"] in field["what"]["choices"] and field["result"]["role"] == "result"
    eff = tools.effective("compare", {"by": "condition", "what": "result", "reference": "ctrl"}, work, document, "c1")
    k = eff["kwargs"]
    assert k["what"] == "result" and k["values"] == "spatialDistance" and k["replicateBy"] == "imageid"
    assert eff["inputs"] == {"result": "spatialDistance", "by": "condition"}
    assert "From spatialDistance" in tools.chips("compare", eff, work)
    _run(spaced, eff)
    body = results.summarize("compare", eff, spaced, work)
    assert body["table"]["columns"][0]["label"] == "Pair"
    assert " to " in body["table"]["rows"][0][0]  # "T to B", never SCIMAP Pro's "T::B"
    assert "cell types" not in body["headline"]["rest"] and body["unit"]["text"].startswith("6 images")
    c = views.context("compare", eff, work)
    assert views.spec("compare", views.find("compare", "forest", c), c, {})["title"] == "Difference in distance"
    # The replicate gate is the same: 2 v 1 is refused before anything runs.
    _rows(monkeypatch, {"a": {"condition": "x"}, "b": {"condition": "x"}, "c": {"condition": "y"}})
    with pytest.raises(RunError) as said:
        tools.effective("compare", {"by": "condition", "what": "result"}, _work(spaced, ["a", "b", "c"],
                        [("condition", 2)], uns=["spatialDistance", "spatialDistance_samples"]), document, "c1")
    assert said.value.code == "too_few_samples"


# -- the refusal and the description (BEGINNER-R5-06, POWER-USER-R5-06, QA-R5-17, UX-R5-19) --------------


TONSIL = {"tonsil_LSP1": {"patient": "P01", "condition": "reactive", "timepoint": "baseline"},
          "tonsil_LSP2": {"patient": "P02", "condition": "reactive", "timepoint": "baseline"},
          "tonsil_LSP3": {"patient": "P03", "condition": "hyperplasia", "timepoint": ""}}


def _tonsil_work(path=None):
    return _work(path, list(TONSIL), [("celltypes", 3), ("patient", 3), ("condition", 2), ("timepoint", 1),
                                      ("batch", 3), ("spatialOutlier_size", 2)])


def _tonsil_roles(roles):
    roles.update({"celltypes": "labels", "patient": "samples", "condition": "samples", "timepoint": "samples",
                  "batch": "labels", "spatialOutlier_size": "flags"})


def test_power_user_r5_06_beginner_r5_06_refusal_says_too_few_and_what_can_still_be_done(monkeypatch, roles):
    _rows(monkeypatch, TONSIL)
    _tonsil_roles(roles)
    with pytest.raises(RunError) as said:
        tools.effective("compare", {"by": "condition"}, _tonsil_work(), {"cells": []}, "c1")
    err = said.value
    assert err.code == "too_few_samples" and err.title == "Too few samples to test"
    assert "condition has hyperplasia 1, reactive 2" in err.message
    assert err.action == {"label": "Show composition per image by condition", "kind": "add_step",
                          "target": "composition"}
    # Stored with the run as the page reads it; Retry gives way to the action and "Change the grouping".
    stored = err.to_dict()
    assert stored["title"] == "Too few samples to test" and stored["action"]["kind"] == "add_step"
    from plexora.plugins.scimap.server import errors

    assert errors.translate(err) is err and errors.STATUS["too_few_samples"] == 400


def test_qa_r5_17_a_one_group_column_is_named_plainly(monkeypatch, roles):
    _rows(monkeypatch, TONSIL)
    _tonsil_roles(roles)
    with pytest.raises(ValueError, match=r"^timepoint has one group \(baseline\) and 1 blank image"):
        tools.effective("compare", {"by": "timepoint"}, _tonsil_work(), {"cells": []}, "c1")


def test_ux_r5_19_the_blocked_row_adds_compare_as_a_description(monkeypatch):
    from plexora.plugins.scimap.server import graph

    monkeypatch.setattr(graph, "offer", lambda tool_id, ctx: {"fix": {"text": "Add samples to each group",
                                                                      "need": "replicates"}})
    monkeypatch.setattr(graph, "Context", lambda *a, **k: None)
    availability = {"compare": {"enabled": False, "reason": "Needs 3 samples per group (condition: hyperplasia 1, "
                                                            "reactive 2)"}}
    notebooks._offer_fixes({"cells": []}, {}, {"installed": True, "compatible": True}, availability, {})
    assert availability["compare"]["fix"] == {"label": "Add anyway", "action": "add", "tool": "compare",
                                              "params": {"describe": True}}
    assert availability["compare"]["reason"].startswith("Needs 3 samples per group")


@pytest.fixture(scope="module")
def tonsil(tmp_path_factory):
    """Three tonsil images (LSP1, LSP2 reactive, LSP3 hyperplasia), positions in µm, a batch column that is
    the image again and a quality flag."""
    rng = np.random.default_rng(11)
    frames = []
    for k, (img, meta) in enumerate(TONSIL.items()):
        n = 900
        frames.append(pd.DataFrame({"imageid": img, "patient": meta["patient"], "condition": meta["condition"],
                                    "batch": img, "spatialOutlier_size": rng.choice(["0.0", "2.0"], n),
                                    "celltypes": rng.choice(["B cell", "T cell", "Macrophage"], n,
                                                            p=[0.5 - 0.1 * k, 0.3, 0.2 + 0.1 * k]),
                                    "X_centroid": rng.uniform(0, 1000, n), "Y_centroid": rng.uniform(0, 1000, n)}))
    path = tmp_path_factory.mktemp("tonsil") / "tonsil.h5ad"
    return _write(path, pd.concat(frames))


def test_ux_r5_19_d14_described_compare_shows_shares_per_image_with_no_test(monkeypatch, roles, tonsil):
    _rows(monkeypatch, TONSIL)
    _tonsil_roles(roles)
    work = _tonsil_work(tonsil)
    step = {"id": "c1", "tool": "compare", "params": {"describe": True}}
    assert notebooks.compare_confirm({"cells": [step]}, step, work, dict(roles)) is None
    eff = tools.effective("compare", {"describe": True}, work, {"cells": []}, "c1")
    assert eff["key"] is None and eff["label"] is None
    assert eff["inputs"] == {"source": "celltypes", "by": "condition", "name_by": "patient"}
    assert eff["display"] == {"described": True, "groups": {"hyperplasia": 1, "reactive": 2}}
    assert "Describe only: no test" in tools.chips("compare", eff, work)
    body = results.summarize("compare", eff, tonsil, work)
    assert body["headline"]["strong"] == "Computed description only"
    rest = body["headline"]["rest"]
    assert "Describe only: fewer than 3 images per group, so no test, no p and no fold." in rest
    assert " x the share" not in rest and "p <" not in rest and "adjusted p" not in rest
    assert body["contract"]["p_read"] is False and body["contract"]["tested"] is False
    assert body["unit"]["text"].startswith("3 images") and "test" not in body["unit"]["text"]
    assert "table" not in body or not body.get("table")
    # The page: the shares side by side within each condition, titled as a description.
    c = views.context("compare", eff, work)
    assert views.primary("compare", c).id == "described"
    assert {v.id for v in views.offered("compare", c)} == {"described"}
    spec = views.spec("compare", views.find("compare", "described", c), c, {})
    assert spec["title"] == "Describe only: fewer than 3 images per group, so no test"
    assert spec["kwargs"]["groupBy"] == "condition" and spec["kwargs"]["xAxis"] == "patient"


# -- composition on the Tonsil cohort (PRINCIPLES-08, PRINCIPLES-24, BIOLOGIST-R5-11) ----------------------


def test_principles_08_biologist_r5_11_composition_defaults_on_the_tonsil_cohort(monkeypatch, roles, tonsil):
    _rows(monkeypatch, TONSIL)
    _tonsil_roles(roles)
    work = _tonsil_work(tonsil)
    eff = tools.effective("composition", {}, work, {"cells": []}, "c1")
    assert eff["inputs"] == {"source": "celltypes", "by": "condition", "name_by": "patient"}
    # The sample table's groupings only: never batch (not in the sample table), never the QC column, never the
    # patient id (one image each).
    assert eff["display"]["splits"] == ["condition"]
    assert "Per image, by condition" in tools.chips("composition", eff, work)
    c = views.context("composition", eff, work)
    assert c.splits == ["condition"]
    assert views.primary("composition", c).id == "grouped"
    spec = views.spec("composition", views.find("composition", "grouped", c), c, {})
    k = spec["kwargs"]
    assert k["groupBy"] == "condition" and k["xAxis"] == "patient" and k["tickFormat"] == "{x} · {group}"
    assert spec["title"] == "Share of cells per image, by condition" and "batch" not in spec["title"]
    assert view_controls(c)["groupby"]["choices"] == ["condition"]
    body = results.summarize("composition", eff, tonsil, work)
    assert body["images"] == ["tonsil_LSP3", "tonsil_LSP1", "tonsil_LSP2"]  # hyperplasia, then reactive
    assert body["image_labels"]["tonsil_LSP1"] == "P01 · reactive"
    assert "No test: 2 reactive vs 1 hyperplasia images (describes only)." in body["headline"]["rest"]
    # The page's bars carry the same labels, from SCIMAP Pro's own figure.
    entry = figures.draw("composition", eff, tonsil, work, "grouped", {})
    ticks = [t for axis in ("xaxis",) for t in (entry["figure"]["layout"].get(axis) or {}).get("ticktext") or []]
    assert "P01 · reactive" in ticks and "P03 · hyperplasia" in ticks, entry.get("error")


def view_controls(c):
    return views.catalogue("composition", c)["controls"]


def test_principles_08_an_older_run_never_groups_by_a_quality_flag(roles):
    work = _work(None, ["a"], [("ct", 3), ("spatialOutlier_size", 2), ("condition", 2)])
    c = views.context("composition", {"inputs": {"source": "ct"}}, work)
    assert "spatialOutlier_size" not in c.splits and c.splits == ["condition"]


# -- cells per mm² (BIOLOGIST-10) ---------------------------------------------------------------------------


def test_biologist_10_cells_per_mm2_on_a_micron_image(monkeypatch, roles, tonsil):
    _rows(monkeypatch, TONSIL)
    _tonsil_roles(roles)
    work = dict(_tonsil_work(tonsil), coordinate_unit="um")
    eff = tools.effective("composition", {}, work, {"cells": []}, "c1")
    assert eff["display"]["density"] == {"microns": 1.0, "bin": 50.0}
    body = results.summarize("composition", eff, tonsil, work)
    found = body["density"]
    assert found["kinds"][0] == "All cells"
    # 900 cells spread over 1 mm x 1 mm: about 900 per mm² of the tissue the cells cover.
    assert all(800 <= row[0] <= 1200 for row in found["per_mm2"]), found["per_mm2"]
    assert "cells per mm² of tissue, the area being the 50 µm squares that hold a cell" in body["headline"]["rest"]
    c = views.context("composition", eff, work)
    # A bar per image, and the same numbers as a table (2026-12-27).
    bars = figures.draw("composition", eff, tonsil, work, "density", {})
    assert bars["kind"] == "lines" and bars["call"].startswith("sm.tl.cellDensity(")
    entry = figures.draw("composition", eff, tonsil, work, "density_table", {})
    assert entry["kind"] == "rows" and entry["call"].startswith("sm.tl.cellDensity(")
    assert entry["title"].startswith("Cells per mm² of tissue (area: the 50 µm squares")
    assert entry["table"]["rows"][0][0] == "P03 · hyperplasia"
    assert [col["label"] for col in entry["table"]["columns"]][:3] == ["Image", "Tissue mm²", "All cells /mm²"]
    assert {"density", "density_table"} <= {v.id for v in views.offered("composition", c)}


def test_biologist_10_pixels_without_a_pixel_size_ask_for_it(monkeypatch, roles, tonsil):
    _rows(monkeypatch, TONSIL)
    _tonsil_roles(roles)
    work = _tonsil_work(tonsil)  # px, no pixel size on record
    eff = tools.effective("composition", {}, work, {"cells": []}, "c1")
    assert "density" not in eff["display"] and eff["display"]["density_ask"].startswith("Cells per mm² needs the pixel size")
    body = results.summarize("composition", eff, tonsil, work)
    assert "density" not in body and body["notes"][0]["text"].startswith("Cells per mm² needs the pixel size")
    assert "density" not in {v.id for v in views.offered("composition", views.context("composition", eff, work))}


# -- named states within each type (BIOLOGIST-09) ------------------------------------------------------------


def test_biologist_09_the_state_column_is_offered_and_drawn_within_each_type(monkeypatch, tmp_path):
    rng = np.random.default_rng(5)
    n = 600
    types = rng.choice(["Macrophage", "T cell"], n)
    state = np.where((types == "Macrophage") & (rng.random(n) < 0.4), "M2-like macrophage",
                     np.where(rng.random(n) < 0.1, "Proliferating (cycling) cell", "none"))
    obs = pd.DataFrame({"imageid": rng.choice(["a", "b"], n), "celltypes": types, "celltypes_state": state,
                        "X_centroid": rng.uniform(0, 100, n), "Y_centroid": rng.uniform(0, 100, n)})
    path = _write(tmp_path / "states.h5ad", obs)
    work = _work(path, ["a", "b"], [("celltypes", 2), ("celltypes_state", 3)])
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    cell = {"id": "c_ct", "tool": "celltypes", "run": {"status": "done", "outputs": ["obs:celltypes"],
                                                        "effective": {"key": "tl.autoPhenotype", "label": "celltypes",
                                                                      "inputs": {}}}}
    document = {"cells": [cell]}
    found = tools.column_roles(document, work)
    assert found["celltypes_state"] == "states"
    assert "celltypes_state" in tools.columns_for("labels_states", found)
    assert "celltypes_state" not in tools.columns_for("labels", found)
    field = next(f for f in tools.TOOLS["composition"]["fields"] if f["name"] == "source")
    assert field["role"] == "labels_states"
    # Never the default: the cell labels are.
    assert tools.default_choice("labels_states", tools.columns_for("labels_states", found), found, document) \
        == "celltypes"
    monkeypatch.setattr(tools, "column_roles", lambda d, w: found)
    eff = tools.effective("composition", {"source": "celltypes_state"}, work, document, "c2")
    c = views.context("composition", eff, work)
    assert c.state_of == "celltypes" and views.primary("composition", c).id == "states"
    spec = views.spec("composition", views.find("composition", "states", c), c, {})
    assert spec["kwargs"]["xAxis"] == "celltypes" and spec["kwargs"]["yAxis"] == "celltypes_state"
    assert spec["kwargs"]["groupBy"] == "imageid" and spec["kwargs"]["method"] == "percent"
    assert spec["title"] == "Share of each type's cells in each state, per image"
    entry = figures.draw("composition", eff, path, work, "states", {})
    assert "figure" in entry, entry.get("error")
    body = results.summarize("composition", eff, path, work)
    assert "M2-like macrophage" in body["categories"]


def test_ux_r5_19_principles_24_a_description_runs_without_the_confirm_and_the_form_shows_the_condition(
        monkeypatch, roles, tonsil):
    """The described step runs at once (it tests nothing to confirm); a testing Compare still asks, and its form
    shows the condition compare_prefill proposes, never the patient id first in table order."""
    _rows(monkeypatch, TONSIL)
    _tonsil_roles(roles)
    work = _tonsil_work(tonsil)
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell_id: work)
    described = {"id": "c_d", "tool": "compare", "params": {"describe": True}, "run": None}
    testing = {"id": "c_t", "tool": "compare", "params": {}, "run": None}
    document = {"cells": [described, testing], "context": {}, "data": []}
    eff = notebooks._effective_now(document, "c_d", "compare")
    assert eff["key"] is None and eff["display"]["described"] is True
    with pytest.raises(RunError) as asked:
        notebooks._effective_now(document, "c_t", "compare")
    assert asked.value.detail["reason"] == "confirm"
    shown = notebooks._cell_view(testing, document, work, dict(roles))
    assert shown["choice_defaults"]["by"] == "condition"


def test_ux_r5_19_the_export_of_a_description_draws_the_shares_and_runs_no_test():
    from plexora.plugins.scimap.server import export

    run = {"effective": {"key": None, "label": None, "kwargs": {"groupBy": "celltypes", "imageId": "imageid"},
                         "inputs": {"source": "celltypes", "by": "condition"}, "display": {"described": True}}}
    lines = export._call_lines({"tool": "compare"}, run, {})
    assert lines[0].startswith("# Describe only: fewer than 3 images per group")
    assert "groupBy='condition'" in lines[1] and not any("compareGroups" in line for line in lines)
