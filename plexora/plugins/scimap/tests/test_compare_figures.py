"""Compare groups' plots agree with its headline and can be read (2026-12-24).

- With nothing picked, the Samples view shows the feature the headline leads with; the title, the picker and the call
  name the same one, and the picker lists them in the headline's order.
- A sample's dot is large, each group has a median line, a share reads in percent, a pair against chance.
- A forest's dots show whether they pass or not, its rows are named whole and never read as numbers.
- With two groups the axis says which way is which.
- Each test's adjusted p is on the plot, as Abundance writes it: over a bracket, beside a row, in a square; placed by
  number, since plotly reads a neighborhood named "4" as the fifth row.
"""
import dataclasses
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
    for call in [*eff.get("before", ()), eff, *eff.get("after", ())]:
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
    assert all(t["hoveron"] == "points" for t in boxes)
    assert sorted(boxes[0]["text"]) == IMAGES[:4]
    medians = [s for s in fig["layout"]["shapes"] if s["line"]["color"] == comparefigs.MEDIAN]
    assert [line["x0"] for line in medians] == [0, 1]
    for trace, line in zip(boxes, medians):
        assert line["y0"] == pytest.approx(np.median(figures._decode(trace["y"])))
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
    drawn = figures.draw("compare", eff, table, work, "volcano", {})["figure"]["data"]
    sizes = {t["marker"]["size"] for t in drawn if "markers" in str(t.get("mode"))}
    assert sizes == {comparefigs.FOREST_DOT}       # four rows: no specks beside their names
    assert 4 <= comparefigs.volcano_dot(5000) < comparefigs.volcano_dot(300) < comparefigs.volcano_dot(60) == 10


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


def test_the_axis_calls_the_interval_by_the_coverage_it_reached():
    """5 against 6 samples reach 97%: the step said "97% interval" over an axis titled "(95% CI)" (live test, 2027-01-01)."""
    compare = {"ends": None, "baseline": None, "level": 97}
    assert comparefigs.effect_axis("Shift, Hodges-Lehmann (95% CI)", compare) == "Difference (97% CI)"
    assert comparefigs.effect_axis("Difference (95% CI)", {**compare, "level": 95}) == "Difference (95% CI)"
    assert comparefigs.effect_axis("Difference (95% CI)", {**compare, "level": 0}) == "Difference (CI)", "rows that differ"
    assert comparefigs.interval_words("95% CI: %{customdata[2]}", compare) == "97% CI: %{customdata[2]}"
    fig = {"data": [{"error_x": {"array": [float("nan")]}}], "layout": {"xaxis": {"title": {"text": "Difference (90% CI)"}}}}
    figures._drawn_interval(fig)
    assert fig["layout"]["xaxis"]["title"]["text"] == "Difference", "no interval drawn, none named"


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
    for call in [*eff.get("before", ()), eff, *eff.get("after", ())]:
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
    # The interval this test reaches with these samples covers 96%: the axis says what the headline says.
    assert "96% interval" in said and layout["xaxis"]["title"]["text"] == "Log2 share ratio, against Adenoma (96% CI)"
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
    assert [i for i in ids if i not in ("pairs", "left_out")] == ["groups", "forest", "samples", "table"]  # a volcano is of two groups
    assert [p["view"] for p in views.default_panels("compare", c)] == ["groups"]
    c.features = [str(i) for i in range(200)]
    assert [p["view"] for p in views.default_panels("compare", c)] == ["groups"]
    drawn = figures.draw("compare", eff, staged, work, "groups", {})
    assert not drawn.get("error") and drawn["title"].endswith(f"each group against {reference or 'Adenoma'}")
    data, layout = drawn["figure"]["data"], drawn["figure"]["layout"]
    main = next(t for t in data if t["type"] == "heatmap" and t.get("hovertemplate"))
    assert set(layout["xaxis"]["ticktext"]) == set(STAGES) - {reference or "Adenoma"}
    assert main["colorbar"]["title"]["text"] == f"Log2 share ratio<br>against {reference or 'Adenoma'}"
    assert not any("Adjusted p" in str(t.get("name")) for t in data)
    assert "FDR" not in str(data) and "Adjusted p" in main["hovertemplate"]
    said = " ".join(a["text"] for a in layout["annotations"])
    if reference:                                       # one p a square
        assert "In each square" in said and "against Normal" in said and main["texttemplate"] == "%{text}"
        assert sum(t != "" for line in main["text"] for t in line) == 8
    else:                                               # one p a row, so no star to look up
        assert sum(a["yref"] == "y" for a in layout["annotations"]) == 4 and not any(t.endswith("*") for t in layout["yaxis"]["ticktext"])
    blob, _name = figures.export("compare", eff, staged, work, "groups", "svg", view="groups")
    assert "against " in blob.decode("utf-8", "ignore")


