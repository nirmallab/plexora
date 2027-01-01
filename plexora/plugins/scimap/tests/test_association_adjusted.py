"""Association with outcome, with samples alike in some columns (SCIMAP Pro's `covariates`, 2027-01-01): the control is
there only where the installed SCIMAP Pro takes the argument, and the adjusted difference and its p are what the step,
its table, its line of how it was tested and the Research card report. The separation beside them is of the groups as
they are, and is named so."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import cards, errors, headlines, notebooks, outcomefigs, questions, reading, registry, results, store, tools, working
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: F401

TAKES = ("cl.responseAssociation", "covariates")
PARAMS = {"responder": "responder", "nonResponder": "non-responder", "replicateBy": "patient", "unitOfReplication": "patient",
          "nSamples": 16, "nResponder": 8, "nReplicates": 16, "canReachAlpha": True, "minP": 5e-6, "covariates": ["age", "site"],
          "adjustedFor": "age, site", "nNoCovariate": 0}


def _row(name, effect, low, high, p, q, **more):
    return {"feature": name, "test": "adjusted", "pMethod": "permutation", "pval": p, "pval_adj": q, "effect": effect,
            "ci_low": low, "ci_high": high, "ci_level": 0.95, "effectType": "adjustedDifference", "adjustedFor": "age, site",
            "unadjusted_pval": 0.02, "auc": 0.1, "auc_low": 0.0, "auc_high": 0.4, "separation": 0.9, "separation_low": 0.6,
            "separation_high": 1.0, "medianResponder": 0.08, "medianNonResponder": 0.18, "nResponder": 8, "nNonResponder": 8,
            "higherIn": "non-responder", **more}


ROWS = [_row("Macrophage", -0.101, -0.128, -0.075, 0.00003, 0.0002), _row("Treg", 0.004, -0.010, 0.019, 0.51, 0.51, higherIn="responder")]


@pytest.fixture
def install(monkeypatch):
    """`install(has)`: the installed SCIMAP Pro takes the argument, or does not, whatever this machine's does."""
    real = tools.install_has

    def put(has):
        monkeypatch.setattr(tools, "install_has", lambda key, name: has if (key, name) == TAKES else real(key, name))
        registry.record.cache_clear()
    yield put
    monkeypatch.undo()
    registry.record.cache_clear()


def _names(tool):
    return [f["name"] for f in tools.TOOLS[tool]["fields"] if tools._taken(f)]  # noqa: SLF001


# -- the control ------------------------------------------------------------------------------------------------------


def test_the_control_is_survivals_own_and_shows_only_where_the_install_takes_it(install):
    mine = next(f for f in tools.TOOLS["association"]["fields"] if f["name"] == "adjust")
    theirs = next(f for f in tools.TOOLS["survival"]["fields"] if f["name"] == "adjust")
    for key in ("label", "kind", "role", "group", "placeholder", "noun"):
        assert mine[key] == theirs[key], key
    assert mine["takes"] == TAKES and theirs["help"].startswith(mine["help"])
    install(False)
    assert "adjust" not in _names("association")
    assert "adjust" not in [p["name"] for p in registry.record("association")["parameters"]]
    install(True)
    assert "adjust" in _names("association")
    assert "adjust" in [p["name"] for p in registry.record("association")["parameters"]], "the assistant reads it with the tool"


def test_an_older_scimap_pro_runs_the_step_as_before(hands, install):  # noqa: F811
    """Without the argument the call holds no `covariates`, and a call that asks for it is refused, with the reason."""
    install(False)
    plain = _done(hands("scimap_analyze", tool="association", between={"by": "arm"}))
    cell = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == plain["cell_id"])
    ran = cell["run"]["effective"]
    assert set(ran["kwargs"]) == {"response", "features", "replicateBy", "minReplicates", "minPerArm", "label"}
    assert ran["inputs"] == {"source": "phenotype", "outcome": "arm", "replicate": "imageid"} and "adjust" not in ran["display"]
    assert "separation" in plain["result"] and "adjusted for" not in plain["result"]
    assert [c for c in plain["table"]["columns"] if "Not adjusted" in c] == []
    before = [c["id"] for c in store.load(hands.world.id)["cells"]]
    said = hands("scimap_analyze", tool="association", between={"by": "arm", "adjust": "patient"})
    assert not said["ok"] and said["error"]["message"] == "Adjusted for needs a newer SCIMAP Pro (cl.responseAssociation covariates).", said
    assert [c["id"] for c in store.load(hands.world.id)["cells"]] == before
    with pytest.raises(ValueError, match="needs a newer SCIMAP Pro"):
        tools._outcome_adjusted({"adjust": ["age"]}, {}, {}, ())  # noqa: SLF001


