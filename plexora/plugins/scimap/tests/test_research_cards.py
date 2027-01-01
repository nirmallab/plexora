"""The Research page's cards (server/cards.py), the words for a size (server/sizes.py), the page's word for a
hypothesis (server/words.py) and what is said of earlier work (server/ideas.py)."""
import math
import re

import pytest

from plexora.plugins.scimap.server import cards, headlines, ideas, sizes, words

# -- a size in words -------------------------------------------------------------------------------------


@pytest.mark.parametrize("x, said, link", [
    (0.03, "far fewer", "than"), (0.1, "about a tenth as many", "as"), (0.2, "about a fifth as many", "as"),
    (0.25, "about a quarter as many", "as"), (0.33, "about a third as many", "as"), (0.41, "about half as many", "as"),
    (0.5, "about half as many", "as"), (0.66, "about two thirds as many", "as"), (0.9, "slightly fewer", "than"),
    (0.97, "about as many", "as"), (1.0, "about as many", "as"), (1.05, "about as many", "as"),
    (1.1, "slightly more", "than"), (1.25, "about a quarter more", "than"), (1.5, "about one and a half times as many", "as"),
    (1.8, "nearly twice as many", "as"), (2.0, "about twice as many", "as"), (2.5, "about two and a half times as many", "as"),
    (3.1, "about three times as many", "as"), (6.2, "about six times as many", "as"), (40, "more than ten times as many", "as"),
    (150, "more than a hundred times as many", "as")])
def test_a_ratio_is_said_in_words_the_code_picks(x, said, link):
    assert sizes.ratio(x, "many") == (said, link)


def test_every_ratio_from_a_hundredth_to_a_thousand_has_words_and_no_figure():
    seen = []
    for step in range(-200, 301):
        x = 10 ** (step / 100)
        words_, link = sizes.ratio(x, "common")
        assert words_ and link in ("as", "than") and not any(ch.isdigit() for ch in words_), (x, words_)
        if not seen or seen[-1] != words_:
            seen.append(words_)
    # Each phrase is one band of the range: as the ratio grows no phrase comes back.
    assert len(seen) == len(set(seen)) and seen[0] == "far less common" and "about as common" in seen
    assert sizes.ratio(0, "many") == ("far fewer", "than")
    assert sizes.ratio(float("nan"), "many") is None and sizes.ratio(-2, "many") is None


def test_a_percent_difference_and_a_difference_of_shares_read_the_same_way():
    assert sizes.percent(25, "many")[0] == "about a quarter more"
    assert sizes.percent(-50, "many")[0] == "about half as many"
    assert sizes.percent(2, "many")[0] == "about as many"
    assert sizes.percent(100, "high") == sizes.ratio(2, "high")
    assert sizes.points(0.4, "common")[0] == "about as common"
    assert sizes.points(-4, "common")[0] != sizes.points(4, "common")[0]
    assert not any(ch.isdigit() for d in (-30, -12, -4, 4, 12, 30) for ch in sizes.points(d, "common")[0])


def test_the_words_depend_on_what_is_counted_and_the_number_stays_apart():
    row = {"effect": math.log2(3.1), "lo": math.log2(2.3), "hi": math.log2(4.2), "scale": "log2", "of": "edge", "against": "inside"}
    assert sizes.of_row(row, "many") == {"words": "about three times as many", "link": "as", "more": True, "number": "3.1, likely 2.3 to 4.2"}
    assert sizes.of_row({**row, "effect": -1.3}, "far")["more"] is False
    assert sizes.of_row({**row, "effect": 0.01}, "common")["more"] is None
    assert sizes.kind_of("composition", {"of": "a", "against": "b"}) == "common"
    assert sizes.kind_of("interaction", {"of": "chance"}) == "often" and sizes.kind_of("distance", {"of": "chance"}) == "far"
    # A rewording has to keep the phrase code picked.
    assert sizes.phrase_in("T cells are about three times as many at the edge.") == "about three times as many"
    assert sizes.phrase_in("B cells are the most common.") is None


# -- the page's word ---------------------------------------------------------------------------------------


