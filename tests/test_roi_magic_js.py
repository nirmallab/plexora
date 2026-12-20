"""Magic select in the ROI tool (roiTools.js's "magic" tool, key E), run in
node against the shipped scripts.

The checks live in tests/js/roi_magic_probe.mjs; this pins their lines, so a
check that is deleted or renamed fails here rather than silently reducing
what is covered.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "roi_magic_probe.mjs"
SCRIPTS = [REPO_ROOT / "plexora" / "client" / "src" / "js" / "services" / "segmentService.js",
           REPO_ROOT / "plexora" / "plugins" / "roi" / "static" / "roiGeometry.js",
           REPO_ROOT / "plexora" / "plugins" / "roi" / "static" / "roiTools.js"]

CHECKS = (
    'a fresh panel holds no tool, and arming it starts nothing',
    'magic select still in hand when the panel is shown again starts the setup',
    '...and a server that cannot run the model gets freehand instead',
    'E with no tool in hand, and E again, puts it back down',
    "'Hold Space to pan' is up while a drawing tool is in hand, and only then",
    'arming magic select starts the one-time setup, once, in New with Box',
    "a click in New makes one region, filed as magic select's, and selects it",
    '...and, once it lands, the mode stays New: the next mark makes the next ROI',
    'a second click in New is a second region, wherever it lands',
    'a click in Add outlines what it marks by itself and merges it into the selected region',
    'a second click in Add goes on with the same added part, on the same base',
    'a Shift-click in Add takes away: a new part, from the region as it is now',
    'Esc ends the outline being made',
    '...and with nothing selected Add says to pick an ROI, and asks nothing',
    '...so New makes a new region there',
    'with no category, a click in New says why and asks nothing',
    'Add to a locked selected region says it is locked and asks nothing',
    'Add to a selected region needs no category, and works away from it',
    'a click in New inside a selected region is a new region, not a redraw of it',
    'Shift does nothing in New',
    'an empty answer stores nothing and says so',
    'a click while one is still outlining is ignored',
    'Remove takes what is marked out of the selected region, with no seed',
    '...and so does a Shift-click in Add',
    '...and a Shift-click in Remove adds',
    'Remove with nothing to take from says so and asks nothing',
    'with nothing selected, Add goes to the region in hand',
    'with Click a drag pans: no box, and the viewer keeps the drag',
    'in Box a drag draws a box and prompts with it',
    '...and a click in Box (or Lasso) does nothing',
    'a box in Add outlines what it holds by itself and adds it to the selected region',
    'a second box in Add is its own part, on the region as it is now',
    'in Paint a drag is a broad brush, sent as up to eight points along it',
    'a brush that takes away is drawn red: Remove, or Shift in Add',
    'a paint stroke in Remove takes its part out of the selected region',
    'a paint stroke that finds nothing is taken back whole',
    '...and a tap with the brush is one point',
    "with Extend picked after the first lands, a second paint stroke beside it extends it; the first's dots go when it lands",
    'in New, a box beside the last one is a second region, not a redraw of the first',
    'in Lasso a drag round something is drawn as a ring and sent as its box, the outline kept inside it',
    'a lasso in Add adds its part to the selected region, kept inside the lasso',
    'in Polygon each click is a corner, a drag pans, and a double-click closes it',
    '...Backspace takes the last corner back, Enter closes it, and two corners are not enough',
    'a tool change drops a polygon half drawn',
    'deleting the region being made ends its outline: its dots go, and Add falls back to New',
    'the bar shows with magic select (New, Box) and goes with any other tool',
    "the bar's modes and tools are magic select's; anything else is refused",
    'the bar names the ROI Add and Remove change: the selected one, else the one in hand',
    "the strip is headed by the category: the active one for New, the changed ROI's for Add and Remove",
    'a mode from the bar keeps the outline being made, and Add then builds on it',
    "the bar's close goes back to the tool in hand",
    'disarming hides the bar; arming with magic in hand shows it again',
    'busy is shown on the bar while an outline is on its way',
    'E toggles magic select on and back to the tool in hand',
    'a freehand stroke is still filed as freehand, self-intersection recorded',
    '...and a rectangle as rectangle',
    'drawing into a hidden category shows it again, in the same undoable step',
    "dragging a vertex of a magic-select region keeps it magic select's",
)

node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_the_scripts_parse(script):
    done = subprocess.run([node, "--check", str(script)], capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]


def test_the_probe_parses():
    done = subprocess.run([node, "--check", str(PROBE)], capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]


def test_probe():
    done = subprocess.run([node, str(PROBE)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    lines = [line.strip()[4:] for line in done.stdout.splitlines() if line.strip().startswith("ok  ")]
    assert tuple(lines) == CHECKS
