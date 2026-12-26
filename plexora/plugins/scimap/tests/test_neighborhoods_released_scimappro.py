"""Neighborhood detection on a SCIMAP Pro whose sp.domainEnrichment counts images only (0.1.47 and before): the step
runs as it did, and the settings the release cannot follow are not offered (2026-12-26)."""

from types import SimpleNamespace

import pytest

from plexora.plugins.scimap.server import install, tools, views

NEWER = {("sp.domainEnrichment", "replicateBy"), ("pl.domainEnrichment", "groupBy")}


@pytest.fixture(params=[True, False], ids=["newer", "released"])
def newer(request, monkeypatch):
    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "has_param", lambda key, name: request.param or (key, name) not in NEWER)
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels", "patient": "samples"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {"a": {"patient": "P1"}, "b": {"patient": "P1"},
                                                                 "c": {"patient": "P2"}})
    return request.param


def _work():
    return {"exists": True, "path": "none.h5ad", "images": ["a", "b", "c"], "image_column": "imageid", "uns": [],
            "columns": [{"name": "ct", "n": 2, "kind": "category", "categories": ["T", "B"]},
                        {"name": "patient", "n": 2, "kind": "category", "categories": ["P1", "P2"]}]}


def _fields():
    rows = {t["id"]: t for c in tools.describe() for t in c["tools"]}
    return {f["name"] for f in rows["neighborhoods"]["fields"]}


def test_patients_are_counted_only_where_scimappro_counts_them(newer):
    eff = tools.effective("neighborhoods", {"source": "ct", "label": "nbh", "replicate": "patient"}, _work(),
                          {"cells": []}, "c1")
    step = next(s for s in eff["after"] if s["key"] == "sp.domainEnrichment")
    assert step["kwargs"]["imageId"] == "imageid"  # each image counted once either way
    assert (step["kwargs"].get("replicateBy") == "patient") is newer
    assert (eff["inputs"].get("replicate") == "patient") is newer  # never says patients when images were counted


def test_count_each_is_on_the_form_only_where_it_does_something(newer):
    assert ("replicate" in _fields()) is newer
    assert {"source", "graph", "radius", "n", "seed", "label"} <= _fields()


def test_by_image_is_offered_only_where_it_can_be_drawn(newer):
    assert bool(views._by_image_niches(SimpleNamespace(enriched=True, many=True))) is newer