def test_the_page_words_are_one_table_and_the_record_keeps_its_own():
    said = {k: words.page(k)["page"] for k in words.FINDINGS}
    assert said == {"supported": "Solid", "one_cohort": "Solid", "weak": "Hint", "mixed": "Mixed", "against": "Opposite seen",
                    "not_shown": "No difference seen", "too_little": "Too few patients", "untested": "Not tested"}
    badge = words.badge("one_cohort")
    assert (badge["word"], badge["page"], badge["page_tone"]) == ("Supported in one cohort", "Solid", "good")
    assert "another" in badge["tip"], "the hover says it is one study's"
    # Something noticed beside a word that holds, and nobody has judged it: the page does not say Solid above it.
    for holds in ("supported", "one_cohort"):
        marked = words.badge(holds, True)
        assert (marked["word"], marked["page"], marked["page_tone"]) == (words.SHOWN[holds][0], "Hint", "warn")
    # A mark raises nothing.
    assert {k: words.page(k, True)["page"] for k in words.FINDINGS if k not in ("supported", "one_cohort")} == \
        {k: v for k, v in said.items() if k not in ("supported", "one_cohort")}
    # A state of the work is said as it is everywhere.
    assert words.page("outdated")["page"] == "Out of date"
    # What a step found with no hypothesis: a test across one study's samples is solid, a trend is a hint, a
    # description is not tested.
    assert words.page_of_strength("trend")["page"] == "Hint" and words.page_of_strength("tested")["page"] == "Solid"
    assert words.page_of_strength("described")["page"] == "Not tested"
    assert words.page_of_strength("tested", clear=False)["page"] == "No difference seen"


def test_the_assistants_reading_of_the_questions_does_not_grow_with_the_page_words():
    from plexora.plugins.scimap.server import capabilities

    row = {"id": "h1", "text": "t", "judged": {"row": {}}, **words.badge("weak"), "steps": [], "objections": []}
    out = capabilities.told_questions({"questions": [{"id": "q1", "text": "q", "badge": words.badge("weak"), "hypotheses": [dict(row)]}]})
    text = repr(out)
    assert "Weak" in text and "Hint" not in text and "judged" not in text and "page_tone" not in text and "tip" not in text


# -- one card for each result ---------------------------------------------------------------------------------

ROW = {"label": "Tumor cell", "effect": math.log2(1.8), "lo": math.log2(1.7), "hi": math.log2(2.3), "scale": "log2",
       "of": "untreated", "against": "treated", "p": 0.0043, "n": 11, "unit": "patient", "test": "mannwhitney",
       "measure": "share of cells", "smallest": 5}
STEP = {"cell_id": "c3", "number": 3, "name": "Compare groups"}


def _hypothesis(id_, text, role, shown, **more):
    return {"id": id_, "text": text, "role": role, "shown": shown, "status": shown, **words.badge(shown), "steps": [STEP],
            "judged": {"row": dict(ROW), "tool": "compare"}, "test": {"between": {}}, "held": False, "limits": [],
            "objections": [], "mark": None, "said": "", "expects": None, **more}


def _asked(*hypotheses, answer=None, **more):
    return {"questions": [{"id": "q1", "text": "Do treated patients keep fewer tumor cells?", "state": "open",
                           "hypotheses": list(hypotheses), "answer": answer, **more}], "order": ["q1"]}


def _finding(id_="c3:0", cell="c3", title="Tumor cell is higher in untreated than in treated", strength="tested", row=ROW, **more):
    return {"id": id_, "cell_id": cell, "tool": "compare", "title": title, "detail": "", "strength": strength, "clear": True,
            "row": dict(row) if row else None, "groups": {"about": None} if row else None, "over": "11 patients", "number": 3,
            "step": "Compare groups", "hypotheses": [], **more}


