"""What the assistant's calls do with a request written another way, and what they say of a result that is not settled:
from questions asked of the real model (2026-12-30). Each was a refused call, a wrong number or a silent gap."""

from __future__ import annotations

import numpy as np
import pytest

from plexora.plugins.scimap.server import agentsteps, cellsets, headlines, labelbasis, notebooks, panelcheck, regions, results, samples, store, tools, workflow
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_handson import _composition, _done, _images, hands  # noqa: F401

PANEL = ["CD31", "CD45", "CD68", "CD4", "FOXP3", "CD8a", "CD45RO", "CD20", "PD-L1", "CD3e", "CD163", "E-cadherin", "PD-1", "Ki67",
         "Pan-CK", "SMA"]


# -- rules that name the cells -----------------------------------------------------------------


def test_the_rules_say_what_a_type_has_and_leave_the_rest_to_scimappro():
    said = panelcheck.check(PANEL, ["T cell", "CD8 T cell", "macrophage", "tumor", "endothelial"])
    rules = {r["name"]: r for r in said["rules"]}
    assert rules["tumor"]["rule"] == "(E-cadherin+ or Pan-CK+)" and rules["macrophage"]["rule"] == "(CD68+ or CD163+)"
    assert rules["CD8 T cell"] == {"name": "CD8 T cell", "rule": "CD8a+", "parent": "T cell"}
    assert not any("-," in r["rule"] or r["rule"].endswith("-") for r in said["rules"]), "a minus leaves cells with no name"
    assert "settled" in said["why"]
    alone = panelcheck.check(PANEL, ["CD8 T cell"])["rules"]
    assert alone == [{"name": "CD8 T cell", "rule": "CD3e+, CD8a+"}]


def test_with_no_type_asked_the_panel_says_all_it_can_name():
    said = panelcheck.check(PANEL, None)
    asked = {r["asked"] for r in said["cell_types"]}
    assert {"T cell", "B cell", "Macrophage", "Epithelial"} <= asked and "Immune" not in asked


def test_a_rule_with_or_between_commas_is_read_as_its_neighbors():
    rows = agentsteps._rules([{"name": "Epithelial", "rule": "E-cadherin+ or Pan-CK+, CD4-"}, {"name": "T", "rule": "CD3+ or CD8+"},
                              {"name": "M", "rule": "(CD68+ or CD163+), CD3-"}])
    assert [r["rule"] for r in rows] == ["(E-cadherin+ or Pan-CK+), CD4-", "CD3+ or CD8+", "(CD68+ or CD163+), CD3-"]


