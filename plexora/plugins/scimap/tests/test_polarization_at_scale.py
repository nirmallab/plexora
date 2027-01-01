"""Cell polarization over many images (2026-12-26).

- The headline leads with a pair that passes the step's test across images, and says how many do.
- A marker that points one way whatever the neighbor is named as that, not as a partner.
- The shared-direction note counts the images of each marker; one line per marker and image ran to a paragraph.
- By image has the images as columns, standing group by group.
"""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import headlines, install, reading, results, views

IMAGES = [f"s{i:03d}" for i in range(200)]


def _across(rows, n=33, reach=True):
    return {"n": n, "unit": "patient", "min_p": 2e-10 if reach else 0.25, "can_reach_alpha": reach,
            "n_tested": len(rows),
            "rows": {k: {"p_adjusted": p, "n": n, "effect": e} for k, (e, p) in rows.items()}}


def _lead(rows, across):
    lead = [{"marker": m, "toward": t, "group": g, "effect": e, "cells": 900, "blocks": 90, "images": 43,
             "passed": 1, "p_adjusted": p, "n_replicates": 33} for (m, t, g), (e, p) in rows.items() if g == "all"]
    return headlines.polarization(lead, images=43, tested=9000, across=across)


def test_the_headline_leads_with_a_pair_that_passes_across_patients():
    rows = {("A", "B", "all"): (0.09, 0.4), ("CD163", "CD45", "all"): (-0.02, 0.0013),
            ("E", "F", "Tumor"): (0.05, 0.01)}
    made = _lead(rows, _across(rows))
    said = made["headline"]["strong"] + made["headline"]["rest"]
    assert said.startswith("CD163 points away from the cells carrying CD45 (mean score -0.020 over 43 images; "
                           "adjusted p 0.0013 across 33 patients).")
    assert "2 of 3 tested pairs pass" in said
    assert made["contract"]["p_read"] is True and made["contract"]["marker"] == "CD163"
    assert "not across" not in made["notes"][0]["text"] and "33 patients" in made["notes"][0]["text"]


def test_no_pass_too_few_and_no_test_are_said_apart():
    none = {("A", "B", "all"): (0.09, 0.4)}
    assert "none of 1 tested pairs passes" in _lead(none, _across(none))["headline"]["rest"]
    inside = {("A", "B", "all"): (0.09, 0.4), ("E", "F", "Tumor"): (0.05, 0.01)}
    assert "1 pair within one cell type passes" in _lead(inside, _across(inside))["headline"]["rest"]
    few = _lead(none, _across(none, n=3, reach=False))
    assert "cannot reach p < 0.05" in few["headline"]["rest"] and few["contract"]["p_read"] is False
    without = _lead(none, None)
    assert "open One image for its p-values" in without["headline"]["rest"]
    assert without["notes"][0]["text"] == headlines.POLAR_UNIT


def test_a_marker_that_points_one_way_at_everything_is_named_as_that():
    edge = {("Pan-CK", f"M{i}", "Epithelial"): (0.04, 0.001 if i < 5 else 0.3) for i in range(8)}
    one = {("PD-1", f"M{i}", "all"): (0.03 if i == 0 else (-1) ** i * 0.002, 0.01 if i == 0 else 0.9)
           for i in range(8)}
    note = headlines.polar_alike(_across({**edge, **one}), group_column="celltypes")
    assert note["kind"] == "warning" and "8 of the 8" in note["text"] and "PD-1" not in note["text"]
    assert headlines.polar_alike(_across(one)) is None and headlines.polar_alike(None) is None
    # Passing pairs that disagree are partners told apart, not an edge.
    mixed = {("X", f"M{i}", "all"): (0.04 * (-1) ** i, 0.001) for i in range(8)}
    assert headlines.polar_alike(_across(mixed)) is None


