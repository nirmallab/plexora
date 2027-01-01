"""What a claim is, independent of its wording: identity fingerprints,
reconciliation that never merges on similar words, and the graph's contracts
(unknown relations refused, premise cycles refused, closure in order)."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, graph, identity, reconcile
from plexora.intelligence.record.store import InquiryStore

VOCABULARY = {"markers": ["PD-1", "CD8", "CD68"], "populations": ["Macrophage", "T cell", "CD8 T cell"],
              "levels": {"response": ["R", "NR"], "site": ["primary", "metastatic"]}}


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "inquiry.sqlite")
    yield held
    held.close()


def norm(text, **fields):
    return identity.normalise(text, fields or None, vocabulary=VOCABULARY)


def test_the_identity_of_a_claim_survives_case_plurals_and_rewording():
    a = norm("Macrophages are near CD8 T cells")
    b = norm("macrophage near cd8 t cell")
    assert a["relation"] == b["relation"] == "proximity"
    assert a["identity_fp"] == b["identity_fp"]


def test_an_association_and_a_cause_are_never_the_same_claim(store):
    association = norm("Macrophage proximity is associated with PD-1 expression")
    cause = norm("Macrophages cause T cell exhaustion")
    assert association["relation"] == "proximity" and cause["relation"] == "causal"
    assert association["identity_fp"] != cause["identity_fp"]
    store.transact("a", lambda tx: actions.addClaim(tx, association["text"], by="user", vocabulary=VOCABULARY))
    found = reconcile.candidates(store, cause)
    assert not any(c["kind"] == "identical" for c in found)
    assert reconcile.decide(cause, found)["decision"] != "reuse"


def test_primary_and_metastatic_are_two_claims_one_a_scope_variant(store):
    primary = norm("CD8 T cells are higher in responders in primary melanoma", subject="CD8 T cell",
                   object="response", relation="difference")
    metastatic = norm("CD8 T cells are higher in responders in metastatic melanoma", subject="CD8 T cell",
                      object="response", relation="difference")
    assert primary["scope"]["condition"] == "primary" and metastatic["scope"]["condition"] == "metastatic"
    assert primary["identity_fp"] != metastatic["identity_fp"]
    store.transact("p", lambda tx: actions.addClaim(tx, primary["text"], by="user", vocabulary=VOCABULARY,
                                                   fields={"subject": "CD8 T cell", "object": "response",
                                                           "relation": "difference"}))
    found = reconcile.candidates(store, metastatic)
    assert found[0]["kind"] == "scope_variant"
    decided = reconcile.decide(metastatic, found)
    assert decided["decision"] == "branch" and decided["relation"] == "relevant_to"


def test_a_narrower_scope_branches_as_a_specialisation(store):
    general = norm("CD8 T cells are higher in responders", subject="CD8 T cell", object="response",
                   relation="difference")
    narrow = norm("CD8 T cells are higher in responders in primary melanoma", subject="CD8 T cell",
                  object="response", relation="difference")
    store.transact("g", lambda tx: actions.addClaim(tx, general["text"], by="user", vocabulary=VOCABULARY,
                                                   fields={"subject": "CD8 T cell", "object": "response",
                                                           "relation": "difference"}))
    decided = reconcile.decide(narrow, reconcile.candidates(store, narrow))
    assert decided == {"decision": "branch", "target": decided["target"], "relation": "specializes"}


def test_an_identical_claim_is_reused_and_nothing_related_is_created(store):
    claim = norm("Treg proportion is higher in R than NR")
    assert claim["scope"]["contrast"] == {"higher": "R", "lower": "NR"}
    assert reconcile.decide(claim, [])["decision"] == "create"
    store.transact("c", lambda tx: actions.addClaim(tx, claim["text"], by="user", vocabulary=VOCABULARY))
    again = norm("TREG proportions higher in R than NR")
    decided = reconcile.decide(again, reconcile.candidates(store, again))
    assert decided["decision"] == "reuse"


def test_unrelated_sentences_without_known_terms_never_collide():
    a = norm("Is the stroma denser near vessels?")
    b = norm("Does the tumour bed look fibrotic?")
    assert a["identity_fp"] != b["identity_fp"]


def test_the_tier_a_claim_needs_follows_its_relation():
    assert norm("CD8 higher in R than NR")["required_tier"] == "cohort"
    assert norm("Macrophages are near CD8 T cells")["required_tier"] == "within-image"
    assert norm("What cell types are there?")["required_tier"] == "unknown", "no relation is stated: none is guessed"
    assert norm("What cell types are there?", relation="descriptive")["required_tier"] == "descriptive"


def test_a_claim_with_its_structure_is_never_read_from_its_words():
    """A declared test gives the relation, the terms, the direction and the scope: a sentence that names a tissue, an
    outcome or a cause changes none of them, in any language."""
    fields = {"relation": "difference", "subject": "CD8 T cell", "object": "", "direction": "up",
              "scope": {"dataset": "d1", "comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
    plain = identity.normalise("h1", fields, vocabulary=VOCABULARY, structured=True)
    for text in ("CD8 T cells are lower in responders because macrophages cause exhaustion in metastatic melanoma",
                 "CD8 T cells near Macrophage predict survival", "Les lymphocytes T CD8 sont plus nombreux", "応答群で多い"):
        said = identity.normalise(text, fields, vocabulary=VOCABULARY, structured=True)
        assert {k: said[k] for k in ("relation", "direction", "subject", "object", "scope", "required_tier")} == \
            {k: plain[k] for k in ("relation", "direction", "subject", "object", "scope", "required_tier")}, text
        assert said["identity_fp"] == plain["identity_fp"] and said["scope_fp"] == plain["scope_fp"]
    assert plain["required_tier"] == "cohort" and set(plain["scope"]) == {"dataset", "comparator", "contrast"}
    # Read from its words, the same sentence is another claim: that is what the structure replaces.
    assert norm("CD8 T cells near Macrophage predict survival", **fields)["scope"].get("outcome") == "survival"


def test_a_sentence_that_states_no_relation_is_unknown_and_moves_nothing_by_itself():
    from plexora.intelligence.record import assess, evidence

    said = norm("Les lymphocytes T CD8 sont plus nombreux")
    assert (said["relation"], said["direction"], said["required_tier"]) == ("unknown", "unknown", "unknown")
    assert norm("CD8 T cell and Macrophage")["required_tier"] == "unknown"
    # A column of the data in the sentence is a comparison whatever the words are.
    assert norm("CD8 T cell R NR")["required_tier"] == "cohort"

    def link(role, tier, group="g1"):
        return {"role": role, "evidence": {"id": f"e{group}", "execution_ref": f"r{group}", "validity": "valid", "tier": tier,
                                           "independence_group": group, "cohort_ready": tier == "cohort",
                                           "n_replicates": 12, "record": {"per_arm": [6, 6]}}}

    for tier in ("descriptive", "within-image", "cohort"):
        found = assess.assess(said, [link("supports", tier)])
        assert found["status"] == "weak" and "single_group" in found["reasons"], (tier, found)
        assert not any(r.startswith(("below_required_tier", "descriptive_only", "comparison_without")) for r in found["reasons"])
    # One result that did not reach significance is a test that found nothing, never support for a description.
    assert evidence.role({"q": .4, "effect": 1.}, said)[0] == "tests"
    assert evidence.role({"q": .4, "effect": 1.}, {**said, "relation": "descriptive"})[0] == "supports"


def test_unknown_relations_and_wrong_types_are_refused():
    with pytest.raises(graph.GraphError):
        graph.validateEdge("causes", "claim", "claim")
    with pytest.raises(graph.GraphError):
        graph.validateEdge("premise_of", "question", "claim")
    graph.validateEdge("relevant_to", "question", "evidence")
    assert "relevant_to" not in graph.PROPAGATES and "premise_of" in graph.PROPAGATES


def test_a_premise_cycle_is_refused_unless_a_person_accepts_it(store):
    def make(tx):
        return [actions.addClaim(tx, f"claim {n}", by="user", fields={"subject": f"X{n}"})["id"] for n in range(3)]
    ids, _ = store.transact("three", make)
    actions.requires(store, ids[1], [ids[0]])
    actions.requires(store, ids[2], [ids[1]])
    with pytest.raises(actions.ActionError):
        actions.requires(store, ids[0], [ids[2]])
    accepted = actions.requires(store, ids[0], [ids[2]], acceptCycle=True)
    assert accepted["accepted_cycle"] is True
    walked = graph.closure(store, [ids[0]])
    assert sorted(walked["order"][0]) == sorted(ids) and len(walked["order"]) == 1


def test_closure_puts_premises_before_conclusions(store):
    def make(tx):
        return [actions.addClaim(tx, f"claim {n}", by="user", fields={"subject": f"Y{n}"})["id"] for n in range(4)]
    a, b, c, d = store.transact("four", make)[0]
    actions.requires(store, c, [a, b])
    actions.requires(store, d, [c])
    order = [x for component in graph.closure(store, [a])["order"] for x in component]
    assert order.index(a) < order.index(c) < order.index(d) and b not in order


def test_closure_says_when_it_was_cut_short(store):
    def make(tx):
        return [actions.addClaim(tx, f"chain {n}", by="user", fields={"subject": f"Z{n}"})["id"] for n in range(6)]
    ids, _ = store.transact("chain", make)
    for premise, conclusion in zip(ids, ids[1:]):
        actions.requires(store, conclusion, [premise])
    walked = graph.closure(store, [ids[0]], maxDepth=2)
    assert walked["truncated"] is True