@pytest.fixture
def labelled(tmp_path):
    """A file as Cell types from gates leaves it: 4 of 10 cells with no type, each for another reason."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    said = [("T", "DIRECT", "CD3+ → T.")] * 6 + [
        ("Unknown", "NO_POSITIVE_MARKER", "No lineage marker positive."), ("Unknown", "ONLY_STATE_MARKERS", "Only state markers positive."),
        ("Unknown", "NO_DEFINITION_MET", "CD3+ SMA+ → Unknown: T not met (SMA positive); Stromal not met (CD3 positive)."),
        ("Unknown", "NO_DEFINITION_MET", "CD8+ → Unknown: CD8 T cell not met (CD3 negative).")]
    obs = pd.DataFrame(said, columns=["t", "t_reason", "t_rationale"], index=[str(i) for i in range(10)]).astype("category")
    path = tmp_path / "labels.h5ad"
    ad.AnnData(np.zeros((10, 1), dtype="float32"), obs=obs).write_h5ad(path)
    return path


def test_cells_with_no_type_are_counted_and_explained(labelled):
    found = labelbasis.unnamed(labelled, "t")
    assert (found["cells"], found["of"], found["none"], found["state"], found["excluded"], found["partly"]) == (4, 10, 1, 1, 1, 1)
    assert {m for m, _n in found["by"]} == {"SMA", "CD3"} and found["lacking"] == [("CD3", 1)]
    line = labelbasis.unnamed_line(found)
    assert line.startswith("40% of cells have no type:") and "its rule excludes" in line and "no CD3" in line
    body = {"unnamed": found, "n_cells": 10, "groups": [{"id": "T", "count": 6, "pct": 60.0}, {"id": "Unknown", "count": 4, "pct": 40.0}]}
    head = headlines.labels(body, "celltypes")["headline"]
    assert head["strong"] == "1 cell type" and "40.0% have no type" in head["rest"], "Unknown is not a type"
    check = workflow.check_line("celltypes", body)
    assert check["tone"] == "warn" and "no type" in check["text"], "never 'Looks fine' over cells with no name"


# -- calls written another way -----------------------------------------------------------------


def test_a_setting_under_another_name_is_the_tools_own():
    if "outline" in tools.TOOLS:  # a SCIMAP Pro with sp.spatialRegions
        read = agentsteps.placed_right("outline", {"params": {"cell_type": ["Tumor"], "minCells": 20}})["params"]
        assert read == {"celltype": ["Tumor"], "min_cells": 20}
    assert agentsteps.placed_right("composition", {"params": {"phenotype": "study_type"}})["params"] == {"source": "study_type"}
    kept = {"source": "a", "phenotype": "b"}
    assert agentsteps.placed_right("composition", {"params": kept})["params"] == kept, "two of them: refused, never guessed"


def test_an_unknown_plot_does_not_stop_the_analysis(hands):  # noqa: F811
    said = _done(hands("scimap_analyze", tool="composition", params={}, views=["nope", "table"]))
    assert said["status"] == "done" and "nope" in said["plots_left_out"][0]
    alone = hands("scimap_change_step", action="views", cell_id=said["cell_id"], views=["nope"])
    assert not alone["ok"] and "nope" in alone["error"]["message"], "asked for by itself, it is refused"


def test_a_test_that_cannot_read_a_result_becomes_the_one_that_does(monkeypatch):
    from plexora.plugins.scimap.server import registry

    monkeypatch.setattr(registry, "record", lambda tool: {"name": tool, "statistics": {"between_groups": {"tool": "compare", "params": {}}}})
    assert agentsteps._test_of("distance", {"by": "arm", "test": "association"}) == ("compare", {"by": "arm"})
    with pytest.raises(agentsteps.RunError):
        agentsteps._test_of("distance", {"by": "arm", "test": "survival"})


def test_plexoras_own_tools_know_which_images_the_notebook_has(hands):  # noqa: F811
    names = [i["name"] for i in _images(hands.world.id)]
    said = hands("inspect_project", project="Analysis")
    if len(names) > 1:
        assert not said["ok"] and names[0] in said["error"]["message"]
    assert hands("inspect_project", project=names[0])["ok"] and hands("inspect_project", image=names[0])["ok"]


def test_a_plots_name_saves_its_numbers_as_a_table(hands):  # noqa: F811
    cell = _composition(hands)
    view = next(p["view"] for p in _done(hands("scimap_read_notebook", cell_id=cell))["plots"] if p.get("open"))
    assert _done(hands("scimap_save_file", what="table", cell_id=cell, name=view))["rows"] > 0
    assert not hands("scimap_save_file", what="table", cell_id=cell, name="nope")["ok"]


# -- what a change did -------------------------------------------------------------------------


def test_a_gate_is_moved_by_a_share_of_the_staining_and_says_what_changed(hands):  # noqa: F811
    marker, image = notebooks.work_of(store.load(hands.world.id))["markers"][0], _images(hands.world.id)[0]["name"]
    _done(hands("scimap_edit_data", gates=[{"marker": marker, "value": 4}]))
    said = _done(hands("scimap_edit_data", gates=[{"marker": marker, "percent": 20, "image": image}]))["gates"]
    from plexora.plugins.scimap.server import gatestep, handson
    import math

    now = gatestep.setup(hands.world.id)
    logged = handson._is_logged(notebooks.work_of(store.load(hands.world.id)), now)
    wanted = math.log1p(math.expm1(4) * 1.2) if logged else 4.8
    assert now["stored"][marker][image] == pytest.approx(wanted, abs=.02)
    row = said["changed"][0]
    assert row["marker"] == marker and row["image"] == image and " to " in row["positive"] and "%" in row["positive"]
    assert not hands("scimap_edit_data", gates=[{"marker": marker}])["ok"]


def test_one_images_detail_is_corrected_and_the_others_keep_the_datas_own(hands, monkeypatch):  # noqa: F811
    names = [i["name"] for i in _images(hands.world.id)]
    context = store.load(hands.world.id)["context"]
    was = samples.get(context)
    monkeypatch.setattr(tools, "image_level_columns", lambda document: {"donor": {n: f"P{k}" for k, n in enumerate(names)}})
    try:
        _done(hands("scimap_edit_data", samples=[{"column": "Donor", "values": {names[0]: "P9"}}]))
        held = samples.get(context)["rows"]
        assert held[names[0]]["donor"] == "P9" and [held[n]["donor"] for n in names[1:]] == [f"P{k}" for k in range(1, len(names))]
    finally:
        notebooks.save_samples(hands.world.id, was)


def test_a_removed_step_takes_the_checks_made_for_it(monkeypatch):
    def cell(i, reads=(), label=None, check=False):
        return {"id": i, "by": {"kind": "assistant", "role": "check" if check else "result"},
                "ran": {"effective": {"label": label, "inputs": dict(enumerate(reads))}}}

    cells = [cell("types", label="types"), cell("clusters", label="leiden", check=True),
             cell("mix", ["types", "leiden"], check=True), cell("mine", ["types"])]
    monkeypatch.setattr(agentsteps, "_document", lambda _n: {"cells": cells})
    monkeypatch.setattr(notebooks, "_shown_run", lambda c: c["ran"])
    assert agentsteps._checks_of("nb", "types") == ["mix", "clusters"]
    cells.append(cell("used", ["leiden"]))
    assert agentsteps._checks_of("nb", "types") == ["mix"], "clusters another step reads stay"
    assert agentsteps._checks_of("nb", "mine") == []


# -- numbers in the page's words -----------------------------------------------------------------


def test_a_plots_groups_have_their_names_not_their_places():
    entry = {"figure": {"layout": {"xaxis": {"tickvals": [0, 1], "ticktext": ["B cell", "T cell"]}, "yaxis": {"tickvals": [0, 10], "ticktext": ["0", "10"]}},
                        "data": [{"type": "bar", "name": "a", "x": [0, 1], "y": [10, 20]},
                                 {"type": "scatter", "name": "b", "x": [0.05, 0.9], "y": [3, 4]}]}}
    assert agentsteps.drawn_table(entry)["rows"] == [["a", "B cell", 10], ["a", "T cell", 20], ["b", "B cell", 3], ["b", "T cell", 4]]


def test_counts_are_scaled_to_what_the_cells_hold_when_the_usual_total_is_far_above(tmp_path):
    import anndata as ad
    import numpy as np

    from plexora.plugins.scimap.server import countfigs

    rng = np.random.default_rng(0)
    path = tmp_path / "counts.h5ad"
    ad.AnnData(rng.poisson(2, (300, 100)).astype("float32")).write_h5ad(path)
    assert countfigs.middle(path) == pytest.approx(200, rel=.1) and countfigs.near(countfigs.middle(path)) == 200


# -- two maps side by side, and a map in the person's own figure --------------------------------


def _opts(notebook, cell_id):
    cell = next(c for c in store.load(notebook)["cells"] if c["id"] == cell_id)
    return [(p["view"], (p.get("opts") or {}).get("color")) for p in cell.get("views") or []], (cell.get("params") or {}).get("color")


def test_a_umap_is_shown_in_two_colors_side_by_side(hands):  # noqa: F811
    work = notebooks.work_of(store.load(hands.world.id))
    kinds = next(c["name"] for c in work["columns"] if "B cell" in (c.get("categories") or []))
    marker = work["markers"][0]
    said = _done(hands("scimap_analyze", tool="umap", params={}, on_clash="keep_both", views=[
        {"view": "embedding", "settings": {"color": kinds}}, {"view": "embedding", "settings": {"color": marker}}]))
    step = said["cell_id"]
    assert _opts(hands.world.id, step) == ([("embedding", None), ("embedding", marker)], kinds)
    # Asked for again in another color, the step is not run again and what it shows stays.
    again = _done(hands("scimap_analyze", tool="umap", params={"color": "imageid"}))
    assert again["cell_id"] == step
    shown, main = _opts(hands.world.id, step)
    assert main == kinds and shown[-1] == ("embedding", "imageid") and len(shown) == 3
    # The tissue map has a color of its own.
    _done(hands("scimap_change_step", cell_id=step, views=[{"view": "tissue", "settings": {"color": "imageid"}}]))
    assert _opts(hands.world.id, step) == ([("tissue", "imageid")], kinds)

    # The person's own figure reads the map, says no to one that is not there, and is looked at without naming its plot.
    drawn = _done(hands("scimap_analyze", tool="custom_plot", params={"title": "Map", "code":
                        f'plt.scatter(cells["umap_1"], cells["umap_2"], s=2)\nnumbers = cells[["umap_1", "umap_2", "{kinds}"]].head()'}))
    assert drawn["status"] == "done", drawn
    held = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == drawn["cell_id"])["run"]["effective"]
    label = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == step)["run"]["effective"]["label"]
    assert held["maps"] == {"umap_1": [label, 0], "umap_2": [label, 1]} and f"obsm:{label}" in held["reads_sections"]
    assert hands("scimap_look_at_plot", cell_id=drawn["cell_id"])["ok"]
    lost = hands("scimap_analyze", tool="custom_plot", params={"code": 'plt.scatter(cells["tsne_1"], cells["tsne_2"])'})
    assert "Run that step first" in str(lost)


def test_a_plots_numbers_are_in_the_percent_it_writes_and_none_is_cut_off():
    images, kinds = [f"I{i}" for i in range(12)], [f"T{k}" for k in range(9)]
    figure = {"data": [{"type": "bar", "name": k, "x": images, "y": [0.0388] * 12} for k in kinds],
              "layout": {"xaxis": {"title": {"text": "Image"}}, "yaxis": {"title": {"text": "Share of cells"}, "tickformat": ".0%"}}}
    long = agentsteps.drawn_table({"figure": figure})
    assert long["columns"] == ["series", "Image", "Share of cells (%)"] and long["rows"][0] == ["T0", "I0", 3.88]
    grid = agentsteps._wide(long)
    assert grid["of"] == 12 and grid["columns"] == ["Image", *kinds] and grid["value"] == "Share of cells (%)"
    assert grid["rows"][0] == ["I0", *[3.88] * 9]
    points = {"columns": ["series", "x", "y"], "rows": [["a", i * 0.1, i] for i in range(30)], "of": 30}
    assert agentsteps._wide(points) is points


def test_the_column_of_cell_types_is_known_by_what_it_holds(hands):  # noqa: F811
    work = notebooks.work_of(store.load(hands.world.id))
    kinds = next(c["name"] for c in work["columns"] if "B cell" in (c.get("categories") or []))
    given = {"notebook_id": hands.world.id, "params": {"group_by": kinds}}
    assert agentsteps.placed_right("composition", given)["params"] == {"source": kinds}
    arm = {"notebook_id": hands.world.id, "params": {"group_by": "arm"}}
    assert agentsteps.placed_right("composition", arm)["params"] == {"split_by": "arm"}, "a sample column is what the shares are split by"


def test_a_result_never_takes_the_name_of_the_cell_types_it_reads(hands):  # noqa: F811
    work = notebooks.work_of(store.load(hands.world.id))
    kinds = next(c["name"] for c in work["columns"] if "B cell" in (c.get("categories") or []))
    given = {"notebook_id": hands.world.id, "params": {"label": kinds}}
    assert agentsteps.placed_right("interaction", given)["params"] == {"source": kinds}
    # Typed on the page, a table named as another step's column is asked about, as a column would be.
    document = store.load(hands.world.id)
    document["cells"].append({"id": "c_types", "tool": "celltypes", "params": {}, "run": {"status": "done", "run_id": "r1", "effective":
                              {"label": kinds, "key": "sc.phenotype"}}})
    document["cells"].append({"id": "c_pairs", "tool": "interaction", "params": {"label": kinds}})
    found = notebooks.clash(document, document["cells"][-1], work, {"label": kinds, "key": "sp.spatialCooccurrence"})
    assert found and found["kind"] == "step" and found["keep_both"] != kinds
    assert notebooks.clash(document, document["cells"][-1], work, {"label": "mine", "key": "sp.spatialCooccurrence"}) is None


def test_a_list_of_markers_is_measured_without_the_ones_the_panel_lacks(hands):  # noqa: F811
    from plexora.plugins.scimap.server import naming

    reader = naming.Reader(hands.world.id)
    said = reader.settings("expression", {"markers": [reader.markers[0], "LGR5"]})
    assert said["markers"] == [reader.markers[0]] and reader.read == {"LGR5": "not in this data, left out"}
    with pytest.raises(Exception, match="no marker 'LGR5'"):
        naming.Reader(hands.world.id).settings("expression", {"markers": ["LGR5"]})


def test_clusters_made_on_one_type_are_found_again_by_the_next_step(hands):  # noqa: F811
    work = notebooks.work_of(store.load(hands.world.id))
    kinds = next(c["name"] for c in work["columns"] if "B cell" in (c.get("categories") or []))
    only = {kinds: ["Macrophage"]}
    first = _done(hands("scimap_analyze", tool="cluster", only=only, params={"method": "kmeans", "k": 3, "label": "mac_sub"}, skip_quality=True))
    assert first["status"] == "done", first
    document = store.load(hands.world.id)
    apart = next(c["data_id"] for c in document["cells"] if c["id"] == first["cell_id"])
    # With the same cells named, and with none named at all: the column says which cells are meant.
    for more in ({"only": only}, {}):
        said = _done(hands("scimap_analyze", tool="markers", params={"source": "mac_sub"}, **more))
        assert said["status"] == "done", said
        made = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == said["cell_id"])
        assert made["data_id"] == apart
    # A plot is `view` to one tool and `plot` to the other: both take both.
    assert hands("scimap_look_at_plot", cell_id=first["cell_id"], plot="heatmap")["ok"]
    assert hands("scimap_read_notebook", cell_id=first["cell_id"], view="heatmap")["ok"]


# -- the second look (2026-12-30): questions of a kind not asked before --------------------------


def test_a_plots_setting_and_its_functions_argument_are_told_apart_wherever_they_were_given(hands):  # noqa: F811
    cell = _composition(hands)
    (panel,) = agentsteps._panels("compare", [{"view": "samples", "settings": {"cell_type": "Tumor", "fontsize": 18},
                                               "arguments": {"summary": "box"}}])
    assert panel["opts"] == {"feature": "Tumor", "summary": "box", "extra": "fontSize = 18"}
    with pytest.raises(agentsteps.RunError, match="no setting 'nope'"):
        agentsteps._panels("compare", [{"view": "samples", "settings": {"nope": 1}}])
    said = hands("scimap_change_step", action="views", cell_id=cell, views=["groups"])
    assert not said["ok"]


def test_the_rows_asked_about_come_first_and_are_found_by_their_words():
    pairs = [{"from": a, "to": b, "log_ratio": -i / 10, "above": 3, "n_images": 6, "p_adjusted": .5} for i, (a, b) in enumerate(
        [("CD8 T cell", "Macrophage"), ("T cell", "Macrophage"), ("T cell", "B cell")] + [(f"k{i}", "z") for i in range(60)])]
    body = {"pairs": pairs, "unit": {"n": 6}, "pieces": True}
    first = agentsteps.main_table(body, 5, about=[["T cell", "B cell"]])
    assert first["rows"][0][:1] == ["T cell next to B cell"] and len(first["rows"]) == 5
    assert "pieces of tissue" in first["rows"][0][2], "a piece is not an image"
    assert [r[0] for r in agentsteps.found_rows(body, ["B cell T cell"])["rows"]] == ["T cell next to B cell"]
    assert agentsteps.found_rows(body, ["Neutrophil"])["rows"] == []


def test_a_row_that_was_not_tested_is_not_called_missing():
    from plexora.plugins.scimap.server import questions

    body = {"table": {"columns": [{"key": "a", "label": "Feature"}, {"key": "n", "label": "n"}], "rows": [["B cell", 2]]}}
    assert "was not tested" in questions._no_row(body, ["B cell"]) and "n: 2" in questions._no_row(body, ["B cell"])
    assert "no row for T cell" in questions._no_row(body, ["T cell"])


def test_a_table_the_assistant_laid_out_is_a_file(hands):  # noqa: F811
    saved = _done(hands("scimap_save_file", what="table", filename="prism", rows=[["R", "NR"], [1, 2], ["", 3]]))
    assert saved["file"] == "prism.csv" and saved["rows"] == 2


def test_the_routine_step_a_step_reads_from_runs_first(hands, monkeypatch):  # noqa: F811
    real, missing = notebooks.run_cell, {"now": True}

    def run_cell(notebook, cell, **kw):
        tool = next(c["tool"] for c in store.load(notebook)["cells"] if c["id"] == cell)
        if tool == "umap":
            missing["now"] = False
        elif missing["now"]:
            raise agentsteps.RunError("invalid_input", "Make the map first.", {"reason": "first", "first": "umap"})
        return real(notebook, cell, **kw)

    monkeypatch.setattr(notebooks, "run_cell", run_cell)
    said = _done(hands("scimap_analyze", tool="composition", params={}))
    assert said["status"] == "done" and said["ran_first"][0]["name"] == "UMAP"
    order = [c["id"] for c in hands.world.cells()]
    assert order.index(said["ran_first"][0]["cell_id"]) == order.index(said["cell_id"]) - 1


def test_a_missing_routine_step_is_named_to_the_person(monkeypatch):
    monkeypatch.setattr(tools, "_rna", lambda work: True)
    with pytest.raises(tools.StepFirst, match="Normalize the counts first") as said:
        tools.expression_layer({"layers": ["raw"]})
    assert said.value.step == "normalize"


def test_a_functions_own_settings_are_read_like_any_steps(hands):  # noqa: F811
    read, said = agentsteps.named(hands.world.id, "function", {"params": {"function": "tl.populationArea",
                                                                          "arguments": {"Phenotype": "cell types", "image_id": "x"}}})
    column = read["params"]["arguments"]["phenotype"]
    assert column in {c["name"] for c in notebooks.work_of(store.load(hands.world.id))["columns"]} and said["cell types"] == column


def test_a_function_reads_the_latest_result_it_is_made_from(monkeypatch):
    from plexora.plugins.scimap.server import catalog, functionstep

    if "tl.sampleSize" not in catalog.offered():
        pytest.skip("the installed SCIMAP Pro has no Sample size")
    field = next(f for f in functionstep.fields("tl.sampleSize") if f["name"] == "values")
    assert field["result_of"] == ["tl.compareGroups"] and field["default"] is None
    assert next(f for f in functionstep.fields("tl.sampleSize") if f["name"] == "features")["kind"] == "literal", "rows, not markers"
    ran = {"c1": {"key": "tl.compareGroups", "label": "compare"}, "c2": {"key": "tl.compareGroups", "label": "compare_2"}, "c3": {}}
    monkeypatch.setattr(notebooks, "_shown_run", lambda cell: {"effective": ran[cell["id"]]})
    document = {"cells": [{"id": i} for i in ran]}
    assert functionstep._stored(field, None, document, "c3", {}) == "compare_2"
    assert functionstep._stored(field, "c1", document, "c3", {}) == "compare"
    with pytest.raises(ValueError, match="no result is called 'x'.*compare_2"):
        functionstep._stored(field, "x", document, "c3", {})
    with pytest.raises(ValueError, match="run that first"):
        functionstep._stored(field, None, {"cells": []}, "c3", {})


def test_a_table_with_a_column_per_gene_says_what_each_row_is_highest_in():
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import functionstep

    wide = pd.DataFrame(np.zeros((2, 100)), columns=[f"G{i:03}" for i in range(100)], index=["program_0", "program_1"])
    wide.loc["program_1", "G099"] = 5.0
    shown = functionstep._as_table(wide, "nmf")
    assert [c["label"] for c in shown["columns"]] == ["Name", "highest of 100 columns"] and shown["rows"][1][1] == "G099 5"


# -- the fifth look: stains, the viewer's gates, functions between groups -----------------------


def test_a_quality_check_says_which_stains_look_wrong(tmp_path):
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results

    data = ad.AnnData(np.zeros((2, 1), dtype="float32"))
    images = ["a", "b", "c"]
    data.uns["q_panel_markers"] = pd.DataFrame([{"image": i, "marker": m, "dynamicRange": r} for m, r in (("CK", 8.0), ("CD20", 1.2),
                                                ("CD3", 5.0)) for i in images])
    data.uns["q_panel_flags"] = pd.DataFrame([{"image": "b", "metric": "medianRatio", "marker": "CK", "value": 6.52, "direction": "high"},
                                              {"image": "b", "metric": "density", "marker": "", "value": 2.0, "direction": "high"}])
    path = tmp_path / "q.h5ad"
    data.write_h5ad(path)
    said = results.stain_check(path, {"artifacts": {"column": "q_panel"}})
    assert [r[0] for r in said["table"]["rows"]] == ["CD20", "CK", "CD3"], "what looks wrong comes first"
    assert said["table"]["rows"][1][-1] == "b: the typical cell is 6.5 times the other images'"
    assert said["notes"][0] == "Stained unlike the other images: CK in b (6.5 times as bright)."
    assert said["notes"][1] == "Bright cells under 1.5 times the dim ones: CD20 in 3 of 3 images.", "the numbers, no reading of them"
    assert results.stain_check(path, {}) is None and results.stain_check(path, {"artifacts": {"column": "none"}}) is None


def test_gates_that_are_only_in_the_viewer_are_read_in_first(monkeypatch):
    from plexora.plugins.scimap.server import gates, outlinestep, pystep

    monkeypatch.setattr(outlinestep, "gated", lambda work, document, m: {"threshold": {"a": 1.0} if m == "CD3" else {}, "missing": []})
    monkeypatch.setattr(gates, "thresholds", lambda document, markers=None: {"p": {m: [1.0, 2.0] for m in markers or () if m == "CD8"}})
    work = {"markers": ["CD3", "CD8", "CD20"], "columns": [], "images": ["a"]}
    outlinestep.gates_first(work, {}, ["CD3", "CD20"])  # read in already, or gated nowhere
    with pytest.raises(tools.StepFirst) as said:
        pystep.plan({"code": "mask = positive('CD8')"}, work, {}, "c1")
    assert said.value.step == "gate" and said.value.params == {"refresh": True}


def test_one_plot_is_changed_as_it_is_looked_at(hands):  # noqa: F811
    cell = _composition(hands)
    view = next(p["view"] for p in agentsteps.digest(hands.world.id, cell)["plots"])
    said = _done(hands("scimap_change_step", cell_id=cell, plot=view, settings={"fontSize": 18}))
    held = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == cell)["views"]
    assert said["shows"] == [view] and "18" in str(held[0]["opts"]), "drawn with it"


def test_a_plots_numbers_are_found_by_name(hands):  # noqa: F811
    cell = _composition(hands)
    kind = agentsteps.main_table(notebooks.summary(hands.world.id, cell))["rows"][0][0]
    view = next(p["view"] for p in agentsteps.digest(hands.world.id, cell)["plots"])
    said = _done(hands("scimap_read_notebook", cell_id=cell, plot=view, find=[kind]))
    assert kind in str(said) and "Traceback" not in str(said)


def test_steps_on_the_same_cells_stand_in_the_order_they_were_made(hands):  # noqa: F811
    column = next(c for c in notebooks.work_of(store.load(hands.world.id))["columns"] if "type" in c["name"].lower())
    only = {column["name"]: [str(v) for v in column["categories"][:2]]}
    first = _done(hands("scimap_analyze", tool="composition", params={}, only=only))["cell_id"]
    second = _done(hands("scimap_analyze", tool="interaction", params={}, only=only))["cell_id"]
    order = [c["id"] for c in hands.world.cells()]
    assert order.index(first) < order.index(second)


def test_a_question_about_an_image_that_names_none_is_asked_of_each(monkeypatch):
    from plexora.plugins.scimap.server import viewertools

    listed = [{"name": "a", "project": "pa"}, {"name": "b", "project": "pb"}, {"name": "c", "project": None}]
    monkeypatch.setattr(store, "load", lambda notebook: {})
    monkeypatch.setattr(notebooks, "work_of", lambda document: {})
    monkeypatch.setattr(regions, "images_of", lambda document, work: listed)
    assert viewertools.on_every_image("nb", {"marker": "CD3"}) == [("a", {"marker": "CD3", "project": "pa"}),
                                                                   ("b", {"marker": "CD3", "project": "pb"})]
    assert viewertools.on_every_image("nb", {"image": "a"}) == []
    del listed[1:]
    assert viewertools.on_every_image("nb", {}) == [], "one image: it is the one"


def test_a_picture_of_the_tissue_is_a_file_the_chat_shows(hands, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from plexora.agent import registry
    from plexora.plugins.scimap.server import autogates, viewertools

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    monkeypatch.setattr(viewertools, "meant", lambda notebook, asked: (asked["tool"], asked["arguments"] or {}))
    monkeypatch.setattr(viewertools, "capabilities", lambda: {"render_region": SimpleNamespace(permission="read", name="region")})
    monkeypatch.setattr(autogates, "_session", lambda: None)
    real = registry.invoke
    monkeypatch.setattr(registry, "invoke", lambda session, name, arguments=None, **kw: {"ok": True, "_images": [{"data": png}]}
                        if name == "region" else real(session, name, arguments, **kw))
    saved = _done(hands("scimap_save_file", what="picture", filename="tissue"))
    url = f"/plugins/scimap/api/notebooks/{hands.world.id}/files/{saved['file']}"
    found = hands.world.client.get(url + "?view=1")
    assert saved["file"] == "tissue.png" and found.data == png and "attachment" not in found.headers.get("Content-Disposition", "")


def test_what_a_function_found_is_compared_between_groups(hands):  # noqa: F811
    from plexora.plugins.scimap.server import catalog

    if "result:{label}" not in {o["spec"] for o in (catalog.offered().get("sc.nmfPrograms") or {}).get("outputs") or ()}:
        pytest.skip("the installed SCIMAP Pro does not say what gene programs write")
    said = _done(hands("scimap_analyze", tool="function", params={"function": "sc.nmfPrograms", "arguments": {"nPrograms": 3}},
                       between={"by": "arm", "replicate": "patient"}))
    compared = said["comparison"]
    assert compared["status"] == "done" and "patient" in compared["over"], said
    assert {r[0] for r in compared["table"]["rows"]} == {"program_0", "program_1", "program_2"}


def test_a_result_kept_beside_another_is_the_one_that_is_read(hands):  # noqa: F811
    _done(hands("scimap_analyze", tool="umap", params={"label": "mine"}, on_clash="overwrite"))
    before = [c["id"] for c in hands.world.cells()]
    said = _done(hands("scimap_analyze", tool="umap", params={"label": "mine", "neighbors": 20}, on_clash="keep_both"))
    cells = {c["id"]: c for c in hands.world.cells()}
    assert said["status"] == "done" and cells[said["cell_id"]]["state"] == "done" and said["result"]
    assert len(cells) == len(before) + 1, "no empty step is left beside it"


def test_a_reach_too_short_for_cold_spots_says_so_and_names_one_that_is_not(tmp_path):
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results

    side = np.arange(40) * 10.0
    xy = np.array([(x, y) for x in side for y in side])
    kinds = np.where(np.arange(1600) % 10 == 0, "T cell", "Tumor")
    data = ad.AnnData(np.zeros((1600, 1), dtype="float32"), obs=pd.DataFrame(
        {"imageid": "a", "X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "kind": kinds}, index=[str(i) for i in range(1600)]))
    path = tmp_path / "h.h5ad"
    data.write_h5ad(path)
    eff = {"kwargs": {"radius": 10.5}, "inputs": {"source": "kind"}}
    said = results.cold_unseen(path, ["T cell"], eff, {})
    assert "cannot show cold spots of T cell: a cell has about 4 neighbors" in said and "10% of the cells" in said
    reach = float(said.rsplit("About ", 1)[1].split()[0])
    assert results.cold_unseen(path, ["T cell"], {**eff, "kwargs": {"radius": reach}}, {}) is None


def test_a_row_for_each_image_is_told_as_one_a_group():
    columns = [{"label": "Cell type"}, {"label": "Image"}, {"label": "Cells", "num": True}, {"label": "% cold", "num": True}]
    body = {"table": {"columns": columns, "rows": [[k, f"i{i}", 10, v * i] for k, v in (("A", 0.0), ("B", 2.0)) for i in range(9)]}}
    found = agentsteps.main_table(body)
    assert found["columns"] == ["Cell type", "images", "% cold, median image", "images with any cold"]
    assert found["rows"] == [["A", 9, 0.0, 0], ["B", 9, 8.0, 8]]
    assert len(agentsteps.main_table(body, 100)["rows"]) == 18, "every row, when they are asked for"


def test_a_table_is_an_excel_file_when_excel_is_asked_for(hands):  # noqa: F811
    from openpyxl import load_workbook

    from plexora.plugins.scimap.server import handson

    saved = _done(hands("scimap_save_file", what="table", format="xlsx", filename="counts", rows=[["Patient", "=1+1"], ["=1+1", 3.5], ["P2", ""]]))
    rows = list(load_workbook(handson.file_of(hands.world.id, saved["file"])).active.rows)
    assert saved["file"] == "counts.xlsx" and [[c.value for c in r] for r in rows] == [["Patient", "=1+1"], ["=1+1", 3.5], ["P2", None]]
    assert rows[1][0].data_type == "s", "never a formula"


def test_a_step_follows_its_cells_when_it_is_pointed_at_a_subsets_clusters(hands):  # noqa: F811
    column = next(c for c in notebooks.work_of(store.load(hands.world.id))["columns"] if "type" in c["name"].lower())
    only = {column["name"]: [str(column["categories"][-1])]}
    _done(hands("scimap_analyze", tool="cluster", params={}, only=only))
    clusters = next(v for v in agentsteps._made_columns(hands.world.id))
    step = _done(hands("scimap_analyze", tool="markers", params={"source": column["name"]}))["cell_id"]
    again = _done(hands("scimap_analyze", tool="markers", cell_id=step, params={"group_by": clusters}))
    assert again["cell_id"] == step and again["only"] and "cluster" in again["result"]


def test_other_words_for_a_setting_are_read_by_what_they_hold(monkeypatch):
    if "outline" in tools.TOOLS:
        read = agentsteps.placed_right("outline", {"only": {"kind": ["Vessel"]}, "params": {}})
        assert read["params"] == {"source": "kind", "celltype": ["Vessel"]} and "only" not in read
    read = agentsteps.placed_right("composition", {"params": {"source": "kind", "group": "arm"}})
    assert read["params"] == {"source": "kind", "split_by": "arm"}


def test_the_cells_of_any_group_are_drawn_from_a_few_images(monkeypatch, tmp_path, hands):  # noqa: F811
    import io

    from PIL import Image

    from plexora.agent import registry
    from plexora.plugins.scimap.server import showcells, viewertools

    work = notebooks.work_of(store.load(hands.world.id))
    tile, asked = io.BytesIO(), []
    Image.new("RGB", (40, 30)).save(tile, "PNG")
    monkeypatch.setattr(regions, "images_of", lambda document, work: [{"name": i, "project": f"p {i}"} for i in work["images"]])
    monkeypatch.setattr(showcells, "_channels", lambda project, markers: {**{m: m for m in markers}, None: "DNA"})
    monkeypatch.setattr(viewertools, "capabilities", lambda: {"render_cell_gallery": type("C", (), {"name": "gallery"})})
    monkeypatch.setattr(showcells, "_id_column", lambda work: "imageid_number")
    monkeypatch.setattr(showcells, "_ids", lambda path, column: list(range(work["n_cells"])))
    real = registry.invoke
    monkeypatch.setattr(registry, "invoke", lambda session, name, arguments=None, **kw: asked.append(arguments) or {
        "ok": True, "result": {"_images": [tile.getvalue()]}} if name == "gallery" else real(session, name, arguments, **kw))
    kind = next(c for c in work["columns"] if "type" in c["name"].lower())["categories"][0]
    made = _done(hands("scimap_show_cells", group=str(kind).upper(), n=12, markers=work["markers"][:2]))
    # Each image once for each marker, the same cells: two markers over each other mix into a color that is neither.
    assert made["group"] == str(kind) and len(asked) == 6 and all(a["n"] == 4 and a["channels"][1] == "DNA" for a in asked)
    assert all(len(a["channels"]) == 2 for a in asked) and asked[0]["cell_ids"] == asked[1]["cell_ids"]
    assert asked[0]["channels"][0] != asked[1]["channels"][0] and len(set(made["colors"].values())) == len(made["colors"]) == 3
    assert made["shown_to_person"] and made["file"].endswith(".png")
    marker, before = work["markers"][0], len(asked)
    bright = _done(hands("scimap_show_cells", group=f"brightest {marker} cells", n=12))
    from plexora.plugins.scimap.server import embedding

    level, first = embedding.marker_values(work, marker), asked[before]["cell_ids"]
    assert bright["group"] == f"Brightest {marker}" and "with the most" in bright["picked"] and asked[before]["channels"][0] == marker
    assert min(level[i] for i in first) > sorted(level)[len(level) // 2]
    lost = hands("scimap_show_cells", group="Zebra")
    assert not lost["ok"] and "No group is called 'Zebra'" in str(lost)


def test_two_types_are_held_against_each_other_inside_the_same_images(hands):  # noqa: F811
    column = next(c for c in notebooks.work_of(store.load(hands.world.id))["columns"] if "type" in c["name"].lower())
    first, second, other = (str(k) for k in column["categories"][:3])

    def said(tool, row, than, expect):
        made = _done(hands("scimap_analyze", tool=tool, params={"source": column["name"]},
                           question=f"Is {row[0]} nearer to {row[1]} than {than[0]} to {than[1]} by {tool}?",
                           hypotheses=[{"text": f"{row} {expect} {than} {tool}", "row": row, "than": than, "expect": expect}]))
        return made["asked"]["hypotheses"][0]

    close = said("distance", [first, second], [other, second], "closer_together")
    assert "against" in close["why"] and "x the distance (median" in close["why"] and " of " in close["why"]
    lost = said("distance", [first, second], [first, "Zebra"], "closer_together")
    assert "no value per image for" in lost["why"] and "Zebra" in lost["why"]


def test_closer_together_is_less_distance_and_more_neighbors():
    from plexora.plugins.scimap.server import questions

    assert questions._is_distance({"tool": "distance"}, {"effective": {}})
    assert not questions._is_distance({"tool": "interaction"}, {"effective": {}})
    assert not questions._is_distance({"tool": "distance"}, {"effective": {"kwargs": {"values": "near_within"}}})


# -- groups and numbers of the samples ---------------------------------------------------------


def _by_script(hands, code):
    made = agentsteps.analyze(hands.world.id, "python", {"title": "Sample values", "code": code})
    assert made["status"] == "done", made


PER_IMAGE = ("order = {n: i for i, n in enumerate(sorted(cells['image'].astype(str).unique()))}\n"
             "at = cells['image'].astype(str).map(order).astype(float)\n")


def test_a_group_a_script_gave_the_samples_is_compared_like_any_other(hands):  # noqa: F811
    _by_script(hands, PER_IMAGE + "adata.obs['half'] = (at.values % 2).astype(int)\nadata.obs['size'] = np.where(at.values % 2 > 0, 'large', 'small')")
    document = store.load(hands.world.id)
    roles = tools.column_roles(document, notebooks.work_of(document))
    assert roles["half"] == roles["size"] == "samples"
    for column in ("half", "size"):
        said = _done(hands("scimap_analyze", tool="composition", params={}, between={"by": column}))
        assert said["comparison"]["status"] == "done", said["comparison"]


def test_a_number_of_each_sample_is_followed_and_not_cut_into_groups(hands):  # noqa: F811
    from plexora.plugins.scimap.server import bynumber, catalog

    if bynumber.FUNCTION not in catalog.offered():
        pytest.skip("the installed SCIMAP Pro has no feature association")
    _by_script(hands, PER_IMAGE + "adata.obs['CRP'] = at.values * 3 + 1\nadata.obs['spot'] = np.arange(len(at)) * .5")
    named = tools.columns_for("labels", tools.column_roles(store.load(hands.world.id), notebooks.work_of(store.load(hands.world.id))))[0]
    kinds = next(c["categories"] for c in notebooks.work_of(store.load(hands.world.id))["columns"] if c["name"] == named)
    said = _done(hands("scimap_analyze", tool="composition", params={"source": named}, between={"by": "CRP"}, question="Does any type follow CRP?",
                       hypotheses=[{"text": f"{kinds[0]} is more common where CRP is high", "row": [str(kinds[0])], "expect": "more"}]))
    compared = said["comparison"]
    assert compared["status"] == "done" and "CRP" in compared["result"], compared
    assert "rank correlation" in said["asked"]["hypotheses"][0]["why"] and "with CRP" in said["asked"]["hypotheses"][0]["why"]
    alone = _done(hands("scimap_analyze", tool="compare", params={"by": "CRP", "what": "composition", "source": named}))
    assert alone["status"] == "done" and "CRP" in alone["result"]
    lost = hands("scimap_analyze", tool="composition", params={}, between={"by": "spot"})
    assert not lost["ok"] and "number of each cell" in lost["error"]["message"]


def test_groups_written_as_numbers_are_groups_only_when_images_share_them():
    import pandas as pd

    from plexora.plugins.scimap.server import working

    images = pd.Series([f"im{i // 10}" for i in range(60)], name="image")
    at = images.str[2:].astype(int)
    assert working._numbered_groups((at % 2).rename("arm"), images) == ["0", "1"]
    assert working._numbered_groups((at % 2).astype(float).rename("arm"), images) == ["0", "1"]
    assert working._numbered_groups((at * 7).rename("age"), images) is None
    assert working._numbered_groups(pd.Series(range(60), name="half") % 2, images) is None
    assert working._numbered_groups(at.clip(0, 3).rename("x") / 2, images) is None


def test_a_marker_is_compared_in_every_cell_type_by_one_test(hands):  # noqa: F811
    from plexora.plugins.scimap.server import acrosstypes, catalog

    if acrosstypes.FUNCTION not in catalog.offered():
        pytest.skip("the installed SCIMAP Pro has no differential expression")
    work = notebooks.work_of(store.load(hands.world.id))
    named = tools.columns_for("labels", tools.column_roles(store.load(hands.world.id), work))[0]
    kinds = [str(k) for k in next(c["categories"] for c in work["columns"] if c["name"] == named)][:2]
    marker = work["markers"][0]
    before = len(store.load(hands.world.id)["cells"])
    said = _done(hands("scimap_analyze", tool="expression", params={}, between={"by": "arm", "replicate": "patient"},
                       question="Does it change inside either type?",
                       hypotheses=[{"text": f"{marker} is higher on {k}", "row": [marker, k], "expect": "higher", "group": "responder"}
                                   for k in kinds]))
    compared = said["comparison"]
    assert compared["status"] == "done", compared
    assert "Cell type" in compared["table"]["columns"] and "logged" in compared["table"]["columns"][1]
    assert len(store.load(hands.world.id)["cells"]) == before + 2, "one step and one test, however many types"
    # Nobody named the reference, which sets the sign of every effect: the reply says which one code took.
    base = compared["table"]["columns"][1].rpartition(" against ")[2]
    assert said["reference"].startswith(f"Reference taken as {base} because none was given: every effect is "), said["reference"]
    assert all(h["why"].startswith(f"{marker} in {k}: ") for h, k in zip(said["asked"]["hypotheses"], kinds)), said["asked"]


def test_a_reference_that_was_given_wins_and_one_that_was_taken_is_said():
    from plexora.plugins.scimap.server import acrosstypes

    assert acrosstypes.reference(["control", "treated"], "treated") == ("treated", None)
    assert acrosstypes.reference(["Läsion", "Gesund"], "Läsion") == ("Läsion", None)
    assert acrosstypes.reference(["treated", "control"]) == (
        "control", "Reference taken as control because none was given: every effect is treated against control.")
    # No name reads as a baseline: the first, or the last, and it is said the same way.
    assert acrosstypes.reference(["Läsion", "Gesund"])[0] == "Läsion" and acrosstypes.reference(["Läsion", "Gesund"], last=True)[0] == "Gesund"
    assert all(acrosstypes.reference(["Läsion", "Gesund"], last=last)[1].startswith("Reference taken as ") for last in (False, True))


def test_a_judged_question_heads_the_comparison_with_what_was_written_down(hands):  # noqa: F811
    work = notebooks.work_of(store.load(hands.world.id))
    kind = str(next(c for c in work["columns"] if "type" in c["name"].lower())["categories"][0])
    asked = _done(hands("scimap_analyze", tool="composition", params={}, between={"by": "arm", "replicate": "patient"},
                        question=f"Is {kind} more common in responders?",
                        hypotheses=[{"text": f"{kind} is more common", "row": [kind], "expect": "more", "group": "responder"}]))
    head = "Asked, and written down before the run: "
    assert "how_to_read" in asked["asked"], asked["asked"]
    said = asked["comparison"]["result"]
    assert said.startswith(head) and f"Verdict: {asked['asked']['hypotheses'][0]['verdict']}." in said
    assert "a screen nobody asked about: " in said
    plain = _done(hands("scimap_analyze", tool="composition", params={}, between={"by": "arm", "replicate": "patient"}))
    assert "asked" not in plain and not plain["comparison"]["result"].startswith(head)


def test_a_functions_matrix_is_the_one_asked_for(hands):  # noqa: F811
    from plexora.plugins.scimap.server import catalog, functionstep

    if "sc.differentialExpression" not in catalog.offered():
        pytest.skip("the installed SCIMAP Pro has no differential expression")
    document = store.load(hands.world.id)
    work = {**notebooks.work_of(document), "layers": ["raw", "X", "log", "scaled"]}
    asked = {"function": "sc.differentialExpression", "arguments": {"groupBy": "arm", "reference": "responder"}}
    call = functionstep.plan(asked, work, document, None)["kwargs"]
    assert call["layer"] == "log" and call["aggregate"] == "mean", "intensities are averaged, never summed"
    asked["arguments"]["layer"] = "scaled"
    assert functionstep.plan(asked, work, document, None)["kwargs"]["layer"] == "scaled"


# -- what a request says in other words ---------------------------------------------------------


def test_signs_side_by_side_are_read_as_and():
    assert agentsteps._grouped("CD3+ CD8+") == agentsteps._grouped("CD3+ and CD8+")


def test_a_result_says_its_distances_are_between_centers(hands):  # noqa: F811
    made = _done(hands("scimap_analyze", tool="distance", params={}))
    work = notebooks.work_of(store.load(hands.world.id))
    if (work.get("spacing") or {}).get("median"):
        assert any("between cell centers" in n for n in made["notes"]), made["notes"]


def test_the_main_table_is_read_by_the_name_the_answer_gives_it(hands):  # noqa: F811
    step = _composition(hands)
    rows = _done(hands("scimap_read_notebook", cell_id=step, table="table", offset=1))["table"]
    assert rows is None or rows["from"] == 1
    assert _done(hands("scimap_read_notebook", cell_id=step, table="main"))["table"]["rows"]


def test_a_step_goes_by_its_number_or_another_word_for_it(hands):  # noqa: F811
    step = _composition(hands)
    number = [c["id"] for c in store.load(hands.world.id)["cells"]].index(step) + 1
    for said in ({"cell": step}, {"step": number}, {"cell_id": f"step {number}"}, {"cell_id": str(number)}):
        assert _done(hands("scimap_read_notebook", **said))["cell_id"] == step, said


def test_a_function_is_found_however_its_name_is_written():
    from plexora.plugins.scimap.server import catalog, functionstep

    key = next(k for k in ("tl.sampleSize", "tl.cellDensity") if k in catalog.offered())
    snake = "".join("_" + c.lower() if c.isupper() else c for c in key.split(".")[1])
    assert functionstep.named(key) == functionstep.named(f"cohort.{snake}") == functionstep.named(snake) == key
    assert functionstep.named("tl.nothingLikeIt") == "tl.nothingLikeIt"


def test_two_groups_of_samples_asked_with_target_and_reference_are_compared(hands):  # noqa: F811
    said = _done(hands("scimap_analyze", tool="expression",
                       params={"source": "arm", "target": "non-responder", "reference": "responder"}))
    assert said["comparison"]["status"] == "done", said["comparison"]


def test_a_saved_composition_has_every_type_in_every_image_with_the_sample_beside_it(hands):  # noqa: F811
    from plexora.plugins.scimap.server import everyimage

    step = _composition(hands)
    body = notebooks.summary(hands.world.id, step)
    columns, rows = everyimage.table(hands.world.id, body).values()
    assert columns[:2] == ["Image", "Cells"] and "arm" in columns and "patient" in columns
    assert len(rows) == len(body["images"])
    for row in rows:
        counts = row[2:2 + len(body["categories"])]
        assert row[1] == sum(counts) and len(row) == len(columns)
        assert row[columns.index("arm")], "each image says which group it is in"


def test_cells_are_mapped_on_the_tissue_without_a_linked_image(hands):  # noqa: F811
    for tool in ("composition", "expression"):
        said = _done(hands("scimap_analyze", tool=tool, params={}, views=["tissue"]))
        assert [p["view"] for p in said["plots"] if p.get("open")] == ["tissue"], said["plots"]


def test_a_marker_in_each_type_and_image_is_one_plot(hands):  # noqa: F811
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    said = _done(hands("scimap_analyze", tool="expression", params={"markers": [marker]}, views=["by_type"]))
    drawn = said["plot_numbers"][0]
    assert marker in drawn["title"] and len(drawn["table"]["columns"]) > 2
    assert drawn["table"]["of"] == len({r[0] for r in drawn["table"]["rows"]})


def test_one_type_after_another_is_one_step_with_a_plot_each(hands):  # noqa: F811
    work = notebooks.work_of(store.load(hands.world.id))
    named = tools.columns_for("labels", tools.column_roles(store.load(hands.world.id), work))[0]
    kinds = [str(k) for k in next(c["categories"] for c in work["columns"] if c["name"] == named)][:2]
    before = len(store.load(hands.world.id)["cells"])
    for kind in kinds:
        said = _done(hands("scimap_analyze", tool="expression", only={named: [kind]}, views=["by_image"], role="check"))
        assert kind in said["plot_numbers"][-1]["title"], said["plot_numbers"][-1]["title"]
    assert len(store.load(hands.world.id)["cells"]) == before + 1


def test_a_plots_setting_among_the_steps_goes_to_the_plot(hands):  # noqa: F811
    read = agentsteps.placed_right("expression", {"notebook_id": hands.world.id, "params": {"image_group": "arm"}, "views": ["by_image"]})
    assert read["params"] == {} and read["views"] == [{"view": "by_image", "settings": {"image_group": "arm"}}]
    kept = agentsteps.placed_right("expression", {"notebook_id": hands.world.id, "params": {"image_group": "arm"}, "views": ["heatmap"]})
    assert kept["params"] == {"image_group": "arm"}, "a plot without that setting says so"


def test_numbers_a_step_holds_are_not_typed_into_a_file(hands):  # noqa: F811
    from plexora.plugins.scimap.server import everyimage, handson
    from plexora.plugins.scimap.server.adapter import RunError

    step = _composition(hands)
    whole = everyimage.table(hands.world.id, notebooks.summary(hands.world.id, step))
    typed = [whole["columns"], *whole["rows"]]
    with pytest.raises(RunError, match="holds these numbers"):
        handson.save_file(hands.world.id, "table", rows=typed, typed=True)
    assert handson.save_file(hands.world.id, "table", rows=typed)["rows"], "a script may lay them out"
    read = _done(hands("scimap_read_notebook", cell_id=step, table=everyimage.NAME))["table"]
    assert read["columns"] == whole["columns"] and read["of"] == len(whole["rows"])
    one = str(whole["rows"][0][0])
    assert _done(hands("scimap_read_notebook", cell_id=step, find=[one]))["table"]["rows"] == [whole["rows"][0]]


def test_a_function_takes_its_distances_in_microns():
    from plexora.plugins.scimap.server import catalog, functionstep

    if "sp.spatialQcMetrics" not in catalog.offered():
        pytest.skip("this SCIMAP Pro has no spatial quality measures")
    assert functionstep.refusal("sp.spatialQcMetrics") is None
    edge = next((f for f in functionstep.fields("sp.spatialQcMetrics") if f["name"] == "edgeDistance"), None)
    if edge is None:
        pytest.skip("this SCIMAP Pro has no edge distance")
    assert functionstep._coerce(edge, "100 µm", 0.5) == 200 and functionstep._coerce(edge, 100, 0.5) == 100
    with pytest.raises(ValueError, match="pixel size"):
        functionstep._coerce(edge, "100 µm", None)


_HALVES = ("x = cells['x']; image = cells['image']\n"
           "mid = (x.groupby(image, observed=True).transform('min') + x.groupby(image, observed=True).transform('max')) / 2\n"
           "adata.obs['tissue_half'] = np.where(x < mid, 'Left', 'Right')")


def test_two_parts_of_each_image_are_compared_inside_the_image(hands):  # noqa: F811
    from plexora.plugins.scimap.server import install, questions

    if not install.has_param("sp.roiEnrichment", "reference"):
        pytest.skip("this SCIMAP Pro compares a place with the whole image only")
    _by_script(hands, _HALVES)
    kind = str(notebooks.summary(hands.world.id, _composition(hands))["categories"][0])
    said = _done(hands("scimap_analyze", tool="compare", params={}, between={"by": "tissue_half"}, question="Do the halves differ?",
                       hypotheses=[{"text": "It is more common on the left.", "row": [kind], "expect": "more", "group": "Left"},
                                   {"text": "It is more common on the right.", "row": [kind], "expect": "more", "group": "Right"}]))
    assert said["status"] == "done" and said["tool"] == "composition" and "comparison" not in said, said
    assert "p" in said["table"]["columns"] and "Times Right" in said["table"]["columns"], said["table"]
    assert said["reference"] == "Reference taken as Right because none was given: every effect is Left against Right.", said.get("reference")
    given = agentsteps._parts_compared(hands.world.id, "compare", {"against": "Left"}, {"by": "tissue_half"})  # noqa: SLF001
    assert given[1]["against"] == "Left" and given[3] is None, "the one the call names wins, and nothing is said of it"
    assert agentsteps._parts_compared(hands.world.id, "compare", {}, {"by": "tissue_half", "reference": "Left"})[1]["against"] == "Left"  # noqa: SLF001
    held = {h["text"]: h for q in questions.ledger(hands.world.id)["questions"] for h in q["hypotheses"]}
    assert {h["status"] for h in held.values()} <= {"supported", "against", "unsettled", "too_few"}, held
    assert not {"failed", "untested"} & {h["status"] for h in held.values()}
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    said = _done(hands("scimap_analyze", tool="expression", params={"markers": [marker]}, between={"by": "tissue_half"}))
    assert "Left" in said["result"] and "comparison" not in said, said
    said = hands("scimap_analyze", tool="distance", params={}, between={"by": "tissue_half"})
    assert not said["ok"] and "part of each image" in said["error"]["message"]


def test_a_stain_that_failed_in_one_image_counts_no_cell_there(hands):  # noqa: F811
    from plexora.plugins.scimap.server import autogates

    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    image = [i["name"] for i in regions.images_of(store.load(hands.world.id), notebooks.work_of(store.load(hands.world.id)))][0]
    autogates.gate(hands.world.id, [marker], autogates.VALUES)
    said = _done(hands("scimap_edit_data", gates=[{"marker": marker, "failed": True, "image": image}]))["gates"]
    assert said["failed_stain"][marker]["images"] == [image]
    assert [c["positive"].split(" to ")[1] for c in said["changed"]] == ["0.0%"], said["changed"]
    assert not hands("scimap_edit_data", gates=[{"marker": marker, "failed": True, "value": 3}])["ok"]


def test_a_group_is_renamed_by_its_name(hands):  # noqa: F811
    _done(hands("scimap_edit_data", samples=[{"column": "arm", "values": {"responder": "non-responder", "non-responder": "R"}}]))
    listed = _done(hands("scimap_read_notebook", table="samples"))["table"]
    at = listed["columns"].index("arm")
    assert {r[at] for r in listed["rows"]} == {"non-responder", "R"}, "two groups may swap names"


def test_patients_of_two_groups_are_held_against_each_other(hands):  # noqa: F811
    from plexora.plugins.scimap.server import alike, functionstep, registry

    if alike.FUNCTION not in functionstep.offered():
        pytest.skip("this SCIMAP Pro has no cohort design")
    assert registry.search("do age or site differ between the two groups")[0].get("function") == alike.FUNCTION
    images = [r[0] for r in _done(hands("scimap_read_notebook", table="samples"))["table"]["rows"]]
    _done(hands("scimap_edit_data", samples=[
        {"column": "Age", "values": {i: 41 + 3 * k for k, i in enumerate(images)}},
        {"column": "site", "values": {i: "colon" if k % 3 else "rectum" for k, i in enumerate(images)}}]))
    said = _done(hands("scimap_analyze", tool="function", params={"function": alike.FUNCTION, "arguments": {"groupBy": "arm"}}))
    rows = {r[0]: r for r in said["table"]["rows"]}
    assert "colon" in rows["site"][1] and "patient" not in rows, rows
    assert "Age" not in rows or rows["Age"][1].startswith("median"), "a SCIMAP Pro before this read an age as names"


# -- what the calls read from other words, and genes -------------------------------------------


def test_a_setting_given_the_name_of_a_cell_type_takes_the_column_that_holds_it():
    kinds = {"cell_type": ["T cell", "Tumor"], "region": ["Core", "Edge"]}
    assert agentsteps._columns_of("composition", {"source": "T cell"}, kinds)["source"] == "cell_type"
    assert agentsteps._columns_of("composition", {"source": "region"}, kinds)["source"] == "region"
    assert agentsteps._columns_of("composition", {"source": "nowhere"}, kinds)["source"] == "nowhere", "refused, never guessed"


def test_the_workings_beside_an_answer_are_known_and_a_studys_own_column_is_not():
    ends = [f"kind{e}" for e in sorted(agentsteps._BESIDE_ANSWER)[:2]]
    assert agentsteps._workings_of(["kind", *ends, "arm"]) == set(ends)
    assert agentsteps._workings_of(["arm", f"arm{sorted(agentsteps._BESIDE_ANSWER)[0]}"]) == set()


def test_a_gene_is_positive_where_a_cell_holds_a_count_and_is_never_gated(tmp_path, monkeypatch):
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import autogates, gates, pystep, pyworker

    index = [str(i) for i in range(4)]
    path = tmp_path / "genes.h5ad"
    ad.AnnData(np.array([[0, 1], [2, 0], [1, 3], [0, 0]], dtype="float32"), obs=pd.DataFrame(index=index),
               var=pd.DataFrame(index=["IL1B", "CXCL8"])).write_h5ad(path)
    monkeypatch.setattr(tools, "_rna", lambda work: True)
    monkeypatch.setattr(tools, "counts_layer", lambda work: None)
    held, said = pystep._gates({"markers": ["IL1B", "CXCL8"], "code": ""}, {"images": ["A", "B"]}, {})
    positive = pyworker.gated(path, held, pd.Series(["A", "A", "B", "B"], index=index), index)
    assert list(positive("IL1B")) == [False, True, True, False] and list(positive("IL1B") & positive("CXCL8")) == [False, False, True, False]
    assert said == []
    monkeypatch.setattr(gates, "sources", lambda document, work: {"gated": ["A"]})
    monkeypatch.setattr(gates, "ungated", lambda source_of, markers: {m: ["A"] for m in markers})
    with pytest.raises(agentsteps.RunError, match="counts genes"):
        autogates._open({}, {}, ["IL1B"], False)


# -- a page to hand to somebody ----------------------------------------------------------------


def test_a_page_is_the_words_with_the_plots_and_tables_in_them(hands):  # noqa: F811
    cell = _composition(hands)
    view = next(p["view"] for p in _done(hands("scimap_read_notebook", cell_id=cell))["plots"] if p.get("open"))
    text = (f"# What we found\n\nMore **T cells** & fewer <others>, ≥ 2 µm.\n\n- one\n- two\n\n![Shares]({cell}/{view})\n![Again]({cell})\n\n"
            f"![The numbers]({cell}/table)\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    said = _done(hands("scimap_save_file", what="page", text=text, settings={"pages": 1}))
    assert said["pages"] == 1 and said["figures"] == 2 and "note" not in said, said
    got = hands.world.get(f"/files/{said['file']}")
    assert got.status_code == 200 and got.data[:5] == b"%PDF-"
    long = _done(hands("scimap_save_file", what="page", text="# Long\n\n" + "A line of words that goes on. " * 900, settings={"pages": 1}))
    assert long["pages"] > 1 and "shorten" in long["note"]
    wrong = hands("scimap_save_file", what="page", text=f"![x]({cell}/nope)")
    assert not wrong["ok"] and view in wrong["error"]["message"]
    assert not hands("scimap_save_file", what="page")["ok"]


def test_a_pages_markdown_is_read_in_its_parts():
    from plexora.plugins.scimap.server import writeup

    kinds = [k for k, _v in writeup._blocks("# T\nwords\nmore\n1. a\n2. b\n![x](c_1/bar)\n![y](c_2/bar)\n---\n| a |\n|--|\n| 1 |")]
    assert kinds == ["heading", "words", "list", "plots", "table"]
    assert writeup._styled("**p** < 0.05 & *n* = 5") == "<b>p</b> &lt; 0.05 &amp; <i>n</i> = 5"


# -- cells named in words ----------------------------------------------------------------------


def test_cells_positive_or_near_are_a_group_wherever_a_column_is_taken(hands):  # noqa: F811
    from plexora.plugins.scimap.server import autogates, cellsets, install, phenostep

    marker, other = notebooks.work_of(store.load(hands.world.id))["markers"][:2]
    said = hands("scimap_analyze", tool="composition", params={"source": f"{marker}+"})
    if not said["ok"]:    # no gates in this data yet: said, with what to do
        assert "scimap_gate" in said["error"]["message"], said
        autogates.gate(hands.world.id, [marker, other], autogates.VALUES)
        said = hands("scimap_analyze", tool="composition", params={"source": f"{marker}+"})
    elif not hands("scimap_analyze", tool="composition", params={"source": f"{other}+"})["ok"]:
        autogates.gate(hands.world.id, [other], autogates.VALUES)
    said = _done(said)
    assert said["cells_named"][0]["column"] == f"{marker} status"
    assert {r[0] for r in said["table"]["rows"]} <= {f"{marker}+", f"{marker}-"}, said["table"]
    both = _done(hands("scimap_analyze", tool="composition", params={"source": f"{marker}+{other}+"}))
    assert any(r[0].endswith("-") and " " in r[0] for r in both["table"]["rows"]), both["table"]
    only = _done(hands("scimap_analyze", tool="composition", params={}, only={f"{marker} positive": True}))
    assert "cells_named" not in only and f"{marker}+" in only["only"], "the column is made once"
    if install.has_param("sp.roiEnrichment", "reference"):
        kind = str(notebooks.summary(hands.world.id, _composition(hands))["categories"][0])
        near = _done(hands("scimap_analyze", tool="composition", params={"source": f"{marker}+"},
                           between={"by": f"within 3 px of {kind}"}))
        assert near["cells_named"][0]["column"].startswith("Within 3 px of") and "comparison" not in near, near
    names = phenostep.Names(notebooks.work_of(store.load(hands.world.id)))
    assert cellsets.signed("arm", names) == [] and cellsets.signed(f"{marker}+ or {other}+", names) == []


def test_groups_of_patients_are_taken_from_a_result_and_not_typed(hands):  # noqa: F811
    step = _composition(hands)
    columns = _done(hands("scimap_read_notebook", cell_id=step, table="each image"))["table"]["columns"]
    number = next(c for c in columns if c.endswith("% of cells"))
    said = _done(hands("scimap_edit_data", samples=[
        {"column": "level", "from_step": {"cell_id": step, "number": number, "split": "median"}},
        {"column": "amount", "from_step": {"cell_id": step, "number": number}}]))["samples"]
    assert set(said["samples"]["level"]) == {"high", "low"} and "tl.cohortDesign" in said["next"], said
    thirds = _done(hands("scimap_edit_data", samples=[
        {"column": "third", "from_step": {"number": "amount", "split": 3}}]))["samples"]    # a number the samples have now
    assert set(thirds["samples"]["third"]) == {"low", "medium", "high"}, thirds
    wrong = hands("scimap_edit_data", samples=[{"column": "level", "from_step": {"cell_id": step, "number": "nothing"}}])
    assert not wrong["ok"] and number in wrong["error"]["message"]


def test_a_name_and_a_list_of_one_are_the_same(hands):  # noqa: F811
    step = _composition(hands)
    usual = _done(hands("scimap_read_notebook", cell_id=step))
    assert _done(hands("scimap_read_notebook", cell_id=step, table=True))["result"] == usual["result"]
    listed = _done(hands("scimap_read_notebook", cell_id=step, table=["each image"], rows=5))
    assert listed["table"]["columns"] == _done(hands("scimap_read_notebook", cell_id=step, table="each image"))["table"]["columns"]
    image = notebooks.work_of(store.load(hands.world.id))["images"][0]
    assert _done(hands("scimap_read_notebook", cell_id=step, find=image))["table"]["rows"]


def test_a_number_is_cut_into_groups():
    from plexora.plugins.scimap.server import handson

    each = {f"P{n}": float(n) for n in range(12)}
    thirds = list(handson._cut(each, 3, "x").values())
    assert [thirds.count(g) for g in ("low", "medium", "high")] == [4, 4, 4]
    assert handson._cut({"a": 0, "b": 1, "c": 1, "d": 1}, "median", "x") == {"a": "low", "b": "high", "c": "high", "d": "high"}
    assert handson._cut({"a": 49, "b": 50, "c": 71}, [50, 70], "age") == {"a": "below 50", "b": "50 to 70", "c": "70 and above"}
    assert set(handson._cut(each, 4, "x").values()) == {"1 of 4 (lowest)", "2 of 4", "3 of 4", "4 of 4 (highest)"}
    for split in (3, "median", [5]):
        with pytest.raises(agentsteps.RunError):
            handson._cut({"a": 1, "b": 1, "c": 1}, split, "x")


def test_a_gate_is_read_on_the_scale_the_file_says_it_was_written_on(tmp_path):
    """Gates that came with the data on log1p were held against raw intensities: every cell was positive (2026-12-30)."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import outlinestep

    raw = pd.DataFrame({"CD3": [100.0, 900.0, 400.0]}, index=list("abc"))
    a = ad.AnnData(np.log1p(raw.to_numpy(dtype="float32")), obs=pd.DataFrame({"imageid": ["A"] * 3}, index=list("abc")),
                   var=pd.DataFrame(index=["CD3"]))
    a.raw = ad.AnnData(raw.to_numpy(dtype="float32"), obs=a.obs, var=a.var)
    a.uns["gates"] = pd.DataFrame({"A": [6.2]}, index=pd.Index(["CD3"], name="markers"))
    for space, matrix, holds in (("log1p", "raw", "raw"), ("log1p(X)", "X", None)):
        a.uns["gates_provenance"] = pd.DataFrame({"marker": ["CD3"], "image_id": ["A"], "space": [space], "matrix": [matrix]}, index=["A:CD3"])
        path = tmp_path / f"{len(space)}.h5ad"
        a.write_h5ad(path)
        found = outlinestep.gated({"path": path, "images": ["A"], "raw": True, "markers": ["CD3"]}, {"cells": []}, "CD3")
        assert found["layer"] == holds and found["threshold"]["A"] == pytest.approx(np.expm1(6.2)), found


