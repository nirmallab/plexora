"""The next analysis: only registry functions with columns the dataset has,
the one that tells competing explanations apart first, never the same
analysis again, and a stop -- naming what is missing -- instead of an
endless loop."""

from __future__ import annotations

import pytest

from scimappro.catalog import registry as _registry
from plexora.intelligence.record import actions, journal, planner
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def plan(rig, question):
    return planner.compute(rig.store, question, rig.facts(), journal.Probe(rig.session, rig.dataset))


def started(rig, proposal):
    rig.store.transact(f"start:{proposal['id']}", lambda tx: tx.emit("proposal.state", {
        "id": proposal["id"], "state": "started", "plan_run": "run"}))


def test_every_proposal_is_a_registry_function_on_columns_the_dataset_has(rig):
    asked = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    made = plan(rig, asked["question_id"])
    assert made["proposals"]
    columns = set(rig.facts()["columns"])
    for proposal in made["proposals"]:
        assert _registry.exists(proposal["function"])
        assert not proposal["function"].startswith(("pl.", "io."))
        for name, value in proposal["arguments"].items():
            assert value in columns, (proposal["function"], name, value)
        assert proposal["unit"] and proposal["cost"]["label"]


def test_a_test_that_separates_two_explanations_comes_first(rig):
    q = rig.question("What differs in responders?")
    h1 = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG, kind="hypothesis")
    h2 = rig.claim("NK cells are higher in R than NR", question=q, fields={**TREG, "subject": "NK cells"},
                   kind="hypothesis")
    actions.link(rig.store, "alternative_to", h1, h2)
    top = plan(rig, q)["proposals"][0]
    assert top["function"] == "tl.compareGroups"
    assert sorted(top["discriminates"]) == sorted([h1, h2]) and top["startable"]
    assert top["arguments"] == {"groupBy": "response", "replicateBy": "imageid"}


def test_a_comparison_made_only_within_pairs_is_paired_or_not_offered():
    """`tl.summarizeSamples(groupBy=)` refuses arms without `pairBy`: for a claim about arms of different patients
    it is no comparison (and was proposed as the top one once it gained `groupBy`), and in a matched design it
    pairs the samples by the patient."""
    record = _registry.get("tl.summarizeSamples")
    unpaired = {"group_by": "response", "unit": "imageid", "group_constant": True, "sample_column": "imageid"}
    made = planner._arguments("tl.summarizeSamples", record, {"scope": {"comparator": "response"}}, unpaired,
                              region=None)
    assert made == {"replicateBy": "imageid"} and not set(made) & set(planner.COMPARISON_PARAMS)
    matched = {"group_by": "timepoint", "unit": "patient", "group_constant": False, "patient_column": "patient",
               "sample_column": "imageid"}
    made = planner._arguments("tl.summarizeSamples", record, {"scope": {"comparator": "timepoint"}}, matched,
                              region=None)
    assert made == {"groupBy": "timepoint", "pairBy": "patient", "replicateBy": "imageid"}
    # A comparison that stands unpaired is filled as before.
    assert planner._arguments("tl.compareGroups", _registry.get("tl.compareGroups"),
                              {"scope": {"comparator": "response"}}, unpaired, region=None)["groupBy"] == "response"


def test_an_analysis_already_run_is_offered_as_already_computed(rig):
    asked = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    ref = rig.run("tl.compareGroups", groupBy="response", replicateBy="imageid")
    proposals = plan(rig, asked["question_id"])["proposals"]
    same = [p for p in proposals if p["function"] == "tl.compareGroups" and p["arguments"].get("groupBy")]
    assert all(p["redundant_of"] == ref and not p["startable"] for p in same)
    if same and len(proposals) > 1:
        assert proposals[0]["function"] != "tl.compareGroups" or proposals[0]["redundant_of"] is None


