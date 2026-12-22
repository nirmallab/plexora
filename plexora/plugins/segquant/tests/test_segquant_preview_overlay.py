"""The preview patches over the image, step by step; Corrections once a run is added.

A preview is drawn where it was made on Model, Preview and Run. On Review the run's own
cells (and their corrections) are what the image shows, so a preview patch over them read
as part of the result; on Measure a mask there are no previews to show. The checks live in
tests/js/preview_overlay_probe.mjs and run against the shipped controller.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

PROBE = Path(__file__).resolve().parent / "js" / "preview_overlay_probe.mjs"

CHECKS = (
    "the previews are drawn on model",
    "the previews are drawn on preview",
    "the previews are drawn on run",
    "nothing of a preview is drawn while Review shows the run's cells",
    "nothing of a preview is drawn on Measure a mask",
    "going to Review redraws the overlay without the previews",
    "going back to Preview draws them again",
    # The Corrections card was asked about when the run finished, before the server
    # added it to the project, and said "not in the project" under "Added to this
    # project" until a reload (filmed 2026-12-21).
    "a run just added to the project asks Corrections again",
    "and only once",
)


def test_preview_patches_follow_the_step():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    run = subprocess.run([node, str(PROBE)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr + run.stdout
    assert run.stdout.splitlines() == list(CHECKS)
