"""The step being looked at in the image viewer, as a colouring of its cells.

A step's "view in the viewer" button records here which result to show -- a
label column, optionally narrowed to a few groups (one cluster, the cells a
lasso caught) -- and for which projects. Cell Explorer then colours by it
through the annotation seam (`Plugin.cell_annotations_factory`): this module's
`provider(ds)` serves it as the categorical annotation `scimap` over the
loaded project's rows. Nothing is written into the user's table.

The record is one small file, `scimap_root()/overlay.json`, deliberately not
per-tab or per-page: the user walks a dataset image by image with the viewer's
own Previous/Next, every step of which is a full page load, and the overlay
must still be there on the next image. It stays until the user dismisses it
in the viewer or views another step. The annotation's name never changes, so
Cell Explorer -- which keeps its colour-by across a dataset walk when the name
exists in every project -- carries it from image to image by itself; the
viewer script re-applies it when it does not.
"""

from __future__ import annotations

import json
import os
import threading
import time

import numpy as np

ANNOTATION = "scimap"
OTHER = "Other"
OTHER_COLOR = "#c9ced8"

#: The notebook's categorical palette, shared with the page (sent with the page
#: data) so a cluster is the same colour in a plot and on the tissue.
#: SCIMAP Pro's readable palettes (palette.pool: 3:1 on white and on dark, WP35);
#: only a category the notebook's map does not name falls back to it.
def _fallback():
    from plexora.plugins.scimap.server import palette

    return tuple(palette.pool()[:40])


PALETTE = _fallback()

_lock = threading.Lock()
_cache: dict = {}


def _path():
    from plexora.plugins.scimap.server import store

    return store.root() / "overlay.json"


def get() -> dict | None:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def put(record: dict) -> dict:
    record = {**record, "set_at": time.time()}
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.replace(tmp, path)
    with _lock:
        _cache.clear()
    return record


def clear() -> None:
    try:
        _path().unlink()
    except FileNotFoundError:
        pass
    with _lock:
        _cache.clear()


def public(record) -> dict | None:
    """What the viewer script needs; no file paths."""
    if not record:
        return None
    out = {k: record.get(k) for k in ("notebook_id", "cell_id", "title", "column", "projects",
                                      "context", "focus", "kind", "set_at", "selected", "data_id", "version")}
    if record.get("pair"):
        # The pair as the viewer's bar shows it, and the cell types its From and To offer.
        out["pair"] = {k: record["pair"].get(k) for k in ("tool", "from", "to", "links", "density", "scale", "choices",
                                                          "colors")}
    if record.get("polar"):
        # Cell polarization as the viewer's bar shows it (scimapViewerReturn.js polarBar).
        out["polar"] = {k: record["polar"].get(k) for k in POLAR_PUBLIC}
    return out


def change_pair(changes) -> dict | None:
    """The pair the viewer shows, changed from the viewer's own bar (`{from, to, links, density, scale}`, any of
    them): the same record, the new pair, drawn again. None when the overlay is no pair."""
    record = get()
    if not record or record.get("kind") != "pair" or not isinstance(changes, dict):
        return None
    pair = dict(record["pair"])
    choices = [str(c) for c in pair.get("choices") or []]
    for key in ("from", "to"):
        if key in changes:
            value = changes[key]
            pair[key] = str(value) if isinstance(value, str) and value in choices else None
    for key in ("links", "density"):
        if key in changes:
            pair[key] = bool(changes[key])
    if "scale" in changes:
        pair["scale"] = "log" if changes["scale"] == "log" else "linear"
    if pair.get("from") != record["pair"].get("from") or pair.get("to") != record["pair"].get("to"):
        # A colour range set for one pair says nothing about another.
        pair["range"] = None
    if pair.get("tool") not in ("interaction", "distance"):
        pair["density"] = False
    if not (pair.get("from") or pair.get("to")):
        return None
    side = lambda v: v or "every cell type"  # noqa: E731
    name = str(record.get("title") or "").split(":")[0] or "Pair"
    return put({**record, "pair": pair, "title": f"{name}: {side(pair.get('from'))} \u2192 {side(pair.get('to'))}"})


# -- Cell polarization ("See in tissue" on its heatmap, then the share button) -------------------------------------

#: What the page may know of a polarization record (no paths).
POLAR_PUBLIC = ("marker", "markers", "from", "to", "layers", "color", "scale", "opacity", "min", "choices", "towards",
                "colors", "tested")
