"""Batch correction: SCIMAP Pro's `pp.batchMetrics` before and after `pp.integrate`, the corrected representation
Clustering and UMAP can use, and the step's result. No SCIMAP Pro run is needed here: each test reads the calls
the step would make, or a file holding what SCIMAP Pro stores."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import export, graph, headlines, results, tools, views

MARKERS = ["CD3", "CD8", "CD20", "CD68", "DNA1"]


def _work(**extra):
    return {"exists": True, "markers": list(MARKERS), "image_column": "imageid", "layers": ["raw", "X", "log"],
            "images": ["a", "b", "c", "d"], "n_cells": 4000, "obsm": [],
            "columns": [{"name": "imageid", "kind": "category", "n": 4},
                        {"name": "slide", "kind": "category", "n": 2}], **extra}


def _doc(cells=()):
    return {"cells": list(cells), "context": {}}


def _batch_cell(rep="integrate_harmony_imageid", data_id=None):
    cell = {"id": "c_b", "tool": "batch", "params": {},
            "run": {"status": "done", "run_id": "r_b",
                    "effective": {"key": "pp.integrate", "label": "integrate_harmony_imageid",
                                  "kwargs": {"batch": "imageid", "method": "harmony"},
                                  "display": {"rep": rep, "uncorrected": "integrate_harmony_imageid_uncorrected"}}}}
    if data_id:
        cell["data_id"] = data_id
    return cell


# -- the step's calls ---------------------------------------------------------------------------------------------


def test_the_fields_ask_for_the_batch_the_method_and_optional_cell_labels():
    fields = {f["name"]: f for f in tools.TOOLS["batch"]["fields"]}
    assert list(fields) == ["by", "method", "markers", "labels", "components", "theta", "seed", "label"]
    assert fields["markers"]["only"] == "imaging"
    assert tools.TOOLS["batch"]["call"] == "pp.integrate"
    assert fields["method"]["default"] == "harmony"
    assert [c[0] for c in fields["method"]["choices"]] == list(tools.BATCH_METHODS) == ["harmony", "combat"]
    assert fields["by"]["role"] == "batches" and not fields["by"].get("optional")
    assert fields["labels"]["optional"] and fields["labels"]["placeholder"] == "None"
    assert fields["theta"]["show_if"] == {"method": "harmony"} and fields["theta"]["group"] == "advanced"
    # Listed with data preparation (QC), after Normalize and PCA & neighbors, before Clustering.
    order = [t for _k, _t, ids in tools.CATEGORIES for t in ids]
    assert order.index("pca") < order.index("batch") < order.index("cluster")
    assert "batch" in dict((k, ids) for k, _t, ids in tools.CATEGORIES)["qc"]


def test_the_batch_is_the_images_by_default_or_any_sample_column():
    roles = {"slide": "samples", "leiden": "clusters"}
    assert tools.columns_for("batches", roles, _work()) == ["imageid", "slide"]
    # A column of the file named like a batch is offered too; cell labels are not.
    work = _work(columns=_work()["columns"] + [{"name": "Batch", "kind": "category", "n": 3},
                                               {"name": "celltype", "kind": "category", "n": 6}])
    roles = {**roles, "Batch": "labels", "celltype": "labels"}
    assert tools.columns_for("batches", roles, work) == ["imageid", "slide", "Batch"]
    assert tools.default_choice("batches", ["imageid", "slide"], roles, _doc()) == "imageid"


def test_harmony_measures_corrects_the_components_and_measures_again():
    eff = tools.effective("batch", {}, _work(), _doc(), "c_b")
    label = "integrate_harmony_imageid"
    assert eff["label"] == label and eff["named"] == label
    # Imaging: the logged values scaled per marker, then reduced (the nuclear stain left out, as Clustering does).
    assert [b["key"] for b in eff["before"]] == ["pp.scale", "pp.pca"]
    scale, pca = (b["kwargs"] for b in eff["before"])
    assert scale["layer"] == "log" and scale["targetLayer"] == tools.SCALED_LAYER
    assert pca["layer"] == tools.SCALED_LAYER and pca["label"] == f"{label}_uncorrected"
    assert pca["subsetMarkers"] == ["CD3", "CD8", "CD20", "CD68"] and pca["nComps"] == 3
    assert eff["key"] == "pp.integrate"
    assert eff["kwargs"] == {"batch": "imageid", "method": "harmony", "useRep": f"{label}_uncorrected",
                             "label": label, "theta": 2.0, "randomState": 0, "recompute": True}
    # Measured on the same neighbors before and after; without labels, the mixing only.
    metrics = [a for a in eff["after"] if a["key"] == "pp.batchMetrics"]
    assert [m["kwargs"]["useRep"] for m in metrics] == [f"{label}_uncorrected", label]
    assert [m["label"] for m in metrics] == [f"{label}_before", f"{label}_after"]
    assert all(m["kwargs"]["batch"] == "imageid" and "groupBy" not in m["kwargs"] for m in metrics)
    assert eff["inputs"] == {"by": "imageid"}
    shown = eff["display"]
    assert shown["rep"] == label and shown["uncorrected"] == f"{label}_uncorrected" and shown["n_batches"] == 4
    # The marker values are never a target: nothing writes X, raw or log.
    writes = [w for call in eff["before"] + eff["after"] for w in call.get("writes") or ()]
    assert not any(w in ("layers:log", "layers:raw", "X") for w in writes)


def test_combat_corrects_into_a_layer_of_its_own_then_reduces_it(monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"slide": "samples", "celltype": "labels"})
    work = _work(columns=_work()["columns"] + [{"name": "celltype", "kind": "category", "n": 5}])
    eff = tools.effective("batch", {"method": "combat", "by": "slide", "labels": "celltype"}, work, _doc(), "c_b")
    label = "integrate_combat_slide"
    assert eff["label"] == label
    assert eff["kwargs"] == {"batch": "slide", "method": "combat", "layer": "log", "log": False, "label": label,
                             "recompute": True}
    keys = [a["key"] for a in eff["after"]]
    assert keys == ["pp.scale", "pp.pca", "pp.batchMetrics", "pp.batchMetrics"]
    assert eff["after"][0]["kwargs"]["layer"] == label  # the corrected layer, never the log layer
    assert eff["after"][1]["kwargs"]["label"] == f"{label}_pca" and eff["display"]["rep"] == f"{label}_pca"
    assert all(a["kwargs"]["groupBy"] == "celltype" for a in eff["after"][2:])
    assert eff["inputs"] == {"by": "slide", "labels": "celltype"}


def test_the_correction_is_made_on_the_markers_chosen():
    chosen = ["CD3", "CD8", "CD20"]
    eff = tools.effective("batch", {"markers": chosen}, _work(), _doc(), "c_b")
    pca = eff["before"][1]["kwargs"]
    assert pca["subsetMarkers"] == chosen and pca["nComps"] == 2
    assert eff["display"]["markers"] == chosen
    # A column of its own: the correction of every marker is not overwritten.
    assert eff["label"] != "integrate_harmony_imageid" and eff["label"].startswith("integrate_harmony_imageid")
    assert "3 of 5 markers" in tools.chips("batch", eff, _work())
    # ComBat corrects every marker's values, then reduces the chosen ones, before and after.
    eff = tools.effective("batch", {"method": "combat", "markers": chosen}, _work(), _doc(), "c_b")
    assert [c["kwargs"]["subsetMarkers"] for c in eff["before"] + eff["after"] if c["key"] == "pp.pca"] == [chosen] * 2


def test_the_result_name_follows_the_settings():
    assert tools.setting_name("batch", {}, _work()) == "integrate_harmony_imageid"
    assert tools.setting_name("batch", {"method": "combat", "by": "slide"}, _work()) == "integrate_combat_slide"
    assert tools.setting_name("batch", {"theta": 4}, _work()) == "integrate_harmony_imageid_t4"
    assert tools.setting_name("batch", {"components": 10}, _work()) == "integrate_harmony_imageid_pc10"


def test_a_batch_needs_two_values_and_a_column_still_in_the_data():
    with pytest.raises(ValueError, match="needs two or more"):
        tools.effective("batch", {}, _work(images=["a"]), _doc(), "c_b")
    with pytest.raises(ValueError, match="no longer in the data"):
        tools.effective("batch", {"by": "donor"}, _work(), _doc(), "c_b")


def test_on_counts_it_corrects_the_components_pca_and_neighbors_made(monkeypatch):
    work = _work(data_mode="st-cell", obsm=["X_pca"], markers=["A", "B", "C"])
    monkeypatch.setattr(tools, "_field_defaults", lambda said, tool_id: {})
    from plexora.plugins.scimap.server import modes

    monkeypatch.setattr(modes, "advice", lambda document, work: None)
    eff = tools.effective("batch", {}, work, _doc(), "c_b")
    assert eff["before"] == [] and eff["kwargs"]["useRep"] == "X_pca"
    # The components and genes are that step's own: said as they are, and ComBat's values are reduced the same way.
    pca = {"id": "c_p", "tool": "pca", "params": {}, "run": {"status": "done", "effective": {
        "kwargs": {"nNeighbors": 15}, "before": [{"key": "pp.pca", "kwargs": {"nComps": 2, "useHighlyVariable": False}}]}}}
    eff = tools.effective("batch", {}, work, _doc([pca]), "c_b")
    assert "2 components" in tools.chips("batch", eff, work)
    eff = tools.effective("batch", {"method": "combat"}, work, _doc([pca]), "c_b")
    made = next(c["kwargs"] for c in eff["after"] if c["key"] == "pp.pca")
    assert made["nComps"] == 2 and made["useHighlyVariable"] is False
    with pytest.raises(ValueError, match="Run PCA & neighbors first"):
        tools.effective("batch", {}, {**work, "obsm": []}, _doc(), "c_b")


def test_the_sidebar_wants_several_images_and_on_counts_pca(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "supports", lambda feature: True)
    status = {"installed": True, "compatible": True}
    one = tools.availability("batch", _doc(), _work(images=["a"]), status)
    assert one["enabled"] is False and one["reason"] == "Requires a dataset of several images"
    assert tools.availability("batch", _doc(), _work(), status)["enabled"] is True
    counts = tools.availability("batch", _doc(), _work(data_mode="st-cell", layers=["raw", "X", "log"]), status)
    assert counts["reason"] == "Requires PCA & neighbors"
    # What follows it: Clustering and UMAP on the corrected input.
    assert [n["tool"] for n in graph.tool("batch")["next"]] == ["cluster", "umap"]


# -- Clustering and UMAP use it ---------------------------------------------------------------------------------


def test_without_a_correction_clustering_and_umap_call_as_before():
    work = _work(images=["a"])
    for tool_id in ("cluster", "umap"):
        eff = tools.effective(tool_id, {}, work, _doc(), "c_1")
        assert "useRep" not in eff["kwargs"] or eff["kwargs"]["useRep"] is None
        assert "use" not in eff["inputs"]
    assert tools.effective("cluster", {}, work, _doc(), "c_1")["label"] == "leiden_r0p6"
    assert tools.use_choices(_doc(), work) == []


def test_clustering_uses_the_latest_correction_by_default():
    work = _work(obsm=["integrate_harmony_imageid", "integrate_harmony_imageid_uncorrected"])
    doc = _doc([_batch_cell()])
    eff = tools.effective("cluster", {}, work, doc, "c_1")
    k = eff["kwargs"]
    assert k["useRep"] == "integrate_harmony_imageid" and k["useGraph"] is False
    assert k["leidenNearestNeighbors"] == tools.CLUSTER_NEIGHBORS and "subsetMarkers" not in k and "graphKey" not in k
    assert eff["inputs"]["use"] == "integrate_harmony_imageid"
    assert eff["graph"]["from"] == "rep"
    # Named by the corrected input, so a rerun on the marker values writes a column of its own.
    assert eff["label"] == "leiden_r0p6_harmony_imageid"
    assert tools.preview_label(doc, work, {"id": "c_1", "tool": "cluster", "params": {}}) == eff["label"]
    assert "On the Harmony-corrected values, graph of 15 neighbors" in tools.chips("cluster", eff, work)
    # Pinned at the first run: a later correction does not move it.
    assert tools.pins("cluster", {}, eff) == {"use": "integrate_harmony_imageid"}
    assert tools.use_choices(doc, work) == [tools.MARKER_VALUES, "integrate_harmony_imageid"]


def test_the_person_can_choose_the_marker_values_or_a_correction():
    work = _work(obsm=["integrate_harmony_imageid"])
    doc = _doc([_batch_cell()])
    plain = tools.effective("cluster", {"use": tools.MARKER_VALUES}, work, doc, "c_1")
    assert "useRep" not in plain["kwargs"] and plain["label"] == "leiden_r0p6"
    # Markers chosen by hand: the marker values (a representation reads every marker of its correction).
    chosen = tools.effective("cluster", {"markers": ["CD3", "CD8"]}, work, doc, "c_1")
    assert "useRep" not in chosen["kwargs"]
    with pytest.raises(ValueError, match="clear Markers"):
        tools.effective("cluster", {"use": "integrate_harmony_imageid", "markers": ["CD3"]}, work, doc, "c_1")
    with pytest.raises(ValueError, match="no longer in the data"):
        tools.effective("cluster", {"use": "integrate_combat_slide_pca"}, work, doc, "c_1")
    # A correction gone from the data, or made on another data object, is not offered.
    assert tools.corrected_reps(doc, _work(obsm=[])) == []
    assert tools.corrected_reps(_doc([_batch_cell(data_id="sub_1")]), work) == []


def test_a_step_says_which_markers_its_correction_was_made_on():
    work = _work(obsm=["integrate_harmony_imageid"])
    cell = _batch_cell()
    cell["run"]["effective"]["display"]["markers"] = ["CD3", "CD8"]
    doc = _doc([cell])
    assert tools.correction_read({}, doc, work) == {"markers": ["CD3", "CD8"]}
    # Its own markers send it to the uncorrected values, which it says.
    assert tools.correction_read({"markers": ["CD3"]}, doc, work) == {"unused": True}
    assert tools.correction_read({"use": tools.MARKER_VALUES}, doc, work) is None
    assert tools.correction_read({}, _doc(), work) is None
    # A correction made before its markers were kept: every marker.
    assert tools.correction_read({}, _doc([_batch_cell()]), work) == {"markers": None}


def test_umap_lays_out_the_correction_over_a_graph_of_its_own():
    work = _work(obsm=["integrate_harmony_imageid"])
    eff = tools.effective("umap", {}, work, _doc([_batch_cell()]), "c_u")
    k = eff["kwargs"]
    assert k["useRep"] == "integrate_harmony_imageid" and k["useGraph"] is False and "graphKey" not in k
    assert eff["label"] == "umap_n15_md0p1_harmony_imageid"
    plain = tools.effective("umap", {"use": tools.MARKER_VALUES}, work, _doc([_batch_cell()]), "c_u")
    assert plain["label"] == "umap_n15_md0p1" and plain["kwargs"].get("useRep") is None
    assert "On the Harmony-corrected values" in tools.chips("umap", eff, work)


# -- the result ------------------------------------------------------------------------------------------------------


ROWS = [{"metric": "iLISI", "before": 1.31, "after": 3.02, "higher": True, "range": "1 to 4"},
        {"metric": "batchSilhouette", "before": 0.42, "after": 0.81, "higher": True, "range": "0 to 1"}]


def test_the_headline_reads_the_mixing_before_and_after_with_the_small_n_caveat():
    said = headlines.batch(ROWS, 4, "imageid", _work(), method="harmony", rep="integrate_harmony_imageid")
    text = headlines.text(said["headline"])
    # The measures and what Clustering and UMAP can use; the corrected values in words, never their key.
    assert text == ("Image mixing rose: 1.31 → 3.02 (of 4 images; iLISI). Clustering and UMAP can "
                    "use the Harmony-corrected values; the marker values are unchanged.")
    # What iLISI is, the suggestion and the small-n caveat are folded under it.
    notes = [n["text"] for n in said["notes"]]
    assert notes == ["Mixing (iLISI) is how many images each cell's neighbors come from.",
                     "Choose Cell labels to check that cell types stay apart.",
                     "With 4 images, this describes them, not a test. Where a condition differs between images, "
                     "the correction removes it too."]
    assert all(n["kind"] == "caveat" for n in said["notes"])
    combat = headlines.batch(ROWS, 4, "imageid", _work(), method="combat", rep="integrate_combat_imageid_pca")
    assert "Clustering and UMAP can use the ComBat-corrected values" in headlines.text(combat["headline"])
    assert headlines.corrected_words(None) == "the corrected values"
    same = headlines.batch([{**ROWS[0], "after": 1.33}], 4, "slide", _work())
    assert headlines.text(same["headline"]).startswith("Slide mixing barely changed: 1.31 → 1.33 (of 4 slides; iLISI)")
    lost = headlines.batch(ROWS + [{"metric": "labelSilhouette", "before": 0.7, "after": 0.5, "higher": True,
                                    "range": "0 to 1"}], 2, "batch", _work(), labels="celltype")
    assert "Cell types moved closer together (separation 0.70 to 0.50)" in headlines.text(lost["headline"])
    assert "celltype" not in headlines.text(lost["headline"])
    assert any(n["text"].startswith("With 2 batches") for n in lost["notes"])


def test_the_result_shows_scimap_pros_measures_side_by_side(tmp_path):
    import anndata
    import numpy as np
    import pandas as pd

    label = "integrate_harmony_imageid"

    def table(i, s):
        return pd.DataFrame({"value": [i, s], "higherIsBetter": [True, True], "range": ["1 to 4", "0 to 1"],
                             "nCells": [400, 400]}, index=pd.Index(["iLISI", "batchSilhouette"], name="metric"))

    adata = anndata.AnnData(X=np.zeros((4, 2), dtype=np.float32))
    adata.uns[f"{label}_before"] = table(1.2, 0.4)
    adata.uns[f"{label}_after"] = table(3.1, 0.8)
    adata.uns[f"{label}_after_params"] = {"nBatches": 4, "batch": "imageid"}
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    eff = tools.effective("batch", {}, _work(), _doc(), "c_b")
    body = results.summarize("batch", eff, str(path), _work())
    assert body["table"]["columns"][1]["label"] == "Before" and body["table"]["columns"][2]["label"] == "After"
    assert body["table"]["rows"][0] == ["Batch mixing (iLISI)", 1.2, 3.1, "higher", "1 to 4"]
    assert body["headline"]["strong"] == "Image mixing rose: 1.20 → 3.10"
    assert body["unit"]["describes"] is True
    # In your result: the same numbers in words, the measure's name only in the tip.
    from plexora.plugins.scimap.server import reading

    said = reading.in_result("batch", "table", body, mode="imaging")
    assert said[0]["kind"] == "computed" and "1.20 images before the correction and 3.10 after, of 4" in said[0]["text"]
    assert said[-1]["kind"] == "hypothesis" and not reading.jargon_in(said)


def test_the_step_opens_on_before_and_after_side_by_side_then_the_measures(monkeypatch):
    # The views per cell type and per batch need a newer SCIMAP Pro (test_batch_by_type.py).
    monkeypatch.setattr(tools, "slide_condition", lambda *a, **k: None)
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: False)
    eff = tools.effective("batch", {}, _work(), _doc(), "c_b")
    c = views.context("batch", eff, _work())
    assert [v.id for v in views.offered("batch", c)] == ["before", "after", "table"]
    assert [p["view"] for p in views.default_panels("batch", c)] == ["before", "after", "table"]
    assert views.find("batch", "before", c).kw(c, {})["useRep"] == "integrate_harmony_imageid_uncorrected"
    after = views.find("batch", "after", c)
    kw = after.kw(c, {})
    assert kw["useRep"] == "integrate_harmony_imageid" and kw["colorBy"] == "imageid" and kw["showVariance"] is False
    assert views.scatter_spec("pca", kw, c, {})["key"] == "integrate_harmony_imageid"


def test_a_step_kept_on_the_former_default_opens_on_the_new_one():
    """Panels kept as `[table, after]` (a Color by chosen on After) open as Before, After, then the table, Before
    taking After's coloring; any other kept arrangement is the person's and stays."""
    eff = tools.effective("batch", {}, _work(), _doc(), "c_b")
    c = views.context("batch", eff, _work())
    old = [{"id": "table", "view": "table", "opts": {}}, {"id": "after", "view": "after", "opts": {"color": "imageid"}}]
    panels = views.panels_of({"tool": "batch", "views": old}, c)
    assert [p["view"] for p in panels] == ["before", "after", "table"]
    assert panels[0]["opts"] == panels[1]["opts"] == {"color": "imageid"}
    mine = [{"id": "after", "view": "after", "opts": {}}]
    assert [p["view"] for p in views.panels_of({"tool": "batch", "views": mine}, c)] == ["after"]


def test_the_exported_script_makes_the_same_calls():
    eff = tools.effective("batch", {}, _work(), _doc(), "c_b")
    lines = export._call_lines({"tool": "batch"}, {"effective": eff}, _work())
    text = "\n".join(lines)
    assert text.index("sm.pp.scale(") < text.index("sm.pp.pca(") < text.index("sm.pp.integrate(") \
        < text.index("sm.pp.batchMetrics(")
    assert text.count("sm.pp.batchMetrics(") == 2
    assert "print(adata.uns['integrate_harmony_imageid_before']" in text


def test_in_your_result_says_the_corrected_values_in_words():
    from plexora.plugins.scimap.server import reading

    body = {"method": "harmony", "rep": "integrate_harmony_imageid", "labels": "leiden_r0p6", "n_batches": 4,
            "metrics": [{"metric": "iLISI", "before": 3.42, "after": 3.44},
                        {"metric": "labelSilhouette", "before": 0.52, "after": 0.52}]}
    said = reading._batch("batch", "before", body, {}, {}, "imaging")
    text = " ".join(s["text"] for s in said)
    assert "Clustering and UMAP can use the Harmony-corrected values; the marker values are unchanged." in text
    assert "integrate_" not in text and "leiden_r0p6" not in text
    # The labels column stays one hover away.
    assert any(s.get("tip") == "Label silhouette of leiden_r0p6." for s in said)


def test_the_report_keeps_the_caveats_the_page_folds():
    import inspect

    src = inspect.getsource(export)
    assert 'note.get("kind") == "caveat"' in src
