"""What stands out in the notebook, and the sidebars folding while the assistant works (scimapFocus.js): which parts
recede, the start in order, that nothing opens again by itself, and that receding keeps words and icons readable and plots whole."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"
CSS = (STATIC / "scimapFocus.css").read_text(encoding="utf-8")

# A page of just enough: a body that holds what is put in it, a clock run by hand, two open sidebars.
_PRELUDE = r"""
const vm = require("vm"), fs = require("fs");
let now = 0, queue = [], seq = 0;
global.setTimeout = (run, ms) => { queue.push({ id: ++seq, at: now + (ms || 0), run }); return seq; };
global.clearTimeout = (id) => { queue = queue.filter((t) => t.id !== id); };
const tick = (ms) => { const end = now + ms; for (;;) { queue.sort((a, b) => a.at - b.at || a.id - b.id);
    if (!queue.length || queue[0].at > end) break; const t = queue.shift(); now = t.at; t.run(); } now = end; };
class Node { constructor(cls) { this.names = new Set(cls); this.kids = []; this.isConnected = true; this.style = { setProperty() {} };
        this.classList = { toggle: (c, on) => (on ? this.names.add(c) : this.names.delete(c)), add: (c) => this.names.add(c),
            remove: (c) => this.names.delete(c), contains: (c) => this.names.has(c) }; }
    append(...n) { n.forEach((k) => { if (k instanceof Node) { k.parent = this; this.kids.push(k); } }); }
    remove() { if (this.parent) this.parent.kids = this.parent.kids.filter((k) => k !== this); this.isConnected = false; }
    get firstChild() { return this.kids[0]; }
    getBoundingClientRect() { return { top: 0, height: 0 }; } addEventListener() {} }
const h = (sel, attrs, ...kids) => { const n = new Node(sel.split(".").slice(1)); n.append(...kids); return n; };
const kept = {};
global.requestAnimationFrame = (run) => run();
global.window = { innerWidth: 1500, matchMedia: () => ({ matches: true }), localStorage: { getItem: (k) => kept[k] || null, setItem: (k, v) => { kept[k] = v; } },
    ScimapDom: { h, icon: () => new Node([]), button: () => new Node([]) }, ScimapIcons: { intelligence: () => new Node([]) } };
