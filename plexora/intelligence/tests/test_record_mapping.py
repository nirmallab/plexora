"""The mapping layer: one seed shipped as data, correspondences above a floor
only, a person's rows that a seed update never replaces, and a modality read
from the data or the study context."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import mapping
from plexora.intelligence.record.store import InquiryStore


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "inquiry.sqlite")
    held.transact("seed", mapping.sync)
    yield held
    held.close()


def test_the_seed_ships_and_every_row_has_its_provenance():
    data = mapping.seed()
    assert data["version"] and len(data["markers"]) >= 70
    assert all(m["provenance"] for m in data["markers"])
    assert {p["id"] for p in data["programs"]} >= {"p:ifn_response", "p:immunoregulatory_myeloid"}


def test_a_protein_and_its_gene_are_one_marker(store):
    assert mapping.resolve(store, "PD-L1")["id"] == "m:pdl1"
    assert mapping.resolve(store, "CD274")["id"] == "m:pdl1"
    assert mapping.resolve(store, "b7-h1")["id"] == "m:pdl1"
    assert {c["name"] for c in mapping.correspondences(store, "PD-L1", to="rna")} == {"CD274"}


def test_a_correspondence_below_the_floor_is_never_used(store):
    assert mapping.resolve(store, "panCK")["confidence"] < mapping.MAPPING_MIN_CONFIDENCE
    assert mapping.aliasesFor(store, {"subject": "panCK"}) == []
    assert "CD274" in mapping.aliasesFor(store, {"subject": "PD-L1"})


def test_a_panel_is_credited_only_with_what_it_stains_for(store):
    have, lack = mapping.measurable(store, ["PD-L1", "STAT1", "CD163"], ["PDL1", "CD68", "ISG15"])
    assert have == ["PD-L1"] and lack == ["STAT1", "CD163"]
    have, _ = mapping.measurable(store, ["PD-L1"], ["CD274"], measurement="rna")
    assert have == ["PD-L1"]
    _, lack = mapping.measurable(store, ["PD-L1"], ["CD274"], measurement="protein")
    assert lack == []                                       # CD274 is also an antibody's name


def test_a_persons_row_survives_a_seed_update(store):
    store.transact("mine", lambda tx: mapping.add(tx, {"id": "m:pdl1", "kind": "marker", "canonical": "PD-L1",
                                                       "protein": ["PD-L1", "SP263"], "gene": ["CD274"],
                                                       "confidence": 0.99}, by={"kind": "person", "name": "u"}))
    store.transact("again", mapping.sync)
    held = store.mapping("m:pdl1")
    assert held["source"] == "workspace" and "SP263" in held["protein"]
    with pytest.raises(PermissionError):
        store.transact("model", lambda tx: mapping.add(tx, {"canonical": "X"}, by={"kind": "model", "name": "m"}))


def test_modality_comes_from_the_context_before_the_data():
    assert mapping.datasetModality("imaging", spatial=True) == "imaging"
    assert mapping.datasetModality("transcriptomics", spatial=False) == "scRNASeq"
    assert mapping.datasetModality("transcriptomics", spatial=True) == "spatialTranscriptomics"
    assert mapping.datasetModality("imaging", spatial=True, context="single-cell RNA") == "scRNASeq"
    assert mapping.family("scRNASeq") != mapping.family("imaging")


# -- a person's rows beside the seed's ---------------------------------------------------------------

PERSON = {"kind": "person", "name": "u"}


def test_the_store_keeps_each_lineage_s_term_and_a_person_s_lineage_counts_where_the_seed_s_would(store):
    held = store.mapping("l:cd8_t")["extra"]
    assert held["cl_id"] == "CL:0000625" and held["cl_label"] == "CD8-positive, alpha-beta T cell"
    assert store.mapping("l:melanocytic")["extra"]["cl_id"] == "CL:0000148"
    assert [e["id"] for e in mapping.entries(store, "lineage")] == [i["id"] for i in mapping.seed()["lineages"]]
    # A marker the shipped graph does not have (DEFA5), and the lineage a person files it under.
    store.transact("hd5", lambda tx: mapping.add(tx, {"id": "m:defa5", "kind": "marker", "canonical": "DEFA5",
                                                      "protein": ["DEFA5", "HD5"], "gene": ["DEFA5"],
                                                      "confidence": 0.95}, by=PERSON))
    store.transact("paneth", lambda tx: mapping.add(tx, {"id": "l:paneth", "kind": "lineage",
                                                         "canonical": "Paneth cell", "aliases": ["paneth cells"],
                                                         "markers_any": ["DEFA5"], "parent": "l:epithelial",
                                                         "cl_id": "CL:0000510", "cl_label": "paneth cell"},
                                                    by=PERSON))
    assert store.mapping("l:paneth")["extra"] == {"markers_any": ["DEFA5"], "cl_id": "CL:0000510",
                                                  "cl_label": "paneth cell"}
    # Both are read where the seed's rows are read, and only with the store that holds them.
    assert "m:defa5" in {e["id"] for e in mapping.entries(store, "marker")}
    assert "m:defa5" not in {e["id"] for e in mapping.entries(None, "marker")}
    read = {e["id"]: e for e in mapping.entries(store, "lineage")}["l:paneth"]
    assert read["cl_id"] == "CL:0000510" and read["markers_any"] == ["DEFA5"] and read["parent"] == "l:epithelial"
    assert {e["id"]: e for e in mapping.entries(None, "lineage")}["l:paneth"]["parent"] == "l:intestinal_epithelial"
    # A person's correction of a seed lineage wins over the seed.
    store.transact("myeloid", lambda tx: mapping.add(tx, {"id": "l:myeloid", "kind": "lineage", "canonical": "Myeloid",
                                                          "aliases": ["myeloid cell"], "markers_any": ["CD11b"],
                                                          "parent": "l:immune", "cl_id": "CL:0000763",
                                                          "cl_label": "myeloid cell"}, by=PERSON))
    read = {e["id"]: e for e in mapping.entries(store, "lineage")}
    assert read["l:myeloid"]["cl_id"] == "CL:0000763"
    assert {e["id"]: e for e in mapping.entries(None, "lineage")}["l:myeloid"]["cl_id"] == "CL:0000766"