# -- the words, from rows as SCIMAP Pro writes them ---------------------------------------------------------------------


def test_the_line_reports_the_adjusted_difference_and_says_what_it_is_adjusted_for():
    made = headlines.association(ROWS, PARAMS, column="phenotype", what="composition", sample_word="image")  # noqa: F811
    line = made["headline"]["strong"] + made["headline"]["rest"]
    assert line.startswith("Higher share of Macrophage in non-responder (difference 10.1 points, 95% interval 7.5 to 12.8; "
                           "adjusted for age and site; median 8.0% vs 18.0%; 8 vs 8 patients; p 0.0002 after correcting for 2 tests)"), line
    # "adjusted for age" and "adjusted p" are two things under one word: no line has both (owner, 2027-01-01).
    assert "adjusted p" not in line and "without adjusting" not in line and line.endswith("1 of 2 labels pass a corrected p below 0.05.")
    assert "separation" not in line and "0.5" not in line
    assert made["contract"]["adjusted"] == ["age", "site"] and made["contract"]["effect"] == "adjusted difference"
    assert made["contract"]["passing"] == 1
    # The direction is the adjusted difference's own, whatever the medians as observed say.
    turned = [_row("Macrophage", 0.05, 0.01, 0.09, 0.001, 0.002)]
    assert headlines.association(turned, PARAMS, what="composition")["headline"]["strong"] == "Higher share of Macrophage in responder"
    unsure = headlines.association([_row("Treg", 0.004, -0.010, 0.019, 0.51, 0.51)], PARAMS, what="composition")
    assert "Its interval reaches 0:" in unsure["headline"]["rest"]
    plain = headlines.association([{k: v for k, v in r.items() if k not in ("effect", "effectType")} for r in ROWS],
                                  {**PARAMS, "covariates": []}, what="composition")
    assert "separation 0.90" in plain["headline"]["rest"] and "adjusted for" not in plain["headline"]["rest"]


def test_a_share_adjusted_as_a_ratio_of_shares_is_told_as_one():
    """SCIMAP Pro adjusts a share on the scale Compare groups does (`log2ShareRatio`, 1 is twice the share)."""
    rows = [_row("Macrophage", -1.2, -1.6, -0.8, 0.0001, 0.0007, effectType="log2ShareRatio")]
    made = headlines.association(rows, PARAMS, what="composition")  # noqa: F811
    line = made["headline"]["strong"] + made["headline"]["rest"]
    assert line.startswith("Higher share of Macrophage in non-responder (2.3x the share, 95% interval 1.7x to 3x; adjusted for age and site; "), line
    assert "separation" not in line and made["contract"]["effect"] == "adjusted log2 share ratio"
    out = results._association_adjusted(rows, PARAMS, "composition", None, False, True, {}, ["age", "site"], {})  # noqa: SLF001
    first = dict(zip([c["key"] for c in out["table"]["columns"]], out["table"]["rows"][0]))
    assert out["table"]["columns"][2]["label"] == "Adjusted share ratio (log2)" and (first["effect"], first["lo"], first["hi"]) == (-1.2, -1.6, -0.8)
    tested = questions.tested_rows("association", {**made, **out})
    assert tested[0]["scale"] == "log2" and tested[0]["held_equal"] == ["age", "site"]


