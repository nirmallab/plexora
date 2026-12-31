"""An independent single-cell cohort is context, never proof about the cells
that were imaged: contextual links lift an untested claim to weak and no
further, say why, and a contextual null links nothing."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import cohorts
from plexora.intelligence.tests._cases import Rig, fake, openRna

PDL1 = {"subject": "PD-L1", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def rnaResult(rig, dataset, effect=0.4, q=0.01, label="rna", donors=None):
    return fake(rig, [("CD274", effect, q)], dataset=dataset, unit="donor", n=8, perArm=(4, 4), label=label,
                means={"R": [0.4 if effect > 0 else 0.1], "NR": [0.1 if effect > 0 else 0.4]},
                arguments={"replicateBy": "donor", "values": label}, samples=donors)


def test_independent_rna_is_context_and_stops_at_weak(rig, tmp_path):
    rna = openRna(rig, tmp_path, name="rna", donors=[f"D{i}" for i in range(8)])
    q = rig.question("PD-L1 and response")
    claim = rig.claim("PD-L1 is higher in R than NR", question=q, fields=PDL1)
    assert rig.store.claim(claim)["scope"]["modality"] == "imaging"
    rnaResult(rig, rna)
    [link] = rig.store.links(claim=claim)
    assert link["role"] == "contextual_support"
    assert link["readout"]["transfer"] == "cross_modal_cross_cohort"
    reasons = rig.reasons(claim)
    assert rig.status(claim) == "weak" and "contextual_only" in reasons
    assert any(r.startswith("independent_cohort_context:") for r in reasons)
    assert any(r.startswith("cross_modal_proxy:") for r in reasons)
    second = openRna(rig, tmp_path, name="rna2", donors=[f"E{i}" for i in range(8)], seed=1)
    rnaResult(rig, second, label="rna2")
    assert rig.status(claim) == "weak"                                       # two contexts are still context


def test_matched_patients_drop_only_the_cohort_reason(rig, tmp_path):
    rna = openRna(rig, tmp_path, name="rna", donors=[f"D{i}" for i in range(8)])
    q = rig.question("PD-L1 and response")
    claim = rig.claim("PD-L1 is higher in R than NR", question=q, fields=PDL1)
    rig.store.transact("declare", lambda tx: cohorts.declare(tx, rig.dataset, rna, "matched_patient",
                                                             by={"kind": "person", "name": "u"}))
    rnaResult(rig, rna)
    [link] = rig.store.links(claim=claim)
    assert link["readout"]["transfer"] == "cross_modal" and link["role"] == "contextual_support"
    reasons = rig.reasons(claim)
    assert not any(r.startswith("independent_cohort_context") for r in reasons)
    assert rig.status(claim) == "weak"


def test_a_contextual_null_links_nothing(rig, tmp_path):
    rna = openRna(rig, tmp_path, name="rna", donors=[f"D{i}" for i in range(8)])
    q = rig.question("PD-L1 and response")
    claim = rig.claim("PD-L1 is higher in R than NR", question=q, fields=PDL1)
    rnaResult(rig, rna, effect=0.01, q=0.8)
    assert rig.store.links(claim=claim) == [] and rig.status(claim) == "untested"


def test_an_rna_state_is_never_assigned_to_imaged_cells(rig, tmp_path):
    rna = openRna(rig, tmp_path, name="rna", donors=[f"D{i}" for i in range(8)])
    q = rig.question("Myeloid state")
    claim = rig.claim("IFN response is higher in R than NR", question=q,
                      fields={**PDL1, "subject": "IFN response"})
    fake(rig, [("IFN response", 0.5, 0.01)], dataset=rna, unit="donor", n=8, perArm=(4, 4), label="ifn",
         means={"R": [0.5], "NR": [0.1]}, arguments={"replicateBy": "donor", "values": "ifn"})
    assert rig.status(claim) == "weak"
    assert any(r.startswith("rna_state_not_assigned") for r in rig.reasons(claim))