def test_a_spatial_step_on_some_cells_keeps_their_neighbors(hands):  # noqa: F811
    """Distances and hotspots asked for "only the T cells" ran with no other cell to be near to, and said that nothing
    differs from chance (2026-12-30)."""
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    column = next(iter(agentsteps.labelled(hands.world.id)))
    before = store.load(hands.world.id).get("data_current")
    said = _done(hands("scimap_analyze", tool="distance", only={column: [kinds[0]]}))
    cells = store.load(hands.world.id)["cells"]
    assert not any(c["tool"] == "subset" for c in cells) and "only" not in said, "no cell is taken away"
    pairs = [r[0] for r in said["table"]["rows"]]
    assert pairs[0].startswith(kinds[0]) or kinds[0] in pairs[0], said["table"]
    assert any(k in p for p in pairs for k in kinds[1:]), "the other types are there"
    near = _done(hands("scimap_analyze", tool="distance", only={column: [kinds[0]], f"within 30 px of {kinds[1]}": True}))
    named = next(c for c in near["cells_named"] if "name of their own" in c["rule"])
    assert f"{kinds[0]} within 30 px of {kinds[1]}" in str(near["table"]["rows"]) + str(named), near
    # Started on a subset of that type: the step still runs on every cell, and new steps start where they did.
    _done(hands("scimap_analyze", tool="subset", only={column: [kinds[0]]}))
    on = store.load(hands.world.id)["data_current"]
    assert on != before
    again = _done(hands("scimap_analyze", tool="distance"))
    assert "on" not in again and store.load(hands.world.id)["data_current"] == on
    agentsteps._start_on(hands.world.id, before or notebooks.MAIN)


