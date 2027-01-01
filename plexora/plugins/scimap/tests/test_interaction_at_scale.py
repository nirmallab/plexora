"""Cell-cell interaction with many images and cell types, and its comparison between groups (2026-12-25).

- By image shows the pairs furthest from chance, half together and half apart, with the images group by group; 40 cell
  types are 820 pairs and 300 images in name order show nothing.
- Across radii shows the leading pairs by name, in µm, with the step's own radius among them, and reads them against
  the exact mean of all shuffles when there are several images.
- Compare groups can be asked about named pairs only, and says when a pair's difference may be one type's numbers.
"""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import time

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import adapter, figures, headlines, install, results, tools, views

STATIC = Path(__file__).resolve().parents[1] / "static"
IMAGES = [f"{arm}{i}" for i in range(5) for arm in ("ctrl", "trt")]  # the groups alternate by name order
KINDS = ["B cell", "CD8 T cell", "Endothelial", "Macrophage", "Stroma", "Tumor", "Unknown"]
PX = 0.5


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Ten images, tumor on the left. B cells sit in one patch beside the CD8 T cells; the treated images hold three
    times the CD8 T cells."""
    rng = np.random.default_rng(0)
    frames = []
    for img in IMAGES:
        n = 180 if img.startswith("trt") else 60
        parts = [("Tumor", [0, 0], [400, 1000], 400), ("Stroma", [400, 0], [1000, 1000], 400),
                 ("CD8 T cell", [500, 300], [900, 700], n), ("B cell", [600, 400], [800, 600], 80),
                 ("Macrophage", [0, 0], [1000, 1000], 120), ("Endothelial", [400, 0], [1000, 1000], 60),
                 ("Unknown", [0, 0], [1000, 1000], 60)]
        xy = np.concatenate([rng.uniform(lo, hi, (k, 2)) for _n, lo, hi, k in parts])
        frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": img,
                                    "arm": img[:-1], "ct": np.repeat([p[0] for p in parts], [p[3] for p in parts])}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs = obs.astype({"ct": "category", "imageid": "category", "arm": "category"})
    path = tmp_path_factory.mktemp("scale") / "t.h5ad"
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["m"])).write_h5ad(path)
    return path


def _work(path):
    return {"exists": True, "path": str(path), "images": sorted(IMAGES), "image_column": "imageid",
            "uns": list(ad.read_h5ad(path, backed="r").uns), "layers": ["X"], "raw": False, "markers": ["m"],
            "data_mode": "imaging", "microns_per_unit": PX,
            "columns": [{"name": "imageid", "kind": "category", "n": len(IMAGES), "categories": sorted(IMAGES)},
                        {"name": "ct", "kind": "category", "n": len(KINDS), "categories": KINDS},
                        {"name": "arm", "kind": "category", "n": 2, "categories": ["ctrl", "trt"]},
                        {"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}]}


@pytest.fixture
def step(tissue, monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {
        "ct": "labels", "arm": "samples", **{k[:-8]: "result" for k in work["uns"] if k.endswith("_samples")}})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {i: {"arm": i[:-1]} for i in IMAGES})
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["arm"])
    eff = tools.effective("interaction", {"source": "ct", "radius": 60, "permutations": 30}, _work(tissue),
                          {"cells": []}, "c1")
    if eff["label"] not in _work(tissue)["uns"]:
        adapter.execute(str(tissue), eff["key"], eff["kwargs"], label=eff["label"])
    return eff, _work(tissue)


def _needs(name, key="pl.spatialCooccurrence"):
    if not install.has_param(key, name):
        pytest.skip(f"this SCIMAP Pro has no {key}({name}=)")


# -- which pairs lead ----------------------------------------------------------------------------------------


def test_the_leading_pairs_are_half_together_and_half_apart_and_never_unknown(step):
    eff, work = step
    ranked = results.interaction_ranked(work["path"], eff["label"])
    assert not any("Unknown" in row[:2] for row in ranked)
    assert [r[2] for r in ranked] == sorted((r[2] for r in ranked), reverse=True)
    assert len({frozenset(r[:2]) for r in ranked}) == len(ranked) == 21  # a pair and its mirror are one
    lead = results.leading_pairs(ranked, 4)
    assert ("B cell", "CD8 T cell") == lead[0] and len(lead) == 4 and all(a != b for a, b in lead)
    score = {r[:2]: r[2] for r in ranked}
    assert score[lead[1]] > 0 > score[lead[2]] and score[lead[-1]] == min(score[p] for p in score if p[0] != p[1])


def test_the_places_one_side_cannot_fill_go_to_the_other():
    ranked = [("a", "b", 2.0, 9), ("a", "c", 1.0, 9), ("b", "c", 0.5, 9), ("c", "d", -1.0, 9), ("x", "y", 5.0, 2)]
    assert results.leading_pairs(ranked, 4) == [("a", "b"), ("a", "c"), ("b", "c"), ("c", "d")]
    assert ("x", "y") not in results.leading_pairs(ranked, 5)  # read in 2 of 9 images
    assert results.leading_pairs(ranked, 2) == [("a", "b"), ("c", "d")]
    assert results.leading_pairs(ranked, 9, ["c"]) == [("a", "c"), ("b", "c"), ("c", "d")]
    assert results.leading_pairs(ranked, 9, ["c"], ["a", "d"]) == [("a", "c"), ("c", "d")]
    assert results.leading_pairs([*ranked, ("c", "c", 3.0, 9)], 9, ["c"], ["c"]) == [("c", "c")]
    assert results.leading_pairs([], 9) == []


def test_forty_types_over_three_hundred_images_rank_quickly(monkeypatch):
    kinds, images = [f"type {i:02d}" for i in range(40)], [f"i{k:03d}" for k in range(300)]
    a, b = np.meshgrid(kinds, kinds)
    rng = np.random.default_rng(0)
    frame = pd.DataFrame({"phenotype": np.tile(a.ravel(), 300), "neighbour_phenotype": np.tile(b.ravel(), 300),
                          "image": np.repeat(images, 1600), "logRatio": rng.normal(0, 1, 480_000), "expected": 9.0})
    for c in ("phenotype", "neighbour_phenotype", "image"):
        frame[c] = frame[c].astype("category")
    monkeypatch.setattr(results, "_uns_frame", lambda path, label: frame)
    start = time.perf_counter()
    ranked = results._ranked("nowhere", 1, "x", 3.0)
    assert time.perf_counter() - start < 5 and len(ranked) == 820 and ranked[0][3] == 300


# -- By image ------------------------------------------------------------------------------------------------


def test_by_image_stands_the_images_group_by_group(step, tissue):
    _needs("groupBy")
    eff, work = step
    groups = tools.image_groups({"cells": []}, work)
    assert groups == ["arm"]
    # Nobody compared by it: a column picked from how the sample table splits is offered, never what a plot opens
    # on (a spatial plot read "by run_day" in a study of a treatment, live 2027-01-01). Each image on its own.
    assert tools.images_stood_by({"cells": []}, work) is None
    alone = figures.draw("interaction", eff, tissue, work, "byimage", {"pair_count": 6}, {"image_groups": groups, "images_by": None})
    assert alone["title"] == "Neighbors against chance, in each image"
    # A step of the notebook compares by it: that is what the images stand by.
    asked = {"cells": [{"id": "c_1", "tool": "compare", "params": {"by": "arm"}},
                       {"id": "c_2", "tool": "correct", "params": {"by": "site"}}]}
    assert tools.images_stood_by(asked, work) == "arm"
    display = {"image_groups": groups, "images_by": "arm"}
    entry = figures.draw("interaction", eff, tissue, work, "byimage", {"pair_count": 6}, display)
    assert not entry.get("error"), entry
    assert entry["title"] == "Neighbors against chance, in each image, by arm"
    assert entry["note"].startswith("6 of 21 pairs")
    heat = [t for t in entry["figure"]["data"] if t.get("type") == "heatmap"][-1]
    arms = [str(x)[:-1] for x in heat["x"]]
    assert arms == ["ctrl"] * 5 + ["trt"] * 5
    rows = [str(y) for y in heat["y"]]
    assert len(rows) == 6 and set(rows) >= {"B cell next to CD8 T cell"} and not any("Unknown" in r for r in rows)
    heads = [n["text"] for n in entry["figure"]["layout"]["annotations"] if n.get("name") == "column group"]
    assert [h.split(" ")[0] for h in heads] == ["ctrl", "trt"]
    assert "neighbour" not in json.dumps({k: v for k, v in entry.items() if k != "call"}, default=str)
    # Nothing: the images as they are named, no heads.
    plain = figures.draw("interaction", eff, tissue, work, "byimage", {"image_group": "", "pair_count": 6}, display)
    assert plain["title"] == "Neighbors against chance, in each image"
    assert not [n for n in plain["figure"]["layout"].get("annotations") or [] if n.get("name") == "column group"]


def test_a_column_with_a_group_per_image_is_no_grouping(step, monkeypatch):
    from plexora.plugins.scimap.server import install

    eff, work = step
    can = {"groupBy": True}
    real = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: can.get(name, real(key, name)))
    work["columns"].append({"name": "site", "kind": "category", "n": 13, "categories": [str(i) for i in range(13)]})
    c = views.context("interaction", eff, work, {"image_groups": ["site", "arm", "gone"]})
    assert c.image_groups == ["arm"]
    # A SCIMAP Pro that cannot group the images: the page does not offer it.
    can["groupBy"] = False
    assert views.context("interaction", eff, work, {"image_groups": ["arm"]}).image_groups == []


# -- Across radii --------------------------------------------------------------------------------------------


def test_radii_are_read_in_micrometers_and_hold_the_steps_own(step):
    eff, work = step
    c = views.context("interaction", eff, work)
    given, shown, unit = views.radii_of(c)
    assert unit == "µm" and shown == [10.0, 20.0, 30.0, 50.0, 100.0]  # 60 px is 30 µm
    assert given == [20.0, 40.0, 60.0, 100.0, 200.0]
    c.graph = {**(c.graph or {}), "radius": 80}
    assert 40.0 in views.radii_of(c)[1] and 80.0 in views.radii_of(c)[0]
    c.um_per_px = None
    given, shown, unit = views.radii_of(c)
    assert unit == "px" and given == shown == [20.0, 50.0, 80.0, 100.0, 200.0]


def _numbers(values):
    """A trace's numbers, plain or packed as plotly packs an array."""
    if isinstance(values, dict):
        return np.frombuffer(base64.b64decode(values["bdata"]), dtype=values["dtype"]).tolist()
    return list(values or ())


