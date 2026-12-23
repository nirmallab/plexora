"""After the first Prepare, setup shows Tissue pieces once when Prepare found pieces (2026-12-22).

scimapSetup.js `Setup.update()`: when the Prepare it started finishes, setup goes to the "pieces" step
when the pieces still want an answer (`piecesOpen()`), and also when Prepare answered for the person
(`pieceInfo()` found pieces, given the preselected answer) and they have not seen that step yet
(`state.seen` lacks "pieces"). Shown once: seen, it closes. No pieces: it closes. Pieces answered
before Prepare with only their viewer projects left to make finish quietly, as before.

The real prototype methods (update, pieceInfo, piecesOpen) run in node on a stubbed setup.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_UPDATE = r"""
const store = new Map();
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {}, tildePath() {} }, ScimapApi: {}, ScimapKit: {},
    sessionStorage: { getItem: (k) => store.get(k) || null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const S = window.ScimapSetup.Setup.prototype;
const c = JSON.parse(process.argv[2]);
const did = [];
const setup = {
    main: {}, nb: { id: "nb_1" }, running: c.running === undefined ? true : c.running, runFrom: "run_1",
    prepare: { state: c.prepareState || "done", run: { run_id: "run_2" } },
    early: c.early || null,
    state: { seen: new Set(c.seen || []), step: "review", afterRun: false },
    ws: { view: { working: { exists: c.working === undefined ? true : c.working },
                  data_card: c.pieces ? { rows: [{ key: "positions" }, { key: "pieces", pieces: c.pieces }] } : { rows: [] } },
          closeSetup: (o) => did.push(["close", o]) },
    paint: (dir) => did.push(["paint", dir || null]),
    paintTop: () => did.push(["paintTop"]),
    finishPieces: (o) => did.push(["finishPieces", o]),
    pieceInfo: S.pieceInfo, piecesOpen: S.piecesOpen,
};
S.update.call(setup);
process.stdout.write(JSON.stringify({ did, step: setup.state.step, seen: [...setup.state.seen], afterRun: setup.state.afterRun,
    remembered: store.get("plexora.scimap.setup.nb_1") || [...store.values()][0] || null, running: setup.running }));
"""


def _update(**case):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", _UPDATE, str(STATIC / "scimapSetup.js"), json.dumps(case)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


# Pieces Prepare found and answered with the preselected answer: nothing missing, nothing pending.
ANSWERED = {"multi": [{"image": "s1", "pieces": 2}], "missing": [], "pending": False}


def _went_to_pieces(got):
    assert got["step"] == "pieces"
    assert got["did"] == [["paint", "next"]]
    assert "pieces" in got["seen"] and got["afterRun"] is True
    assert got["remembered"] == "pieces"
    assert got["running"] is False


def test_pieces_prepare_answered_for_the_person_are_shown_once():
    _went_to_pieces(_update(pieces=ANSWERED))


def test_once_seen_answered_pieces_close_the_setup():
    got = _update(pieces=ANSWERED, seen=["pieces"])
    assert got["did"] == [["close", {"done": True}]]
    assert got["step"] == "review"


def test_pieces_that_still_want_an_answer_are_shown_even_if_seen():
    got = _update(pieces={"multi": [{"image": "s1"}], "missing": ["s1"]}, seen=["pieces"])
    _went_to_pieces(got)
    got = _update(pieces={"multi": [{"image": "s1"}], "missing": [], "pending": True}, seen=["pieces"])
    _went_to_pieces(got)


def test_no_pieces_closes_the_setup():
    assert _update()["did"] == [["close", {"done": True}]]
    # A pieces row with no image of more than one piece is no pieces.
    assert _update(pieces={"multi": [], "missing": []})["did"] == [["close", {"done": True}]]


def test_pieces_answered_before_prepare_with_projects_left_to_make_finish_quietly():
    got = _update(pieces={**ANSWERED, "projects_missing": ["s1 piece 2"]})
    assert got["did"] == [["finishPieces", {"quiet": True}]]
    assert got["step"] == "review"


def test_before_the_working_file_exists_the_early_look_is_read():
    early = {"status": "done", "pieces": ANSWERED}
    _went_to_pieces(_update(working=False, early=early))
    assert _update(working=False, early={"status": "running", "pieces": ANSWERED})["did"] == [["close", {"done": True}]]


def test_a_prepare_still_running_does_not_move_the_setup():
    got = _update(pieces=ANSWERED, prepareState="running")
    assert got["step"] == "review"
    assert ["close", {"done": True}] not in got["did"]
