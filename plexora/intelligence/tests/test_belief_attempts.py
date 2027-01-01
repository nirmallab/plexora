"""Every test that ran on a claim is one attempt, and a pass with no test declared first is only found."""

from __future__ import annotations

import pytest

from plexora.intelligence.belief import attempts, kinds
from plexora.intelligence.record import actions, hypotheses
from plexora.intelligence.tests._cases import Rig, fake

PDL1 = {"subject": "PD-L1", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
CONTRACT = {"kind": "confirmatory", "subject": "PD-L1", "object": "response", "direction": "up", "unit": "patient",
            "test": {"function": "tl.compareGroups"}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def pdl1(rig, text="PD-L1 is higher in R than NR"):
    return rig.claim(text, question=rig.question("PD-L1 and response"), fields=PDL1)


def analyzed(rig, label, *, effect=0.5, q=0.01):
    samples = [f"{label}{i}" for i in range(16)]
    means = {"R": [0.6], "NR": [0.1]} if effect > 0 else {"R": [0.1], "NR": [0.6]}
    return fake(rig, [("PD-L1", effect, q)], label=label, samples=samples, means=means,
                arguments={"includeSamples": samples})


def test_each_result_linked_to_a_claim_is_one_attempt_oldest_first(rig):
    claim = pdl1(rig)
    refs = [analyzed(rig, "one"), analyzed(rig, "two", q=0.8), analyzed(rig, "three", effect=-0.5)]
    found = attempts.of(rig.store, [claim])
    assert [a["ref"] for a in found] == refs
    assert [a["outcome"] for a in found] == ["passed", "null", "against"]
    assert all(a["live"] and a["claim"] == claim and a["function"] == "tl.compareGroups" for a in found)
    assert [a for a in attempts.of(rig.store) if a["claim"] == claim] == found
    counts = attempts.tally(found)
    assert counts == {"tried": 3, "passed": 1, "against": 1, "null": 1, "declared": 0, "found": 1,
                      "comparisons": 3, "comparisons_passed": 1}
    assert attempts.sentence(counts) == "1 of 3 comparisons passed."


def test_a_replaced_result_and_a_removed_link_still_count(rig):
    claim = pdl1(rig)
    old = analyzed(rig, "old")
    analyzed(rig, "new", q=0.8)
    record = rig.store.evidenceByRef(old)
    link = rig.store.links(claim=claim, evidence=record["id"])[0]

    def replace(tx):
        tx.emit("evidence.superseded", {"id": record["id"], "validity": "superseded", "detail": {}})
        tx.emit("evidence.unlinked", {"id": link["id"]})

    rig.store.transact("replace", replace)
    found = attempts.of(rig.store, [claim])
    assert len(found) == 2
    assert [a["live"] for a in found] == [False, True]
    assert attempts.tally(found)["tried"] == 2


def test_a_test_written_down_before_the_result_is_declared(rig):
    claim = pdl1(rig)
    before = analyzed(rig, "before")
    hypotheses.declare(rig.store, claim, CONTRACT)
    after = analyzed(rig, "after")
    found = {a["ref"]: a["declared"] for a in attempts.of(rig.store, [claim])}
    assert found == {before: False, after: True}
    counts = attempts.tally(attempts.of(rig.store, [claim]))
    assert counts["declared"] == 1 and counts["passed"] == 2 and counts["found"] == 1


def test_the_result_a_hypothesis_was_read_from_is_never_its_declared_test(rig):
    claim = pdl1(rig)
    hypotheses.declare(rig.store, claim, CONTRACT)
    first = analyzed(rig, "first")
    hypotheses.revise(rig.store, claim, {"generated_from": [first]}, reason="read from this run")
    assert [a["declared"] for a in attempts.of(rig.store, [claim])] == [False]


def test_two_claims_merged_into_one_do_not_count_a_result_twice(rig):
    claim = pdl1(rig)
    other = pdl1(rig, "PD-L1 is raised in responders")
    if claim == other:
        pytest.skip("the record read the two wordings as one claim")
    analyzed(rig, "one")
    assert len(attempts.of(rig.store, [claim])) == 1 and len(attempts.of(rig.store, [other])) == 1
    actions.decide(rig.store, other, "merge", fields={"into": claim})
    found = [a for a in attempts.of(rig.store) if a["claim"] in (claim, other)]
    assert attempts.tally(found)["tried"] == 1, [(a["claim"], a["ref"], a["live"]) for a in found]


def test_p_values_are_adjusted_across_every_attempt_that_has_one():
    found = [{"ref": "a", "claim": "c", "p": 0.01}, {"ref": "b", "claim": "c", "p": 0.04},
             {"ref": "d", "claim": "c", "p": None}]
    assert attempts.adjust(found) == {"a|c": pytest.approx(0.02), "b|c": pytest.approx(0.04)}
    assert attempts.adjust(found[2:]) == {}


def test_the_count_reads_as_a_sentence():
    assert attempts.sentence({"tried": 0}) == ""
    assert attempts.sentence({"tried": 1, "passed": 1}) == "1 of 1 comparison passed."
    assert attempts.sentence({"tried": 41, "passed": 3}) == "3 of 41 comparisons passed."


def test_the_kind_of_a_claim_is_read_from_its_assessment(rig):
    claim = pdl1(rig)
    assert kinds.forClaim(rig.store, claim) == "assumed"
    analyzed(rig, "one")
    assert kinds.forClaim(rig.store, claim) in ("observed", "tested")


# -- a host that writes a test and its result in one sync ---------------------------------------------------


class _Reader:
    """The few reads the declared-before check makes, for a claim a host wrote with `declared_at`."""

    def __init__(self, props):
        self._claim = {"id": "h1", "props": props, "relation": "difference", "direction": "up",
                       "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}

    def claim(self, _cid):
        return self._claim

    def edgesFrom(self, _src, _relation=None):
        return []


def test_a_test_written_before_its_run_counts_as_declared_though_both_came_in_one_revision():
    record = {"execution_ref": "run_1", "created_rev": 7, "record": {"started_at": 200.0}}
    assert attempts._declaredBefore(_Reader({"declared_at": 100.0}), "h1", record)  # noqa: SLF001
    assert not attempts._declaredBefore(_Reader({"declared_at": 300.0}), "h1", record)  # noqa: SLF001
    assert not attempts._declaredBefore(_Reader({}), "h1", record)  # noqa: SLF001
    suggested = _Reader({"declared_at": 100.0, "generated_from": ["run_1"]})
    assert not attempts._declaredBefore(suggested, "h1", record)  # noqa: SLF001


def test_a_declared_test_stands_on_its_own_p_as_the_word_beside_it_does():
    reader, link = _Reader({}), {"role": "tests"}
    readout = {"p": 0.01, "q": 0.2, "means": {"R": 0.6, "NR": 0.1}}
    assert attempts._outcome(reader, "h1", link, readout, True) == "passed"  # noqa: SLF001
    assert attempts._outcome(reader, "h1", link, readout, False) == "null"  # noqa: SLF001
    against = {"p": 0.01, "q": 0.2, "means": {"R": 0.1, "NR": 0.6}}
    assert attempts._outcome(reader, "h1", link, against, True) == "against"  # noqa: SLF001
    assert attempts._outcome(reader, "h1", link, {"p": 0.3, "q": 0.5}, True) == "null"  # noqa: SLF001
