"""A result set against chance inside each image is told as what was seen, on every surface, through one key of its
contract (`headlines.seen_against`): a zone, patches, hotspots that meet, a share of the tissue, as a pair of cell
types is. Nearly any real tissue passes such a test (owner, 2027-01-01), so its p is no evidence and is never the
finding; a comparison between groups of patients keeps its p."""
import json

import pytest

from plexora.plugins.scimap.server import capabilities, cards, headlines, howtested, outcomefigs, results, story, views

ACROSS = {"n": 16, "unit": "patient", "tested": True, "can_reach_alpha": True, "test": "signed-rank, each one's log ratio against 0"}
MODELS = [headlines.REACH, headlines.LAYOUT, headlines.SLID, headlines.PLACED, headlines.SQUARES, headlines.EDGE_DRAW]


def _contract(model, feature="The zone", seen="1.5x what chance gives", **more):
    return headlines.seen_against({"across_images": dict(ACROSS), "p_read": True}, model, feature, seen, **more)


# -- the one key ------------------------------------------------------------------------------------------------------


def test_one_call_marks_a_contract_and_holds_no_p():
    c = _contract(headlines.REACH, above=1)
    assert c["chance_model"] == headlines.REACH and c["chance_above"] == 1
    assert c["chance_seen"] == {"feature": "The zone", "seen": "1.5x what chance gives", "line": None}
    assert not [k for k in c if k.startswith("p_") and k != "p_read"] and "p" not in c


@pytest.mark.parametrize("model", MODELS)
def test_every_chance_model_has_its_words_and_the_same_caution(model):
    assert headlines.chance_words(model).startswith("Against ") and headlines.chance_words(model) != "Against chance"
    assert headlines.chance_said(model) == headlines.INSIDE_SAID
    assert "not a finding" in headlines.INSIDE_SAID and "p" not in headlines.INSIDE_SAID.split()


def test_the_caution_of_shuffled_labels_and_of_the_experimental_model_stay_their_own():
    assert headlines.chance_said(headlines.LABEL_SHUFFLE) == headlines.SHUFFLE_SAID
    assert headlines.chance_said("independentPatterns") == headlines.EXPERIMENTAL_SAID


def test_a_tables_p_is_named_for_what_it_is_against():
    assert headlines.chance_p(headlines.LABEL_SHUFFLE) == "p vs shuffled labels"
    assert headlines.chance_p(headlines.LABEL_SHUFFLE, adjusted=True) == "p vs shuffled labels, corrected"
    names = {headlines.chance_p(m) for m in MODELS}
    assert len(names) == len(MODELS) and all(n.startswith("p vs ") for n in names), names


def test_the_steps_that_are_set_against_chance_inside_images_are_one_table():
    assert set(headlines.INSIDE_STEPS) == {"interaction", "distance", "proximity", "aggregates", "hotspots"}
    # Steps that compare places or groups of patients are not in it.
    assert not {"boundary", "polarization", "gradients", "compare", "association", "survival"} & set(headlines.INSIDE_STEPS)


# -- how tested -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("model", MODELS)
def test_the_how_tested_record_says_what_was_seen_against_what_and_no_p(model):
    how = howtested.of({"contract": _contract(model), "pairs": [{"a": "x", "b": "y", "p_adjusted": 0.001, "log_ratio": 2}]}, {}, 4)
    assert how["describes"] and how["p"] is None and how["p_adjusted"] is None and how["test_name"] is None
    assert how["chance_model"] == model and how["seen"] == "1.5x what chance gives" and how["n"] == 16
    assert how["text"] == (f"{headlines.chance_words(model)} in each image. The zone: 1.5x what chance gives. "
                           "This describes the images: a lead to test between groups of patients.")
    assert "0.001" not in json.dumps(how)


def test_a_comparison_between_groups_keeps_its_p_in_the_record():
    body = {"contract": {"n_tests": 2, "unit": "patient", "n": 16, "groups": ["a", "b"], "per_group": [8, 8]},
            "table": {"columns": [{"key": "feature", "label": "Cell type"}, {"key": "effect", "label": "Ratio", "num": True},
                                  {"key": "padj", "label": "Adjusted p", "num": True}, {"key": "p", "label": "p", "num": True}],
                      "rows": [["Treg", 0.6, 0.012, 0.006]]}}
    how = howtested.of(body, {"key": "tl.compareGroups"}, 3)
    assert how["p_adjusted"] == 0.012 and "0.012" in how["text"] and not how.get("describes")


