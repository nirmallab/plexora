"""What filming "Load your data into the notebook" found (2026-12-23), fixed.

- Review's Column mapping listed a "Cell type" that the Columns step has no role for, so it could not
  be changed there. The owner's call: no Cell type role anywhere; a cell-type column stays metadata.
- An AnnData's Review said X and Y were "Not chosen" (in red) where Columns says, rightly, that empty
  positions are read from the file; and it listed a Cell ID, which an AnnData does not ask.
- /Users/Shared paths were shown as "~/..." (as if a home folder).
- Tissue pieces said "1 image become 2 samples" and "1 image stay 1 sample".
- An AnnData used in place has a working file before it is prepared, so: the setup's subtitle said
  "Change how the data is read, then prepare it again" on its first visit, the Prepare step showed
  Data settings before it ran, and Review's footer said "your files are not changed" beside an
  Output saying results are written into the file.
- The start page said nothing of a SpatialData store's size: its table's cells and columns.
- Sample details: a column named and then a cell clicked lost that click's focus (the rename redrew the
  sheet under it), so what was typed next went nowhere.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"
SETUP = (STATIC / "scimapSetup.js").read_text(encoding="utf-8")


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


# -- 1. Review maps what Columns asks: no Cell type --------------------------------------------------------

def test_review_lists_no_cell_type_and_counts_a_cell_type_column_as_metadata():
    assert 'const MAPPED = ["cell_id", "x", "y", "image_id"];' in SETUP
    words = SETUP[SETUP.index("const ROLE_WORDS"):SETUP.index("\n", SETUP.index("const ROLE_WORDS"))]
    assert "celltype" not in words and "Cell type" not in words
    review = SETUP[SETUP.index('line("table", "Column mapping"') - 2500:SETUP.index('line("table", "Column mapping"')]
    assert "const roles = MAPPED;" in review
    assert '"celltype"' not in review
    # The Columns step has no Cell type role either.
    columns = (STATIC / "scimapColumns.js").read_text(encoding="utf-8")
    roles = columns[columns.index("const ROLES"):columns.index("];", columns.index("const ROLES"))]
    assert "celltype" not in roles


# -- 2. An AnnData's mapping on Review: positions from the file, no Cell ID ---------------------------------

def test_an_anndatas_review_mapping_reads_positions_from_the_file():
    review = SETUP[SETUP.index("const shown = ANNDATA.includes(first.type)"):SETUP.index('line("table", "Column mapping"')]
    assert '["x", "y"].concat((first.subset || {}).column ? [] : ["image_id"])' in review
    assert '(xy && !ownXY ? ".is-missing" : "")' in review
    assert '!ownXY ? "Not chosen" : first.no_positions ? "None" : "From the file"' in review


# -- 3. /Users/Shared is said as it is ---------------------------------------------------------------------

_TILDE = r"""
global.window = {};
global.document = { createElement: () => ({}) };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const t = window.ScimapDom.tildePath;
process.stdout.write(JSON.stringify([t("/Users/Shared/Data/CRC"), t("/Users/Shared"), t("/Users/ann/Data"),
  t("/Users/SharedStuff/x"), t("/home/ann/x"), t("/Users/ann/x", "/Users/ann")]));
"""


def test_users_shared_is_not_shortened_to_a_home():
    got = _node(_TILDE, STATIC / "scimapApi.js")
    assert got == ["/Users/Shared/Data/CRC", "/Users/Shared", "~/Data", "~/x", "~/x", "~/x"]


# -- 4. One image becomes, stays ---------------------------------------------------------------------------

def test_tissue_pieces_says_becomes_and_stays_for_one_image():
    src = (STATIC / "scimapPieces.js").read_text(encoding="utf-8")
    assert '(all.length === 1 ? " becomes " : " become ")' in src
    assert '(all.length === 1 ? " stays " : " stay ")' in src


# -- 5. In place, before it is prepared ---------------------------------------------------------------------

def test_an_unprepared_in_place_anndata_is_not_treated_as_prepared():
    top = SETUP[SETUP.index("paintTop() {"):SETUP.index("Close setup")]
    assert "const again = this.prepared();" in top and "w.exists ?" not in top
    # Review repaints its footer once the plan says the file is written in place.
    assert 'else if (this.plan.mode === "in_place") this.paintFoot();' in SETUP
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert 'cell.tool === "prepare" && ctx.work.exists && cell.run && cell.state !== "running"' in cells


# -- 6. Sample details: naming a column, then clicking a cell, keeps that cell -------------------------------

_SHEET = r"""
// The sheet's column name commits on "change" (its blur); the click that blurred it has already focused a cell.
const src = require("fs").readFileSync(process.argv[1], "utf8");
const at = src.indexOf('name.addEventListener("change"');
process.stdout.write(JSON.stringify(src.slice(at, src.indexOf("\n", at))));
"""


def test_renaming_a_column_by_clicking_a_cell_waits_for_that_cells_focus():
    line = _node(_SHEET, STATIC / "scimapPrepare.js")
    # Deferred: paint() then finds the clicked cell focused and puts the focus back on its redrawn twin.
    assert "setTimeout(() => renameColumn(i, value), 0)" in line
    assert "const value = name.value" in line
    src = (STATIC / "scimapPrepare.js").read_text(encoding="utf-8")
    paint = src[src.index("function paint() {"):src.index("const match = h(")]
    assert "const at = where();" in paint and "focusAt(at.r, at.c)" in paint


# -- 7. A SpatialData store's table is counted ---------------------------------------------------------------

def test_the_start_page_counts_a_spatialdata_stores_table(tmp_path):
    sd = pytest.importorskip("spatialdata")
    ad = pytest.importorskip("anndata")
    import pandas as pd

    from plexora.plugins.scimap.server import table_inspect

    obs = pd.DataFrame({"region": pd.Categorical(["cells"] * 6), "cell_id": np.arange(6)},
                       index=[f"c{i}" for i in range(6)])
    table = ad.AnnData(np.ones((6, 4), dtype="float32"), obs=obs)
    table = sd.models.TableModel.parse(table, region="cells", region_key="region", instance_key="cell_id")
    store = tmp_path / "run.zarr"
    sd.SpatialData(tables={"table": table}).write(store)
    entry: dict = {}
    table_inspect._zarr(store, entry)
    assert entry["cells"] == 6 and entry["columns"] == 4
