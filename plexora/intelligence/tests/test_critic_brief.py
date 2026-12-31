"""The critic sees the claim, its results and the design, never how the conclusion was reached; the same record gives
the same brief, and it stays within its budget."""

from __future__ import annotations

import pytest

from plexora.intelligence.critic import brief, rivals
from plexora.intelligence.record import actions, hypotheses, observe
from plexora.intelligence.record._text import canonical
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
UP = {"R": [0.3], "NR": [0.1]}
SECRET = "zebrafish"
MODEL = {"kind": "model", "name": "assistant"}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def treg(rig, **options):
    return rig.claim("Treg cells are higher in R than NR", question=rig.question("Tregs and response"), fields=TREG,
                     **options)


def test_it_holds_the_claim_its_test_its_results_and_the_design(rig):
    claim = treg(rig)
    hypotheses.declare(rig.store, claim, {"kind": "confirmatory", "subject": "Treg", "object": "response",
                                          "direction": "up", "unit": "patient",
                                          "test": {"function": "tl.compareGroups",
                                                   "arguments": {"groupBy": "response"}}})
    people = [f"P0{i}" for i in range(1, 9)]
    ref = fake(rig, [("Treg", 0.4, 0.01, 0.1, 0.7)], means=UP, samples=people, unit="patient", n=8, perArm=(3, 5),
               arguments={"includeSamples": people[:3]})
    fake(rig, [("Treg", 0.1, 0.8)], means=UP, label="again", samples=people, unit="patient", n=8, perArm=(3, 5),
         arguments={"minCells": 50})
    made = brief.brief(rig.store, claim, profile={"modality": "imaging", "tissue": {"value": "colon", "from": "data"},
                                                  "panel": ["CD3", "FOXP3"], "species": "human"},
                       design={"batches": 2, "warnings": ["One batch holds most responders."]},
                       limits=["Neighboring cells share signal."])
    assert made["claim"]["text"] == "Treg cells are higher in R than NR" and made["claim"]["direction"] == "up"
    assert made["declared"]["tool"] == "tl.compareGroups" and made["declared"]["expects"] == "up"
    null, support = made["evidence"]
    assert null["says"] == "did not show it" and support["says"] == "for"                # what speaks against it leads
    assert support["run"] == ref and support["effect"] == 0.4 and support["q"] == 0.01 and support["ci_low"] == 0.1
    assert support["unit"] == "patient" and support["n"] == 8 and support["per_group"] == [3, 5]
    assert support["patients"] == 8 and support["patient_set"] == null["patient_set"]
    assert support["settings"]["includeSamples"] == "3 values"                           # a count, never the names
    assert made["design"] == {"unit": "patient", "patients_per_group": [3, 5], "batches": 2,
                              "warnings": ["One batch holds most responders."]}
    assert made["tried"]["tried"] == 2 and made["tried"]["says"] == "1 of 2 comparisons passed."
    assert made["profile"] == ["Data: imaging; human", "Tissue: colon", "Panel: CD3, FOXP3"]
    assert made["limits"] == ["Neighboring cells share signal."]
    assert made == brief.brief(rig.store, claim, profile={"species": "human", "panel": ["CD3", "FOXP3"],
                                                          "tissue": "colon", "modality": "imaging"},
                               design={"warnings": ["One batch holds most responders."], "batches": 2},
                               limits=["Neighboring cells share signal."])


def test_nothing_the_analyst_said_can_reach_it(rig):
    question = rig.question(f"Is this {SECRET} business real?")
    claim = rig.claim("Treg cells are higher in R than NR", question=question, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=UP, arguments={"note": f"{SECRET} " * 20})
    said = f"I think the {SECRET} explains it"
    for kind in ("interpretation", "observation", "critique", "correction"):
        actions.feedback(rig.store, kind, f"{said} ({kind})", node_id=claim, by=MODEL)
    observe.interpret(rig.store, [{"kind": "interpretation", "text": said, "cites": [claim]}], by=MODEL)
    actions.ask(rig.store, f"Does the {SECRET} matter for Tregs?", dataset=rig.dataset, **rig.shared())

    def decide(tx):
        for by in (MODEL, {"kind": "person", "name": "user"}):
            node = f"d_{by['kind']}"
            tx.emit("node.updated", {"id": claim, "fields": {"props": {"why": said, "conversation": said}}})
            tx.emit("assumption.created", {"id": node, "type": "decision", "title": "x", "by": by,
                                           "text": said if by is MODEL else "Patient 4 is left out."})
            actions._edge(tx, node, claim, "about")

    rig.store.transact("decide", decide)
    made = brief.brief(rig.store, claim, profile={"tissue": "colon", "conversation": said, "why": said},
                       design={"batches": 1, "reasoning": said})
    assert SECRET not in canonical(made).lower()
    assert SECRET not in rivals.packet(made, ["tl.compareGroups"])["user"].lower()
    assert made["decisions"] == ["Patient 4 is left out."]
    # A doubt a person wrote is theirs, and is shown so it is not raised again.
    actions.feedback(rig.store, "critique", "The scanner changed halfway.", node_id=claim)
    assert brief.brief(rig.store, claim)["objections"] == [{"says": "The scanner changed halfway.", "state": "open"}]


def test_only_these_node_types_are_read(rig):
    assert set(brief.READS) == {"claim", "evidence", "prediction", "decision", "assumption"}
    claim = treg(rig)
    asked = []

    class Watched:
        def __getattr__(self, name):
            asked.append(name)
            return getattr(rig.store, name)

    brief.brief(Watched(), claim)
    assert not {"intake", "questionsOf", "summary", "events", "consults", "proposals"} & set(asked)


@pytest.mark.parametrize("budget", [1500, 2500, 5000])
def test_it_stays_within_its_budget_and_keeps_what_speaks_against_the_claim(rig, budget):
    claim = treg(rig)
    for i in range(12):
        fake(rig, [("Treg", 0.4 if i else -0.4, 0.01)], means=UP if i else {"R": [0.1], "NR": [0.3]}, label=f"r{i}",
             arguments={f"setting{k}": f"{'value ' * 10}{i}" for k in range(8)})
    made = brief.brief(rig.store, claim, budget=budget, limits=["x" * 400] * 9,
                       profile={"tissue": "y" * 900, "modality": "z" * 900}, design={"warnings": ["w" * 500] * 9})
    assert len(canonical(made)) <= budget
    assert made["evidence"][0]["says"] == "against" and made["claim"]["text"].startswith("Treg cells")
    assert len(made["evidence"]) + made["more"] == 12 and made["tried"]["tried"] == 12


def test_a_claim_that_is_not_there_is_said():
    class Empty:
        def claim(self, _id):
            return None

    with pytest.raises(KeyError):
        brief.brief(Empty(), "c_none")
