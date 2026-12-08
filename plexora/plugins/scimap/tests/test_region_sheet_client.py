"""The Regions sheet's page side: the polygon maths run in Node, and the wiring.

`scimapRegionGeom.js` decides what the sheet shows before anything is saved -- how many cells a drawn region
holds, whether a click is inside a region, which image a dropped file is of -- so it must answer as the server
does: a cell is in a region when its centre is (shapely's contains, holes left out), and a file is matched to
an image by `regionfiles.match_image`'s rule."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from plexora.plugins import scimap
from plexora.plugins.scimap.server import regionfiles

STATIC = Path(__file__).resolve().parents[1] / "static"


def node(script: str):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    source = (STATIC / "scimapRegionGeom.js").read_text(encoding="utf-8")
    program = "const window = {};\n" + source + "\nconst G = window.ScimapRegionGeom;\n" + script
    done = subprocess.run(["node", "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_counts_follow_the_centre_rule_with_holes_as_shapely_does():
    shapely = pytest.importorskip("shapely")
    rng = np.random.default_rng(7)
    xy = rng.uniform(0, 100, (5000, 2)).astype(np.float32)
    ring = [[10, 10], [90, 12], [70, 80], [20, 60], [10, 10]]
    hole = [[30, 30], [50, 30], [50, 50], [30, 50], [30, 30]]
    geometry = {"type": "Polygon", "coordinates": [ring, hole]}
    got = node(f"""
        const xy = new Float32Array({json.dumps(xy.ravel().tolist())});
        const g = {json.dumps(geometry)};
        const m = G.mask(xy, g);
        console.log(JSON.stringify({{count: G.countInside(xy, g), inside: Array.from(m), area: G.area(g),
            bounds: G.bounds(g)}}));
    """)
    poly = shapely.Polygon(ring, [hole])
    expected = shapely.contains_xy(poly, xy[:, 0].astype(float), xy[:, 1].astype(float))
    assert got["count"] == int(expected.sum())
    assert got["inside"] == expected.astype(int).tolist()
    assert got["area"] == pytest.approx(poly.area)
    assert got["bounds"] == [10, 10, 90, 80]


def test_a_drawn_path_becomes_a_closed_thinned_polygon():
    got = node("""
        const path = [];
        for (let i = 0; i < 200; i += 1) { const t = i / 200 * Math.PI * 2; path.push([50 + 30 * Math.cos(t), 50 + 30 * Math.sin(t)]); }
        const g = G.polygon(path, 0.5);
        const tiny = G.polygon([[0, 0], [1, 0], [2, 0]], 0.5);
        console.log(JSON.stringify({ n: g.coordinates[0].length, first: g.coordinates[0][0], last: g.coordinates[0].slice(-1)[0],
            area: G.area(g), tiny }));
    """)
    assert got["first"] == got["last"], "closed"
    assert 8 < got["n"] < 200, "thinned"
    assert got["area"] == pytest.approx(np.pi * 30 ** 2, rel=0.02)
    assert got["tiny"] is None, "a line is not a region"


def test_a_transform_moves_file_outlines_onto_the_cells():
    got = node("""
        const g = { type: "Polygon", coordinates: [[[0, 0], [10, 0], [10, 10], [0, 0]]] };
        console.log(JSON.stringify(G.transform(g, [[2, 0, 5], [0, 2, -1]]).coordinates[0][1]));
    """)
    assert got == [25, -1]


@pytest.mark.parametrize("filename, names", [
    ("LSP002-extra annotations.geojson", ["LSP001_core", "LSP002", "LSP002_extra"]),
    ("lsp001 core.geojson", ["LSP001_core", "LSP002", "LSP002_extra"]),
    ("unrelated.geojson", ["a", "b"]),
    ("anything.json", ["only"]),
])
def test_files_are_matched_to_images_as_the_server_does(filename, names):
    got = node(f"console.log(JSON.stringify(G.matchImage({json.dumps(filename)}, {json.dumps(names)})));")
    assert got == regionfiles.match_image(filename, names)


def test_the_sheet_loads_with_the_notebook():
    scripts = list(scimap.PLUGIN.scripts)
    for name in ("scimapRegionGeom.js", "scimapRegionSheet.js"):
        assert name in scripts and (STATIC / name).exists()
    # After the sheet it is drawn on, before the workspace that opens it.
    assert scripts.index("scimapSheet.js") < scripts.index("scimapRegionSheet.js") < scripts.index("scimapWorkspace.js")
    assert "scimapRegions.css" in scimap.PLUGIN.styles and (STATIC / "scimapRegions.css").exists()


def test_the_regions_css_stays_inside_the_notebook():
    css = (STATIC / "scimapRegions.css").read_text(encoding="utf-8")
    import re

    for selector in re.findall(r"(?m)^([^\s@/{}][^{]*)\{", css):
        for part in selector.split(","):
            first = part.strip().split()[0]
            assert first.startswith(".sm-"), part
