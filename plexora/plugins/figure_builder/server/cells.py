"""The cells a panel was captured with, drawn into its export at print size.

A panel records how its cells were shown -- core's cell layers in stacking
order, each with its mode (Outlines, Filled, Centroids) and opacity
(`scene.core_overlays.cell_layers`), and the state of the plugin that coloured
each one (`scene.plugins`). An export draws them here from that record, server
side and at the resolution the page asks for, so outlines are crisp at 300 DPI
rather than an enlarged screenshot of the viewer's canvas.

Who does what, so neither plugin imports the other:

* the COLOURS are the owning plugin's: Figure Builder asks for them by the
  layer's name (`plexora.api.plugin.cell_colours_for`, the plugin's
  `cell_colours_factory`), handing over the state the plugin recorded, and
  gets a colour per cell id back. A layer whose plugin is not in this build,
  or declares no colours (Thresholding, today), is not drawn and is reported
  as missing exactly as before;
* the GEOMETRY is core's, drawn the way the viewer draws it
  (client/src/js/views/labelTile.js, imageViewer.drawCentroids): boundary
  pixels where a labelled pixel has a differently-labelled 8-neighbour, the
  whole cell when filled, dots at the table's centroids; each layer at its
  recorded opacity, masks bottom-first and dots over every mask.

Core's own display -- white outlines or fill, yellow dots, drawn while no
plugin has registered a layer -- is drawn too when the scene recorded it
(`core_overlays.cell_display`, scenes captured from 2026-12-21 on) and nothing
limited which cells it showed. A gate, a selection or "only cells in the
table" did limit it (`filtered`), and that subset is not in the record, so the
display is then reported as missing instead of drawing cells that were not on
screen.

**Nothing here goes through `data_model`**, for render.py's reason: the table is
read through an `AgentSession`, which takes the viewer's own copy when it is
the same table and otherwise reads its own, and the mask through core's mask
provider, so an export never swaps the project on the user's screen. A table
or mask on a data node is read from the node; one that cannot be read leaves
that layer undrawn and named in the report with the reason, and the panel
still exports.

## Resolution

Labels are read at the pyramid level the channels were read at (the mask's own
level index is offset by its scale, as the agent's render does), then
resampled NEAREST-neighbour -- never interpolated -- to the raster the overlay
is drawn on, and the boundary is found there. So an outline is
`outline_radius(dpi)` export pixels inside each cell's edge (two cells meeting
draw a line twice that), about 0.08 mm a side whatever the DPI: one pixel at
300 DPI, two at 600. The viewer's small-cell rule (cells so small on screen that
only a fill reads) is applied at the size the panel occupies on paper,
measured in 96-DPI screen pixels, so a field the viewer filled because its
cells were dots is filled here too. Centroid dots follow `drawCentroids`'
radius rule, in screen pixels of a 96-DPI screen showing the panel at its
printed size.
"""

from __future__ import annotations

import json
import math

import numpy as np

#: The modes core draws a cell layer in (imageViewer.js).
MASK_MODES = ("outlines", "filled")
MODES = MASK_MODES + ("centroids",)

#: The name core's own display is reported under.
CORE_DISPLAY = "cell display"

#: ImageViewer.DEFAULT_CELL_LAYER_OPACITY, for a layer recorded without one.
DEFAULT_LAYER_OPACITY = 0.7

#: renderLabelTile's plain layer: white at alpha 220.
CORE_RGBA = (255, 255, 255, 220)

#: drawCentroids: "#ffdd55" with a black rim at 0.8, the layer at 0.9.
CORE_DOT = (0xff, 0xdd, 0x55)
DOT_ALPHA = 0.9
DOT_RIM = (0, 0, 0, 204)
DOT_RIM_SCREEN_PX = 1.6

#: labelTile.js's SMALL_CELL_TINT.
SMALL_CELL_TINT = 0.45

#: The screen the viewer's pixel rules are measured on.
SCREEN_DPI = 96.0

#: Past this, a dense id -> colour table is not worth allocating
#: (cellExplorerColors.js's DENSE_MAX_ID); ids are binary-searched instead.
DENSE_MAX_ID = 8_000_000


def outline_radius(dpi) -> int:
    """Boundary width in export pixels, inward from a cell's edge."""
    return max(1, int(round(float(dpi or 300) / 300.0)))


# -- what the panel shows ------------------------------------------------