def test_two_measures_of_each_sample_are_held_together_in_one_call(hands, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import bynumber, cellsets, install, registry

    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    for asked, column in ((f"share of {kinds[0]}", f"{kinds[0]}, % of all cells"),
                          (f"{kinds[0]} share", f"{kinds[0]}, % of all cells"),
                          (f"share of {kinds[0]} in {kinds[1]}, {kinds[0]}", None)):
        document = store.load(hands.world.id)
        work = notebooks.work_of(document)
        from plexora.plugins.scimap.server import phenostep
        found = cellsets._amount(hands.world.id, document, work, phenostep.Names(work), asked, None)
        assert found["number"] and (column is None or found["column"] == column), found
    assert cellsets._amount(hands.world.id, document, work, phenostep.Names(work), "arm", None) is None
    if install.has_function(bynumber.FUNCTION):
        monkeypatch.setattr(bynumber, "AN_AMOUNT", 2)    # few images here
        said = _done(hands("scimap_analyze", tool="composition", between={"by": f"share of {kinds[0]}"}))
        assert said["cells_named"][0]["column"] == f"{kinds[0]}, % of all cells", said
    refused = hands("scimap_analyze", tool="composition", between={"by": "share of zebra"})
    assert not refused["ok"] and kinds[0] in refused["error"]["message"], refused


def test_the_whole_panel_in_one_word():
    from plexora.plugins.scimap.server import naming

    assert naming.markers_of(["all"], ["CD3", "CD8"]) == ["CD3", "CD8"]


def test_a_type_split_by_a_marker_is_compared_in_one_call(hands):  # noqa: F811
    from plexora.plugins.scimap.server import autogates, cellsets, phenostep

    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    if not hands("scimap_analyze", tool="composition", params={"source": f"{marker}+"})["ok"]:
        autogates.gate(hands.world.id, [marker], autogates.VALUES)
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    document = store.load(hands.world.id)
    work = notebooks.work_of(document)
    found, named = cellsets._types_by_signs(hands.world.id, document, work, "distance", phenostep.Names(work), None,
                                            [f"{marker}+ {kinds[0]}", f"{marker}- {kinds[0]}", kinds[1]])
    assert named == {f"{marker}+ {kinds[0]}": f"{marker}+ {kinds[0]}", f"{marker}- {kinds[0]}": f"{marker}- {kinds[0]}"}
    said = _done(hands("scimap_analyze", tool="distance", question="Which sit closer?", hypotheses=[
        {"text": "The positive ones sit closer.", "row": [f"{marker}+ {kinds[0]}", kinds[1]], "expect": "closer_together",
         "than": [f"{marker}- {kinds[0]}", kinds[1]]}]))
    assert said["cells_named"][0]["column"] == found["column"].replace("/", " "), said["cells_named"]
    assert kinds[1] in str(said["table"]["rows"]), "the other types keep their names"


def test_the_edge_of_a_region_in_words(hands):  # noqa: F811
    from plexora.plugins.scimap.server import install

    if not install.has_function("sp.spatialRegions"):
        pytest.skip("this SCIMAP Pro outlines no regions")
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    _done(hands("scimap_analyze", tool="outline", params={"celltype": [kinds[0]], "label": "nest", "min_cells": 5}))
    if not any(c["name"] == "nest" for c in notebooks.work_of(store.load(hands.world.id))["columns"]):
        pytest.skip("no region in this data")
    said = hands("scimap_analyze", tool="composition", params={"source": "within 5 px of the edge of nest"})
    if said["ok"]:
        assert {r[0].split(",")[0] for r in _done(said)["table"]["rows"]} <= {"Inside nest", "Outside nest"}, said
    no = hands("scimap_analyze", tool="composition", params={"source": f"within 5 px of the edge of {kinds[0]}"})
    assert not no["ok"] and "outline" in no["error"]["message"], no


def test_an_outline_that_drew_nothing_hides_no_region():
    """"inside Nest" read as the column "nest" of an outline with no region in it: a subset of nothing (2026-12-30)."""
    from plexora.plugins.scimap.server import cellsets

    empty, drawn = {"name": "nest", "categories": ["Outside"]}, {"name": "nests", "categories": ["Nest", "Outside"]}
    for columns in ([empty, drawn], [drawn, empty]):
        read = cellsets._in_or_out({"columns": columns}, "inside Nest", None)  # noqa: SLF001
        assert (read["column"], read["yes"]) == ("nests", "Nest")
    with pytest.raises(agentsteps.RunError, match="No nest was drawn"):
        cellsets._in_or_out({"columns": [empty]}, "inside nest", None)  # noqa: SLF001


def test_settings_beside_params_are_among_them(hands):  # noqa: F811
    said = _done(hands("scimap_analyze", tool="python", packages=[], params={"code": "print(1)"}))
    assert said["status"] == "done"


def test_density_of_some_cells_is_over_the_tissue_they_came_from(tmp_path, monkeypatch):
    """PD-1+ T cells kept alone read 530 to 1,870 per mm², over the squares they sat in, where the tissue has 370."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import install, notebooks as books, results, tissuearea

    if not install.supports("cell_density"):
        pytest.skip("this SCIMAP Pro measures no density")
    side = np.arange(5, 1000, 10.0)
    xs, ys = (v.ravel() for v in np.meshgrid(side, side))
    kinds = np.where(np.arange(len(xs)) % 100 == 0, "T", "B")
    obs = pd.DataFrame({"imageid": "A", "kind": pd.Categorical(kinds), "area": np.where(xs < 500, "Tumor", "Outside"),
                        "X_centroid": xs, "Y_centroid": ys}, index=[f"c{i}" for i in range(len(xs))])
    whole = ad.AnnData(np.zeros((len(obs), 1), dtype="float32"), obs=obs)
    paths = {"main": tmp_path / "all.h5ad", "t": tmp_path / "t.h5ad", "in": tmp_path / "in.h5ad"}
    whole.write_h5ad(paths["main"])
    whole[obs["kind"] == "T"].copy().write_h5ad(paths["t"])
    whole[(obs["kind"] == "T") & (obs["area"] == "Tumor")].copy().write_h5ad(paths["in"])
    held = {"main": {"path": paths["main"]}, "t": {"path": paths["t"], "source": "main", "where": {"kind": ["T"]}},
            "in": {"path": paths["in"], "source": "main", "where": {"kind": ["T"], "area": ["Tumor"]}}}
    monkeypatch.setattr(books, "data_object", lambda _document, name: held.get(name))
    monkeypatch.setattr("plexora.plugins.scimap.server.tools.column_roles", lambda *_a: {"kind": "labels", "area": "regions"})
    work = {"image_column": "imageid", "columns": [{"name": "kind", "kind": "category"}, {"name": "area", "kind": "category"}]}
    for data, area in (("t", 1.0), ("in", 0.5)):
        around = tissuearea.around({}, {**work, "data_id": data})
        got = results.cell_density(str(paths[data]), "kind", work, {"microns": 1.0, "bin": 50.0, "tissue": around})
        assert got["area_mm2"] == [pytest.approx(area)], (data, got)
        assert got["per_mm2"][0][got["kinds"].index("T")] == pytest.approx(100 / area, abs=2), (data, got)    # 100 T cells, all in one half
    assert tissuearea.around({}, {**work, "data_id": "main"}) is None
    held["t"]["where"] = {"area": ["Tumor"]}
    assert tissuearea.around({}, {**work, "data_id": "t"}) is None, "a place is a tissue of its own"


def _gate_first(hands, *markers):
    from plexora.plugins.scimap.server import autogates

    for marker in markers:
        if not hands("scimap_analyze", tool="composition", params={"source": f"{marker}+"})["ok"]:
            autogates.gate(hands.world.id, [marker], autogates.VALUES)


def test_how_many_of_one_type_there_are_is_a_share_of_all_cells(hands):  # noqa: F811
    """"Composition of the T cells" alone was 100% T cell in every image (2026-12-30)."""
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    column = next(iter(agentsteps.labelled(hands.world.id)))
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    _gate_first(hands, marker)
    said = _done(hands("scimap_analyze", tool="composition", only={column: [kinds[0]]}))
    assert said["table"]["rows"][0][0] == kinds[0] and len(said["table"]["rows"]) > 1, said["table"]
    signed = _done(hands("scimap_analyze", tool="composition", only={column: [kinds[0]], f"{marker}+": True}))
    assert signed["table"]["rows"][0][0] == f"{marker}+ {kinds[0]}", signed["table"]
    near = _done(hands("scimap_analyze", tool="composition", only={column: [kinds[0]], f"within 30 px of {kinds[1]}": True}))
    assert "Within 30 px" in near["only"] and near["table"]["rows"][0][0] == kinds[0], near


def test_a_sign_is_read_wherever_it_stands(hands):  # noqa: F811
    from plexora.plugins.scimap.server import cellsets, phenostep

    names = phenostep.Names({"markers": ["PD-1", "CD8a", "CD4"]})
    for said, signs, rest in (("PD-1+ T cells", [("PD-1", "+")], "T"), ("CD8 T cell PD-1+", [("PD-1", "+")], "CD8 T cell"),
                              ("CD8 PD-1- T cell", [("PD-1", "-")], "CD8 T"), ("T cell", [], "T cell")):
        found = cellsets._apart(said, names)
        assert found[0] == signs and found[1].startswith(rest), (said, found)


def test_a_share_near_something_is_a_number_of_each_sample(hands):  # noqa: F811
    from plexora.plugins.scimap.server import cellsets, phenostep

    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    document = store.load(hands.world.id)
    work, asked = notebooks.work_of(document), []

    def near(words):
        asked.append(words)
        return {"column": "Near", "yes": f"Within 30 px of {kinds[1]}", "no": "Farther"}
    for phrase in (f"share of {kinds[0]} within 30 px of {kinds[1]}", f"share of within 30 px of {kinds[1]} in {kinds[0]}"):
        found = cellsets._amount(hands.world.id, document, work, phenostep.Names(work), phrase, None, near)
        assert found["column"] == f"within 30 px of {kinds[1]}, % of {kinds[0]}", found
        assert asked.pop() == f"within 30 px of {kinds[1]}"


def test_two_parts_of_every_image_need_no_groups_named(hands):  # noqa: F811
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    phrase = f"within 30 px of {kinds[1]}"
    for params in ({"source": phrase, "target": "True", "reference": "False"}, {"source": phrase}):
        said = hands("scimap_analyze", tool="expression", params={**params, "markers": [marker], "by_type": False})
        ran = store.load(hands.world.id)["cells"][-1]["params"]
        assert said["ok"] and str(ran.get("target")).startswith("Within 30 px") or len(notebooks.work_of(store.load(hands.world.id))["images"]) < 3, (said, ran)


def test_cells_set_apart_before_a_column_was_made_are_set_apart_again(hands):  # noqa: F811
    """The subset of an earlier step has no column that was made after it (2026-12-30: "the data has no column")."""
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    column = next(iter(agentsteps.labelled(hands.world.id)))
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    _done(hands("scimap_analyze", tool="expression", only={column: [kinds[0]]}, params={"markers": [marker]}))
    _by_script(hands, "adata.obs['late'] = np.where(cells['x'] > cells['x'].median(), 'right', 'left')")
    said = _done(hands("scimap_analyze", tool="composition", only={column: [kinds[0]]}, params={"source": "late"}))
    assert {r[0] for r in said["table"]["rows"]} == {"left", "right"}, said["table"]


def test_two_kinds_of_cells_of_one_image_are_no_groups_of_samples(hands):  # noqa: F811
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    near = f"within 30 px of {kinds[1]}"
    asked = {"tool": "function", "params": {"function": "sc.differentialExpression", "arguments": {
        "groupBy": near, "target": "a", "reference": "b", "cellType": kinds[0]}}}
    said = agentsteps.inside_images(hands.world.id, asked)
    assert said["tool"] == "expression" and said["params"]["source"] == near and kinds[0] in str(said["only"]), said
    arm = {"tool": "function", "params": {"function": "sc.differentialExpression", "arguments": {"groupBy": "arm"}}}
    assert agentsteps.inside_images(hands.world.id, arm) is arm


def test_a_plot_reads_a_sign_from_its_gate(hands):  # noqa: F811
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    _gate_first(hands, marker)
    said = _done(hands("scimap_analyze", tool="custom_plot", params={"title": "Share", "code": (
        f"share = cells.groupby('image', observed=True)['{marker}+'].mean() * 100\nfig, ax = plt.subplots()\nax.bar(share.index, share)\n"
        "ax.set_ylabel('nothing+')\nnumbers = share.rename('share').reset_index()")}))
    share = _done(hands("scimap_analyze", tool="composition", params={"source": f"{marker}+"}))
    whole = _done(hands("scimap_read_notebook", cell_id=share["cell_id"], table="each image"))["table"]
    at = whole["columns"].index(f"{marker}+, % of cells")
    assert {r[0]: round(r[1], 1) for r in said["table"]["rows"]} == {r[0]: round(r[at], 1) for r in whole["rows"]}


def test_the_plots_of_a_function_step_are_changed_without_naming_it_again(hands):  # noqa: F811
    markers = notebooks.work_of(store.load(hands.world.id))["markers"][:3]
    made = hands("scimap_analyze", tool="function", params={"function": "sc.markerScore", "arguments": {"features": markers}})
    if not made["ok"] or made["result"]["status"] != "done":
        pytest.skip("this data takes no marker score")
    again = _done(hands("scimap_analyze", cell_id=made["result"]["cell_id"], views=["table"]))
    assert again.get("reused"), again
    if "each cell type" in (made["result"].get("other_tables") or ()):
        assert "highest in" in made["result"]["result"]


def test_what_passes_is_told_first_and_a_table_is_asked_for_in_other_words(hands):  # noqa: F811
    body = {"table": {"columns": [{"label": "Gene"}, {"label": "Adjusted p"}], "rows": [["A", 0.6], ["B", 0.01], ["C", None]]}}
    assert [r[0] for r in agentsteps.table(body)["rows"]] == ["B", "A", "C"]
    step = _composition(hands)
    asked = _done(hands("scimap_read_notebook", cell_id=step, table={"name": "each image", "rows": 1}))
    assert len(asked["table"]["rows"]) == 1
    assert _done(hands("scimap_analyze", tool="composition", only=""))["status"] == "done"


def test_a_second_plot_is_not_the_first_one(hands):  # noqa: F811
    """Every custom plot after the first gave the first one back, whatever its code drew (2026-12-30)."""
    code = "fig, ax = plt.subplots()\nax.plot([1, 2], [3, {}])"
    first, other, again = (_done(hands("scimap_analyze", tool="custom_plot", params={"code": code.format(n)})) for n in (4, 5, 5))
    assert first["cell_id"] != other["cell_id"] and not other.get("reused")
    assert again["reused"] and again["cell_id"] == other["cell_id"]
    nothing = hands("scimap_analyze", tool="custom_plot", params={"code": "n = len(cells)"})
    assert "nothing was drawn" in str(nothing), nothing


def test_a_broad_cell_type_is_every_type_it_covers():
    from plexora.plugins.scimap.server import naming

    if not naming.cell_type("T cell"):
        pytest.skip("this SCIMAP Pro reads no cell type names")
    held = ["B cell", "CD4 T cell", "CD8 T cell", "Macrophage", "Neutrophil", "Treg", "Tumor", "Unknown"]
    assert naming.broader("T cells", held) == ["CD4 T cell", "CD8 T cell", "Treg"]
    assert naming.broader("lymphocytes", held) == ["B cell", "CD4 T cell", "CD8 T cell", "Treg"]
    assert naming.broader("myeloid cells", held) == ["Macrophage", "Neutrophil"]
    for own in ("Treg", "tumor", "PD-1", "exhausted T cells", "Unknown", "fibroblast", "PD-1+ T cell", "CD69 high T cells"):
        assert naming.broader(own, held) == [], own


@pytest.fixture
def finer(hands):  # noqa: F811
    """The notebook's cells: CD8 T cell, CD4 T cell and others, and no T cell."""
    from plexora.plugins.scimap.server import naming

    if not naming.cell_type("T cell"):
        pytest.skip("this SCIMAP Pro reads no cell type names")
    _composition(hands)
    column = next(c for c, kinds in agentsteps.labelled(hands.world.id).items() if "CD8 T cell" in kinds and "CD4 T cell" in kinds)
    return hands, column


def test_t_cells_of_finer_types_are_one_type_of_the_step(finer):
    hands, column = finer  # noqa: F811
    said = _done(hands("scimap_analyze", tool="distance", params={"source": column}, only={column: ["T cells", "Macrophage"]}))
    ran = store.load(hands.world.id)["cells"][-1]["params"]
    assert ran["source"] == f"{column}, T cell as one" and "T cell: CD" in said["cells_named"][0]["rule"]
    alone = _done(hands("scimap_analyze", tool="expression", only={column: ["T cell"]}))
    assert "CD4 T cell" in alone["only"] and "CD8 T cell" in alone["only"], alone
    zone = hands("scimap_analyze", tool="proximity", params={"source": column}, question="Do they meet?",
                 hypotheses=[{"text": "they meet", "row": ["T cell", "Macrophage"], "expect": "more"}])
    assert zone["ok"] and store.load(hands.world.id)["cells"][-1]["params"]["types"] == ["T cell", "Macrophage"], zone
    both = hands("scimap_analyze", tool="distance", params={"source": column}, only={column: ["T cell", "CD8 T cell", "Macrophage"]})
    assert "two calls" in str(both), both


def test_a_plot_of_a_split_type_splits_the_step(finer):
    """"Within distance" of the CD8+ tumor cells: the finished step had no such cells, and said nothing (2026-12-30)."""
    hands, column = finer  # noqa: F811
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    _gate_first(hands, marker)
    step = _done(hands("scimap_analyze", tool="distance", params={"source": column}))["cell_id"]
    said = _done(hands("scimap_analyze", cell_id=step, views=[{"view": "nearby", "settings": {"pair_from": f"{marker}+ Macrophage", "pair_to": "B cell"}}]))
    assert said["cell_id"] == step and said["table"]["rows"][0][0].split(" to the")[0] in (f"{marker}+ Macrophage", "B cell"), said["table"]
    assert _done(hands("scimap_analyze", cell_id=step, views=["matrix"]))["reused"]


def test_a_ratio_is_a_number_of_each_sample(finer):
    from plexora.plugins.scimap.server import cellsets, phenostep

    hands, _column = finer  # noqa: F811
    document = store.load(hands.world.id)
    work = notebooks.work_of(document)
    for phrase in ("ratio of B cell to Macrophage", "B cell to Macrophage ratio", "the B cell/Macrophage ratio per patient"):
        assert cellsets._amount(hands.world.id, document, work, phenostep.Names(work), phrase, None)["column"] == "B cell for each Macrophage", phrase


def test_the_groups_a_question_names(monkeypatch):
    from plexora.plugins.scimap.server import cellsets, tools

    rows = {f"i{n}": {"arm": a, "Diagnosis": d, "patient": f"P{n}"} for n, (a, d) in enumerate(
        [("responder", "Crohn's disease"), ("non-responder", "Ulcerative colitis"), ("responder", "Healthy"), ("non-responder", "Crohn's disease")])}
    monkeypatch.setattr(tools, "_sample_rows", lambda _document: rows)
    for question, column in (("Do shares differ between responders and non-responders?", "arm"), ("More in Crohn's than in colitis?", "Diagnosis"),
                             ("Does it differ between the arms?", "arm"), ("Which patient has most?", None), (None, None)):
        assert cellsets._groups_asked({}, question) == column, question


def test_the_groups_of_a_comparison_by_another_name(monkeypatch):
    monkeypatch.setattr(agentsteps, "_sample_column", lambda _nb, name: name == "arm")
    monkeypatch.setattr(agentsteps, "labelled", lambda _nb: {})
    monkeypatch.setattr(agentsteps, "_made_columns", lambda _nb: [])
    for word in ("group", "groups", "group_by"):
        assert agentsteps.placed_right("compare", {"notebook_id": "nb", "params": {word: "arm"}})["params"] == {"by": "arm"}, word
    kept = agentsteps.placed_right("compare", {"notebook_id": "nb", "params": {"by": "site", "groups": ["a", "b"]}})
    assert kept["params"] == {"by": "site", "groups": ["a", "b"]}


def test_a_step_on_some_cells_reads_a_column_made_after_them(finer):
    hands, column = finer  # noqa: F811
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    step = _done(hands("scimap_analyze", tool="expression", only={column: ["B cell"]}, params={"by_type": False}))["cell_id"]
    said = _done(hands("scimap_analyze", cell_id=step, params={"source": "within 90 px of Macrophage", "by_type": False, "markers": [marker]}))
    assert said["cell_id"] == step and said["status"] == "done", said


def test_cells_to_look_at_are_named_in_words(finer):
    from plexora.plugins.scimap.server import cellsets

    hands, _column = finer  # noqa: F811
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    _gate_first(hands, marker)
    for words, group in ((f"{marker}+", f"{marker}+"), (f"{marker}+ B cell", f"{marker}+ B cell"), ("T cells", "T cell"),
                         ("within 30 px of Macrophage", "Within 30 px of Macrophage")):
        assert cellsets.grouping(hands.world.id, words)["group"] == group, words
    assert cellsets.grouping(hands.world.id, "nothing here") == {}


def test_cells_named_with_a_distance():
    from plexora.plugins.scimap.server import cellsets

    near = "within 40 µm of "
    for words, said in (("Tumor farther than 40 µm from T cell", ("Tumor", near + "T cell", False)),
                        ("Tumor cells more than 40 µm away from T cells", ("Tumor cells", near + "T cells", False)),
                        ("farther than 40 µm from T cell", ("", near + "T cell", False)),
                        ("cells not within 40 µm of T cell", ("", near + "T cell", False)),
                        ("Tumor without any T cell within 40 µm", ("Tumor", near + "T cell", False)),
                        ("Tumor within 40 µm of T cell", ("Tumor", near + "T cell", True)),
                        ("within 40 µm of T cell", None), ("CD8 T cell", None), (True, None)):
        assert cellsets._placed(words) == said, words


def test_far_from_a_type_is_asked_as_it_is_said(finer):
    """"Tumor farther than 40 µm from T cell" took a script and four refused calls (2026-12-30)."""
    hands, column = finer  # noqa: F811
    image = notebooks.work_of(store.load(hands.world.id))["images"][0]
    kept = []
    for only in ({column: ["B cell farther than 60 px from Macrophage"]}, {"B cell farther than 60 px from Macrophage": True},
                 {column: ["B cell"], "within 60 px of Macrophage": False}, {column: ["B cell"], "farther than 60 px from Macrophage": True}):
        said = _done(hands("scimap_analyze", tool="expression", only=only, params={"by_type": False}))
        assert "B cell" in said["only"] and "Farther from Macrophage" in said["only"], said["only"]
        kept.append(said["over"])
    assert len(set(kept)) == 1, kept
    one = _done(hands("scimap_analyze", tool="expression", only=f"B cell farther than 60 px from Macrophage in {image}"))
    assert str(image) in one["only"] and "Farther from Macrophage" in one["only"], one["only"]


def test_the_author_of_a_made_step_is_not_its_groups(finer):
    """The name of a comparison's groups took the place of who asked: "within 25 µm of X" in `between` failed (2026-12-30)."""
    hands, column = finer  # noqa: F811
    said = _done(hands("scimap_analyze", tool="expression", only={column: ["B cell"]}, between={"by": "within 90 px of Macrophage"}))
    ran = store.load(hands.world.id)["cells"][-1]
    assert said["status"] == "done" and ran["params"]["source"] == "Within 90 px of Macrophage", said


def test_a_tissue_map_shows_the_cell_types_asked_for(finer):
    """"Show me only the macrophages on the tissue": no map could, so a script drew one (2026-12-30)."""
    hands, _column = finer  # noqa: F811
    nb, image = hands.world.id, notebooks.work_of(store.load(hands.world.id))["images"][0]
    step = _done(hands("scimap_analyze", tool="composition",
                       views=[{"view": "tissue", "settings": {"image": image, "highlight": ["Macrophage"]}}]))["cell_id"]
    held = next(c for c in store.load(nb)["cells"] if c["id"] == step)["views"][-1]
    assert held.get("groups", (held.get("opts") or {}).get("groups")) == ["Macrophage"], held
    seen = notebooks.view_for(nb, step, "tissue", {"image": image, "groups": ["Macrophage"]})
    assert seen["scatter"]["shown"] == ["Macrophage"] and seen["title"].startswith("Macrophage in "), seen["title"]
    every = notebooks.view_for(nb, step, "tissue", {"image": image})
    assert "shown" not in every["scatter"] and "Macrophage" not in every["title"]
    few, all_ = (agentsteps.picture(nb, step, "tissue", o)["_images"][0] for o in ({"image": image, "groups": ["Macrophage"]}, {"image": image}))
    assert few != all_, "the download leaves the others out too"
    alone = _done(hands("scimap_analyze", tool="composition", only={_column: ["Macrophage"]}, views=["tissue"], on_clash="keep_both"))["cell_id"]
    held = next(c for c in store.load(nb)["cells"] if c["id"] == alone)["views"][-1]
    assert held.get("groups", (held.get("opts") or {}).get("groups")) == ["Macrophage"], held
    looked = _done(hands("scimap_look_at_plot", cell_id=step, view="tissue", settings={"image": image, "groups": ["Macrophage", "B cell"]}))
    assert "as it was" in looked["not_on_the_page"], looked
    assert "not_on_the_page" not in _done(hands("scimap_look_at_plot", cell_id=step, view="tissue"))


def test_groups_made_on_a_subset_are_read_among_all_the_cells(finer):
    """"Which kind of macrophage sits closest to the tumor" took over twenty calls: the kinds were on a subset without a tumor
    (2026-12-30)."""
    hands, column = finer  # noqa: F811
    nb = hands.world.id
    marker = notebooks.work_of(store.load(nb))["markers"][0]
    _done(hands("scimap_analyze", tool="cluster", only={column: ["Macrophage"]}, params={"label": "kinds", "resolution": 1.0}))
    assert "kinds" not in {c["name"] for c in notebooks.work_of(store.load(nb))["columns"]}, "on the subset alone"
    said = _done(hands("scimap_analyze", tool="distance", params={"source": "kinds"}, question="Which kind sits closest to the stroma?"))
    assert said["cells_named"][0]["column"] == f"kinds with {column}", said
    assert said["table"]["rows"][0][0].startswith("Macrophage ") and "Stroma" in said["table"]["rows"][0][0], said["table"]
    order = [c["id"] for c in store.load(nb)["cells"]]
    assert order.index(said["cells_named"][0]["cell_id"]) < order.index(said["cell_id"]), "above the step that reads it"
    # Asked on the subset, about cells that are not in it.
    hands("scimap_change_step", action="data", data="Macrophage")
    current = store.load(nb)["data_current"]
    shares = _done(hands("scimap_analyze", tool="composition", params={"source": "kinds", "split_by": "within 60 px of B cell"}))
    assert shares["status"] == "done" and store.load(nb)["data_current"] == current, shares
    # Nothing asked of the other cells: the subset is enough.
    alone = _done(hands("scimap_analyze", tool="expression", params={"source": "kinds", "markers": [marker]}))
    assert "cells_named" not in alone, alone
    ran = _done(hands("scimap_analyze", tool="python", params={
        "code": 'print(len(subsets["Macrophage"]["kinds"].dropna()), len(subsets["All cells"]) > len(cells))'}))
    assert ran["printed"].split()[1] == "True" and int(ran["printed"].split()[0]) > 0
    agentsteps._start_on(nb, notebooks.MAIN)    # the notebook is shared: the next test starts on every cell


def test_a_table_of_each_patient_needs_no_script(finer):
    """"One row per patient: density, a ratio and a distance, for Excel" took a script of 40 lines (2026-12-30)."""
    import csv

    from plexora.plugins.scimap.server import pystep

    hands, _column = finer  # noqa: F811
    asked = ["ratio of B cell to Macrophage", "median distance from B cell to the nearest Macrophage", "share of T cells"]
    said = _done(hands("scimap_save_file", what="table", measures=asked))
    columns, rows = said["table"]["columns"], said["table"]["rows"]
    assert columns[1:4] == ["B cell for each Macrophage", "B cell to the nearest Macrophage, median px", "T cell, % of all cells"], columns
    assert len(rows) == said["rows"] and all(isinstance(v, (float, type(None))) for r in rows for v in r[1:4]) and any(r[2] for r in rows)
    with open(pystep.files_of(hands.world.id) / said["file"], encoding="utf-8-sig") as f:
        assert next(csv.reader(f)) == columns
    refused = hands("scimap_save_file", what="table", measures=["how nice it is"])
    assert "distance from" in str(refused), refused


def test_a_distance_is_a_number_of_each_patient():
    from plexora.plugins.scimap.server import cellsets

    for words, said in (("distance from Treg to CD8 T cell", ("Treg", "CD8 T cell")), ("Treg to CD8 T cell distance", ("Treg", "CD8 T cell")),
                        ("the median distance of a Treg to the nearest CD8 T cell per patient", ("Treg", "CD8 T cell")),
                        ("average distance between T cells and tumor", ("T cells", "tumor")), ("share of T cell", None)):
        found = next((m for m in (p.fullmatch(words) for p in cellsets._AWAY) if m), None)
        assert (found and (found["of"], found["to"])) == said, words


def test_a_region_is_known_by_the_name_it_was_given():
    from plexora.plugins.scimap.server import cellsets

    work = {"columns": [{"name": "outlines", "categories": ["Outside", "Tumor nest 1", "Tumor nest 2"]}, {"name": "kind", "categories": ["Tumor"]},
                        {"name": "ROI", "categories": ["Outside", "Vessel", "Stroma"]}]}
    for said, where in (("outlines", ("outlines", [])), ("Tumor nest", ("outlines", ["Tumor nest 1", "Tumor nest 2"])),
                        ("tumor nests", ("outlines", ["Tumor nest 1", "Tumor nest 2"])), ("Tumor nest 2", ("outlines", ["Tumor nest 2"])),
                        ("vessel", ("ROI", ["Vessel"])), ("Tumor", (None, []))):
        assert cellsets._region(work, said) == where, said


def test_a_comparison_takes_the_number_it_names(finer):
    hands, _column = finer  # noqa: F811
    said = _done(hands("scimap_analyze", tool="composition", between={"by": "arm", "settings": {"measure": "share of B cell in T cell"}}))
    ran = store.load(hands.world.id)["cells"][-1]
    assert ran["tool"] == "compare" and ran["params"]["measure"] == "B cell, % of T cell", (ran["params"], said.get("comparison"))


@pytest.mark.parametrize("asked", ["Do patients with more macrophages have fewer T cells?", "Hay más macrófagos?"])
def test_a_step_says_whether_it_tested_between_samples_whatever_was_asked(finer, asked):
    """A fact of the step, not a reading of the question's words: which words mean "patients" is not code's to know."""
    hands, _column = finer  # noqa: F811
    alone = _done(hands("scimap_analyze", tool="composition", question=asked))
    # Described by group with enough samples for a test: said as a fact of the step (2027-01-01).
    assert alone["tested_between_samples"] is False and alone["not_tested"].endswith("can be tested; none was run.")
    told = _done(hands("scimap_analyze", tool="composition", question=asked, between={"by": "share of Macrophage"}))
    assert told["comparison"]["tested_between_samples"] is True and "not_tested" not in told


def test_an_action_said_as_a_yes(finer):
    hands, _column = finer  # noqa: F811
    step = _done(hands("scimap_analyze", tool="composition"))["cell_id"]
    assert _done(hands("scimap_change_step", cell_id=step, remove=True))["done"] == "remove"
    assert step not in [c["id"] for c in store.load(hands.world.id)["cells"]]


def test_a_place_in_or_around_a_region_reads_back():
    from plexora.plugins.scimap.server import placewords

    known = lambda name: name.lower().removesuffix("s") in ("tumor nest", "vessel")  # noqa: E731
    for phrase, which, words in (
            ("inside Tumor nest", "", "inside Tumor nest"), ("Treg deep in Tumor nest", "Treg", "inside Tumor nest, farther than 25 µm from its edge"),
            ("cells outside the vessel", "", "outside vessel"), ("Treg at the edge of Tumor nest", "Treg", "within 25 µm of the edge of Tumor nest"),
            ("more than 40 µm inside the edge of Tumor nest", "", "inside Tumor nest, farther than 40 µm from its edge"),
            ("T cells at the tumor nest border", "T cells", "within 25 µm of the edge of tumor nest"),
            ("T cell outside the vessel, within 10 µm of its edge", "T cell", "outside vessel, within 10 µm of its edge")):
        said = placewords.zone(phrase, known)
        assert (said["which"], placewords.words(said)) == (which, words), phrase
        assert said["side"] is None or placewords.zone(placewords.words(said), known) == {**said, "which": ""}, phrase
    for other in ("CD8 T cell", "CD8 T cell in CRC_04", "within 25 µm of the edge of Tumor nest", "share of Treg in T cell"):
        assert placewords.zone(other, known) is None, other


def test_one_type_in_two_places_and_numbers_of_a_place(finer):
    """"Closer to CD8 T cells at the edge of the nests than deep in them": twelve steps, and the edge against the stroma."""
    hands, column = finer  # noqa: F811
    kind, nb = "Tumor", hands.world.id
    # Half of every image as the region: the scattered cells of this data outline none.
    agentsteps.analyze(nb, "python", {"title": "Nest", "code": (
        "half = cells['x'] < cells.groupby('image', observed=True)['x'].transform('median')\n"
        "adata.obs['nests'] = np.where(half, 'Nest', 'Outside')")}, clean=False)
    inside = _done(hands("scimap_analyze", tool="composition", only={"inside Nest": True}, between="arm"))
    outside = _done(hands("scimap_analyze", tool="composition", only={"outside Nest": True}))
    assert inside["comparison"]["cell_id"] and "Outside" in outside["only"] and "Outside" not in inside["only"], (inside["only"], outside["only"])
    asked = [{"text": "nearer at the edge", "row": [f"{kind} inside Nest, within 40 px of its edge", "Macrophage"],
              "than": [f"{kind} inside Nest, farther than 40 px from its edge", "Macrophage"], "expect": "closer_together"}]
    said = _done(hands("scimap_analyze", tool="distance", question="Is it nearer at the edge?", hypotheses=asked))
    held = next(c for c in store.load(nb)["cells"] if c["id"] == said["cell_id"])["params"]["source"]
    assert "inside nest" in held.casefold() and said["asked"]["hypotheses"][0]["verdict"], held
    far = _done(hands("scimap_analyze", tool="composition", only={"farther than 40 px from the edge of Nest": True}))
    assert "farther" in far["only"] and "at the edge" not in far["only"], far["only"]
    for words, name in ((f"share of {kind} inside Nest", f"{kind}, % of cells inside Nest"), (f"share of {kind} outside Nest", f"{kind}, % of cells outside Nest"),
                        (f"share of {kind} that lie inside Nest", f"inside Nest, % of {kind}")):
        told = _done(hands("scimap_analyze", tool="compare", params={"by": "arm", "measure": words}))
        number = next(c for c in told["cells_named"] if c.get("each"))
        assert number["column"].casefold() == name.casefold() and len(number["each"]) > 1, (words, number)


def test_cells_near_others_are_held_against_the_rest_within_their_own_type(finer):
    """The cell type a region comparison runs within was a quality column with one piece an image (2026-12-30)."""
    hands, column = finer  # noqa: F811
    _done(hands("scimap_analyze", tool="expression", params={"source": "within 30 px of T cell", "target": "Macrophage"}))
    cells = store.load(hands.world.id)["cells"]
    ran = cells[-1]
    assert ran["run"]["effective"]["inputs"]["labels"] == column, ran["run"]["effective"]
    assert ran["params"]["target"] == "Within 30 px of T cell" and ran["params"]["reference"] == "Farther from T cell", ran["params"]


def test_all_but_some_the_other_side_and_one_plot_an_image(finer):
    """Ten patients typed to leave one out, "not within 15 µm" refused, two tissues drawn by a script (2026-12-30)."""
    from plexora.plugins.scimap.server import cellsets, naming

    hands, column = finer  # noqa: F811
    images = [str(i) for i in store.load(hands.world.id)["working"].get("images") or ()] or \
        sorted({str(r[0]) for r in _done(hands("scimap_read_notebook", table="samples"))["table"]["rows"]})
    reader = naming.Reader(hands.world.id)
    for words in ({"not": [images[0]]}, f"all but {images[0]}", [f"not {images[0]}"]):
        assert reader.only({"imageid": words}) == {"imageid": [i for i in reader.values("imageid") if i != images[0]]}, words
    near = "within 15 µm of T cell"
    for said, side in (("farther than 15 µm from T cell", "false"), (f"not {near}", "false"), ("the rest", "false"), (near.capitalize(), "true"),
                       ("True", "true"), ("Macrophage", "macrophage")):
        assert cellsets._side(said, near) == side, said  # noqa: SLF001
    said = _done(hands("scimap_analyze", tool="composition", views=[{"view": "tissue", "settings": {"image": images[:2]}}]))
    drawn = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == said["cell_id"])["views"]
    assert [v["opts"]["image"] for v in drawn if v["view"] == "tissue"] == images[:2], drawn
    said = _done(hands("scimap_analyze", tool="expression", params={"group_by": "imageid"}))
    assert any(p["view"] == "by_image" and p.get("open") for p in said["plots"]), said["plots"]
    assert naming._argument("by", ["groupBy", "replicateBy"]) == "groupBy" and naming._argument("replicate", ["groupBy", "replicateBy"]) == "replicateBy"  # noqa: SLF001


