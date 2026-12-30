"""Guided Tutorials on the page (services/tutorials.js, views/tutorialBrowser.js): keys printed for the
keyboard, a step's event heard only while it is current and only with its detail, earned ticks kept, the
offer rules, and the browser's search. The checks live in tests/js/tutorials_probe.mjs; this pins their
names, so a check that is deleted or renamed fails here."""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "tutorials_probe.mjs"

CHECKS = (
    "the keys a tutorial names are printed for this keyboard: ⌘ on a Mac, Ctrl elsewhere",
    "a step waiting for an event completes on that event with that detail, and on nothing else",
    "the listener is only there while its step is current, and a core event is heard on the body",
    "a fact makes its step met, and a step already marked done stays met when the fact goes",
    "an offer is made once: not when switched off, offered, turned off, started, or over a running one",
    "a tool's compass opens its part of the video in the tool's own words, and Show me how is the caller's",
    "the browser's search finds a tutorial by the user's own words, best match first",
)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_tutorials_probe():
    run = subprocess.run(["node", str(PROBE)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    for name in CHECKS:
        assert f"ok  {name}" in run.stdout, name
