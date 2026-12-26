"""Notebook audit, 2026-12-09: the fixes it made, each pinned.

- A failed rerun never hides the result on show: delete, the "rerun outdates" list and the next good run all
  work from the shown run, not the failed attempt.
- A spatial step's chips say µm when it read the per-image µm columns.
- UMAP on a subset never reuses the parent's neighbor graph.
- Figures: every category of a short axis is labelled, a cluster matrix names its rows only, a square
  heatmap's key sits above it.
"""

from __future__ import annotations

from plexora.plugins.scimap.server import figures, lineage, tools


def _done(run_id, label, inputs=None):
    return {"status": "done", "run_id": run_id, "tool": "cluster",
            "effective": {"label": label, "inputs": inputs or {}}}


def _failed_over(previous, label):
    """A rerun that failed after `previous` (the result still on show); its attempt carries the new settings."""
    return {"status": "failed", "run_id": "r_fail", "tool": "cluster",
            "effective": {"label": label}, "previous": previous}


def test_dependents_follow_the_shown_run_after_a_failed_rerun():
    cluster = {"id": "c1", "tool": "cluster", "run": _failed_over(_done("r1", "leiden_r1"), "leiden_r0p5")}
    reader = {"id": "c2", "tool": "name_groups", "state": "done",
              "run": _done("r2", "named", {"source": "leiden_r1"})}
    got = lineage.dependents({"cells": [cluster, reader]})
    assert got.get("c1", {}).get("direct") == ["c2"], got


def test_a_failed_rerun_is_not_what_the_next_good_run_replaced():
    assert lineage.shown_run({"run": _failed_over(_done("r1", "a"), "b")})["run_id"] == "r1"


def test_radius_chip_says_microns_when_the_run_read_the_micron_columns():
    from plexora.plugins.scimap.server import units

    px = {"coordinate_unit": "px"}
    assert tools._radius_chip({"radius": 30}, px) == "Radius 30 px"
    assert tools._radius_chip({"radius": 30, "xCoordinate": units.X_UM}, px) == "Radius 30 µm"
    assert tools._radius_chip({"radius": 30}, {"coordinate_unit": "um"}) == "Radius 30 µm"


def test_umap_on_a_subset_builds_its_own_graph():
    pca = {"id": "p", "tool": "pca", "data_id": "main",
           "run": {"status": "done", "effective": {"kwargs": {"nNeighbors": 15}}}}
    document = {"cells": [pca]}
    # On main, the PCA step's graph (same neighbor count) is the one UMAP reads.
    assert tools._graph_neighbors(document, {"data_id": "main"}) == 15
    # On a subset no step built a graph: none counts, so UMAP keys its own.
    assert tools._graph_neighbors(document, {"data_id": "s1"}) is None


def _heat(x, y):
    return {"type": "heatmap", "x": x, "y": y, "z": [[0] * len(x) for _ in y]}


def test_a_short_category_axis_labels_every_category():
    axis = figures._axis({"categoryarray": [str(i) for i in range(15)]}, True)
    assert axis["tickmode"] == "array" and len(axis["tickvals"]) == 15
    many = figures._axis({"categoryarray": [str(i) for i in range(figures.TICKS_ALL + 1)]}, True)
    assert many.get("tickmode") != "array"


def test_a_long_plain_tick_is_cut_and_a_styled_one_kept():
    long = "a" * 60
    assert figures._short_tick(long).endswith("…") and len(figures._short_tick(long)) == figures.TICK_CHARS
    styled = "0 <span style='color:#999'>(" + "b" * 60 + ")</span>"
    assert figures._short_tick(styled) == styled
    # A pair keeps both of its names: cut at the end, every row of one type would read the same.
    pair = figures._short_tick("Cell type with a long name 01 to Cell type with a long name 07")
    assert pair.count("…") == 2 and "name 01 to " in pair and pair.endswith("name 07")


def test_a_cluster_matrix_names_its_rows_only():
    names = {str(i): f"Kind {i}" for i in range(3)}
    ids = ["0", "1", "2"]
    data = [_heat(ids, ids), {"type": "scatter", "x": [None], "y": [None], "name": "not measured"}]
    layout = {"xaxis": {}, "yaxis": {}}
    figures._named_ticks(data, layout, names)
    assert "Kind 0" in layout["yaxis"]["ticktext"][0]
    assert "ticktext" not in layout["xaxis"] or "Kind" not in "".join(layout["xaxis"]["ticktext"])


def test_interaction_rows_with_counts_take_the_name_beside_the_id():
    names = {"0": "Immune", "1": "Treg"}
    data = [_heat(["0", "1"], ["0 (n=4,308)", "1 (n=12)"])]
    layout = {"xaxis": {}, "yaxis": {}}
    figures._named_ticks(data, layout, names)
    row = layout["yaxis"]["ticktext"][0]
    assert row.startswith("0 ") and "(Immune)" in row and "n=4,308" in row