vm.runInThisContext(fs.readFileSync(process.argv[1], "utf8"));
const F = window.ScimapFocus;
function page(prefs, mode) {
    const ws = { root: { dataset: { focus: JSON.stringify(prefs || {}) } }, collapsed: false, inspectorOpen: true, cellNodes: new Map(), stored: [],
        keptOpen: () => ({ side: true, inspector: true }),
        assistant: { running: false, state: { settings: { mode: mode || "auto" } }, lastTurn: () => null }, reflow() {},
        inspector: { root: new Node([]), width: 340 },
        toggleSidebar(o) { ws.focus.chose("side"); ws.collapsed = !ws.collapsed; if (!(o && o.keep)) ws.stored.push("side"); },
        openInspector() { ws.focus.chose("inspector"); ws.inspectorOpen = true; ws.inspector = { root: new Node([]), width: 340 }; },
        closeInspector(o) { ws.focus.chose("inspector"); ws.inspectorOpen = false; ws.inspector = null; if (!(o && o.keep)) ws.stored.push("inspector"); } };
    ws.focus = new F.Focus(ws);
    ws.body = new Node([]);
    ws.focus.attach(ws.body);
    ws.work = (on, opened) => { ws.assistant.running = on; ws.focus.working(on, opened); };
    ws.has = (c) => ws.body.kids.some((k) => k.names.has(c));
    ws.now = () => [ws.collapsed ? "side shut" : "side open", ws.inspectorOpen ? "plots open" : "plots shut"].join(", ");
    return ws;
}
const out = (v) => console.log(JSON.stringify(v));
"""


def _node(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _PRELUDE + script, str(STATIC / "scimapFocus.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_what_recedes_for_each_choice():
    said = _node(r"""
        const q = (...a) => Object.entries(F.quiet(...a)).filter(([, v]) => v).map(([k]) => k);
        out({ spot: q("spotlight", "steps", "c1"), top: q("spotlight", "steps", null), quiet: q("quiet"), follow: q("follow", "side"),
            fold: q("fold"), even: q("even"), unknown: F.read('{"focus":"loud"}'), broken: F.read("{") });""")
    assert said["spot"] == ["side", "inspector", "steps"]
    assert said["top"] == ["side", "inspector"]          # no step in view: none recedes
    assert said["quiet"] == ["side", "inspector"]
    assert said["follow"] == ["inspector", "steps"]
    assert said["fold"] == said["even"] == []
    assert said["unknown"] == said["broken"] == {"focus": "spotlight", "ai_fold": True, "ai_message": True}


def test_the_start_in_order_and_nothing_opens_again_by_itself():
    said = _node(r"""
        const ws = page(), seen = [];
        const look = (w) => seen.push([w, ws.now(), ws.has("sm-focus-say"), ws.has("sm-focus-tip"), ws.has("sm-focus-strip")]);
        ws.work(true); look("sent"); tick(1000); look("folding"); tick(1600); look("message gone"); tick(500); look("tip");
        ws.work(false); tick(2000); look("over"); tick(7800); look("tip still"); tick(200); look("tip gone"); tick(60000); look("later");
        out({ seen, stored: ws.stored, badge: ws.focus.badge() });""")
    shut = "side shut, plots shut"
    assert said["seen"] == [
        ["sent", "side open, plots open", True, False, False],
        ["folding", shut, True, False, True],
        ["message gone", shut, False, False, True],
        ["tip", shut, False, True, True],
        ["over", shut, False, True, True],
        ["tip still", shut, False, True, True],
        ["tip gone", shut, False, False, True],         # ten seconds after it came
        ["later", shut, False, False, True]]
    # Kept as the person's own closing is, so opening the page again does not bring them back.
    assert sorted(said["stored"]) == ["inspector", "side"] and said["badge"] is None


def test_an_answer_over_at_once_still_clears_the_way():
    said = _node(r"""
        const ws = page(); ws.work(true); tick(200); ws.work(false); tick(3200);
        out([ws.now(), ws.has("sm-focus-tip")]);""")
    assert said == ["side shut, plots shut", True]


def test_a_sidebar_the_person_opened_stays_until_the_next_message():
    said = _node(r"""
        const a = page(); a.work(true); tick(3100); a.toggleSidebar(); const tip = a.has("sm-focus-tip"); a.openInspector(); const strip = a.has("sm-focus-strip");
        a.focus.paint(); const gone = a.has("sm-focus-strip"); tick(5000); a.work(false); tick(5000); const stayed = a.now();
        a.work(true); tick(3000); const next = a.now();
        const b = page(); b.work(true); tick(300); b.closeInspector(); b.openInspector(); tick(3000);
        out([tip, gone, stayed, next, b.now()]);""")
    assert said == [False, False, "side open, plots open", "side shut, plots shut", "side shut, plots open"]


def test_every_mode_clears_the_way_and_the_settings_are_kept():
    said = _node(r"""
        const after = (prefs, mode, opened) => { const ws = page(prefs, mode); ws.work(true, opened); const say = ws.has("sm-focus-say"); tick(1000); return [ws.now(), say, ws.focus.badge()]; };
        out({ auto: after({}, "auto"), manual: after({}, "manual"), plan: after({}, "plan"), cowork: after({}, "cowork"), nofold: after({ ai_fold: false }),
            nosay: after({ ai_message: false }), opened: after({}, "auto", true) });""")
    openly, shut = "side open, plots open", "side shut, plots shut"
    assert said["auto"] == [shut, True, "Auto-investigating"]
    assert said["manual"] == [shut, True, "Investigating"]
    assert said["plan"] == [shut, True, "Planning"]
    assert said["cowork"] == [shut, True, "Investigating together"]
    assert said["nofold"] == [openly, True, "Auto-investigating"]
    assert said["nosay"] == [shut, False, "Auto-investigating"]
    assert said["opened"] == [openly, False, "Auto-investigating"]    # a page opened on work under way: as they left it


def test_the_step_the_assistant_is_on_stands_out_until_the_person_scrolls_away():
    said = _node(r"""
        const ws = page(); const n = { a: new Node([]), b: new Node([]) }; ws.cellNodes = new Map(Object.entries(n));
        ws.follow = { applied: "a", pin: null };
        const spot = () => { ws.focus.paint(); return Object.keys(n).filter((k) => n[k].names.has("is-spot")).join(); };
        const seen = [spot()];
        Object.assign(ws.assistant, { running: true, sticky: true, lastTurn: () => ({ doing: "b", cells: ["b"] }) }); seen.push(spot());
        ws.assistant.sticky = false; seen.push(spot());
        ws.follow.applied = null; seen.push(spot());
        out(seen);""")
    assert said == ["a", "b", "a", ""]


def test_a_choice_made_in_the_notebook_holds_at_once():
    said = _node(r"""
        const ws = page(), seen = [], set = (p) => { ws.focus.set(Object.assign({}, ws.focus.prefs, p)); seen.push([ws.now(), ws.body.names.has("is-quiet-side")]); };
        set({ focus: "even" }); set({ focus: "fold" }); set({ focus: "spotlight" });
        out({ seen, stored: ws.stored });""")
    openly, shut = "side open, plots open", "side shut, plots shut"
    assert said["seen"] == [[openly, False], [shut, False], [openly, True]]
    assert said["stored"] == []


def test_the_notebooks_settings_offer_what_settings_general_offers():
    """The cog's dialog and Settings > General: the same choices, in the same words."""
    page = (STATIC.parents[2] / "client" / "templates" / "settings.html").read_text(encoding="utf-8")
    dialog = (STATIC / "scimapNotebookSettings.js").read_text(encoding="utf-8")
    offered = re.findall(r'\["(\w+)", "([^"]+)", "([^"]+)", "[01]{5}"\]', dialog)
    there = re.findall(r'name="settings_notebook_focus" value="(\w+)">\s*<span><strong>([^<]+)</strong><small>([^<]+)</small>', page)
    assert len(offered) == 5 and offered == there
    for words in ("Fold both sidebars", "Show the investigation message", "When you use it, in any mode. Open either one again anytime.",
                  "A short message in the center of the notebook when it starts."):
        assert words in page and words in dialog, words
    assistant = (STATIC / "scimapAssistant.js").read_text(encoding="utf-8")
    assert 'window.ScimapNotebookSettings.open(this.ws, "assistant")' in assistant
    # Its own name: `ScimapSettings` is Edit data settings (scimapChecks.js), which the cog's row once opened instead.
    menu = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert '"Settings…", () => window.ScimapNotebookSettings.open(this)' in menu
    made = [f.name for f in STATIC.glob("*.js") if re.search(r"window\.ScimapNotebookSettings = ", f.read_text(encoding="utf-8"))]
    assert made == ["scimapNotebookSettings.js"]