def test_the_table_leads_with_the_adjusted_result_and_names_the_rest_as_not_adjusted():
    out = results._association_adjusted(ROWS, PARAMS, "composition", None, False, True, {}, ["age", "site"], {})  # noqa: SLF001
    keys = [c["key"] for c in out["table"]["columns"]]
    assert keys[:8] == ["feature", "higher", "effect", "lo", "hi", "padj", "p", "plain_p"] and "auc" not in keys
    labels = {c["key"]: c["label"] for c in out["table"]["columns"]}
    assert labels["effect"] == "Adjusted difference (points)", "which way is the column beside it"
    assert labels["plain_p"] == "Not adjusted: p" and labels["plain_auc"] == "Not adjusted: chance responder is higher"
    first = dict(zip(keys, out["table"]["rows"][0]))
    assert (first["feature"], first["higher"], first["effect"], first["lo"], first["hi"]) == ("Macrophage", "non-responder", -10.1, -12.8, -7.5)
    assert first["padj"] == 0.0002 and first["plain_p"] == 0.02 and first["test"] == "Linear model"
    left = results._association_adjusted(ROWS, {**PARAMS, "nNoCovariate": 2}, "composition", None, False, True, {}, ["age", "site"], {})  # noqa: SLF001
    assert left["notes"] == [{"text": "2 patients left out: no age or site is known for them.", "kind": "caveat"}]


def test_the_reading_and_the_plot_do_not_give_the_separation_as_the_adjusted_result():
    out = results._association_adjusted(ROWS, PARAMS, "composition", None, False, True, {}, ["age", "site"], {})  # noqa: SLF001
    body = {**headlines.association(ROWS, PARAMS, what="composition"), **out}
    rows = reading._stat_rows(body)  # noqa: SLF001
    assert rows[0]["effect"] == -10.1 and "auc" not in rows[0]
    said = {"kind": "separation", "left": "non-responder", "right": "responder", "more": "higher", "tests": {}, "adjusted": ["age"]}
    assert "Separation, not adjusted (0.5 is chance)" in outcomefigs._axis_words(said)  # noqa: SLF001
    assert "Separation (0.5 is chance)" in outcomefigs._axis_words({**said, "adjusted": []})  # noqa: SLF001
    tested = questions.tested_rows("association", body)
    assert tested[0]["held_equal"] == ["age", "site"] and tested[0]["scale"] == "points"
    from plexora.plugins.scimap.server import sizes

    # The card's number says its unit (it read "-10, likely -13 to -7.5").
    assert sizes.number(tested[0]) == "-10 percentage points, likely -13 to -7.5"
    assert sizes.number({"effect": 0.4, "lo": 0.1, "hi": 0.7, "scale": "adjusted"}) == "adjusted difference +0.4, likely +0.1 to +0.7"
    assert (tested[0]["of"], tested[0]["against"], tested[0]["effect"]) == ("responder", "non-responder", -10.1)
    assert (tested[0]["p"], tested[0]["q"]) == (3e-05, 0.0002), "the adjusted test's p is the p, kept under 0.0001"


def _forest():
    """SCIMAP Pro's forest of the separations, as the page gets it."""
    data = [{"type": "scatter", "mode": "markers", "x": [0.9, 0.1], "y": ["Treg", "Macrophage"], "customdata": [[1], [2]],
             "error_x": {"type": "data", "array": [0.1, 0.3], "arrayminus": [0.3, 0.1]}}]
    layout = {"xaxis": {"range": [0, 1]}, "yaxis": {}, "shapes": [{"type": "line", "x0": 0.5, "x1": 0.5}]}
    return data, layout


@pytest.mark.parametrize("kind, scale, at, xs, axis", [
    ("log2ShareRatio", "ratio", 1, [0.5, 1.25], "Adjusted ratio of shares (1 is no difference)"),
    ("adjustedDifference", "points", 0, [-100.0, 100 * 0.3219], "Adjusted difference, points of share (0 is none)")])
