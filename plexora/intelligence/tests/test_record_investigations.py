"""Investigations above datasets (`intelligence/record/investigations.py`) and the
canonical identity that lets two datasets' claims meet: one dataset gets an
implicit investigation; several get one question; two datasets' claims about
the same populations are paired by how the datasets relate, and contextual
consistency is never independent confirmation."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, cohorts, graph, investigations, mapping
from plexora.intelligence.record.store import InquiryStore


@pytest.fixture
def store(tmp_path):
    made = InquiryStore(tmp_path / "inquiry.sqlite")
    yield made
    made.close()


def _cohort(store, dataset, modality, ids):
    store.transact(f"cohort:{dataset}", lambda tx: cohorts.register(tx, dataset, {
        "identity_fp": dataset, "label": dataset, "sample_ids": ids, "modality": modality,
        "measurement": "protein" if modality == "imaging" else "RNA"}))


def _claim(store, dataset, subject, obj, canonical=None):
    def work(tx):
        made = actions.addClaim(tx, f"{subject} sit next to {obj} in {dataset}", by="user", kind="hypothesis",
                                fields={"relation": "proximity", "subject": subject, "object": obj,
                                        "direction": "up"}, dataset=dataset,
                                props={"subject_canonical": canonical[0], "object_canonical": canonical[1]}
                                if canonical else None)
        return made["id"]
    made, _ = store.transact(f"claim:{dataset}:{subject}:{obj}", work)
    return made


def test_one_dataset_gets_one_implicit_investigation_that_frames_its_question(store):
    q, _ = store.transact("q", lambda tx: actions.addQuestion(tx, "What is in it?", by="user"))
    first = investigations.ensure(store, "ds1", {"identity_fp": "fp1", "label": "image"}, question=q)
    again = investigations.ensure(store, "ds1", {"identity_fp": "fp1", "label": "image"}, question=q)
    assert first["created"] and not again["created"] and first["investigation_id"] == again["investigation_id"]
    assert [e["dst"] for e in store.edgesFrom(first["investigation_id"], "frames")] == [q]
    assert investigations.members(store, first["investigation_id"]) == ["ds1"]


def test_two_modalities_of_the_same_cells_are_paired_as_context_never_as_replication(store):
    _cohort(store, "cycif", "imaging", ["P1", "P2", "P3"])
    _cohort(store, "rna", "scRNASeq", ["Q1", "Q2", "Q3"])
    started = investigations.start(store, ["cycif", "rna"], "Do CD8 T cells sit with tumour cells?")
    a = _claim(store, "cycif", "CD8-high cells", "Tumour cells", ("l:cd8_t", "l:melanocytic"))
    b = _claim(store, "rna", "CD8A+ T cells", "Melanoma cells", ("l:cd8_t", "l:melanocytic"))
    [pair] = investigations.pairs(store, started["investigation_id"])
    assert {pair["a"], pair["b"]} == {a, b} and pair["kind"] != "native"
    assert "cross_modal_proxy" in pair["reasons"] and pair["words"].startswith("consistent with")
    made = investigations.generalise(store, started["investigation_id"], pair, "CD8 T cells sit with tumour cells")
    general = store.claim(made["claim_id"])
    assert general["scope"]["investigation"] == started["investigation_id"]
    assert {e["src"] for e in store.edgesTo(made["claim_id"], "specializes")} == {a, b}
    assert store.edge(pair["a"], pair["b"], "corresponds_to") is not None
    # Different populations by their canonical lineage are never paired.
    _claim(store, "rna", "B cells", "Melanoma cells", ("l:b_cell", "l:melanocytic"))
    assert len(investigations.pairs(store, started["investigation_id"])) == 1


def test_every_lineage_has_a_cell_ontology_id_or_says_why_and_every_marker_a_mapping_type():
    seed = mapping.seed()
    assert all(l.get("cl_id") or l.get("cl_note") for l in seed["lineages"])
    assert all(l["cl_id"].startswith("CL:") for l in seed["lineages"] if l.get("cl_id"))
    assert {m["mapping_type"] for m in seed["markers"]} <= {"one_to_one", "complex", "family", "isoform", "epitope",
                                                             "cocktail", "stain"}
    assert "exhausted" in seed["states"] and "exhausted" not in {l["canonical"] for l in seed["lineages"]}


# -- the datasets read together (`synthesise_across`) ------------------------------------------------------------------


def _hypothesis(store, dataset, subject, obj, canonical, *, direction="up", analysis="colocalization-scales",
                text=None):
    """A model's hypothesis about two populations, as `observe.interpret` keeps it (its test, its canonical ends)."""
    from plexora.intelligence.record import observe

    def work(tx):
        q = actions.addQuestion(tx, f"What is in {dataset}?", by="user", props={"dataset": dataset})
        item = observe._hypothesisOf({"test": {"analysis": analysis, "populations": [subject, obj],
                                               "expect": "enriched" if direction == "up" else "depleted",
                                               "prediction": "they sit together"}},
                                     text or f"{subject} sit near {obj} in {dataset}")
        made = actions.addHypothesis(tx, item, question=q, primary=None, by={"kind": "model", "name": "interpret"},
                                     dataset=dataset)
        tx.emit("node.updated", {"id": made, "fields": {"props": {"subject_canonical": canonical[0],
                                                                  "object_canonical": canonical[1]}}})
        return made
    made, _ = store.transact(f"h:{dataset}:{subject}:{obj}:{direction}:{analysis}", work)
    return made


