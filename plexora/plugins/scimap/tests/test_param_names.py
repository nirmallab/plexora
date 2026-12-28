"""Result names from the settings (owner, 2026-12-06).

A step whose Result name is left empty is named by the settings that change its result (`leiden_r0p6`,
`hotspots_CD3_r50`, `neighborhoods_r30_n6`): a rerun with other settings writes a new column and the old one
stays; one with the same settings writes its own column again; a typed name is kept as typed. A step that ran
under the older fixed names keeps its column for the same settings, and the steps reading a column keep reading
it until the person switches them.
"""

from __future__ import annotations

import re

import pytest

from plexora.plugins.scimap.server import tools

SAFE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def named_tools():
    return [t for t, spec in tools.TOOLS.items() if any(f["kind"] == "label" for f in spec["fields"])]


# -- the rule ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tool_id, params, expected", [
    ("cluster", {}, "leiden_r0p6"),
    ("cluster", {"resolution": 1.2}, "leiden_r1p2"),
    ("cluster", {"method": "kmeans", "k": 12}, "kmeans_k12"),
    ("cluster", {"seed": 3, "fit": "all"}, "leiden_r0p6_s3_fitall"),
    ("cluster", {"markers": ["CD3", "CD8"]}, "leiden_r0p6_CD3_CD8"),
    ("umap", {}, "umap_n15_md0p1"),
    ("umap", {"seed": 0}, "umap_n15_md0p1_s0"),
    ("markers", {"method": "wilcoxon"}, "markers_leiden_r0p6_wilcoxon"),
    ("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]}, "celltypes"),
    ("distance", {}, "distance"),
    ("distance", {"statistic": "mean", "shuffles": 100}, "distance_mean_s100"),
    # The headline's floors change what the headline names, not what is computed.
    ("distance", {"min_cells": 500, "min_share": 2}, "distance"),
    ("interaction", {}, "interaction_r30"),
    ("interaction", {"graph": "knn", "knn": 8, "permutations": 500}, "interaction_k8_p500"),
    ("neighborhoods", {}, "neighborhoods_r30_n10"),
    ("neighborhoods", {"graph": "knn", "knn": 10, "n": 8}, "neighborhoods_k10_n8"),
    ("hotspots", {"what": "marker", "marker": "CD3", "radius": 50}, "hotspots_CD3_r50"),
    ("hotspots", {"celltype": "T cell"}, "hotspots_Tcell_r30"),
    ("hotspots", {"what": "marker"}, "hotspots_marker_r30"),  # no marker yet: the name before one is chosen
    ("hotspots", {"alpha": 0.1}, "hotspots_r30_a0p1"),
    ("aggregates", {"purity": 75, "radius": 40}, "aggregates_p75_r40"),
    ("proximity", {"types": ["T", "Tumor"]}, "proximity_T_Tumor_r20"),
    ("gradients", {"reference": "Tumor", "bins": 8}, "gradients_Tumor_b8"),
    ("boundary", {"radius": 25}, "boundary_r25"),
    ("quality", {}, "quality_r30"),
    ("quality", {"strict": "strict", "edge": True, "cells": False}, "quality_r30_strict_nocells_edge"),
    ("svg", {"within": True}, "svg_k6_within"),
    ("compare", {}, "compare"),
    ("compare", {"what": "measure"}, "compare_measure"),
    ("compare", {"what": "expression", "markers": ["CD3"]}, "compare_CD3"),
    ("fold_change", {"from": ["ctrl"], "normalize": False}, "fold_change_ctrl_nonormalize"),
])
def test_a_name_says_the_settings_that_change_the_result(tool_id, params, expected):
    assert tools.setting_name(tool_id, params, {}, "leiden_r0p6") == expected


def test_names_are_short_safe_and_the_same_for_the_same_settings():
    many = [f"Marker-{i} (v2)" for i in range(40)]
    for tool_id in named_tools():
        for params in ({}, {"markers": many, "types": many, "from": many, "reference": "A very long name " * 4,
                            "target": "x y z", "celltype": "CD8+ T cell", "radius": 12.75}):
            name = tools.setting_name(tool_id, params, {}, "src")
            assert SAFE.match(name), (tool_id, name)
            assert len(name) <= tools.NAME_MAX, (tool_id, name)
            assert name == tools.setting_name(tool_id, dict(params), {}, "src")
    # A long marker list: its first two, how many more, and a digest that tells two such lists apart.
    one = tools.setting_name("cluster", {"markers": ["CD3", "CD8", "CD4", "CD20", "PanCK"]})
    two = tools.setting_name("cluster", {"markers": ["CD3", "CD8", "CD4", "CD20", "Ki67"]})
    assert one.startswith("leiden_r0p6_CD3_CD8_3more_") and one != two


