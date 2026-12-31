"""Which datasets are the same patients: inferred from identical content or
shared sample ids, declared by a person for anything else, and the family
an independence group is keyed on."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import cohorts
from plexora.intelligence.record.store import InquiryStore


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "inquiry.sqlite")
    yield held
    held.close()


def reg(store, dataset, ids, identity=None, modality="imaging"):
    store.transact(f"r:{dataset}", lambda tx: cohorts.register(tx, dataset, {
        "identity_fp": identity or dataset, "sample_ids": ids, "modality": modality, "measured": ["CD8"]}))


def test_shared_sample_ids_make_matched_or_partial_cohorts(store):
    reg(store, "img", [f"P{i}" for i in range(10)])
    reg(store, "rna", [f"P{i}" for i in range(10)], modality="scRNASeq")
    reg(store, "half", [f"P{i}" for i in range(5)] + [f"Q{i}" for i in range(5)])
    reg(store, "other", [f"Z{i}" for i in range(10)])
    assert cohorts.matchedness(store, "img", "rna") == "matched_patient"
    assert cohorts.matchedness(store, "img", "half") == "partially_matched"
    assert cohorts.matchedness(store, "img", "other") == "unknown"
    assert cohorts.family(store, "rna") == cohorts.family(store, "img")
    assert cohorts.family(store, "other") != cohorts.family(store, "img")


def test_identical_content_is_the_same_specimen(store):
    reg(store, "a", ["x"], identity="same")
    reg(store, "b", ["y"], identity="same")
    assert cohorts.matchedness(store, "a", "b") == "matched_same_specimen"


def test_only_a_person_declares_independence_or_serial_sections(store):
    reg(store, "a", ["x"])
    reg(store, "b", ["y"])
    with pytest.raises(PermissionError):
        store.transact("d1", lambda tx: cohorts.declare(tx, "a", "b", "independent_cohort",
                                                        by={"kind": "model", "name": "m"}))
    store.transact("d2", lambda tx: cohorts.declare(tx, "a", "b", "serial_section",
                                                    by={"kind": "person", "name": "u"}))
    assert cohorts.matchedness(store, "a", "b") == "serial_section"
    assert cohorts.family(store, "a") == cohorts.family(store, "b")
    reg(store, "a", ["x", "z"])                                     # a re-registration never undoes a person
    assert store.relationship("a", "b")["basis"] == "declared"


# -- similarity: proposed, never inferred ---------------------------------------------------------------

PANEL = ["CD3", "CD4", "CD8A", "CD20", "CD45", "CD68", "CD31", "ECAD", "KERATIN", "SMA", "KI67", "FOXP3", "PD1",
         "PDL1", "DNA1"]
GENES = [f"GENE{i:03d}" for i in range(60)]


def facts(dataset, ids, *, markers=PANEL, modality="imaging", source=None, columns=None, levels=None, **extra):
    """A dataset's facts as `journal.facts` hands them to `register`, the profile's fields included."""
    return {"identity_fp": dataset, "label": dataset, "sample_column": "imageid", "sample_ids": ids,
            "modality": modality, "measured": list(markers), "markers": list(markers),
            "columns": columns or ["imageid", "patient", "arm", "phenotype", "X_centroid", "Y_centroid"],
            "levels": levels if levels is not None else {"arm": ["responder", "non-responder"],
                                                         "phenotype": ["T cell", "Tumour", "Stroma"]},
            "source": source or f"/data/{dataset}/{dataset}.h5ad", "resolution": "cell",
            "platform": "cell-table", "cells": 5000, **extra}


def put(store, dataset, f, key=None):
    store.transact(key or f"r:{dataset}:{len(store.events())}", lambda tx: cohorts.register(tx, dataset, f))


def images(prefix, n=6):
    return [f"{prefix}{i:02d}_img{j}" for i in range(n // 2) for j in (0, 1)]


def cohortConsults(store):
    return [c for c in store.consults() if c["trigger"] == "cohort_relationship"]


def test_a_similar_panel_and_arms_propose_a_similar_cohort_and_change_nothing(store):
    put(store, "siteA", facts("siteA", images("P"), source="/data/siteA/trial_a.h5ad"))
    put(store, "siteB", facts("siteB", images("Q"), markers=PANEL[:-1] + ["CD11C"],
                              source="/data/siteB/trial_b.h5ad"))
    [proposal] = store.cohortProposals(state="open")
    assert proposal["proposed"] == "similar_cohort" and proposal["score"] >= cohorts.SIMILAR_AT
    assert set(proposal["features"]) == set(cohorts.WEIGHTS)
    assert all({"value", "weight", "detail"} <= set(f) for f in proposal["features"].values())
    assert proposal["features"]["feature_overlap"]["value"] == pytest.approx(14 / 15, abs=1e-3)
    assert proposal["features"]["shared_levels"]["value"] == 1.0
    assert proposal["features"]["shared_ids"]["value"] == 0.0
    assert proposal["detail"]["basis"] == "proposed" and proposal["detail"]["rule"] == "similar"
    # The relationship is still what the ids show: unknown, inferred; the families stay apart.
    assert cohorts.matchedness(store, "siteA", "siteB") == "unknown"
    assert store.relationship("siteA", "siteB")["basis"] == "inferred"
    assert cohorts.family(store, "siteA") != cohorts.family(store, "siteB")
    [consult] = cohortConsults(store)
    assert consult["id"] == proposal["consult_id"] and consult["payload"]["suggested"] == "Similar cohort"
    assert consult["payload"]["proposal"]["id"] == proposal["id"]
    assert consult["payload"]["datasets"] == ["siteA", "siteB"]


def test_shared_ids_stay_inferred_and_propose_nothing(store):
    put(store, "img", facts("img", images("P")))
    put(store, "again", facts("again", images("P")))
    put(store, "half", facts("half", images("P")[:3] + images("Z")[:3]))
    assert cohorts.matchedness(store, "img", "again") == "matched_patient"
    assert store.relationship("img", "again")["basis"] == "inferred"
    assert cohorts.matchedness(store, "img", "half") == "partially_matched"
    assert store.cohortProposals() == []
    assert cohortConsults(store) == []


def test_ids_written_differently_propose_the_same_patients_for_a_person(store):
    put(store, "a", facts("a", ["P-01", "P-02", "P-03", "P-04"]))
    put(store, "b", facts("b", ["p1", "p2", "p3", "p4"], modality="scRNASeq", markers=GENES))
    [proposal] = store.cohortProposals()
    assert proposal["proposed"] == "matched_patient" and proposal["detail"]["rule"] == "normalised_ids"
    assert cohorts.matchedness(store, "a", "b") == "unknown"                  # literal ids: none shared


def test_side_by_side_sections_with_one_panel_propose_serial_sections(store):
    put(store, "s1", facts("s1", ["B01_s1", "B02_s1"], source="/data/blocks/block_1.h5ad"))
    put(store, "s2", facts("s2", ["B01_s2", "B02_s2"], source="/data/blocks/block_2.h5ad"))
    [proposal] = store.cohortProposals()
    assert proposal["proposed"] == "serial_section" and proposal["detail"]["rule"] == "side_by_side"
    assert cohorts.family(store, "s1") != cohorts.family(store, "s2")
    # Cells in suspension are never sections: the same arrangement is a similar cohort.
    put(store, "r1", facts("r1", ["D01", "D02"], modality="scRNASeq", markers=GENES, source="/data/rna/r_1.h5ad"))
    put(store, "r2", facts("r2", ["E01", "E02"], modality="scRNASeq", markers=GENES, source="/data/rna/r_2.h5ad"))
    [rna] = store.cohortProposals("r1", "r2")
    assert rna["proposed"] == "similar_cohort"


def test_an_unrelated_cohort_is_proposed_independent(store):
    put(store, "img", facts("img", images("P")))
    put(store, "pbmc", facts("pbmc", ["donor1", "donor2", "donor3"], modality="scRNASeq", markers=GENES,
                             columns=["donor", "condition", "cell_type"], platform="10x",
                             levels={"condition": ["ctrl", "stim"], "cell_type": ["B cells", "NK cells"]}))
    [proposal] = store.cohortProposals()
    assert proposal["proposed"] == "independent_cohort" and proposal["score"] <= cohorts.INDEPENDENT_AT
    assert cohorts.matchedness(store, "img", "pbmc") == "unknown"


def test_too_little_to_compare_proposes_nothing():
    found = cohorts.similarity({"dataset": "a", "identity_fp": "a", "modality": "imaging"},
                               {"dataset": "b", "identity_fp": "b", "modality": "imaging"})
    assert found["proposed"] is None and found["rule"] == "too_little_to_compare"
    assert found["basis"] == "proposed" and found["coverage"] < cohorts.MIN_COVERAGE


def test_a_small_panel_counts_half_and_says_so():
    small = ["CD3", "CD8", "CD20"]
    a, b = (cohorts.profileOf(facts(d, [], markers=small)) for d in "ab")
    found = cohorts.similarity({"dataset": "a", "modality": "imaging", "profile": a},
                               {"dataset": "b", "modality": "imaging", "profile": b})
    assert found["features"]["feature_overlap"]["weight"] == cohorts.WEIGHTS["feature_overlap"] / 2
    assert any("counts half" in c for c in found["caveats"])


def test_classification_changes_only_when_a_person_decides(store):
    from plexora.intelligence.record import transfer

    put(store, "s1", facts("s1", ["B01_s1", "B02_s1"], source="/data/blocks/block_1.h5ad"))
    put(store, "s2", facts("s2", ["B01_s2", "B02_s2"], source="/data/blocks/block_2.h5ad"))
    claim = {"scope": {"dataset": "s1", "modality": "imaging"}}
    record = {"dataset": "s2", "record": {"modality": "imaging"}}
    assert transfer.classify(store, claim, record, "supports")[0] == "cross_cohort"
    # A model cannot decide it, and its attempt leaves everything as it was.
    with pytest.raises(PermissionError):
        store.transact("model", lambda tx: cohorts.decideProposal(tx, "s1", "s2", "serial_section",
                                                                  by={"kind": "model", "name": "assistant"}))
    [proposal] = store.cohortProposals()
    assert proposal["state"] == "open" and transfer.classify(store, claim, record, "supports")[0] == "cross_cohort"
    store.transact("person", lambda tx: cohorts.decideProposal(tx, "s2", "s1", "serial_section",
                                                               by={"kind": "person", "name": "u"}))
    [proposal] = store.cohortProposals()
    assert proposal["state"] == "accepted" and proposal["decided_by"]["kind"] == "person"
    related = store.relationship("s1", "s2")
    assert related["basis"] == "declared" and related["evidence"]["proposal"]["id"] == proposal["id"]
    assert transfer.classify(store, claim, record, "supports")[0] == "native"
    assert cohorts.family(store, "s1") == cohorts.family(store, "s2")
    assert [c["state"] for c in cohortConsults(store)] == ["answered"]
    put(store, "s2", facts("s2", ["B01_s2", "B02_s2", "B03_s2"], source="/data/blocks/block_2.h5ad"))
    assert store.relationship("s1", "s2")["basis"] == "declared"            # a re-registration never undoes it
    assert len(store.cohortProposals()) == 1


def test_a_different_answer_rejects_the_proposal(store):
    put(store, "siteA", facts("siteA", images("P"), source="/data/siteA/trial_a.h5ad"))
    put(store, "siteB", facts("siteB", images("Q"), source="/data/siteB/trial_b.h5ad"))
    store.transact("no", lambda tx: cohorts.decideProposal(tx, "siteA", "siteB", "independent_cohort",
                                                           by={"kind": "person", "name": "u"}))
    [proposal] = store.cohortProposals()
    assert proposal["state"] == "rejected" and proposal["detail"]["decided"] == "independent_cohort"
    assert cohorts.matchedness(store, "siteA", "siteB") == "independent_cohort"


def test_a_suggestion_that_no_longer_holds_is_superseded_and_its_question_withdrawn(store):
    put(store, "siteA", facts("siteA", images("P"), source="/data/siteA/trial_a.h5ad"))
    put(store, "siteB", facts("siteB", images("Q"), source="/data/siteB/trial_b.h5ad"))
    [first] = store.cohortProposals()
    put(store, "siteB", facts("siteB", images("Q") + ["Q09_img0"], source="/data/siteB/trial_b.h5ad"))
    assert len(store.cohortProposals()) == 1                                  # the same suggestion: emitted once
    put(store, "siteB", facts("siteB", images("P")[:2] + images("Q"), source="/data/siteB/trial_b.h5ad"))
    assert store.cohortProposal(first["id"])["state"] == "superseded"        # ids now shared: inferred
    assert cohorts.matchedness(store, "siteA", "siteB") == "partially_matched"
    assert [c["state"] for c in cohortConsults(store)] == ["dismissed"]


def test_replay_rebuilds_proposals_and_decisions(store):
    put(store, "siteA", facts("siteA", images("P"), source="/data/siteA/trial_a.h5ad"))
    put(store, "siteB", facts("siteB", images("Q"), source="/data/siteB/trial_b.h5ad"))
    put(store, "pbmc", facts("pbmc", ["donor1", "donor2"], modality="scRNASeq", markers=GENES,
                             columns=["donor", "condition"], levels={"condition": ["ctrl", "stim"]}))
    store.transact("decide", lambda tx: cohorts.decideProposal(tx, "siteA", "siteB", "similar_cohort",
                                                               by={"kind": "person", "name": "u"}))
    before = store.snapshot()
    assert before["cohort_proposals"] and all(r["profile"] for r in before["cohorts"])
    store.replay()
    assert store.snapshot() == before


def _schema5Store(path):
    """A store as main's code (schema 5) wrote it: two cohorts registered without a profile, related by
    the ids they do not share. The SQL is main's `_cohortRegistered` and `_cohortRelated`."""
    import json
    import sqlite3

    from plexora.intelligence.record.store import MIGRATIONS

    db = sqlite3.connect(path)
    for number, schema in MIGRATIONS[:5]:
        db.executescript(schema)
        db.execute(f"PRAGMA user_version = {number}")
    at = "2026-11-01T00:00:00.000+00:00"
    seq = 0
    for revision, dataset in ((1, "siteA"), (2, "siteB")):
        ids = images("P" if dataset == "siteA" else "Q")
        row = {"dataset": dataset, "identity_fp": dataset, "label": dataset, "source": None, "sample_column": "imageid",
               "sample_ids_fp": "fp" + dataset, "sample_ids": ids, "n_samples": len(ids), "modality": "imaging",
               "measurement": "unknown", "measured": PANEL}
        events = [("cohort.registered", row)]
        if revision == 2:
            events.append(("cohort.related", {"id": "cr_x", "a": "siteB", "b": "siteA", "matchedness": "unknown",
                                              "basis": "inferred", "confidence": 0.0,
                                              "evidence": {"why": "no shared sample ids"},
                                              "by": {"kind": "system", "name": "scimappro"}}))
        db.execute("INSERT INTO revisions (revision, idempotency_key, actor_json, basis_json, rule_version, "
                   "schema_version, at, events) VALUES (?, ?, '{}', '{}', '2', 5, ?, ?)",
                   (revision, f"r:{dataset}", at, len(events)))
        for n, (kind, payload) in enumerate(events, 1):
            seq += 1
            db.execute("INSERT INTO event_log (seq, event_id, revision, event_type, payload_json, at) VALUES "
                       "(?, ?, ?, ?, ?, ?)", (seq, f"evt_{revision}_{n}", revision, kind,
                                              json.dumps(payload, sort_keys=True), at))
        db.execute("INSERT INTO cohorts (dataset, identity_fp, label, source, sample_column, sample_ids_fp, "
                   "sample_ids_json, n_samples, modality, measurement, measured_json, created_rev, updated_rev) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (dataset, dataset, dataset, None, "imageid", "fp" + dataset, json.dumps(ids, sort_keys=True),
                    len(ids), "imaging", "unknown", json.dumps(PANEL, sort_keys=True), revision, revision))
    db.execute("INSERT INTO cohort_relationships (id, a, b, matchedness, basis, confidence, evidence_json, "
               "decided_by_json, created_rev, retired_rev) VALUES ('cr_x', 'siteA', 'siteB', 'unknown', 'inferred', "
               "0.0, ?, ?, 2, NULL)", (json.dumps({"why": "no shared sample ids"}, sort_keys=True),
                                       json.dumps({"kind": "system", "name": "scimappro"}, sort_keys=True)))
    db.commit()
    db.close()


def test_a_schema_5_store_gains_profiles_and_proposals_when_it_opens(tmp_path):
    from plexora.intelligence.record import SCHEMA_VERSION

    path = tmp_path / "inquiry.sqlite"
    _schema5Store(path)
    held = InquiryStore(path)
    try:
        assert held.userVersion() == SCHEMA_VERSION == 6
        assert held.cohort("siteA")["profile"] == {} and held.cohortProposals() == []
        before = held.snapshot()
        held.replay()
        assert held.snapshot() == before                       # main's events replay to main's rows
        put(held, "siteA", facts("siteA", images("P"), source="/data/siteA/trial_a.h5ad"))
        put(held, "siteB", facts("siteB", images("Q"), source="/data/siteB/trial_b.h5ad"))
        [proposal] = held.cohortProposals(state="open")
        assert proposal["proposed"] == "similar_cohort" and cohorts.matchedness(held, "siteA", "siteB") == "unknown"
        after = held.snapshot()
        held.replay()
        assert held.snapshot() == after
    finally:
        held.close()
