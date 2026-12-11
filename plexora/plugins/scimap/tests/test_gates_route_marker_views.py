"""Owner 2026-12-11: the guided gates route has no Marker expression step; Cell types from gates' result offers
the marker views that step had (correlation, two markers, histograms) beside its heatmap."""

from pathlib import Path

import yaml

from plexora.plugins.scimap.server import guide, reading, views


def test_cell_types_result_offers_the_marker_views():
    ids = [v.id for v in views.offered("celltypes")]
    assert {"heatmap", "dotplot", "violin", "correlation", "two", "histograms"} <= set(ids)
    assert views.primary("celltypes").id == "heatmap"          # still opens on the heatmap
    assert reading.check() == [] and reading.for_view("groups", "correlation", "imaging")


def test_guided_expression_step_is_left_out_once_there_are_gates():
    path = Path(__file__).resolve().parents[1] / "guides" / "imaging-first-analysis.yaml"
    stage = next(s for s in yaml.safe_load(path.read_text(encoding="utf-8"))["stages"] if s["id"] == "expression")
    assert stage["when"] == {"not": {"gates": {"min": 1}}}
    assert guide.validate_all() == []