def wanted(scene):
    """The cell layers the panel showed, bottom of the stack first:
    `{name, mode, opacity, core, filtered}`. [] when the cells were hidden."""
    core = scene.get("core_overlays") or {}
    if core.get("cells_muted"):
        return []
    layers = core.get("cell_layers") or []
    out = []
    for layer in sorted(layers, key=lambda entry: entry.get("z") or 0):
        if not layer.get("visible") or layer.get("mode") not in MODES:
            continue
        opacity = layer.get("opacity")
        out.append({"name": layer.get("name") or "", "mode": layer["mode"],
                    "opacity": float(DEFAULT_LAYER_OPACITY if opacity is None else opacity),
                    "core": False, "filtered": False})
    display = core.get("cell_display")
    if not layers and isinstance(display, dict) and display.get("mode") in MODES:
        opacity = display.get("opacity")
        out.append({"name": CORE_DISPLAY, "mode": display["mode"],
                    "opacity": float(1.0 if opacity is None else opacity),
                    "core": True, "filtered": bool(display.get("filtered"))})
    return out


def plan(scene, providers=None):
    """`(drawable, missing)`: the layers an export can draw, bottom first, and
    the names of those it cannot -- decided from the scene and this build's
    plugins alone, without reading a pixel or a row.

    `providers` caches `cell_colours_for` per name across one export."""
    drawable, missing = [], []
    plugins = scene.get("plugins") or {}
    for layer in wanted(scene):
        if layer["core"]:
            (missing.append(layer["name"]) if layer["filtered"] else drawable.append(layer))
            continue
        name = layer["name"]
        provider = _provider(name, providers)
        if provider is None or name not in plugins:
            missing.append(name)
            continue
        drawable.append({**layer, "provider": provider,
                         "state": (plugins[name] or {}).get("state") or {}})
    return drawable, missing


def _provider(name, providers):
    from plexora.api.plugin import cell_colours_for

    if providers is None:
        return cell_colours_for(name)
    if name not in providers:
        providers[name] = cell_colours_for(name)
    return providers[name]


# -- reading, off the user's session --------------------------------------


class CellReader:
    """The tables, masks and colours one export reads, held across its panels.

    A figure is routinely several panels of one slide in one colouring: the
    table is read once and each colouring computed once.
    """

    def __init__(self):
        self._session = None
        self._colours = {}
        self.providers = {}

    def _agent_session(self):
        if self._session is None:
            from plexora.agent.session import AgentSession

            self._session = AgentSession(table_limit=2)
        return self._session

    def data(self, datasource, table=True):
        """Handles whose table reads go to this reader's copy, never to
        `data_model`; `table=False` for the image and mask only."""
        session = self._agent_session()
        return session.data(datasource) if table else session.image_data(datasource)

    def colours(self, datasource, layer, ds):
        key = (datasource, layer["name"], json.dumps(layer["state"], sort_keys=True,
                                                    default=str))
        if key not in self._colours:
            self._colours[key] = layer["provider"](ds, layer["state"])
        return self._colours[key]

    def close(self):
        if self._session is not None:
            self._session.invalidate()
        self._session = None
        self._colours.clear()


# -- drawing -------------------------------------------------------------


def draw(rgb, scene, datasource, *, level, box, dpi, reader, drawable=None):
    """Draw `scene`'s cell layers over `rgb`, in place.

    `rgb` is (H, W, 3) uint8 showing `box` -- (x0, y0, x1, y1) in `level`'s
    pixels -- stretched to H x W. Returns `{drawn: [{name, mode, opacity}],
    failed: {name: reason}, notes: [str]}`; a layer that cannot be drawn is
    left out of the picture and named in `failed`, and never stops the export.
    """
    if drawable is None:
        drawable, _ = plan(scene, reader.providers)
    out = {"drawn": [], "failed": {}, "notes": []}
    if not drawable:
        return out

    height, width = rgb.shape[:2]
    divisor = 2 ** level
    fullres = tuple(value * divisor for value in box)
    needs_table = any(not layer["core"] or layer["mode"] == "centroids" for layer in drawable)
    try:
        ds = reader.data(datasource, table=needs_table)
    except Exception as exc:  # noqa: BLE001 -- said per layer, below
        for layer in drawable:
            out["failed"][layer["name"]] = f"the project could not be read ({_short(exc)})"
        return out

    labels = None
    labels_error = None
    canvas = rgb.astype(np.float32)
    masks = [layer for layer in drawable if layer["mode"] in MASK_MODES]
    dots = [layer for layer in drawable if layer["mode"] == "centroids"]
    for layer in masks + dots:
        name = layer["name"]
        try:
            ids, rgba = _layer_colours(reader, datasource, layer, ds, out["notes"])
        except Exception as exc:  # noqa: BLE001
            out["failed"][name] = f"its colours could not be computed ({_short(exc)})"
            continue
        if layer["mode"] in MASK_MODES:
            if labels is None and labels_error is None:
                try:
                    labels, stored = _labels(ds, level, box, (width, height))
                except Exception as exc:  # noqa: BLE001
                    labels_error = _short(exc)
            if labels is None:
                out["failed"][name] = f"the segmentation mask could not be read ({labels_error})"
                continue
            _paint_mask(canvas, labels, ids, rgba, layer, stored, dpi)
        else:
            try:
                points = _centroids(ds, fullres)
            except Exception as exc:  # noqa: BLE001
                out["failed"][name] = f"the cell centroids could not be read ({_short(exc)})"
                continue
            if points is None:
                out["failed"][name] = "the cell table has no coordinates"
                continue
            canvas = _paint_dots(canvas, points, ids, rgba, layer, fullres, dpi)
        out["drawn"].append({"name": name, "mode": layer["mode"],
                             "opacity": round(layer["opacity"], 3)})
    rgb[...] = np.clip(np.rint(canvas), 0, 255).astype(np.uint8)
    return out


