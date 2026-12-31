"""What is not known about a study, and what to do about each: look it up, ask the person, or say so."""

from __future__ import annotations

import pytest

from plexora.intelligence.profile import _graph, coverage, infer

GRAPH = _graph.load()
pytestmark = pytest.mark.skipif(GRAPH is None, reason="the marker graph is not installed")


def profile(markers=("CD3", "CD8"), **fields):
    made = infer.infer({"modality": "imaging", "sample_ids": ["a"], "markers": list(markers)}, {})
    return {**made, **{name: infer.field(value, by) for name, (value, by) in fields.items()}}


def told(gaps):
    return [(g["kind"], g["then"], g["about"]) for g in gaps]


def test_nothing_missing_is_no_gap():
    assert coverage.gaps(profile(tissue=("skin", "data")), GRAPH, "Do T cells gather?") == []


def test_a_marker_the_graph_lacks_is_looked_up_and_an_unclear_name_is_asked():
    gaps = coverage.gaps(profile(["CD3", "Foo1", "CD66"], tissue=("skin", "data")), GRAPH)
    assert told(gaps) == [("marker", "task", ["CD66"]), ("marker", "lookup", ["Foo1"])]
    assert "Foo1" in gaps[1]["what"]


def test_a_tissue_nobody_named_is_asked_and_one_the_graph_lacks_is_said():
    assert told(coverage.gaps(profile(), GRAPH)) == [("tissue", "task", [])]
    assert told(coverage.gaps(profile(tissue=("spongy moon rock", "person")), GRAPH)) == \
        [("tissue", "say", ["spongy moon rock"])]
    # "No disease" is an answer, so it is not asked again.
    assert coverage.gaps(profile(disease=(None, "person")), GRAPH) == []


def test_a_state_the_panel_cannot_read_is_said_with_what_it_would_take():
    said = "Are exhausted CD8 T cells near the tumor?"
    gap, = coverage.gaps(profile(tissue=("skin", "data")), GRAPH, said)
    assert (gap["kind"], gap["then"], gap["about"]) == ("state", "say", ["exhausted"])
    assert "PD-1" in gap["what"]
    assert coverage.gaps(profile(["CD3", "CD8", "PD1", "LAG3"], tissue=("skin", "data")), GRAPH, said) == []


def test_genes_are_read_for_a_state_too():
    made = infer.infer({"modality": "scRNASeq", "sample_ids": ["a"], "markers": ["CD8A", "PDCD1", "LAG3"]}, {})
    made["tissue"] = infer.field("skin", "data")
    assert coverage.gaps(made, GRAPH, "exhausted cells") == []


def test_without_the_graph_it_says_nothing_was_checked(monkeypatch):
    monkeypatch.setattr(_graph, "load", lambda: None)
    assert told(coverage.gaps(profile())) == [("graph", "say", [])]
