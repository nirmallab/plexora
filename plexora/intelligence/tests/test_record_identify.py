"""Whether the panel can tell explanations apart: pairs, what is missing,
an unknown that says so, a planner that will not test inside an
indistinguishable pair, and a question that reopens when the data measures
what was missing."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, identify, journal, planner
from plexora.intelligence.tests._cases import Rig


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def hypotheses(rig, q, items):
    def work(tx):
        made = []
        for text, observables in items:
            made.append(actions.addHypothesis(tx, {"text": text, "observables": observables,
                                                   "kind": "mechanism"}, question=q, primary=None, by="user",
                                              **rig.shared()))
        actions._alternatives(tx, made)
        return made
    return rig.store.transact(f"h:{q}:{items}", work)[0]


H1 = ("IFN-responsive myeloid cells express PD-L1", ["PD-L1", "HLA-DR", "STAT1"])
H2 = ("Immunoregulatory myeloid cells express PD-L1", ["PD-L1", "CD163", "IL10"])
H3 = ("Region drives PD-L1 near T cells", ["ROI"])


def test_the_example_panel_separates_only_the_regional_explanation(rig):
    q = rig.question("What are the PD-L1 myeloid cells?")
    hypotheses(rig, q, [H1, H2, H3])
    f = rig.facts()
    found = rig.store.transact("id", lambda tx: identify.record(tx, q, dataset=rig.dataset,
                                                                measured=f["measured"]))[0]
    assert found["verdict"] == "partially"
    assert found["missing"] == ["CD163", "HLA-DR", "IL10", "STAT1"]
    assert len(found["indistinguishable"]) == 1
    unknown = next(e["dst"] for e in rig.store.edgesFrom(q, "motivates")
                   if rig.store.node(e["dst"])["node_type"] == "unknown")
    assert rig.store.node(unknown)["props"]["identifiable"] is False


def test_two_indistinguishable_explanations_stop_the_question_and_new_data_reopens_it(rig, tmp_path,
                                                                                         example_adata):
    q = rig.question("Which myeloid state?")
    ids = hypotheses(rig, q, [H1, H2])
    made = planner.compute(rig.store, q, rig.facts(), journal.Probe(rig.session, rig.dataset))
    assert made["stop"] == "not_identifiable_with_available_data"
    assert made["proposals"][0]["function"] == "measure"
    assert all(set(ids) - set(p["targets"]) for p in made["proposals"])
    assert rig.state(q) == "not_identifiable_with_available_data"
    richer = dict(rig.facts())
    richer["measured"] = sorted(set(richer["measured"]) | {"CD163", "HLA-DR"})
    planner.compute(rig.store, q, richer, journal.Probe(rig.session, rig.dataset))
    assert rig.store.identifiability(q)["verdict"] == "identifiable"
    assert rig.state(q) != "not_identifiable_with_available_data"
