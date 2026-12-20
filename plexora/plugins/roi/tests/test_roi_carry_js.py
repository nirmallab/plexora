"""What the ROI panel carries from one image of a dataset to the next.

Runs tests/js/roi_carry_probe.mjs, which drives the real roiState.js and
roiSidebarController.js in node:vm:

    node tests/js/roi_carry_probe.mjs

The categories used anywhere in the dataset this session, and the most recently
made one, follow the user from image to image, with the select tool in hand. None
is saved until an ROI is drawn in it, and the rest stay behind, so unused names do
not pile up, empty, on every image of a dataset.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
PROBE = REPO_ROOT / "tests" / "js" / "roi_carry_probe.mjs"

CHECKS = (
    'arriving, the carried categories are there unsaved, the carried one active, select in hand',
    'an image with none takes the carried ones instead of the default',
    'walked past with nothing drawn, the used ones and the latest made go on; the rest stay',
    'through three images: a used one and the latest made follow, saved only where drawn',
    'a newer category made replaces the latest made; the older, unused, stays behind',
    'the default alone, unused, is not carried',
    'an old empty category, saved before, is not carried either',
)


def test_probe():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    proc = subprocess.run([node, str(PROBE)], capture_output=True, text=True,
                          cwd=REPO_ROOT, timeout=120)
    lines = [line[4:] for line in proc.stdout.splitlines() if line.startswith("ok  ")]
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert tuple(lines) == CHECKS