def test_the_plot_of_an_adjusted_result_draws_the_adjusted_effect_with_its_interval(monkeypatch, kind, scale, at, xs, axis):
    """It drew the separation, which is not adjusted, with the adjusted p beside it (owner, 2027-01-01)."""
    rows = [_row("Macrophage", -1.0, -1.5, -0.5, 0.00003, 0.0002, effectType=kind), _row("Treg", 0.3219, -0.2, 0.8, 0.51, 0.51, effectType=kind)]
    monkeypatch.setattr(results, "_stat_records", lambda path, label: (rows, PARAMS))
    tests = results.outcome_tests("x.h5ad", "a")
    assert list(tests["effects"]) == ["Macrophage", "Treg"] and tests["effects"]["Macrophage"] == [-1.0, -1.5, -0.5]

    class C:
        pairs, pair_keys, features, what = None, [], [], "composition"
    C.tests = tests
    said = outcomefigs.separation(C, ["non-responder", "responder"])
    assert said["scale"] == scale and said["adjusted"] == ["age", "site"]
    data, layout = _forest()
    outcomefigs.restyle(data, layout, {"outcome": said})
    trace = data[0]
    assert trace["y"] == ["Macrophage", "Treg"], "the headline's order"
    assert [round(v, 2) for v in trace["x"]] == [round(v, 2) for v in xs]
    low = [x - d for x, d in zip(trace["x"], trace["error_x"]["arrayminus"])]
    assert round(low[0], 3) == round(2 ** -1.5 if scale == "ratio" else -150.0, 3)
    assert layout["shapes"][0]["x0"] == layout["shapes"][0]["x1"] == at and layout["xaxis"]["type"] == ("log" if scale == "ratio" else "linear")
    assert axis in layout["xaxis"]["title"]["text"] and "Separation" not in layout["xaxis"]["title"]["text"]
    assert ("2x the share, 95% interval 1.4x to 2.8x" if scale == "ratio" else "Difference 100.0 points") in trace["text"][0]
    assert "Higher in non-responder, adjusted for age, site" in trace["text"][0] and "after correcting for 2 tests" in trace["text"][0]
    assert not any("adj" in str(n.get("text")) for n in layout["annotations"]) and layout["annotations"][0]["text"] == "<i>p</i>, corrected"


def test_the_plot_without_columns_held_equal_stays_the_separation(monkeypatch):
    plain = [{k: v for k, v in r.items() if k not in ("effect", "effectType", "adjustedFor")} | {"test": "mannwhitney"} for r in ROWS]
    monkeypatch.setattr(results, "_stat_records", lambda path, label: (plain, {**PARAMS, "covariates": []}))
    tests = results.outcome_tests("x.h5ad", "a")
    assert "effects" not in tests

    class C:
        pairs, pair_keys, features, what = None, [], [], "composition"
    C.tests = tests
    said = outcomefigs.separation(C, ["non-responder", "responder"])
    data, layout = _forest()
    outcomefigs.restyle(data, layout, {"outcome": said})
    assert data[0]["x"] == [0.9, 0.1] and layout["shapes"][0]["x0"] == 0.5
    assert "Separation (0.5 is chance)" in layout["xaxis"]["title"]["text"]


def test_a_refusal_to_adjust_is_one_line_in_the_pages_words():
    theirs = ValueError("Adjusting for patient takes 11 model term(s), and 12 samples leave 0 to measure the spread with; 3 are "
                        "needed. Use fewer covariates, or one with fewer values.")
    said = errors.translate(theirs, log=False)
    assert said.code == "invalid_input" and "\n" not in said.message
    assert said.message == ("Adjusting for patient takes 11 model terms, and 12 samples leave 0 to measure the spread with; 3 are "
                            "needed. Use fewer columns, or one with fewer values.")
    apart = errors.translate(ValueError("'age' cannot be held equal: it is higher in every 'R' sample than in any 'N' sample, so its "
                                        "effect and the response's cannot be told apart. Compare without it, and say that the arms "
                                        "also differ in it."), log=False)
    assert "the outcome's cannot be told apart" in apart.message and "the groups also differ" in apart.message
    assert errors.translate(ValueError("No column named x."), log=False).message == "No column named x."


# -- the step itself, on a SCIMAP Pro that takes the argument -----------------------------------------------------------


def _columns(hands):  # noqa: F811
    images = [r[0] for r in _done(hands("scimap_read_notebook", table="samples"))["table"]["rows"]]
    _done(hands("scimap_edit_data", samples=[
        {"column": "Years", "values": {i: 40 + 7 * ((k * 5) % 4) for k, i in enumerate(images[:-1])}},
        {"column": "Split", "values": {i: 40 + (k % 2) * 20 + k for k, i in enumerate(images)}},
        {"column": "Site", "values": {i: "ABC"[k % 3] for k, i in enumerate(images)}}]))


