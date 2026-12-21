"""The launch update check opens the Software Update dialog once per launch
and never blocks or interrupts starting Plexora (views/updateDialog.js) --
tests/js/update_launch_probe.mjs.

Skipped without node, like every other probe wrapper.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "update_launch_probe.mjs"


def test_a_found_update_opens_the_dialog_once_per_launch_and_never_blocks():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    proc = subprocess.run([node, str(PROBE)], capture_output=True, text=True,
                          cwd=REPO_ROOT, timeout=60)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "FAIL" not in proc.stdout, out
    assert proc.stdout.count("ok - ") == 19, out
