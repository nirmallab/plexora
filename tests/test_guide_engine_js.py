"""The guided analysis's state machine (services/guideEngine.js): baseline
against the user's own action, latching and release, gentle auto-advance,
Next and Skip, event steps, choices, detours and where a resumed guide
stands, run in node against the shipped script.

The checks live in tests/js/guide_engine_probe.mjs; this pins their lines, so a check
that is deleted or renamed fails here rather than silently reducing what is
covered.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "guide_engine_probe.mjs"
JS = REPO_ROOT / "plexora" / "client" / "src" / "js"
SCRIPTS = [
    JS / "services" / "guideEngine.js",
]

CHECKS = (
    'baseline: what the notebook already had is latched by baseline, and the guide starts at the first step not done',
    'done now on the current step is latched by action and moves on 900 ms later, through tick',
    'done elsewhere is latched by state, quietly: no advance, the user stays where they are',
    'auto-advance waits while defer() says the user is busy; a manual step never moves on by itself',
    'a rerun (done, queued, running, done) never flickers the mark, and one false state does not release it',
    'a latched step is released when the cell it was done on is gone',
    'a latched step is released when the cell it was done on is out of date, and latches again once rerun',
    'a latched step is released after three server states in a row with its predicate false',
    'Next on an incomplete step records skipped; on a step with no predicate it completes it; it passes over baseline steps',
    'a step with no predicate completes on its own client event and not on another',
    "a choice the notebook already made is selected for the user, and switching keeps the other option's marks",
    'a detour from a blocked stage remembers where to come back to, and leaving the detour stage comes back',
    'a saved current step is restored when it is still on the path and not done, and recomputed when it is done',
    'a binding to a deleted cell is dropped and the current step is recomputed',
    'the outline gives each stage done, current, outdated, blocked or available, and progress counts the walked path',
    "live slots fill from the server's state, and a slot without a value closes up",
    'Finish on the last step says the guide is finished',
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
