"""WP36: show what the cell labels rest on; labels unchanged (owner D15-D17).

- Cell types from gates: a "Check these" list under the headline from SCIMAP Pro's counts
  (`hl.markerGraph.checks`): a marker read as unmeasured and the types that removes, with its gate; conflicts;
  a negative parent; "likely" types with no own marker; the share a neighbor decided; rare calls. Nothing when
  the report is clean (BIOLOGIST-R5-02, D16). Rare calls named, "1 cell" singular (BIOLOGIST-R5-10). The
  hypothesis line is the gated-labels one; the guide explains "(likely)", "Immune" and "Unknown".
- Interaction, distance, neighborhoods, cell types by region and SVG within type: the share of their labels a
  neighbor decided on the headline, with "Leave neighbor-decided cells out" (a Subset, tl.subset); on that
  subset the headline gives both counts, the chip and the export record it (BIOLOGIST-R5-01, D15).
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pytest

from plexora.plugins.scimap.server import (export, headlines, labelbasis, reading, results, subsetstep, tools,
                                           views)

LABEL = "ct"


def _example():
    sm = pytest.importorskip("scimappro")
    found = Path(sm.__file__).resolve().parents[1] / "tests" / "_data" / "scimapExampleData.h5ad"
    if not found.is_file():
        pytest.skip("SCIMAP Pro's example data is not in this checkout")
    import anndata as ad

    return sm, ad.read_h5ad(found)


@pytest.fixture(scope="module")
def labelled(tmp_path_factory):
    """The example image, named by tl.autoPhenotype under `ct` (643 cells settled by spill, 27 by neighbors)."""
    sm, adata = _example()
    warnings.filterwarnings("ignore")
    out = sm.tl.autoPhenotype(adata, verbose=False, progress=False, label=LABEL)
    path = tmp_path_factory.mktemp("wp36") / "labelled.h5ad"
    out.write_h5ad(path)
    return str(path), out


@pytest.fixture(scope="module")
def no_treg(tmp_path_factory):
    """FOXP3's gate in the background of the CD45-negative tissue: read as unmeasured, so no Treg (R5-02)."""
    sm, adata = _example()
    warnings.filterwarnings("ignore")
    names = list(adata.var_names)
    j, cd45 = names.index("FOXP3"), names.index("CD45")
    X = np.asarray(adata.X, dtype=np.float64).copy()
    X[:, j] = np.where(X[:, cd45] < 0.5, 0.8, X[:, j])
    adata.X = X
    out = sm.tl.autoPhenotype(adata, verbose=False, progress=False, label=LABEL)
    path = tmp_path_factory.mktemp("wp36") / "no_treg.h5ad"
    out.write_h5ad(path)
    return str(path), out


@pytest.fixture
def roles(monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {LABEL: "labels"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})


def _work(path, adata, **extra):
    return {"exists": True, "path": path, "images": list(adata.obs["imageid"].astype(str).unique()),
            "image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid", "uns": [],
            "layers": ["X", "log"], "raw": True, "markers": list(adata.var_names), "data_mode": "imaging",
            "n_cells": int(adata.n_obs), "data_id": "main",
            "columns": [{"name": LABEL, "kind": "category"}, {"name": f"{LABEL}_reason", "kind": "category"}],
            **extra}


# -- (1) Cell types from gates: Check these ----------------------------------------------------------------------


def test_biologist_r5_02_foxp3_read_as_unmeasured_gives_the_check_these_line(no_treg):
    path, adata = no_treg
    body = results.summarize("celltypes", {"key": "tl.autoPhenotype", "label": LABEL, "inputs": {}}, path,
                             _work(path, adata))
    lines = body["check_these"]
    first = next(line for line in lines if line.get("marker") == "FOXP3")
    assert first["kind"] == "computed" and first["marker"] == "FOXP3"
    assert first["text"].startswith("Treg can't be called: FOXP3 was read as unmeasured. ")
    assert "positive cells are CD45-negative: its gate looks like background." in first["text"]
    # D16: the share is SCIMAP Pro's, its number in the line.
    found = labelbasis.read(path, LABEL)
    row = next(r for r in found["unmeasured"] if r["marker"] == "FOXP3")
    assert f"of its {row['positive']:,} positive cells" in first["text"]
    assert "Treg" not in set(adata.obs[LABEL].astype(str))  # the label itself is unchanged by Plexora