def test_a_setting_of_the_test_beside_its_groups():
    from plexora.plugins.scimap.server import agentsteps

    for word in ("adjust_for", "covariates", "control_for", "adjust"):
        test, given = agentsteps._test_of("composition", {"by": "arm", word: "age"})  # noqa: SLF001
        assert (test, given) == ("compare", {"by": "arm", "adjust": ["age"]}), word


def test_a_number_in_two_places_of_the_same_images(finer):
    """The ratio of two types near the tumor against far from it, and a marker's mean: each image against itself."""
    hands, _column = finer  # noqa: F811
    if not tools.install_has("tl.compareGroups", "includeSamples"):
        pytest.skip("needs tl.compareGroups includeSamples")
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    place = "within 40 px of B cell"
    said = _done(hands("scimap_analyze", tool="compare", params={"measure": "ratio of Macrophage to Tumor", "by": place}, hypotheses=[
        {"text": "more of them there", "row": ["ratio of Macrophage to Tumor"], "group": place, "expect": "higher", "between": None}]))
    assert "each compared with itself" in said["over"] and "each compared with itself" in said["result"], said
    assert said["asked"]["hypotheses"][0]["verdict"] != "Did not run", said["asked"]
    assert said["table"]["rows"][0][0] == "Macrophage for each Tumor", "the groups name the place, the measure does not"
    assert {"Mean Within 40 px of B cell", "Mean Farther from B cell"} <= set(said["table"]["columns"]), said["table"]["columns"]
    drawn = hands("scimap_look_at_plot", cell_id=said["cell_id"], view="samples")
    assert "two places joined" in str(drawn)[:900], str(drawn)[:900]
    mean = _done(hands("scimap_analyze", tool="compare", params={"measure": f"mean {marker} in Macrophage", "by": "arm"}))
    number = next(c for c in mean["cells_named"] if c.get("each"))
    assert number["column"] == f"{marker}, mean in Macrophage", number


