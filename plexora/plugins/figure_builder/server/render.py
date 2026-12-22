"""Re-rendering a captured panel from the source pixels.

This is the half of the product claim that the preview raster is not. A panel
captured at 300 screen pixels exports at whatever the page size and the DPI ask
for -- two thousand, four thousand -- because the scene records the region in
full-resolution image coordinates and the windows in raw units, and both survive
the screen they were chosen on.

**Nothing here goes through `data_model`.** That module holds ONE loaded
datasource behind a lock, and it is the one the user is looking at; a render
that called `load_datasource` would evict their session to draw a figure, and a
figure spanning four images would evict it four times. Reading the file directly
is what makes exporting a multi-image figure possible at all.

## The compositing, and why it looks like this

It is the numpy transcription of `client/src/shaders/frag.glsl` plus the
`lighter` blend `viewerManager.js` composites channels with. Per channel:

    t   = clip((raw - lo) / (hi - lo), 0, 1)      # the shader's range_clamp
    rgb = colour * t * ALPHA                      # u_tile_color * pixel_val
    accumulate, then clip                         # canvas "lighter"

Written out rather than approximated because an export that does not match what
the user was looking at is worse than no export: they chose those windows by
eye, against that arithmetic.

## Cells, and what this does NOT re-render

The cell layers a panel was captured with -- core's Outlines, Filled and
Centroids, coloured by the plugin that owns each layer (Cell Explorer's
phenotype map) or core's plain white -- ARE drawn, at export resolution, by
`cells.py`: the owning plugin rebuilds a colour per cell from the state it
recorded (`Plugin.cell_colours_factory`, asked by name, so a build without it
still exports), and the mask and centroids are read here, off the user's
session. Upright panels draw them on the raster after it is resized to the
page's pixels, so outlines are computed at print size; turned and mirrored
panels draw them on the raster scaled to print size BEFORE it is turned, so
they go through the same orient-and-crop as the channels.

Still not reproduced, and reported per panel instead of quietly dropped (see
`missing_overlays`): a cell layer whose plugin gives no colours (Thresholding's
gate), core's display when a gate or selection limited it, a layer whose table
or mask could not be read at export time (a data node that is down), any image
layer other than the reference, transcripts, and ROI outlines. The microscopy
image itself is fully re-rendered, which is the part that could not be
recovered any other way.
"""

from __future__ import annotations

import math

import numpy as np

# The reader and the level rules moved to core (server/utils/source_image.py),
# because an agent's rendered evidence reads pixels the same way and core
# cannot import a plugin. Re-exported under the names this module always had.
from plexora.server.utils.source_image import (  # noqa: F401
    CHANNEL_ALPHA,
    MAX_SOURCE_PIXELS,
    VIEW_DETAIL,
    RenderError,
    SourceImage,
    choose_level,
    choose_view_level,
    composite,
)

from plexora.plugins.figure_builder.server import cells as cell_layers

#: Ceiling on one rendered panel, in pixels per side. A 300 mm page at 1200 DPI
#: is ~14,000 px; past this a single panel is gigabytes of float32 and the
#: request is a mistake rather than a figure.
MAX_PANEL_PIXELS = 16_000


def effective_dpi(viewport_width_px, width_mm):
    """How many dots per inch this panel's SOURCE can actually supply.

    Reported rather than enforced: a panel below the threshold still exports,
    because a reviewer's deadline is a real thing and a slightly soft inset is
    usually the right trade. Silently upscaling and saying nothing is not.
    """
    if width_mm <= 0:
        return 0.0
    return viewport_width_px / (width_mm / 25.4)


