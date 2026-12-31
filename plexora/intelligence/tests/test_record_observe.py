"""The investigation fills as the work does: a dataset gets a question, every
run that is evidence gets the descriptive claim of what it computed, a re-run
supersedes it, a look is an observation, and what a model proposed stays a
hypothesis or an interpretation -- never evidence, never a settled question."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import journal, observe
from plexora.intelligence.tests._cases import Rig


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def _descriptive(rig):
    return [c for c in rig.store.claims() if (c.get("props") or {}).get("descriptive")]


def test_a_dataset_gets_one_baseline_question_and_a_person_s_question_comes_first(rig):
    first = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())
    again = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())
    assert first["created"] and not again["created"] and again["question_id"] == first["question_id"]
    node = rig.store.node(first["question_id"])
    assert node["by"]["kind"] == "system" and node["props"]["kind"] == "baseline"
    assert "contain" in node["text"]
    asked = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts(),
                                 text="Do responders have more Tregs?", by="user", kind="user")
    assert observe.rootQuestion(rig.store, dataset=rig.dataset) == asked["question_id"]


def test_every_run_that_is_evidence_gets_a_supported_descriptive_claim_on_the_question(rig):
    question = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())["question_id"]
    ref = rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    [claim] = _descriptive(rig)
    assert claim["props"]["execution_ref"] == ref and ref in claim["text"]
    assert "kmeans: 3 levels (largest" in claim["text"]
    assert claim["relation"] == "descriptive" and claim["by"]["kind"] == "system"
    assert rig.status(claim["id"]) == "supported" and "descriptive_only" in rig.reasons(claim["id"])
    [link] = rig.store.links(claim=claim["id"])
    assert link["role"] == "supports" and rig.store.evidence(link["evidence_id"])["execution_ref"] == ref
    assert claim["id"] in rig.store.claimsOf(question)
    # A description answers nothing: the question stays open.
    assert observe.rootQuestion(rig.store, dataset=rig.dataset) == question
    summary = journal.propagate.questionSummary(rig.store, question)
    assert summary["state"] == "open"


def test_a_question_seeded_after_the_runs_adopts_their_claims(rig):
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    [claim] = _descriptive(rig)
    question = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())["question_id"]
    assert claim["id"] in rig.store.claimsOf(question)


def test_a_re_run_supersedes_the_claim_the_earlier_run_made(rig):
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    rig.run("tl.cluster", method="kmeans", k=5, label="kmeans")
    old, new = sorted(_descriptive(rig), key=lambda c: c["created_rev"])
    assert "5 levels" in new["text"] and "3 levels" in old["text"]
    assert rig.store.edge(new["id"], old["id"], "supersedes") is not None
    assert rig.store.claim(old["id"])["props"]["superseded_by"] == new["id"]
    assert [c["id"] for c in observe.current(rig.store, dataset=rig.dataset)] == [new["id"]]


def test_the_same_analysis_again_makes_no_second_claim(rig):
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    [claim] = _descriptive(rig)                       # the second run is a duplicate: counted once, said once
    assert len(rig.store.links(claim=claim["id"])) == 1


def test_a_labelled_look_is_descriptive_evidence_and_an_unlabelled_one_is_not(rig):
    row = rig.session.record({"function": "hl.viewImage", "dataset": None, "status": "ok", "label": "viewImage",
                              "observation": True, "summary": "LSP11385.ome.tif opened in Plexora with its mask",
                              "arguments": {}, "outputs": []})
    assert journal.isEvidence(row)
    journal.record(rig.session, rig.store, row)
    record = rig.store.evidenceByRef(row["execution_id"])
    assert record["tier"] == "descriptive" and record["validity"] == "valid"
    [claim] = _descriptive(rig)
    assert claim["text"].startswith("LSP11385.ome.tif opened in Plexora")
    plain = rig.session.record({"function": "hl.viewImage", "dataset": None, "status": "ok", "arguments": {},
                                "outputs": []})
    assert not journal.isEvidence(plain)
    guest = rig.session.record({"function": "guest.ai_run_status", "dataset": None, "status": "ok",
                                "system": True, "guest": True, "arguments": {}, "outputs": []})
    assert not journal.isEvidence(guest)


def test_proposed_labels_are_provisional_hypotheses_never_evidence(rig):
    question = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())["question_id"]
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    [basis] = _descriptive(rig)
    made = observe.proposeLabels(rig.store, dataset=rig.dataset, column="kmeans", basis=basis["id"], labels=[
        {"cluster": "0", "label": "Tumour", "lineage": "melanocytic", "confidence": 0.8, "markers": ["SOX10+"]},
        {"cluster": "1", "label": "T cells", "lineage": "lymphoid", "confidence": 0.6, "markers": ["CD3e+"]}])
    assert len(made["claim_ids"]) == 2 and made["question_id"] == question
    for claim_id in made["claim_ids"]:
        claim = rig.store.claim(claim_id)
        assert claim["kind"] == "hypothesis" and claim["props"]["provisional"] and claim["by"]["kind"] == "model"
        assert rig.status(claim_id) != "supported" and rig.store.links(claim=claim_id) == []
        assert rig.store.edge(claim_id, basis["id"], "relevant_to") is not None
    again = observe.proposeLabels(rig.store, dataset=rig.dataset, column="kmeans", basis=basis["id"], labels=[
        {"cluster": "0", "label": "Tumour", "lineage": "melanocytic", "confidence": 0.8, "markers": ["SOX10+"]},
        {"cluster": "1", "label": "T cells", "lineage": "lymphoid", "confidence": 0.6, "markers": ["CD3e+"]}])
    assert set(again["claim_ids"]) <= set(made["claim_ids"])


def test_an_interpretation_is_kept_beside_its_claims_and_a_hypothesis_waits_for_a_test(rig):
    question = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())["question_id"]
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    [basis] = _descriptive(rig)
    before = rig.status(basis["id"])
    made = observe.interpret(rig.store, [
        {"kind": "computed", "text": "Three clusters.", "cites": [basis["id"]]},
        {"kind": "interpretation", "text": "One cluster dominates the section.", "cites": [basis["id"]]},
        {"kind": "hypothesis", "text": "The dominant cluster is tumour.", "cites": [basis["id"]],
         "test": "SOX10 is highest in the dominant cluster"}], dataset=rig.dataset)
    [note] = made["contributions"]
    [hypothesis] = made["hypotheses"]
    assert rig.store.node(note)["node_type"] == "contribution"
    assert rig.store.edge(note, basis["id"], "about") is not None
    claim = rig.store.claim(hypothesis)
    assert claim["kind"] == "hypothesis" and hypothesis in rig.store.claimsOf(question)
    assert rig.status(hypothesis) == "untested" and rig.status(basis["id"]) == before


def test_a_pair_table_is_summarised_by_its_strongest_pairs_once_each():
    import pandas as pd

    frame = pd.DataFrame({
        "image": ["img_s1"] * 6, "phenotype": ["A", "B", "A", "C", "A", "B"],
        "neighbour_phenotype": ["B", "A", "C", "A", "A", "C"],
        "logRatio": [1.5, 1.5, -2.0, -2.0, 3.0, 0.1], "pval_adj": [0.001, 0.001, 0.01, 0.01, 0.0001, 0.9]})
    said = observe._highlights(frame, "co")
    assert said.startswith("co: 2 of 3 pairs of different types differ from chance")
    assert "most enriched A-B +1.50 in s1" in said and "B-A" not in said
    assert "most depleted A-C -2.00 in s1" in said and "A-A" not in said       # a type with itself is left out
    assert observe._highlights(pd.DataFrame({"x": [1]}), "t") is None


def test_a_pair_table_links_only_to_a_claim_that_names_both_types():
    import pandas as pd

    from plexora.intelligence.record import evidence

    frame = pd.DataFrame({"phenotype": ["CD8 T", "CD8 T", "Tumour"], "neighbour_phenotype": ["CD8 T", "Tumour", "CD8 T"],
                          "z": [160.0, -40.0, -40.0], "pval_adj": [0.0, 0.0, 0.0]})
    rows = evidence.readouts(frame)
    assert [r["feature"] for r in rows] == ["CD8 T|Tumour", "Tumour|CD8 T"]          # a type with itself is left out
    assert evidence.pick(rows, {"subject": "CD8 T", "object": ""}) is None             # one type is not a pair
    assert evidence.pick(rows, {"subject": "Tumour", "object": "CD8 T"})["effect"] == -40.0


def test_proposed_names_never_compete_with_an_explanation(rig):
    question = observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())["question_id"]
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    [basis] = _descriptive(rig)
    labels = observe.proposeLabels(rig.store, dataset=rig.dataset, column="kmeans", basis=basis["id"], labels=[
        {"cluster": "0", "label": "Tumour", "markers": []}, {"cluster": "1", "label": "T cells", "markers": []}])
    made = journal.propagate  # noqa: F841 -- the module the rule lives beside
    from plexora.intelligence.record import actions

    held = actions.proposeHypothesis(rig.store, "T cells avoid the tumour", question=question, by="model")
    for claim_id in labels["claim_ids"]:
        assert rig.store.edge(held["claim_id"], claim_id, "alternative_to") is None
        assert rig.store.edge(claim_id, held["claim_id"], "alternative_to") is None


def test_a_pair_sentence_leaves_set_aside_populations_out_and_says_so():
    import pandas as pd

    frame = pd.DataFrame({
        "image": ["img_s1"] * 3, "phenotype": ["A", "A", "B"], "neighbour_phenotype": ["B", "Junk", "Junk"],
        "logRatio": [1.5, -3.0, 2.0], "pval_adj": [0.001, 0.001, 0.001]})
    said = observe._highlights(frame, "co", exclude={"Junk"})
    assert "Junk" not in said and "2 pairs with set-aside populations not shown" in said
    assert "most enriched A-B +1.50" in said
    named = observe._highlights(frame.replace({"A": "0", "B": "1"}), "co", names={"0": "T cell", "1": "Tumour"})
    assert "T cell-Tumour +1.50" in named


def test_a_run_on_the_clusters_reads_in_their_proposed_names():
    labels = {"column": "leiden", "proposed": "phenotype_proposed", "names": {"0": "T cell"},
              "flagged": {"14": "Debris"}}
    assert observe._naming({"arguments": {"phenotype": "leiden"}}, labels) == ({"0": "T cell"}, {"14"})
    assert observe._naming({"arguments": {"phenotype": "phenotype_proposed"}}, labels) == ({}, {"Debris"})
    assert observe._naming({"arguments": {"phenotype": "domains"}}, labels) == ({}, set())


def test_a_number_with_no_null_is_context_for_a_hypothesis_with_a_direction():
    from plexora.intelligence.record import evidence

    claim = {"relation": "proximity", "direction": "up", "subject": "A", "object": "B"}
    assert evidence.role({"effect": 0.4, "q": None}, claim) == ("contextual_support", ["no_statistic"])
    assert evidence.role({"effect": 0.4, "q": None}, {"relation": "descriptive"})[0] == "supports"
    assert evidence.readouts(__import__("pandas").DataFrame({
        "typeA": ["A"], "typeB": ["B"], "log2Ratio": [1.2], "pval_adj": [0.01]}))[0]["pair"] == ["A", "B"]


def test_a_hypothesis_is_never_tested_by_the_result_it_was_read_from(rig):
    observe.seedQuestion(rig.store, dataset=rig.dataset, facts=rig.facts())
    rig.run("sp.spatialCooccurrence", phenotype="phenotype", graphMethod="radius", radius=30, nPerms=50,
            label="co")
    frame = rig.session.tableFor(rig.dataset).uns("co")
    strong = frame[(frame["phenotype"] != frame["neighbour_phenotype"]) & (frame["pval_adj"] < 0.05)]
    row = strong.sort_values("logRatio").iloc[0]
    a, b = str(row["phenotype"]), str(row["neighbour_phenotype"])
    [basis] = [c for c in _descriptive(rig) if c["props"]["function"] == "sp.spatialCooccurrence"]
    made = observe.interpret(rig.store, [
        {"kind": "hypothesis", "text": f"{a} cells gather around {b} cells.", "cites": [basis["id"]],
         "test": {"analysis": "test-cooccurrence", "populations": [a, b], "expect": "enriched",
                  "prediction": f"{a} and {b} co-occur more than chance"}}], dataset=rig.dataset)
    [hypothesis] = made["hypotheses"]
    claim = rig.store.claim(hypothesis)
    assert (claim["subject"], claim["object"], claim["direction"]) == (a, b, "up")
    assert claim["props"]["test"]["analysis"] == "test-cooccurrence"
    # It was read from that co-occurrence, which therefore does not test it.
    assert claim["props"]["generated_from"] == [basis["props"]["execution_ref"]]
    assert not [l for l in rig.store.links(claim=hypothesis) if l["role"] in ("supports", "challenges", "tests")]
    assert rig.status(hypothesis) == "untested"
    # A hypothesis read from something else is tested by the same co-occurrence: the most depleted pair,
    # expected depleted, is supported.
    rig.run("tl.cluster", method="kmeans", k=3, label="kmeans")
    other = next(c for c in _descriptive(rig) if c["props"]["function"] == "tl.cluster")
    made = observe.interpret(rig.store, [
        {"kind": "hypothesis", "text": f"{a} cells keep away from {b} cells.", "cites": [other["id"]],
         "test": {"analysis": "test-cooccurrence", "populations": [a, b], "expect": "depleted",
                  "prediction": f"{a} and {b} co-occur less than chance"}}], dataset=rig.dataset)
    [second] = made["hypotheses"]
    assert second != hypothesis
    [link] = [l for l in rig.store.links(claim=second) if l["role"] in ("supports", "challenges")]
    assert link["role"] == "supports" and rig.status(second) != "untested"


def test_a_pair_measured_at_several_distances_is_read_at_contact():
    import pandas as pd

    from plexora.intelligence.record import evidence

    # CD8 T cells avoid the tumour at contact and share its region further out (LSP11385, run 3).
    frame = pd.DataFrame({"radius": [20.0, 50.0, 200.0], "typeA": ["CD8 T"] * 3, "typeB": ["Tumour"] * 3,
                          "log2Ratio": [-0.94, -0.34, 1.05], "pval_adj": [0.0099, 0.0099, 0.0099]})
    row = evidence.pick(evidence.readouts(frame), {"subject": "CD8 T", "object": "Tumour"})
    assert row["group"] == "20.0" and row["effect"] == -0.94
    claim = {"relation": "proximity", "direction": "up", "subject": "CD8 T", "object": "Tumour",
             "scope": {"dataset": "d"}}
    assert evidence.role(row, claim)[0] == "challenges"


def test_a_colocalisation_is_described_at_contact_and_at_its_widest():
    import pandas as pd

    frame = pd.DataFrame({"image": ["img_s1", "img_s1"], "radius": [20.0, 200.0], "typeA": ["CD8 T"] * 2,
                          "typeB": ["Tumour"] * 2, "ratio": [0.52, 2.08], "log2Ratio": [-0.94, 1.05],
                          "pval_adj": [0.0099, 0.0099]})
    said = observe._highlights(frame, "coloc")
    assert said == ("coloc: CD8 T-Tumour against shuffled labels at 20 0.52x in s1 (adjusted p 0.010); "
                    "at 200 2.08x in s1 (adjusted p 0.010)")


def test_a_cohort_test_is_read_through_its_contract_with_its_unit_and_n():
    """`tl.summarizeSamples` across patients: the claim holds the pairs that differ at the replicate and the
    strongest, each with its effect, CI and adjusted p, at the unit and n the run recorded -- so a reading of
    the cohort can cite and quote it. Same-type pairs and the second of A-B/B-A are left out, as a pair table
    reads; a set-aside population is counted, not shown. Before, the claim said only the table's shape."""
    import pandas as pd

    frame = pd.DataFrame({"n": 6, "effect": [0.99, 0.92, 0.92, 0.83, -1.88, 0.10],
                          "ci_low": [0.94, 0.87, 0.87, 0.67, -2.0, -0.2],
                          "ci_high": [1.03, 0.95, 0.95, 0.92, -1.7, 0.4],
                          "pval_adj": [0.037, 0.037, 0.037, 0.031, 0.037, 0.6]},
                         index=pd.Index(["T::T", "T::Tumour", "Tumour::T", "Tumour::Ki67 tumour", "T::Junk",
                                         "Ki67 tumour::T"], name="feature"))
    params = {"unitOfReplication": "patient", "nReplicates": 6}
    said = observe._cohortRows(frame, "cohortCooccurrence", "tl.summarizeSamples", params, exclude={"Junk"})
    assert said == ("cohortCooccurrence: 2 of 3 pairs of different types differ across 6 patients (adjusted p "
                    "< 0.05); strongest Tumour-Ki67 tumour +0.83 (95% CI +0.67 to +0.92, adjusted p 0.031), "
                    "T-Tumour +0.92 (95% CI +0.87 to +0.95, adjusted p 0.037) (median difference from null); "
                    "1 with set-aside populations not shown")
    radii = frame.rename(index=lambda f: f + "::30.0")
    assert "Tumour-Ki67 tumour at 30 +0.83" in observe._cohortRows(radii, "c", "tl.summarizeSamples", params)
    # A function without a cohort contract, or a table without its columns, is not read this way.
    assert observe._cohortRows(frame, "c", "sp.spatialCooccurrence", params) is None
    assert observe._cohortRows(frame.drop(columns="pval_adj"), "c", "tl.summarizeSamples", params) is None


