"""Batch correction read per cell type and per batch: SCIMAP Pro's `uns[<label>_groups]` before and after the
correction, drawn by batchfigs, and what the headline and the notes say of them. No SCIMAP Pro run is needed: the files
hold what `pp.batchMetrics` stores."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import batchfigs, figures, headlines, install, reading, results, tools, views

LABEL = "integrate_harmony_imageid"
KINDS = {"IgA": (0.57, 0.38, "IgG", 0.17, 0.34), "IgG": (0.78, 0.74, "IgA", 0.06, 0.09),
         "Epithelial": (0.88, 0.86, "IgG", 0.04, 0.04), "Rare": (0.5, 0.1, "IgG", 0.2, 0.6)}


def _table(mixing, own):
    import pandas as pd

    return pd.DataFrame({"value": [mixing, own, 2.3], "higherIsBetter": [True] * 3,
                         "range": ["0 to 1", "0 to 1", "1 to 4"], "nCells": [4000] * 3},
                        index=pd.Index(["batchMixing", "ownLabel", "iLISI"], name="metric"))


def _groups(at, kinds=None, batches=4):
    import pandas as pd

    rows = [{"kind": "batch", "name": f"image {i + 1}", "nCells": 1000, "iLISI": 2.0, "shuffled": 3.5,
             "batchMixing": 0.2 + 0.3 * at + i / (4 * batches), "ownLabel": 0.6, "otherLabel": "", "otherShare": float("nan")}
            for i in range(batches)]
    for i, (name, (was, now, beside, s0, s1)) in enumerate((kinds or KINDS).items()):
        rows.append({"kind": "label", "name": name, "nCells": 50 if name == "Rare" else 900 + i, "iLISI": 2.0,
                     "shuffled": 3.5, "batchMixing": float("nan") if name == "Epithelial" else 0.3 + 0.3 * at,
                     "ownLabel": (was, now)[at], "otherLabel": beside, "otherShare": (s0, s1)[at]})
    return pd.DataFrame(rows)


@pytest.fixture
def made(tmp_path, monkeypatch):
    """`(kinds, batches, mixing, design) -> (path, eff, work, context)`."""
    import anndata
    import numpy as np

    def make(kinds=None, batches=4, before=(0.36, 0.67), after=(0.70, 0.60), group=("H", "H", "D", "D"), supported=True,
             by="imageid"):
        real = install.supports
        monkeypatch.setattr(install, "supports", lambda f: supported if f == "batch_groups" else real(f))
        monkeypatch.setattr(tools, "slide_condition", lambda *a, **k: "Group")
        monkeypatch.setattr(tools, "column_roles", lambda *a: {"Group": "samples", "slide": "samples",
                                                              "celltype": "labels"})
        a = anndata.AnnData(X=np.zeros((4, 2), dtype=np.float32))
        a.obs["imageid"], a.obs["Group"] = [f"image {i}" for i in range(1, 5)], list(group)
        a.obs["slide"] = ["s1", "s2", "s1", "s2"]
        for at, (when, values) in enumerate((("before", before), ("after", after))):
            a.uns[f"{LABEL}_{when}"] = _table(*values)
            a.uns[f"{LABEL}_{when}_groups"] = _groups(at, kinds, batches)
        a.uns[f"{LABEL}_after_params"] = {"nBatches": batches, "batch": by}
        path = str(tmp_path / "w.h5ad")
        a.write_h5ad(path)
        work = {"exists": True, "markers": ["A", "B", "C"], "image_column": "imageid", "layers": ["raw", "X", "log"],
                "images": list(a.obs["imageid"]), "n_cells": 4000, "obsm": [],
                "columns": [{"name": "imageid", "kind": "category", "n": 4}, {"name": "celltype", "kind": "category", "n": 4},
                            {"name": "Group", "kind": "category", "n": 2}, {"name": "slide", "kind": "category", "n": 2}]}
        eff = tools.effective("batch", {"labels": "celltype", "label": LABEL, "by": by}, work, {"cells": [], "context": {}},
                              "c_b")
        return path, eff, work, views.context("batch", eff, work)
    return make


def test_the_step_keeps_the_table_of_groups_and_offers_the_two_views(made):
    _path, eff, _work, c = made()
    metrics = [a for a in eff["after"] if a["key"] == "pp.batchMetrics"]
    assert all(f"uns:{m['label']}_groups" in m["writes"] for m in metrics)
    assert eff["display"]["groups"] is True and eff["display"]["condition"] == "Group"
    assert [v.id for v in views.offered("batch", c)] == ["before", "after", "types", "batches", "table"]
    # The page still opens on Before, After and the table.
    assert [p["view"] for p in views.default_panels("batch", c)] == ["before", "after", "table"]


def test_a_released_scimap_pro_shows_neither_view(made):
    _path, eff, _work, c = made(supported=False)
    assert not any("_groups" in w for a in eff["after"] for w in a["writes"])
    assert [v.id for v in views.offered("batch", c)] == ["before", "after", "table"]


def test_the_rows_name_what_each_type_lost(made):
    path, eff, _work, _c = made()
    rows = batchfigs.pairs(path, eff["display"]["metrics"], "label")
    assert {r["name"] for r in rows} == set(KINDS)
    # Rare fell further, on 50 cells: a row that few cells make is not the one pointed at.
    assert batchfigs.lost(rows)["name"] == "IgA"
    assert [r["name"] for r in batchfigs.ordered(rows, "own")][:2] == ["Rare", "IgA"]
    # A type found in one image has no mixing: last, never first.
    assert batchfigs.ordered(rows, "mixing")[-1]["name"] == "Epithelial"
    assert batchfigs.lost([r for r in rows if r["name"] == "Epithelial"]) is None


@pytest.mark.parametrize("view, opts", [("types", {}), ("types", {"kept_apart": "mixing"}), ("batches", {})])
def test_each_view_draws_and_exports(made, view, opts):
    path, _eff, _work, c = made()
    v = views.find("batch", view, c)
    spec = {"kwargs": v.kw(c, {**v.defaults, **opts}), "view": view, "kind": "lines"}
    made_ = batchfigs.entry(spec, path, c)
    names = [t["name"] for t in made_["figure"]["data"][1:]]
    if view == "types" and not opts:
        assert names == ["Before", "After", "Down 5 points or more"]
        beside = [a["text"] for a in made_["figure"]["layout"]["annotations"]]
        assert "Beside it instead" in beside and "IgG 17% → 34%" in beside
    else:
        assert names == ["Before", "After"]
    assert "read a row lightly" in (made_["note"] or "") or view == "batches"
    assert "_before_groups" in made_["call"]
    for fmt, head in (("png", b"\x89PNG"), ("svg", b"<?xml"), ("pdf", b"%PDF")):
        assert batchfigs.export(spec, path, c, fmt).startswith(head)


def test_hundreds_of_images_and_forty_long_names_stay_readable(made):
    kinds = {f"A cell type with a very long name, number {i}": (0.8, 0.8 - i / 100, "Another long cell type name", 0.1, 0.2)
             for i in range(45)}
    path, _eff, _work, c = made(kinds=kinds, batches=300)
    for view in ("types", "batches"):
        v = views.find("batch", view, c)
        spec = {"kwargs": v.kw(c, dict(v.defaults)), "view": view, "kind": "lines"}
        drawn = batchfigs.plot(spec, path, c)
        ticks = drawn["figure"]["layout"]["yaxis"]["ticktext"]
        assert len(ticks) == batchfigs.MOST_ROWS and max(len(t) for t in ticks) <= 32
        assert drawn["figure"]["layout"]["height"] < 1300
        assert drawn["note"].startswith("The 40 that lost the most of 45 cell types" if view == "types"
                                        else "The 40 least mixed of 300")


def test_the_headline_says_the_mixing_against_shuffled_images_and_what_was_lost(made):
    path, eff, work, _c = made()
    body = results.summarize("batch", eff, path, work)
    text = headlines.text(body["headline"])
    assert text.startswith("Image mixing rose: 36% → 70% (100% = as if the images were shuffled). Cell types moved "
                           "closer together: 67% → 60% of a cell's neighbors are of its own type.")
    notes = " ".join(n["text"] for n in body["notes"])
    assert "IgA lost the most of its own neighbors: 57% → 38%, with IgG beside it instead (17% → 34%)" in notes
    assert "Each image holds one Group, so the correction takes out differences in Group too" in notes
    assert body["table"]["rows"][0][:3] == ["Mixing (1 is as if shuffled)", 0.36, 0.7]
    said = " ".join(f["text"] for f in reading.in_result("batch", "types", body, mode="imaging"))
    assert "IgA lost the most: 57% to 38%" in said


def test_a_correction_that_was_not_needed_says_so(made):
    path, eff, work, _c = made(before=(0.86, 0.7), after=(0.9, 0.69))
    text = headlines.text(results.summarize("batch", eff, path, work)["headline"])
    assert text.startswith("Images were already well mixed: 86% → 90%")
    assert "Mixing of 75% or more before correction is read as little to correct." in text and "stayed apart" in text


def test_a_correction_that_did_nothing_says_so(made):
    path, eff, work, _c = made(before=(0.3, 0.7), after=(0.32, 0.7))
    assert results.summarize("batch", eff, path, work)["headline"]["strong"] == "Image mixing barely changed: 30% → 32%"


def test_the_design_of_the_batches_is_read_from_the_samples(made):
    path, _eff, work, _c = made()
    assert results.batch_design(path, work, "imageid", "Group") == "inside"
    assert results.batch_design(path, work, "Group", "Group") == "same"
    # Each slide holds a healthy and a diseased image: the design that lets a correction tell them apart.
    assert results.batch_design(path, work, "slide", "Group") == "crossed"
    assert results.batch_design(path, work, "slide", None) is None
    for design, said in (("same", "Group is what you will compare"), ("crossed", "Some slides hold more than one Group")):
        notes = headlines.batch([], 2, "slide", work, design=design, condition="Group")["notes"]
        assert said in notes[-1]["text"]


def test_the_figure_dispatch_reaches_the_views():
    import inspect

    assert inspect.getsource(figures).count("batchfigs.DRAWN") == 2
