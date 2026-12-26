"""Spatial distance on a SCIMAP Pro that keeps no per-image distance against chance (0.1.47 and before): the step runs
without the test across images. It asked for a table that was not there, and the whole step failed (2026-12-26)."""

import pytest

from plexora.plugins.scimap.server import install, tools


@pytest.mark.parametrize("held", [True, False])
def test_the_test_across_images_is_asked_for_only_where_its_table_is_kept(monkeypatch, held):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels"})
    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "distance_against_chance_per_image", lambda: held)
    work = {"exists": True, "path": "none.h5ad", "images": ["a", "b", "c"], "image_column": "imageid", "uns": [],
            "columns": [{"name": "ct", "n": 2, "kind": "category", "categories": ["T", "B"]}]}
    eff = tools.effective("distance", {"source": "ct", "shuffles": 20}, work, {"cells": []}, "c1")
    assert eff["kwargs"]["nPerms"] == 20
    assert bool(eff.get("after")) is held and bool(eff.get("across")) is held