def test_biologist_r5_02_every_part_of_the_report_is_a_computed_line_with_its_number(labelled):
    path, adata = labelled
    body = results.summarize("celltypes", {"key": "tl.autoPhenotype", "label": LABEL, "inputs": {}}, path,
                             _work(path, adata))
    text = " | ".join(line["text"] for line in body["check_these"])
    found = labelbasis.read(path, LABEL)
    assert all(line["kind"] == "computed" for line in body["check_these"])
    assert f"{found['conflicts']['cells']:,} cells" in text and "two incompatible identities" in text
    if "parentNegativeTypes" in found:
        # WP37e (D22): the calls labelled "(likely)" for a negative parent, summed by type.
        k = sum(r["cells"] for r in found["parentNegativeTypes"])
        assert not k or (f"({k:,} cells" in text and "reads negative, so labelled (likely)" in text)
    else:
        assert f"{found['parentNegative']:,} cells" in text and "parent marker is negative" in text
    assert "Myoepithelial cell (likely) 55" in text and "none of their own markers is on the panel" in text
    spill = found["spatial"]
    assert (f"of these labels were decided partly by neighbors (spill {spill['spill']:,}, neighbors "
            f"{spill['neighbors']:,})") in text
    # ELANE's gate: Neutrophil can't be called, and its gate is linked.
    assert any(line.get("marker") == "ELANE" and line["text"].startswith("Neutrophil can't be called")
               for line in body["check_these"])


def test_biologist_r5_02_a_clean_report_gives_no_list():
    clean = {"cells": 5000, "spatial": {"spill": 0, "neighbors": 0, "cells": 0, "share": 0.0}, "unmeasured": [],
             "conflicts": None, "parentNegative": 0, "noOwnMarker": []}
    groups = [{"id": "T cell", "count": 3000}, {"id": "B cell", "count": 2000}]
    assert labelbasis.check_these(clean, groups) == []
    assert labelbasis.check_these(None, groups) == []


def test_biologist_r5_02_a_release_without_the_reader_shows_nothing(monkeypatch, labelled):
    from plexora.plugins.scimap.server import adapter

    class Old:
        class hl:  # noqa: N801
            class markerGraph:  # noqa: N801
                pass

    monkeypatch.setattr(adapter, "scimappro", lambda: Old)
    assert labelbasis.read(labelled[0], LABEL) is None


def test_biologist_r5_10_rare_calls_are_named_and_one_cell_is_singular():
    groups = [{"id": "B cell", "count": 5000}, {"id": "Endothelial (likely)", "count": 1},
              {"id": "Mast cell", "count": 7}, {"id": "T cell", "count": 10}]
    assert labelbasis.rare_line(groups) == "Rare calls: Endothelial (likely) 1 cell, Mast cell 7 cells."
    assert labelbasis.check_these({}, groups) == [{"kind": "computed",
                                                    "text": "Rare calls: Endothelial (likely) 1 cell, Mast cell 7 cells."}]
    said = headlines.labels({"groups": groups, "n_cells": 135000, "largest_pct": 3.7, "smallest_pct": 0.0},
                            "celltypes")
    assert said["headline"]["rest"].endswith("the smallest 1 cell (<0.1%).")
    assert headlines.share_text(24, 135000) == "24 cells (<0.1%)"


