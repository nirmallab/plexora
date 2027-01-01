"""What a study is, read by code: from the data where the data says it, from the objective where only that does, and
left empty where nothing does."""

from __future__ import annotations

import pytest

from plexora.intelligence.profile import _graph, infer
from plexora.intelligence.tests._cases import Rig

GRAPH = _graph.load()
pytestmark = pytest.mark.skipif(GRAPH is None, reason="the marker graph is not installed")


def samples_of(rig):
    """`{image: {column: value}}` from the rig's cells, as a host's sample table gives it."""
    import anndata as ad

    obs = ad.read_h5ad(rig.session.get(rig.dataset).source, backed="r").obs
    return {str(i): {"patient": str(r["patient"]), "response": str(r["response"])}
            for i, r in obs.drop_duplicates("imageid").set_index("imageid").iterrows()}


def test_the_rigs_cohort(tmp_path, example_adata):
    rig = Rig(tmp_path, example_adata)
    try:
        facts, samples = rig.facts(), samples_of(rig)
    finally:
        rig.close()
    found = infer.infer(facts, samples, "Which cell types differ between responders with melanoma and the others?")
    assert set(found) == set(infer.FIELDS)
    assert found["modality"]["value"] == "imaging" and found["modality"]["from"] == "data"
    assert (found["disease"]["value"], found["disease"]["from"]) == ("melanoma", "inferred")
    assert found["disease"]["why"] == 'the objective says "melanoma"'
    # Melanoma is in other tissues than skin: it is not said which this is.
    assert (found["tissue"]["value"], found["tissue"]["from"]) == (None, "inferred")
    design = found["design"]["value"]
    assert (design["unit"], design["units"], design["samples"]) == ("patient", 8, 16)
    assert design["groups"]["response"] == {"NR": 10, "R": 6}
    assert design["patients_per_group"]["response"] == {"NR": 5, "R": 3}
    panel = found["panel"]["value"]
    assert panel["markers"] == [str(m) for m in example_adata.var_names] and panel["missing"] == []


def imaging(n=6, **columns):
    images = [f"i{k}" for k in range(n)]
    rows = {i: {c: v[k] for c, v in columns.items()} for k, i in enumerate(images)}
    return {"modality": "imaging", "sample_column": "imageid", "sample_ids": images, "markers": ["CD3", "SOX10"]}, rows


def test_a_sample_column_wins_over_the_objective():
    facts, rows = imaging(diagnosis=["CRC"] * 4 + ["normal"] * 2, organ=["colon"] * 6)
    found = infer.infer(facts, rows, "Is this like melanoma of the skin?")
    assert (found["disease"]["value"], found["disease"]["from"]) == ("colorectal adenocarcinoma", "data")
    assert found["disease"]["why"] == "colorectal adenocarcinoma in 4 images (column diagnosis)"
    assert (found["tissue"]["value"], found["tissue"]["from"]) == ("intestine", "data")


def test_several_diseases_are_all_named_the_most_common_first_and_the_narrower_one_kept():
    facts, rows = imaging(cancer_type=["melanoma", "lung adenocarcinoma", "lung adenocarcinoma", "tumor", "tumor", "tumor"])
    assert infer.infer(facts, rows)["disease"]["value"] == ["lung adenocarcinoma", "melanoma"]


@pytest.mark.parametrize("text, said", [
    ("Do T cells sit near blood vessels?", []),                                  # not the blood
    ("Does fibrosis differ, and infection, in tumors?", []),                    # asked about, not what the tissue has
    ("Map tertiary lymphoid structures in lung adenocarcinoma", ["lung adenocarcinoma"]),
    ("Which niches are as stated in ES cells", []),
    ("Melanomas in lymph nodes", ["lymph node", "melanoma"]),
    ("Chronic lymphocytic leukemia", ["chronic lymphocytic leukaemia"]),         # the graph's spelling is British
])
def test_what_an_objective_names(text, said):
    assert sorted(c for c, _ in _graph.contexts_in(GRAPH, text, general=False)) == sorted(said)