def test_two_numbers_shown_together_never_share_a_short_name():
    for tool_id in named_tools():
        fields = [f for f in tools.TOOLS[tool_id]["fields"] if f["kind"] in ("number", "slider")
                  and f.get("naming") is not False]
        for i, a in enumerate(fields):
            for b in fields[i + 1:]:
                if tools._abbrev(a) != tools._abbrev(b):  # noqa: SLF001
                    continue
                # Allowed only when they never show at once (Radius / Nearest under one Neighbors choice).
                ka, kb = a.get("show_if") or {}, b.get("show_if") or {}
                assert any(k in kb and ka[k] != kb[k] for k in ka), (tool_id, a["name"], b["name"])


# -- reruns, own columns, typed names, older notebooks -------------------------------------------------------


WORK = {"exists": True, "columns": [{"name": "ct", "kind": "category", "n": 2, "categories": ["T", "Tumor"]}],
        "images": ["a"], "markers": ["CD3", "KRT"], "uns": []}


def _ran(cell_id, tool_id, label, params=None, names=None, **run):
    cell = {"id": cell_id, "tool": tool_id, "params": dict(params or {}), "stale": None,
            "run": {"status": "done", "run_id": f"run_{cell_id}", "params": dict(params or {}),
                    "effective": {"key": tools.TOOLS[tool_id]["call"], "label": label, "inputs": {"source": "ct"}},
                    **run}}
    if names is not None:
        cell["names"] = names
    return cell


def _label(document, cell_id, params, work=WORK):
    original = tools.column_roles
    try:
        tools.column_roles = lambda document, work: {"ct": "labels", **{c["name"]: "labels"
                                                                         for c in work.get("columns") or []}}
        return tools.effective("aggregates", {"source": "ct", **params}, work, document, cell_id)
    finally:
        tools.column_roles = original


def test_other_settings_a_new_name_the_same_settings_the_same_column():
    work = {**WORK, "columns": WORK["columns"] + [{"name": "aggregates_p60_r30", "kind": "category"}]}
    step = _ran("c1", "aggregates", "aggregates_p60_r30", {"source": "ct"},
                names={"aggregates_p60_r30": "aggregates_p60_r30"})
    document = {"cells": [step]}
    same = _label(document, "c1", {}, work)
    assert same["label"] == "aggregates_p60_r30" and same["named"] == "aggregates_p60_r30"
    other = _label(document, "c1", {"radius": 50}, work)
    assert other["label"] == "aggregates_p60_r50" and other["kwargs"]["label"] == "aggregates_p60_r50"
    # Back to settings it ran with before: its own earlier column, never `_2`.
    step["names"]["aggregates_p60_r50"] = "aggregates_p60_r50"
    step["run"]["effective"]["label"] = "aggregates_p60_r50"
    work["columns"].append({"name": "aggregates_p60_r50", "kind": "category"})
    assert _label(document, "c1", {}, work)["label"] == "aggregates_p60_r30"
    # Another step with those settings gets a name of its own.
    document["cells"].append({"id": "c2", "tool": "aggregates", "params": {}, "run": None, "stale": None})
    assert _label(document, "c2", {}, work)["label"] == "aggregates_p60_r30_2"
    # The earlier column stays the step's own: never offered to it as its input.
    assert {"aggregates_p60_r30", "aggregates_p60_r50"} <= tools.own_outputs(step)


def test_a_typed_name_is_kept_as_typed():
    step = _ran("c1", "aggregates", "aggregates_p60_r30", names={"aggregates_p60_r30": "aggregates_p60_r30"})
    eff = _label({"cells": [step]}, "c1", {"radius": 50, "label": "nests"})
    assert eff["label"] == "nests" and "named" not in eff


def test_an_older_notebook_keeps_its_column_for_the_same_settings():
    # Ran under the older fixed name, no names recorded.
    work = {**WORK, "columns": WORK["columns"] + [{"name": "spatialAggregate", "kind": "category"}]}
    step = _ran("c1", "aggregates", "spatialAggregate", {"source": "ct", "purity": 60})
    document = {"cells": [step]}
    assert tools.own_names(step) == {"aggregates_p60_r30": "spatialAggregate"}
    assert _label(document, "c1", {"purity": 60}, work)["label"] == "spatialAggregate"
    # Other settings: a new column; the old one is left as it is.
    assert _label(document, "c1", {"purity": 80}, work)["label"] == "aggregates_p80_r30"
    # A name the person typed then is not an automatic one.
    typed = _ran("c1", "aggregates", "nests", {"source": "ct", "label": "nests"})
    assert tools.own_names(typed) == {}
    # Clustering's older name for another default resolution is not today's default.
    old = _ran("k1", "cluster", "leiden_r1", {})
    assert tools.own_names(old) == {}
    kept = _ran("k1", "cluster", "leiden_r1", {"resolution": 1.0})
    assert tools.own_names(kept) == {"leiden_r1": "leiden_r1"}


