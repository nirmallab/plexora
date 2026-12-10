"""Magic select in the QC panel (qcDraw.js's QcMagic and the controller's side
of it), run in node against the shipped scripts.

The checks live in tests/js/qc_magic_probe.mjs; this pins their lines, so a
check that is deleted or renamed fails here rather than silently reducing
what is covered.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "qc_magic_probe.mjs"
SERVICES = REPO_ROOT / "plexora" / "client" / "src" / "js" / "services"
STATIC = REPO_ROOT / "plexora" / "plugins" / "qc" / "static"
SCRIPTS = ([SERVICES / name for name in ("viewSnapshot.js", "segmentService.js")]
           + [STATIC / name for name in ("qcTree.js", "qcDraw.js", "qcSidebarController.js")])

CHECKS = (
    'methodWords says how an outline was made, never the technical value',
    "originOf: a user's magic-select region is 'magic select', a hand-drawn one 'manual'",
    'currentView is the whole view when the server takes one',
    '...else the legacy channel list',
    'a region that remembers its view gets it back, animated, not a box fit',
    '...and the real restore reaches the scene with {immediately: false}',
    'a region without one is framed by its box',
    "the region menu offers 'Show it as it was drawn' only when it remembers a view",
    'E toggles magic select when the QC panel owns the keyboard',
    '...and is left alone while typing, with a modifier, a dialog, or another tool up',
    'toggleMagic: the wand in the category in hand, else the last category reopened in it',
    'toggleMagic with nothing in hand opens the picker at Add ROIs, to start in magic select',
    'startDrawing puts no tool in hand: the bar shows the category, the pointer pans',
    '...a category changed while drawing keeps the tool in hand; after ×, the next has none',
    "E's category starts in magic select, once -- the pen where the server cannot run the model",
    'pickTool: a shape, the wand, the wand again back to the tool before it -- or to none',
    'renderDrawbar shows the bar with the tool in hand lit while a category is in hand',
    "magicSelected hands the planner the selected region's box, outline and name",
    "saveGeometry stores a new outline as magic select's, with the view it was made in",
    'QcMagic: arming starts the setup and takes clicks from the viewer',
    'QcMagic: a click in New commits a new outline, and the mode turns to Add',
    'QcMagic: Add then outlines each mark by itself and merges it into the region in hand',
    'QcMagic: panned since, the next Add starts afresh on the last outline committed',
    'QcMagic: with no category, New says what to pick, and asks nothing',
    'QcMagic: Add or Remove with nothing to change says to select a region, and asks nothing',
    'QcMagic: Add to a locked selected region says it is locked, and asks nothing',
    'QcMagic: it yields while the ROI tool is on screen',
    'QcMagic: the bar shows in New with Box on start and goes on stop',
    "QcMagic: the bar's modes and tools are its own; anything else is refused",
    'QcMagic: the bar names the region Add and Remove change',
    'QcMagic: with Click a drag pans -- no box, the viewer keeps the drag',
    'QcMagic: in Box a drag draws a box and prompts with it; a click does nothing',
    'QcMagic: in Paint a drag is a broad brush, sent as points along it; a tap is one point',
    'QcMagic: a brush that takes away is drawn red: Remove, or Shift in Add',
    'QcMagic: in Lasso a drag round something is drawn closed and sent as its box, kept inside it',
    'QcMagic: in Polygon clicks are corners, a drag pans and keeps them, a double-click closes it',
    'QcMagic: Backspace takes a corner back, Enter closes, two corners are not enough',
    'QcMagic: Remove takes what is marked out of the selected region, with no seed',
    'QcMagic: ...and so does a Shift-click in Add',
    'QcMagic: Add merges a mark away from the selected region into it, with no seed',
    'QcMagic: New inside the selected region is a new region, not a redraw of it',
    "QcMagic: a second paint stroke beside the first adds to it; the first's dots go when it lands",
    'QcMagic: with New picked again, a second box is a second region',
    'QcMagic: an outline whose region is gone ends with it, dots and all',
)

node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_the_scripts_parse(script):
    done = subprocess.run([node, "--check", str(script)], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]


def test_the_probe_parses():
    done = subprocess.run([node, "--check", str(PROBE)], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]


def test_probe():
    done = subprocess.run([node, str(PROBE)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    lines = [line.strip()[4:] for line in done.stdout.splitlines() if line.strip().startswith("ok  ")]
    assert tuple(lines) == CHECKS