def test_a_code_in_a_column_of_another_name_is_no_disease():
    facts, rows = imaging(arm=["ES", "OS", "ES", "OS", "ES", "OS"])
    assert infer.infer(facts, rows)["disease"]["value"] is None


def test_batches_ages_and_names_are_no_groups_and_no_patient_column_is_said():
    facts, rows = imaging(slide=["a", "b"] * 3, age=["40", "51", "62", "40", "51", "62"], arm=["x"] * 3 + ["y"] * 3,
                          label=list("abcdef"))
    field = infer.infer(facts, rows)["design"]
    assert field["value"]["batches"] == ["slide"] and list(field["value"]["groups"]) == ["arm"]
    assert (field["value"]["unit"], field["value"]["units"]) == ("imageid", 6)
    assert "no column names the patient" in field["why"]


def test_a_panel_is_read_by_name_and_technical_channels_are_no_gap():
    facts, rows = imaging()
    facts["markers"] = ["CD3_570", "DAPI", "AF488", "CD66", "Foo1"]
    panel = infer.infer(facts, rows)["panel"]["value"]
    assert (panel["covered"], panel["unclear"], panel["missing"], panel["n"]) == (["CD3_570"], ["CD66"], ["Foo1"], 5)


@pytest.mark.parametrize("symbols, species", [(str.upper, "human"), (str.capitalize, "mouse")])
def test_a_transcript_dataset(symbols, species):
    genes = [symbols(g) for g in ("CD3E", "PDCD1", "CD274", "FOXP3")] + [symbols(f"GENE{i}") for i in range(3000)]
    facts = {"modality": "spatialTranscriptomics", "resolution": "spot", "markers": genes, "sample_ids": ["a", "b"],
             "sample_column": "sample", "patients": {"a": "D1", "b": "D2"}, "patient_column": "donor"}
    found = infer.infer(facts, {}, "Where do T cells sit in the kidney?")
    assert found["modality"]["resolution"] == "spot"
    assert (found["species"]["value"], found["species"]["from"]) == (species, "data")
    assert (found["tissue"]["value"], found["tissue"]["from"]) == ("kidney", "inferred")
    panel = found["panel"]["value"]
    # Thousands of genes name no cell type: only the ones the graph reads are kept, and the rest are no gap.
    assert panel["n"] == 3004 and panel["covered"] == panel["markers"] == genes[:4] and panel["missing"] == []
    assert found["design"]["value"]["unit"] == "donor" and found["design"]["value"]["units"] == 2
    assert infer.lines(found)[2] == "Panel: 3,004 genes."


def test_empty_facts_and_no_graph_guess_nothing(monkeypatch):
    found = infer.infer({}, {})
    assert all(found[f]["value"] is None for f in ("modality", "tissue", "disease", "species"))
    assert {found[f]["from"] for f in ("modality", "tissue", "disease", "species")} == {"inferred"}
    monkeypatch.setattr(_graph, "load", lambda: None)
    facts, rows = imaging(diagnosis=["melanoma"] * 6)
    bare = infer.infer(facts, rows)
    assert bare["disease"]["value"] is None and "not installed" in bare["disease"]["why"]
    assert bare["panel"]["value"]["missing"] == []


def test_the_profile_in_three_lines_says_what_is_not_confirmed():
    facts, rows = imaging(patient=["p1", "p1", "p2", "p2", "p3", "p4"], arm=["x"] * 4 + ["y"] * 2)
    said = infer.lines(infer.infer(facts, rows, "Melanoma"))
    assert said == ["Data: multiplexed imaging, disease: melanoma (not confirmed), tissue not known, human (not confirmed).",
                    "Design: 6 images, counted by patient: 4. arm by patient: x 2, y 2.", "Panel: 2 markers."]
    assert infer.lines(None) == []
