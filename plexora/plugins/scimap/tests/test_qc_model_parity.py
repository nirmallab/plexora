"""The review page recounts every draft itself (static/scimapQcModel.js) and Apply trusts the server's ledger
(server/qcledger.py). Both must say the same for the same decisions, or the footer and the applied subset
disagree. Same ledger, same decisions, both sides, compared field by field."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from plexora.plugins.scimap.server import qcfindings, qcledger

from plexora.plugins.scimap.tests.test_qc_ledger import WORK, _eff, cells

STATIC = Path(__file__).resolve().parent.parent / "static"

_HARNESS = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const M = window.ScimapQcModel;
process.stdout.write(JSON.stringify(input.cases.map((c) => ({
    impact: M.impact(input.ledger, c.decisions, c.suggested),
    undecided: M.undecided(input.ledger, c.decisions),
}))));
"""


def _cases(ledger, seed):
    ids = [f["id"] for f in ledger["findings"]]
    rng = np.random.default_rng(seed)
    out = [{"decisions": {}, "suggested": False}, {"decisions": {}, "suggested": True}]
    for trial in range(6):
        decisions = {fid: {"choice": "exclude" if rng.random() < 0.5 else "keep"} for fid in ids if rng.random() < 0.85}
        if trial % 2:
            decisions["small"] = {"choice": "exclude", "except": ["b"]}
        decisions[qcfindings.CYCLES] = {"choice": "exclude" if trial % 3 else "keep", "through": 1 + trial % 3,
                                        "out": ["a"] if trial == 4 else []}
        if trial in (2, 5):
            decisions[qcfindings.CYCLES]["lost"] = False
        out.append({"decisions": decisions, "suggested": bool(trial % 2)})
    return out


@pytest.mark.parametrize("seed", [1, 2])
def test_the_page_and_the_server_count_every_draft_the_same(tmp_path, seed):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    path, _ = cells(tmp_path, seed=seed)
    ledger = json.loads(json.dumps(qcledger.public(qcledger.build(path, _eff(), WORK)), default=float))
    cases = _cases(ledger, seed)
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapQcModel.js")],
                          input=json.dumps({"ledger": ledger, "cases": cases}), capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    page = json.loads(done.stdout)
    for case, js in zip(cases, page):
        py = qcledger.impact(ledger, case["decisions"], suggested=case["suggested"])
        got = js["impact"]
        for key in ("n", "excluded", "kept", "any", "multi", "images_gone", "through", "out", "lost"):
            assert got[key] == py[key], (key, case)
        assert got["share"] == pytest.approx(py["share"])
        assert [(r["image"], r["n"], r["excluded"]) for r in got["images"]] == \
            [(r["image"], r["n"], r["excluded"]) for r in py["images"]]
        assert sorted(got["markers"]["dropped"]) == sorted(py["markers"]["dropped"])
        assert got["markers"]["kept"] == py["markers"]["kept"]
        for fid, stat in py["findings"].items():
            mine = got["findings"][fid]
            for key in ("flagged", "only", "added", "already"):
                assert mine[key] == stat[key], (fid, key, case)
        assert sorted((tuple(s["ids"]), s["n"]) for s in got["sets"]) == sorted((tuple(s["ids"]), s["n"]) for s in py["sets"])
        assert js["undecided"] == qcledger.undecided(ledger, case["decisions"])
