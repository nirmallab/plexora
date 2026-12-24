"""A heatmap of many rows grows with them: 50 clusters' names in a fixed 620 px touched each other."""
import pytest

from plexora.plugins.scimap.server import figures


def _heatmap(rows):
    z = [[0.0, 1.0] for _ in range(rows)]
    fig = {"data": [{"type": "heatmap", "z": z, "x": ["CD3e", "CD4"], "y": [f"{i} (CD4 T cell)" for i in range(rows)]}],
           "layout": {"height": 700, "xaxis": {}, "yaxis": {}}}
    return figures.restyle(fig, {"fn": "heatmap", "kwargs": {}})[0]["layout"]["height"]


@pytest.mark.parametrize("rows,low,high", [(5, 170, 260), (17, 600, 620), (30, 620, 620), (50, 780, 820), (400, 2400, 2400)])
def test_height_follows_the_rows(rows, low, high):
    assert low <= _heatmap(rows) <= high