POLAR_LAYERS = ("vectors", "heat", "both")
#: The page's colours (scimapPolar.js RDBU_R, VIRIDIS): red toward, blue away; strength light where strong.
RDBU_R = ("#053061", "#2166ac", "#4393c3", "#92c5de", "#d1e5f0", "#f7f7f7", "#fddbc7", "#f4a582", "#d6604d",
          "#b2182b", "#67001f")
VIRIDIS = ("#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89", "#35b779", "#6ece58", "#b5de2b",
           "#fde725")
NO_TARGET_COLOR = "#d9d9d9"
#: Cell Explorer colours by categories: the toward cosine or the strength in this many classes.
POLAR_CLASSES = 8
#: Slider ranges, as the notebook's (views.polar_spec).
POLAR_NUMBERS = {"scale": (1.0, 0.25, 4.0), "opacity": (0.9, 0.1, 1.0), "min": (0.0, 0.0, 1.0)}


def polar_number(key, value):
    default, lo, hi = POLAR_NUMBERS[key]
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, v)) if v == v else default


def polar_request(polar, markers, choices, tested, towards=()) -> dict | None:
    """The page's polarization state, checked against what the step measured and tested, or None. `from`: a cell
    type of `choices` (the cell labels the step split by), else all cells; `to`: one of `towards` (what the markers
    were tested toward), else the pair the step found strongest."""
    if not isinstance(polar, dict):
        return None
    markers = [str(m) for m in markers or []]
    marker = str(polar.get("marker") or "")
    if markers and marker not in markers:
        marker = markers[0]
    if not marker:
        return None
    side = lambda v, among: str(v) if tested and isinstance(v, str) and str(v) in among else None  # noqa: E731
    return {"marker": marker, "from": side(polar.get("from"), choices),
            "to": side(polar.get("to"), [str(t) for t in towards or ()]),
            "layers": polar.get("layers") if polar.get("layers") in POLAR_LAYERS else "vectors",
            "color": polar.get("color") if tested and polar.get("color") in ("toward", "strength") else
            ("toward" if tested else "strength"),
            **{k: polar_number(k, polar.get(k)) for k in POLAR_NUMBERS}}


def polar_title(name, polar) -> str:
    title = f"{name}: {polar.get('marker')}"
    if polar.get("tested"):
        title += f" → {polar.get('to') or 'its strongest pair'}"
        if polar.get("from"):
            title += f" · in {polar['from']}"
    return title


def change_polar(changes) -> dict | None:
    """Cell polarization changed from the viewer's own bar (`{marker, from, to, layers, color, scale, opacity,
    min}`, any of them): the same record, redrawn. A new marker or pair is read again (`data_at`); the layers,
    colour and sliders only restyle what is drawn. None when the overlay is no polarization."""
    record = get()
    if not record or record.get("kind") != "polar" or not isinstance(changes, dict):
        return None
    polar = dict(record["polar"])
    merged = polar_request({**polar, **changes}, polar.get("markers"), [str(c) for c in polar.get("choices") or []],
                           bool(polar.get("tested")), polar.get("towards") or ())
    if merged is None:
        return None
    if any(merged[k] != polar.get(k) for k in ("marker", "from", "to")):
        merged["data_at"] = time.time()
    polar.update(merged)
    name = str(record.get("title") or "").split(":")[0] or "Cell polarization"
    return put({**record, "polar": polar, "title": polar_title(name, polar)})


def _hex(color):
    v = int(color[1:], 16)
    return np.array([(v >> 16) & 255, (v >> 8) & 255, v & 255], dtype=float)


def ramp_color(stops, t) -> str:
    """The colour at `t` in 0..1 along `stops`, as the page's lookup table interpolates them."""
    t = min(1.0, max(0.0, float(t))) * (len(stops) - 1)
    k = min(int(t), len(stops) - 2)
    c = _hex(stops[k]) + (_hex(stops[k + 1]) - _hex(stops[k])) * (t - k)
    return "#" + "".join(f"{int(round(x)):02x}" for x in c)


