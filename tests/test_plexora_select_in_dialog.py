"""A dropdown opened from a dialog keeps its list inside the dialog, so a
modal does not make the list inert -- unscrollable, and closed by the page's
scroll (tests/js/plexora_select_dialog_probe.mjs)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PROBE = REPO_ROOT / "tests" / "js" / "plexora_select_dialog_probe.mjs"


def test_a_dropdown_in_a_dialog_opens_its_list_inside_the_dialog():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    proc = subprocess.run([node, str(PROBE)], capture_output=True, text=True, cwd=REPO_ROOT, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(proc.stdout)
    assert report == {
        "in_dialog": {"parent": "DIALOG", "popover": "manual", "shown": True},
        "on_page": {"parent": "BODY", "popover": "manual", "shown": True},
    }, report
