"""The Advanced analysis library: the tools used less often leave the tool list for a library of cards,
opened from a quiet link at the end of the tool list (owner, 2026-12-12).

The rules that keep it coherent as analyses are added: every library tool has a card; every card has a
drawn diagram and one short line in the data's own words; a card that cannot run says why and offers the
step that unlocks it; tools the data is not for sit last with SCIMAP Pro's reason. No SCIMAP Pro is needed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import lexicon, modes, tools

STATIC = Path(__file__).resolve().parents[1] / "static"
GUIDES = Path(__file__).resolve().parents[1] / "guides" / "modules"
#: A card's line fits two lines of a card at its narrowest.
LONGEST_LINE = 64


def _library_ids():
    return [i for key, _title, ids in tools.CATEGORIES if key in tools.LIBRARY for i in ids]


def _diagram_names():
    text = (STATIC / "scimapDiagrams.js").read_text(encoding="utf-8")
    return set(re.findall(r"^        ([a-z_]+)\(\) \{", text, flags=re.M))


def test_every_library_tool_has_a_card_and_every_card_is_for_one():
    assert set(tools.CARDS) == set(_library_ids())
    for tool_id, card in tools.CARDS.items():
        assert set(card) == {"diagram", "group", "line"}, tool_id
        assert card["diagram"] in _diagram_names(), tool_id
        assert card["group"] and card["group"][0].isupper(), tool_id


@pytest.mark.parametrize("mode", ["imaging", "st-cell", "st-spot", "st-bin"])
def test_a_cards_line_is_one_short_sentence_in_the_datas_words(mode):
    for tool_id, card in tools.CARDS.items():
        text = modes.TEXT.get(tool_id, {}).get("line", card["line"])
        line = lexicon.fill(text, mode)
        assert "{" not in line, (tool_id, line)
        assert len(line) <= LONGEST_LINE, (tool_id, mode, line)
        assert line.endswith(".") and line.count(".") == 1 and ";" not in line, (tool_id, line)
        assert line[0].isupper(), (tool_id, line)


def test_only_library_tools_carry_a_card_and_the_counts_catalogue_words_it():
    described = tools.describe(shortcuts=True)
    carded = [t["id"] for c in described for t in c["tools"] if t.get("card")]
    assert carded == _library_ids()
    assert [c["id"] for c in described if c.get("library")] == sorted(tools.LIBRARY)
    said = {"facts": {"mode": "st-bin"}, "states": {}}
    hot = next(t for c in modes.catalog(said) for t in c["tools"] if t["id"] == "hotspots")
    assert hot["card"]["line"] == "Where clusters or genes are concentrated, each and together."
    # The table itself is never reworded.
    assert tools.CARDS["hotspots"]["line"] == "Where cell types or markers are concentrated, each and together."


def test_the_tool_list_no_longer_folds_advanced_and_a_link_at_its_end_opens_the_library():
    page = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert "cat.folded" not in page and "FOLD_KEY" not in page and "sm-tools-cat-fold" not in page
    assert "cat.library && !q" in page
    assert 'h("button.sm-lib-link"' in page and '"data-guide": "library"' in page
    assert "this.openLibrary()" in page
    # At the end of the list, scrolling with it: not pinned to the sidebar's foot (owner, 2026-12-12).
    tool_list = page[page.index("paintToolList(list) {"):page.index("/** A blocked row's way forward")]
    assert "sm-lib-link" in tool_list and "if (!q && this.hasLibrary())" in tool_list
    foot = page[page.index('h("div.sm-side-foot'):page.index("this.paintToolList(list);\n        }")]
    assert "sm-lib-link" not in foot
    # The rail: one button for the whole library, not a button per analysis.
    assert 'this.catalog.filter((cat) => !cat.library)' in page
    loaded = (STATIC.parent / "__init__.py").read_text(encoding="utf-8")
    assert loaded.index('"scimapDiagrams.js"') < loaded.index('"scimapAnalysisLibrary.js"') < \
        loaded.index('"scimapWorkspace.js"')


def test_a_guide_to_a_library_tool_points_at_the_library_link():
    guide = (STATIC / "scimapGuide.js").read_text(encoding="utf-8")
    assert '[data-guide="library"]' in guide and "c.folded" not in guide
    for tool_id in _library_ids():
        text = (GUIDES / f"{tool_id}.yaml").read_text(encoding="utf-8")
        name = tools.TOOLS[tool_id]["name"]
        assert f"Open **Advanced analysis** at the end of the tool list, then press **{name}**" in text, tool_id
        assert "in the tool list to add the step" not in text, tool_id


def _node(script, *files):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-", *[str(f) for f in files]], input=script, capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_every_diagram_is_well_formed_svg_inside_its_box():
    drawn = _node("""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[2], "utf8"));