def test_large_and_small_regions_are_two_places_of_an_image(finer):
    """"Do big tumor nests hold fewer T cells" took three scripts and a correlation over the nests of all patients (2026-12-30)."""
    hands, _column = finer  # noqa: F811
    nb = hands.world.id
    agentsteps.analyze(nb, "python", {"title": "Follicles", "code": (
        "at = cells.groupby('image', observed=True)['x'].rank(pct=True)\n"
        "adata.obs['follicles'] = np.select([at < .2, at < .5, at < .6], ['Follicle 1', 'Follicle 2', 'Follicle 3'], 'Outside')")}, clean=False)
    said = _done(hands("scimap_analyze", tool="composition", only={"inside large follicles": True}))
    assert said["only"] == "Size of Follicle: Large Follicle", said["only"]
    assert said["cells_named"][0]["column"] == "Size of Follicle"
    # "Large" is a definition nobody chose: it is said when the column is made and again whenever the word is used.
    assert said["cells_named"][0]["rule"] == cellsets._SIZE_RULE and "more cells than the middle region" in cellsets._SIZE_RULE  # noqa: SLF001
    again = _done(hands("scimap_analyze", tool="composition", only={"inside small follicles": True}))
    assert {"column": "Size of Follicle", "rule": cellsets._SIZE_RULE} in again["cells_named"], again["cells_named"]  # noqa: SLF001
    sizes = _done(hands("scimap_analyze", tool="composition", params={"split_by": "size of Follicle"}))
    assert not any("nan" in c for c in sizes["table"]["columns"]) and sum("Follicle" in c for c in sizes["table"]["columns"]) == 3, sizes["table"]
    if tools.install_has("tl.compareGroups", "includeSamples"):
        both = _done(hands("scimap_analyze", tool="compare", params={"measure": "share of T cell", "by": "inside large Follicle"}))
        assert "Large Follicle vs Small Follicle" in both["result"] and "itself" in both["over"], both["result"]
        assert len([c for c in store.load(nb)["cells"] if (c.get("params") or {}).get("title", "").startswith("Large and small")]) == 1


