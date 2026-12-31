"""What a sentence about results may say: a number with no source, a p-value with no unit and a comparison of groups
resting on one image's statistic never stand as computed, however they are worded. Ported from SCIMAP Pro's own tests of
these rules."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

from plexora.intelligence import lookups  # noqa: E402
from plexora.intelligence.claims import sentences as claims  # noqa: E402
from plexora.intelligence.claims.sentences import Source  # noqa: E402


def results():
    cohort = Source(id="compare", function="tl.compareGroups", label="compareGroups", tier="cohort",
                    evidence={"unitOfReplication": "patient", "nReplicates": 12, "nPerGroup": {"R": 6, "NR": 6},
                              "cohortReady": True})
    image = Source(id="distance", function="sp.spatialDistance", label="spatialDistance", tier="within-image",
                   evidence={"unitOfReplication": "cell", "nReplicates": 41000, "cohortReady": False})
    return {s.id: s for s in (cohort, image, Source(id="plot", function="pl.spatialScatterPlot", tier=None))}


def rules(problems):
    return [(p["sentence"], p["rule"]) for p in problems]


def computed(text, *cites):
    return {"kind": "computed", "text": text, "cites": list(cites)}


def test_a_computed_sentence_cites_what_reported_it():
    text = "CD8 T cells were 12% of cells."
    problems = claims.check([computed(text), computed(text, "s9"), computed(text, "plot")], results())
    assert rules(problems) == [(0, "uncited"), (1, "unknown_citation"), (1, "uncited")]


def test_a_p_value_needs_a_result_that_recorded_its_unit():
    found = {**results(), "nounit": Source(id="nounit", function="tl.compareGroups", tier="cohort", evidence={})}
    for text in ("Tumor cells sit closer to T cells (p < 0.001).", "The difference was significant.",
                 "q-value 0.03 for CD4.", "an FDR of 5%"):
        assert rules(claims.check([computed(text, "nounit")], found)) == [(0, "statistic_without_unit")], text
    assert claims.check([computed("p = 0.02 for CD8 T cells.", "compare")], found) == []


def test_a_comparison_between_groups_needs_a_cohort_test():
    found, terms = results(), frozenset({"response", "r", "nr"})
    sentence = computed("T cells sit closer to tumor cells in responders than in non-responders.", "distance")
    wanted = [(0, "comparison_without_cohort_evidence")]
    assert rules(claims.check([sentence], found, terms=terms)) == wanted
    # An interpretation is held to the same rule: it is still about this data.
    assert rules(claims.check([{**sentence, "kind": "interpretation"}], found, terms=terms)) == wanted
    assert claims.check([{**sentence, "cites": ["compare"]}], found, terms=terms) == []


def test_a_description_of_one_image_is_not_a_comparison():
    assert claims.check([computed("Tumor cells are more frequent than T cells, and the distance between them is short.",
                                  "distance")], results()) == []
    assert claims.isComparison("CD8 cells are higher in arm A")
    assert claims.isComparison("CD8 cells are higher in NR", frozenset({"nr"}))
    assert not claims.isComparison("CD8 cells are higher in NR")


def test_background_and_proposals_are_not_checked_against_this_data():
    assert claims.check([
        {"kind": "background", "text": "Responders often have more CD8 T cells (p < 0.05 in published cohorts).",
         "cites": []},
        {"kind": "proposed", "text": "Compare responders with a larger cohort.", "cites": []}], results()) == []


def test_a_sentence_that_still_fails_is_shown_as_interpretation_with_the_reason():
    first, second = claims.settle([
        computed("Responders have closer T cells (p < 0.001).", "distance", "s99"),
        computed("CD8 T cell proportion differed between groups (p = 0.02).", "compare")], results())
    assert first["kind"] == "interpretation" and first["downgraded"] and first["cites"] == ["distance"]
    assert claims.CAVEATS["comparison_without_cohort_evidence"] in first["caveats"] and first["units"] == []
    assert second["kind"] == "computed" and not second["downgraded"]
    # The unit and n come from the result's record, not from the sentence.
    assert second["units"] == ["unit: patient, n = 6 vs 6"]


def test_an_unknown_kind_and_a_cause_are_shown_as_interpretation():
    [settled] = claims.settle([{"kind": "fact", "text": "x", "cites": []}], results())
    assert settled["kind"] == "interpretation" and settled["caveats"] == [claims.CAVEATS["kind"]]
    [settled] = claims.settle([computed("Distance is driven by tumor size.", "distance")], results())
    assert settled["kind"] == "interpretation" and settled["downgraded"]
    assert claims.CAVEATS["cause_as_computed"] in settled["caveats"]


def test_the_numbers_a_sentence_states_skip_counts_identifiers_and_thresholds():
    found = claims.numbersIn("In exemplar-001 (n = 1, two images, CD8 absent) 11,201 cells gave 33.7 and about 34 "
                             "units, 41.5 % of cells, p < 0.05.")
    assert [written for *_, written in found] == ["11,201", "33.7", "34", "41.5 %"]
    assert found[0][:3] == (11201.0, 0, False) and found[3][:3] == (41.5, 1, True)


@pytest.mark.parametrize("quote, there", [
    ("accumulate at the tumor-stroma\ninterface", True), ("ACCUMULATE at the tumor stroma interface", True),
    ("Tregs accumulate ... within 20 micrometers", True), ("within 20 micrometers ... Tregs accumulate", False),
    ("Tregs are excluded from the tumor core", False), ("", False)])
def test_a_quote_is_found_whatever_its_case_and_hyphens(quote, there):
    text = "Tregs accumulate at the tumor-stroma interface, where 62% lie within 20 micrometers of an epithelial cell."
    assert claims.quoteFound(quote, text) is there


def test_sentences_held_against_their_results():
    numbers = {"distance": [33.71, 0.05, 11201.0], "compare": [0.02]}

    def recorded(ids):
        return sorted(v for i in ids for v in numbers[i])

    held, invented, cause, compared, uncited, ghost, recalled, old = claims.hold([
        {"text": "The median distance is 33.7 units across 11,201 cells, 5 % of them Tregs.", "cites": ["distance"]},
        {"text": "Tregs sit 98.76 units from ECAD+ cells.", "cites": ["distance"]},
        {"text": "The gap mostly reflects how few Tregs there are.", "cites": ["distance"]},
        {"text": "Responders keep Tregs closer than non-responders.", "cites": ["distance"]},
        {"text": "There are 9 markers.", "cites": []}, {"text": "Tregs are near.", "cites": ["ex_nope"]},
        {"text": "Tregs suppress effector T cells.", "kind": "background"},
        {"text": "It differed (p = 0.02).", "cites": ["compare"]}],
        results(), recorded=recorded, stale=["compare"])["sentences"]
    assert held["state"] == "holds" and held["units"] == ["unit: cell, n = 41000"]
    assert invented["state"] == "unverified" and invented["unverified_numbers"] == ["98.76"]
    assert cause["state"] == "overclaims" and cause["kind"] == "interpretation"
    assert [p["rule"] for p in compared["problems"]] == ["comparison_without_cohort_evidence"]
    assert uncited["state"] == ghost["state"] == "unsupported"
    assert recalled["state"] == "unverified" and recalled["kind"] == "background"
    assert old["state"] == "overclaims" and old["stale"] == ["compare"]


def test_background_holds_only_when_a_search_returned_its_source_and_the_quote_is_in_it():
    paper = lookups._source(kind="literature", provider="europepmc", title="Tregs at the interface",
                            ids={"doi": "10.1/tregs"}, text="Regulatory T cells (Tregs) accumulate at the tumor-stroma "
                            "interface, where 62% of them lie within 20 micrometers of an epithelial cell.")
    early = lookups._source(kind="literature", provider="europepmc", title="A preprint", ids={"doi": "10.1101/x"},
                            preprint=True, snippet="Tregs cluster near crypts in colon.")
    page = lookups._source(kind="web", provider="page", title="Treg atlas", url="https://atlas.example/",
                           text="FOXP3 marks regulatory T cells in human tissue.")
    sources = {s["id"]: s for s in (paper, early, page)}

    def one(text, *cites, kind="background"):
        [out] = claims.hold([{"text": text, "kind": kind, "cites": list(cites)}], {}, sources=sources)["sentences"]
        return out["state"], [p["rule"] for p in out["problems"]], out

    text = "Tregs gather where tumor meets stroma."
    state, _, said = one(text, {"id": paper["id"], "quote": "accumulate at the tumor-stroma interface"})
    assert state == "holds" and said["sources"] == [{"id": paper["id"], "quote_found": True}]
    assert one(text, paper["id"])[:2] == ("unverified", ["citation_unquoted"])
    assert one(text, {"id": paper["id"], "quote": "Tregs are excluded from the core"})[:2] == (
        "overclaims", ["quote_not_in_source"])
    assert one(text, {"id": "src_0123456789ab", "quote": "any words at all"})[:2] == (
        "unsupported", ["unknown_citation"])
    state, _, said = one("62% of Tregs lay within 25 micrometers.",
                         {"id": paper["id"], "quote": "of an epithelial cell"})
    assert state == "unverified" and said["unverified_numbers"] == ["25"]
    assert one("x", {"id": early["id"], "quote": "Tregs cluster near crypts"})[2]["caveats"] == [
        "A preprint, not peer reviewed."]
    assert one("x", {"id": page["id"], "quote": "FOXP3 marks regulatory T cells"})[2]["caveats"] == [
        "A web page, not a peer-reviewed source."]
    # A source is never a result: a sentence citing only a paper is not computed.
    assert one(text, {"id": paper["id"], "quote": "accumulate at the tumor"}, kind="computed")[:2] == (
        "unsupported", ["uncited"])


def test_the_port_says_what_scimap_pro_s_own_rules_say():
    theirs = pytest.importorskip("scimappro.catalog").claims
    texts = ["CD8 T cells were 12.5 % of cells.", "Responders have fewer Tregs (q = 0.03).", "It is due to density.",
             "Tregs are closer in R than NR, 1,204 cells.", "An FDR of 5%.", "The largest group of cells is tumor.", ""]
    drafted = [{"kind": kind, "text": text, "cites": cites, "sources": sources}
               for text in texts for kind in (*claims.KINDS, "fact") for cites in ([], ["compare"], ["distance", "no"])
               for sources in ([], [{"id": "src_a", "quote": "four words of it"}], [{"id": "src_b", "quote": ""}])]
    sources = {"src_a": {"title": "T", "text": "These are four words of it."}}
    terms = frozenset({"r", "nr"})
    other = {k: theirs.Source(**v.__dict__) for k, v in results().items()}
    for given in (None, sources):
        assert claims.check(drafted, results(), terms=terms, sources=given) == \
            theirs.check(drafted, other, terms=terms, sources=given)
        assert claims.settle(drafted, results(), terms=terms, sources=given) == \
            theirs.settle(drafted, other, terms=terms, sources=given)
    import numpy as np

    recorded = np.array([0.03, 0.125, 1204.0])
    for text in texts:
        assert claims.numbersIn(text) == theirs.numbersIn(text)
        for value, decimals, percent, _written in claims.numbersIn(text):
            assert claims.isRecorded(value, decimals, percent, list(recorded)) == \
                theirs._recorded(value, decimals, percent, recorded)