def test_biologist_r5_02_hypothesis_line_is_the_gated_labels_one_and_the_guide_reads_the_labels():
    said = reading.line("celltypes", {"groups": [{"id": "a"}, {"id": "b"}]}, "imaging")
    assert said["kind"] == "hypothesis" and "gates it rests on" in said["text"]
    assert "different cell type" not in said["text"]
    # Clustering keeps its own line.
    assert "different" in reading.line("cluster", {"groups": [{"id": "a"}, {"id": "b"}]}, "imaging")["text"]
    help_ = reading.for_view("groups", "heatmap", "imaging", tool="celltypes")
    seen = " ".join(p["see"] + " " + p["may_mean"] for p in help_["patterns"][:3])
    assert "(likely)" in seen and "Immune" in seen and "Unknown" in seen
    assert reading.check() == []
    decorated = reading.decorate({"views": [{"id": "sizes"}]}, "celltypes", "imaging")
    assert decorated["views"][0]["how_to_read"]["patterns"][0]["see"].startswith("A type named")


# -- (2) spatial steps: the share a neighbor decided, and the leave-out ---------------------------------------


def _spatial(tool_id, params, path, adata):
    from plexora.plugins.scimap.server import adapter

    work = _work(path, adata)
    eff = tools.effective(tool_id, params, work, {"cells": []}, "c1")
    for step in eff.get("before") or []:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff.get("after") or []:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    return eff, results.summarize(tool_id, eff, path, work), work


@pytest.mark.parametrize("tool_id, params, tail", [
    ("interaction", {"source": LABEL, "radius": 30, "permutations": 20, "label": "inter"},
     "contacts between cells of one kind are under-counted."),
    ("distance", {"source": LABEL, "label": "dist"}, "distances between cells of one kind read longer."),
    ("neighborhoods", {"source": LABEL, "n": 4, "radius": 30, "label": "nbh"},
     "each neighborhood's mix partly reflects the labelling."),
])
def test_biologist_r5_01_spatial_headlines_say_the_share_decided_by_neighbors(labelled, roles, tool_id, params,
                                                                                tail):
    path, adata = labelled
    eff, body, work = _spatial(tool_id, params, path, adata)
    note = next(n for n in body["notes"] if n.get("kind") == "basis")
    reasons = adata.obs[f"{LABEL}_reason"].astype(str)
    spill, nb = int((reasons == "RESOLVED_SPILL").sum()), int((reasons == "RESOLVED_NEIGHBOURS").sum())
    share = 100.0 * (spill + nb) / adata.n_obs
    assert note["computed"] is True
    assert note["text"] == (f"{share:.1f}% of these labels were decided partly by neighbors (spill {spill:,}, "
                            f"neighbors {nb:,}): {tail}")
    offer = note["leave_out"]
    assert offer["label"] == "Leave neighbor-decided cells out" and offer["tool"] == "subset"
    assert offer["data_id"] == "main"
    assert offer["params"] == {"where": {f"{LABEL}_reason": {"not": ["RESOLVED_SPILL", "RESOLVED_NEIGHBOURS"]}},
                               "name": labelbasis.SUBSET_NAME}
    assert body["label_basis"]["cells"] == spill + nb


def test_biologist_r5_01_region_and_svg_steps_read_their_label_column():
    assert labelbasis.column_read("region_enrichment", {"kwargs": {"feature": "ct"}}) == "ct"
    assert labelbasis.column_read("svg", {"kwargs": {"groupBy": "ct"}}) == "ct"
    assert labelbasis.column_read("svg", {"kwargs": {}}) is None
    assert labelbasis.column_read("cluster", {"kwargs": {"phenotype": "ct"}}) is None
    assert set(labelbasis.SPATIAL) == {"interaction", "distance", "neighborhoods", "region_enrichment", "svg"}


def test_biologist_r5_01_labels_without_neighbor_rules_say_nothing(labelled, roles, tmp_path):
    import anndata as ad

    path, adata = labelled
    plain = adata.copy()
    plain.obs = plain.obs[["X_centroid", "Y_centroid", "imageid", LABEL]]
    for key in [k for k in plain.uns if k.startswith(LABEL)]:
        del plain.uns[key]
    target = str(tmp_path / "plain.h5ad")
    plain.write_h5ad(target)
    _, body, _ = _spatial("distance", {"source": LABEL, "label": "dist"}, target, ad.read_h5ad(target))
    assert not [n for n in body.get("notes") or () if n.get("kind") == "basis"]
    assert "label_basis" not in body


