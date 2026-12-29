"""The start page's arrangement of a folder, run in node (tests/js/scimap_arrange_probe.mjs)."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
PROBE = ROOT / "tests" / "js" / "scimap_arrange_probe.mjs"


@pytest.mark.skipif(shutil.which("node") is None or not PROBE.exists(), reason="needs node and the repository")
def test_a_folder_is_arranged_as_the_page_says():
    ran = subprocess.run(["node", str(PROBE)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "4 checks passed" in ran.stdout


def test_the_start_page_loads_it_before_it_is_used():
    from plexora.plugins.scimap import __file__ as plugin

    source = Path(plugin).read_text(encoding="utf-8")
    assert source.index('"scimapArrange.js"') < source.index('"scimapStart.js"')
