"""Many writers in one process: no lost events, one revision per
transaction, a stale reader refused, and a result whose data moved while it
ran held back until a person rebases or discards it."""

from __future__ import annotations

import threading

import pytest

from plexora.intelligence.record import actions, journal
from plexora.intelligence.record.store import InquiryStore, StoreError
from plexora.intelligence.tests._cases import Rig


def test_eight_writers_lose_nothing(tmp_path):
    store = InquiryStore(tmp_path / "inquiry.sqlite")
    errors = []

    def writer(w):
        try:
            for n in range(25):
                store.transact(f"{w}:{n}", lambda tx, w=w, n=n: actions.addQuestion(tx, f"{w}-{n}", by="user"))
        except Exception as problem:  # noqa: BLE001
            errors.append(problem)
    threads = [threading.Thread(target=writer, args=(w,)) for w in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(store.nodes("question")) == 200 and store.revision() == 200
    assert sorted(r["revision"] for r in store.revisions()) == list(range(1, 201))
    store.close()


def test_a_decision_on_a_stale_revision_is_a_conflict(tmp_path):
    store = InquiryStore(tmp_path / "inquiry.sqlite")
    question, _ = store.transact("q", lambda tx: actions.addQuestion(tx, "q", by="user"))
    seen = store.revision()
    store.transact("other", lambda tx: actions.addQuestion(tx, "another", by="user"))
    with pytest.raises(actions.ActionError) as refused:
        actions.decide(store, question, "pin", ifRevision=seen)
    assert refused.value.code == "conflict"
    actions.decide(store, question, "pin", ifRevision=store.revision())
    store.close()


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def test_a_result_whose_data_moved_while_it_ran_waits_for_a_person(rig):
    from scimappro.catalog import artifacts
    from scimappro.catalog import execution as _execution

    [claim] = rig.ask("Is the proportion of Unknown cells higher in R than NR?")["claim_ids"]
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    late = _execution.execute(rig.session, "tl.compareGroups", rig.dataset,
                              {"groupBy": "response", "replicateBy": "imageid", "values": "kmeans", "label": "late"})
    row = rig.session.entry(late["execution_ref"])
    artifacts.fromExecution(rig.session, row, late)
    moved = _execution.execute(rig.session, "tl.cluster", rig.dataset, {"method": "kmeans", "k": 4, "label": "kmeans"})
    journal.record(rig.session, rig.store, rig.session.entry(moved["execution_ref"]), factsFor=rig.facts)
    journal.record(rig.session, rig.store, row, factsFor=rig.facts, aliasesFor=rig.aliases, live=True)
    held = rig.store.evidenceByRef(row["execution_id"])
    assert held["validity"] == "quarantined" and held["validity_detail"]["reasons"][0].startswith("basis_moved:")
    [consult] = [c for c in rig.store.consults() if c["trigger"] == "stale_result"]
    actions.feedback(rig.store, "correction", "Discard", consult_id=consult["id"])
    assert rig.store.evidenceByRef(row["execution_id"])["validity"] == "stale"
    assert rig.store.consult(consult["id"])["state"] == "answered"
    assert claim