def test_a_hypothesis_and_its_rival_are_one_card_and_the_step_does_not_say_it_again():
    asked = _asked(_hypothesis("h1", "Treated patients have fewer tumor cells.", "main", "one_cohort"),
                   _hypothesis("h2", "No difference in tumor cells.", "rival", "against"))
    other = _finding("c3:1", title="Fibroblast is lower in untreated than in treated", row={**ROW, "label": "Fibroblast", "effect": -1.26})
    out = cards.build(asked, [_finding(), other], {})
    assert [c["id"] for c in out["findings"]] == ["h:h1", "f:c3:1"] and out["counts"] == {"findings": 2, "ideas": 0}
    card = out["findings"][0]
    assert card["page"] == "Solid" and card["tested"] == "Tested in 11 patients" and card["action"] == {"do": "evidence"}
    # The word alone does not say it is one study's: the sentence under the title does, on both kinds of card.
    assert "not yet repeated in another" in card["sentence"] and "not yet repeated in another" in out["findings"][1]["sentence"]
    # The rival is inside the evidence with its own word, and its page stays reachable by its id.
    assert [(c["id"], c["role"], c["page"]) for c in card["evidence"]["claims"]] == [("h1", "main", "Solid"), ("h2", "rival", "Opposite seen")]
    # With something noticed in what it rests on, the card reads Hint and says what to check first.
    mark = words.noticed(["42% of Tumor look like Fibroblast."])
    doubted = cards.build(_asked(_hypothesis("h1", "Treated patients have fewer tumor cells.", "main", "one_cohort",
                                             mark=mark)), [], {})["findings"][0]
    assert (doubted["page"], doubted["page_tone"]) == ("Hint", "warn") and doubted["checks"][0]["text"] == mark["text"]
    # No figure, p-value or test name in what the card says; they are under Evidence.
    for text in (card["title"], card["sentence"], out["findings"][1]["title"], out["findings"][1]["sentence"]):
        assert not re.search(r"\d|\bp\b|Mann", text), text
    rows = {r["label"]: r.get("text") for r in card["evidence"]["rows"]}
    assert rows["Result"] == "Nearly twice as common in untreated as in treated (1.8, likely 1.7 to 2.3)"
    assert rows["Test"] == "Untreated against treated, each patient counted once (Mann–Whitney test), 11 patients" and rows["Chance"] == "p 0.0043"
    assert card["evidence"]["rows"][-1] == {"label": "From", "steps": [STEP]}
    assert out["findings"][1]["title"] == "Fibroblast cells are about half as common in untreated as in treated."


def test_what_was_found_leads_where_the_supposition_did_not_hold():
    flat = {**ROW, "effect": -0.015, "lo": -0.2, "hi": 0.14, "p": 0.95}
    h = _hypothesis("h1", "Tumor cell share differs between arms.", "main", "not_shown", judged={"row": flat, "tool": "compare"})
    card = cards.build(_asked(h), [], {})["findings"][0]
    assert card["page"] == "No difference seen" and card["title"] == "Tumor cells are about as common in untreated as in treated."
    assert card["sentence"] == "With 5 patients in the smaller group, a small difference could be missed."
    assert card["evidence"]["claims"][0]["text"] == "Tumor cell share differs between arms."


def test_how_a_result_was_tested_is_one_record():
    how = cards.how_tested({**ROW, "q": 0.011, "tests": 5, "held_equal": ["center"]}, "compare", step=STEP)
    assert set(how) == {"test_words", "test_name", "unit_words", "n", "groups", "paired_by", "adjusted_for", "p", "p_adjusted",
                        "tests_in_family", "family_words", "effect", "interval", "step", "tested"}
    assert (how["test_name"], how["n"], how["unit_words"], how["p_adjusted"], how["tests_in_family"]) == ("Mann–Whitney test", 11, "patients", 0.011, 5)
    rows = {r["label"]: r.get("text") for r in cards._rows({**ROW, "q": 0.011, "tests": 5}, "compare", how, [STEP])}  # noqa: SLF001
    assert rows["Test"].endswith("with center held equal (Mann–Whitney test), 11 patients")
    assert rows["Chance"] == "p 0.011, allowing for the 5 comparisons in this step"
    # Two values of each patient: one count of patients, never one for each side.
    paired = cards.how_tested({**ROW, "of": "edge", "against": "inside", "n": 9, "test": "wilcoxon"}, "compare", judged={"paired": True})
    assert paired["paired_by"] == "patient" and paired["test_words"] == "Edge against inside of the same patients"
    assert cards._tested_in(paired) == "Tested in 9 patients, each compared with itself"  # noqa: SLF001
    assert cards._rows(ROW, "compare", paired)[1]["text"] == (  # noqa: SLF001
        "Edge against inside of the same patients (Wilcoxon signed-rank test), 9 patients")
    # With no p there was no test: it is seen, not tested.
    seen = cards.how_tested({**ROW, "p": None}, "compare")
    assert seen["tested"] is False and cards._tested_in(seen) == "Seen in 11 patients"  # noqa: SLF001
    assert cards.how_tested(None, "compare") is None


# -- the step's own record of how it was tested is the card's ------------------------------------------------

TABLE = {"columns": [{"key": "type", "label": "Cell type"}, {"key": "effect", "label": "Share ratio (log2)", "num": True},
                     {"key": "lo", "label": "95% low"}, {"key": "hi", "label": "95% high"}, {"key": "padj", "label": "Adjusted p"},
                     {"key": "p", "label": "p"}, {"key": "test", "label": "Test"}],
         "rows": [["Fibroblast", -1.26, -1.6, -0.9, 0.0009, 0.0003, "Mann–Whitney test"],
                  ["Tumor cell", 0.85, 0.77, 1.2, 0.011, 0.0043, "Mann–Whitney test"]]}
