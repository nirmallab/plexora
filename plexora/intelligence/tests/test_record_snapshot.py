"""Backups through SQLite's backup API, with a manifest, pruned to the last
few; a restore that checks its file, keeps the one it replaces and replays to
the same state; and a backup taken while others commit is consistent."""

from __future__ import annotations

import json
import threading

import pytest

from plexora.intelligence.record import actions, synthetic, views
from plexora.intelligence.record.store import InquiryStore, StoreError


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "workspace" / "inquiry.sqlite")
    yield held
    held.close()


def test_a_backup_has_a_manifest_and_old_ones_are_pruned(store, tmp_path):
    synthetic.build(store, 20)
    made = []
    for n in range(4):
        store.transact(f"q{n}", lambda tx, n=n: actions.addQuestion(tx, f"q{n}", by="user"))
        made.append(store.snapshotBackup(keep=2))
    kept = sorted((tmp_path / "workspace" / "snapshots").glob("inquiry-*.sqlite"))
    assert len(kept) <= 2
    manifest = json.loads(kept[-1].with_suffix(".json").read_text())
    assert manifest["revision"] == store.revision() and manifest["sha256"] and "restore" in manifest


def test_a_restore_replays_to_the_same_state_and_keeps_the_old_file(store, tmp_path):
    synthetic.build(store, 30)
    ledger = views.ledger(store)
    backup = store.snapshotBackup()
    store.transact("later", lambda tx: actions.addQuestion(tx, "after the backup", by="user"))
    path = store.path
    done = InquiryStore.restore(path, backup["file"])
    assert done["replayed_equal"] and done["quick_check"] == "ok" and done["before"]
    reopened = InquiryStore(path)
    assert views.ledger(reopened) == ledger
    reopened.close()


def test_a_damaged_backup_is_refused(store, tmp_path):
    synthetic.build(store, 10)
    backup = store.snapshotBackup()
    with open(backup["file"], "ab") as stream:
        stream.write(b"tampered")
    with pytest.raises(StoreError):
        InquiryStore.restore(store.path, backup["file"])


def test_a_backup_during_commits_is_consistent(store, tmp_path):
    synthetic.build(store, 10)
    stop = threading.Event()

    def writer():
        n = 0
        while not stop.is_set():
            store.transact(f"w{n}", lambda tx, n=n: actions.addQuestion(tx, f"w{n}", by="user"))
            n += 1
    thread = threading.Thread(target=writer)
    thread.start()
    try:
        backups = [store.snapshotBackup(tmp_path / "b", keep=0) for _ in range(3)]
    finally:
        stop.set()
        thread.join()
    for backup in backups:
        copy = InquiryStore(backup["file"])
        assert copy.quickCheck() == "ok"
        snap = copy.snapshot()
        copy.replay()
        assert copy.snapshot() == snap
        copy.close()
