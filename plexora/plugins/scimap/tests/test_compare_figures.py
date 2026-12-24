"""Compare groups' plots agree with its headline and can be read (2026-12-24).

- With nothing picked, the Samples view shows the feature the headline leads with; the title, the picker and the call
  name the same one, and the picker lists them in the headline's order.
- A sample's dot is large, each group has a median line, a share reads in percent, a pair against chance.
- A forest's dots show whether they pass or not, its rows are named whole and never read as numbers.
- With two groups the axis says which way is which.
"""
import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import adapter, comparefigs, figures, headlines, install, results, tools, views

IMAGES = [f"{arm}{i}" for arm in ("ctrl", "trt") for i in range(4)]
SOURCE = "neighborhoods_r92_n4"


@pytest.fixture(scope="module")
def table(tmp_path_factory):
    """Neighborhood 3 changes most; 0 barely."""
    rng = np.random.default_rng(1)
    frames = []
    for img in IMAGES:
        p = np.array([.4, .3, .2, .1] if img.startswith("ctrl") else [.4, .2, .05, .35]) * np.exp(rng.normal(0, .05, 4))
        frames.append(pd.DataFrame({SOURCE: rng.choice(list("0123"), 600, p=p / p.sum()), "imageid": img,
                                    "condition": img[:-1]}))
    obs = pd.concat(frames, ignore_index=True).astype("category")
    obs.index = [f"c{i}" for i in range(len(obs))]
    path = tmp_path_factory.mktemp("compare") / "t.h5ad"
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["m"])).write_h5ad(path)
    return path