BODY = {"table": TABLE, "unit": {"unit": "patient", "n": 11, "describes": False},
        "contract": {"groups": ["treated", "untreated"], "per_group": [6, 5], "n_tests": 7}}


def _behind(body=BODY, effective=None, facts=()):
    from plexora.plugins.scimap.server import howtested

    return lambda cell_id, label=None: {"record": howtested.of(body, effective or {"key": "tl.compareGroups", "kwargs": {}}, 3,
                                                               feature=label), "facts": list(facts)}


def test_a_card_says_the_test_the_unit_the_counts_and_the_p_of_its_steps_own_record():
    from plexora.plugins.scimap.server import howtested

    card = cards.build({"questions": [], "order": []}, [_finding(row={**ROW, "p": 0.5})], {}, _behind())["findings"][0]
    rows = {r["label"]: r.get("text") for r in card["evidence"]["rows"]}
    # The row's own line of the step's table, not the step's leading row, and not what the card's row happened to hold.
    record = howtested.of(BODY, {"kwargs": {}}, 3, feature="Tumor cell")
    assert (record["feature"], record["p"], record["p_adjusted"]) == ("Tumor cell", 0.0043, 0.011)
    assert howtested.of(BODY, {"kwargs": {}}, 3)["feature"] == "Fibroblast"
    assert rows["Test"] == "Untreated against treated, each patient counted once (Mann–Whitney test), 5 and 6 patients"
    assert rows["Chance"] == "p 0.011, allowing for the 7 comparisons in this step"
    assert card["tested"] == "Tested in 11 patients"
    # The same words, counts and p as the step's own line.
    assert record["test_words"] in rows["Test"] and "p 0.0043; 0.011 after correcting for 7 tests" in record["text"]
    assert "(6 treated, 5 untreated)" in record["text"]
    # A hypothesis written down beforehand: the same test and counts, its p allowed for the hypotheses tested.
    h = _hypothesis("h1", "Treated patients have fewer tumor cells.", "main", "one_cohort",
                    judged={"row": dict(ROW), "tool": "compare", "q": 0.0086, "family": 2, "corrected": True})
    declared = {r["label"]: r.get("text") for r in cards.build(_asked(h), [], {}, _behind())["findings"][0]["evidence"]["rows"]}
    assert declared["Test"] == rows["Test"] and declared["Chance"] == "p 0.0086, allowing for the 2 hypotheses tested"


def test_the_same_patients_in_both_groups_are_said_as_compared_with_themselves():
    body = {**BODY, "unit": {"unit": "patient", "n": 9, "describes": False},
            "contract": {"groups": ["treated", "untreated"], "per_group": [9, 9], "n_tests": 7},
            "table": {**TABLE, "rows": [["Tumor cell", 0.85, 0.77, 1.2, 0.027, 0.0039, "Wilcoxon signed-rank test"]]}}
    paired = _behind(body, {"key": "tl.compareGroups", "kwargs": {"pairBy": "patient", "replicateBy": "patient::arm"}})
    card = cards.build({"questions": [], "order": []}, [_finding()], {}, paired)["findings"][0]
    rows = {r["label"]: r.get("text") for r in card["evidence"]["rows"]}
    assert card["tested"] == "Tested in 9 patients, each compared with itself"
    assert rows["Test"] == "Untreated against treated of the same patients (Wilcoxon signed-rank test), 9 patients"
    assert rows["Chance"] == "p 0.027, allowing for the 7 comparisons in this step"


PAIR = {"label": "T cell next to B cell", "names": ["T cell", "B cell"], "effect": -0.9, "p": 0.002, "q": 0.004, "n": 10,
        "of": "chance", "unit": "image", "tested_unit": "patient", "scale": "log2", "chance": "randomLabels", "together": False,
        "test": "signed-rank", "agree": [0, 10], "tests": 2}


def _pair(**more):
    row = {**PAIR, **more}
    return _finding("c4:0", cell="c4", title="T cells and B cells keep apart", row=row, tool="interaction", groups=None,
                    over="10 patients")


@pytest.mark.parametrize("more, page, said", [
    ({}, "No difference seen", "sit in clumps are apart by themselves"),
    ({"effect": 0.9, "together": True}, "Hint", "share a compartment are together more by themselves")])
