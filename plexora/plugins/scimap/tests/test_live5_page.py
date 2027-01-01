"""What the live AI test found on the notebook page (round 3, job C1): small guards over the page's own files."""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"


def test_the_execution_mark_stays_hidden_where_it_is_hidden():
    """It sets `display`, which defeats the `hidden` attribute unless a rule says otherwise."""
    css = (STATIC / "scimapAssistant.css").read_text()
    assert re.search(r"\.sm-as-exec \{[^}]*display: inline-flex", css)
    assert re.search(r"\.sm-as-exec\[hidden\][^{]*\{ display: none; \}", css)


def test_the_two_ways_of_working_are_one_stop_for_tab_and_equal_rows():
    js = (STATIC / "scimapAssistant.js").read_text()
    css = (STATIC / "scimapAssistant.css").read_text()
    assert 'role: "radiogroup", "aria-label": "How it works", onkeydown: arrows' in js and "node.tabIndex = on ? 0 : -1" in js
    assert re.search(r"\.sm-as-ways \{[^}]*grid-auto-rows: 1fr", css)
    # The approved words.
    assert "Runs requested analyses without interpreting results. Uses fewer AI credits." in js


def test_a_map_label_is_never_cut():
    css = (STATIC / "scimapAssistant.css").read_text()
    for rule in re.findall(r"\.sm-m-text (?:strong|span) \{[^}]*\}", css):
        assert "nowrap" not in rule and "line-clamp" not in rule and "ellipsis" not in rule, rule
