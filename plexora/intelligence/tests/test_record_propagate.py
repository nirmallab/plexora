"""One result moves every claim and question that depends on it, once, and
nothing that merely relates to it: shared claims, premises that weaken their
conclusions but not a broader association, two-premise rules, cycles that do
not amplify, and cohorts that keep their own assessments."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, assess, propagate, views
from plexora.intelligence.record.store import InquiryStore
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
MEANS_UP = {"R": [0.3], "NR": [0.1]}
MEANS_DOWN = {"R": [0.1], "NR": [0.3]}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def edge(rig, src, dst, relation):
    def work(tx):
        actions._edge(tx, src, dst, relation)
        diff = {"claims": [], "questions": propagate.summariseFor(tx, [dst, src]), "nodes": [src, dst]}
        propagate.finish(tx, diff, raiseConsults=False)
    rig.store.transact(f"edge:{src}:{dst}:{relation}", work)


def test_a_result_on_a_shared_claim_moves_both_questions_once_and_survives_a_reopen(rig, tmp_path):
    q1, q2 = rig.question("Do responders have more Tregs?"), rig.question("Is Treg abundance tied to response?")
    h1 = rig.claim("Treg cells are higher in R than NR", question=q1, fields=TREG)
    edge(rig, q2, h1, "motivates")
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP)
    published = rig.published[-1]
    assert sorted(published["changed_questions"]) == sorted([q1, q2])
    assert [c["id"] for c in published["diff"]["claims"] if c["headline"] and not c.get("descriptive")] == [h1]
    summaries = [e for e in rig.store.events(published["revision"] - 1) if e["event_type"] == "question.summarised"]
    assert sorted(e["payload"]["question_id"] for e in summaries) == sorted([q1, q2])
    before = views.ledger(rig.store)
    path = rig.store.path
    rig.store.close()
    reopened = InquiryStore(path)
    assert views.ledger(reopened) == before
    reopened.close()


def test_relevant_to_never_moves_a_status(rig):
    q = rig.question("Treg question")
    h1 = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    other = rig.claim("NK cells are higher in R than NR", question=q, fields={**TREG, "subject": "NK cells"})
    edge(rig, h1, other, "relevant_to")
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP)
    assert rig.status(h1) == "weak" and rig.status(other) == "untested"


def test_a_weakened_premise_reaches_its_mechanism_but_not_a_broader_association(rig):
    q = rig.question("Why do responders differ?")
    premise = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    mechanism = rig.claim("Tregs suppress CD8 cells in responders", question=q,
                          fields={"subject": "CD8", "object": "Treg", "relation": "mechanism"})
    clinical = rig.claim("Immune cells are higher in R than NR", question=q, fields={**TREG, "subject": "Immune"})
    actions.requires(rig.store, mechanism, [premise])
    fake(rig, [("Treg", -0.4, 0.01), ("Immune", 0.3, 0.02)], means={"R": [0.1, 0.4], "NR": [0.3, 0.2]})
    assert rig.status(premise) == "contradicted"
    assert rig.status(mechanism) == "insufficient"
    assert f"premise_undermined:{premise}" in rig.reasons(mechanism)
    assert rig.status(clinical) == "weak"                                  # an association with other causes


def test_a_two_premise_conclusion_is_not_settled_by_one_premise(rig):
    q = rig.question("Joint")
    a = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    b = rig.claim("NK cells are higher in R than NR", question=q, fields={**TREG, "subject": "NK cells"})
    c = rig.claim("Immune cells are higher in R than NR", question=q, fields={**TREG, "subject": "Immune"})
    actions.requires(rig.store, c, [a, b])
    fake(rig, [("Treg", 0.4, 0.01), ("Immune", 0.3, 0.02)], means={"R": [0.3, 0.4], "NR": [0.1, 0.2]},
         label="first", samples=["P01_pre", "P02_pre"], arguments={"includeSamples": ["P01_pre", "P02_pre"]})
    fake(rig, [("Immune", 0.35, 0.01)], means={"R": [0.4], "NR": [0.2]}, label="second",
         samples=["P05_pre", "P06_pre"], arguments={"includeSamples": ["P05_pre", "P06_pre"]})
    assert rig.status(c) == "weak" and f"premise_untested:{b}" in rig.reasons(c)


def test_an_accepted_cycle_does_not_reinforce_itself(rig):
    q = rig.question("Cycle")
    a = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    b = rig.claim("NK cells are higher in R than NR", question=q, fields={**TREG, "subject": "NK cells"})
    actions.requires(rig.store, b, [a])
    actions.requires(rig.store, a, [b], acceptCycle=True)
    fake(rig, [("Treg", 0.4, 0.01), ("NK cells", 0.4, 0.01)], means={"R": [0.3, 0.3], "NR": [0.1, 0.1]})
    assert rig.status(a) == "weak" and rig.status(b) == "weak"
    assert all(s != "supported" for s in (rig.status(a), rig.status(b)))


def test_two_cohorts_keep_their_own_assessments(rig, tmp_path, example_adata):
    from plexora.intelligence.tests._cases import cohortTable

    other = tmp_path / "second.h5ad"
    cohortTable(example_adata).write_h5ad(other)
    second = rig.session.open(str(other)).id
    q = rig.question("Treg across cohorts")
    h = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG, dataset=None)
    rig.store.transact("unscope", lambda tx: tx.emit("claim.updated", {"id": h, "fields": {}, "claim": {
        **{k: rig.store.claim(h)[k] for k in ("normalized", "relation", "subject", "object", "direction",
                                               "scope_fp", "identity_fp", "required_tier", "modality")},
        "tokens": rig.store.claim(h)["tokens"].split(), "scope": {"comparator": "response",
                                                                   "contrast": {"higher": "R", "lower": "NR"}}}}))
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP, label="a")
    fake(rig, [("Treg", -0.4, 0.01)], means=MEANS_DOWN, label="b", dataset=second)
    scoped = {a["scope_fp"]: a["status"] for a in rig.store.assessments(h)}
    assert rig.status(h) == "mixed"
    assert sorted(v for k, v in scoped.items() if k != rig.store.claim(h)["scope_fp"]) == ["contradicted", "weak"]


def test_two_independent_groups_that_agree_support_a_claim(rig):
    q = rig.question("Replication")
    h = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    first, second = ["P01_pre", "P04_pre", "P05_pre"], ["P02_post", "P06_post", "P07_post"]
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP, label="one", samples=first,
         arguments={"includeSamples": first})
    fake(rig, [("Treg", 0.3, 0.02)], means=MEANS_UP, label="two", samples=second,
         arguments={"includeSamples": second})
    assert rig.status(h) == "supported" and "independent_replication" in rig.reasons(h)
    assert rig.state(q) == "resolved_with_sufficient_evidence"


def test_a_frozen_claim_does_not_move(rig):
    q = rig.question("Frozen")
    h = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    actions.decide(rig.store, h, "freeze")
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP)
    assert rig.status(h) == "untested" and rig.store.links(claim=h) == []


# -- the rule table, one case each ---------------------------------------------------------------------------


def ev(ref, role="supports", *, tier="cohort", group="g1", unit="imageid", n=16, arms=(8, 8), validity="valid",
       ready=True, function="tl.compareGroups", arguments=None, transfer="native"):
    return {"role": role, "transfer": transfer, "reasons": [], "readout": {"feature": "X"},
            "evidence": {"id": f"ev_{ref}", "execution_ref": ref, "tier": tier, "independence_group": group,
                         "unit": unit, "n_replicates": n, "cohort_ready": ready, "validity": validity,
                         "function": function, "dataset": "d",
                         "record": {"per_arm": list(arms) if arms else None, "arguments": arguments or {"a": ref}}}}


CLAIM = {"required_tier": "cohort", "relation": "difference", "scope": {}}


@pytest.mark.parametrize("links, premises, status, reason", [
    ([ev("r1")], {"p": "contradicted"}, "insufficient", "premise_undermined:p"),
    ([], {}, "untested", "no_evidence"),
    ([ev("r1", validity="stale")], {}, "untested", "all_evidence_stale"),
    ([ev("r1", ready=False)], {}, "insufficient", "comparison_without_cohort_evidence"),
    ([ev("r1", arms=(2, 2))], {}, "insufficient", "underpowered"),
    ([ev("r1", "tests")], {}, "insufficient", "nonsignificant_only"),
    ([ev("r1"), ev("r2", "challenges", group="g2")], {}, "mixed", "sign_disagreement"),
    ([ev("r1", arguments={"same": 1}), ev("r2", "tests", arguments={"same": 1})], {}, "mixed", "q_crossing"),
    ([ev("r1"), ev("r2", "tests", group="g2")], {}, "mixed", "not_repeated"),
    ([ev("r1", "challenges")], {}, "contradicted", "opposite_direction"),
    ([ev("r1"), ev("r2", group="g2")], {}, "supported", "independent_replication"),
    ([ev("r1")], {}, "weak", "single_group"),
    ([ev("r1", "contextual_support", transfer="cross_cohort")], {}, "weak", "contextual_only"),
])
def test_each_rule_of_the_table(links, premises, status, reason):
    found = assess.assess(CLAIM, links, premises=premises)
    assert found["status"] == status and reason in found["reasons"]


def test_a_description_described_is_supported():
    found = assess.assess({"required_tier": "descriptive", "relation": "descriptive", "scope": {}},
                          [ev("r1", tier="descriptive")])
    assert found["status"] == "supported" and "descriptive_only" in found["reasons"]


def test_the_same_samples_count_once():
    found = assess.assess(CLAIM, [ev("r1", n=16), ev("r2", n=12)])
    assert found["status"] == "weak" and "duplicate_evidence:r2" in found["reasons"]


def test_other_patients_who_did_not_show_it_make_a_claim_mixed_only_when_as_many():
    """At least as many per arm as the smallest result that showed it, and at least three: fewer can miss a real one."""
    shown = [ev("big", arms=(12, 12)), ev("small", group="g2", arms=(5, 6))]
    failed = assess.assess(CLAIM, [*shown, ev("null", "tests", group="g3", arms=(5, 9))])
    assert failed["status"] == "mixed" and failed["reasons"][:2] == ["not_repeated", "null_elsewhere:null"]
    fewer = assess.assess(CLAIM, [*shown, ev("null", "tests", group="g3", arms=(4, 9))])
    assert fewer["status"] == "supported" and "null_elsewhere:null" in fewer["reasons"]
    assert "not_repeated" not in fewer["reasons"]
    # Two per arm never decides, even against a result as small.
    tiny = assess.assess(CLAIM, [ev("r1", arms=(2, 2)), ev("r2", group="g1", arms=(8, 8), role="tests"),
                                 ev("null", "tests", group="g2", arms=(2, 2))])
    assert tiny["status"] != "mixed" and "null_elsewhere:null" in tiny["reasons"]


def test_a_null_moves_nothing_when_it_is_stale_or_not_from_a_cohort_test_or_from_the_same_patients():
    alone = assess.assess(CLAIM, [ev("r1")])
    for null in (ev("null", "tests", group="g2", validity="stale"), ev("null", "tests", group="g2", ready=False),
                 ev("null", "tests")):
        found = assess.assess(CLAIM, [ev("r1"), null])
        assert (found["status"], "single_group" in found["reasons"]) == (alone["status"], True)
        assert "not_repeated" not in found["reasons"]


def test_the_new_reasons_are_said_in_words_and_the_rules_have_a_new_version():
    told = assess.assess(CLAIM, [ev("r1"), ev("r2", "tests", group="g2")])
    assert told["rule_version"] == "4"
    assert [w["text"] for w in assess.words(told["reasons"])] == [
        "other patients, at least as many, did not show it", "a result from other patients did not show it (r2)"]


def test_an_open_assumption_and_an_untested_premise_cap_at_weak():
    links = [ev("r1"), ev("r2", group="g2")]
    assert assess.assess(CLAIM, links, assumptions=["a1"])["status"] == "weak"
    assert assess.assess(CLAIM, links, premises={"p": "untested"})["status"] == "weak"
    assert assess.assess(CLAIM, links, premises={"p": "supported"})["status"] == "supported"


def test_a_rival_nobody_tested_is_told_and_never_lowers_a_claim():
    """Every result has other explanations: naming one is good practice, not a penalty (owner, 2026-12-31)."""
    links = [ev("r1"), ev("r2", group="g2")]
    assert assess.assess(CLAIM, links)["status"] == "supported"
    standing = assess.assess(CLAIM, links, rivals={"density": "untested"})
    assert standing["status"] == "supported" and "rival_standing:density" in standing["reasons"]
    ruled_out = assess.assess(CLAIM, links, rivals={"density": "contradicted"})
    assert ruled_out["status"] == "supported" and "rival_standing:density" not in ruled_out["reasons"]
    untested = assess.assess(CLAIM, [], rivals={"density": "untested"})
    assert untested["status"] == "untested" and "rival_standing:density" in untested["reasons"]


def test_a_rival_linked_or_ruled_out_reassesses_the_claim_it_competes_with(rig):
    q = rig.question("Do responders have more Tregs?")
    h1 = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    rival = rig.claim("NK cells are higher in R than NR", question=q, fields={**TREG, "subject": "NK cells"})
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP, arguments={"groupBy": "response", "run": 1})
    actions.link(rig.store, "alternative_to", h1, rival)
    assert rig.status(h1) == "weak" and f"rival_standing:{rival}" in rig.reasons(h1)
    # Only the rival's evidence moves; the claim is reassessed because its reasons name the rival.
    fake(rig, [("NK cells", -0.4, 0.01)], label="nk", means={"R": [0.1], "NR": [0.3]},
         arguments={"groupBy": "response", "run": 2})
    assert rig.status(rival) == "contradicted"
    assert f"rival_standing:{rival}" not in rig.reasons(h1)


def test_a_result_over_every_sample_says_nothing_about_a_difference_between_groups(rig):
    """"More in R" needs R and NR compared: a strong test against chance over all of them does not support it."""
    claim = {"scope": {"contrast": {"higher": "R", "lower": "NR"}}}
    assert propagate._fits(claim, {"record": {"arguments": {}}}) == (False, "not_compared")
    assert propagate._fits(claim, {"record": {"arguments": {"groupBy": "response"}}}) == (True, "")
    assert propagate._fits(claim, {"record": {"arguments": {}, "groups": ["NR", "R"]}}) == (True, "")
    assert propagate._fits({"scope": {}}, {"record": {"arguments": {}}}) == (True, "")