const D = window.ScimapDiagrams;
const out = {};
D.names.forEach((n) => { out[n] = [D.svg(n), D.svg(n)]; });
out.__none = D.svg("nothing");
out.__accent = {};
D.names.forEach((n) => { out.__accent[n] = D.accent(n); });
out.__accent.__none = D.accent("nothing");
process.stdout.write(JSON.stringify(out));
""", STATIC / "scimapDiagrams.js")
    assert drawn.pop("__none") == ""
    accents = drawn.pop("__accent")
    assert accents.pop("__none")["color"].startswith("#")
    # Each card has its own colour, so a grid reads as different tools; polarization alone shares hotspots' rose
    # (its arrows point toward or away, the same red and blue).
    colours = {n: a["color"] for n, a in accents.items()}
    assert set(colours) == _diagram_names()
    assert len({c for n, c in colours.items() if n != "polarization"}) == len(colours) - 1
    for a in accents.values():
        assert re.fullmatch(r"#[0-9a-f]{6}", a["color"]) and a["soft"].startswith("rgba(") and a["tint"].startswith("rgba(")
    assert set(drawn) == _diagram_names()
    for name, (first, again) in drawn.items():
        # The same picture every time: the dots come from a seed, not Math.random.
        assert first == again, name
        assert "NaN" not in first and "undefined" not in first, name
        root = ET.fromstring(first)
        assert root.get("viewBox") == "0 6 120 60" and root.get("aria-hidden") == "true", name
        shapes = list(root)
        assert len(shapes) >= 5, name
        for el in shapes:
            assert el.get("class", "").startswith("sm-dg-"), (name, el.tag)
            for key in ("cx", "x"):
                if el.get(key) is not None:
                    assert -10 <= float(el.get(key)) <= 130, (name, el.attrib)
            for key in ("cy", "y"):
                if el.get(key) is not None:
                    assert -10 <= float(el.get(key)) <= 82, (name, el.attrib)
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    used = {c for name, (svg, _) in drawn.items() for c in re.findall(r'class="([^"]+)"', svg) for c in c.split()}
    for cls in used - {"sm-dg"}:
        assert f".sm-dg .{cls} " in css or f".sm-dg .{cls}{{" in css, cls


LIBRARY = """
const fs = require("fs");
const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k != null) });
global.window = { ScimapDom: { h, icon: (name) => ({ icon: name }), iconButton() {} },
                  ScimapDiagrams: { el: (name) => ({ diagram: name }),
                                    accent: () => ({ color: "#3a9a8c", soft: "rgba(58, 154, 140, 0.12)", tint: "x" }) } };