@pytest.fixture
def ran(table, monkeypatch):
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {i: {"condition": i[:-1]} for i in IMAGES})
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["condition"])
    work = {"exists": True, "path": str(table), "images": IMAGES, "image_column": "imageid", "uns": [],
            "columns": [{"name": SOURCE, "n": 4, "kind": "category", "categories": list("0123")},
                        {"name": "condition", "n": 2, "kind": "category", "categories": ["ctrl", "trt"]}]}
    eff = tools.effective("compare", {"by": "condition", "what": "composition", "source": SOURCE,
                                      "reference": "ctrl"}, work, {"cells": []}, "c1")
    for call in [*eff.get("before", ()), eff]:
        adapter.execute(table, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return eff, work, results.summarize("compare", eff, table, work)


def test_the_samples_open_on_the_headlines_lead(ran, table):
    eff, work, body = ran
    ranked = [r[0] for r in body["table"]["rows"]]
    c = views.context("compare", eff, work)
    view = views.find("compare", "samples", c)
    spec = views.spec("compare", view, c, {})
    assert body["headline"]["strong"].startswith(f"Neighborhood {ranked[0]}: ")
    assert spec["kwargs"]["feature"] == ranked[0] == views.defaults(view, c)["feature"]
    assert spec["title"] == f"Share of neighborhood {ranked[0]} in each sample"
    assert c.features == ranked and ranked != sorted(ranked)
    picked = views.spec("compare", view, c, {"feature": "0"})
    assert picked["kwargs"]["feature"] == "0" and "neighborhood 0" in picked["title"]
    assert views._one_said(c) == "Neighborhood"


def test_a_samples_plot_shows_every_dot_and_the_median(ran, table):
    eff, work, _body = ran
    drawn = figures.draw("compare", eff, table, work, "samples", {})
    fig = drawn["figure"]
    boxes = [t for t in fig["data"] if t["type"] == "box"]
    assert len(boxes) == 2 and all(t["marker"]["size"] == comparefigs.SAMPLE_DOT for t in boxes)
    assert all("%{text}" in t["hovertemplate"] and "%{y:.1%}" in t["hovertemplate"] for t in boxes)
    assert sorted(boxes[0]["text"]) == IMAGES[:4]
    medians = [s for s in fig["layout"]["shapes"] if s["x0"] == s["x1"]]
    for trace, line in zip(boxes, medians):
        assert line["x0"] == trace["name"] and line["y0"] == pytest.approx(np.median(figures._decode(trace["y"])))
    assert fig["layout"]["yaxis"]["tickformat"].endswith("%")
    assert fig["layout"]["yaxis"]["title"]["text"] == "Share of cells"


def test_a_forest_names_its_rows_and_says_which_way_is_which(ran, table):
    eff, work, body = ran
    fig = figures.draw("compare", eff, table, work, "forest", {})["figure"]
    trace, axis = fig["data"][0], fig["layout"]["yaxis"]
    assert axis["type"] == "category" and axis["ticktext"] == [r[0] for r in body["table"]["rows"]]
    colors = [str(v).lower() for v in trace["marker"]["color"]]
    assert comparefigs.PALE not in colors and trace["marker"]["size"] == comparefigs.FOREST_DOT
    title = fig["layout"]["xaxis"]["title"]["text"]
    assert title.startswith("← less in trt") and title.endswith("more in trt →") and "Log2 share ratio" in title
    volcano = figures.draw("compare", eff, table, work, "volcano", {})["figure"]["layout"]
    assert volcano["xaxis"]["title"]["text"].startswith("← less in trt")
    assert volcano["yaxis"]["title"]["text"] == "−log10 adjusted p"


@pytest.mark.parametrize("view", ["forest", "samples", "volcano"])
def test_the_file_reads_as_the_page(ran, table, view):
    eff, work, body = ran
    blob, _name = figures.export("compare", eff, table, work, view, "svg", view=view)
    text = blob.decode("utf-8", "ignore")
    assert comparefigs.PALE not in text.lower() or view == "volcano"
    assert ("Share of cells" if view == "samples" else "less in trt") in text


def test_long_rows_are_whole_and_the_axis_takes_two_lines():
    names = ["Smooth muscle cell to Smooth muscle cell", "B cell to T cell"]
    data = [{"type": "scatter", "y": names, "x": [1, 2], "error_x": {"array": [1, 1]},
             "marker": {"color": ["#D9D9D9", "#b82531"]}}]
    layout = {"xaxis": {"title": {"text": "Log2 share ratio (95% CI)"}}}
    compare = {"kind": "forest", "ends": ("← less in A", "more in A →"), "share": True, "order": names[::-1]}
    comparefigs.restyle(data, layout, {"compare": compare, "pairs": {"tool": "distance"}})
    assert layout["yaxis"]["ticktext"] == names[::-1]      # the headline's order
    assert layout["xaxis"]["title"]["text"] == "← less in A        more in A →<br>Log2 share ratio (95% CI)"
    assert data[0]["marker"]["color"] == [comparefigs.QUIET, "#b82531"]


def test_three_groups_name_no_direction():
    said = comparefigs.effect_axis("Log2 share ratio (95% CI)", {"ends": None})
    assert said == "Log2 share ratio (95% CI)"
    assert headlines.feature_name("3", "neighborhoods_r42_n6") == "neighborhood 3"


# -- three or more groups -------------------------------------------------------

STAGES = ("Normal", "Adenoma", "Tumor")
STAGED = [f"{s[0]}{i}" for s in STAGES for i in range(6)]


@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    rng = np.random.default_rng(5)
    shares = {"N": [.4, .3, .2, .1], "A": [.4, .1, .2, .3], "T": [.15, .3, .2, .35]}
    frames = [pd.DataFrame({SOURCE: rng.choice(list("0123"), 600, p=shares[i[0]]), "imageid": i,
                            "stage": next(s for s in STAGES if s[0] == i[0])}) for i in STAGED]
    obs = pd.concat(frames, ignore_index=True).astype("category")
    obs.index = [f"c{i}" for i in range(len(obs))]
    path = tmp_path_factory.mktemp("stages") / "t.h5ad"
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["m"])).write_h5ad(path)
    return path


