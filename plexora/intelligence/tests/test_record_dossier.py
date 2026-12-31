"""The dossier: an answer in words, every claim with its evidence rows and
units, context kept apart, limitations, lineage, and a draft until a person
reviews a conclusion about groups of patients -- stale when the
investigation moves on."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, dossier
from plexora.intelligence.tests._cases import Rig, fake, openRna

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
UP = {"R": [0.4], "NR": [0.1]}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def resolved(rig):
    q = rig.question("Do responders have more Tregs?")
    rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=UP, label="a", samples=["A"], arguments={"includeSamples": ["A"]})
    fake(rig, [("Treg", 0.3, 0.01)], means=UP, label="b", samples=["B"], arguments={"includeSamples": ["B"]})
    return q


def test_a_resolved_cohort_conclusion_is_a_draft_until_reviewed(rig):
    q = resolved(rig)
    built = dossier.build(rig.store, q)
    assert built["answer"]["state"] == "resolved_with_sufficient_evidence" and built["draft"]
    text = dossier.markdown(built)
    assert text.splitlines()[2].startswith("> DRAFT") and "imageid" in text and "supported" in text
    assert len(built["independent_groups"]) == 2
    actions.setQuestion(rig.store, q, "review")
    reviewed = dossier.build(rig.store, q)
    assert not reviewed["draft"] and reviewed["review"]["reviewed_at"] and not reviewed["review"]["stale"]
    fake(rig, [("Treg", 0.2, 0.03)], means=UP, label="c", samples=["C"], arguments={"includeSamples": ["C"]})
    assert dossier.build(rig.store, q)["review"]["stale"]


def test_context_from_another_cohort_is_kept_apart(rig, tmp_path):
    rna = openRna(rig, tmp_path, name="rna", donors=[f"D{i}" for i in range(8)])
    q = rig.question("PD-L1")
    rig.claim("PD-L1 is higher in R than NR", question=q, fields={**TREG, "subject": "PD-L1"})
    fake(rig, [("CD274", 0.4, 0.01)], dataset=rna, unit="donor", n=8, perArm=(4, 4), label="rna", means=UP,
         arguments={"replicateBy": "donor"})
    built = dossier.build(rig.store, q)
    assert built["contextual"] and built["independent_groups"] == []
    assert "not as proof about these cells" in dossier.markdown(built)