# -- the Research page ------------------------------------------------------------------------------------------------


def _row(**more):
    return {"label": "a to b", "names": ["B cell", "T cell"], "effect": -1.0, "q": 0.6, "p": 0.4, "scale": "log2",
            "of": "chance", "chance": headlines.LABEL_SHUFFLE, **more}


def test_against_chance_a_pair_leads_by_how_far_it_was_seen_not_by_its_p():
    assert story._stands_out(_row(), False)  # noqa: SLF001
    assert story._stands_out(_row(q=0.0001), False)  # noqa: SLF001
    assert not story._stands_out(_row(effect=0.05, q=0.0001), False), "a p does not lift a pair that is at chance"  # noqa: SLF001
    # Between groups of patients the p still decides.
    between = {"label": "Treg", "effect": -1.0, "scale": "log2", "of": "responder", "against": "non-responder"}
    assert not story._stands_out({**between, "q": 0.6}, False) and story._stands_out({**between, "q": 0.01}, False)  # noqa: SLF001


def test_a_steps_own_line_is_the_title_unless_it_opens_on_something_else():
    found = {"strong": "The zone where B cell and T cell meet is 1.5x what chance gives", "rest": ", the median across 16 patients.",
             "chance": {"seen": True, "line": None}}
    said = story._seen(found)  # noqa: SLF001
    assert said["title"].startswith("The zone where B cell and T cell meet is 1.5") and said["detail"] == "The median across 16 patients."
    hot = {"strong": "Treg: 155 hot cells (1.9%)", "rest": ", 0.4% to 3.8% by image.",
           "chance": {"seen": True, "line": "Hotspots of Treg and B cell meet 2x as often as chance gives"}}
    said = story._seen(hot)  # noqa: SLF001
    assert said["title"].startswith("Hotspots of Treg and B cell meet 2") and said["detail"].startswith("Treg: 155 hot cells")
    assert said["stat"] is None


@pytest.mark.parametrize("model", MODELS)
def test_a_card_of_what_was_seen_is_a_hint_with_no_chance_row_and_never_solid(model):
    finding = {"id": "c7:0", "cell_id": "c7", "tool": "proximity", "number": 7, "step": "Proximity score",
               "title": "The zone where B cell and T cell meet is 1.5× what chance gives", "detail": "", "strength": "tested",
               "row": None, "groups": None, "over": "16 patients", "hypotheses": [],
               "chance": {"model": model, "test": ACROSS["test"], "n": 16, "unit": "patient", "seen": True, "passing": 1}}
    card = cards.build({"questions": [], "order": []}, [finding], {})["findings"][0]
    assert card["page"] == "Hint" and card["sentence"] == headlines.INSIDE_SAID and card["tested"] == "Seen in 16 patients"
    rows = {r["label"]: r.get("text") for r in card["evidence"]["rows"]}
    assert "Chance" not in rows and rows["Test"].startswith(headlines.chance_words(model))
    assert not [v for v in rows.values() if v and " p " in f" {v} "]


# -- the plots --------------------------------------------------------------------------------------------------------


class _C:
    significance, tool = {"min_p": 0.0005, "n": 16, "unit": "patient", "can_reach_alpha": True}, "proximity"


@pytest.mark.parametrize("tool", sorted(headlines.INSIDE_STEPS))
def test_no_plot_of_such_a_step_offers_a_cut_on_its_p(tool):
    c = type("C", (_C,), {"tool": tool})
    assert not views._cut_offered(c) and views._significant_off(c) == headlines.NO_CUT  # noqa: SLF001
    assert "not evidence" in headlines.NO_CUT


def test_a_step_compared_between_groups_still_offers_it():
    c = type("C", (_C,), {"tool": "gradients"})
    assert views._cut_offered(c) and views._significant_off(c) != headlines.NO_CUT  # noqa: SLF001


# -- Survival: "adjusted for stage" and "adjusted p" are two things under one word ---------------------------------------


RECORDS = [{"feature": "CD8 T cell", "hazardRatio": 0.61, "ci_low": 0.4, "ci_high": 0.9, "pval": 0.004, "pval_adj": 0.02,
            "nSamples": 33, "nEvents": 20, "note": ""},
           {"feature": "Treg", "hazardRatio": 1.1, "ci_low": 0.7, "ci_high": 1.6, "pval": 0.6, "pval_adj": 0.6,
            "nSamples": 33, "nEvents": 20, "note": ""}]