def _polar_state(record, shown):
    """`(meta, arrays)` of one marker over the image values this project shows (server/polar.py), or None:
    `rows` (working-file rows that carry a vector), `u`, `v`, `strength`, `cos`, and the `targets` rows."""
    from plexora.plugins.scimap.server import polar as _polar

    spec = record.get("polar") or {}
    work, eff = spec.get("work") or {}, spec.get("effective") or {}
    meta, parts = None, []
    for image in shown:
        try:
            m, got = _polar.compute(work, eff, image, spec.get("marker"), spec.get("from"), spec.get("to"))
        except (KeyError, _polar.PolarError):
            continue
        meta = meta or m
        parts.append(got)
    if meta is None:
        return None
    arrays = {k: np.concatenate([p[k] for p in parts]) for k in ("rows", "u", "v", "strength", "cos", "targets")}
    return meta, arrays


def _polar_values(record, shown, mine):
    """One label per working-file row: the cells that carry a vector in classes of the colour shown (heatmap), or
    as one class (arrows only); the target cells; every other cell Other (left to the image)."""
    state = _polar_state(record, shown)
    if state is None:
        return None
    meta, arrays = state
    spec = record["polar"]
    n = mine.size
    values = np.full(n, OTHER, dtype=object)
    colors = {OTHER: OTHER_COLOR}
    named = {str(k): str(v) for k, v in (spec.get("colors") or {}).items()}
    rows = arrays["rows"]
    strength = np.nan_to_num(arrays["strength"], nan=0.0) / float(meta.get("strength_max") or 1.0)
    kept = strength >= float(spec.get("min") or 0.0)
    order = []
    if spec.get("layers") == "vectors":
        name = f"{spec['from']} cells" if spec.get("from") else "Cells with a vector"
        values[rows[kept]] = name
        colors[name] = named.get(spec.get("from") or "", "#94a3b8")
        order.append(name)
    elif spec.get("color") == "toward":
        edges = np.linspace(-1.0, 1.0, POLAR_CLASSES + 1)
        cos = arrays["cos"]
        for k in range(POLAR_CLASSES - 1, -1, -1):
            lo, hi = edges[k], edges[k + 1]
            word = " (toward)" if lo >= 0 else " (away)"
            name = f"{_signed(lo)} to {_signed(hi)}{word}"
            hit = kept & np.isfinite(cos) & (cos >= lo) & ((cos < hi) if k < POLAR_CLASSES - 1 else (cos <= hi))
            values[rows[hit]] = name
            colors[name] = ramp_color(RDBU_R, (lo + hi) / 4 + 0.5)
            order.append(name)
        none = "No target within reach"
        values[rows[kept & ~np.isfinite(cos)]] = none
        colors[none] = NO_TARGET_COLOR
        order.append(none)
    else:
        top = float(meta.get("strength_max") or 1.0)
        edges = np.linspace(0.0, 1.0, POLAR_CLASSES + 1)
        for k in range(POLAR_CLASSES - 1, -1, -1):
            lo, hi = edges[k], edges[k + 1]
            name = (f"Strength ≥ {lo * top:.3g}" if k == POLAR_CLASSES - 1 else
                    f"Strength {lo * top:.3g}–{hi * top:.3g}")
            hit = kept & (strength >= lo) & ((strength < hi) if k < POLAR_CLASSES - 1 else True)
            values[rows[hit]] = name
            colors[name] = ramp_color(VIRIDIS, (lo + hi) / 2)
            order.append(name)
    if spec.get("tested") and arrays["targets"].size:
        name = f"Target: {spec['to']}" if spec.get("to") else "Target cells"
        values[arrays["targets"]] = name
        colors[name] = named.get(spec.get("to") or "", "#334155")
        order.append(name)
    order.append(OTHER)
    return values, order, colors


def _signed(v):
    return ("−" if v < 0 else "+") + f"{abs(v):.2f}" if abs(v) > 1e-9 else "0"


def _polar_layers(record, ds, spec_meta) -> list:
    """The arrows, drawn by Cell Explorer over the image, styled by the bar's sliders (`style`)."""
    spec = record.get("polar") or {}
    url = (f"/plugins/scimap/api/overlay/layer/arrows?project={_quote(ds.name)}"
           f"&data_at={spec.get('data_at') or record.get('set_at')}")
    tested_toward = spec.get("color") == "toward"
    return [{"id": "arrows", "kind": "arrows", "url": url, "on": spec.get("layers") != "heat", "switch": False,
             "label": "Polarization arrows",
             "note": ("Each arrow points where the marker gathers inside the cell, with the image's typical "
                      "direction removed. Its colour is the cosine to the nearest target cell, not the tested effect."
                      if tested_toward else
                      "Each arrow points where the marker gathers inside the cell, with the image's typical "
                      "direction removed; its length is how strongly."),
             "style": {"color": spec.get("color"), "stops": list(RDBU_R if tested_toward else VIRIDIS),
                       "none": NO_TARGET_COLOR, "scale": spec.get("scale"), "opacity": spec.get("opacity"),
                       "min": spec.get("min"), **spec_meta}}]