def test_a_hypothesis_sentence_is_never_read_for_cell_sets_or_reworded():
    """Only the fields that name cells (`row`, `than`) are read; what the model supposes, in its own words, stays its own."""
    text = "inside large Tumor nest"
    given = {"hypotheses": [{"text": text, "row": ["T cell", text], "expect": "less"}]}
    assert cellsets._texts(given).count(text) == 1  # noqa: SLF001
    assert cellsets._reworded(given, {text: "Large Tumor nest"})["hypotheses"] == [{"text": text, "row": ["T cell", "Large Tumor nest"], "expect": "less"}]  # noqa: SLF001


def test_a_measure_is_named_without_the_place_and_a_hypothesis_may_hold_the_groups():
    from plexora.agent import registry as calls

    assert headlines.in_pairs({"replicateBy": "imageid::half", "pairBy": "imageid"}) and headlines.in_pairs({"replicateBy": "patient", "pairBy": "patient"}) \
        and not headlines.in_pairs({"replicateBy": "patient"})   # paired whenever a pairing is set (2027-01-01)
    assert headlines.without_place("T cell, by half", {"groupBy": "half"}) == "T cell"
    asked = {"text": "t", "row": ["T cell"], "expect": "more"}
    read = calls.get("scimap.analyze").input_model.model_validate({"notebook_id": "n", "tool": "composition", "hypotheses": [
        {**asked, "between": None, "only": None}, {**asked, "between": {"by": "arm"}}]})
    assert read.between.by == "arm" and len(read.hypotheses) == 2 and read.only is None


