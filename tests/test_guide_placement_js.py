"""Where the guide's card goes (services/guidePlacement.js): never over the
target, an open menu or the zone a popover opens into, relaxed in that order,
with stickiness, a pinned spot, a view-filling target and a compact strip, run in node against the
shipped script.

The checks live in tests/js/guide_placement_probe.mjs; this pins their lines, so a check
that is deleted or renamed fails here rather than silently reducing what is
covered.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "guide_placement_probe.mjs"
JS = REPO_ROOT / "plexora" / "client" / "src" / "js"
SCRIPTS = [
    JS / "services" / "guidePlacement.js",
]

CHECKS = (
    'beside the target on the preferred side, clear of it by the gap, the arrow pointing at it',
    'never over an open menu: the card goes to another side',
    'the zone a popover will open into is kept clear while anything else fits',
    'the popover zone is the first rule relaxed, before any corner',
    'nothing fits: the corner over the least obstacle, never over the target',
    'the previous spot is kept while it is valid and close to the best, and dropped when it is not',
    'a pinned spot wins when it breaks nothing, and gives way when it would cover the target',
    'a target that fills the view is the ground: a free corner over it, clear of obstacles, no arrow',
    'a card too large for the safe area gets a compact strip on the bottom edge',
    'no target: the bottom-right corner of the safe area',
    'across random layouts the card stays in the safe area, off the target, and off every obstacle when valid',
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
