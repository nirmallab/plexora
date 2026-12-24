"""WP37e (owner D22, BIOLOGIST-R5-08): every Cell types call under a working, negative parent marker reads "(likely)".

SCIMAP Pro labels the cells (assignment version 9); Plexora shows them in one "Check these" line summed by type
("Named although CD45 reads negative, so labelled (likely): Plasma cell 338, CD8 T cell 120, NK cells 3 and 2 more
types (470 cells, 0.8%)."), with the gate link when one marker accounts for them all, and a Cell types run kept
from version 8 is computed again.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import install, labelbasis, lineage, notebooks, results

LABEL = "ct"


def _found(types, marks, cells=60000, parent=None):
    return {"cells": cells, "spatial": None, "unmeasured": [], "conflicts": None,
            "parentNegative": parent if parent is not None else sum(c for _, c in types),
            "parentNegativeTypes": [{"type": n.lower(), "name": n, "label": f"{n} (likely)", "cells": c,
                                     "markers": [m for m, _ in marks]} for n, c in types],
            "parentNegativeMarkers": [{"marker": m, "id": "m:" + m.lower(), "channels": [ch], "cells": 1}
                                      for m, ch in marks],
            "noOwnMarker": []}


def test_biologist_r5_08_wp37e_check_these_sums_the_negative_parent_calls_by_type_in_one_line():
    """lsp11385 has many CD45-negative calls: one line, the three largest types named with their counts, the rest
    counted, the total and its share, and the CD45 gate linked by its channel."""
    types = [("Plasma cell", 338), ("CD8 T cell", 120), ("NK cells", 3), ("Macrophage", 11 - 9), ("T cell", 1)]
    lines = labelbasis.check_these(_found(types, [("CD45", "CD45_ch")]))
    [line] = [x for x in lines if "reads negative" in x["text"]]
    assert line == {"kind": "computed", "marker": "CD45_ch", "combine": True,
                    "text": "Likely calls, named from their own markers although CD45 reads negative: Plasma cell 338, CD8 T cell "
                            "120, NK cells 3 and 2 more types (464 cells, 0.8%)."}
    # One or two lines at 1440 px, not a wall: the length does not grow with the number of types.
    many = [(f"Type {i}", 1000 - i) for i in range(40)]
    [long] = [x for x in labelbasis.check_these(_found(many, [("CD45", "CD45")])) if "reads negative" in x["text"]]
    assert len(long["text"]) < 160 and "and 37 more types" in long["text"]


def test_biologist_r5_08_wp37e_several_negative_markers_are_named_and_no_gate_is_linked():
    one = labelbasis.check_these(_found([("B cell", 1)], [("CD45", "CD45")]))
    assert one[0]["text"] == ("Likely calls, named from their own markers although CD45 reads negative: B cell 1 (1 cell, <0.1%).")
    two = labelbasis.check_these(_found([("CD8 T cell", 40), ("Plasma cell", 10)], [("CD45", "CD45"), ("CD3", "CD3")]))
    assert two[0]["text"].startswith("Likely calls, named from their own markers although CD45 or CD3 reads negative: CD8 T cell 40")
    assert "marker" not in two[0]


def test_biologist_r5_08_wp37e_with_no_likely_call_the_count_line_stays():
    """A run where the gate check blames the negative parent everywhere (names plain: the tonsil, CD45 blamed) and
    a SCIMAP Pro without `parentNegativeTypes` keep the WP36 count line; nothing flagged gives no line."""
    [line] = labelbasis.check_these(_found([], [], parent=12))
    assert line["text"].startswith("12 cells (<0.1%) named although a parent marker is negative")
    assert labelbasis.check_these(_found([], [], parent=0)) == []
    old = _found([], [], parent=12)
    del old["parentNegativeTypes"], old["parentNegativeMarkers"]
    [line] = labelbasis.check_these(old)
    assert line["text"].startswith("12 cells (<0.1%) named although a parent marker is negative")


def _plain(marks, parent, types=(), likely=()):
    found = _found(list(types), list(likely), parent=parent)
    found["parentNegativePlain"] = [{"marker": m, "id": "m:" + m.lower(), "channels": [ch], "cells": c}
                                    for m, ch, c in marks]
    return found


def test_the_count_line_names_the_negative_parent_marker_and_opens_its_gate():
    """The gate check blames CD45 everywhere: the line said "a parent marker" and left the reader to find which. A
    marker negative in a handful of the cells is not named beside it."""
    [line] = labelbasis.check_these(_plain([("CD45", "CD45_ch", 3055), ("CD3", "CD3", 1)], 3062))
    assert line == {"kind": "computed", "marker": "CD45_ch",
                    "text": "3,062 cells (5.1%) named although CD45 is negative: check its gate."}
    [two] = labelbasis.check_these(_plain([("CD45", "CD45", 900), ("CD3", "CD3", 400)], 1000))
    assert two["text"].endswith("named although CD45 or CD3 is negative: check their gates.") and "marker" not in two


def test_cells_left_plain_in_one_image_are_said_beside_the_likely_calls():
    """CD45 works in one image and its gate is too strict in another: the likely calls had a line and the other
    image's cells had none."""
    lines = labelbasis.check_these(_plain([("CD45", "CD45", 1530)], 1932, types=[("CD8 T cell", 397)],
                                          likely=[("CD45", "CD45")]))
    assert len(lines) == 2 and lines[0]["text"].startswith("Likely calls")
    assert lines[1] == {"kind": "computed", "marker": "CD45",
                        "text": "1,530 more cells (2.5%) named although CD45 is negative: check its gate."}


