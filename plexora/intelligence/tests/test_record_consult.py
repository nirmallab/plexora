"""When the investigation asks a person: once per situation, never for a
routine run, at most two open per question, with a cooldown; and what a
person says lands where it should (a critique as an open assumption, never
as evidence)."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, consult, journal, planner
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
UP, DOWN = {"R": [0.4], "NR": [0.1]}, {"R": [0.1], "NR": [0.4]}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def raised(rig, trigger=None):
    rows = rig.store.consults()
    return [r for r in rows if trigger is None or r["trigger"] == trigger]


def test_results_that_disagree_raise_one_consultation(rig):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=UP, label="a", samples=["A"], arguments={"includeSamples": ["A"]})
    assert raised(rig) == []                                              # routine: nothing to ask
    fake(rig, [("Treg", -0.4, 0.01)], means=DOWN, label="b", samples=["B"], arguments={"includeSamples": ["B"]})
    assert rig.status(claim) == "mixed"
    [mixed] = raised(rig, "new_mixed")
    assert mixed["state"] == "open" and mixed["question_id"] == q
    fake(rig, [("Treg", -0.3, 0.02)], means=DOWN, label="c", samples=["C"], arguments={"includeSamples": ["C"]})
    assert len(raised(rig, "new_mixed")) == 1                             # once per situation


def test_a_person_expectation_contradicted_is_asked_about(rig):
    asked = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    fake(rig, [("Treg", -0.4, 0.01)], means=DOWN)
    assert rig.status(asked["claim_ids"][0]) == "contradicted"
    assert raised(rig, "unexpected_direction")


def test_a_resolved_cohort_question_asks_for_review(rig):
    q = rig.question("Tregs")
    rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=UP, label="a", samples=["A"], arguments={"includeSamples": ["A"]})
    fake(rig, [("Treg", 0.3, 0.01)], means=UP, label="b", samples=["B"], arguments={"includeSamples": ["B"]})
    assert rig.state(q) == "resolved_with_sufficient_evidence"
    assert raised(rig, "review_required")


def test_at_most_two_open_per_question_and_the_rest_wait(rig):
    q = rig.question("Many")
    for n in range(4):
        rig.store.transact(f"r{n}", lambda tx, n=n: consult.raiseOne(tx, "decision_needed", subject_id=f"s{n}",
                                                                      question_id=q, salient=n, title="x"))
    states = sorted(r["state"] for r in raised(rig))
    assert states == ["open", "open", "pending", "pending"]


def test_a_critique_is_an_open_assumption_and_never_evidence(rig):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=UP, label="a", samples=["A"], arguments={"includeSamples": ["A"]})
    fake(rig, [("Treg", 0.3, 0.01)], means=UP, label="b", samples=["B"], arguments={"includeSamples": ["B"]})
    assert rig.status(claim) == "supported"
    evidence = len(rig.store.evidenceList())
    done = actions.feedback(rig.store, "critique", "This may be the tumour region, not response.", node_id=claim)
    assert any("assumption" in e for e in done["effects"])
    assert rig.status(claim) == "weak" and any(r.startswith("assumption_open:") for r in rig.reasons(claim))
    assert len(rig.store.evidenceList()) == evidence
    assumption = rig.store.edgesFrom(claim, "confounded_by")[0]["dst"]
    actions.addressAssumption(rig.store, assumption)
    assert rig.status(claim) == "supported"


def test_an_observation_changes_nothing_that_is_supported(rig):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=UP)
    before = rig.status(claim)
    actions.feedback(rig.store, "observation", "I see Tregs near vessels.", node_id=claim)
    actions.feedback(rig.store, "priority", "high priority", node_id=q)
    assert rig.status(claim) == before
    assert rig.store.node(q)["props"]["priority"] == "high"


def test_without_a_region_aware_function_the_planner_says_so(rig, monkeypatch):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    actions.feedback(rig.store, "critique", "It may be the region.", node_id=claim)
    monkeypatch.setattr(planner, "REGION_FUNCTIONS", ())
    monkeypatch.setattr(planner, "_regionColumn", lambda facts: None)
    found = planner.candidates(rig.store, q, rig.facts(), journal.Probe(rig.session, rig.dataset))
    assert "no region-aware function" in " ".join(found["notes"])


def test_consultations_expire_and_answering_closes_them(rig):
    q = rig.question("Tregs")
    made, _ = rig.store.transact("one", lambda tx: consult.raiseOne(tx, "decision_needed", subject_id="s",
                                                                    question_id=q, salient=1, title="x"))
    actions.feedback(rig.store, "observation", "Decided: later.", consult_id=made["id"])
    assert rig.store.consult(made["id"])["state"] == "answered"
    other, _ = rig.store.transact("two", lambda tx: consult.raiseOne(tx, "decision_needed", subject_id="t",
                                                                     question_id=q, salient=2, title="y"))
    for n in range(consult.CONSULT_EXPIRES_REVISIONS + 1):
        rig.store.transact(f"tick{n}", lambda tx: consult._expire(tx) or tx.emit("rules.reassessed", {}))
    assert rig.store.consult(other["id"])["state"] == "expired"


def test_a_cohort_proposal_asks_once_with_its_suggestion_and_a_decision_closes_it(rig, tmp_path):
    from plexora.intelligence.record import cohorts
    from plexora.intelligence.tests._cases import openRna

    rna = openRna(rig, tmp_path, name="rna", donors=[f"D{i}" for i in range(8)])
    other = openRna(rig, tmp_path, name="rna2", donors=[f"E{i}" for i in range(8)], seed=1)
    pair = "|".join(sorted((rna, other)))
    [asked] = [c for c in raised(rig, "cohort_relationship") if c["subject_id"] == pair]
    assert asked["state"] == "open" and asked["question_id"] is None
    assert asked["payload"]["suggested"] == "Similar cohort"
    assert asked["payload"]["suggested"] in consult.WORDING["cohort_relationship"][2]
    assert asked["payload"]["proposal"]["proposed"] == "similar_cohort" and "nothing changes" in asked["payload"]["why"]
    # Evidence crossing from an RNA cohort to the imaged one asks about that pair once, with what the
    # profiles suggest: the proposal's own consultation, not a second one.
    q = rig.question("PD-L1 and response")
    rig.claim("PD-L1 is higher in R than NR", question=q, fields={**TREG, "subject": "PD-L1"})
    fake(rig, [("CD274", 0.4, 0.01)], dataset=rna, unit="donor", n=8, perArm=(4, 4), label="rna",
         means={"R": [0.4], "NR": [0.1]}, arguments={"replicateBy": "donor", "values": "rna"})
    assert raised(rig, "cross_cohort_transfer")                              # the diff was read
    home = "|".join(sorted((rig.dataset, rna)))
    [crossing] = [c for c in raised(rig, "cohort_relationship") if c["subject_id"] == home]
    held = cohorts.openProposal(rig.store, rig.dataset, rna)
    assert held is not None and crossing["payload"]["proposal"]["id"] == held["id"]
    rig.store.transact("decide", lambda tx: cohorts.decideProposal(tx, other, rna, "similar_cohort",
                                                                   by={"kind": "person", "name": "user"}))
    assert rig.store.consult(asked["id"])["state"] == "answered"
    assert cohorts.matchedness(rig.store, rna, other) == "similar_cohort"
    assert [c for c in raised(rig, "cohort_relationship") if c["subject_id"] == pair] == \
        [rig.store.consult(asked["id"])]
