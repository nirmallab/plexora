"""Settings > General, "Show only cells that are in the table" (owner, 2026-12-11).

A mask cell no row of the project's cell table describes (left out by QC, or on
another piece of an image split into separate samples) cannot be gated, clicked
or counted, so with the setting on (the default) the cell layer does not draw
it: `tableMask`, one byte per id, stands in for a filter when there is none. A
filter or a gate of the layer's own already holds only the table's cells.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LABEL_TILE = REPO_ROOT / "plexora" / "client" / "src" / "js" / "views" / "labelTile.js"

_PROBE = """
const fs = require("fs");
const vm = require("vm");
const ctx = { globalThis: {}, console };
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const T = ctx.PlexoraLabelTile;
const table = new Uint8Array([0, 1, 0, 1]);           // cells 1 and 3 have rows; 2 does not
const out = {
  plain: [1, 2, 3].map((id) => T.cellColour({}, id) !== null),
  table: [1, 2, 3].map((id) => T.cellColour({ tableMask: table }, id) !== null),
  filtered: [1, 2, 3].map((id) => T.cellColour({ tableMask: table, filterIds: new Set([2, 3]) }, id) !== null),
  gated: [1, 2, 3].map((id) => T.cellColour({ tableMask: table, gateMask: new Uint8Array([0, 0, 1, 1]) }, id) !== null),
};
process.stdout.write(JSON.stringify(out));
"""


def test_only_the_tables_cells_are_drawn_when_nothing_filters():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _PROBE, str(LABEL_TILE)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    assert got["plain"] == [True, True, True]          # no table mask: every cell, as before
    assert got["table"] == [True, False, True]         # cell 2 has no row: not drawn
    assert got["filtered"] == [False, True, True]      # a filter of the layer's own decides
    assert got["gated"] == [False, True, True]         # and so does a gate


def test_the_setting_is_on_by_default_and_kept_for_the_user(tmp_path, monkeypatch):
    from plexora.server.routes.volume_routes import normalize_viewer_prefs

    assert normalize_viewer_prefs({})["cells"] == {"table_only": True}
    assert normalize_viewer_prefs({"cells": {"table_only": False}})["cells"] == {"table_only": False}
    assert normalize_viewer_prefs({"cells": {"table_only": "no"}})["cells"] == {"table_only": True}
