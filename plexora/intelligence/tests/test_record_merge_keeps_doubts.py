"""Two claims found to be one keep every open doubt: the merged claim's objection holds the claim it joined."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions
from plexora.intelligence.tests._cases import Rig

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def doubt(rig, claim, aid="as_batch"):
    def work(tx):
        tx.emit("assumption.created", {"id": aid, "type": "assumption", "title": "Batch", "text": "It could be batch",
                                       "kind": "confound", "state": "open", "props": {}, "by": {"kind": "person"}})
        actions._edge(tx, claim, aid, "confounded_by")  # noqa: SLF001
        tx.emit("rule.added", {"id": f"ru_{aid}", "conclusion": claim, "kind": "depends_on_assumption",
                               "operator": "all", "review": "person", "premises": [{"premise": aid, "role": "assumption"}]})
    rig.store.transact(f"doubt:{aid}", work)


def test_the_merged_claims_open_doubt_moves_to_the_claim_it_joined(rig):
    q = rig.question("Tregs and response")
    kept = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    merged = rig.claim("Responders carry more Tregs", question=q, fields=TREG)
    doubt(rig, merged)
    actions.decide(rig.store, merged, "merge", fields={"into": kept})
    rules = rig.store.rulesFor(kept)
    assert [r["id"] for r in rules] == ["ru_as_batch"]
    assert rules[0]["premises"] == [{"premise": "as_batch", "role": "assumption"}]
    assert rig.store.rulesFor(merged) == []


def test_a_rule_that_would_rest_on_itself_after_the_merge_is_retired(rig):
    q = rig.question("Tregs and response")
    kept = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    merged = rig.claim("Responders carry more Tregs", question=q, fields=TREG)

    def work(tx):
        tx.emit("rule.added", {"id": "ru_loop", "conclusion": kept, "kind": "depends_on", "operator": "all",
                               "premises": [{"premise": merged, "role": "premise"}]})
    rig.store.transact("loop", work)
    actions.decide(rig.store, merged, "merge", fields={"into": kept})
    assert "ru_loop" not in [r["id"] for r in rig.store.rulesFor(kept)]
