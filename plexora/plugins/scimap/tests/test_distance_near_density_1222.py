"""A distance pair's tissue map has a Density layer as interaction's has (owner, 2026-12-22): the From cells whose
nearest To is within Near within (20 µm by default), counted per area. A distance itself does not add up over an
area, so the layer counts near cells; the page (scimapEmbed.js `nearCounts`) and the viewer (pairs.near_count) use
one rule."""

from __future__ import annotations

import numpy as np

from plexora.plugins.scimap.server import notebooks, overlay, pairs, views
from plexora.plugins.scimap.tests.test_distance_log import _ctx, node


def test_the_distance_tissue_map_offers_density_and_near_within():
    c = _ctx()
    cat = views.catalogue("distance", c)
    tissue = next(v for v in cat["views"] if v["id"] == "tissue")
    assert {"pair_density", "near"} <= set(tissue["controls"])
    assert "pair_density" in tissue["on_plot"]
    assert tissue["defaults"]["near"] == 20 and tissue["defaults"]["pair_density"] is False
    near = cat["controls"]["near"]
    assert near["type"] == "range" and near["requires"] == "pair_density"
    assert near["unit"] == "px", "pixels of unknown size: set in pixels"
    assert "near" in views._KEYS


def test_near_within_is_set_in_um_when_the_pixel_size_is_known():
    c = _ctx()
    assert views.near_unit(c) == "px"
    c.um_per_px = 0.65
    assert views.near_unit(c) == "µm"
    c.um_per_px, c.unit = None, "µm"
    assert views.near_unit(c) == "µm"


def test_the_pair_spec_carries_density_and_near_for_a_distance():
    c = _ctx()
    spec = views.pair_spec(c, {"pair_from": "0", "pair_to": "1", "pair_density": True, "near": 35})
    assert spec["density"] is True and spec["near"] == 35.0
    assert views.pair_spec(c, {"pair_to": "1"})["near"] == views.NEAR_DEFAULT
    assert views.near_of({"near": -3}) == views.NEAR_DEFAULT and views.near_of({"near": "x"}) == views.NEAR_DEFAULT
    # The viewer's record keeps it (notebooks._pair_request).
    assert notebooks._pair_request({"to": "1", "density": True, "near": 35})["near"] == 35.0


def test_near_count_reads_um_through_the_pixel_size():
    flag = np.array([1, 1, 1, 2, 0, 1], dtype=np.uint8)  # From, From, From, To, other, From
    value = np.array([10, 30, 31, 5, 1, np.nan], dtype=np.float32)
    arrays = {"flag": flag, "value": value}
    # Distances in µm: 20 µm keeps the first only.
    assert pairs.near_count({"unit": "µm", "um_per_unit": 1.0}, arrays, 20).tolist() == [1, 0, 0, 0, 0, 0]
    # Pixels of 0.65 µm: 20 µm is ~30.8 px, so 10 and 30 px are near, 31 is not; a To or other cell never counts.
    assert pairs.near_count({"unit": "px", "um_per_unit": 0.65}, arrays, 20).tolist() == [1, 1, 0, 0, 0, 0]
    # Pixels of unknown size: Near within is read in pixels.
    assert pairs.near_count({"unit": "px", "um_per_unit": None}, arrays, 30).tolist() == [1, 1, 0, 0, 0, 0]


def test_the_page_counts_near_cells_by_the_same_rule():
    got = node("""
        const flag = new Uint8Array([1, 1, 1, 2, 0, 1]);
        const value = new Float32Array([10, 30, 31, 5, 1, NaN]);
        console.log(JSON.stringify({
            um: Array.from(E.nearCounts({ unit: "µm", um_per_unit: 1 }, flag, value, 20)),
            px: Array.from(E.nearCounts({ unit: "px", um_per_unit: 0.65 }, flag, value, 20)),
            raw: Array.from(E.nearCounts({ unit: "px", um_per_unit: null }, flag, value, 30)),
        }));
    """)
    assert got == {"um": [1, 0, 0, 0, 0, 0], "px": [1, 1, 0, 0, 0, 0], "raw": [1, 1, 0, 0, 0, 0]}


def test_the_viewer_keeps_a_distances_density_switch(monkeypatch):
    record = {"kind": "pair", "title": "Spatial distance: every cell type \u2192 1",
              "pair": {"tool": "distance", "from": None, "to": "1", "links": True, "density": False,
                       "scale": "log", "choices": ["0", "1"], "near": 20.0}}
    monkeypatch.setattr(overlay, "get", lambda: record)
    monkeypatch.setattr(overlay, "put", lambda r: r)
    changed = overlay.change_pair({"density": True})
    assert changed["pair"]["density"] is True
    layers = overlay._pair_layers(changed, type("DS", (), {"name": "p"})())
    density = next(layer for layer in layers if layer["id"] == "density")
    assert density["on"] and "near" in density["note"].lower()