def render_panel(source, scene, target_width, target_height, *, dpi=None, cells=None):
    """One panel's image, as an (H, W, 3) uint8 array.

    `target_width`/`target_height` are the pixels the page asks for at the
    chosen DPI. The level is picked from the width; the result is resampled to
    exactly the requested size, so the page composition never has to reason
    about what the pyramid happened to hold.

    The panel's cell layers are drawn over it (`cells.draw`) at `dpi` (300
    when not given), reading through `cells`, a `cells.CellReader` an export
    holds across its panels -- or one made for this call. The detail says what
    was drawn (`overlays_drawn`) and what could not be (`overlays_failed`,
    with `overlay_notes` saying why).
    """
    if cells is None:
        reader = cell_layers.CellReader()
        try:
            return render_panel(source, scene, target_width, target_height,
                                dpi=dpi, cells=reader)
        finally:
            reader.close()
    from PIL import Image

    if max(target_width, target_height) > MAX_PANEL_PIXELS:
        raise RenderError(
            f"a panel of {target_width}x{target_height} pixels is past what one "
            f"render can produce (max {MAX_PANEL_PIXELS} a side)")

    viewport = scene["viewport"]
    if viewport.get("orientation"):
        return _render_oriented(source, scene, viewport["orientation"],
                                target_width, target_height, dpi=dpi, cells=cells)
    level = choose_level(source, viewport["w"], target_width)
    divisor = 2 ** level
    # The whole pixels `read` would have floored and ceiled the box to anyway,
    # so a viewport inside the image renders exactly as it always has.
    x0 = int(math.floor(viewport["x"] / divisor))
    y0 = int(math.floor(viewport["y"] / divisor))
    x1 = max(x0 + 1, int(math.ceil((viewport["x"] + viewport["w"]) / divisor)))
    y1 = max(y0 + 1, int(math.ceil((viewport["y"] + viewport["h"]) / divisor)))
    if (x1 - x0) * (y1 - y0) > MAX_SOURCE_PIXELS:
        raise RenderError(
            "this panel covers more of the image than one render can read; "
            "export it at a lower DPI"
        )

    # Padded, not clipped: a viewport Quick Edit zoomed or panned past the
    # slide's edge keeps the part that exists where the preview draws it, with
    # background around it. A clipped read resized to the panel would stretch
    # that part across the margin and leave the scale bar measuring the wrong
    # thing. Brightfield pads with white and needs no channel entries; a
    # missing channel is skipped, and reported by the caller through
    # `missing_channels`, never substituted.
    pixels, rendered, _ = _composite_padded(source, scene, level, (x0, y0, x1, y1))
    image = Image.fromarray(np.ascontiguousarray(pixels), "RGB")
    if image.size != (target_width, target_height):
        # LANCZOS both ways. Downsampling a bright-on-black fluorescence image
        # with a box filter loses thin structures; upsampling with nearest
        # produces the blocky look that gives "exported from a screenshot" away.
        image = image.resize((max(1, target_width), max(1, target_height)), Image.LANCZOS)
    # After the resize: the boundaries are found at the page's own pixels, so
    # a one-pixel outline is one printed pixel and not an enlarged one.
    image, overlays = _draw_cells(image, source, scene, level, (x0, y0, x1, y1), dpi, cells)
    return image, {"level": level, "channels_rendered": rendered, **overlays}


def _draw_cells(image, source, scene, level, box, dpi, reader):
    """`image` with the panel's cell layers drawn over it, and the detail.

    `image` shows `box` at `level`, stretched to its own size."""
    from PIL import Image

    drawable, _missing = cell_layers.plan(scene, reader.providers)
    if not drawable:
        return image, {}
    pixels = np.array(image.convert("RGB"))
    found = cell_layers.draw(pixels, scene, source.datasource, level=level, box=box,
                             dpi=dpi or 300, reader=reader, drawable=drawable)
    detail = {"overlays_drawn": found["drawn"]}
    if found["failed"]:
        detail["overlays_failed"] = sorted(found["failed"])
    notes = [f"{name}: {reason}" for name, reason in sorted(found["failed"].items())]
    notes += found["notes"]
    if notes:
        detail["overlay_notes"] = notes
    return Image.fromarray(pixels, "RGB"), detail