def test_a_pair_against_shuffled_labels_is_never_solid(more, page, said):
    card = cards.build({"questions": [], "order": []}, [_pair(**more)], {})["findings"][0]
    # What was seen, with no p: on tissue with no relation between two types that p is below 0.05 nearly every time
    # (owner, 2027-01-01), so the card has no Chance row and says "Seen in", and the step's table keeps the p.
    assert card["page"] == page and said in card["sentence"] and card["tested"] == "Seen in 10 patients"
    rows = {r["label"]: r.get("text") for r in card["evidence"]["rows"]}
    assert rows["Test"] == "Against shuffled labels, 10 patients" and "Chance" not in rows
    # Written down beforehand it is the record's word, never the solid one, and the reason is said once.
    shown, kind = ("weak", "chance") if more else ("not_shown", "chance_alone")
    from plexora.plugins.scimap.server import questions

    why = questions._by_chance_alone({**PAIR, **more})  # noqa: SLF001
    assert why[0] == kind
    h = _hypothesis("h1", "T cells avoid B cells.", "main", shown, judged={"row": {**PAIR, **more}, "tool": "interaction", "short": why})
    claim = cards.build(_asked(h), [], {})["findings"][0]
    assert claim["page"] == page and claim["sentence"] == why[1] and not claim["checks"]


def test_a_pair_under_another_chance_model_says_that_model_and_is_a_hint():
    """No chance model for pairs inside an image is established (the other one is experimental, 2027-01-01)."""
    card = cards.build({"questions": [], "order": []}, [_pair(chance="independentPatterns")], {})["findings"][0]
    assert card["page"] == "Hint" and card["sentence"] == headlines.EXPERIMENTAL_SAID
    assert card["evidence"]["rows"][1]["text"] == (
        "Against each cell type's own pattern, shifted across the tissue, experimental, 10 patients")


@pytest.mark.parametrize("fact", [
    "Each image counted as one sample. No column says which images are one patient.",
    "Images were counted as separate samples: 16 images share 8 values of block, and early0 is in both stage groups."])
def test_a_fact_code_found_in_the_design_holds_a_solid_card_at_hint(fact):
    found = _finding(over="11 images")
    card = cards.build({"questions": [], "order": []}, [found], {}, _behind(facts=[fact]))["findings"][0]
    assert (card["page"], card["page_tone"]) == ("Hint", "warn") and card["checks"] == [{"text": fact, "fact": True}]
    h = _hypothesis("h1", "Treated patients have fewer tumor cells.", "main", "one_cohort")
    claim = cards.build(_asked(h), [], {}, _behind(facts=[fact]))["findings"][0]
    assert claim["page"] == "Hint" and claim["shown"] == "one_cohort", "the record's word is not lowered"
    assert claim["checks"][0] == {"text": fact, "fact": True}
    # A batch that matches the groups, from the design check.
    batch = "This could be the batch: each arm group is its own batch."
    assert cards.build({"questions": [], "order": []}, [_finding(caution=batch)], {})["findings"][0]["page"] == "Hint"
    # A doubt somebody thought of lowers nothing: the card stays solid with its Check first.
    idea = {"id": "i1", "text": "Older patients may be in one arm.", "about": ["c3:0"], "basis": [], "test": None}
    thought = cards.build({"questions": [], "order": []}, [found], {"checks": [idea]})["findings"][0]
    assert thought["page"] == "Solid" and thought["checks"][0]["idea"] == "i1"
    # A word that does not hold is not raised or changed by a fact.
    flat = cards.build({"questions": [], "order": []}, [_finding(clear=False)], {}, _behind(facts=[fact]))["findings"][0]
    assert flat["page"] == "No difference seen"


def test_a_difference_only_described_reads_not_tested_and_offers_a_test():
    found = _finding("c2:0", cell="c2", title="B cells are the most common: 22% of cells", strength="described", row=None, over="15 images")
    card = cards.build({"questions": [], "order": []}, [found], {})["findings"][0]
    assert (card["page"], card["tested"], card["title"]) == ("Not tested", None, "B cells are the most common.")
    assert card["action"]["do"] == "ask" and card["action"]["label"] == "Test this"
    trend = cards.build({"questions": [], "order": []}, [_finding(strength="trend", over="4 images")], {})["findings"][0]
    assert trend["page"] == "Hint" and trend["tested"] == "Seen in 4 images"