def test_collapsed_steps_are_all_alike_however_the_page_is_scrolled():
    said = _node(r"""
        const ws = page(); const n = { a: new Node(["is-folded"]), b: new Node([]), c: new Node([]) }; ws.cellNodes = new Map(Object.entries(n));
        const seen = ["a", "b"].map((id) => { ws.follow = { applied: id, pin: null }; ws.focus.paint();
            return [Object.keys(n).filter((k) => n[k].names.has("is-spot")).join(), ws.body.names.has("is-quiet-steps")]; });
        n.b.names.add("is-folded"); ws.focus.paint(); seen.push([n.b.names.has("is-spot"), ws.body.names.has("is-quiet-steps")]);
        out(seen);""")
    assert said == [["", False], ["b", True], [False, False]]
    for selector in re.findall(r"\.is-quiet-steps (\.sm-cell[^{]*:not\([^{]*)\{", CSS):
        assert ".is-folded" in selector, selector


def _light(hexed):
    parts = [int(hexed[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    hi, lo = sorted((_light(a), _light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _block(selector):
    return CSS[CSS.index(selector + " {"):].split("}")[0]


def test_what_recedes_stays_readable():
    side = _block(".sm-body.is-quiet-side .sm-sidebar")
    step = _block(".sm-body.is-quiet-steps .sm-cell[data-cell]:not(.is-spot, .is-folded)")
    for block in (side, step):
        ink = re.search(r"--text-primary: (#\w{6})", block).group(1)
        assert _contrast(ink, "#f4f5f8") >= 4.5
    icon = re.search(r"--sm-icon-ink: (#\w{6})", side).group(1)
    assert _contrast(icon, "#f4f5f8") >= 3 > _contrast("#a8b0bd", "#f4f5f8")     # an unavailable tool's icon
    # No opacity on a part of the page: only the message, the tip and nothing else fade.
    for rule in re.findall(r"([^{}]+)\{([^{}]*opacity:[^{}]*)\}", CSS):
        assert "sm-focus-" in rule[0] or rule[0].strip() in ("from", "to"), rule[0]


def test_a_summary_never_recedes():
    """It is the answer, not a step, and can never be the step in view: only elements that are steps recede."""
    for selector in re.findall(r"\.is-quiet-steps ([^{,]+)", CSS):
        assert "[data-cell]" in selector or ".is-spot" in selector or ".is-selected" in selector, selector


def test_the_page_is_drawn_with_the_choice(tmp_path):
    from plexora import app, paths
    from plexora.plugins.scimap.server import routes

    paths.write_settings({"viewer": {"notebook": {"focus": "fold", "ai_fold": False}}})
    with app.test_request_context():
        assert routes._page_data(notebook_id="")["focus"] == {"focus": "fold", "ai_fold": False, "ai_message": True}


def test_both_sides_of_the_conversation_are_text_messages():
    """The assistant's words have a bubble as the person's do, never the finished answer, which is a cell (owner, 2026-12-31)."""
    css = (STATIC / "scimapAssistant.css").read_text(encoding="utf-8")
    said = css[css.index(".sm-column > :is(.sm-as-text, .sm-as-say):not(:empty) {"):].split("}")[0]
    assert "background: #ffffff" in said and "width: fit-content" in said and "align-self: flex-start" in said
    assert ".sm-as-bubble::after,\n.sm-column > :is(.sm-as-text, .sm-as-say)" in css      # a tail each
    assert ".sm-as-summary > .sm-as-text {" in css