def _together(store, members, question="Do T cells sit with tumour cells?"):
    """An investigation over `members`, asked one question: its id."""
    return investigations.start(store, list(members), question)["investigation_id"]


@pytest.fixture
def opposed(store):
    """Two imaging cohorts nobody has related: T cells by tumour cells in one, away from them in the other; and a
    pair that agrees (stroma by tumour cells in both)."""
    _cohort(store, "mibi", "imaging", ["90de", "21d7"])
    _cohort(store, "imc", "imaging", ["s1"])
    ids = {"a_up": _hypothesis(store, "mibi", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial")),
           "b_down": _hypothesis(store, "imc", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial"),
                                 direction="down"),
           "a_stroma": _hypothesis(store, "mibi", "Stroma", "Tumour cells", ("l:fibroblast", "l:epithelial")),
           "b_stroma": _hypothesis(store, "imc", "Stroma", "Tumour cells", ("l:fibroblast", "l:epithelial"))}
    return _together(store, ["mibi", "imc"]), ids


def test_pairs_carry_their_id_and_datasets_and_a_contradiction_comes_first(opposed, store):
    iid, ids = opposed
    found = investigations.pairs(store, iid)
    assert [p["same_direction"] for p in found] == [False, True]
    odds = found[0]
    assert {odds["a"], odds["b"]} == {ids["a_up"], ids["b_down"]} and odds["id"].startswith("pr_")
    assert {odds["a_dataset"], odds["b_dataset"]} == {"mibi", "imc"} and odds["words"] == "at odds with"
    assert odds["id"] == investigations.pairId(odds["b"], odds["a"])
    # Cohorts nobody has said are different patients: agreement is context, never independent validation.
    assert not any(investigations.independentSupport(store, p) for p in found)


def test_two_states_of_one_lineage_are_paired_only_with_the_same_two_by_name(opposed, store):
    """Proliferating and plain epithelium in one dataset, Slug+ and GATA3+ tumour cells in another: every end is
    epithelial, and a real run paired them and read a contradiction. Within one lineage only the same two names
    pair (a cluster's `(3)` and case aside); pairs across lineages are as before."""
    iid, ids = opposed
    before = {p["id"] for p in investigations.pairs(store, iid)}
    _hypothesis(store, "mibi", "Epithelial (3)", "Proliferating epithelial", ("l:epithelial", "l:epithelial"))
    _hypothesis(store, "imc", "Slug+ tumor cells", "GATA3+ cMyc+ tumor cells", ("l:epithelial", "l:epithelial"),
                direction="down")
    assert {p["id"] for p in investigations.pairs(store, iid)} == before
    same = _hypothesis(store, "imc", "proliferating epithelial", "Epithelial", ("l:epithelial", "l:epithelial"),
                       direction="down")
    assert [p for p in investigations.pairs(store, iid) if same in (p["a"], p["b"])]


def test_different_states_of_a_lineage_are_context_never_a_pair(opposed, store):
    """Hypoxic epithelium away from endothelium in one dataset, Slug+ tumour cells beside it in the other: the
    same lineages, different states (`mapping.stateOf`: hypoxic, and none), so not a pair to call consistent or
    at odds (a real MIBI-TOF + IMC reading did); they are context, said with why. The same state in both
    (proliferating and proliferative), or none in either, pairs as before."""
    from plexora.intelligence.record import mapping

    assert mapping.stateOf("Hypoxic epithelial cell") == ["hypoxic"]
    assert mapping.stateOf("proliferative tumour cells") == ["proliferating"]
    assert mapping.stateOf("Slug+ tumor cells") == []
    # Other spellings of a state say it too, so they are never read as no state and paired with one that has none.
    assert mapping.stateOf("IFN-stimulated CD14+ monocytes") == ["IFN-responsive"]
    assert mapping.stateOf("ISG-high monocytes") == mapping.stateOf("interferon-response B cells") == ["IFN-responsive"]
    assert mapping.stateOf("Cycling T cells") == ["proliferating"] and mapping.stateOf("CD14+ monocytes") == []
    iid, ids = opposed
    before = {p["id"] for p in investigations.pairs(store, iid)}
    hyp = _hypothesis(store, "mibi", "Hypoxic epithelial cell", "Endothelial cell", ("l:epithelial", "l:endothelial"),
                      direction="down")
    slug = _hypothesis(store, "imc", "Endothelial cells", "Slug+ tumor cells", ("l:endothelial", "l:epithelial"))
    assert {p["id"] for p in investigations.pairs(store, iid)} == before
    [context] = [c for c in investigations.contextPairs(store, iid) if {c["a"], c["b"]} == {hyp, slug}]
    assert "different states of l:epithelial" in context["why"] and "hypoxic" in context["why"]
    a = _hypothesis(store, "mibi", "Proliferating epithelial", "CD8 T cells", ("l:epithelial", "l:cd8_t"))
    b = _hypothesis(store, "imc", "CD8 T cells", "proliferative tumour cells", ("l:cd8_t", "l:epithelial"))
    assert [p for p in investigations.pairs(store, iid) if {p["a"], p["b"]} == {a, b}]


def test_a_kept_reading_holds_its_provenance_its_contradiction_and_untested_proposals(opposed, store):
    iid, ids = opposed
    odds, agree = investigations.pairs(store, iid)
    said = {"paragraphs": [{"text": "Stroma sits beside tumour cells in both datasets, as context for each other "
                            "in the figure.", "cites": [agree["id"], ids["a_up"]]}],
            "relations": [{"pair": odds["id"], "a": odds["a"], "b": odds["b"], "kind": "at_odds", "by": "model",
                           "why": "one expects T cells near the tumour, the other away"}],
            "proposals": [{"text": "Fibroblasts may shape where T cells enter the tumour.",
                           "populations": ["l:fibroblast", "l:t_cell"], "datasets": ["mibi", "imc"],
                           "basis": "stroma lines the nests in both"}]}
    kept = investigations.keepReading(store, iid, said, "s1")
    contribution = store.node(kept["contribution_id"])
    cites = {c["id"]: c for c in contribution["props"]["cites"]}
    assert sorted(cites[agree["id"]]["datasets"]) == ["imc", "mibi"] and cites[ids["a_up"]]["datasets"] == ["mibi"]
    assert iid in {e["dst"] for e in store.edgesFrom(contribution["id"], "about")}
    # The contradiction is an edge that moves nothing.
    edge = store.edge(odds["a"], odds["b"], "contradicts")
    assert edge is not None and edge["scope"]["investigation"] == iid
    assert "contradicts" not in graph.PROPAGATES
    assert store.edge(agree["a"], agree["b"], "relevant_to") is None   # never stated, never drawn
    # A proposal is a hypothesis nothing can test: no relation, no subject, no object, no prediction, no link.
    [proposal] = [store.claim(p) for p in kept["proposals"]]
    assert proposal["kind"] == "hypothesis" and proposal["props"]["state"] == "proposed"
    assert (proposal["subject"], proposal["object"]) == ("", "") and proposal["scope"] == {"investigation": iid}
    assert not store.edgesFrom(proposal["id"], "predicts") and not store.links(claim=proposal["id"])
    from plexora.intelligence.record import evidence

    assert evidence.pick([{"pair": ["Stroma", "T cells"], "effect": 1.0}], proposal) is None
    # A second set of reports reads again; the new reading supersedes the old.
    again = investigations.keepReading(store, iid, said, "s2")
    assert [e["dst"] for e in store.edgesFrom(again["contribution_id"], "supersedes")] == [kept["contribution_id"]]
    assert again["supersedes"] == kept["contribution_id"]


def test_replication_is_allowed_only_where_two_cohorts_are_known_to_be_different_patients(store):
    _cohort(store, "c1", "imaging", ["P1", "P2"])
    _cohort(store, "c2", "imaging", ["Q1", "Q2"])
    _cohort(store, "rna", "scRNASeq", ["R1"])
    a = _hypothesis(store, "c1", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial"))
    b = _hypothesis(store, "c2", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial"))
    c = _hypothesis(store, "rna", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial"))
    iid = _together(store, ["c1", "c2", "rna"])

    def pair(x, y):
        return next(p for p in investigations.pairs(store, iid) if {p["a"], p["b"]} == {x, y})

    def borneOut(claim):
        """Its own dataset's results bear it out (the assessment code keeps, here written directly)."""
        held = store.claim(claim)
        store.transact(f"assessed:{claim}", lambda tx: tx.emit("assessment.computed", {
            "claim_id": claim, "scope_fp": held["scope_fp"], "evidence_set_hash": "e", "status": "supported",
            "ceiling": "supported", "reasons": ["independent_replication"], "detail": {"admissible": ["ex_1"]}}))
    assert not investigations.independentSupport(store, pair(a, b))                 # unknown: not known to differ
    person = {"kind": "person", "name": "scientist"}
    store.transact("rel:c1:c2", lambda tx: cohorts.declare(tx, "c1", "c2", "independent_cohort", by=person))
    store.transact("rel:c1:rna", lambda tx: cohorts.declare(tx, "c1", "rna", "independent_cohort", by=person))
    assert not investigations.independentSupport(store, pair(a, b))                 # two hypotheses, nothing tested
    # The runner's verdicts decide first: each claim's declared test, at its unit (an exploratory one is not enough).
    tested = {a: "supported", b: "supported (exploratory)"}
    assert not investigations.independentSupport(store, pair(a, b), verdicts=tested)
    assert investigations.independentSupport(store, pair(a, b), verdicts={**tested, b: "supported"})
    for claim in (a, b, c):
        borneOut(claim)
    assert investigations.independentSupport(store, pair(a, b))                     # same kind, modality, direction
    assert pair(a, b)["independent"] and pair(a, b)["words"] == investigations.REPLICATED_WORDS
    assert not investigations.independentSupport(store, pair(a, c))                 # another modality: a proxy
    store.transact("rel:c1:c2:same", lambda tx: cohorts.declare(tx, "c1", "c2", "matched_patient", by=person))
    assert not investigations.independentSupport(store, pair(a, b))                 # the same patients again
    store.transact("rel:c1:c2:sim", lambda tx: cohorts.declare(tx, "c1", "c2", "similar_cohort", by=person))
    # Declared similar cohorts: replicated again, and only this pair says so.
    assert pair(a, b)["independent"] and pair(a, b)["words"] == investigations.REPLICATED_WORDS
    assert not pair(a, c)["independent"] and pair(a, c)["words"] != investigations.REPLICATED_WORDS


def test_a_group_difference_is_its_own_kind_of_claim_and_an_old_store_reads_it_so(store):
    """A share that differs between the arms and two populations sitting together are two claims: never merged in
    one dataset, never paired across two. A store from before kept the difference as `proximity`."""
    from plexora.intelligence.record import observe

    _cohort(store, "c1", "imaging", ["P1"])
    _cohort(store, "c2", "imaging", ["Q1"])
    near = _hypothesis(store, "c1", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial"))
    more = _hypothesis(store, "c1", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial"),
                       analysis="compare-composition", text="T cells sit near Tumour cells in c1")
    assert near != more and store.claim(more)["relation"] == "difference"
    assert store.claim(more)["required_tier"] == "cohort"
    other = _hypothesis(store, "c2", "T cells", "Tumour cells", ("l:t_cell", "l:epithelial"),
                        analysis="compare-composition")
    iid = _together(store, ["c1", "c2"])
    found = {frozenset((p["a"], p["b"])): p["relation"] for p in investigations.pairs(store, iid)}
    assert found == {frozenset((more, other)): "difference"}
    # An older store: the difference written as proximity is still read as a difference.
    old = {"relation": "proximity", "props": {"test": {"analysis": "compare-composition"}}}
    assert observe.nativeKind(old) == "difference" and observe.nativeKind({"relation": "proximity"}) == "proximity"


def test_the_contradictions_are_code_s_and_stand_whatever_becomes_of_the_reading(opposed, store):
    """No reading, a second look, a kept reading: each pair at odds is one `contradicts` edge, stated by code, and
    retired by code once the pair is no longer at odds."""
    iid, ids = opposed
    stated = investigations.stateContradictions(store, iid)
    [edge] = store.edges(relation="contradicts")
    assert stated["edges"] == [edge["id"]] and {edge["src"], edge["dst"]} == {ids["a_up"], ids["b_down"]}
    assert edge["scope"]["by"] == "code" and edge["scope"]["investigation"] == iid
    # Looked at again (the members report again): the same edge.
    again = investigations.stateContradictions(store, iid)
    assert again["edges"] == again["retired"] == [] and len(store.edges(relation="contradicts", retired=True)) == 1
    # A reading that is kept and says the same adds none.
    odds = investigations.pairs(store, iid)[0]
    kept = investigations.keepReading(store, iid, {
        "paragraphs": [{"text": "The two datasets disagree about T cells and tumour cells.", "cites": [odds["id"]]}],
        "relations": [{"pair": odds["id"], "a": odds["a"], "b": odds["b"], "kind": "at_odds", "by": "model",
                       "why": "opposite expectations"}],
        "proposals": []}, "s2")
    assert kept["edges"] == []
    [edge] = store.edges(relation="contradicts", retired=True)
    assert edge["scope"]["by"] == "code"
    # The pair no longer at odds (a member left): code retires its edge.
    store.transact("left", lambda tx: tx.emit("node.updated", {"id": iid, "fields": {"props": {"members": ["mibi"]}}}))
    assert investigations.stateContradictions(store, iid)["retired"] == [edge["id"]]
    assert store.edges(relation="contradicts") == []