def test_the_shared_direction_note_counts_images(monkeypatch):
    markers = [f"M{i}" for i in range(9)]
    record = {i: {"markers": np.array(markers), "sharedDirection": np.where(np.arange(9) <= n % 9, 0.3, 0.01)}
              for n, i in enumerate(IMAGES)}
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"images": record})
    shared = results._polar_shared("x", "v")
    assert shared[0] == "M0 in 200 images" and shared[-1] == "5 more markers" and len(shared) == 5
    few = {i: record[i] for i in IMAGES[:2]}
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"images": few})
    assert results._polar_shared("x", "v")[0] == "M0 in s000 (0.30)"


def test_the_across_table_is_read_and_the_views_open_on_its_pair(monkeypatch):
    frame = pd.DataFrame([{"image": i, "marker": m, "toward": t, "group": "all", "nCells": 60, "effect": e,
                           "pval_adj": 0.5} for i in IMAGES
                          for m, t, e in (("A", "B", 0.3), ("C", "D", 0.05))])
    across = pd.DataFrame({"n": [200, 200, 2], "mean": [0.3, 0.05, 1.0], "test": ["wilcoxon"] * 2 + ["insufficient"],
                           "pval_adj": [0.6, 0.001, np.nan]}, index=["A::B::all", "C::D::all", "E::F::all"])
    monkeypatch.setattr(results, "_uns_frame", lambda path, key: across if key.endswith("_across") else frame)
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"nReplicates": 200, "canReachAlpha": True,
                                                                 "unitOfReplication": "imageid", "minP": 1e-9})
    got = results._polar_across("x", "p")
    assert got["n_tested"] == 2 and got["unit"] == "image" and got["rows"][("C", "D", "all")]["n"] == 200
    assert results.polarization_top("x", "p") == ("C", "D")


def _ctx(n):
    c = views.Ctx(tool="polarization", label="p", source="celltypes", image="imageid", images=IMAGES[:n],
                  markers=["A", "B"], columns={}, layer=None, log=None, x="X", y="Y")
    c.tested, c.features, c.towards = True, ["A", "B"], ["A", "B"]
    c.polar_images, c.top, c.top_toward, c.image_groups = IMAGES[:n], "A", "B", ["MMR", "sex"]
    return c


def test_by_image_has_the_images_as_columns_group_by_group(monkeypatch):
    monkeypatch.setattr(install, "has_param", lambda key, name: True)
    view = next(v for v in views.CATALOGUE["polarization"] if v.id == "images")
    c = _ctx(200)
    # Each image on its own until a step of the notebook compares by a column (`tools.images_stood_by`).
    assert views.defaults(view, c)["image_group"] == ""
    c.images_by = "MMR"
    o = views.defaults(view, c)
    assert o["image_group"] == "MMR" and o["polar_significant"] is False
    assert views.defaults(view, _ctx(4))["polar_significant"] is True
    one = next(v for v in views.CATALOGUE["polarization"] if v.id == "byimage")
    assert views.defaults(one, c)["polar_significant"] is False and views.defaults(one, _ctx(4))["polar_significant"]
    kw = view.kw(c, o)
    assert (kw["rows"], kw["columns"], kw["groupBy"], kw["marker"]) == ("toward", "image", "MMR", "A")
    assert view.title(c, o) == "A pointing toward the neighbors carrying each marker, in each image, by MMR"
    monkeypatch.setattr(install, "has_param", lambda key, name: name != "groupBy")
    assert "groupBy" not in view.kw(c, o)  # an older SCIMAP Pro is called as before


def test_a_title_says_gray_only_where_squares_are_gray(monkeypatch):
    monkeypatch.setattr(install, "has_param", lambda key, name: True)
    view = next(v for v in views.CATALOGUE["polarization"] if v.id == "byimage")
    c = _ctx(4)
    assert "gray: adjusted p 0.05 or more" in view.title(c, views.defaults(view, c))
    assert "gray" not in view.title(c, {"polar_significant": False})
    monkeypatch.setattr(install, "has_param", lambda key, name: False)
    assert "hatched: adjusted p 0.05 or more" in view.title(c, {})