COX = {"nSamples": 33, "nEvents": 20, "unitOfReplication": "patient", "nReplicates": 33, "method": "coxPH"}


@pytest.mark.parametrize("adjust, label, words", [(["stage"], "Corrected p", "corrected p below"), ([], "Adjusted p", "adjusted p below")])
def test_a_cox_fit_with_samples_held_alike_calls_its_p_corrected(monkeypatch, adjust, label, words):
    monkeypatch.setattr(results, "_stat_records", lambda path, name: (RECORDS, COX))
    monkeypatch.setattr(results, "_outcome_read", lambda records, eff, work: ("composition", "phenotype", None, records))
    out = results.survival_summary("x.h5ad", "s", {}, {"display": {"adjust": adjust}, "inputs": {}})
    labels = [c["label"] for c in out["table"]["columns"]]
    assert label in labels and ("Adjusted p" in labels) == (not adjust)
    line = out["headline"]["strong"] + out["headline"]["rest"]
    assert ("adjusted for stage" in line) == bool(adjust) and ("adjusted p" in line) == (not adjust), line
    assert words in line or "corrected for the number of tests" in line or not adjust, line
    from plexora.plugins.scimap.server import reading

    read = json.dumps(reading.in_result("survival", "forest", out, mode="imaging"), default=str)
    assert "p below" in read and ("adjusted p" in read) == (not adjust), read
    # Every reader of the table finds the column under either name.
    at = howtested._column(out["table"]["columns"], ("padj", "pval_adj"), ("adjusted p",))  # noqa: SLF001
    assert out["table"]["columns"][at]["label"] == label


@pytest.mark.parametrize("adjusted, heading", [(["stage"], "<i>p</i>, corrected"), ([], outcomefigs.P_ADJ)])
def test_the_cox_plot_heads_its_p_the_same_way(adjusted, heading):
    data = [{"type": "scatter", "mode": "markers", "x": [0.61, 1.1], "y": ["CD8 T cell", "Treg"],
             "error_x": {"type": "data", "array": [0.29, 0.5], "arrayminus": [0.21, 0.4]}}]
    layout = {"xaxis": {}, "yaxis": {}}
    said = {"kind": "hazard", "time": "os", "event": "death", "counted": "share", "per": "per SD", "adjusted": adjusted,
            "one_test": False, "tests": {"CD8 T cell": 0.02, "Treg": 0.6}, "p": None}
    outcomefigs.restyle(data, layout, {"outcome": said})
    heads = [n["text"] for n in layout["annotations"] if "<i>p</i>" in str(n.get("text"))]
    assert heads == [heading], layout["annotations"]


def test_a_screen_read_for_what_stands_out_finds_the_p_under_either_name():
    import inspect

    assert '"corrected p"' in inspect.getsource(capabilities) and '"adjusted p"' in inspect.getsource(capabilities)


# -- Association: a label SCIMAP Pro could give no ratio for -------------------------------------------------------------


def test_no_ratio_for_a_label_is_one_plain_line():
    from plexora.plugins.scimap.tests.test_association_adjusted import PARAMS
    from plexora.plugins.scimap.tests.test_association_adjusted import _row as label

    note = "median sample of one arm holds under one cell of it"
    rows = [label("Macrophage", -1.2, -1.6, -0.8, 0.0001, 0.0007, effectType="log2ShareRatio"),
            label("Treg", None, None, None, 0.4, 0.5, effectType="log2ShareRatio", ci_note=note),
            label("B cell", None, None, None, 0.4, 0.5, effectType="log2ShareRatio", ci_note=note)]
    out = results._association_adjusted(rows, PARAMS, "composition", None, False, True, {}, ["age", "site"], {})  # noqa: SLF001
    said = [n["text"] for n in out.get("notes") or [] if n["text"].startswith("No ratio")]
    assert said == ["No ratio for Treg and B cell: a group's median sample holds under one cell of them."], out.get("notes")
    one = results._association_adjusted(rows[:2], PARAMS, "composition", None, False, True, {}, ["age", "site"], {})  # noqa: SLF001
    assert [n["text"] for n in one["notes"] if n["text"].startswith("No ratio")] == [
        "No ratio for Treg: a group's median sample holds under one cell of it."]
    whole = results._association_adjusted(rows[:1], PARAMS, "composition", None, False, True, {}, ["age", "site"], {})  # noqa: SLF001
    assert not [n for n in whole.get("notes") or [] if n["text"].startswith("No ratio")]
