"""What using the notebook by hand found (2026-12-29): plots that promised more than they drew, genes called markers,
pieces of tissue counted as images, and a subset that forgot its pixel size."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (errors, figures, headlines, modes, notebooks, questions, related, results, samplefigs, story, subsets, tools,
                                           views)

STATIC = Path(__file__).resolve().parents[1] / "static"


def _forest(error):
    return {"data": [{"error_x": {"array": error}}], "layout": {"xaxis": {"title": {"text": "Log2 share ratio (95% CI)"}}}}


def test_an_axis_says_95_ci_only_when_an_interval_is_drawn():
    none, some = _forest([None, float("nan")]), _forest([None, 0.4])
    figures._drawn_interval(none)
    figures._drawn_interval(some)
    assert none["layout"]["xaxis"]["title"]["text"] == "Log2 share ratio"
    assert some["layout"]["xaxis"]["title"]["text"] == "Log2 share ratio (95% CI)"


def test_a_table_without_an_interval_has_no_columns_for_it():
    columns = [{"key": k, "label": k} for k in ("type", "effect", "lo", "hi", "p")]
    kept, rows = results._said_only(columns, [["B", 1.0, None, None, 0.2], ["T", 2.0, None, None, 0.3]])
    assert [c["key"] for c in kept] == ["type", "effect", "p"] and rows == [["B", 1.0, 0.2], ["T", 2.0, 0.3]]
    held = [["B", 1.0, 0.5, 1.5, 0.2], ["T", 2.0, None, None, 0.3]]
    assert results._said_only(columns, held) == (columns, held)


def test_on_counts_a_feature_is_a_gene():
    c = SimpleNamespace(mode="st-cell", pieces=False)
    fig = {"data": [], "layout": {"xaxis": {"title": {"text": "Markers"}}}}
    assert figures._feature_words(fig, "each marker", c) == "each gene" and fig["layout"]["xaxis"]["title"]["text"] == "Genes"
    assert related.words("clusters", "st-cell")["features"] == "genes"
    assert related.words("clusters", "imaging")["scale"] == "Mean expression, scaled per marker"
    what = next(f for f in modes._worded({"id": "compare", **tools.TOOLS["compare"]}, "st-cell", {})["fields"]
                if (f.get("id") or f.get("key") or f.get("name")) == "what")
    assert ["expression", "Gene expression"] in [list(v)[:2] for v in what["choices"]]
    assert tools._feature({"data_mode": "st-cell"}) == "gene" and tools._feature({}) == "marker"


def test_pieces_of_tissue_are_not_counted_as_images():
    c = SimpleNamespace(pieces=True, images=["a", "b", "c"])
    fig = {"data": [{"name": "Healthy (n=5)"}, {"name": "IBD (n=1)"}], "layout": {"annotations": [{"text": "Healthy (n=5)"}]}}
    assert figures._piece_words(fig, "3 of 6 pairs in 13 images · 3 images", c) == \
        "3 of 6 pairs in 13 pieces of tissue · 3 images"
    assert [t["name"] for t in fig["data"]] == ["Healthy (5 pieces)", "IBD (1 piece)"]
    pairs = [{"from": "B", "to": "T", "log_ratio": 0.5, "observed": 90, "expected": 60, "n_images": 13, "above": 10,
              "absent": 0, "floored": False}]
    said = headlines.text(headlines.interaction(pairs, n_images=13, symmetric=True, pieces=True)["headline"])
    assert "above it in 10 of 13 pieces of tissue" in said
    assert "10 of 13 images" in headlines.text(headlines.interaction(pairs, n_images=13, symmetric=True)["headline"])


def test_no_passing_pair_opens_in_color_and_says_it_is_a_lead():
    default = views.MATRIX_SIGNIFICANCE["significant"]
    c = SimpleNamespace(significance={"can_reach": True, "none_pass": True, "n": 6, "unit": "sample"}, label="i")
    assert default(c) is False
    assert default(SimpleNamespace(significance={"can_reach": True, "none_pass": False})) is True
    shown = SimpleNamespace(controls=views.SIGNIFICANCE)
    spec = {"fn": "spatialCooccurrence", "kwargs": {"kind": "heatmap"}}
    assert figures.significance_notice(spec, c, None, shown).startswith("No pair reaches p < 0.05 across 6 samples: ")
    assert figures.significance_notice(spec, c, None, SimpleNamespace(controls=())) is None
    network = next(v for v in views.CATALOGUE["interaction"] if v.id == "network")
    assert network.defaults["significant"] is default


def test_a_network_of_pairs_only_kept_apart_opens_on_them():
    go = pytest.importorskip("plotly.graph_objects")
    fig = go.Figure([go.Scatter(name="pair", visible=False), go.Scatter(name="B cell")])
    fig.layout.sliders = [{"steps": [{"label": "More, all (0)", "method": "restyle", "args": [{"visible": [False]}, [0]]},
                                     {"label": "Fewer, all (3)", "method": "restyle", "args": [{"visible": [True]}, [0]]}]}]
    spec = {"fn": "spatialCooccurrence", "kwargs": {"kind": "network"}}
    assert not figures._network_empty(spec, fig) and figures._network_empty(spec, go.Figure([go.Scatter(name="edges")]))
    opened = figures._open_fewer(fig)
    assert opened.data[0].visible is True and not opened.layout.sliders


def test_an_roi_bar_says_its_ratio():
    fig = {"data": [{"type": "bar", "name": "Tumor", "x": [0.585, -1.0], "y": ["B", "T"], "text": ["above 0", "below 0"],
                     "hovertemplate": "reads: %{customdata[0]}<br>expected: %{customdata[1]}<br>rows: 1<br>floored: False<br>",
                     "customdata": [["above", "20"], ["below", "30"]]}], "layout": {}}
    note = figures._ratio_bars(fig, "", SimpleNamespace(images=["a", "b"], per_noun="ROI"))
    assert fig["data"][0]["text"] == ["1.5x", "0.5x"] and "One image holds it" in note
    assert "1.5x what the whole image holds" in fig["data"][0]["customdata"][0]


def test_hundreds_of_genes_open_on_those_that_differ_between_images(monkeypatch):
    genes = [f"G{i:03d}" for i in range(60)]
    frame = pd.DataFrame(np.ones((3, 60)), index=["a", "b", "c"], columns=genes)
    frame["G055"], frame["G058"] = [1.0, 5.0, 9.0], [1.0, 3.0, 4.0]
    monkeypatch.setattr(samplefigs, "means", lambda *a, **k: (frame, pd.Series(1000, index=frame.index)))
    monkeypatch.setattr(samplefigs, "groups_of", lambda *a, **k: {})
    monkeypatch.setattr(samplefigs, "_finish", lambda raw, spec: raw)
    c = SimpleNamespace(imaging=False, images=list(frame.index))
    made = samplefigs.by_image({"kwargs": {"markers": genes, "most": 2, "reads": "log"}}, None, c, None)
    assert made["shows"]["markers"] == ["G055", "G058"] and "each gene against" in made["note"]


def test_a_subset_keeps_the_pixel_size_of_the_data_it_came_from(monkeypatch, tmp_path):
    file = tmp_path / "part.h5ad"
    file.write_bytes(b"")
    document = {"id": "nb", "working": {"path": str(tmp_path / "all.h5ad"), "microns_per_unit": 0.36, "image_column": "imageid"}}
    monkeypatch.setattr(notebooks, "data_object", lambda doc, ref: {"id": ref, "name": "Part", "path": str(file), "source": "main"})
    monkeypatch.setattr(notebooks.working, "describe", lambda path, **k: {"exists": True, "columns": [], "markers": []})
    monkeypatch.setattr(notebooks.modes, "work_facts", lambda doc, work: {"data_mode": "st-cell", "microns_per_unit": None,
                                                                          "coordinate_unit": "px"})
    for name in ("_notebook_colors", "_inherit_colors"):
        monkeypatch.setattr(notebooks, name, lambda doc, work: work)
    monkeypatch.setattr(notebooks, "_column_names", lambda doc, work, ref: work)
    part = notebooks.work_of(document, "d_part")
    assert part["microns_per_unit"] == 0.36 and part["spatial_scale"]["microns_per_unit"] == 0.36
    assert not part["spatial_scale"]["ask"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_subset_of_several_types_is_named_after_them():
    code = r"""
        const src = require("fs").readFileSync(process.argv[1], "utf8");
        const cut = src.slice(src.indexOf("        function nameOf(expr, id) {"), src.indexOf("        /** A subset nobody named follows"));
        const nameOf = new Function("F", "gated", "S", cut + "return nameOf;")(() => ({ words: () => "x".repeat(60) }), () => null, { nodes: [] });
        const kinds = (...v) => nameOf({ all: [{ obs: "cell_type", in: v }] }, "n");
        console.log(JSON.stringify([kinds("B cell"), kinds("B cell", "T cell"), kinds("B cell", "Macrophage", "T cell"),
            kinds("Dendritic cell", "Endothelial cell", "Macrophage", "T cell")]));
    """
    done = subprocess.run(["node", "-e", code, str(STATIC / "scimapSubsetSheet.js")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == ["B cell", "B cell + T cell", "B cell, Macrophage, T cell", "Dendritic cell + 3 more"]


def test_a_filter_no_cell_meets_is_said_in_words():
    said = errors.translate(ValueError("No cell meets {\"Area\": {\"min\": 5000.0}}; nothing to keep. 'Area' keeps no cell on its own."))
    assert said.message == "No cell meets this filter. Change a condition or take one out." and said.code == "invalid_input"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
@pytest.mark.parametrize("kept, posted", [([0, 0], 0), ([0, 7], 1), ([7, 7], 1)])
def test_a_subset_of_no_cells_is_not_used_for_analysis(kept, posted):
    """Counted again before it is refused: the count on screen may be of the filter before."""
    code = r"""
        const src = require("fs").readFileSync(process.argv[1], "utf8"), [then, now] = JSON.parse(process.argv[2]);
        const cut = src.slice(src.indexOf("        async function use(id, o) {"), src.indexOf("            const before = ws.dataCurrent", src.indexOf("async function use(id, o)")));
        const S = { counts: { nodes: { n: { kept: then } } } }, said = [];
        const use = new Function("find", "pathOf", "ws", "flush", "S", "evaluate", cut + "return 'goes on'; } return use;")(
            () => ({ name: "Big", expr: {} }), () => [], { toast: (t) => said.push(t) }, async () => {}, S,
            async () => { S.counts.nodes.n.kept = now; });
        use("n").then((r) => console.log(JSON.stringify([r ? 1 : 0, said])));
    """
    done = subprocess.run(["node", "-e", code, str(STATIC / "scimapSubsetSheet.js"), json.dumps(kept)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    went, said = json.loads(done.stdout)
    assert went == posted and said == ([] if posted else ["No cell meets the filter of Big: change it first."])


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_number_in_a_filter_reads_the_same_on_the_page_and_in_a_step():
    values = [5.459, 7.0, 0.01234, 1234.5678, 0, -0.5]
    src = (STATIC / "scimapSubsetFilter.js").read_text()
    line = next(x for x in src.splitlines() if "num = (" in x or "function num(" in x)
    code = "let %s; console.log(JSON.stringify(%s.map((v) => String(num(v)))))" % (
        line.strip().removeprefix("const ").rstrip(";"), json.dumps(values)) if "function" not in line else None
    if code is None:
        cut = src[src.index("function num("):]
        code = cut[:cut.index("\n        }") + 10] + "; console.log(JSON.stringify(%s.map((v) => String(num(v)))))" % json.dumps(values)
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [subsets._number(v) for v in values]


def test_a_comparison_with_no_difference_says_it_once_and_names_the_largest():
    said = story._nothing_clear({"groups": ["a", "b", "c"], "strong": "No difference between the groups passes",
                                 "rest": ": of 363 pairs, none has an adjusted p below 0.05. That does not show they are alike. The "
                                         "largest: CD8a toward CD31, mean score 0.0755 higher in A vs B (the furthest; 7 vs 4 patients)."})
    assert (said["title"], said["detail"]) == ("No clear difference",
                                               "The largest: CD8a toward CD31, mean score 0.0755 higher in A vs B.")
    assert story._nothing_clear({"strong": "B cells 1.2x higher in A"})["detail"].startswith("The largest: B cells 1.2")
    assert story._nothing_clear({"strong": "No difference passes", "rest": "."})["detail"] == ""


def test_polarization_is_told_by_its_test_across_patients_not_by_one_image():
    """"CRC 23 is higher in all. 1 higher, across 344876 images" was read off its table of single images."""
    body = {"headline": {"strong": "CD163 points away from CD8a", "rest": " (24 patients)."}, "tested": True,
            "contract": {"n": 344876, "tested": 1, "across": {"n": 33, "unit": "patient"}},
            "pairs": [{"marker": "CD163", "toward": "CD8a", "group": "all", "effect": -0.024, "p_adjusted": 0.01,
                       "n_replicates": 24, "images": 32}],
            "table": {"columns": [{"key": k} for k in ("image", "marker", "toward", "group", "effect", "p", "padj")],
                      "rows": [["CRC_23", "CD45", "CD8a", "all", 1.0, 0.001, 0.01]]}}
    (row,) = questions.tested_rows("polarization", body)
    assert (row["label"], row["n"], row["unit"], row["q"]) == ("CD163 toward CD8a", 24, "patient", 0.01)
    assert questions._size(row) == "mean score -0.024" and story.line("polarization", body) is None


def test_the_tissue_map_keeps_the_cells_the_image_overlay_starts_without():
    """Outside the zone starts off over the image only: left off on the plain map, the tissue had no shape."""
    import json as js
    import re
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    source = (Path(__file__).parents[1] / "static" / "scimapEmbed.js").read_text(encoding="utf-8")
    method = re.search(r"\n        hiddenSet\(\) \{.*?\n        \}", source, re.S).group(0)
    out = subprocess.run([node, "-e", "class E { constructor() { this.state = {column: 'zone'}; this.hidden = new Map();"
                          "this.colorMeta = {column: 'zone', categories: ['A', 'outside'], quiet: ['outside']}; this.over = true; }"
                          "showsImage() { return this.over; }" + method + "}"
                          "const e = new E(); const a = [...e.hiddenSet()]; e.over = false; const b = [...e.hiddenSet()];"
                          "e.hiddenSet().add(0); e.over = true; console.log(JSON.stringify([a, b, [...e.hiddenSet()]]));"],
                         capture_output=True, text=True, check=True)
    assert js.loads(out.stdout) == [[1], [], [1]]


def test_all_cells_is_no_cell_type_in_a_test(monkeypatch):
    from plexora.plugins.scimap.server import tools

    work = {"image_column": "imageid"}
    monkeypatch.setattr(tools.units, "scale", lambda document, work: {"microns_per_unit": 0.5})
    for has in (True, False):
        monkeypatch.setattr(tools, "install_has", lambda key, name, has=has: has)
        call = tools._density_call({"id": "nb"}, work, "celltypes", "made")
        assert call["kwargs"].get("includeTotal", True) is (not has)


def test_names_of_many_images_stand_upright():
    from plexora.plugins.scimap.server import figures

    def angle(n):
        names = [f"CRC_{i:02d}" for i in range(n)]
        return figures._axis({"tickmode": "array", "tickvals": list(range(n)), "ticktext": names, "tickangle": -45}, False)["tickangle"]

    assert angle(43) == -90 and angle(12) == -45


def test_the_strongest_named_is_the_first_of_the_table():
    """Several corrected p values tie: the p itself decides, as the table's order does."""
    from plexora.plugins.scimap.server import headlines

    rows = [{"feature": "CD8 T cell", "hazardRatio": 0.42, "ci_low": 0.22, "ci_high": 0.81, "pval": 0.0096, "pval_adj": 0.064},
            {"feature": "B cell", "hazardRatio": 0.36, "ci_low": 0.14, "ci_high": 0.9, "pval": 0.029, "pval_adj": 0.064}]
    said = headlines.survival(rows, {"nSamples": 33, "nEvents": 23})["headline"]
    assert "The strongest: Higher CD8 T cell" in said["rest"] or "CD8 T cell" in said["rest"]
    assert "B cell" not in said["rest"]