def test_significant_only_off_reaches_scimap_pro():
    """pVal=None was dropped with the unset arguments, so SCIMAP Pro greyed at its own 0.05."""
    from plexora.plugins.scimap.server import figures

    spec = {"fn": "spatialPolarization", "kwargs": {"kind": "heatmap", "pVal": None, "group": None, "_x": 1}}
    assert figures.call_text(spec) == "sm.pl.spatialPolarization(adata, kind='heatmap', pVal=None)"
    assert figures._given("pVal", None) and not figures._given("group", None) and not figures._given("_x", 1)


@pytest.mark.parametrize("view_id, said", [("matrix", "across 33 patients"), ("images", "Each square is one image")])
def test_in_your_result_says_the_unit_of_each_view(view_id, said):
    body = {"tested": True, "toward_column": None,
            "contract": {"n_images": 43, "marker": "A", "p_read": True, "across": {"n": 33, "unit": "patient"}},
            "pairs": [{"marker": "A", "toward": "B", "effect": 0.03, "p_adjusted": 0.002, "n_replicates": 33}]}
    assert said in str(reading._polarization("polarization", view_id, body, {}, {}, "imaging"))


def test_in_your_result_reads_what_the_view_shows():
    body = {"tested": True, "toward_column": None, "group_column": "celltypes",
            "contract": {"n_images": 43, "marker": "A", "p_read": True, "across": {"n": 33, "unit": "patient"}},
            "pairs": [{"marker": "PD-1", "toward": "PD-L1", "group": "all", "effect": 0.031, "images": 17,
                       "p_adjusted": 0.17, "n_replicates": 13}],
            "passes": [{"marker": "Pan-CK", "toward": t, "group": "Epithelial", "effect": 0.04, "p_adjusted": 0.001,
                        "n_replicates": 33} for t in ("CD45", "CD4", "CD3e", "CD68")]}

    def said(view_id, **opts):
        return str(reading._polarization("polarization", view_id, body, opts, {}, "imaging"))
    assert "Pan-CK in Epithelial points toward the cells carrying CD45, CD4, CD3e and 1 more." in \
        said("groups", polar_marker="Pan-CK")
    assert "No pair of PD-1 passes" in said("groups", polar_marker="PD-1")
    assert "No pair passes" in said("matrix")  # over all cells; the ones that pass are within a type
    rose = said("rose", polar_marker="PD-1", polar_toward="PD-L1")
    assert "(mean score +0.031 over 17 images; adjusted p 0.17 across 13 patients)" in rose and "tests nothing" in rose
    assert "this image's own score" in said("byimage")


# -- Compare groups on a polarization result (2026-12-26): the pairs in words, and named before they are tested ----


POLAR = {"tool": "polarization"}


@pytest.mark.parametrize("key, said", [
    ("PD-1::PD-L1::all", "PD-1 toward PD-L1"), ("PD-1::PD-L1::CD8 T cell", "PD-1 toward PD-L1 in CD8 T cell"),
    ("PD-1::PD-L1", "PD-1 toward PD-L1"), ("PD-1::PD-L1::allergic", "PD-1 toward PD-L1 in allergic"),
    ("<b>PD-1::PD-L1::all</b><br>n = 33", "<b>PD-1 toward PD-L1</b><br>n = 33"),
    ("<b>PD-1::PD-L1::Treg</b><br>n = 33", "<b>PD-1 toward PD-L1 in Treg</b><br>n = 33")])
def test_a_polarization_pair_names_its_cells(key, said):
    """Compare groups said "CD8a toward CD45 toward Macrophage"."""
    from plexora.plugins.scimap.server import resultpairs

    assert resultpairs.name(key, POLAR) == said
    assert resultpairs.key(resultpairs.name("A::B::all", POLAR), POLAR, ["A::B::T", "A::B::all"]) == "A::B::all"
    assert resultpairs.name("Tumor::Treg", {"tool": "interaction"}) == "Tumor next to Treg"