def test_an_adjusted_step_says_so_on_its_line_its_table_and_how_it_was_tested(hands):  # noqa: F811
    if not tools.install_has(*TAKES):
        pytest.skip("needs cl.responseAssociation covariates")
    _columns(hands)
    plain = _done(hands("scimap_analyze", tool="association", between={"by": "arm"}))
    held = _done(hands("scimap_analyze", tool="association", between={"by": "arm", "adjust": ["Years", "Site"]}))
    assert held["cell_id"] != plain["cell_id"] and held["status"] == "done", held
    assert "adjusted for Years and Site" in held["result"] and "separation" not in held["result"], held["result"]
    assert held["notes"] == ["1 image left out: no Years or Site is known for it."]
    assert held["over"].startswith("11 images (6 responder, 5 non-responder)")
    cell = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == held["cell_id"])
    ran = cell["run"]["effective"]
    assert ran["kwargs"]["covariates"] == ["Years", "Site"] and ran["display"]["adjust"] == ["Years", "Site"]
    assert {"Years", "Site"} <= set(ran["inputs"].values()), "a change to either column outdates the step"
    work = notebooks.work_of(store.load(hands.world.id))
    assert "Adjusted for Years, Site" in tools.chips("association", ran, work)
    body = notebooks.summary(hands.world.id, held["cell_id"])
    how = body["how_tested"]
    assert how["test_words"] == "Linear model" and how["adjusted_for"] == ["Years", "Site"] and how["n"] == 11
    assert how["effect_words"].startswith("Adjusted ") and how["interval"] and how["interval"][0] < how["effect"] < how["interval"][1]
    assert how["text"].startswith("Linear model over 11 images (6 responder, 5 non-responder), adjusted for Years and Site. ")
    keys = [c["key"] for c in body["table"]["columns"]]
    lead = dict(zip(keys, body["table"]["rows"][0]))
    with working.read_turn(work["path"]):
        frame = results._uns_frame(work["path"], ran["label"]).reset_index()  # noqa: SLF001
    theirs = frame[frame["feature"].astype(str) == lead["feature"]].iloc[0]
    assert abs(lead["padj"] - float(theirs["pval_adj"])) < 1e-4 and abs(lead["plain_p"] - float(theirs["unadjusted_pval"])) < 1e-4
    assert (how["p"], how["p_adjusted"]) == (lead["p"], lead["padj"]), "the answer check reads the adjusted test's p"
    row = next(r for r in questions.tested_rows("association", body) if r["label"] == lead["feature"])
    said = cards.how_tested(row, "association", record=how)
    assert said["adjusted_for"] == ["Years", "Site"] and said["test_name"] == "Linear model"
    test = next(r["text"] for r in cards._rows(row, "association", said) if r["label"] == "Test")  # noqa: SLF001
    assert test == "Responder against non-responder, each image counted once, with Years and Site held equal (Linear model), 6 and 5 images", test
    again = _done(hands("scimap_analyze", tool="association", between={"by": "arm", "settings": {"adjust": ["Years", "Site"]}}))
    assert again["cell_id"] == held["cell_id"] and again["reused"]


def test_a_column_that_cannot_be_adjusted_for_is_refused_in_one_line(hands):  # noqa: F811
    if not tools.install_has(*TAKES):
        pytest.skip("needs cl.responseAssociation covariates")
    _columns(hands)
    own = hands("scimap_analyze", tool="association", between={"by": "arm", "adjust": ["arm"]})
    assert not own["ok"] and "Adjusted for needs another column than arm" in own["error"]["message"]
    apart = _done(hands("scimap_analyze", tool="association", between={"by": "arm", "adjust": ["Split"]}))
    assert apart["status"] == "failed" and "\n" not in apart["error"]
    assert apart["error"].startswith("'Split' cannot be held equal: it is higher in every 'non-responder' sample")
    assert "covariate" not in apart["error"] and "response's" not in apart["error"]


def test_a_p_under_one_in_ten_thousand_reads_the_same_from_a_table_as_from_the_result():
    """The how-tested line and the Research card read a step's table; its headline and plot read the result."""
    from plexora.plugins.scimap.server import headlines, results

    for p in (0.0000999, 0.00007, 3e-9):
        assert headlines.p_text(results._p_cell(p)) == headlines.p_text(p) == "< 0.0001"  # noqa: SLF001
    assert results._p_cell(0.0001) == 0.0001 and results._p_cell(0.05004) == 0.05 and results._p_cell(None) is None  # noqa: SLF001