def test_earlier_columns_keep_the_role_of_the_step_that_wrote_them():
    work = {"exists": True, "columns": [{"name": n, "kind": "category"} for n in
                                        ("ct", "neighborhoods_r30_n6", "neighborhoods_r50_n6")]}
    step = {"id": "n1", "tool": "neighborhoods", "params": {}, "stale": None,
            "names": {"neighborhoods_r30_n6": "neighborhoods_r30_n6", "neighborhoods_r50_n6": "neighborhoods_r50_n6"},
            "run": {"status": "done", "effective": {"key": "sp.spatialDomains", "label": "neighborhoods_r50_n6"}}}
    roles = tools.column_roles({"cells": [step]}, work)
    assert roles["neighborhoods_r30_n6"] == roles["neighborhoods_r50_n6"] == "neighborhoods"


# -- end to end: a rerun with other settings, through the page's routes ------------------------------------


def test_a_rerun_with_other_settings_writes_a_new_column_and_readers_stay(client):  # noqa: F811
    pytest.importorskip("scimappro")
    from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run

    base = "/plugins/scimap/api"
    nb = _ok(client.post(f"{base}/notebooks", json={"kind": "project", "ref": "tonsil"}))["notebook_id"]
    view = _ok(client.get(f"{base}/notebooks/{nb}"))["view"]
    _run(client, nb, view["notebook"]["cells"][0]["id"])
    cluster = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    _run(client, nb, cluster)
    nbh = _add(client, nb, "neighborhoods", {"source": "kmeans_k4", "n": 3})
    view, step = _run(client, nb, nbh)
    first = step["run"]["effective"]["label"]
    # A new step's radius is suggested from the data's own cell spacing.
    radius = step["params"].get("radius", 30)
    assert first == f"neighborhoods_r{tools._short(radius)}_n3"  # noqa: SLF001
    reader = _add(client, nb, "composition", {"source": first})
    _run(client, nb, reader)

    def patch(params):
        return _ok(client.patch(f"{base}/notebooks/{nb}",
                                json={"ops": [{"op": "set_params", "id": nbh, "params": params}]}))["view"]

    def columns(view):
        return {c["name"] for c in view["working"]["columns"]}

    def find(view, cid):
        return next(c for c in view["notebook"]["cells"] if c["id"] == cid)

    # The form shows the name the next run writes, before it runs.
    view = patch({"radius": 50})
    assert find(view, nbh)["default_label"] == "neighborhoods_r50_n3"
    view, step = _run(client, nb, nbh)
    second = step["run"]["effective"]["label"]
    assert second == "neighborhoods_r50_n3"
    assert {first, second} <= columns(view)
    assert step["names"] == {first: first, second: second}
    assert view["roles"][first] == view["roles"][second] == "neighborhoods"
    # The reader keeps reading the old column: offered the new one, never moved onto it.
    read = find(view, reader)
    assert read["params"]["source"] == first and read["run"]["effective"]["inputs"]["source"] == first
    assert (read.get("derived") or {}).get("switch") == {"from": first, "to": second, "producer": nbh}
    # Run all leaves it waiting for Keep or Switch: running it again would read the same column.
    answer = _ok(client.post(f"{base}/notebooks/{nb}/run_all", json={}))
    assert not find(answer["view"], reader).get("job_id")

    # The same settings again: its own column, no second copy.
    before = columns(view)
    view, step = _run(client, nb, nbh)
    assert step["run"]["effective"]["label"] == second and columns(view) == before
    # Back to the first settings: its first column, with no Overwrite / Keep both question.
    patch({"radius": radius})
    view, step = _run(client, nb, nbh)
    assert step["run"]["effective"]["label"] == first and columns(view) == before
    # A typed name is kept as typed.
    patch({"label": "niches"})
    view, step = _run(client, nb, nbh)
    assert step["run"]["effective"]["label"] == "niches" and "niches" in columns(view)


from plexora.plugins.scimap.tests.test_scimap_flow import client  # noqa: E402, F401
