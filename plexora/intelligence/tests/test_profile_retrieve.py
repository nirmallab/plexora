"""One move gets one section of one skill and the facts that bear on it, each within its budget."""

from __future__ import annotations

import pytest

from plexora.intelligence import _scimappro
from plexora.intelligence.profile import _graph, _say, infer, retrieve

pytest.importorskip("scimappro")
GRAPH = _graph.load()
pytestmark = pytest.mark.skipif(GRAPH is None, reason="the marker graph is not installed")


@pytest.fixture(scope="module")
def skills():
    """The shipped skills, read through the package and not through a name the seam may not have yet."""
    import importlib

    held = importlib.import_module("scimappro.catalog").skills
    return {s["name"]: {"text": held.packaged(s["name"]), "functions": s.get("functions") or []}
            for s in held.manifest()["skills"]}


def profile(kind="imaging", *, units=8, per=(4, 4), **more):
    made = infer.infer({"modality": kind, "sample_ids": ["a"], "markers": ["CD3", "SOX10", "CD163"], **more}, {})
    made["tissue"], made["disease"] = infer.field("skin", "data"), infer.field("melanoma", "data")
    made["design"] = infer.field({"unit": "patient", "units": units, "samples": units, "groups": {}, "batches": [],
                                  "patients_per_group": {"arm": dict(zip("xy", per))}}, "data")
    return made


def test_a_skill_is_split_at_its_headings_and_not_inside_code(skills):
    sections = retrieve.skill_sections(skills["spatial-analysis"]["text"])
    assert list(sections)[:2] == ["When to use this skill", "When not to use this skill"]
    assert "sp.spatialDistance" in sections["Decision logic"] and "## " not in sections["Decision logic"]
    assert retrieve.skill_sections("---\nname: x\n---\n# T\nin\n## A\none\n```\n## not one\n```\n## B\ntwo") == \
        {"A": "one\n```\n## not one\n```", "B": "two"}
    assert retrieve.skill_sections("") == {}


def test_a_move_gets_the_parts_about_its_function_and_never_the_file(skills):
    found = retrieve.for_move(profile(), "sp.spatialDistance", skills=skills, markers=GRAPH)["skill"]
    assert (found["name"], found["section"]) == ("spatial-analysis", "Decision logic")
    assert "How far is A from B?" in found["text"] and "sp.spatialDomains" not in found["text"]
    assert found["text"].startswith("| The question |")                    # a row comes with the table's head
    assert len(found["text"]) <= retrieve.SKILL_CHARS


def test_the_kind_of_move_picks_the_section(skills):
    of = lambda **move: retrieve.for_move(profile(), move, skills=skills, markers=GRAPH)["skill"]  # noqa: E731
    assert of(function="tl.compareGroups")["name"] == "differential-analysis"
    assert of(function="tl.compareGroups", kind="null")["section"] == "When nothing is significant"
    assert of(function="tl.compareGroups", kind="interpret")["section"] == "Interpretation boundaries"
    assert of(text="how far are T cells from the tumor border")["name"] == "spatial-analysis"
    assert of(text="") is None and of(function="xx.nothing") is None


def test_too_few_patients_to_compare_reads_the_skill_for_that(skills):
    few = profile(units=3, per=(1, 2))
    assert retrieve.for_move(few, "tl.compareGroups", skills=skills, markers=GRAPH)["skill"]["name"] == retrieve.SMALL
    assert retrieve.for_move(few, "tl.cluster", skills=skills, markers=GRAPH)["skill"]["name"] == \
        "single-cell-exploration"


def test_what_is_written_for_the_other_kind_of_data_is_left_out():
    text = "## Decision logic\n\nScale before you cluster cells here.\n\nGate each stain, then cluster cells.\n\n" \
           "Normalize gene counts, then cluster cells.\n"
    of = lambda kind: retrieve.for_move(profile(kind), {"text": "cluster the cells"}, skills={"s": text},  # noqa: E731
                                        markers=GRAPH)["skill"]["text"]
    assert "stain" in of("imaging") and "gene" not in of("imaging")
    assert "gene" in of("scRNASeq") and "stain" not in of("scRNASeq")


def test_marker_facts_are_for_this_tissue_and_every_marker_comes_before_a_second_fact():
    move = {"function": "sp.spatialDistance", "markers": ["SOX10", "CD163"]}
    sox10, cd163 = retrieve.for_move(profile(), move, markers=GRAPH)["markers"]
    assert (sox10["marker"], sox10["id"], cd163["marker"]) == ("SOX10", "m:sox10", "CD163")
    assert any(f.startswith("In melanoma:") for f in sox10["facts"]) and sox10["source"].startswith("PMID:")
    kidney = {**profile(), "tissue": infer.field("kidney", "data"), "disease": infer.field(None, "person")}
    assert not any("melanoma:" in f for m in retrieve.for_move(kidney, move, markers=GRAPH)["markers"] for f in m["facts"])
    tight = retrieve.for_move(profile(), move, markers=GRAPH, marker_chars=360)["markers"]
    assert [len(m["facts"]) for m in tight] == [1, 1]


