"""The labels a Cell types field offers come from the step's own data. The page's `work` is the main data, so on a subset
(cell types named after Check quality) the fields of Hotspots, Distance gradients and others said "Nothing to choose
yet"."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import notebooks

JS = Path(__file__).parents[1] / "static" / "scimapCells.js"
WORK = {"exists": True, "path": "/tmp/subset.h5ad", "markers": ["CD3"], "image_column": "imageid",
        "columns": [{"name": "imageid", "kind": "category", "categories": ["a", "b"]},
                    {"name": "celltypes", "kind": "category", "categories": ["Tumor", "T cell"]}]}


@pytest.mark.parametrize("tool", ["hotspots", "gradients"])
def test_a_step_carries_the_labels_of_its_own_columns(tool):
    cell = {"id": "c1", "tool": tool, "params": {}, "run": None}
    out = notebooks._cell_view(cell, {"id": "n", "cells": [cell]}, WORK, {"celltypes": "labels"})
    assert out["column_values"]["celltypes"] == ["Tumor", "T cell"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_field_offers_them_when_the_main_data_lacks_the_column():
    source = JS.read_text()
    start = source.index("    function categoryItems(")
    body = source[start:source.index("\n    }\n", start) + 6]
    script = body + """
const field = { kind: "categories", of: "source" }, cell = { choices: { source: ["celltypes"] },
    choice_defaults: { source: "celltypes" }, column_values: { celltypes: ["Tumor", "T cell"] } };
const main = { work: { columns: [{ name: "leiden", categories: ["0"] }] } };
const old = { choices: { source: ["leiden"] }, choice_defaults: { source: "leiden" } };
console.log(JSON.stringify([categoryItems(field, cell, main, {}), categoryItems(field, old, main, {})]));
"""
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == [["Tumor", "T cell"], ["0"]]
