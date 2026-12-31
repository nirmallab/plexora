"""WP20 (owner request 2026-11-30): the Gate (data) biplot opens on a pair the marker graph says never overlaps.

"In gate on data, use biocognia-markers if there are matches to set pairs upfront in the biplot, generally
anti-correlated markers." The pairs are SCIMAP Pro's (`catalog.dataset.gatePairs`); Plexora sends them through the step's
setup, and the page picks the second marker from them. Tests are named after the request (OWNER_REQ_WP20).
"""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import gatestep, install, notebooks

STATIC = Path(__file__).resolve().parents[1] / "static"
PANEL = ["DNA1", "CD3", "CD4", "CD8", "CD20", "PANCK", "KI67"]
WORK = {"path": "unused.h5ad", "markers": PANEL, "layers": ["raw", "X"], "images": ["imgA"],
        "image_column": "imageid", "x_logged": True}


def _setup(monkeypatch, document):
    monkeypatch.setattr(notebooks, "_embedding_work", lambda nb, *_a: (document, dict(WORK)))
    monkeypatch.setattr(notebooks, "_reading", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(gatestep, "_images", lambda d, w: [{"name": "imgA", "project": "imgA"}])
    monkeypatch.setattr(gatestep, "_viewer_state", lambda project: {"status": {}, "revision": "r1"})
    monkeypatch.setattr(gatestep, "_copy", lambda path, *a: None)
    monkeypatch.setattr(gatestep, "_stored", lambda *a: ({}, ""))
    return gatestep.setup("nb")


def test_OWNER_REQ_WP20_setup_carries_the_marker_graph_pairs(monkeypatch):
    if not install.supports("gate_pairs"):
        pytest.skip("this SCIMAP Pro has no catalog.dataset.gatePairs")
    setup = _setup(monkeypatch, {"cells": []})
    pairs = setup["pairs"]
    assert pairs["CD3"][0]["b"] == "CD20" and pairs["CD20"][0]["b"] == "CD3"
    assert pairs["CD4"][0]["b"] == "CD8"
    assert pairs["CD3"][0]["why"] == "T cells and B cells don't overlap"
    assert pairs["CD3"][0]["source"] == "marker graph"
    assert "DNA1" not in pairs and "KI67" not in pairs
    for rows in pairs.values():
        assert all(row["b"] in PANEL for row in rows)


def test_OWNER_REQ_WP20_the_cell_types_matches_are_used(monkeypatch):
    if not install.supports("gate_pairs"):
        pytest.skip("this SCIMAP Pro has no catalog.dataset.gatePairs")
    document = {"cells": [{"tool": "celltypes", "params": {"matches": {"CD20": "not", "CD3": "m:cd3"}}}]}
    pairs = _setup(monkeypatch, document)["pairs"]
    assert "CD20" not in pairs
    assert all(row["b"] != "CD20" for rows in pairs.values() for row in rows)


def test_OWNER_REQ_WP20_no_gate_pairs_in_scimap_pro_keeps_the_old_setup(monkeypatch):
    monkeypatch.setattr(install, "supports", lambda feature: feature != "gate_pairs")
    setup = _setup(monkeypatch, {"cells": []})
    assert setup["pairs"] == {}
    assert setup["markers"] == PANEL


def test_OWNER_REQ_WP20_a_failing_graph_is_no_pairs(monkeypatch):
    from plexora.plugins.scimap.server import adapter

    class Broken:
        class ai:  # noqa: N801
            @staticmethod
            def gatePairs(*a, **k):
                raise RuntimeError("graph unreadable")

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(adapter, "scimappro", lambda: Broken)
    assert gatestep.pairs({}, PANEL) == {}


# -- the page: the second marker follows X ---------------------------------------------------------------------------

_HARNESS = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} } };
global.document = { getElementById() { return null; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const P = window.ScimapGate.pairs;
const cases = JSON.parse(process.argv[2]);
const out = cases.map(([fn, ...args]) => P[fn](...args));
process.stdout.write(JSON.stringify(out));
"""


def _page(*cases):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapGate.js"), json.dumps(list(cases))],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


SETUP = {"markers": ["DNA1", "CD3", "CD20", "CD4", "CD8", "PANCK"], "stored": {},
         "pairs": {"CD3": [{"a": "CD3", "b": "CD20", "why": "T cells and B cells don't overlap", "confidence": "strong"},
                           {"a": "CD3", "b": "PANCK", "why": "x", "confidence": "strong"}],
                   "CD4": [{"a": "CD4", "b": "CD8", "why": "y", "confidence": "moderate"}],
                   "CD20": [{"a": "CD20", "b": "CD3", "why": "z", "confidence": "strong"}]}}


def test_OWNER_REQ_WP20_default_second_marker_is_xs_partner_and_follows_x():
    opening, follow, keep = _page(
        ["openingB", SETUP, {"marker": "CD3", "markerB": None, "markerBHand": False}],
        ["followB", SETUP, {"marker": "CD4", "markerB": "CD20", "markerBHand": False}],
        ["followB", SETUP, {"marker": "PANCK", "markerB": "CD20", "markerBHand": False}])
    assert opening == {"markerB": "CD20", "hand": False}
    assert follow == "CD8", "X moved to CD4: its partner"
    assert keep == "CD20", "X has no partner: the second marker stays"


def test_OWNER_REQ_WP20_a_hand_picked_second_marker_is_kept():
    opening, follow, invalid = _page(
        ["openingB", SETUP, {"marker": "CD3", "markerB": "CD4", "markerBHand": True}],
        ["followB", SETUP, {"marker": "CD4", "markerB": "PANCK", "markerBHand": True}],
        ["openingB", SETUP, {"marker": "CD3", "markerB": "CD3", "markerBHand": True}])
    assert opening == {"markerB": "CD4", "hand": True}
    assert follow == "PANCK"
    assert invalid == {"markerB": "CD20", "hand": False}, "a second marker equal to X was never a choice"


def test_OWNER_REQ_WP20_no_pairs_keeps_the_old_default():
    bare = {**SETUP, "pairs": {}}
    gated = {**bare, "stored": {"CD8": {"imgA": 1.0}}}
    first, second, follow = _page(
        ["openingB", bare, {"marker": "CD3", "markerB": None, "markerBHand": False}],
        ["openingB", gated, {"marker": "CD3", "markerB": None, "markerBHand": False}],
        ["followB", bare, {"marker": "CD4", "markerB": "CD20", "markerBHand": False}])
    assert first == {"markerB": "CD20", "hand": False}, "the first marker that is not X or a nuclear stain"
    assert second == {"markerB": "CD8", "hand": False}, "a gated marker first"
    assert follow == "CD20"


def test_OWNER_REQ_WP20_the_y_list_puts_partners_first_under_a_heading():
    items, plain, pair, none = _page(
        ["yItems", SETUP, {"marker": "CD3"}],
        ["yItems", SETUP, {"marker": "PANCK"}],
        ["pairOf", SETUP, "CD20", "CD3"],
        ["pairOf", SETUP, "CD3", "CD4"])
    assert [it["value"] for it in items[:2]] == ["CD20", "PANCK"]
    assert {it["group"] for it in items[:2]} == {"Usually separate from CD3"}
    assert all(it["group"] == "Other markers" for it in items[2:]) and "CD3" not in [it["value"] for it in items]
    assert plain == ["DNA1", "CD3", "CD20", "CD4", "CD8"], "no partners: the plain list"
    assert pair["why"] == "z" and none is None


def test_OWNER_REQ_WP20_the_biplot_relation_chip_and_the_both_positive_note_are_in_the_page():
    js = (STATIC / "scimapGate.js").read_text(encoding="utf-8")
    # Owner, 2026-12-05: the sentence under the biplot made the two plots' heights differ. The relation
    # is one word on the biplot's head; the both-positive share joins it (amber), its words in the tooltip.
    assert "positives should sit in two corners" not in js
    assert 'h("span.sm-gate-rel"' in js and '"Exclusive"' in js and '"Co-expressed"' in js
    assert " are positive for both: check the gates or segmentation." in js
    assert ". Computed: " in js
    assert '"markerBHand"' in js, "the hand-picked flag is saved with the step"
    ui = (STATIC / "scimapUi.js").read_text(encoding="utf-8")
    assert "sm-ui-pop-group" in ui


def test_OWNER_REQ_WP20_sidebar_foot_reads_powered_by_scimap_pro():
    js = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert 'h("span.sm-brand-by", null, "Powered by")' in js
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    assert ".sm-side-foot .sm-brand-by" in css