def _polar_frame(ds, record):
    """`(float32 [x, y, u, v, cos, strength] per cell with a vector on this project, image pixels; meta)`."""
    from plexora.plugins.scimap.server import polar as _polar
    from plexora.plugins.scimap.server import results, working

    path = record["path"]
    image_col = record.get("image_column") or "imageid"
    with working.reading(path, timeout=10.0):
        images = results.obs_column(path, image_col).astype(str)
        shown = (record.get("images_by_project") or {}).get(ds.name) or [ds.name]
        mine = np.isin(images, [str(v) for v in shown])
        state = _polar_state(record, shown)
        if state is None:
            return None
        rows = _rows(ds, path, record.get("cell_column"), mine)
    xy = _table_xy(ds)
    if rows is None or xy is None:
        return None
    meta, arrays = state
    where = np.full(mine.size, -1, dtype=np.int64)
    where[np.flatnonzero(mine)] = rows
    t = where[arrays["rows"]]
    ok = (t >= 0) & (t < len(xy))
    s = np.nan_to_num(arrays["strength"][ok], nan=0.0) / float(meta.get("strength_max") or 1.0)
    out = np.column_stack([xy[t[ok]], arrays["u"][ok], arrays["v"][ok], arrays["cos"][ok], s])
    out = np.ascontiguousarray(out, dtype=np.float32)
    return out, {"typical": float(meta.get("typical") or 1.0), "spacing": _polar.spacing(out[:, :2].astype(float))
                 if len(out) > 1 else 1.0, "cells": int(len(out))}


def _polar_cached(ds, record):
    key = ("polar", ds.name, (record.get("polar") or {}).get("data_at") or record.get("set_at"), record.get("path"))
    with _lock:
        if key in _cache:
            return _cache[key]
    made = _polar_frame(ds, record)
    with _lock:
        _cache[key] = made
    return made


def polar_layer(ds) -> bytes:
    """The arrows of the polarization on screen, float32 x, y, u, v, cos, strength per cell in the loaded image's
    pixels (u, v in the measure's units; cos NaN without a target in reach; strength over the image's strong
    end). Empty when the overlay is no polarization of this project."""
    record = get()
    if not record or record.get("kind") != "polar" or ds is None or ds.name not in (record.get("projects") or []):
        return b""
    made = _polar_cached(ds, record)
    return b"" if made is None else made[0].tobytes()


def colors_for(categories) -> dict:
    return {c: PALETTE[i % len(PALETTE)] for i, c in enumerate(categories)}


def provider(ds) -> dict:
    """`{scimap: annotation}` for the loaded project, or {} when the overlay is
    not about it. Never raises: an overlay that cannot be drawn colours nothing."""
    record = get()
    if not record or ds is None or getattr(ds, "name", None) not in (record.get("projects") or []):
        return {}
    try:
        stamp = os.stat(record["path"]).st_mtime_ns
    except (OSError, KeyError):
        return {}
    key = (ds.name, record.get("set_at"), stamp)
    with _lock:
        if key in _cache:
            return _cache[key]
    from plexora.plugins.scimap.server import working

    try:
        with working.reading(record["path"], timeout=5.0):
            out = _build(ds, record, stamp)
    except TimeoutError:
        return {}  # a step is writing the file: drawn on the next request, not cached
    except Exception:  # noqa: BLE001 -- the viewer must never break on an overlay
        import logging

        logging.getLogger(__name__).debug("SCIMAP overlay not drawn", exc_info=True)
        out = {}
    with _lock:
        if len(_cache) > 16:
            _cache.clear()
        _cache[key] = out
    return out