def _example():
    sm = pytest.importorskip("scimappro")
    found = Path(sm.__file__).resolve().parents[1] / "tests" / "_data" / "scimapExampleData.h5ad"
    if not found.is_file():
        pytest.skip("SCIMAP Pro's example data is not in this checkout")
    if int((sm.hl.markerGraph.engine() if hasattr(sm.hl.markerGraph, "engine") else {}).get("version", 0)) < 9:
        pytest.skip("this SCIMAP Pro predates WP37e")
    import anndata as ad

    return sm, ad.read_h5ad(found)


def test_biologist_r5_08_wp37e_the_cell_types_result_shows_the_likely_calls_by_type(tmp_path):
    """On SCIMAP Pro's example image: the Cell types summary has one negative-parent line, its counts are the
    labels' own, and every label it names carries "(likely)"."""
    sm, adata = _example()
    warnings.filterwarnings("ignore")
    out = sm.sc.phenotype(adata, verbose=False, progress=False, label=LABEL)
    path = str(tmp_path / "labelled.h5ad")
    out.write_h5ad(path)
    work = {"exists": True, "path": path, "images": list(out.obs["imageid"].astype(str).unique()),
            "image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid", "uns": [],
            "layers": ["X"], "raw": True, "markers": list(out.var_names), "data_mode": "imaging",
            "n_cells": int(out.n_obs), "data_id": "main",
            "columns": [{"name": LABEL, "kind": "category"}, {"name": f"{LABEL}_reason", "kind": "category"}]}
    body = results.summarize("celltypes", {"key": "tl.autoPhenotype", "label": LABEL, "inputs": {}}, path, work)
    found = labelbasis.read(path, LABEL)
    types = found["parentNegativeTypes"]
    assert types, "the example image has CD45-negative calls"
    labels = out.obs[LABEL].astype(str).value_counts()
    assert all(labels[r["label"]] >= r["cells"] for r in types)
    lines = [x for x in body["check_these"] if "reads negative" in x["text"]]
    assert len(lines) == 1
    assert lines[0]["text"].startswith(f"Likely calls, named from their own markers although {found['parentNegativeMarkers'][0]['marker']}")
    assert f"{types[0]['name']} {types[0]['cells']:,}" in lines[0]["text"]
    assert f"({sum(r['cells'] for r in types):,} cells" in lines[0]["text"]


def test_biologist_r5_08_wp37e_a_cell_types_run_from_the_wp37d_rules_is_computed_again(monkeypatch):
    """WP37e (owner D22) moved SCIMAP Pro's assignment to version 9: a Cell types run kept from WP37d's rules
    (version 8) is not put back as "Same settings"."""
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.hl.markerGraph, "engine") or int(sm.hl.markerGraph.engine()["version"]) < 9:
        pytest.skip("this SCIMAP Pro predates WP37e")
    install.engine_version.cache_clear()
    assert int(install.engine_version()) >= 9  # 10 from WP37f (the reason LIKELY_PARENT_NEGATIVE)
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    current = notebooks._identity(document, auto)
    monkeypatch.setattr(install, "engine_version", lambda: "8")
    kept = {"run_id": "r1", "status": "done", "identity": notebooks._identity(document, auto)}
    assert lineage.same_identity([kept], {"run_id": "r2", "identity": current}) == []
    monkeypatch.undo()
    install.engine_version.cache_clear()


def test_biologist_r5_08_wp37e_the_guide_says_a_negative_parent_marker_gives_likely():
    """How to read Cell types: "(likely)" may also mean the type's parent marker reads negative (D22)."""
    from plexora.plugins.scimap.server import reading

    help_ = reading.for_view("groups", "heatmap", "imaging", tool="celltypes")
    likely = next(p for p in help_["patterns"] if "(likely)" in p["see"])
    assert "parent marker" in likely["or"] and "reads negative" in likely["or"]
    assert reading.check() == []


def test_likely_calls_are_defined_and_offer_to_combine_with_their_types():
    """Owner 2026-12-11: the line says what a likely call is, and the result offers one click to count them as
    their type (rerun with `likely: ""`, the builder's Merge likely calls)."""
    from pathlib import Path

    [line] = labelbasis.check_these(_found([("B cell", 5)], [("CD45", "CD45")]))
    assert line["combine"] is True and line["text"].startswith("Likely calls, named from their own markers")
    static = Path(__file__).resolve().parents[1] / "static"
    cells = (static / "scimapCells.js").read_text(encoding="utf-8")
    assert "Combine with their types" in cells and 'ctx.setParams(cell.id, { likely: "" }, true)' in cells
    builder = (static / "scimapBuilder.js").read_text(encoding="utf-8")
    assert "Merge likely calls into their type" in builder and "LIKELY_TIP" in builder
