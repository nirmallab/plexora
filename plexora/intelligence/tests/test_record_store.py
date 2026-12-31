"""The investigation's store: an append-only log, projections it rebuilds
exactly, one revision per transaction, idempotent keys, an outbox that tells
once, and SQLite's WAL only where it is safe."""

from __future__ import annotations

import subprocess
import sys

import pytest

from plexora.intelligence.record import actions, propagate
from plexora.intelligence.record.store import (MIGRATIONS, PROJECTIONS, InquiryStore, StoreError, _journalMode)


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "inquiry.sqlite")
    yield held
    held.close()


def _claim(tx, text, n):
    made = actions.addClaim(tx, f"{text} {n}", by="user", fields={"subject": f"S{text}{n}", "object": "response",
                                                                   "relation": "difference"})
    return made["id"]


def test_a_new_store_is_migrated_to_the_latest_schema(store):
    assert store.userVersion() == MIGRATIONS[-1][0]
    assert store.revision() == 0
    assert store.snapshot()["nodes"] == []


def test_a_thousand_events_replay_to_the_same_projections_after_a_reopen(tmp_path):
    path = tmp_path / "inquiry.sqlite"
    store = InquiryStore(path)
    for batch in range(40):
        def work(tx, batch=batch):
            question = actions.addQuestion(tx, f"question {batch}", by="user")
            for n in range(4):
                claim = _claim(tx, f"claim {batch}", n)
                actions._edge(tx, question, claim, "motivates")
                for m in range(3):
                    tx.emit("node.updated", {"id": claim, "fields": {"props": {"note": f"{batch}.{n}.{m}"}}})
            diff = propagate.reassess(tx, tx.claimsOf(question))
            propagate.finish(tx, diff)
        store.transact(f"batch:{batch}", work)
    events = len(store.events())
    assert events >= 1000
    before = store.snapshot()
    store.close()
    reopened = InquiryStore(path)
    assert reopened.snapshot() == before
    assert reopened.replay() == before["revision"]
    assert reopened.snapshot() == before
    assert len(reopened.events()) == events
    reopened.close()


def test_a_key_seen_before_applies_nothing(store):
    made, revision = store.transact("ask:1", lambda tx: actions.addQuestion(tx, "Do responders differ?", by="user"))
    again, none = store.transact("ask:1", lambda tx: actions.addQuestion(tx, "Do responders differ?", by="user"))
    assert revision == 1 and again is None and none is None
    assert len(store.nodes("question")) == 1


def test_a_transaction_that_fails_half_way_leaves_nothing(store):
    def work(tx):
        actions.addQuestion(tx, "first", by="user")
        tx.emit("node.updated", {"id": "missing", "fields": {"title": "x"}})
    with pytest.raises(StoreError):
        store.transact("broken", work)
    assert store.nodes("question") == [] and store.revision() == 0 and store.events() == []
    assert store.seen("broken") is None


def test_one_transaction_is_one_revision_and_a_stale_reader_is_refused(store):
    def work(tx):
        for n in range(3):
            actions.addQuestion(tx, f"q{n}", by="user")
    _, revision = store.transact("three", work)
    assert revision == 1 and {e["revision"] for e in store.events()} == {1}
    with pytest.raises(StoreError) as refused:
        store.transact("late", lambda tx: actions.addQuestion(tx, "late", by="user"), ifRevision=0)
    assert refused.value.code == "conflict"


def test_the_outbox_is_delivered_once_and_survives_a_crash_before_delivery(tmp_path):
    path = tmp_path / "inquiry.sqlite"
    store = InquiryStore(path)

    def work(tx):
        question = actions.addQuestion(tx, "q", by="user")
        propagate.finish(tx, {"claims": [], "questions": [], "nodes": [question]}, raiseConsults=False)
    store.transact("one", work)
    [pending] = store.undelivered()
    assert pending["topic"] == "inquiry.revision" and pending["payload"]["revision"] == 1
    store.close()                                                  # crash before delivery
    reopened = InquiryStore(path)
    [again] = reopened.undelivered()
    assert again["id"] == pending["id"]
    reopened.delivered([again["id"]])
    assert reopened.undelivered() == []
    reopened.close()


def test_wal_only_on_a_local_disk():
    assert _journalMode("/Volumes/lab/project/inquiry.sqlite") == "DELETE"
    assert _journalMode("/net/server/share/inquiry.sqlite") == "DELETE"
    assert _journalMode("/Users/x/Partners Dropbox/inquiry.sqlite") == "DELETE"
    assert _journalMode("/Users/x/sessions/inquiry.sqlite") == "WAL"


def test_wal_can_be_forced_off(monkeypatch, tmp_path):
    monkeypatch.setenv("SCIMAPPRO_INQUIRY_WAL", "0")
    store = InquiryStore(tmp_path / "inquiry.sqlite")
    assert store.journalMode == "DELETE"
    store.close()


def test_every_projection_is_replayed_and_nothing_derived_is(store):
    assert "cards" not in PROJECTIONS and "intakes" not in PROJECTIONS
    store.keepCard("k", subject_type="claim", subject_id="c", level="L2", role="planner", source_hash="h",
                   generator_version="1", content={"x": 1})
    store.replay()
    assert store.card("k") is None


def test_importing_the_investigation_loads_no_mcp_harness_or_spatialagents():
    code = ("import sys; import plexora.intelligence.record.store, plexora.intelligence.record.propagate, "
            "plexora.intelligence.record.planner, plexora.intelligence.record.compile, "
            "plexora.intelligence.record.packets; "
            "bad = [m for m in sys.modules if m.startswith(('scimappro.ai._mcp', 'scimappro.ai._harness', "
            "'spatialagents', 'mcp'))]; print(','.join(bad))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ""