def test_a_polarization_difference_is_said_as_a_score():
    from plexora.plugins.scimap.server import resultpairs

    assert resultpairs.effect(-0.047, POLAR) == "mean score 0.047 lower"
    assert resultpairs.interval(-0.09, 0.01, POLAR) == "-0.09 to +0.01"
    assert "less toward in dMMR" in resultpairs.axis(POLAR, "dMMR") and resultpairs.ends(POLAR)[1] == "more toward"


def _polar_document(toward=None, group="ct"):
    return {"cells": [{"id": "c_p", "tool": "polarization", "run": {"status": "done", "effective": {
        "label": "polar", "inputs": {"source": group}, "kwargs": {
            "markers": ["PD-1", "PD-L1", "CD3e"], "toward": toward, "groupBy": group}}}}]}


def test_compare_offers_a_polarization_results_markers_and_cells():
    from plexora.plugins.scimap.server import tools

    kinds = {"ct": ["T", "Tumor"]}
    markers = ["PD-1", "PD-L1", "CD3e"]
    assert tools.pair_kinds(_polar_document(), "polar", kinds) == {
        "marker": markers, "toward": markers, "in": ["All cells", "T", "Tumor"]}
    assert tools.pair_kinds(_polar_document("ct"), "polar", kinds)["toward"] == ["T", "Tumor"]
    assert tools.pair_kinds(_polar_document(group=None), "polar", kinds)["in"] == ["All cells"]
    assert tools.polar_sides(_polar_document(), "other") is None
    work = {"columns": [{"name": "ct", "categories": ["T", "Tumor"]}]}
    assert tools.compared("result", "polar", {"result": "polar"}, _polar_document(), work) == 3 * 3 * 3


def test_named_markers_are_the_only_pairs_tested(monkeypatch):
    from plexora.plugins.scimap.server import tools

    _polar_compare = [f"{a}::{b}::{g}" for a in ("PD-1", "PD-L1", "CD3e") for b in ("PD-1", "PD-L1", "CD3e")
                      if a != b for g in ("all", "T", "Tumor")]
    monkeypatch.setattr(tools, "install_has", lambda *a: True)
    monkeypatch.setattr(results, "_samples_frame", lambda *a, **k: pd.DataFrame(columns=_polar_compare))

    def chosen(**p):
        return tools.chosen_pairs(p, "polar", {"path": "x"}, "polarization")

    # One way only: PD-1 toward PD-L1 is not PD-L1 toward PD-1.
    assert chosen(polar_marker=["PD-1"], polar_toward=["PD-L1"], polar_in=["All cells"]) == ["PD-1::PD-L1::all"]
    assert len(chosen(polar_marker=["PD-1"])) == 6 and len(chosen(polar_in=["T"])) == 6
    assert chosen() is None and chosen(pair_a=["T"]) is None
    with pytest.raises(ValueError, match="Too few images could measure PD-1 toward CD20"):
        chosen(polar_marker=["PD-1"], polar_toward=["CD20"])


def test_the_form_shows_the_fields_of_the_result_chosen():
    from plexora.plugins.scimap.tests.test_interaction_at_scale import _function, _page

    got = _page("const stainsOf = () => new Set();\n" + _function("categoryItems", "scimapCells.js")
                + _function("visible", "scimapCells.js") + """
const cell = { choices: { result: ["inter", "polar"] }, choice_defaults: { result: "polar" },
    pair_kinds: { inter: ["B", "T"], polar: { marker: ["PD-1"], toward: ["PD-L1"], in: ["All cells"] } } };
const ctx = { work: { columns: [] } }, f = (name, side) => ({ name, side, of: "@result", show_if_pairs: "result" });
const read = (values) => [f("pair_a"), f("polar_marker", "marker"), f("polar_in", "in")].map((x) =>
    [visible(x, values, [], cell), categoryItems(x, cell, ctx, values)]);
process.stdout.write(JSON.stringify([read({}), read({ result: "inter" })]));""")
    assert got[0][1:] == [[True, ["PD-1"]], [True, ["All cells"]]] and got[0][0][0] is False
    assert got[1][0] == [True, ["B", "T"]] and got[1][1][0] is False and got[1][2][0] is False