def _build(ds, record, stamp):
    from plexora.plugins.scimap.server import results

    path = record["path"]
    image_col = record.get("image_column") or "imageid"
    cell_col = record.get("cell_column")
    images = results.obs_column(path, image_col).astype(str)
    # The rows this project's image shows (the notebook's image registry); a
    # record written before it falls back to the old rule, value = name.
    shown = (record.get("images_by_project") or {}).get(ds.name) or [ds.name]
    mine = np.isin(images, [str(v) for v in shown])
    if record.get("workspace"):
        # A record made on another file (a copy, a file prepared again) is
        # dropped, never drawn over cells it was not made on (ARCHITECTURE-14).
        from plexora.plugins.scimap.server import sharing

        if sharing.workspace_id(path) != record["workspace"]:
            return {}
    layers = None
    if record.get("kind") == "pair":
        drawn = _pair_values(record, shown, mine)
        if drawn is None:
            return {}
        values, categories, colors = drawn
        layers = _pair_layers(record, ds)
    elif record.get("kind") == "polar":
        drawn = _polar_values(record, shown, mine)
        if drawn is None:
            return {}
        values, categories, colors = drawn
        made = _polar_cached(ds, record)
        layers = _polar_layers(record, ds, made[1] if made else {})
    elif record.get("kind") == "selection":
        chosen = selected_rows(record, path, image_col, cell_col, len(images))
        if chosen is None:
            return {}
        values = np.where(chosen, "Selected", OTHER)
        categories = ["Selected", OTHER]
        colors = {"Selected": "#0284c7", OTHER: OTHER_COLOR}
    else:
        values = results.obs_column(path, record["column"]).astype(str)
        categories = results.natural(np.unique(values).tolist())
        from plexora.plugins.scimap.server import palette

        # The notebook's map, as the record carries it (WP35): the viewer shows a
        # category in the colour every plot of the notebook gives it.
        colors = {**colors_for(categories), **palette.colors(path, record["column"]),
                  **{str(k): str(v) for k, v in (record.get("colors") or {}).items()}}
        focus = [str(f) for f in record.get("focus") or []]
        if focus:
            values = np.where(np.isin(values, focus), values, OTHER)
            categories = [c for c in categories if c in focus] + [OTHER]
            colors = {**{c: colors[c] for c in categories if c != OTHER}, OTHER: OTHER_COLOR}
    rows = _rows(ds, path, cell_col, mine)
    if rows is None:
        return {}
    geometry = ds.table.geometry()
    n = geometry.height if geometry is not None else 0
    out_values = [None] * n
    for row, value in zip(rows.tolist(), values[mine].tolist()):
        if 0 <= row < n:
            out_values[row] = value
    present = [c for c in categories if c in set(v for v in out_values if v is not None)]
    return {ANNOTATION: {
        "label": f"SCIMAP · {record.get('title') or record.get('column')}",
        "values": out_values, "categories": present,
        "colors": {c: colors[c] for c in present},
        "fingerprint": f"{record.get('set_at')}|{stamp}",
        "description": "the result of a SCIMAP notebook step",
        # A pair leaves every other cell to the image, as the notebook's map does (the legend can show them).
        **({"hidden": [OTHER]} if record.get("kind") in ("pair", "polar") and OTHER in present else {}),
        **({"layers": layers} if layers else {})}}


# -- one pair of cell types (Cell-cell interaction, Spatial distance: "See in tissue", then the viewer) -----------


def _pair_state(record, shown):
    """`(meta, arrays)` of the pair over the image values this project shows (server/pairs.py), or None."""
    from plexora.plugins.scimap.server import pairs

    spec = record.get("pair") or {}
    work, eff, tool = spec.get("work") or {}, spec.get("effective") or {}, spec.get("tool")
    meta, merged, lines = None, None, []
    for image in shown:
        try:
            m, got = pairs.pair(work, eff, tool, image, spec.get("from"), spec.get("to"), lines=True)
        except (KeyError, pairs.PairError):
            continue
        if merged is None:
            meta, merged = m, {k: v.copy() for k, v in got.items() if k != "pairs"}
        else:
            hit = got["flag"] > 0
            merged["flag"] |= got["flag"]
            for k in ("count", "value", "near"):
                if k in got:
                    merged[k][hit] = got[k][hit]
        if got["pairs"].size:
            lines.append(got["pairs"].reshape(-1, 2))
    if merged is None:
        return None
    merged["pairs"] = np.concatenate(lines) if lines else np.zeros((0, 2), dtype=np.int32)
    return meta, merged