def test_a_paired_cohort_test_says_paired_and_which_arm_minus_which():
    """`tl.summarizeSamples(pairBy=)` in a matched design: the claim says it is paired, at the pairs, and that its
    effect is a within-pair difference of one arm minus the other -- not a difference from the null, and not the
    `mean_group`/`mean_reference` column names."""
    import pandas as pd

    frame = pd.DataFrame({"group": "treated", "reference": "baseline", "n": 6, "effect": [0.56, 0.02],
                          "effectType": "medianPairedDifference", "ci_low": [0.31, -0.2], "ci_high": [0.66, 0.3],
                          "pval": [0.031, 0.84], "pval_adj": [0.031, 0.84], "mean_group": [1.1, 0.4],
                          "mean_reference": [0.5, 0.4]},
                         index=pd.Index(["T cell::Tumour::50.0", "Stroma::Tumour::50.0"], name="feature"))
    params = {"unitOfReplication": "patient", "nReplicates": 6, "pairBy": "patient", "nPairs": 6}
    said = observe._cohortRows(frame, "colocalisation_1_cohort", "tl.summarizeSamples", params)
    assert said == ("colocalisation_1_cohort: 1 of 2 pairs of different types differ across 6 patients, paired "
                    "(adjusted p < 0.05); strongest T cell-Tumour at 50 +0.56 (95% CI +0.31 to +0.66, adjusted p "
                    "0.031) (median paired difference, treated minus baseline)")