def test_run_all_reaches_every_step_downstream_of_an_outdated_one(monkeypatch):
    """Clustering outdated; Name groups reads it and Find markers reads Name groups, both still Done. Run all
    queued Clustering only, and each level below needed a Run all of its own."""
    from plexora.plugins.scimap.server import notebooks, store

    def done(run_id, label, inputs):
        return {"status": "done", "run_id": run_id, "version": 1, "finished_at": 1.0,
                "effective": {"label": label, "inputs": inputs}}

    cells = [{"id": "c_a", "tool": "cluster", "params": {}, "job_id": None,
              "run": done("r_a", "groups", {}), "stale": {"reason": "The ROIs changed."}},
             {"id": "c_b", "tool": "name_groups", "params": {}, "job_id": None, "stale": None,
              "run": done("r_b", "named", {"source": "groups"})},
             {"id": "c_c", "tool": "markers", "params": {}, "job_id": None, "stale": None,
              "run": done("r_c", "markers_named", {"source": "named"})}]
    made = store.create({"title": "Run all downstream", "cells": cells, "context": {}})
    submitted = []
    monkeypatch.setattr(notebooks, "run_cell", lambda nb, cell_id, **_k: submitted.append(cell_id) or {"job_id": "j"})
    notebooks.run_all(made["id"])
    assert submitted == ["c_a", "c_b", "c_c"]


# -- uploads and downloads -------------------------------------------------------------------------------------


def test_a_sample_sheet_reads_a_byte_order_mark_one_column_and_latin1_and_refuses_duplicates():
    import pytest

    from plexora.plugins.scimap.server import samples

    assert samples.from_file("a.csv", "﻿imageid,cond\nA,x\n".encode())["rows"] == {"A": {"cond": "x"}}
    assert samples.from_file("a.csv", b"imageid\nA\nB\n")["rows"] == {"A": {}, "B": {}}
    assert samples.from_file("a.tsv", "imageid\tsize\nA\t5 µm\n".encode("latin-1"))["rows"]["A"]["size"] == "5 µm"
    with pytest.raises(ValueError, match="more than one row"):
        samples.from_file("a.csv", b"imageid,c\nA,1\nA,2\n")


def test_a_download_name_in_any_script_or_with_a_quote_keeps_the_header_valid():
    from plexora.plugins.scimap.server.routes import _attachment

    header = _attachment('Klüster "A"_heat.pdf')
    header.encode("latin-1")  # a header must be Latin-1
    assert 'filename="' in header and "filename*=UTF-8''" in header and '"A"' not in header


def test_a_scimap_file_whose_member_unpacks_too_large_is_refused_before_it_is_read(monkeypatch):
    import io
    import zipfile

    import pytest

    from plexora.plugins.scimap.server import export
    from plexora.plugins.scimap.server.errors import RunError

    monkeypatch.setattr(export, "_IMPORT_MAX_BYTES", 1000)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr("notebook.json", " " * 5000)
    with pytest.raises(RunError, match="too large"):
        export.import_native(buffer.getvalue())


def test_a_region_file_with_a_byte_order_mark_reads_and_errors_name_the_persons_file(tmp_path):
    import json

    import pytest

    from plexora.plugins.scimap.server import regionfiles
    from plexora.plugins.scimap.server.errors import RunError

    good = tmp_path / "0123456789ab.geojson"
    good.write_bytes("﻿".encode() + json.dumps({"type": "FeatureCollection", "features": []}).encode())
    assert regionfiles._tool_of(good)[0] == "qupath"
    bad = tmp_path / "ba9876543210.geojson"
    bad.write_text("not json", encoding="utf-8")
    bad.with_suffix(".meta.json").write_text(json.dumps({"name": "my rois.geojson"}), encoding="utf-8")
    with pytest.raises(RunError, match="my rois.geojson"):
        regionfiles._tool_of(bad)


# -- scale -----------------------------------------------------------------------------------------------------


def test_one_marker_of_a_sparse_matrix_is_read_without_the_whole_matrix(tmp_path, monkeypatch):
    import anndata as ad
    import numpy as np
    import scipy.sparse as sp

    from plexora.plugins.scimap.server import embedding

    monkeypatch.setattr(embedding, "SPARSE_BLOCK", 500)  # several blocks
    for fmt in ("csr", "csc"):
        matrix = sp.random(3000, 120, density=0.05, format=fmt, random_state=2, dtype=np.float32)
        path = tmp_path / f"{fmt}.h5ad"
        ad.AnnData(matrix).write_h5ad(path)
        for j in (0, 61, 119):
            assert np.allclose(embedding._marker(path, j), matrix[:, j].toarray().ravel()), (fmt, j)


def test_a_column_of_many_groups_is_a_grouping_and_a_cell_id_is_not():
    import pandas as pd

    from plexora.plugins.scimap.server import working

    images = pd.Series([f"img{i % 1200}" for i in range(1200 * 30)]).value_counts()
    assert working._grouping(images)  # 1,200 images of 30 cells each
    ids = pd.Series([f"c{i}" for i in range(50_000)]).value_counts()
    assert not working._grouping(ids)
    assert working._grouping(pd.Series(["a", "b"]).value_counts())


def test_a_display_list_keeps_thousands_of_hidden_markers():
    from plexora.plugins.scimap.server import views

    key = "markers"
    many = [f"m{i}" for i in range(6000)]
    assert len(views.clean_opts({key: many})[key]) == 6000
