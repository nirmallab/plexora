"""The guide on a page (views/guideOverlay.js driven by services/guide.js):
a re-rendered target found again, the ring off a target scrolled out of view,
keys and Escape kept to the card, no focus moved by a step change, standing
down under a modal dialog, text drawn as text, and a session that survives a
page load, run in node against the shipped scripts over a small DOM.

The checks live in tests/js/guide_overlay_probe.mjs; this pins their lines, so a check
that is deleted or renamed fails here rather than silently reducing what is
covered.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "guide_overlay_probe.mjs"
JS = REPO_ROOT / "plexora" / "client" / "src" / "js"
SCRIPTS = [
    JS / "services" / "guideEngine.js",
    JS / "services" / "guidePlacement.js",
    JS / "views" / "guideOverlay.js",
    JS / "services" / "guide.js",
]

CHECKS = (
    "start draws the card inside the host's mount and rings the target",
    'step text is drawn as text: markup in a guide never becomes an element, and only web links are links',
    'a target the host re-rendered is found again on the next tick',
    'a target scrolled out of its panel hides the ring, and the card offers Show me',
    "keys pressed in the card stay in the card; the page's shortcuts do not see them",
    'Escape outside the card is left to the page; inside, it hides the card and gives focus back',
    'a click on the target completes its step, and focus stays where it is when the step changes',
    'pressing Next in the card keeps focus in the card',
    'under a modal dialog the card stands down, and comes back when it closes',
    'a server state that changes nothing on the card leaves it as it is: an open More stays open',
    'the session note survives a page load, and resume() opens the guide on the same step',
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