def test_what_casts_doubt_stands_on_the_card_as_check_first():
    h = _hypothesis("h1", "Treated patients have fewer tumor cells.", "main", "weak", held=True,
                    objections=[{"id": "o1", "text": "All untreated images look mislabeled", "state": "open"},
                                {"id": "o2", "text": "Dealt with", "state": "addressed"}],
                    mark={"word": "Worth checking", "tone": "warn", "text": "Treatment follows the staining day"})
    doubt = {"id": "i9", "text": "The two arms were stained on different days.", "kind": "confounder", "test": None,
             "basis": [{"cell_id": "c3", "number": 3}], "about": ["c3:1"]}
    other = _finding("c3:1", title="Fibroblast is lower in untreated than in treated", row={**ROW, "label": "Fibroblast", "effect": -1.26},
                     caution="One group is one batch")
    out = cards.build(_asked(h), [_finding(), other], {"checks": [doubt], "ideas": []})
    claim, step = (next(c for c in out["findings"] if c["kind"] == kind) for kind in ("claim", "step"))
    assert [c["text"] for c in claim["checks"]] == ["Treatment follows the staining day.", "All untreated images look mislabeled."]
    assert claim["checks"][1]["objection"] == "o1" and claim["sentence"] == "The test holds, but a doubt about it is still open."
    # The idea that it is an artifact stands beside the finding it names, and not among the ideas.
    assert [c.get("idea") for c in step["checks"]] == [None, "i9"] and step["checks"][0]["text"] == "One group is one batch."
    assert out["ideas"]["sections"] == [] and out["counts"]["ideas"] == 0
    # One that names no finding stands beside every card of the step it is about.
    loose = cards.build(_asked(h), [_finding(), other], {"checks": [{**doubt, "about": []}], "ideas": []})["findings"]
    assert all(any(c.get("idea") == "i9" for c in card["checks"]) for card in loose)


def test_an_out_of_date_result_and_one_seen_first_say_so():
    old = _hypothesis("h1", "Treated patients have fewer tumor cells.", "main", "one_cohort", status="outdated")
    card = cards.build(_asked(old), [], {})["findings"][0]
    assert card["marks"][0]["word"] == "Out of date" and card["action"] == {"do": "test", "label": "Test again", "hypothesis": "h1"}
    assert card["tested"] is None
    seen = _hypothesis("h1", "Treated patients have fewer tumor cells.", "main", "weak", test={"seen_in": "c3"})
    card = cards.build(_asked(seen), [], {})["findings"][0]
    assert [m["word"] for m in card["marks"]] == ["Seen first"] and "cannot confirm" in card["sentence"]


# -- ideas ---------------------------------------------------------------------------------------------------


def _idea(id_, earlier=None, **more):
    return {"id": id_, "text": f"Idea {id_}.", "question": f"Is {id_} so?", "kind": "mechanism", "why": "Why.", "shows": "it shows.",
            "needs": None, "by": "assistant", "basis": [], "test": {"tool": "interaction", "declared": False}, "tested": None,
            "step": None, "earlier": earlier, **more}


def test_ideas_are_sorted_into_sections_by_what_is_known_and_what_can_be_tested():
    known = {"label": "known", "word": "Known", "tone": "plain", "n": 3}
    not_in = {"label": "not_in", "word": "Not in 6 papers read", "tone": "good", "n": 6}
    waiting = _hypothesis("h9", "Smokers have more macrophages.", "main", "untested", status="untested", judged=None, test=None, steps=[])
    asked = _asked(waiting)
    thinking = {"ideas": [_idea("a", known), _idea("b", not_in), _idea("c", {**known, "label": "elsewhere"}),
                          _idea("d", known, test=None, needs="T cell receptor sequencing"), _idea("e"),
                          _idea("f", not_in, tested={"hypothesis": "h1"}), _idea("g", not_in, step={"cell_id": "c9", "number": 9})]}
    out = cards.build(asked, [], thinking)
    assert out["findings"] == []
    assert [(s["id"], s["title"], [c["id"] for c in s["cards"]]) for s in out["ideas"]["sections"]] == [
        ("asked", "Your questions", ["h:h9"]), ("not_in", "Not in the papers read", ["b"]),
        ("known", "Builds on earlier work", ["a", "c"]), ("unread", "From the findings", ["e"]),
        ("needs", "Needs more than this data", ["d"])]
    assert out["counts"]["ideas"] == 6
    mine = out["ideas"]["sections"][0]["cards"][0]
    assert mine["page"] == "Not tested" and mine["action"] == {"do": "declare", "label": "Test this", "hypothesis": "h9"}
    needs = out["ideas"]["sections"][-1]["cards"][0]
    assert needs["needs"] == "T cell receptor sequencing" and needs["if_so"] == "it shows." and needs["title"] == "Is d so?"
    # A section shows only when it has a card.
    assert [s["id"] for s in cards.build({"questions": [], "order": []}, [], {"ideas": [_idea("b", not_in)]})["ideas"]["sections"]] == ["not_in"]