def test_biologist_r5_01_leave_out_runs_on_the_subset_with_every_remaining_label_identical(labelled, roles, tmp_path,
                                                                                         monkeypatch):
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    path, adata = labelled
    _, body, work = _spatial("interaction", {"source": LABEL, "radius": 30, "permutations": 20, "label": "inter"},
                             path, adata)
    offer = next(n for n in body["notes"] if n.get("kind") == "basis")["leave_out"]
    # The Subset step the offer adds (the Passed quality mechanism).
    monkeypatch.setattr(subsetstep, "target", lambda document, cell_id, name: str(tmp_path / "kept.h5ad"))
    document = {"id": "nb", "cells": [], "working": {"path": path}}
    made = subsetstep.plan(document, work, offer["params"], "cS")
    assert made["key"] == "tl.subset" and made["kwargs"]["where"] == offer["params"]["where"]
    # SCIMAP Pro's subset of these conditions (in memory: the whole-file write needs a licence in this env).
    sm = pytest.importorskip("scimappro")
    sm.tl.subset(ad.read_h5ad(path), where=made["kwargs"]["where"], verbose=False,
                 progress=False).write_h5ad(tmp_path / "kept.h5ad")
    kept = ad.read_h5ad(tmp_path / "kept.h5ad")
    left = body["label_basis"]["cells"]
    assert kept.n_obs == adata.n_obs - left
    # Nothing relabelled: every remaining cell has the label it had.
    assert (kept.obs[LABEL].astype(str) == adata.obs.loc[kept.obs_names, LABEL].astype(str)).all()
    # The step on the subset: both counts on the headline, no caveat, and the chip.
    sub = _work(str(tmp_path / "kept.h5ad"), kept, data_id="dS", data_where=made["data"]["where"],
                data_from_cells=int(adata.n_obs))
    eff = tools.effective("interaction", {"source": LABEL, "radius": 30, "permutations": 20, "label": "inter"},
                          sub, {"cells": []}, "c1")
    adapter.execute(sub["path"], eff["key"], eff["kwargs"], label=eff["label"])
    again = results.summarize("interaction", eff, sub["path"], sub)
    assert again["headline"]["rest"].endswith(
        f"On {kept.n_obs:,} of {adata.n_obs:,} cells: the {left:,} whose label was decided partly by neighbors "
        "are left out.")
    assert not [n for n in again.get("notes") or () if n.get("kind") == "basis"]
    assert f"Without {left:,} neighbor-decided cells" in tools.chips("interaction", eff, sub)
    assert labelbasis.chip(_work(path, adata)) is None


def test_biologist_r5_01_export_records_the_leave_out():
    where = {"ct_reason": {"not": ["RESOLVED_SPILL", "RESOLVED_NEIGHBOURS"]}}
    cell = {"id": "cS", "tool": "subset"}
    run = {"effective": {"key": "tl.subset", "kwargs": {"where": where, "label": "without_neighbor_decided_cells"}}}
    lines = export._call_lines(cell, run, {})  # noqa: SLF001
    assert lines[0].startswith("# Leave out the cells whose label was decided partly by neighbors")
    assert "sm.tl.subset(adata, where={\"ct_reason\": {\"not\": [\"RESOLVED_SPILL\", \"RESOLVED_NEIGHBOURS\"]}}" in lines[-1]
    plain = export._call_lines(cell, {"effective": {"kwargs": {"where": {"ROI": ["Tumor"]}, "label": "t"}}}, {})  # noqa: SLF001
    assert len(plain) == 1 and not plain[0].startswith("#")


def test_biologist_r5_01_interaction_guide_names_the_labelling_split():
    help_ = reading.for_view(views.FAMILY["interaction"], "matrix", "imaging")
    row = next(p for p in help_["patterns"] if p["see"] == "Blue on the diagonal.")
    assert row["or"] == "The labelling step split touching cells of one kind (labels decided partly by neighbors)."
