"""The Prepare setup opens on the first page after the data is chosen (Columns), even when every answer is
already filled in: a notebook opened from Segment & Quantify on an .h5ad went straight to Review (owner,
2026-12-14). The Data step comes first only when the data itself needs an answer."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_FIRST = r"""
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {}, tildePath() {} }, ScimapApi: {}, ScimapKit: {} };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const first = window.ScimapSetup.Setup.prototype.firstStep;
const steps = window.ScimapSetup.STEPS.filter((s) => s.id !== "pieces");
const setup = (needs) => ({ visible: () => steps, needs: (id) => needs.includes(id) });
process.stdout.write(JSON.stringify({
    settled: first.call(setup([])),
    preprocess: first.call(setup(["preprocess"])),
    data: first.call(setup(["data", "columns"])),
}));
"""


def test_the_setup_opens_after_the_data_is_chosen_even_when_all_is_preselected():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _FIRST, str(STATIC / "scimapSetup.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == {"settled": "columns", "preprocess": "columns", "data": "data"}
