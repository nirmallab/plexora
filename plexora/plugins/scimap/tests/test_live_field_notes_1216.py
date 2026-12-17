"""Owner 2026-12-16: a Radius field's µm and its note follow the value as it is typed, not the value the form was
drawn with. The page words the note from the server's `field_basis`, the same words as `tools.field_notes`."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import tools

CELLS = Path(__file__).resolve().parents[1] / "static" / "scimapCells.js"


def _work(**extra):
    return {"exists": True, "coordinates": "px", "spacing": {"median": 14.0}, **extra}


def test_the_number_field_rewrites_its_unit_as_it_is_typed():
    source = CELLS.read_text(encoding="utf-8")
    number = source[source.index('case "number":'):source.index('case "label":')]
    live = number[number.index('addEventListener("input"'):number.index('addEventListener("change"')]
    assert "unit.textContent = unitText(field, ctx, Number(input.value))" in live
    row = source[source.index("function fieldRow("):source.index("function form(")]
    assert "fieldNote(f.name, Number(input.value), cell.field_basis)" in row and "help.replaceWith(next)" in row


def test_the_radius_note_leads_with_the_value_and_carries_its_basis():
    notes = tools.field_notes("interaction", {"radius": 50}, _work())
    assert notes["radius"].startswith("50 px reaches about 10 cells around each; cells are 14 px apart here")
    assert tools.field_basis(_work()) == {"median": 14.0, "unit": "px"}
    assert tools.field_basis({"exists": True}) is None


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
@pytest.mark.parametrize("tool, params", [("interaction", {"radius": 50, "knn": 10}),
                                          ("interaction", {"radius": 7, "knn": 3}),
                                          ("neighborhoods", {"radius": 120, "knn": 25})])
def test_the_page_words_the_note_as_the_server_does(tool, params):
    work = _work(spacing={"median": 13.6})
    want = tools.field_notes(tool, params, work)
    basis = tools.field_basis(work)
    script = """
const fs = require("fs");
global.window = { ScimapDom: { h: () => ({}), icon: () => null, button: () => ({}) } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const [params, basis] = JSON.parse(process.argv[2]);
const out = {};
for (const [k, v] of Object.entries(params)) { const t = window.ScimapCells.fieldNote(k, v, basis); if (t) out[k] = t; }
process.stdout.write(JSON.stringify(out));
"""
    done = subprocess.run([shutil.which("node"), "-e", script, str(CELLS), json.dumps([params, basis])],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    assert {k: got[k] for k in want} == want
