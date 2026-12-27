"""Dots over an image are sized from the spacing of the cells over the area they cover, and never grow past that
spacing: two tissue pieces far apart on a wide slide made every dot several cells wide, and zoomed out the
5-pixel floor merged them into grey blobs that hid the arrows (owner, 2026-12-14)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_SIZE = r"""
global.window = {};
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const P = window.ScimapScatterGL.ScatterGL.prototype;
const gl = new Proxy({}, { get: () => () => null });
// Two square pieces of 100 x 100 cells, 10 units apart, at the two ends of a 51,000 x 8,000 slide.
const xy = new Float32Array(2 * 20000);
let k = 0;
for (const x0 of [500, 49500]) for (let i = 0; i < 100; i += 1) for (let j = 0; j < 100; j += 1) {
    xy[k++] = x0 + i * 10; xy[k++] = 3000 + j * 10;
}
const plot = { gl, vao: null, buffers: {}, loc: {}, style: { scale: 1, base: 3, floor: 5, fill: 0.7 },
               view: { zoom: 1 }, upp: 64, unitsPerPixel() { return this.upp; }, fit() {}, redraw() {} };
P.setPoints.call(plot, xy, [0, 51000, 0, 8000], true);
const at = (upp, zoom) => { plot.upp = upp; plot.view.zoom = zoom; return P.pointSize.call(plot, 1); };
process.stdout.write(JSON.stringify({ covered: plot.occupied / (51000 * 8000), whole: at(64, 1), close: at(0.5, 1) }));
"""


def test_dots_over_an_image_follow_the_spacing_of_the_tissue_not_the_slide():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _SIZE, str(STATIC / "scimapScatterGL.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    # The two pieces cover about 2 x (1000 x 1000) of 51,000 x 8,000: a few hundredths, not the whole box.
    assert got["covered"] < 0.02
    # The whole slide on screen: the cells are 0.16 px apart, so a dot is one pixel, not the 5 px floor.
    assert got["whole"] == pytest.approx(1.0)
    # Zoomed in to 20 px between cells: the dot fills about 0.7 of that spacing (the grid reads the area a little
    # large), as before.
    assert got["close"] == pytest.approx(14.0, rel=0.15)


_ONE = r"""
global.window = {};
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const P = window.ScimapScatterGL.ScatterGL.prototype;
const gl = new Proxy({}, { get: () => () => null });
// One image of 40: 5,000 of 200,000 cells have a position, scattered 14 units apart over 1000 x 1000.
const xy = new Float32Array(2 * 200000).fill(NaN);
let seed = 1;
const rand = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
for (let i = 0; i < 5000; i += 1) { xy[2 * i] = rand() * 1000; xy[2 * i + 1] = rand() * 1000; }
const plot = { gl, vao: null, buffers: {}, loc: {}, style: { scale: 1, base: 3 },
               view: { zoom: 1 }, unitsPerPixel() { return 1; }, fit() {}, redraw() {} };
P.setPoints.call(plot, xy, [0, 1000, 0, 1000], true);
const alone = { ...plot };
P.setPoints.call(alone, xy.slice(0, 10000), [0, 1000, 0, 1000], true);
process.stdout.write(JSON.stringify({ n: plot.n, placed: plot.placed, covered: plot.occupied / 1e6,
    size: P.pointSize.call(plot, 1), alone: P.pointSize.call(alone, 1) }));
"""


def test_one_image_of_many_draws_its_dots_for_its_own_cells():
    """The other images' cells are in the array without a position: sized for all of them, one image's dots were
    half their size, and the empty squares between its cells read as no tissue."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _ONE, str(STATIC / "scimapScatterGL.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    assert (got["n"], got["placed"]) == (200000, 5000)
    assert got["size"] == pytest.approx(got["alone"])
    assert got["covered"] > 0.9


_LIFT = r"""
global.window = {};
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const P = window.ScimapScatterGL.ScatterGL.prototype;
const at = (size) => P.liftNow.call({ style: { lift: 2 }, pointSize: () => size * 2 }, 2);
process.stdout.write(JSON.stringify([at(1), at(4), at(6.5), at(9), at(18)]));
"""


def test_a_pairs_dots_are_larger_only_while_dots_are_small():
    """The cells a pair is about are drawn larger, so a rare type is found on the whole image; close up a dot is
    the size of its cell again."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _LIFT, str(STATIC / "scimapScatterGL.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == [2, 2, 1.5, 1, 1]