def _pair_values(record, shown, mine):
    """The pair as one label per working-file row (pairs.viewer_labels), drawn as the notebook drew it."""
    from plexora.plugins.scimap.server import embedding, pairs

    state = _pair_state(record, shown)
    if state is None:
        return None
    meta, arrays = state
    spec = record["pair"]
    cats, codes = embedding.categorical_codes(spec["work"]["path"], meta["column"])
    from plexora.plugins.scimap.server import palette

    named = {**colors_for(cats), **palette.colors(spec["work"]["path"], meta["column"]),
             **{str(k): str(v) for k, v in (record.get("colors") or {}).items()}}
    if isinstance(spec.get("range"), list) and len(spec["range"]) == 2:
        meta = {**meta, "range": [float(spec["range"][0]), float(spec["range"][1])]}
    labels, order, colors = pairs.viewer_labels(meta, arrays, cats, codes, mine, [named[c] for c in cats],
                                                scale=spec.get("scale") or "linear", stops=spec.get("stops"))
    return np.where(labels == None, OTHER, labels).astype(object), order, colors  # noqa: E711


def _pair_layers(record, ds) -> list:
    """The pair's lines and density, drawn by Cell Explorer over the image (`layers` of the annotation)."""
    spec = record.get("pair") or {}
    tool = spec.get("tool")
    stamp = record.get("set_at")
    url = lambda layer: (f"/plugins/scimap/api/overlay/layer/{layer}?project={_quote(ds.name)}"  # noqa: E731
                         f"&set_at={stamp}")
    out = []
    if spec.get("from") or spec.get("to"):
        # Switched on the viewer's pair bar (scimapViewerReturn.js), not in Cell Explorer's panel as well.
        out.append({"id": "links", "kind": "lines", "url": url("links"), "on": bool(spec.get("links")), "switch": False,
                    "label": "Neighbor links" if tool == "interaction" else "Nearest links",
                    "note": ("A line for each neighbor pair the step counted." if tool == "interaction" else
                             "A line from each cell to the nearest cell it was measured to.")})
    if tool in ("interaction", "distance") and (spec.get("from") or spec.get("to")):
        out.append({"id": "density", "kind": "density", "url": url("density"), "on": bool(spec.get("density")),
                    "switch": False,
                    "label": "Density",
                    "note": ("Neighbor pairs per area: it follows how crowded the tissue is, not chance."
                             if tool == "interaction" else
                             "Cells near the type measured to, per area: it follows how crowded the tissue is.")})
    return out


def _quote(text):
    from urllib.parse import quote

    return quote(str(text), safe="")


def pair_layer(ds, layer) -> bytes:
    """One layer of the pair on screen, in the loaded image's pixels, as float32: `links` is x0, y0, x1, y1 per
    line; `density` is x, y, count per cell with a partner. Empty when the overlay is no pair of this project."""
    from plexora.plugins.scimap.server import results, working

    record = get()
    if not record or record.get("kind") != "pair" or ds is None or ds.name not in (record.get("projects") or []):
        return b""
    path = record["path"]
    image_col = record.get("image_column") or "imageid"
    with working.reading(path, timeout=10.0):
        images = results.obs_column(path, image_col).astype(str)
        shown = (record.get("images_by_project") or {}).get(ds.name) or [ds.name]
        mine = np.isin(images, [str(v) for v in shown])
        state = _pair_state(record, shown)
        if state is None:
            return b""
        rows = _rows(ds, path, record.get("cell_column"), mine)
    if rows is None:
        return b""
    xy = _table_xy(ds)
    if xy is None:
        return b""
    # Working-file row -> the loaded table's row (-1: not there).
    where = np.full(mine.size, -1, dtype=np.int64)
    where[np.flatnonzero(mine)] = rows
    meta, arrays = state
    if layer == "density" and meta.get("tool") == "distance" and "value" in arrays:
        # A distance's density: its near cells (owner, 2026-12-22), the page's own rule (pairs.near_count).
        from plexora.plugins.scimap.server import pairs as _pairs, views as _views

        arrays = {**arrays, "count": _pairs.near_count(meta, arrays, _views.near_of(record.get("pair")))}
    if layer == "links":
        pairs = arrays["pairs"]
        if not len(pairs):
            return b""
        i, j = where[pairs[:, 0]], where[pairs[:, 1]]
        ok = (i >= 0) & (j >= 0) & (i < len(xy)) & (j < len(xy))
        out = np.concatenate([xy[i[ok]], xy[j[ok]]], axis=1)
        return np.ascontiguousarray(out, dtype=np.float32).tobytes()
    if layer == "density":
        count = arrays.get("count")
        if count is None:
            return b""
        r = np.flatnonzero((count > 0) & (where >= 0))
        t = where[r]
        ok = t < len(xy)
        out = np.column_stack([xy[t[ok]], count[r[ok]].astype(np.float32)])
        return np.ascontiguousarray(out, dtype=np.float32).tobytes()
    return b""