def test_a_question_with_no_hypothesis_is_a_card_until_it_is_answered():
    bare = {"questions": [{"id": "q1", "text": "Do smokers have more macrophages?", "state": "open", "hypotheses": [], "answer": None}], "order": ["q1"]}
    out = cards.build(bare, [], {})
    card = out["ideas"]["sections"][0]["cards"][0]
    assert card["action"] == {"do": "frame", "label": "Test this", "question": "q1"} and out["findings"] == []
    answered = {"questions": [{**bare["questions"][0], "answer": {"text": "B cells lead. They are a fifth of all cells.\n\nMore.", "steps": [STEP]}}], "order": ["q1"]}
    out = cards.build(answered, [], {})
    assert out["ideas"]["sections"] == [] and out["findings"][0]["page"] == "Not tested"
    assert out["findings"][0]["sentence"] == "B cells lead." and out["findings"][0]["evidence"]["answer"]["steps"] == [STEP]


# -- earlier work ---------------------------------------------------------------------------------------------

PAPER = {"id": "s1", "title": "Macrophages at the tumor edge", "year": 2018, "venue": "PNAS", "url": "https://doi.org/x",
         "text": "removing macrophages let T cells enter the tumor in lung cancer"}
OTHER = {"id": "s2", "title": "Another", "year": 2020, "venue": "J", "url": "https://doi.org/y", "text": "nothing about it"}
SOURCES = {"s1": PAPER, "s2": OTHER}


def test_known_needs_a_paper_read_for_this_card_and_its_own_words():
    said = {"earlier": "known", "source": "s1", "quote": "removing macrophages let T cells enter the tumor", "says": "Shown in lung tumors.",
            "adds": "It would confirm it in these patients."}
    kept = ideas.kept_earlier(said, ["s1", "s2"], SOURCES)
    assert (kept["label"], kept["n"], kept["source"], kept["adds"]) == ("known", 2, "s1", "It would confirm it in these patients.")
    shown = ideas.earlier_shown(kept, SOURCES)
    assert shown["word"] == "Known" and shown["tip"] == "The search is not exhaustive." and shown["paper"]["text"] == "PNAS 2018"
    assert ideas.earlier_shown({**kept, "label": "elsewhere"}, SOURCES)["word"] == "Known elsewhere"
    # A quote the paper does not hold, a paper read for another card, or no paper named: only how many were read.
    for wrong in ({**said, "quote": "macrophages keep every T cell outside of all tumors"}, {**said, "source": "s9"}, {**said, "source": ""}):
        assert ideas.kept_earlier(wrong, ["s1", "s2"], SOURCES)["label"] == "not_in"
    assert ideas.kept_earlier(said, ["s2"], SOURCES) == {"label": "not_in", "n": 1, "source": None, "says": None, "adds": None}
    none = ideas.kept_earlier({"earlier": "none", "source": "", "quote": "", "says": "None compares the two along the edge."}, ["s1", "s2"], SOURCES)
    assert none["label"] == "not_in" and none["says"] == "None compares the two along the edge."
    assert ideas.earlier_shown(none, SOURCES)["word"] == "Not in 2 papers read"
    assert ideas.earlier_shown({**none, "n": 1}, SOURCES)["word"] == "Not in 1 paper read"
    # With nothing read, nothing is said; and a paper no longer kept takes its word with it.
    assert ideas.kept_earlier(said, [], SOURCES) is None and ideas.kept_earlier(said, ["gone"], SOURCES) is None
    assert ideas.earlier_shown(None, SOURCES) is None and ideas.earlier_shown({"label": "empty", "n": 0}, SOURCES) is None
    assert ideas.earlier_shown(kept, {}) is None


def test_nothing_on_the_page_or_in_the_instructions_claims_a_complete_search():
    said = " ".join([*(w for w, _ in ideas.EARLIER.values()), *(t for _, t in cards.SECTIONS), ideas.NOT_EXHAUSTIVE]).casefold()
    assert "no paper" not in said and "novel" not in said and "first" not in said and "new" not in said.split()
    for system in (ideas.READ_SYSTEM, ideas.WRITE_SYSTEM, ideas.MATCH_SYSTEM):
        assert "Never call anything novel, new or a first" in system


