"""What a study keeps above its questions, and evidence that follows a host's steps both ways."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, evidence, journal, propagate, study
from plexora.intelligence.record.store import InquiryStore


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "study.sqlite")
    yield held
    held.close()


def test_an_objective_is_a_persons_and_a_new_one_keeps_the_old(store):
    with pytest.raises(actions.ActionError):
        study.setObjective(store, "Find what drives response", by={"kind": "model", "name": "lead"})
    first = study.setObjective(store, "Find what separates responders")
    question = store.transact("q", lambda tx: (lambda q: (study.pursue(tx, q), q)[1])(
        actions.addQuestion(tx, "Do B cells gather in responders?", by="user")))[0]
    assert study.setObjective(store, "Find what separates responders")["changed"] is False
    second = study.setObjective(store, "Find what predicts response before treatment", why="the drug data came in")
    assert second["supersedes"] == first["id"] and study.objective(store)["id"] == second["id"]
    # The question asked for the first objective is still asked for the one that replaced it.
    assert [e["dst"] for e in store.edgesFrom(second["id"], "pursues")] == [question]
    assert len(store.nodes("objective")) == 2


def test_a_decision_needs_its_reason_and_stays_when_reversed(store):
    with pytest.raises(actions.ActionError):
        study.decide(store, "Leave out image 4")
    made = study.decide(store, "Leave out image 4", why="folded tissue", instead=["mask the fold"])
    study.reverse(store, made["id"], why="the fold is outside the tumor")
    node, = store.nodes("decision")
    assert node["state"] == "reversed" and node["props"]["why"] == "folded tissue"
    assert node["props"]["reversed_why"] == "the fold is outside the tumor"


def test_a_lesson_is_kept_once_and_found_again_where_it_applies(store):
    said = "Clustering all markers together split the T cells by batch"
    one = study.learn(store, said, kind="misleading", function="tl.cluster", dataset="a", refs=["run_1"])
    again = study.learn(store, said + ".", kind="misleading", function="tl.cluster", dataset="a", refs=["run_2"])
    assert again["id"] == one["id"] and again["new"] is False
    held, = study.lessonsFor(store, function="tl.cluster", dataset="a")
    assert held["props"]["times"] == 2 and held["props"]["refs"] == ["run_1", "run_2"]
    assert study.lessonsFor(store, function="tl.cluster", dataset="b") == []
    assert study.lessonsFor(store, function="sp.spatialDistance", dataset="a") == []


def test_study_nodes_are_never_a_premise_and_replay_rebuilds_them(store):
    claim = store.transact("c", lambda tx: actions.addClaim(tx, "B cells sit near T cells", by="user"))[0]
    objective = study.setObjective(store, "Map the lymphoid tissue")
    study.addResource(store, "Pancreas IMC", source="zenodo:1", license="CC-BY-4.0", public=True)
    study.addResource(store, "Pancreas IMC", source="zenodo:1", license="CC-BY-4.0", public=True, where="/x")
    with pytest.raises(Exception, match="premise_of"):
        actions.link(store, "premise_of", objective["id"], claim["id"])
    before = store.snapshot()
    assert len(store.nodes("resource")) == 1 and store.nodes("resource")[0]["props"]["where"] == "/x"
    store.replay()
    assert store.snapshot() == before


class Host:
    """A host that answers for itself which results are out of date."""

    def __init__(self):
        self.stale, self.log, self.root = {}, [], "host"

    def staleRefs(self, refs):
        return {r: {"stale": r in self.stale, "reasons": [{"text": self.stale.get(r)}], "superseded_by": None}
                for r in refs}


def _evidence(ref, *, inputs="one", effect=1.0):
    row = {"execution_id": ref, "function": "tl.compareGroups", "label": "compare", "dataset": "d",
           "arguments": {"groupBy": "arm"}, "inputs": [{"key": "obs:phenotype", "producer": inputs}]}
    return evidence.fromRow(row, tier="cohort", evidence={"unitOfReplication": "patient", "nReplicates": 12,
                                                          "cohortReady": True, "nPerGroup": [6, 6]},
                            readoutRows=[{"feature": "Macrophage", "group": "all", "effect": effect, "q": 0.01,
                                          "p": 0.001, "means": {"yes": 1.0, "no": 0.5}}],
                            datasetIdentity="d", family="d", sampleKeys=["p1", "p2"])


def test_evidence_stops_counting_when_its_step_is_out_of_date_and_counts_again_when_it_is_back(store):
    fields = {"relation": "difference", "subject": "Macrophage", "direction": "up", "required_tier": "cohort",
              "scope": {"dataset": "d", "comparator": "arm", "contrast": {"higher": "yes", "lower": "no"}}}
    claim = store.transact("c", lambda tx: actions.addClaim(tx, "More macrophages in yes", by="user",
                                                            fields=fields, kind="hypothesis"))[0]

    def register(tx, record):
        made = propagate.registerEvidence(tx, record)
        propagate.reassess(tx, [link["claim_id"] for link in made["links"]])

    store.transact("e1", lambda tx: register(tx, _evidence("run_1")))
    assert store.status(claim["id"]) == "weak"
    host = Host()
    assert journal.settle(host, store, "d") is None
    host.stale["run_1"] = "The step was removed."
    published = journal.settle(host, store, "d")
    assert [c["after"] for c in published["diff"]["claims"]] == ["untested"]
    assert store.evidenceByRef("run_1")["validity_detail"]["reasons"] == ["The step was removed."]
    # The same analysis run again counts; the first one back again is the same evidence, counted once.
    store.transact("e2", lambda tx: register(tx, _evidence("run_2")))
    host.stale.clear()
    journal.settle(host, store, "d")
    assert {e["execution_ref"]: e["validity"] for e in store.evidenceList()} == {"run_1": "duplicate", "run_2": "valid"}
    assert store.status(claim["id"]) == "weak"
    # The counted one goes: the other counts in its place, and the claim keeps its standing.
    host.stale["run_2"] = "The step was removed."
    journal.settle(host, store, "d")
    assert {e["execution_ref"]: e["validity"] for e in store.evidenceList()} == {"run_1": "valid", "run_2": "stale"}
    assert store.status(claim["id"]) == "weak"
    before = store.snapshot()
    store.replay()
    assert store.snapshot() == before