def _short(exc):
    text = str(exc) or type(exc).__name__
    return text if len(text) <= 160 else text[:157] + "..."


def _layer_colours(reader, datasource, layer, ds, notes):
    """(ids, rgba) for a layer, or (None, None) for core's plain colour."""
    if layer["core"]:
        return None, None
    found = reader.colours(datasource, layer, ds)
    if not found:
        return np.empty(0, np.uint32), np.empty((0, 4), np.uint8)
    for note in found.get("notes") or []:
        line = f"{layer['name']}: {note}"
        if line not in notes:
            notes.append(line)
    ids = np.asarray(found["ids"]).astype(np.uint32, copy=False).reshape(-1)
    rgba = np.asarray(found["rgba"], dtype=np.uint8).reshape(-1, 4)
    if ids.size != rgba.shape[0]:
        raise ValueError("the plugin answered a different number of ids and colours")
    return ids, rgba


def lookup(labels, ids, rgba, *, background=True):
    """(H, W, 4) uint8: each pixel's cell's colour; alpha 0 for a label with no
    colour and, with `background`, for label 0 (a mask's background). `ids`/
    `rgba` None means core's white."""
    labels = np.asarray(labels)
    if ids is None:
        out = np.zeros(labels.shape + (4,), dtype=np.uint8)
        out[labels != 0] = CORE_RGBA
        return out
    if not ids.size:
        return np.zeros(labels.shape + (4,), dtype=np.uint8)
    top = int(ids.max())
    if top <= DENSE_MAX_ID:
        table = np.zeros((top + 2, 4), dtype=np.uint8)
        table[ids] = rgba
        if background:
            table[0] = 0
        # Past the table's last id: the extra, transparent row.
        index = np.minimum(labels.astype(np.int64, copy=False), top + 1)
        return table[index]
    order = np.argsort(ids, kind="stable")
    sorted_ids = ids[order]
    position = np.clip(np.searchsorted(sorted_ids, labels), 0, sorted_ids.size - 1)
    found = sorted_ids[position] == labels
    if background:
        found &= labels != 0
    out = rgba[order][position]
    out[~found] = 0
    return out


def _labels(ds, level, box, size):
    """(labels at `size`, stored mode) for `box` at the channels' `level`."""
    from plexora.server.utils.label_overlay import resize_labels_nearest

    seg = ds.segmentation
    if not seg.available:
        raise LookupError("the project has no segmentation mask")
    record = ds.project
    provider = seg.provider()
    try:
        labels = provider.read_region(level + record.segmentation.extra_levels,
                                      tuple(int(v) for v in box))
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()
    labels = np.asarray(labels).astype(np.uint32, copy=False)
    want_h = int(box[3]) - int(box[1])
    want_w = int(box[2]) - int(box[0])
    if labels.shape != (want_h, want_w):
        # A node answering for the part that exists: padded as a local read is.
        padded = np.zeros((want_h, want_w), dtype=np.uint32)
        padded[:min(want_h, labels.shape[0]), :min(want_w, labels.shape[1])] = \
            labels[:want_h, :want_w]
        labels = padded
    return resize_labels_nearest(labels, size[0], size[1]), _stored_mode(record)


def _stored_mode(record):
    """"filled" when the mask holds whole cells, "outlines" when it was built
    with its boundaries baked in (data_model.segmentation_mode's rule)."""
    from plexora.server.utils import segmentation_pyramid as pyramid

    mode = record.segmentation.mode
    if mode in (pyramid.MODE_FILLED, pyramid.MODE_OUTLINES):
        return mode
    derived = record.segmentation.derived
    if derived and record.resources.get("segmentation") is None:
        try:
            if pyramid.generated_mask_kind(derived) == pyramid.MODE_OUTLINES:
                return pyramid.MODE_OUTLINES
        except Exception:  # noqa: BLE001 -- unreadable here means read as filled
            pass
    return pyramid.DEFAULT_MODE