def test_an_unmeasured_subject_stops_the_question_and_names_what_is_missing(rig):
    asked = rig.ask("Are CD163 macrophages higher in R than NR?")
    q = asked["question_id"]
    rig.store.transact("subject", lambda tx: tx.emit("claim.updated", {"id": asked["claim_ids"][0], "fields": {},
                                                                       "claim": {**_claimFields(rig, asked),
                                                                                 "subject": "CD163"}}))
    made = plan(rig, q)
    assert made["stop"] == "not_identifiable_with_available_data"
    [measure] = made["proposals"]
    assert measure["function"] == "measure" and not measure["startable"] and "CD163" in measure["goal"]
    row = rig.state(q)
    assert row == "not_identifiable_with_available_data"
    fake(rig, [("CD163", 0.5, 0.01)], label="newstain", samples=["X1", "X2", "X3"], means={"R": [0.4], "NR": [0.1]})
    assert rig.state(q) == "open"                                           # new data, new independence group


def _claimFields(rig, asked):
    held = rig.store.claim(asked["claim_ids"][0])
    return {k: held[k] for k in ("normalized", "relation", "object", "direction", "scope", "scope_fp",
                                  "identity_fp", "required_tier", "modality")} | {"tokens": held["tokens"].split()}


def test_two_analyses_that_change_nothing_end_in_a_stop(rig):
    asked = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    q = asked["question_id"]
    for n in range(planner.NO_PROGRESS_WINDOW):
        proposals = plan(rig, q)["proposals"]
        started(rig, proposals[0])
        rig.store.transact(f"touch:{n}", lambda tx, n=n: (tx.emit("node.updated", {"id": q, "fields": {"props": {
            "touched": n}}}), __import__("plexora.intelligence.record.propagate", fromlist=["x"]).summariseQuestions(
                tx, [q])))
    made = plan(rig, q)
    assert made["stop"] == "further_analysis_not_worth_cost"
    assert rig.state(q) == "further_analysis_not_worth_cost"


def test_a_rejected_proposal_is_not_offered_again_until_the_question_changes(rig):
    asked = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    q = asked["question_id"]
    first = plan(rig, q)["proposals"][0]
    actions.decide(rig.store, first["id"], "reject") if rig.store.node(first["id"]) else rig.store.transact(
        "reject", lambda tx: tx.emit("proposal.state", {"id": first["id"], "state": "rejected"}))
    rig.store.transact("bump", lambda tx: tx.emit("node.updated", {"id": q, "fields": {"props": {"x": 1}}}))
    again = planner.candidates(rig.store, q, rig.facts(), journal.Probe(rig.session, rig.dataset))["proposals"]
    assert first["key"] not in {p["key"] for p in again}


def test_scores_are_reproducible_from_the_constants(rig):
    asked = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    found = planner.candidates(rig.store, asked["question_id"], rig.facts(), journal.Probe(rig.session, rig.dataset))
    for proposal in found["proposals"]:
        assert proposal["score"] == pytest.approx(sum(proposal["parts"].values()), abs=1e-3)
    again = planner.candidates(rig.store, asked["question_id"], rig.facts(), journal.Probe(rig.session, rig.dataset))
    assert [p["key"] for p in found["proposals"]] == [p["key"] for p in again["proposals"]]


def test_a_person_stop_means_no_proposals(rig):
    asked = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    actions.setQuestion(rig.store, asked["question_id"], "stop", reason="budget")
    assert plan(rig, asked["question_id"]) == {"proposals": [], "stop": "paused_by_user_or_budget"}


def test_what_is_never_proposed_takes_no_place_from_what_can_be(monkeypatch):
    """New plots and longer descriptions once pushed `tl.compareGroups` out of the eight hits a claim gets."""
    from scimappro.catalog import search as _search

    hits = [f"pl.plot{i}" for i in range(9)] + ["io.exportCells", "hl.viewImage", "tl.compareGroups"]
    monkeypatch.setattr(_search, "search", lambda text, limit: [{"key": k} for k in hits[:limit]])
    assert planner._search("Treg cells are higher in R than NR") == ["tl.compareGroups"]