def test_the_panel_is_described_only_to_a_move_that_names_cells():
    of = lambda move: [m["marker"] for m in retrieve.for_move(profile(), move, markers=GRAPH)["markers"]]  # noqa: E731
    assert of("sc.phenotype") == ["CD3", "SOX10", "CD163"]
    assert of("tl.compareGroups") == []
    assert of({"function": "tl.compareGroups", "text": "Is CD163 higher in responders?"}) == ["CD163"]


@pytest.mark.parametrize("kind, resolution, function, there, absent", [
    ("imaging", None, "sp.spatialDistance", {"spillover", "section_plane", "tissue_edge"}, {"dropout", "mixed_spot"}),
    ("imaging", None, "tl.compareGroups", {"staining"}, {"section_plane", "dropout"}),
    ("spatialTranscriptomics", "spot", "tl.cluster", {"mixed_spot", "dropout"}, {"spillover", "misplaced_transcripts"}),
    ("spatialTranscriptomics", None, "sp.spatialDistance", {"misplaced_transcripts"}, {"mixed_spot", "spillover"}),
    ("scRNASeq", None, "sp.spatialDistance", {"no_positions"}, {"section_plane"})])
def test_the_limits_of_each_kind_of_data(kind, resolution, function, there, absent):
    limits = retrieve.for_move(profile(kind, resolution=resolution), function, markers=GRAPH)["limits"]
    assert there <= {l["id"] for l in limits} and not absent & {l["id"] for l in limits}
    assert {l["kind"] for l in limits} == {"technical limit"}


def test_each_limit_is_one_sentence():
    assert all(len(_say.sentences(text)) == 1 and text.endswith(".") for *_, text in retrieve.LIMITS)


def test_only_sources_that_were_read_and_bear_on_the_move():
    sources = [{"id": "src_a", "title": "CD163 macrophages in melanoma", "year": 2020, "snippet": "They sit deep.",
                "read": True},
               {"id": "src_b", "title": "CD163 and melanoma, found and not opened", "read": False},
               {"id": "src_c", "title": "Bird song", "read": True}]
    move = {"function": "sp.spatialDistance", "markers": ["CD163"]}
    assert retrieve.for_move(profile(), move, markers=GRAPH, sources=sources)["sources"] == [
        {"id": "src_a", "title": "CD163 macrophages in melanoma", "year": 2020, "text": "They sit deep."}]


def lesson(name, applies=None, **props):
    return {"id": name, "text": f"Lesson {name}", "state": "kept", "props": {"applies": applies, **props}}


def test_at_most_three_lessons_and_only_from_data_like_this():
    lessons = [lesson("kidney", "kidney samples"), lesson("rna", "gene counts"), lesson("skin", "melanoma"),
               lesson("other", function="tl.cluster"), lesson("any"), lesson("stain", "stained slides"),
               lesson("wide", "any tumor"), lesson("last")]
    found = retrieve.for_move(profile(), "sp.spatialDistance", markers=GRAPH, lessons=lessons)["lessons"]
    assert [one["id"] for one in found] == ["skin", "any", "stain"]


def test_every_part_keeps_to_its_budget(skills):
    sources = [{"id": f"src_{i}", "title": "melanoma " * 8, "snippet": "Melanoma is here. " * 30} for i in range(20)]
    lessons = [lesson(f"l{i}", "melanoma " * 10) for i in range(5)]
    found = retrieve.for_move(profile(), {"function": "sc.phenotype", "text": "melanoma"}, skills=skills, markers=GRAPH,
                              sources=sources, lessons=lessons, skill_chars=500, marker_chars=300, limit_chars=150,
                              source_chars=400, lesson_chars=120)
    assert len(found["skill"]["text"]) <= 500
    assert sum(len(f) for m in found["markers"] for f in m["facts"]) <= 300
    assert sum(len(one["text"]) for one in found["limits"]) <= 150
    assert 0 < sum(len(s["title"]) + len(s["text"]) for s in found["sources"]) <= 400
    assert sum(len(one["text"]) + len(one["applies"]) for one in found["lessons"]) <= 120
    assert all(f.endswith(".") for m in found["markers"] for f in m["facts"])


def test_the_skills_are_read_through_the_seam_once_it_names_them(monkeypatch):
    monkeypatch.setitem(_scimappro._WHERE, "_skills", ("scimappro.catalog", "skills"))
    held = retrieve.load_skills()
    assert "sp.spatialDistance" in held["spatial-analysis"]["functions"]
    monkeypatch.setitem(_scimappro._WHERE, "_skills", ("scimappro.no_such_module", None))
    assert retrieve.load_skills() == {}


def test_text_is_cut_between_sentences():
    text = "One is here, e.g. CD8. Two is longer. Three."
    assert _say.sentences(text) == ["One is here, e.g. CD8.", "Two is longer.", "Three."]
    assert _say.whole(text, 40) == "One is here, e.g. CD8. Two is longer."
    assert _say.whole(text, 5) == ""