def test_across_radii_names_its_curves_and_marks_the_step(step, tissue):
    eff, work = step
    call = figures.compute_call("interaction", eff, work)
    assert call["kwargs"]["nPerms"] == (0 if install.exact_chance() else 30)
    assert "(10, 20, 30, 50, 100 µm)" in figures.compute_text(call)
    figures._computed.clear()
    made = figures.computed("r_scale", "interaction", eff, tissue, work)
    entry = figures.draw("interaction", eff, tissue, work, "radii", {"pair_count": 4}, data=made)
    assert not entry.get("error"), entry
    layout = entry["figure"]["layout"]
    assert layout["xaxis"]["title"]["text"] == "Radius (µm)" and "this step" in json.dumps(layout)
    named = [t for t in entry["figure"]["data"] if t.get("name") and _numbers(t.get("x")) == [10, 20, 30, 50, 100]]
    assert len(named) == 4
    assert entry["note"].startswith("4 of 21 pairs") and "0 is chance" in entry["note"]
    if install.has_param("pl.spatialCooccurrence", "groupBy"):
        assert "B cell next to CD8 T cell" in {t["name"] for t in named}


def test_one_image_keeps_the_steps_own_shuffles(step):
    eff, work = step
    one = {**work, "images": ["ctrl0"], "columns": [{**c, "n": 1, "categories": ["ctrl0"]} if c["name"] == "imageid"
                                                    else c for c in work["columns"]]}
    assert figures.compute_call("interaction", eff, one)["kwargs"]["nPerms"] == 30


