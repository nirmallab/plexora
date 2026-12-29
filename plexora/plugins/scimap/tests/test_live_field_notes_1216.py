"""Owner 2026-12-16: a Radius field's µm and its note follow the value as it is typed, not the value the form was
drawn with. The page words the note from the server's `field_basis`, the same words as `tools.field_notes`."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import facts, tools

CELLS = Path(__file__).resolve().parents[1] / "static" / "scimapCells.js"


def _work(**extra):
    return {"exists": True, "coordinates": "px", "spacing": {"median": 14.0}, **extra}


def test_the_note_follows_the_value_as_it_is_typed():
    source = CELLS.read_text(encoding="utf-8")
    row = source[source.index("function fieldRow("):source.index("function form(")]
    assert "fieldNote(f.name, Number(input.value), cell.field_basis)" in row and "help.replaceWith(next)" in row
    # Drawn again before the server answered (More settings opened), the note is the typed value's, not the one before.
    assert "fieldNote(f.name, Number(per ? inUm(typed, per) : typed), cell.field_basis)) || note" in row


def test_the_radius_note_leads_with_the_value_and_carries_its_basis():
    notes = tools.field_notes("interaction", {"radius": 50}, _work())
    assert notes["radius"].startswith("50 px reaches about 20 cells around each; cells are 14 px apart here")
    assert tools.field_basis(_work()) == {"median": 14.0, "unit": "px"}
    assert tools.field_basis({"exists": True}) is None


def test_the_notes_count_what_the_step_counts_among_cells_that_take_up_room():
    """Scattered points were assumed, and 92 px read "about 19 cells" where the step counted 35."""
    import re

    import numpy as np
    from scipy.spatial import cKDTree

    rng = np.random.default_rng(0)
    xy = np.stack(np.meshgrid(np.arange(80), np.arange(80)), -1).reshape(-1, 2) * 10.0 + rng.uniform(-4, 4, (6400, 2))
    tree, median = cKDTree(xy), facts.spacing(xy)["median"]
    inner = xy[((xy > 60) & (xy < 730)).all(axis=1)]
    for radius in (20, 50):
        counted = (tree.query_ball_point(inner, radius, return_length=True) - 1).mean()
        note = tools.field_notes("interaction", {"radius": radius}, _work(spacing={"median": median}))["radius"]
        assert 0.7 < int(re.search(r"about (\d+) cells", note)[1]) / counted < 1.4
    reach = np.median(tree.query(inner, k=21)[0][:, -1])
    note = tools.field_notes("interaction", {"knn": 20}, _work(spacing={"median": median}))["knn"]
    assert 0.8 < int(re.search(r"about (\d+) px", note)[1]) / reach < 1.25


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
@pytest.mark.parametrize("per", [None, 0.325, 1.0])
@pytest.mark.parametrize("tool, params", [("interaction", {"radius": 50, "knn": 10}),
                                          ("interaction", {"radius": 7, "knn": 3}),
                                          ("neighborhoods", {"radius": 120, "knn": 25})])
def test_the_page_words_the_note_as_the_server_does(tool, params, per):
    work = _work(spacing={"median": 13.6}, **({"microns_per_unit": per} if per else {}))
    want = tools.field_notes(tool, params, work)
    basis = tools.field_basis(work)
    if per:  # the field shows, and hands over, the length in µm
        assert "µm" in want["radius"] and "px" not in want["radius"] + want["knn"]
        params = {**params, "radius": round(params["radius"] * per, 2)}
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
