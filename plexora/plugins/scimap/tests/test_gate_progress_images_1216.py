"""The viewer route's gate count across images and pieces (owner 2026-12-16).

Gates set on one image of two (its pieces included) left every marker "not gated everywhere": the card said
"0 of 4 markers gated" beside "You already set gates in the viewer". With several images or pieces it now
counts the gates left to set, one per channel on each: "4/16 channels need gating across 4 tissue pieces"
(gates.progress, workflow._found).
"""

from __future__ import annotations

from plexora.plugins.scimap.server import gates, workflow

A, B = "img_a", "img_b"
PIECES = {f"{A}_s1": A, f"{A}_s2": A, f"{B}_s1": B, f"{B}_s2": B}
MARKERS = ["MHCII", "GL7", "CD11C", "Ly6G"]


def _status(gated):
    """`gated`: the (piece, marker) pairs with a gate; every other pair is missing."""
    return {m: {"gated": [p for p in PIECES if (p, m) in gated], "missing": [p for p in PIECES if (p, m) not in gated]}
            for m in MARKERS}


def _progress(gated):
    work = {"markers": MARKERS, "image_pieces": PIECES}
    return gates.progress({"cells": [], "working": work}, work, status=_status(gated))


class _Ctx:
    def __init__(self, made):
        self.made = made

    def gate_progress(self):
        return self.made


def _found(made):
    return workflow._found([{"id": "viewer", "done": True, "route": {}}], _Ctx(made))


def test_the_gates_left_are_counted_per_channel_and_piece():
    gated = {(p, m) for p in (f"{A}_s1", f"{A}_s2") for m in MARKERS} | {(f"{B}_s1", "MHCII"), (f"{B}_s1", "GL7")}
    made = _progress(gated)
    assert made["text"] == "6/16 channels need gating across 4 tissue pieces"
    assert made["started"] and not made["done"] and made["pairs"]["open"] == [B]
    found = _found(made)
    assert found["text"] == "Gates set · 6/16 channels need gating across 4 tissue pieces"
    assert found["note"] == "You already set gates in the viewer; 6/16 channels need gating across 4 tissue pieces."


def test_every_gate_set_says_the_marker_count():
    made = _progress({(p, m) for p in PIECES for m in MARKERS})
    assert made["done"] and made["text"] == "4 of 4 markers gated"


def test_images_not_split_are_called_images():
    status = {m: {"gated": ["one"], "missing": ["two"]} for m in MARKERS}
    work = {"markers": MARKERS}
    made = gates.progress({"cells": [], "working": work}, work, status=status)
    assert made["text"] == "4/8 channels need gating across 2 images"


def test_one_project_keeps_the_marker_count():
    status = {m: {"gated": ["one"] if m != "GL7" else [], "missing": [] if m != "GL7" else ["one"]} for m in MARKERS}
    work = {"markers": MARKERS}
    made = gates.progress({"cells": [], "working": work}, work, status=status)
    assert made["text"] == "3 of 4 markers gated"