def test_a_place_keeps_its_full_name_when_its_short_name_is_shared():
    """Twelve images of one section each (`P00_img0_s1` ...): `s1` for all twelve read as one section, and a
    real run's model concluded the strongest pairs were all in a single image. Short names only while
    distinct."""
    import pandas as pd

    frame = pd.DataFrame({"image": ["P00_img0_s1", "P01_img0_s1"], "phenotype": ["A", "A"],
                          "neighbour_phenotype": ["B", "B"], "logRatio": [1.2, 0.8], "pval_adj": [0.0001, 0.0001]})
    said = observe._highlights(frame, "co")
    assert "in P00_img0_s1" in said and " in s1" not in said
    sections = frame.assign(image=["img_s1", "img_s2"])
    assert "+1.20 in s1" in observe._highlights(sections, "co")


def test_the_baseline_question_of_cells_without_positions_asks_how_they_differ(rig):
    """A dataset of dissociated cells is not asked how its cells sit in a tissue: a real Kang run's model spent
    a paragraph saying it could not answer that. With coordinates, or not knowing, the question is as before."""
    assert observe.baselineQuestion({"label": "pbmc", "spatial": False, "sample_ids": ["a", "b"]}) == (
        "What cell populations does pbmc contain, and how do they differ between its samples?")
    assert observe.baselineQuestion({"label": "pbmc", "coordinates": False, "n_samples": 1}).endswith(
        "and what marks each?")
    assert observe.baselineQuestion({"label": "tissue", "coordinates": True}) == observe.BASELINE.format(
        label="tissue")
    assert observe.baselineQuestion({"label": "x"}) == observe.BASELINE.format(label="x")
    made = observe.seedQuestion(rig.store, dataset="d1", facts={"identity_fp": "f1", "label": "pbmc",
                                                                 "spatial": False, "sample_ids": ["a", "b"]})
    assert "differ between its samples" in rig.store.node(made["question_id"])["text"]