def _paint_mask(canvas, labels, ids, rgba, layer, stored, dpi):
    """One mask layer over `canvas` (float32 RGB), as renderLabelTile and the
    layer's composite opacity draw it."""
    from plexora.server.utils.label_overlay import (boundary_mask, resize_labels_nearest,
                                                    small_cell_weight)

    colours = lookup(labels, ids, rgba)
    alpha = colours[..., 3].astype(np.float32) / 255.0
    if not alpha.any():
        return
    if stored == "outlines":
        # Every labelled pixel of a mask built as outlines IS outline, and
        # there is nothing inside to fill (labelTile.js: fillMode needs whole
        # labels), so both modes draw what is there.
        weight = alpha
    elif layer["mode"] == "filled":
        weight = alpha
    else:
        edge = boundary_mask(labels, outline_radius(dpi))
        height, width = labels.shape
        scale = SCREEN_DPI / float(dpi or 300)
        screen = resize_labels_nearest(labels, max(1, int(round(width * scale))),
                                       max(1, int(round(height * scale))))
        fill = small_cell_weight(screen)
        tint = alpha * SMALL_CELL_TINT * fill
        weight = np.where(edge, np.maximum(tint, alpha * (1.0 - fill)), tint)
    weight = weight * float(layer["opacity"])
    where = weight > 0
    if not where.any():
        return
    w = weight[where][:, None]
    canvas[where] = canvas[where] * (1.0 - w) + colours[where][:, :3].astype(np.float32) * w


def _centroids(ds, fullres):
    """(ids, xs, ys) of the table's cells inside `fullres`, padded so a dot
    straddling the edge is drawn; None without coordinates."""
    from plexora.server.utils.label_overlay import cell_ids

    schema = ds.schema
    frame = ds.table.geometry()
    if frame is None or not schema or not schema.x or not schema.y \
            or schema.x not in frame.columns or schema.y not in frame.columns:
        return None
    ids, keep = cell_ids(frame, schema.cell_id)
    xs = frame[schema.x].to_numpy().astype(np.float64)[keep]
    ys = frame[schema.y].to_numpy().astype(np.float64)[keep]
    margin = 0.05 * max(fullres[2] - fullres[0], fullres[3] - fullres[1])
    inside = ((xs >= fullres[0] - margin) & (xs < fullres[2] + margin)
              & (ys >= fullres[1] - margin) & (ys < fullres[3] + margin))
    return ids[inside], xs[inside], ys[inside]


def dot_radius(width_px, fullres_width, dpi):
    """A centroid's radius in export pixels: `getCentroidScreenRadius` for a
    96-DPI screen showing the panel at its printed size, in export pixels."""
    scale = SCREEN_DPI / float(dpi or 300)
    zoom = max(1e-6, width_px * scale / max(1e-9, fullres_width))
    overview = max(0.0, math.log2(1.0 / zoom))
    screen = max(2.5, min(7.0, 3.5 + overview * 0.8))
    return screen / scale


def _paint_dots(canvas, points, ids, rgba, layer, fullres, dpi):
    from PIL import Image, ImageDraw

    cell, xs, ys = points
    height, width = canvas.shape[:2]
    if ids is None:
        colours = np.tile(np.array([*CORE_DOT, 255], dtype=np.uint8), (cell.size, 1))
    else:
        colours = lookup(cell, ids, rgba, background=False)
    shown = colours[:, 3] > 0
    if not shown.any():
        return canvas
    sx = width / max(1e-9, fullres[2] - fullres[0])
    sy = height / max(1e-9, fullres[3] - fullres[1])
    radius = dot_radius(width, fullres[2] - fullres[0], dpi)
    rim = max(1, int(round(DOT_RIM_SCREEN_PX * float(dpi or 300) / SCREEN_DPI)))

    layer_image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pen = ImageDraw.Draw(layer_image)
    for x, y, colour in zip(((xs[shown] - fullres[0]) * sx).tolist(),
                            ((ys[shown] - fullres[1]) * sy).tolist(),
                            colours[shown, :3].tolist()):
        pen.ellipse((x - radius, y - radius, x + radius, y + radius),
                    fill=(*colour, 255), outline=DOT_RIM, width=rim)
    drawn = np.asarray(layer_image, dtype=np.float32)
    weight = drawn[..., 3:4] / 255.0 * DOT_ALPHA * float(layer["opacity"])
    return canvas * (1.0 - weight) + drawn[..., :3] * weight