def test_by_group_says_what_its_squares_hold_clear_of_the_names_on_top(staged, monkeypatch):
    if not install.has_kind("pl.compareGroups", "groups"):
        pytest.skip("this SCIMAP Pro draws no By group heatmap")
    monkeypatch.setattr(comparefigs, "NAMES_ON_TOP", 1)
    eff, work, _body = _three(staged, monkeypatch, "Normal")
    layout = figures.draw("compare", eff, staged, work, "groups", {})["figure"]["layout"]
    note = next(a for a in layout["annotations"] if "In each square" in a["text"])
    assert layout["xaxis"]["side"] == "top" and (note["y"], note["yanchor"]) == (0, "top")


def test_two_groups_have_no_by_group(ran):
    eff, work, _body = ran
    c = views.context("compare", eff, work)
    assert "groups" not in [v.id for v in views.offered("compare", c)] and c.versus == "trt"


# -- the adjusted p on the plots -------------------------------------------------


def _forest_p(layout):
    """`{feature: p as drawn}` of a page's forest, each found by the row it stands on."""
    rows = layout["yaxis"]["categoryarray"]
    return {rows[a["y"]]: a["text"] for a in layout["annotations"] if a["yref"] == "y"}


def test_a_forest_writes_each_rows_own_p(ran, table):
    eff, work, _body = ran
    layout = figures.draw("compare", eff, table, work, "forest", {})["figure"]["layout"]
    stored = results.compare_tests(table, eff["label"])
    wanted = {f: comparefigs.p_said(by["trt"]).replace("<", "&lt;") for f, by in stored["rows"].items()}
    assert _forest_p(layout) == wanted and len(set(wanted.values())) > 1 and layout["margin"]["r"] >= 50


def test_the_plots_name_what_was_counted(ran):
    """Counting patients, a plot says "patient", never "sample" (2026-12-25): its note, title and axis."""
    for column, word in (("patient", "patient"), ("imageid", "sample"), ("Patient_ID", "sample"), (None, "sample")):
        assert views._counted({"kwargs": {"replicateBy": column}}) == word
    eff, work, _body = ran
    c = dataclasses.replace(views.context("compare", eff, work), counted="patient", what="expression")
    assert views._samples_title(c, {}).endswith(" in each patient")
    assert comparefigs.describe(c, "groups")["value"] == "Mean per patient"
    note = figures._pooling_note(views.find("compare", "samples", c), c, {}, {}, "33 replicates", "CD45")
    assert note == "33 patients · One value per patient, each counted once"


def test_two_groups_get_one_bracket_over_their_dots(ran, table):
    eff, work, _body = ran
    drawn = figures.draw("compare", eff, table, work, "samples", {})
    layout = drawn["figure"]["layout"]
    assert "8 samples" in drawn["note"] and "FDR" not in drawn["note"] and "p =" not in drawn["note"]
    label = next(a for a in layout["annotations"] if "adj" in a["text"])
    p = results.compare_tests(table, eff["label"])["rows"][views.context("compare", eff, work).features[0]]["trt"]
    assert label["text"] == comparefigs.p_label(p) and label["x"] == 0.5
    top = next(s for s in layout["shapes"] if s["y0"] == s["y1"] == label["y"])
    assert (top["x0"], top["x1"]) == (0, 1) and layout["yaxis"]["range"][1] > label["y"]


@pytest.mark.parametrize("groups, brackets, over", [(3, 2, 0), (4, 3, 0), (6, 0, 5)])
def test_every_group_against_the_baseline(groups, brackets, over):
    names = [f"g{i}" for i in range(groups)]
    tests = {"baseline": "g1", "omnibus": False, "by": {n: 0.01 * (i + 1) for i, n in enumerate(names) if n != "g1"}}
    drawn = comparefigs.tested_pairs(tests, names)
    assert len(drawn["brackets"]) == brackets and len(drawn["over"]) == over and drawn["all"] is None
    for level in {b[2] for b in drawn["brackets"]}:     # none through another
        spans = sorted(b[:2] for b in drawn["brackets"] if b[2] == level)
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))


def test_one_test_of_every_group_is_not_a_bracket():
    tests = {"baseline": "a", "omnibus": True, "by": {"c": 0.004}}
    drawn = comparefigs.tested_pairs(tests, ["a", "b", "c"])
    assert drawn == {"brackets": [], "over": {}, "all": 0.004, "differ": None}


def test_a_p_never_rounds_across_the_line():
    assert [comparefigs.p_said(p) for p in (0.0463, 0.04996, 0.0501, 0.0035, 0.651, 0.00001)] == \
        ["0.046", "0.04996", "0.0501", "0.0035", "0.65", "< 0.0001"]
    assert comparefigs.p_label(0.00001) == "<i>p</i><sub>adj</sub> &lt; 0.0001"