eval(fs.readFileSync(process.argv[2], "utf8"));
const L = window.ScimapAnalysisLibrary;
const card = (line, group) => ({ diagram: "proximity", line, group });
const tools = {
    prepare: { id: "prepare", name: "Prepare data", icon: "play" },
    composition: { id: "composition", name: "Cell composition", icon: "bars" },
    proximity: { id: "proximity", name: "Proximity score", icon: "radii", card: card("Where they meet.", "Spatial") },
    aggregates: { id: "aggregates", name: "Cell aggregates", icon: "clump", card: card("Nests.", "Spatial") },
    hotspots: { id: "hotspots", name: "Hotspots", icon: "crosshair", card: card("Hot and cold.", "Spatial") },
    mixed_model: { id: "mixed_model", name: "Mixed model", icon: "forest", card: card("Each patient once.", "Statistics") },
    gone: { id: "gone", name: "Retired", icon: "x", retired: true, card: card("Old.", "Spatial") },
};
const ws = { allTools: tools, tools, view: { availability: {
    composition: { enabled: true },
    proximity: { enabled: true },
    aggregates: { enabled: false, reason: "Requires cell labels", fix: { label: "Add Clustering", action: "add", tool: "cluster" } },
    hotspots: { enabled: false, reason: "Needs a newer SCIMAP Pro" },
    mixed_model: { enabled: false, hidden: true, not_for: { reason: "One image cannot be compared", instead: "composition" } },
} } };
const entries = L.entries(ws);
const picked = [];
const cards = entries.map((e) => L.__test.card(ws, e, (go) => picked.push(go)));
const text = (node) => typeof node === "string" ? node : (node.kids || []).map(text).join("");
const find = (node, test) => !node || typeof node !== "object" ? null : test(node) ? node
    : (node.kids || []).reduce((hit, k) => hit || find(k, test), null);
const ctas = cards.map((c) => find(c, (n) => String(n.tag || "").startsWith("button.sm-lib-cta")));
ctas.forEach((b) => { if (b) b.attrs.onclick({}); });
// Nothing inside a card is a button but its action.
const buttons = cards.map((c) => { let k = 0; const walk = (n) => { if (n && typeof n === "object") { if (String(n.tag || "").startsWith("button")) k++; (n.kids || []).forEach(walk); } }; walk(c); return k; });
process.stdout.write(JSON.stringify({
    ids: entries.map((e) => e.tool.id),
    states: entries.map((e) => e.state),
    disabled: cards.map((c) => c.attrs["aria-disabled"]),
    guide: cards.map((c) => c.attrs["data-guide"]),
    ctas: ctas.map((b) => b ? [b.tag, text(b), b.attrs["aria-label"]] : null),
    group: cards.map((c) => text(find(c, (n) => String(n.tag || "").startsWith("span.sm-lib-group")))),
    need: cards.map((c) => { const n = find(c, (x) => String(x.tag || "").startsWith("p.sm-lib-need")); return n ? text(n) : null; }),
    buttons,
    picked,
    search: [L.__test.matches(entries[0], "meet"), L.__test.matches(entries[0], "statistics"),
             L.__test.matches(entries[3], "statistics")],
}));
"""


def test_a_cards_foot_says_its_state_and_its_one_action_takes_the_way_forward():
    out = _node(LIBRARY, STATIC / "scimapAnalysisLibrary.js")
    # Catalogue order, library tools only, nothing retired.
    assert out["ids"] == ["proximity", "aggregates", "hotspots", "mixed_model"]
    assert out["states"] == ["ready", "blocked", "blocked", "notfor"]
    # One action per card at most, and the only button in it.
    assert out["buttons"] == [1, 1, 0, 1]
    ready, fixable, newer, off = out["ctas"]
    assert ready == ["button.sm-lib-cta.is-primary", "Add step", "Add Proximity score"]
    assert fixable == ["button.sm-lib-cta", "Add Clustering", "Add Clustering, to run Cell aggregates"]
    assert newer is None
    assert off == ["button.sm-lib-cta", "Use Cell composition", "Use Cell composition instead"]
    assert out["disabled"] == ["false", "false", "true", "false"]
    # What it needs is in the body, in the server's words; every foot is the group on the left.
    assert out["need"] == [None, "Requires cell labels", "Needs a newer SCIMAP Pro", "One image cannot be compared"]
    assert out["group"] == ["Spatial", "Spatial", "Spatial", "Statistics"]
    assert out["picked"] == [{"tool": "proximity"}, {"fix": {"label": "Add Clustering", "action": "add", "tool": "cluster"}},
                             {"tool": "composition"}]
    assert out["guide"] == ["tool:proximity", "tool:aggregates", "tool:hotspots", "tool:mixed_model"]
    assert out["search"] == [True, False, True]
