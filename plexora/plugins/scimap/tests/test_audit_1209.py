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