def test_the_patients_behind_a_pair_are_counted_and_too_few_is_said():
    """"13 vs 20 patients" stood beside a pair 5 and 8 of them could measure, and 2 against 11 had a p."""
    params = {"groups": ["dMMR", "pMMR"], "reference": "pMMR", "nPerGroup": [5, 28], "features": ["x"],
              "unitOfReplication": "patient", "canReachAlpha": True, "minP": 0.001, "minReplicates": 3}
    few = {"feature": "PD-1 toward PD-L1", "group": "dMMR", "test": "insufficient", "nGroup": 2, "nReference": 11}
    made = headlines.compare([few], params, noun="pairs", pairs=POLAR)["headline"]
    assert made["strong"] == "PD-1 toward PD-L1: too few patients to test"
    assert made["rest"] == (" (2 dMMR and 11 pMMR patients have a value). Each group needs 3; this does not show the "
                            "groups are alike.")
    assert "Too few patients to test any of 2 chosen pairs" == \
        headlines.compare([few, few], params, noun="pairs", pairs=POLAR)["headline"]["strong"]
    done = {**few, "feature": "A toward B", "test": "mannwhitney", "nGroup": 4, "nReference": 9, "effect": 0.02,
            "ci_low": -0.1, "ci_high": 0.1, "pval": 0.5, "pval_adj": 0.5, "effect_group": "dMMR"}
    both = headlines.compare([done, few], params, noun="pairs", pairs=POLAR)
    assert "4 vs 9 patients" in both["headline"]["rest"] and "no difference shown" in both["headline"]["strong"]
    assert both["notes"][0]["text"].startswith("1 more was measured in fewer than 3 patients")


def test_a_comparison_nothing_could_be_tested_in_shows_its_samples():
    """The difference drew an empty chart and the volcano an error: the patients' own dots say why."""
    ctx = views.Ctx(tool="compare", label="cmp", source=None, image="imageid", images=["a", "b"], markers=[], columns={},
                    layer=None, log=None, x="x", y="y")
    ctx.what, ctx.pairs, ctx.left_out = "result", dict(POLAR), {"label": "x", "unit": "patient", "flips": 0}
    ids = lambda c: [v.id for v in views.CATALOGUE["compare"] if v.when(c)]  # noqa: E731
    assert ids(ctx)[0] == "forest" and "left_out" in ids(ctx)
    ctx.untested = True
    assert ids(ctx) == ["samples", "table"]


def test_the_image_overlay_shows_the_pair_it_is_asked_about():
    """The marker and what it points toward are lit with the nuclei, follow the pair, and give way to the reader's own."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    embed = Path(views.__file__).parents[1] / "static" / "scimapEmbed.js"
    script = f"""
