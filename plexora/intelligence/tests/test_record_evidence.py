"""Evidence comes only from journal rows: one record per result, with its unit,
replicates and readouts; the same analysis run again is counted once; a
per-cell result cannot settle a comparison; a null is a test, not a
contradiction; a rewrite makes stale exactly what read it."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import journal
from plexora.intelligence.tests._cases import Rig, fake


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def test_a_cohort_test_becomes_one_evidence_record_with_its_unit_and_readouts(rig):
    asked = rig.ask("Is the proportion of Unknown cells higher in R than NR?")
    [claim] = asked["claim_ids"]
    ref = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid")
    record = rig.store.evidenceByRef(ref)
    assert record["tier"] == "cohort" and record["unit"] == "imageid" and record["n_replicates"] == 16
    assert record["cohort_ready"] == 1 and record["validity"] == "valid"
    assert {r["feature"] for r in record["readouts"]} >= {"Unknown", "Treg"}
    assert any(a["kind"] == "table" for a in record["record"]["artifacts"])
    assert record["record"]["per_arm"] == [10, 6]
    [link] = rig.store.links(claim=claim)
    assert link["role"] == "supports" and link["readout"]["feature"] == "Unknown"
    assert "direction_from_effect_sign" not in link["readout"]["reasons"]      # the arms' means decided it
    assert rig.status(claim) == "weak" and rig.reasons(claim)[0] == "single_group"


def test_the_same_analysis_run_again_is_counted_once(rig):
    [claim] = rig.ask("Is the proportion of Unknown cells higher in R than NR?")["claim_ids"]
    first = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid")
    again = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid")
    assert rig.store.evidenceByRef(first)["validity"] == "valid"
    assert rig.store.evidenceByRef(again)["validity"] == "duplicate"
    renamed = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid", label="copy")
    held = rig.store.evidenceByRef(renamed)
    assert held["validity"] == "duplicate" and held["validity_detail"]["duplicate_of"] == first
    assert rig.store.metrics()["dedup_hits"] == 2
    assert rig.store.links(evidence=held["id"]) == []
    assert rig.status(claim) == "weak"                                    # still one group, not replication


def test_a_per_cell_result_cannot_settle_a_comparison(rig):
    [claim] = rig.ask("Is the proportion of Treg cells higher in R than NR?")["claim_ids"]
    fake(rig, [("Treg", 0.5, 0.001)], unit="cell", n=11201, perArm=None, label="pooled")
    assert rig.store.evidenceByRef(rig.session.log[-1]["execution_id"])["cohort_ready"] == 0
    assert rig.status(claim) == "insufficient"
    assert "comparison_without_cohort_evidence" in rig.reasons(claim)


def test_a_non_significant_result_is_insufficient_not_contradicted(rig):
    [claim] = rig.ask("Is the proportion of Treg cells higher in R than NR?")["claim_ids"]
    fake(rig, [("Treg", -0.2, 0.6)])
    assert rig.status(claim) == "insufficient" and "nonsignificant_only" in rig.reasons(claim)


def test_a_p_value_without_its_unit_is_held_back(rig):
    [claim] = rig.ask("Is the proportion of Treg cells higher in R than NR?")["claim_ids"]
    ref = fake(rig, [("Treg", 0.5, 0.01)], unit=None)
    assert rig.store.evidenceByRef(ref)["validity"] == "quarantined"
    assert any(r.startswith("evidence_quarantined:") for r in rig.reasons(claim))
    assert rig.status(claim) != "weak"


def test_a_rewrite_makes_stale_exactly_what_read_it(rig):
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    byCluster = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid", values="kmeans",
                        label="byCluster")
    byPhenotype = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid")
    rig.run("tl.cluster", method="kmeans", k=4, label="kmeans")
    assert rig.store.evidenceByRef(byCluster)["validity"] == "stale"
    assert rig.store.evidenceByRef(byPhenotype)["validity"] == "valid"


def test_restoring_a_checkpoint_makes_earlier_evidence_stale(rig):
    [claim] = rig.ask("Is the proportion of Unknown cells higher in R than NR?")["claim_ids"]
    ref = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid")
    entry = rig.session.record({"function": "checkpoint.restore", "dataset": rig.dataset, "arguments": {},
                                "status": "ok", "seconds": 0.0, "returnsData": False, "system": True,
                                "outputs": "all"})
    journal.record(rig.session, rig.store, entry, factsFor=rig.facts, aliasesFor=rig.aliases)
    assert rig.store.evidenceByRef(ref)["validity"] == "stale"
    assert rig.status(claim) == "untested" and "all_evidence_stale" in rig.reasons(claim)
    history = [a["status"] for a in rig.store.assessments(claim, history=True)]
    assert history[-2:] == ["weak", "untested"]


def test_a_plot_and_a_failed_run_are_not_evidence(rig):
    rig.run("pl.spatialScatterPlot", colorBy="phenotype")
    failed = rig.session.record({"function": "tl.compareGroups", "dataset": rig.dataset, "status": "error",
                                 "label": "x", "arguments": {}})
    assert journal.record(rig.session, rig.store, failed, factsFor=rig.facts) is None
    assert rig.store.evidenceList() == []


def test_catching_up_with_the_journal_is_idempotent(rig):
    rig.session.log.clear()
    rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid")
    count = len(rig.store.evidenceList())
    made = journal.importExisting(rig.session, rig.store, factsFor=rig.facts, aliasesFor=rig.aliases)
    assert made == 0 and len(rig.store.evidenceList()) == count