def test_groups_named_by_numbers_keep_their_own_median():
    """A group named "1" is not the second one: its line stood under another group's dots."""
    data = [{"type": "box", "name": n, "y": v} for n, v in (("2", [5.0, 5.0]), ("0", [1.0, 1.0]), ("1", [3.0, 3.0]))]
    layout = {}
    comparefigs.restyle(data, layout, {"compare": {"kind": "samples", "share": False, "value": "Mean", "tests": None}})
    assert [(s["x0"], s["y0"]) for s in layout["shapes"]] == [(0, 5.0), (1, 1.0), (2, 3.0)]


def test_labels_drawn_by_hand_show_no_p(ran, table):
    eff, work, _body = ran
    work = {**work, "_hand": True}
    for view in ("forest", "samples"):
        layout = figures.draw("compare", eff, table, work, view, {})["figure"]["layout"]
        assert not any("adj" in a["text"] for a in layout.get("annotations") or [])
        blob, _name = figures.export("compare", eff, table, work, view, "svg", view=view)
        assert "FDR" not in blob.decode("utf-8", "ignore")


def test_a_cut_label_finds_its_group():
    groups = {"Healthy donor - adjacent", "Invasive carcinoma - stage II", "Tumor"}
    assert comparefigs._group("Healthy donor …djacent\n(n=6)", groups) == "Healthy donor - adjacent"
    assert comparefigs._group("Tumor\n(n=6)", groups) == "Tumor" and comparefigs._group("Other", groups) is None


def test_each_level_of_an_adjusted_test_has_its_own_row():
    """Adjusted for site: a feature's two tests lay on one row, with nothing to say which was which."""
    data = [{"type": "scatter", "x": [1, 2], "y": ["B cell", "B cell"], "error_x": {"array": [1, 1]}, "marker": {},
             "hovertemplate": "<b>%{y}</b><br>stratum: %{customdata[0]}<br>FDR: %{customdata[1]}<br>",
             "customdata": [["left", "0.2"], ["right", "0.01"]]}]
    layout = {"height": 300}
    comparefigs.restyle(data, layout, {"compare": {"kind": "forest", "ends": None, "share": True, "tested": True}})
    assert _forest_p(layout) == {"B cell in left": "0.2", "B cell in right": "0.01"}
    assert all("<span" in t for t in layout["yaxis"]["ticktext"])


# -- every pair of groups, and leaving one sample out ---------------------------------


def _newer_pro():
    if not tools.install_has("tl.compareGroups", "pairwise"):
        pytest.skip("this SCIMAP Pro tests no pairs of groups")


def test_three_groups_test_every_pair_and_say_which_differ(staged, monkeypatch):
    _newer_pro()
    eff, work, body = _three(staged, monkeypatch)
    assert eff["kwargs"]["pairwise"] is True
    labels = [c["label"] for c in body["table"]["columns"]]
    said = {r[0]: r[labels.index("Pairs that differ")] for r in body["table"]["rows"]}
    tested = results.compare_pairs(staged, eff["label"])
    for feature, rows in tested.items():
        assert len(rows) == 3
        for a, b, p, _effect in rows:
            assert (f"{a} > {b}" in str(said[feature]) or f"{b} > {a}" in str(said[feature])) == (p < 0.05)
    c = views.context("compare", eff, work)
    assert [v.id for v in views.offered("compare", c)] == ["groups", "forest", "samples", "pairs", "left_out", "table"]
    lead = body["table"]["rows"][0][0]
    drawn = figures.draw("compare", eff, staged, work, "pairs", {})
    axis = drawn["figure"]["layout"]["yaxis"]
    assert not drawn.get("error") and f"neighborhood {lead}" in drawn["title"].lower() and len(axis["ticktext"]) == 3
    assert "the first group" in drawn["figure"]["layout"]["xaxis"]["title"]["text"]
    samples = figures.draw("compare", eff, staged, work, "samples", {})["figure"]["layout"]
    notes = [a["text"] for a in samples["annotations"] if "adj" in a["text"]]
    assert sum(t.startswith("All 3 groups") for t in notes) == 1 and len(notes) == 4      # and a bracket a pair
    for view in ("pairs", "samples"):
        blob, _name = figures.export("compare", eff, staged, work, view, "svg", view=view)
        assert b"All 3 groups" in blob or view == "pairs"


def test_a_baseline_or_two_groups_test_no_pairs(staged, ran, monkeypatch):
    assert "pairwise" not in ran[0]["kwargs"]
    eff, work, _body = _three(staged, monkeypatch, "Normal")
    assert "pairwise" not in eff["kwargs"]
    assert "pairs" not in [v.id for v in views.offered("compare", views.context("compare", eff, work))]