def test_samples_without_the_covariate_are_said_to_be_left_out(finer):
    hands, _column = finer  # noqa: F811
    if not tools.install_has("tl.compareGroups", "covariates"):
        pytest.skip("needs tl.compareGroups covariates")
    images = [r[0] for r in _done(hands("scimap_read_notebook", table="samples"))["table"]["rows"]]
    _done(hands("scimap_edit_data", samples=[{"column": "Years", "values": {i: 40 + 5 * (k % 4) for k, i in enumerate(images[1:])}}]))
    said = _done(hands("scimap_analyze", tool="compare", params={"by": "arm", "adjust": "Years"}))
    assert any("left out: no Years is known" in str(n) for n in said.get("notes") or ()), said.get("notes")


def test_a_type_split_by_a_marker_is_named_where_the_labels_go(finer):
    """"Split the tumor cells into proliferating and not": the phrase was refused and every cell type was named again (2026-12-30)."""
    from plexora.plugins.scimap.server import cellsets, phenostep

    hands, column = finer  # noqa: F811
    nb = hands.world.id
    work = notebooks.work_of(store.load(nb))
    marker = work["markers"][0]
    _gate_first(hands, marker)
    names = phenostep.Names(work)
    for said in (f"Macrophage by {marker}", f"{marker}+ Macrophage / {marker}- Macrophage split of {column}", f"{column}, Macrophage split by {marker}",
                 [f"{marker}+ Macrophage", f"{marker}- Macrophage"]):
        _of, split = cellsets._split_types(nb, work, names, said)
        assert split and all(cellsets._apart(p, names) == ([(marker, p[len(marker)])], "Macrophage") for p in split), (said, split)
    for said in (column, "Macrophage by nothing", "within 25 µm of Macrophage", f"{marker}+", None, ""):
        assert cellsets._split_types(nb, work, names, said) == (said, []), said
    done = _done(hands("scimap_analyze", tool="composition", params={"source": f"Macrophage by {marker}"}))
    rows = {r[0] for r in done["table"]["rows"]}
    assert {f"{marker}+ Macrophage", f"{marker}- Macrophage"} & rows and "B cell" in rows and "Macrophage" not in rows, rows


def test_a_number_near_and_far_and_the_gap_between_them(finer):
    """A place behind a ratio holds for both types, and "A minus B" is the gap in each sample, as counted by hand."""
    hands, column = finer  # noqa: F811
    nb = hands.world.id
    ratio = "ratio of Macrophage to Tumor"
    asked = [f"{ratio} within 40 px of B cell", f"{ratio} farther than 40 px from B cell", f"{ratio} within 40 px of B cell minus {ratio} farther than 40 px from B cell"]
    said = _done(hands("scimap_save_file", what="table", measures=asked))
    work = notebooks.work_of(store.load(nb))
    path = work["path"]
    held = [np.asarray(results.obs_column(path, c)).astype(str) for c in (work.get("image_column") or "imageid", column, "Within 40 px of B cell")]
    counted = {}
    for image in set(held[0]):
        here, near = held[0] == image, held[2] == "Within 40 px of B cell"
        of = lambda kind, side: int((here & (held[1] == kind) & side).sum())  # noqa: B023, E731
        counted[image] = [of("Macrophage", side) / of("Tumor", side) if of("Tumor", side) else None for side in (near, ~near)]
    checked = 0
    for image, near, far, gap in (r[:4] for r in said["table"]["rows"]):
        a, b = counted[image]
        for one, other in ((near, a), (far, b)):
            if one is not None and other is not None:
                assert one == pytest.approx(other, abs=0.02, rel=0.02), (image, near, far, a, b)
                checked += 1
        if None not in (near, far, gap):
            assert gap == pytest.approx(near - far, abs=0.03, rel=0.03)
    assert checked


def test_a_number_in_a_place_asked_as_a_comparison_is_one(finer):
    hands, _column = finer  # noqa: F811
    if not tools.install_has("tl.compareGroups", "includeSamples"):
        pytest.skip("needs tl.compareGroups includeSamples")
    _done(hands("scimap_analyze", tool="composition", between={"by": "within 40 px of B cell", "measure": "ratio of Macrophage to Tumor"}))
    last = [c for c in store.load(hands.world.id)["cells"] if c.get("tool") == "compare"]
    assert last and last[-1]["params"]["what"] == "measure" and last[-1]["params"]["by"] == "Within 40 px of B cell", [c.get("params") for c in last]


def test_one_test_is_not_counted_and_a_number_per_image_is_called_that(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import functionstep, pystep, reading

    assert headlines.some_pass(1, 1) == " Its p is below 0.05." and headlines.some_pass(3, 7, "pairs") == " 3 of 7 pairs pass an adjusted p below 0.05."
    assert reading._passes(0, 1) == "It does not pass" and reading._passes(2, 4) == "2 of 4 pass an adjusted p below 0.05."
    columns = {"score": np.repeat([0.5, 1.25, 2.0], 4), "imageid": np.repeat(["a", "b", "c"], 4), "size": np.arange(12.0)}
    monkeypatch.setattr(results, "obs_column", lambda _path, name: columns[name])
    table, facts = functionstep._column_table("x", "score", {})
    assert [list(r)[:3] for r in table["rows"]] == [["a", 4, 0.5], ["b", 4, 1.25], ["c", 4, 2.0]], table
    assert pystep._said("score", {"holds": "number"}, table, facts, 12) == {"strong": "score: a number for each image", "rest": ", from 0.5 to 2."}
    assert "per_image" not in functionstep._column_table("x", "size", {})[1]
    columns["ratio"] = np.array([.1, .1, .9, .9, .2, .2, .8, .8, .3, .3, .7, .7])
    assert pystep._said("ratio", {"holds": "number"}, *functionstep._column_table("x", "ratio", {}), 12)["strong"].endswith("a number for each part of an image")
    assert headlines._against("Within 25 µm of Tumor", "Farther from Tumor") == " within 25 µm of Tumor vs farther from Tumor"
    assert headlines._against("dMMR", "pMMR") == " in dMMR vs pMMR" and headlines._against("Tumor nest", "Outside") == " in Tumor nest vs outside"


def test_the_patches_of_the_aggregates_step_are_places(finer):
    """The nests were found by the aggregates step, and a script looked for them again to compare the large with the small (2026-12-30)."""
    from plexora.plugins.scimap.server import cellsets

    hands, column = finer  # noqa: F811
    nb = hands.world.id
    steps = len(store.load(nb)["cells"])
    for asked in ({"only": {"inside large Tumor nests": True}}, {"params": {"measure": "share of T cell", "by": "inside large Tumor nest"}},
                  {"params": {"measure": "share of T cell inside large Tumor nest minus share of T cell inside small Tumor nest", "by": "arm"}}):
        early = hands("scimap_analyze", tool="compare" if "params" in asked else "composition", **asked)
        assert not early["ok"] and "`aggregates` step finds" in early["error"]["message"], early
    assert len(store.load(nb)["cells"]) == steps, "nothing is left behind by a question about nests nobody has looked for"
    agentsteps.analyze(nb, "python", {"title": "Patches", "code": (
        "at = cells.groupby('image', observed=True)['x'].rank(pct=True)\n"
        "adata.obs['agg'] = np.select([at < .6, at < .7], ['Tumor', 'Stroma'], 'non-significant')\n"
        "adata.obs['agg_patch'] = np.select([at < .3, at < .5, at < .6, at < .7], [1.0, 2.0, 3.0, 4.0], np.nan)")}, clean=False)
    assert "inside large Tumor patch" in cellsets.places(notebooks.work_of(store.load(nb)), "agg")
    said = _done(hands("scimap_analyze", tool="composition", only={"inside large Tumor nests": True}))
    assert said["only"] == "Size of Tumor nest: Large Tumor nest" and [c["column"] for c in said["cells_named"]] == ["Tumor nest", "Size of Tumor nest"], said
    work = notebooks.work_of(store.load(nb))
    held = {c: np.asarray(results.obs_column(work["path"], c)).astype(str) for c in ("agg", "agg_patch", "Tumor nest", "Size of Tumor nest")}
    assert ((held["Tumor nest"] == "Tumor nest") == (held["agg"] == "Tumor")).all()
    assert ((held["Size of Tumor nest"] == "Large Tumor nest") == ((held["agg"] == "Tumor") & (held["agg_patch"] == "1.0"))).all()
    again = _done(hands("scimap_analyze", tool="composition", only={"outside Tumor nest": True}))
    assert not again.get("cells_named"), "read once, used again"


def test_a_cell_table_with_no_images_says_there_is_no_tissue_to_show(hands):  # noqa: F811
    lost = hands("scimap_show_cells", group="B cell")
    assert not lost["ok"] and "cell table with no images" in str(lost), lost