def _three(path, monkeypatch, reference=None):
    monkeypatch.setattr(tools, "_sample_rows",
                        lambda document: {i: {"stage": next(s for s in STAGES if s[0] == i[0])} for i in STAGED})
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["stage"])
    work = {"exists": True, "path": str(path), "images": STAGED, "image_column": "imageid", "uns": [],
            "columns": [{"name": SOURCE, "n": 4, "kind": "category", "categories": list("0123")},
                        {"name": "stage", "n": 3, "kind": "category", "categories": list(STAGES)}]}
    params = {"by": "stage", "what": "composition", "source": SOURCE, **({"reference": reference} if reference else {})}
    eff = tools.effective("compare", params, work, {"cells": []}, "c1")
    for call in [*eff.get("before", ()), eff]:
        adapter.execute(path, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return eff, work, results.summarize("compare", eff, path, work)


def test_each_row_names_its_own_group(staged, monkeypatch):
    """Each group tested against the baseline: a row is one of them, never the first group of the list."""
    eff, work, body = _three(staged, monkeypatch, "Normal")
    keys = [c["key"] for c in body["table"]["columns"]]
    rows = [dict(zip(keys, r)) for r in body["table"]["rows"]]
    assert {r["group"] for r in rows} == {"Adenoma", "Tumor"} and len(rows) == 8
    said = headlines.text(body["headline"])
    assert f"in {rows[0]['group']} vs Normal" in said and "of 8 comparisons" in said
    assert "one test" not in said


def test_one_test_of_every_group_says_so(staged, monkeypatch):
    eff, work, body = _three(staged, monkeypatch)
    said = headlines.text(body["headline"])
    assert "the group furthest from Adenoma" in said and "one test of all 3 groups" in said
    c = views.context("compare", eff, work)
    forest = views.spec("compare", views.find("compare", "forest", c), c, {})
    assert forest["title"].endswith(": the group furthest from Adenoma")
    layout = figures.draw("compare", eff, staged, work, "forest", {})["figure"]["layout"]
    assert layout["xaxis"]["title"]["text"] == "Log2 share ratio, against Adenoma (95% CI)"
    keys = [k["key"] for k in body["table"]["columns"]]
    named = {r[0]: dict(zip(keys, r))["group"] for r in body["table"]["rows"]}
    for value, text in zip(layout["yaxis"]["tickvals"], layout["yaxis"]["ticktext"]):
        feature, group = value.split(" in ")
        assert named[feature] == group and group in text and "<span" in text


def test_a_pro_without_the_heatmap_keeps_the_views_it_had(staged, monkeypatch):
    monkeypatch.setattr(install, "has_kind", lambda key, kind: False)
    eff, work, _body = _three(staged, monkeypatch, "Normal")
    c = views.context("compare", eff, work)
    ids = [v.id for v in views.offered("compare", c)]
    assert "groups" not in ids and "volcano" in ids
    assert views.default_panels("compare", c)[0]["view"] == "forest"


@pytest.mark.parametrize("reference", [None, "Normal"])
def test_by_group_opens_first_with_three_groups(staged, monkeypatch, reference):
    if not install.has_kind("pl.compareGroups", "groups"):
        pytest.skip("this SCIMAP Pro draws no By group heatmap")
    eff, work, body = _three(staged, monkeypatch, reference)
    c = views.context("compare", eff, work)
    ids = [v.id for v in views.offered("compare", c)]
    assert ids == ["groups", "forest", "samples", "table"]          # a volcano is of two groups
    assert [p["view"] for p in views.default_panels("compare", c)] == ["groups"]
    c.features = [str(i) for i in range(200)]
    assert [p["view"] for p in views.default_panels("compare", c)] == ["groups"]
    drawn = figures.draw("compare", eff, staged, work, "groups", {})
    assert not drawn.get("error") and drawn["title"].endswith(f"each group against {reference or 'Adenoma'}")
    data, layout = drawn["figure"]["data"], drawn["figure"]["layout"]
    main = next(t for t in data if t["type"] == "heatmap" and t.get("hovertemplate"))
    assert set(layout["xaxis"]["ticktext"]) == set(STAGES) - {reference or "Adenoma"}
    assert main["colorbar"]["title"]["text"] == f"Log2 share ratio<br>against {reference or 'Adenoma'}"
    keys = " ".join(str(t.get("name")) for t in data)
    assert "Adjusted p" in keys and "FDR" not in keys
    starred = [t for t in layout["yaxis"]["ticktext"] if t.endswith(" *")]
    assert bool(starred) == (reference is None)
    blob, _name = figures.export("compare", eff, staged, work, "groups", "svg", view="groups")
    assert "against " in blob.decode("utf-8", "ignore")


def test_two_groups_have_no_by_group(ran):
    eff, work, _body = ran
    c = views.context("compare", eff, work)
    assert "groups" not in [v.id for v in views.offered("compare", c)] and c.versus == "trt"
