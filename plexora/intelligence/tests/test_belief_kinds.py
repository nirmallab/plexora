"""The kind of a statement is decided by code from what it rests on."""

from __future__ import annotations

import pytest

from plexora.intelligence.belief import kinds


def claim(relation="difference", **props):
    return {"node_type": "claim", "relation": relation, "props": props}


def said(status, ceiling="cohort", reasons=()):
    return {"status": status, "ceiling": ceiling, "reasons": list(reasons)}


@pytest.mark.parametrize("node, assessment, kind", [
    (claim(source="PMID 1"), None, "known"),
    (claim(quote="CD3 marks T cells"), said("contradicted"), "known"),
    (claim(), said("supported", ceiling="within-image"), "observed"),
    (claim(), said("supported"), "tested"),
    (claim(), said("mixed"), "tested"),
    (claim(), said("supported", reasons=["independent_replication"]), "repeated"),
    (claim(), said("supported", reasons=["independent_replication:run1"]), "repeated"),
    (claim(), said("mixed", reasons=["independent_replication"]), "tested"),
    (claim(interpretation=True), said("supported"), "reading"),
    (claim("mechanism"), said("supported"), "reading"),
    (claim("causal", source="PMID 1"), None, "reading"),
    ({"node_type": "assumption", "props": {"source": "PMID 1"}}, None, "assumed"),
    (claim(), None, "assumed"),
    (claim(), said("untested"), "assumed"),
    (claim(), said("insufficient"), "assumed"),
    ({"node_type": "claim", "relation": "difference", "props": None}, {}, "assumed"),
])
def test_the_kind_follows_what_the_statement_rests_on(node, assessment, kind):
    assert kinds.of(node, assessment) == kind


def test_every_kind_has_a_word():
    assert set(kinds.WORDS) == set(kinds.KINDS) and len(kinds.KINDS) == 6


def test_a_claim_that_is_not_in_the_record_is_assumed():
    class Reader:
        claim = node = staticmethod(lambda ident: None)

    assert kinds.forClaim(Reader(), "nothing") == "assumed"
