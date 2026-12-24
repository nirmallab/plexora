"""A menu of the SCIMAP notebook follows its button when the bar holding it is
drawn again: pressing the redrawn button closes the menu instead of closing
and reopening it (the Images menu of Gate on the data). Run in node against
the shipped script (tests/js/scimap_menu_redraw_probe.mjs)."""

import shutil
import subprocess
from pathlib import Path

import pytest

PROBE = Path(__file__).resolve().parent / "js" / "scimap_menu_redraw_probe.mjs"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")


def test_a_menu_follows_its_redrawn_button():
    done = subprocess.run([node, str(PROBE)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert done.stdout.count("ok  ") == 4
