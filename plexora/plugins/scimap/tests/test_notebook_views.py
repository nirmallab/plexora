"""Steps, Research, Map and the study's home are chosen at the message box, and each is gone back to where it was left
(static/scimapQuestions.js, static/scimapAssistant.js)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

PROBE = """
const fs = require("fs");
const menu = [];
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, iconButton() {} },
    ScimapApi: { questions: () => new Promise(() => {}) } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const { Questions } = window.ScimapQuestions;
Questions.prototype.paint = function () {};
const main = { scrollTop: 0 };
const ws = { main, column: { dataset: {} }, menu: (anchor, items) => { menu.length = 0; menu.push(...items); } };
const q = new Questions(ws);
const out = [];
const go = (down, ...to) => { main.scrollTop = down; q.show(...to); out.push([q.mode, main.scrollTop]); };
go(700, "research");             // first time: its top
go(300, "steps");                // back to 700
go(700, "research");             // back to 300
go(300, "questions", "h1");      // a hypothesis's page: its top
go(50, "questions");             // and back from it
go(300, "map");
go(20, "questions");             // asked for by name: the top of Research
q.views(null);
const now = menu.map((m) => [m.label, m.current]);
menu[0].onSelect();
console.log(JSON.stringify({ out, now, mode: q.mode, name: q.name }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_view_is_gone_back_to_where_it_was_left():
    ran = subprocess.run(["node", "-e", PROBE, str(STATIC / "scimapQuestions.js")], capture_output=True, text=True,
                         timeout=60)
    assert ran.returncode == 0, ran.stderr
    said = json.loads(ran.stdout)
    assert said["out"] == [["research", 0], ["steps", 700], ["research", 300], ["research", 0], ["research", 300],
                           ["map", 0], ["research", 0]]
    assert said["now"] == [["Steps", False], ["Research", True], ["Map", False], [None, None], ["Study home", False]]
    assert said["mode"] == "steps" and said["name"] == "Steps"


def test_the_view_is_chosen_at_the_message_box_open_or_folded():
    box = (STATIC / "scimapAssistant.js").read_text(encoding="utf-8")
    assert "this.slash, this.viewers[0]" in box and 'h("div.sm-as-rest", { hidden: true }, this.viewers[1]' in box
    assert "questions.tabs" not in (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
