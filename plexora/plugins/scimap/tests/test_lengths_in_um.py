"""A radius or a distance is shown, typed and named in µm where the size of a pixel is known, and a new step starts on a
round number of them (owner, 2026-12-28). It is kept, and given to SCIMAP Pro, in the coordinates' own unit, so a step
made before reads the same cells."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import plexora.plugins.scimap as plugin
from plexora.plugins.scimap.server import registry, tools, units
from plexora.plugins.scimap.server.adapter import RunError

STATIC = Path(__file__).resolve().parents[1] / "static"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="no node")


def _work(per=0.325, median=14.5, **extra):
    return {"exists": True, "coordinates": "px", "spacing": {"median": median},
            **({"microns_per_unit": per} if per else {}), **extra}


@pytest.mark.parametrize("length, round_one", [(9.43, 10), (14, 15), (12.4, 12), (3.4, 3), (57, 60), (104, 100), (0.4, 1)])
def test_a_default_is_the_roundest_whole_number_near_it(length, round_one):
    assert units.roundest(length) == round_one


@pytest.mark.parametrize("per", [0.1085, 0.325, 0.5, 0.65, 1.0, 2.5])
def test_a_new_step_starts_on_whole_microns_and_keeps_them_exactly(per):
    kept = tools.derived_radius(_work(per))
    shown = units.shown(kept, per)
    assert re.fullmatch(r"\d+", shown), shown
    # Kept in pixels: the same length to 6 digits.
    assert kept * per == pytest.approx(float(shown), rel=1e-5)


def test_data_already_in_microns_or_of_unknown_size_is_not_converted():
    um = {"exists": True, "coordinate_unit": "um", "coordinates": "um", "microns_per_unit": 1.0, "spacing": {"median": 7.0}}
    assert units.per_px(um) is None and tools.derived_radius(um) == 15
    assert units.per_px(_work(None)) is None and tools.derived_radius(_work(None)) == 30
    # Images of which one has no pixel size stay in pixels, whatever the others are.
    mixed = _work(None, pixel_size={"a": 0.5, "b": None}, spatial_scale={"unit": "px", "microns_per_unit": None, "ask": ["b"]})
    assert units.per_px(mixed) is None


def test_the_result_is_named_and_chipped_in_microns():
    work = _work()
    radius = tools.derived_radius(work)
    assert tools.setting_name("interaction", {"radius": radius}, work, "phenotype") == "interaction_r10um"
    assert tools._radius_chip({"radius": radius}, work) == "Radius 10 µm"
    # A step made before, on a whole number of pixels, keeps its name: its results are found again.
    assert tools.setting_name("interaction", {"radius": 29}, work, "phenotype") == "interaction_r29"


def test_a_length_can_be_given_with_its_unit():
    assert tools.lengths_kept("interaction", {"radius": "10 µm", "area": "200um"}, _work(0.5)) == {"radius": 20, "area": 400}
    assert tools.lengths_kept("interaction", {"radius": "20 px"}, _work(0.5)) == {"radius": 20}
    assert tools.lengths_kept("interaction", {"radius": 20}, _work(0.5)) == {"radius": 20}
    with pytest.raises(RunError):
        tools.lengths_kept("interaction", {"radius": "10 µm"}, _work(None))
    field = next(f for f in tools.TOOLS["interaction"]["fields"] if f["name"] == "radius")
    assert registry._wrong(field, "10 µm") is None and registry._wrong(field, "near") is not None


@needs_node
def test_the_field_shows_microns_and_keeps_pixels():
    script = """
const fs = require("fs");
global.window = { ScimapDom: { h: () => ({}), icon: () => null, button: () => ({}) } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const { umPerPx, inUm, inPx } = window.ScimapCells;
const px = (scale) => umPerPx({ work: { coordinates: "px", spatial_scale: scale } });
process.stdout.write(JSON.stringify({
    known: px({ unit: "px", microns_per_unit: 0.325 }), unknown: px({ unit: "px", microns_per_unit: null }),
    um: px({ unit: "um", microns_per_unit: 1 }), none: px(null),
    shown: [inUm(29, 0.325), inUm(30.7692, 0.325)], kept: [inPx("10", 0.325), inPx("10", 0.5)] }));
"""
    done = subprocess.run([shutil.which("node"), "-e", script, str(STATIC / "scimapCells.js")],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    assert (got["known"], got["unknown"], got["um"], got["none"]) == (0.325, None, None, None)
    assert got["shown"] == ["9.43", "10"]
    assert got["kept"] == [units.kept(10, 0.325), units.kept(10, 0.5)] == [30.7692, 20]


def test_every_script_the_viewer_loads_runs_without_the_notebook():
    """The page never runs a script twice, so one that stopped in the viewer was missing on return to the notebook: Where
    they meet lost its pair, switches and numbers (owner, 2026-12-28)."""
    scripts = plugin.PLUGIN.viewer_scripts
    assert "scimapEmbed.js" in scripts
    for name in scripts:
        body = (STATIC / Path(name).name).read_text(encoding="utf-8")
        made = set(re.findall(r"window\.(Scimap\w+)\s*=", body))
        at_load = re.findall(r"^\s{0,4}const \{[^}]*\} = window\.(Scimap\w+);", body, re.M)
        held = {m for n in scripts[:scripts.index(name)] for m in
                re.findall(r"window\.(Scimap\w+)\s*=", (STATIC / Path(n).name).read_text(encoding="utf-8"))}
        assert not [w for w in at_load if w not in held | made], name