def test_a_domain_s_neighbours_name_the_image_they_were_counted_in():
    """Four images' rows for one domain read as one row repeated four times ("CD8 T cells 0.15 in domain_5",
    a real 12-image run): with several images, each row names its image too."""
    import pandas as pd

    frame = pd.DataFrame({"image": ["P00_img0_s1", "P01_img0_s1"], "group": ["domain_5", "domain_5"],
                          "phenotype": ["Stroma", "Stroma"], "neighbour_phenotype": ["T", "T"],
                          "fraction": [0.15, 0.13], "nCells": [80, 90]})
    said = observe._highlights(frame, "nc")
    assert "0.15 in domain_5 of P00_img0_s1" in said and "0.13 in domain_5 of P01_img0_s1" in said
    assert " of " not in observe._highlights(frame.assign(image="P00_img0_s1"), "nc").split(":", 1)[1].replace(
        "largest neighbour fractions around", "")



def test_a_paired_two_arm_comparison_says_its_unit_its_pairing_and_which_way_it_points():
    """tl.compareGroups paired by donor (Kang: 16 samples, 8 donors): the claim reads "across 8 replicates,
    paired", which arm minus which, and no "in all" for the one stratum; a real run's claim read "across 16
    replicate::labels" and "IFN-stimulated T cells in all +0.37"."""
    import pandas as pd

    frame = pd.DataFrame({"group": "all", "effect": [0.37, -0.23], "ci_low": [0.30, -0.32], "ci_high": [0.54, -0.19],
                          "pval_adj": [0.009, 0.009], "mean_stim": [0.40, 0.05], "mean_ctrl": [0.03, 0.28]},
                         index=pd.Index(["IFN T cells", "CD14 monocytes"], name="feature"))
    params = {"unitOfReplication": "replicate", "nReplicates": 8, "pairBy": "replicate", "nPairs": 8}
    said = observe._cohortRows(frame, "compareGroups", "tl.compareGroups", params)
    assert "2 of 2 features differ across 8 replicates, paired (adjusted p < 0.05)" in said
    assert "IFN T cells +0.37" in said and " in all" not in said and "(effect, stim vs ctrl)" in said
    # With the baseline passed (the engine's `reference`), the arms are named from the run, not the columns.
    named = frame.drop(columns=["mean_stim", "mean_ctrl"]).assign(group="stim", mean_group=[0.40, 0.05],
                                                                   mean_reference=[0.03, 0.28])
    said = observe._cohortRows(named, "compareGroups", "tl.compareGroups", {**params, "reference": "ctrl"})
    assert "(effect, stim vs ctrl)" in said and "group vs reference" not in said