def test_ideas_are_written_as_biology_before_any_analysis_is_named():
    # The writing call is shown no analysis and asked for none; the matching call is the one that sees them.
    assert "CAN RUN HERE" not in ideas.WRITE_SYSTEM and "tool" not in ideas.WRITE_SCHEMA["properties"]["ideas"]["items"]["properties"]
    assert {"question", "why", "if_so", "search", "needs"} <= set(ideas.WRITE_SCHEMA["properties"]["ideas"]["items"]["required"])
    assert "CAN RUN HERE" in ideas.MATCH_SYSTEM and "tool" in ideas.MATCH_SCHEMA["properties"]["ideas"]["items"]["properties"]
    found = [{"cell_id": "c1", "title": "T cells gather at the edge", "detail": "", "tool": "distance"},
             {"cell_id": "c1", "title": "Macrophages crowd the edge", "detail": "", "tool": "distance"}]
    said = {"ideas": [
        {"question": "Are macrophages keeping T cells out?", "text": "Macrophages keep T cells out of the tumor.", "kind": "mechanism",
         "why": "Both gather at the edge.", "if_so": "tumors with more macrophages hold fewer T cells inside.", "findings": ["F1", "F2", "F7"],
         "search": "macrophage T cell exclusion tumor", "needs": ""},
        {"question": "Is it a staining artifact?", "text": "The edge is brighter for every marker.", "kind": "confounder", "why": "w",
         "if_so": "s", "findings": [], "search": "edge artifact", "needs": ""},
        {"question": "Again?", "text": "T cells gather at the edge.", "kind": "prediction", "why": "w", "if_so": "s", "findings": ["F1"],
         "search": "x", "needs": ""}]}
    kept = ideas.kept_ideas(said, found)
    # An artifact with no finding to doubt, and what a finding already says, are dropped.
    assert [i["question"] for i in kept] == ["Are macrophages keeping T cells out?"]
    one = kept[0]
    assert one["basis"] == ["c1"] and one["about"] == [ideas.found_key(found[0]), ideas.found_key(found[1])]
    assert one["tool"] is None and one["shows"].startswith("tumors with more") and one["search"] == "macrophage T cell exclusion tumor"


def test_a_rewording_of_a_finding_keeps_the_size_code_picked_and_holds_no_figure():
    found = [{"cell_id": "c1", "title": "a", "detail": ""}, {"cell_id": "c2", "title": "b", "detail": ""}]
    plain = {ideas.found_key(found[0]): "T cells are about three times as many at the edge as inside.", ideas.found_key(found[1]): "B cells are the most common."}
    said = {"titles": [{"finding": "F1", "title": "T cells gather at the tumor edge, about three times as many as get inside"},
                       {"finding": "F2", "title": "B cells make up 22% of the tissue"}, {"finding": "F9", "title": "Nothing"}]}
    assert ideas.kept_titles(said, found, plain) == {ideas.found_key(found[0]): "T cells gather at the tumor edge, about three times as many as get inside."}
    bigger = {"titles": [{"finding": "F1", "title": "T cells are far more common at the edge"}]}
    assert ideas.kept_titles(bigger, found, plain) == {}
    # A title states what was measured, in the length asked for: one that goes on to explain it is not kept.
    reading = {"titles": [{"finding": "F1", "title": "T cells are about three times as many at the edge as inside, as if the tumor "
                                                     "keeps them out by building a wall of fibroblasts around itself"}]}
    assert ideas.kept_titles(reading, found, plain) == {}


def test_a_title_built_from_what_was_measured_is_not_replaced_by_a_rewording():
    measured, read = _finding(), _finding("c2:0", cell="c2", title="Clusters by composition", row=None, strength="described")
    thinking = {"titles": {"c3:0": "Tumor cells thrive where treatment never reached.", "c2:0": "The tissue falls into a few kinds of neighborhood."}}
    by_id = {c["id"]: c for c in cards.build({"questions": [], "order": []}, [measured, read], thinking)["findings"]}
    assert by_id["f:c3:0"]["title"] == "Tumor cells are nearly twice as common in untreated as in treated."
    assert by_id["f:c2:0"]["title"] == "The tissue falls into a few kinds of neighborhood."


def test_a_query_for_a_finding_leaves_only_as_biology_words():
    look = {"F1": "k1", "F2": "k2"}
    said = {"queries": [{"finding": "F1", "query": "macrophage T cell exclusion lung tumor"}, {"finding": "F1", "query": "second for the same"},
                        {"finding": "F2", "query": "patient_017 slide B cells"}, {"finding": "F5", "query": "not asked about"}]}
    kept = ideas.kept_queries(said, look, private=("patient_017",))
    assert kept["k1"] == "macrophage T cell exclusion lung tumor" and "patient_017" not in " ".join(kept.values())
    assert set(kept) <= {"k1", "k2"}