def test_an_older_pro_runs_the_comparison_alone(staged, monkeypatch):
    monkeypatch.setattr(tools, "install_has", lambda key, name: False)
    eff, work, _body = _three(staged, monkeypatch)
    assert "pairwise" not in eff["kwargs"] and not eff.get("after")
    ids = [v.id for v in views.offered("compare", views.context("compare", eff, work))]
    assert "pairs" not in ids and "left_out" not in ids


@pytest.mark.parametrize("n, differing, drawn, said", [
    (3, 1, 3, None),                       # every pair of three, whether it differs or not
    (5, 2, 2, "2 of 10 pairs differ"),     # past three, the ones that do
    (5, 0, 0, "none of 10 pairs differs"),
    (5, 8, 0, "8 of 10 pairs differ"),     # too many brackets to read
])
def test_the_pairs_that_get_a_bracket(n, differing, drawn, said):
    names = [f"g{i}" for i in range(n)]
    pairs = [(b, a, 0.5, 1.0) for i, a in enumerate(names) for b in names[i + 1:]]
    pairs = [(a, b, 0.01 if i < differing else p, e) for i, (a, b, p, e) in enumerate(pairs)]
    got = comparefigs.tested_pairs({"baseline": "g0", "omnibus": True, "by": {"g1": 0.004}, "pairs": pairs}, names)
    assert len(got["brackets"]) == drawn and comparefigs._of_all(got, names) == said and got["all"] == 0.004
    for level in {b[2] for b in got["brackets"]}:
        spans = sorted(b[:2] for b in got["brackets"] if b[2] == level)
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))


def test_leaving_one_out_names_the_sample_that_matters_most(ran, table):
    eff, work, _body = ran
    if not eff.get("after"):
        pytest.skip("this SCIMAP Pro orders no leave-one-out")
    step = eff["after"][0]
    assert step["key"] == "tl.leaveOneOut" and step["optional"] and step["label"] == f"{eff['label']}_loo"
    c = views.context("compare", eff, work)
    assert c.left_out["unit"] == "image" and c.left_out["passing"] and c.left_out["flips"] == 0
    drawn = figures.draw("compare", eff, table, work, "left_out", {})
    layout = drawn["figure"]["layout"]
    assert not drawn.get("error") and "without" in drawn["title"].lower()
    beside = {a["text"] for a in layout["annotations"]}
    assert beside & set(IMAGES) and not any("adj" in t for t in beside)     # a range is not a test
    assert "95% CI" not in layout["xaxis"]["title"]["text"]
    assert figures.export("compare", eff, table, work, "left_out", "svg", view="left_out")[0]


def test_leaving_one_out_is_skipped_when_it_would_take_long(monkeypatch):
    monkeypatch.setattr(tools, "install_has", lambda key, name: True)
    assert tools.leave_one_out("compare_a", 40, 100)["kwargs"]["values"] == "compare_a"
    assert tools.leave_one_out("compare_a", 200, 100) is None and tools.leave_one_out("compare_a", 0, 5) is None
    assert not tools.tests_pairs({str(i): 3 for i in range(26)}) and tools.tests_pairs({str(i): 3 for i in range(25)})


def test_grades_read_as_graded_in_the_count_line():
    """Alphabetical would be Absent, Marked, Mild, Moderate (2026-12-25)."""
    pytest.importorskip("scimappro.pl._utils")
    from scimappro.pl import _utils

    if not hasattr(_utils, "wordRanks"):
        pytest.skip("this SCIMAP Pro is older than wordRanks")
    said = headlines.unit_line({"unit": "patient", "nReplicates": 33}, {"images": ["a", "b"]}, tested=True,
                               groups=["Absent", "Marked", "Mild", "Moderate"], per_group=[9, 3, 13, 8])["text"]
    assert "(9 Absent, 13 Mild, 8 Moderate, 3 Marked)" in said
    assert results.natural(["10", "2", "CD8", "CD10"]) == ["2", "10", "CD8", "CD10"]


def test_leave_one_out_says_which_difference_it_speaks_of():
    """One of eleven passes: the plot shows bars of the others crossing the middle, so the title names the one meant."""
    from types import SimpleNamespace

    said = lambda **k: views._left_out_title(SimpleNamespace(left_out={"unit": "patient", **k}), {})  # noqa: SLF001
    assert said(tests=1, flips=0, passing=True) == "Without any one patient, the difference that passes keeps its direction"
    assert said(tests=1, flips=1, passing=False) == "Without one patient, the difference changes direction"
    assert said(tests=3, flips=0, passing=True) == "Without any one patient, all 3 differences that pass keep their direction"
