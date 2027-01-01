"""The run ledger: one entry per move in the record's log, once, with what became of its steps and what it moved."""

from __future__ import annotations

import time

import pytest

from plexora.intelligence.loop import ledger
from plexora.intelligence.record import actions
from plexora.intelligence.record.store import InquiryStore


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "study.sqlite")
    yield held
    held.close()


def _move(i, **more):
    return {"id": f"run_1:{i}", "kind": "question", "run": "run_1", "question": "q1", "conversation": "c1",
            "at": 1000.0 + i, "seconds": 12, "credits": 0.5, "tokens": {"input": 100, "output": 20}, "calls": 3,
            "steps": [f"cell_{i}"], **more}


def test_a_move_is_kept_once_and_read_back_in_order(store):
    first = ledger.record(store, _move(0))
    assert first["revision"] is not None
    assert ledger.record(store, _move(0))["revision"] is None     # the same move twice is one entry
    ledger.record(store, _move(1, role="reviewer", kind="review"))
    moves = ledger.moves(store)
    assert [m["id"] for m in moves] == ["run_1:0", "run_1:1"]
    assert moves[0]["tokens"] == {"input": 100, "cache_read": 0, "cache_write": 0, "output": 20}
    assert moves[1]["role"] == "reviewer" and moves[0]["kept"] == ["cell_0"]
    assert ledger.moves(store, run="other") == [] and len(ledger.moves(store, conversation="c1")) == 2


def test_a_step_a_person_removed_shows_as_discarded_and_totals_count_by_role(store):
    ledger.record(store, _move(0))
    ledger.record(store, _move(1, role="reader", credits=0.25, refused=2))
    ledger.discarded(store, ["cell_1"])
    moves = ledger.moves(store)
    assert moves[1]["discarded"] == ["cell_1"] and moves[1]["kept"] == []
    total = ledger.totals(moves)
    assert total["moves"] == 2 and total["credits"] == 0.75 and total["refused"] == 2
    assert total["discarded"] == 1 and total["kept"] == 1 and total["tokens"]["input"] == 200
    assert set(total["by_role"]) == {"analyst", "reader"} and total["by_role"]["reader"]["credits"] == 0.25
    assert total["by_kind"]["question"]["moves"] == 2


def test_the_ledger_is_history_only_and_survives_a_replay(store):
    claim = store.transact("c", lambda tx: actions.addClaim(tx, "B cells sit near T cells", by="user"))[0]["id"]
    before = store.snapshot()
    ledger.record(store, _move(0))
    assert store.snapshot()["nodes"] == before["nodes"] and store.status(claim) == "untested"
    store.replay()
    assert [m["id"] for m in ledger.moves(store)] == ["run_1:0"]


def test_changed_names_the_claims_whose_word_moved_between_two_moments(store):
    claim = store.transact("c", lambda tx: actions.addClaim(tx, "B cells sit near T cells", by="user"))[0]["id"]
    start = time.time()
    time.sleep(0.01)
    assert ledger.changed(store, start, time.time()) == []
    store.transact("a", lambda tx: tx.emit("assessment.computed", {
        "claim_id": claim, "scope_fp": store.claim(claim)["scope_fp"], "evidence_set_hash": "x", "status": "weak"}))
    assert ledger.changed(store, start, time.time() + 1) == [claim]
    assert ledger.changed(store, time.time() + 1, time.time() + 2) == []


def test_a_move_without_an_id_is_refused(store):
    with pytest.raises(ValueError):
        ledger.record(store, {"kind": "turn"})