# -- Compare groups: named pairs, and a type's numbers -------------------------------------------------------


def _document(eff):
    return {"cells": [{"id": "c_i", "tool": "interaction", "run": {"status": "done", "effective": {
        "label": eff["label"], "inputs": {"source": "ct"}}}}]}


def _compare(step, tissue, **params):
    eff, work = step
    made = tools.effective("compare", {"by": "arm", "what": "result", "result": eff["label"], "reference": "ctrl",
                                       **params}, work, _document(eff), "c2")
    for call in [*made.get("before", ()), made]:
        adapter.execute(tissue, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return made, results.summarize("compare", made, tissue, _work(tissue))


def test_named_pairs_are_the_only_ones_tested(step, tissue):
    _needs("features", "tl.compareGroups")
    made, body = _compare(step, tissue, pair_a=["Tumor"], pair_b=["CD8 T cell", "Macrophage"])
    assert sorted(map(lambda p: sorted(p.split("::")), made["kwargs"]["features"])) == \
        [["CD8 T cell", "Tumor"], ["Macrophage", "Tumor"]]
    assert {r[0] for r in body["table"]["rows"]} == {"CD8 T cell next to Tumor", "Macrophage next to Tumor"}
    whole = _compare(step, tissue)[0]
    assert "features" not in whole["kwargs"] and whole["label"] != made["label"]
    # One side alone: every pair with it. Either side may hold it.
    eff, work = step
    for side in ("pair_a", "pair_b"):
        found = tools.chosen_pairs({side: ["B cell"]}, eff["label"], work)
        assert len(found) == len(KINDS) and all("B cell" in p.split("::") for p in found)
    assert tools.chosen_pairs({}, eff["label"], work) is None
    with pytest.raises(ValueError, match="No pair between Nobody"):
        tools.chosen_pairs({"pair_a": ["Nobody"]}, eff["label"], work)


def test_the_pair_fields_show_for_a_spatial_result_only(step):
    eff, work = step
    fields = tools.TOOLS["compare"]["fields"]
    field = next(f for f in fields if f["name"] == "pair_a")
    assert tools._shows(field, {"what": "result", "result": eff["label"]}, fields, work) == \
        install.has_param("tl.compareGroups", "features")
    assert not tools._shows(field, {"what": "composition"}, fields, work)
    assert tools.result_kinds(_document(eff), eff["label"]) == "ct"
    assert tools.result_kinds({"cells": []}, eff["label"]) is None


def _records(**lead):
    return [{"feature": "CD8 T cell next to CD8 T cell", "share_of": "CD8 T cell", "share_rho": -0.6,
             "share_shift": 5.2, "effect": -0.8, "group": "dMMR", **lead}, {"feature": "A next to B"}]


@pytest.mark.parametrize("flagged, said", [
    (["CD8 T cell::CD8 T cell"], ["Check the numbers first: CD8 T cells make up 5.2 points more"]),
    (["CD8 T cell::CD8 T cell", "A::B"], ["Check the numbers first", "1 other pair follows a cell type's share"]),
    (["A::B"], ["How common the cell types are is not likely to give the leading pair's difference; it could give that of 1 other"]),
    ([], [])])
def test_a_difference_a_types_numbers_would_make_is_said(flagged, said):
    params = {"abundanceConfound": {"flagged": flagged}, "groups": ["dMMR", "pMMR"], "reference": "pMMR"}
    notes = headlines.abundance_notes(_records(), params, {"tool": "interaction"})
    assert [n["kind"] for n in notes] == ["caveat"] * len(said)
    for note, words in zip(notes, said):
        assert note["text"].startswith(words)
    if flagged[:1] == ["CD8 T cell::CD8 T cell"]:
        assert "in dMMR" in notes[0]["text"] and "score falls as they become more common" in notes[0]["text"]


def test_an_older_result_has_no_note_and_no_follows():
    assert headlines.abundance_notes([{"feature": "A next to B"}], {}, {}) == []
    assert results._follows({"share_rho": None}) == "" and results._follows({"share_of": "T", "share_rho": 0.3}) == ""
    assert results._follows({"share_of": "T", "share_rho": -0.67}) == "T (−0.67)"


# -- the page ------------------------------------------------------------------------------------------------


def _function(name, module):
    """One function of a page module, as it is written there."""
    source = (STATIC / module).read_text(encoding="utf-8")
    start = source.index(f"    function {name}(")
    return source[start:source.index("\n    }\n", start) + 7]


def _page(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_a_by_image_row_opens_its_pair_from_either_spelling():
    got = _page('const control = () => ({ choices: ["*", "T", "T-reg", "B cell"] });\n'
                + _function("rowPair", "scimapViews.js") + """
const view = { actions: [{ pair: "row" }] };
const read = (y) => rowPair({}, view, { y, x: 7 });
process.stdout.write(JSON.stringify([read("T next to B cell"), read("T-reg-B cell"), read("T-T-reg"), read("T next to me"),
    rowPair({}, { actions: [] }, { y: "T next to B cell" })]));""")
    assert got == [{"from": "T", "to": "B cell", "image": "7"}, {"from": "T-reg", "to": "B cell", "image": "7"},
                   {"from": "T", "to": "T-reg", "image": "7"}, None, None]


def test_between_offers_the_types_of_the_result_chosen():
    got = _page("const stainsOf = () => new Set();\n" + _function("categoryItems", "scimapCells.js") + """
const field = { name: "pair_a", kind: "categories", of: "@result" };
const cell = { choices: { result: ["old", "new"] }, pair_kinds: { old: ["B"], new: ["B", "T"] } };
const read = (values, c) => categoryItems(field, { ...cell, ...c }, { work: { columns: [] } }, values);
process.stdout.write(JSON.stringify([read({}), read({ result: "old" }), read({}, { pair_kinds: undefined })]));""")
    assert got == [["B", "T"], ["B"], []]


def test_a_figures_gray_is_spelled_as_the_page_spells_it():
    """SCIMAP Pro's line under a plot says "grey"; the page, its guides and its other notes say "gray"."""
    from plexora.plugins.scimap.server import figures

    drawn = {"layout": {"title": {"subtitle": {"text": "11 x 11 pairs; grey squares did not pass the cut"}}}}
    assert figures._subtitle(drawn) == "11 x 11 pairs; gray squares did not pass the cut"
    assert figures._american("Grey, greyed, Greyson") == "Gray, grayed, Greyson"


def test_clustered_reorders_both_axes_of_the_half_matrix(step, tissue):
    """The Order control did nothing on the half matrix: dozens of types stayed by name. The page and the axis it
    keeps take SCIMAP Pro's one order, the pairs still over the diagonal."""
    eff, work = step
    named, sorted_ = (next(t for t in figures.draw("interaction", eff, tissue, work, "matrix", {"order": how})["figure"]["data"]
                           if t.get("type") == "heatmap" and t.get("hovertemplate")) for how in ("name", "cluster"))
    names = lambda trace, axis: [str(v).split(" (n=")[0] for v in figures._decode(trace[axis])]  # noqa: E731, SLF001
    if names(sorted_, "y") == names(named, "y"):
        pytest.skip("this SCIMAP Pro leaves the half matrix by name, or the tree agrees with the names")
    assert names(sorted_, "y") == names(sorted_, "x") and sorted(names(sorted_, "y")) == sorted(names(named, "y"))
    layout = figures.draw("interaction", eff, tissue, work, "matrix", {"order": "cluster"})["figure"]["layout"]
    assert layout["yaxis"].get("autorange") == "reversed"


def test_a_long_by_group_names_its_groups_over_the_squares():
    """66 pairs over three groups are taller than the window: the names under them were off the screen."""
    from plexora.plugins.scimap.server import comparefigs

    def drawn(n):
        rows = [f"Pair {i}" for i in range(n)]
        data = [{"type": "heatmap", "hovertemplate": "%{z}", "y": rows, "x": ["B", "C"], "z": [[0.1, 0.2]] * n}]
        layout = {}
        comparefigs._groups(data, layout, {"share": False, "baseline": "A", "ends": None}, None)
        return layout["xaxis"].get("side")
    assert drawn(66) == "top" and drawn(5) is None


def test_leave_one_out_says_when_the_rows_shown_all_hold():
    """Its title counts every pair ("17 of 66 change direction"); the plot shows the surest, where none may."""
    from plexora.plugins.scimap.server import comparefigs

    def said(flips, colors):
        rows = ["a", "b"]
        data = [{"type": "scatter", "x": [1.0, 2.0], "y": rows, "error_x": {"array": [0.1, 0.1]},
                 "marker": {"color": colors}}]
        layout = {"yaxis": {"categoryarray": rows}, "xaxis": {"title": {"text": "Difference"}}}
        comparefigs._left_out(data, layout, {"kind": "left_out", "unit": "patient", "flips": flips, "ends": None,
                                             "baseline": None, "share": False, "order": rows}, None)
        return " ".join(str(a["text"]) for a in layout.get("annotations") or [])
    assert "The 2 surest keep their direction" in said(17, ["#4a5262", "#4a5262"])
    assert "changes direction" in said(17, ["#bfbfbf", "#4a5262"]) and "surest" not in said(0, ["#4a5262", "#4a5262"])


def test_the_hover_card_stays_out_from_under_a_clicks_menu():
    script = (STATIC / "scimapViews.js").read_text()
    body = script[script.index("function pairHover("):]
    assert body.index('drillAnchor.classList.contains("is-open")') < body.index("card = { key")


def test_the_cells_asked_about_are_as_large_with_no_neighbor_as_with_one():
    """CD8 T cells next to tumor (2026-12-25): 130 of 153 have none near, and were specks under a pixel wide."""
    got = _page(_function("pairLift", "scimapEmbed.js") + """
const alpha = 230, about = Math.round(alpha * 0.75), n = 3344;
const rgba = new Uint8Array(4 * n).fill(Math.round(alpha * 0.45));
for (let i = 0; i < 153; i += 1) rgba[4 * i + 3] = i < 23 ? alpha : about;
const at = pairLift(rgba, n, about);
process.stdout.write(JSON.stringify([at.lift, about / 255 > at.liftAt, Math.round(alpha * 0.5) / 255 > at.liftAt]));""")
    assert got == [2, True, False]
    source = (STATIC / "scimapEmbed.js").read_text(encoding="utf-8")
    assert "const PAIR_PALE_FROM = 0.75;" in source and "const PAIR_PALE_TO = 0.45;" in source


def test_see_in_tissue_opens_the_image_of_the_square():
    """The maps draw the notebook's one current image: an action that names an image has to change it, or the
    square of one image opened another (2026-12-26)."""
    got = _page('''const shown = [], sent = [];
const window = { ScimapImagePick: { set: (v) => shown.push(v) } }, pairCardClose = () => {}, rowPair = () => null;
const inPlace = (s, v) => v, control = () => null, update = (cell, panel, patch) => sent.push(patch);
''' + _function("actionFits", "scimapViews.js") + _function("runAction", "scimapViews.js") + """
const s = { cell: { id: "c" }, catalogue: { views: [{ id: "tissue" }] } }, p = { id: "p", view: "byimage", opts: { a: 1 } };
const act = { view: "tissue", pair: true, set: { polar_toward: "y", image: "x", polar_color: { value: "toward" } } };
runAction(s, p, act, { x: "CRC_35", y: "PD-L1" });
runAction(s, p, { view: "tissue", set: { image: null } }, {});
process.stdout.write(JSON.stringify({ shown, opts: sent[0].opts, back: sent[0].back.view,
    fits: [actionFits(s, act, { x: "CRC_35", y: "PD-L1" }), actionFits(s, act, { y: "PD-L1" })] }));""")
    assert got == {"shown": ["CRC_35"], "back": "byimage", "fits": [True, False],
                   "opts": {"a": 1, "polar_toward": "PD-L1", "image": "CRC_35", "polar_color": "toward"}}


@pytest.mark.parametrize("view", ["matrix", "byimage", "network"])
@pytest.mark.parametrize("chosen", [{"from": "a", "to": "b"}, {"to": "b"}, {}])
def test_every_setting_a_view_sends_is_one_the_function_takes(step, view, chosen):
    """From and To were sent under a spelling SCIMAP Pro does not have, and every plot with a To failed."""
    import inspect

    import scimappro as sm

    taken = set(inspect.signature(sm.pl.spatialCooccurrence).parameters)
    c = views.context("interaction", *step)
    sent = views.find("interaction", view).kw(c, chosen)
    assert set(sent) <= taken, set(sent) - taken
