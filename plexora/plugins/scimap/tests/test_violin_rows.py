"""A violin of several markers shows every marker on the page, one row each (SCIMAP Pro's plotly figure shows one
at a time behind its own menu, which the page drops), and its download stacks them the same way."""
from plexora.plugins.scimap.server import figures


def _traces(keys, groups):
    out = []
    for i, _key in enumerate(keys):
        for g in groups:
            out.append({"type": "violin", "name": g, "y": [1.0, 2.0, 3.0], "visible": i == 0, "showlegend": i == 0})
    return out


def test_every_marker_of_a_violin_gets_its_own_row_on_one_group_axis():
    keys, groups = ["CD45", "CD68", "CD31"], ["0", "1", "2", "3"]
    data = _traces(keys, groups)
    layout = {"xaxis": {"type": "category"}, "yaxis": {"title": {"text": "CD45 · log1p value"}}}
    figures._violin_rows(data, layout, {"kwargs": {"keys": keys}})  # noqa: SLF001
    assert all(t["visible"] is True for t in data)
    assert {(t["xaxis"], t["yaxis"]) for t in data} == {("x", "y"), ("x2", "y2"), ("x3", "y3")}
    # One legend: the first row's groups.
    assert sum(1 for t in data if t["showlegend"]) == len(groups)
    assert [layout[k]["title"]["text"] for k in ("yaxis", "yaxis2", "yaxis3")] == \
        ["CD45 · log1p value", "CD68 · log1p value", "CD31 · log1p value"]
    # Rows from the top down, never overlapping; one group axis, its ticks under the bottom row only.
    tops = [layout[k]["domain"] for k in ("yaxis", "yaxis2", "yaxis3")]
    assert tops[0][0] > tops[1][1] and tops[1][0] > tops[2][1]
    assert layout["xaxis2"]["matches"] == "x" and layout["xaxis"]["showticklabels"] is False
    assert "showticklabels" not in layout["xaxis3"]


def test_a_violin_of_one_marker_is_left_as_drawn():
    data = _traces(["CD45"], ["0", "1"])
    layout = {"xaxis": {}, "yaxis": {}}
    figures._violin_rows(data, layout, {"kwargs": {"keys": ["CD45"]}})  # noqa: SLF001
    assert "xaxis2" not in layout and all("xaxis" not in t for t in data)


def test_the_download_stacks_the_markers_and_sizes_itself_from_the_groups():
    spec = {"fn": "violin", "kwargs": {"keys": ["CD45", "CD68"], "customColors": {str(i): "#000" for i in range(15)}}}
    out = figures.export_layout(spec, {})
    if "ncols" not in out:  # an older SCIMAP Pro without the argument
        return
    assert out["ncols"] == 1
    width, height = out["figsize"]
    assert 5.0 <= width <= 9.0 and height > width * 0.5
