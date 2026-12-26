"""A menu opened from a control stays where it opened while its choices rewrite the words beside that control
(2026-12-26): "Every marker" became "PD-1", Choose slid left, and the menu slid out from under the pointer."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = (Path(__file__).resolve().parents[1] / "static" / "scimapUi.js").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_a_menu_does_not_follow_its_control_along_the_row():
    place = JS[JS.index("function place(entry) {"):JS.index("/** Open `node` under `anchor`")]
    resize = JS[JS.index("entry.onResize = "):].split("\n", 1)[0]
    script = f"""
const window = {{ innerWidth: 1600, innerHeight: 900 }}, follow = () => {{}}, close = () => {{}};
{place}
let x = 400, y = 100;
const node = {{ style: {{}}, scrollHeight: 300, classList: {{ toggle() {{}} }} }};
const anchor = {{ isConnected: true, getBoundingClientRect: () => ({{ left: x, right: x + 60, top: y, bottom: y + 24, width: 60 }}) }};
const entry = {{ node, anchor, o: {{ width: 320 }} }}, out = [];
{resize}
const at = () => out.push([node.style.left, node.style.top]);
place(entry); at();
x = 330; place(entry); at();          // the words beside it got shorter
y = 60; place(entry); at();           // the page scrolled: it follows down the page
entry.onResize(); at();               // a new window size: it hangs from the control again
console.log(JSON.stringify(out));
"""
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [["400px", "130px"], ["400px", "130px"], ["400px", "90px"], ["330px", "90px"]]