def _composite_padded(source, scene, level, box):
    """The box's pixels composited, as (H, W, 3) uint8, with background where
    the box runs off the image.

    Padded rather than clipped: a turned frame is cut from the MIDDLE of this
    raster, and an upright one is resized from all of it, so a raster that
    shrank to the part of the box that exists would move or stretch the
    field that was framed. The compositing itself is core's
    (`source_image.composite`), shared with an agent's rendered evidence.
    """
    return composite(source, scene.get("channels") or [], level, box)


def orient_offset(orientation, dx, dy):
    """Where a vector in the image lands after the viewer's turn and mirror.

    Clockwise by `degrees` in image axes (y down), then negated on each
    mirrored screen axis -- `screen = Fh . Fv . R(degrees)`, as
    services/viewTransform.js defines it.
    """
    radians = math.radians(orientation["degrees"])
    x = dx * math.cos(radians) - dy * math.sin(radians)
    y = dx * math.sin(radians) + dy * math.cos(radians)
    return (-x if orientation["flip_h"] else x, -y if orientation["flip_v"] else y)


def orient_raster(image, orientation, background):
    """Turn and mirror a raster the way the viewer turned the image.

    PIL's angle is counter-clockwise, so the viewer's clockwise turn is its
    negative; `expand` keeps the whole turned raster, centred where it was.
    A right angle goes through PIL's exact transpose, so a quarter-turned
    panel is the source pixels rearranged, not resampled.
    """
    from PIL import Image

    degrees = orientation["degrees"] % 360.0
    if degrees:
        fill = (background,) * 3
        image = image.rotate(-degrees, resample=Image.BICUBIC, expand=True, fillcolor=fill)
    if orientation["flip_v"]:
        image = image.transpose(Image.FLIP_TOP_BOTTOM)
    if orientation["flip_h"]:
        image = image.transpose(Image.FLIP_LEFT_RIGHT)
    return image


def _render_oriented(source, scene, orientation, target_width, target_height, *,
                     dpi=None, cells=None):
    """A panel framed on a turned or mirrored view, as the viewer showed it.

    Read the box around the frame, composite it exactly as the upright path
    does, turn and mirror the result as the viewer did, and cut the frame out
    of the middle. The level is chosen from the FRAME's width, which is what
    the panel's pixels are spread across.

    With cell layers to draw, the raster is first scaled to the page's pixels
    and the cells drawn on it there, so they are as crisp as the upright
    path's and then turn, mirror and crop with the channels under them.
    """
    from PIL import Image

    viewport = scene["viewport"]
    frame_w, frame_h = orientation["frame_w"], orientation["frame_h"]
    level = choose_level(source, frame_w, target_width)
    divisor = 2 ** level
    x0 = int(math.floor(viewport["x"] / divisor))
    y0 = int(math.floor(viewport["y"] / divisor))
    x1 = max(x0 + 1, int(math.ceil((viewport["x"] + viewport["w"]) / divisor)))
    y1 = max(y0 + 1, int(math.ceil((viewport["y"] + viewport["h"]) / divisor)))
    if (x1 - x0) * (y1 - y0) > MAX_SOURCE_PIXELS:
        raise RenderError(
            "this panel covers more of the image than one render can read; "
            "export it at a lower DPI"
        )

    pixels, rendered, background = _composite_padded(source, scene, level, (x0, y0, x1, y1))
    raster = Image.fromarray(np.ascontiguousarray(pixels), "RGB")

    # Raster pixels per level pixel: 1, unless there are cells to draw.
    scale = 1.0
    overlays = {}
    if cells is not None and cell_layers.plan(scene, cells.providers)[0]:
        scale = target_width / max(1e-9, frame_w / divisor)
        size = (max(1, int(round(raster.width * scale))),
                max(1, int(round(raster.height * scale))))
        if size != raster.size:
            raster = raster.resize(size, Image.LANCZOS)
        scale_x, scale_y = raster.width / (x1 - x0), raster.height / (y1 - y0)
        scale = (scale_x + scale_y) / 2
        raster, overlays = _draw_cells(raster, source, scene, level,
                                       (x0, y0, x1, y1), dpi, cells)

    # The frame's true middle, relative to the raster's: the box was widened
    # to whole pixels, so the two differ by up to a pixel, and the turn moves
    # that difference with everything else.
    centre_x = ((viewport["x"] + viewport["w"] / 2) / divisor - x0) * scale
    centre_y = ((viewport["y"] + viewport["h"] / 2) / divisor - y0) * scale
    shift = orient_offset(orientation, centre_x - raster.width / 2,
                          centre_y - raster.height / 2)
    turned = orient_raster(raster, orientation, background)

    middle_x = turned.width / 2 + shift[0]
    middle_y = turned.height / 2 + shift[1]
    half_w, half_h = frame_w / divisor / 2 * scale, frame_h / divisor / 2 * scale
    frame = turned.crop((int(round(middle_x - half_w)), int(round(middle_y - half_h)),
                         int(round(middle_x + half_w)), int(round(middle_y + half_h))))
    if frame.size != (target_width, target_height):
        frame = frame.resize((max(1, target_width), max(1, target_height)), Image.LANCZOS)
    return frame, {"level": level, "channels_rendered": rendered, **overlays}