def _table_xy(ds):
    """The loaded table's x, y per row (image pixels: where the viewer draws each cell), or None."""
    geometry = ds.table.geometry()
    if geometry is None:
        return None
    schema = getattr(ds, "schema", None)
    names = [getattr(schema, "x", None), getattr(schema, "y", None)]
    if not all(n in geometry.columns for n in names):
        names = next(([x, y] for x, y in (("x", "y"), ("X_centroid", "Y_centroid")) if x in geometry.columns
                      and y in geometry.columns), None)
        if names is None:
            return None
    return np.column_stack([geometry[names[0]].cast(float).to_numpy(), geometry[names[1]].cast(float).to_numpy()])


def identity_keys(images, ids) -> np.ndarray:
    """One text key per cell: its image and its cell id."""
    return np.char.add(np.char.add(np.asarray(_as_text(np.asarray(images)), dtype=str), "\x1f"),
                       np.asarray(_as_text(np.asarray(ids)), dtype=str))


def save_selection(dest, path, image_col, cell_col, rows) -> str:
    """Keep a selection by cell identity (image + cell id), not by row: a
    file prepared again, or another notebook's copy, may order its rows
    differently (ARCHITECTURE-14, QA-STATE-13). Returns the file written."""
    from plexora.plugins.scimap.server import results

    rows = np.asarray(rows, dtype=int)
    images = results.obs_column(path, image_col)[rows] if rows.size else np.asarray([], dtype=str)
    ids = (results.obs_column(path, cell_col)[rows] if cell_col and rows.size else
           (rows.astype(str) if not cell_col else np.asarray([], dtype=str)))
    np.savez(dest, images=np.asarray(_as_text(np.asarray(images)), dtype=str),
             ids=np.asarray(_as_text(np.asarray(ids)), dtype=str), by="identity" if cell_col else "row")
    return str(dest)


def selected_rows(record, path, image_col, cell_col, n):
    """The rows of the file at `path` a selection record chose, or None."""
    from plexora.plugins.scimap.server import results

    chosen = np.zeros(n, dtype=bool)
    if record.get("selection_ids"):
        try:
            saved = np.load(record["selection_ids"], allow_pickle=False)
        except (OSError, ValueError):
            return None
        if str(saved["by"]) == "identity" and cell_col:
            here = identity_keys(results.obs_column(path, image_col), results.obs_column(path, cell_col))
            return np.isin(here, identity_keys(saved["images"], saved["ids"]))
        rows = saved["ids"].astype(int)
    else:
        try:
            rows = np.load(record["selection"])
        except (OSError, KeyError, ValueError):
            return None
    try:
        chosen[rows] = True
    except IndexError:
        return None
    return chosen


def _rows(ds, path, cell_col, mine):
    """The loaded table's row of each of this project's working-file cells."""
    import pandas as pd

    from plexora.plugins.scimap.server import results

    geometry = ds.table.geometry()
    if geometry is None:
        return None
    id_role = getattr(getattr(ds, "schema", None), "cell_id", None)
    count = int(mine.sum())
    if cell_col and id_role and id_role in geometry.columns:
        try:
            theirs = results.obs_column(path, cell_col)[mine]
        except KeyError:
            theirs = None
        if theirs is not None:
            loaded = pd.Index(_as_text(geometry[id_role].to_numpy()))
            if loaded.is_unique:
                return loaded.get_indexer(_as_text(np.asarray(theirs)))
            first = pd.Series(np.arange(len(loaded))).groupby(loaded.values).first()
            return first.reindex(_as_text(np.asarray(theirs))).fillna(-1).astype(int).to_numpy()
    if count == geometry.height:
        return np.arange(count)
    return None


def _as_text(values):
    """Ids compared as text, with integral floats written as integers (a CSV
    read as float gives 12.0 where the mask says 12)."""
    out = []
    for v in values.tolist():
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        out.append(str(v))
    return out
