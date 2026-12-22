"""The notebook's sheet (scimapSheet.js): one surface for View data and the Cell Type Builder.

Behaviour is checked live over CDP (the open, Escape, Tab, Back and focus-return walk). These tests keep the
wiring from drifting: the load order, View data opening through the sheet, the parts of the sheet that a
refactor could drop silently, and the stylesheet.
"""

from __future__ import annotations

import re
from pathlib import Path

from plexora.plugins.scimap import PLUGIN as plugin

STATIC = Path(__file__).resolve().parent.parent / "static"


def _read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_the_sheet_loads_before_view_data():
    scripts = list(plugin.scripts)
    assert "scimapSheet.js" in scripts
    assert scripts.index("scimapSheet.js") < scripts.index("scimapData.js")


def test_view_data_opens_on_the_sheet_and_keeps_no_overlay_of_its_own():
    js = _read("scimapData.js")
    assert "ScimapSheet.open(ws" in js
    # Its old private overlay: a scrim, its own Escape listener and a hand-timed removal.
    assert "sm-dv-scrim" not in js
    assert 'addEventListener("keydown"' not in js
    assert "is-leaving" not in js


def test_the_sheet_keeps_focus_back_escape_and_motion():
    js = _read("scimapSheet.js")
    # Back closes it: its history entry (the notebook's own address, which the router leaves alone) is answered
    # here. In Chrome, through the router: tests/test_browser_scimap_sheet.py.
    assert re.search(r'addEventListener\("popstate",[\s\S]*?stopImmediatePropagation[\s\S]*?\},\s*true\)', js)
    assert "history.pushState" in js and "history.back()" in js
    # The notebook under it is inert while it is open, and live again after.
    assert ".inert = true" in js and ".inert = false" in js
    # Escape: a popover or dialog over the sheet answers first.
    assert '".sm-ui-pop, .sm-dialog' in js
    # Tab stays inside; focus returns to the opener.
    assert 'e.key === "Tab"' in js and "opener" in js
    # Grows out of what was clicked (a clip, nothing scaled), rises without an origin, crossfades under reduced motion.
    assert "clipPath" in js and "translateY(18px)" in js and "prefers-reduced-motion" in js
    # A held animation never leaves it clipped.
    assert "a.finish()" in js


def test_the_stylesheet_has_the_sheet_and_not_view_datas_old_overlay():
    css = _read("scimap.css")
    for selector in (".sm-sheet-scrim", ".sm-sheet {", ".sm-sheet-head", ".sm-sheet-title"):
        assert selector in css, selector
    for gone in (".sm-dv-scrim", ".sm-dv.is-in", ".sm-dv-head", ".sm-dv-title"):
        assert gone not in css, gone