const fs = require('fs');
globalThis.window = globalThis; globalThis.document = {{ addEventListener() {{}} }};
globalThis.ScimapDom = new Proxy({{}}, {{ get: () => () => ({{}}) }});
(0, eval)(fs.readFileSync({json.dumps(str(embed))}, 'utf8'));
const E = window.ScimapEmbed.Embed.prototype, frame = {{ channels: ['DNA', 'PD-1', 'PD-L1', 'CD45'], nuclear: 'DNA' }};
const me = Object.create(E); me.imageState = {{ channels: [] }};
const show = (marker, to) => {{ me.scatter = {{ polar: {{ marker, to }} }}; me.imageState.channels = me.imageChannels(frame); return me.imageState.channels.map((c) => c.name); }};
const out = [show('PD-1', 'PD-L1')];
me.imageState.channels = [{{ name: 'CD45', visible: true }}];
out.push(show('PD-1', 'PD-L1'), show('CD45', 'PD-1'), show('PD-1', 'CD8 T cell'));
console.log(JSON.stringify(out));
"""
    got = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr[-800:]
    assert json.loads(got.stdout) == [["DNA", "PD-L1", "PD-1"], ["CD45"], ["DNA", "PD-1", "CD45"], ["DNA", "PD-1"]]


def test_a_heatmaps_heads_and_bar_title_are_whole():
    """By image: the names over the groups' columns have room. By cell type: a long bar title takes two lines."""
    from plexora.plugins.scimap.server import figures

    def drawn(rows, title, heads=()):
        names = [f"r{i}" for i in range(rows)]
        fig = {"data": [{"type": "heatmap", "x": ["a", "b"], "y": names, "z": [[0.1, 0.2]] * rows,
                         "colorbar": {"title": {"text": title}}}],
               "layout": {"xaxis": {"type": "category"}, "yaxis": {"type": "category"}, "legend": {"x": 1.2},
                          "annotations": [{"name": "column group", "text": t} for t in heads]}}
        out = figures.restyle(fig, {"fn": "spatialPolarization", "kwargs": {}})[0]
        return out["layout"]["margin"]["t"], out["data"][0]["colorbar"]["title"]["text"], out["layout"]["legend"]["x"]

    long = "Toward (mean score), mean of 42 images"
    assert drawn(16, long, ("Left (n=12)", "Right (n=13)")) == (24, long, 0)  # the key is above the plot
    assert drawn(6, long)[1:] == ("Toward (mean score)<br>mean of 42 images", 0)


def test_by_distance_marks_where_toward_turns_to_away():
    from plexora.plugins.scimap.server import figures

    fig = {"data": [{"type": "scatter", "mode": "lines", "x": [15, 25], "y": [-0.05, 0.03]}], "layout": {}}
    shapes = figures.restyle(fig, {"fn": "spatialPolarization", "kwargs": {"kind": "distance"}})[0]["layout"]["shapes"]
    assert [(s["y0"], s["y1"], s["yref"]) for s in shapes] == [(0, 0, "y")]


def test_a_spatial_pairs_samples_count_the_ones_drawn():
    from plexora.plugins.scimap.server import figures

    fig = {"data": [{"type": "box", "y": [0.1, None, 0.3]}, {"type": "box", "y": [0.2, float("nan")]}]}
    note = "33 patients · One value per patient where the pair was measured"
    assert figures._measured_note(note, fig) == note.replace("33 patients", "3 of 33 patients", 1)
    assert figures._measured_note("3 patients · One", fig) == "3 patients · One"  # everyone has a value
    assert figures._measured_note("", fig) == "" and figures._measured_note(note, {}) == note


def test_one_pair_that_does_not_pass_is_said_as_one():
    from plexora.plugins.scimap.server.headlines import none_pass

    assert none_pass(1, "chosen pairs") == " It does not pass"
    assert none_pass(1243, "pairs") == " None of 1,243 pairs passes" and none_pass(7) == " None of 7 passes"


def test_the_heatmap_draws_measured_cells_larger():
    """The tissue map's Heatmap (2026-12-26): 377 measured cells among 3,556 were specks in the color of the rest."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node is not installed")
    source = (Path(__file__).resolve().parents[1] / "static" / "scimapEmbed.js").read_text(encoding="utf-8")
    lift = source[source.index("    function pairLift("):]
    lift = lift[:lift.index("\n    }\n") + 7]
    measured = source[source.index("const measured = "):].split("\n", 1)[0]
    script = lift + """
const out = [], alpha = 215, n = 3556;
for (const opacity of [0.9, 0.3]) {
    const at = { polarNum: () => opacity, run() { %s return measured; } }.run();
    const rgba = new Uint8Array(4 * n).fill(Math.round(alpha * 0.4)), a = Math.round(alpha * opacity);
    for (let i = 0; i < 377; i += 1) rgba[4 * i + 3] = a;
    for (let i = 377; i < 900; i += 1) rgba[4 * i + 3] = Math.round(alpha * 0.5);
    out.push(pairLift(rgba, n, at).lift);
}
console.log(JSON.stringify(out));""" % measured
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    high, low = json.loads(done.stdout)
    assert 1.8 < high < 1.9 and low == 1  # fainter than the cells they point at: nothing stands out