def panel_report(source, scene, width_mm, dpi, providers=None):
    """What is worth telling the user about this panel before they export it.

    Computed separately from the render so the export dialog can show it without
    reading a single pixel. `providers` caches the cell-colour lookups across
    one export's panels.
    """
    viewport = scene["viewport"]
    missing = [channel.get("fullname_at_capture") or channel["key"]
               for channel in scene.get("channels") or []
               if source.channel_index(channel["key"]) is None]
    core = scene.get("core_overlays") or {}
    # The cell layers an export draws itself (cells.py), and those it cannot:
    # a layer whose plugin gives no colours, core's display when a gate
    # limited it. Whether the table and mask can actually be read is only
    # known when the panel is drawn; the export adds a layer that failed then.
    drawable, overlays = cell_layers.plan(scene, providers)
    drawn = {layer["name"] for layer in drawable}
    if not core.get("cells_muted"):
        for layer in core.get("cell_layers") or []:
            if layer.get("visible") and layer.get("mode") not in (None, "", "none") \
                    and layer.get("mode") not in cell_layers.MODES:
                overlays.append(layer["name"])
    # Anything in the stack that is NOT the reference image. The export
    # re-renders this source's channels and nothing else, so a second image
    # layer, a transcript layer and a boundary layer are all absent from the
    # deliverable however faithfully they were recorded. Named, for the same
    # reason the cell layers above are: an export that omits what a figure was
    # made to show has to say so.
    for layer in core.get("layers") or []:
        if not layer.get("visible") or layer.get("id") == "__image__":
            continue
        # Core's mask and centroid dots are the cell display (Outlines, Filled,
        # Centroids), which cell_layers above reports when it is on, and a
        # tool colouring the cells reports under its own name below. The stack
        # keeps both layers visible whatever the mode, so read here they named
        # an internal id for a panel that showed no cells at all.
        if layer.get("id") in ("__mask__", "__centroids__"):
            continue
        overlays.append(layer.get("label") or layer.get("id"))
    # Not `volume`: that is core's record of which plane or projection of a
    # z-stack the panel shows, and the plane is what gets re-rendered.
    overlays.extend(name for name in (scene.get("plugins") or {})
                    if name not in overlays and name != "volume" and name not in drawn)

    return {
        # Across the panel: a turned capture's frame, not the box around it.
        "effective_dpi": round(effective_dpi(
            (viewport.get("orientation") or {}).get("frame_w") or viewport["w"], width_mm), 1),
        "requested_dpi": dpi,
        "missing_channels": missing,
        # Named, not silently dropped: an export that omits the phenotype
        # colouring a figure was made to show has to say so.
        "missing_overlays": sorted(set(overlays)),
        # The cell layers the export will draw from the source, by name.
        "cell_overlays": [layer["name"] for layer in drawable],
    }
