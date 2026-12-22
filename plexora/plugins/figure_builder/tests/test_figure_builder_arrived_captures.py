"""Captures sent to a figure from the viewer can be seen when the canvas opens.

"Figure Canvas" in the viewer's dock writes the ticked captures into the figure
as its own images and opens the canvas, which puts them in Assets > Captures
(`FigureWorkspace.adoptCaptures`: "into the tray, where they can be seen").
The grid listed the figure's own images under "Previously used" only, so a
user who sent four captures to a new figure met an empty page and an empty
Assets list. Off the page, the figure's own images are waiting to be placed:
they show in the default list; "Previously used" also shows those on the page.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

GRID = Path(__file__).resolve().parents[1] / "static" / "figureCaptureBinGrid.js"

SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync(process.argv[1], "utf8") + "\n;this.G = FigureCaptureBinGrid;", ctx);
const G = ctx.G.prototype;
const extras = [{ id: "off1", placed: false }, { id: "off2", placed: false }, { id: "on", placed: true }];
const out = {};
for (const used of [false, true]) {
  const grid = { byPlacement: false, showUsed: used, extras, extrasTotal: 2 };
  out[used ? "used" : "default"] = {
    shown: G.shownExtras.call(grid).map((item) => item.id),
    total: G.shownTotal.call(grid),
  };
}
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def lists():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", SCRIPT, str(GRID)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_figures_own_images_off_the_page_show_in_the_default_list(lists):
    assert lists["default"] == {"shown": ["off1", "off2"], "total": 2}


def test_previously_used_still_shows_them_with_those_on_the_page(lists):
    assert lists["used"]["shown"] == ["off1", "off2", "on"]
