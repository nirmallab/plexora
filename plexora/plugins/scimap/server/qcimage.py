"""The QC review's tissue map over the image itself: where an image's pixels sit under its cells, and pictures
of any part of it.

The map draws the cells from the working file (review/points.bin), in that file's units. The image is the
viewer's, in full-resolution pixels. `frame` lines the two up on the cells themselves: each row of the image is
found in the viewer project's cell table (`embedding.identity`, as the cell crops find theirs), and a straight
fit of the table's positions to the viewer's gives the scale and offset on each axis, whatever the units (pixels,
microns, a crop's offset). `tile` draws a rectangle of the image (Plexora's own `render_region`, its display
calibration, the cell outlines when there is a mask) at the size the page shows it, so the map asks for a small
picture of everything first and a sharp one of what is on screen once the view stops moving.
"""

from __future__ import annotations

import threading

import numpy as np

from plexora.plugins.scimap.server import qcexamples, qcreview, store
from plexora.plugins.scimap.server.adapter import RunError

#: Colours a channel can be drawn in, offered in this order: the nuclear stain's blue first. As many as
#: `render_region` composites at once (plexora.agent.limits.MAX_CHANNELS).
COLORS = ("#3d7bff", "#ffd23f", "#39e07a", "#ff4fd8", "#ff7a45", "#3fe0ff")
#: Cells used to fit the table's positions to the image's.
FIT_CELLS = 5000
#: Largest side of a picture, in pixels.
MAX_SIDE = 2048

_FRAMES: dict = {}
_RENDER = threading.Lock()


def _is_hex(value) -> bool:
    import re

    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", str(value or "")))


def frame(notebook_id, cell_id, image) -> dict:
    """Where the image's pixels sit under the map: `{project, width, height, transform: [ax, bx, ay, by],
    channels, nuclear, mask, matched}` (pixel = a * value + b on each axis), or `{none, link}` when the cells have
    no image to show."""
    from plexora.plugins.scimap.server import embedding, notebooks

    document, cell, run, work = qcreview._context(notebook_id, cell_id)  # noqa: SLF001
    key = (notebook_id, run.get("run_id"), str(image), work.get("mtime"))
    if key in _FRAMES:
        return _FRAMES[key]
    ledger, arrays = qcreview.ledger_for(notebook_id, document, cell, run, work, arrays=True)
    if str(image) not in ledger["images"]:
        raise RunError("invalid_input", "That image is not in this run.")
    projects = list((document.get("context") or {}).get("projects") or [])
    if not projects:
        return {"none": "No image is linked to these cells.", "link": True}
    pick = arrays["codes"] == ledger["images"].index(str(image))
    rows = arrays["rows"][pick]
    cache = store.notebook_dir(notebook_id) / "cache"
    x_name, y_name = qcreview._xy(work)  # noqa: SLF001
    with notebooks._reading(work["path"]):  # noqa: SLF001
        known, codes, labels = embedding.identity(work, projects, cache)
        xs = qcreview._values(work["path"], {"column": x_name, "source": "obs"}, rows)  # noqa: SLF001
        ys = qcreview._values(work["path"], {"column": y_name, "source": "obs"}, rows)  # noqa: SLF001
    mine_codes, mine_labels = np.asarray(codes)[rows], np.asarray(labels)[rows]
    found = (mine_labels > 0) & (mine_codes >= 0) & (mine_codes < len(known))
    if not found.any():
        return {"none": "These cells are not found in the linked image's cells, so the image cannot be lined up."}
    project = known[int(np.bincount(mine_codes[found]).argmax())]
    session = qcexamples._session()  # noqa: SLF001
    try:
        data = session.data(project)
        from plexora.agent.cell_gallery import table_cells
        from plexora.agent.presets import nuclear_channel

        ids, px, py, _keep = table_cells(data)
    except FileNotFoundError as exc:
        return {"none": f"The image of {project} is not where the project says ({exc.filename or 'its file'}).",
                "link": True}
    record = data.project
    src = getattr(record.image, "src", None)
    if not src or not record.image.real_channels:
        return {"none": f"{project} has no picture, only its cells."}
    import os

    remote = (getattr(record, "resources", None) or {}).get("image") is not None
    if not remote and os.path.isabs(str(src)) and not os.path.exists(str(src)):
        return {"none": f"The image of {project} is not where the project says ({src}).", "link": True}
    position = {int(c): k for k, c in enumerate(np.asarray(ids).tolist())}
    here = np.flatnonzero(found & (mine_codes == known.index(project)))
    pairs = [(i, position.get(int(mine_labels[i]))) for i in here]
    pairs = [(i, k) for i, k in pairs if k is not None and np.isfinite(xs[i]) and np.isfinite(ys[i])]
    if len(pairs) < 3:
        return {"none": "Too few of these cells are found in the image's cells to line the image up."}
    if len(pairs) > FIT_CELLS:
        step = len(pairs) / FIT_CELLS
        pairs = [pairs[int(j * step)] for j in range(FIT_CELLS)]
    a = np.array([i for i, _k in pairs])
    b = np.array([k for _i, k in pairs])
    ax, bx = np.polyfit(xs[a], px[b], 1)
    ay, by = np.polyfit(ys[a], py[b], 1)
    error = float(np.median(np.hypot(ax * xs[a] + bx - px[b], ay * ys[a] + by - py[b])))
    available = [c.get("fullname") or c.get("name") for c in record.image.real_channels]
    out = {"project": project, "width": int(record.image.width), "height": int(record.image.height),
           "transform": [float(ax), float(bx), float(ay), float(by)], "error_px": error,
           "channels": available, "nuclear": nuclear_channel(available),
           "mask": bool(record.segmentation.available), "matched": len(pairs), "colors": list(COLORS),
           "um_per_px": _microns(record)}
    if error > 5:
        out["warn"] = f"The cells line up with the image only to within {error:.0f} pixels."
    _FRAMES[key] = out
    return out


def _microns(record):
    """Microns per full-resolution pixel, for the map's scale bar; None when the image is not calibrated."""
    try:
        from plexora.server.utils.pixel_scale import pixel_size

        found = pixel_size(record)
    except Exception:  # noqa: BLE001 - a scale bar is never worth failing the map for
        return None
    return float(found["value"]) if found and found.get("value") else None


def tile(notebook_id, cell_id, image, box, size, channels=None, outlines=False, colors=None, only=None):
    """A rectangle of the image (`box`: x, y, width, height in full-resolution pixels) at `size` (width, height)
    pixels, as `(bytes, mimetype)`: a JPEG of up to six channels, each in its colour from `colors` (#rrggbb, in the
    order of `channels`; the palette's otherwise), with the cell outlines when asked for and there is a mask. With
    `only="outlines"`, a PNG of the outlines alone on black, which the map adds over its channels' own tiles."""
    from plexora.agent import render
    from plexora.agent.render_spec import Bounds, ChannelSpec, OutputSpec, RenderInput

    found = frame(notebook_id, cell_id, image)
    if found.get("none"):
        raise RunError("precondition_missing", found["none"])
    x, y, w, h = (float(v) for v in box)
    x0, y0 = max(0.0, x), max(0.0, y)
    x1, y1 = min(float(found["width"]), x + w), min(float(found["height"]), y + h)
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise RunError("invalid_input", "That part of the image is empty.")
    want = (int(max(1, min(MAX_SIDE, size[0]))), int(max(1, min(MAX_SIDE, size[1]))))
    # render_region draws at least 16 pixels a side; a sliver at the image's edge is drawn so and shrunk.
    width, height = max(16, want[0]), max(16, want[1])
    if only == "outlines":
        if not found["mask"]:
            raise RunError("precondition_missing", "This image has no cell mask, so there are no outlines to draw.")
        channels, colors, outlines = [found["nuclear"] or found["channels"][0]], ["#000000"], True
    wanted = list(channels or [])
    given = list(colors or [])
    hexes = [given[k] if k < len(given) and _is_hex(given[k]) else None for k in range(len(wanted))]
    picked = [(c, hexes[k]) for k, c in enumerate(wanted) if c in found["channels"]][:len(COLORS)]
    if not picked:
        picked = [(found["nuclear"] or found["channels"][0], None)]
    names = [c for c, _h in picked]
    shades = [h or COLORS[k] for k, (_c, h) in enumerate(picked)]
    spec = RenderInput(project=found["project"], bounds=Bounds(x=x0, y=y0, width=x1 - x0, height=y1 - y0),
                       channels=[ChannelSpec(name=n, color=c) for n, c in zip(names, shades)],
                       segmentation="outlines" if outlines and found["mask"] else "none",
                       output=OutputSpec(width=width, height=height), scale_bar=False, layers="none")
    with _RENDER:
        rendered = render.render_region(qcexamples._session(), spec, store=False)  # noqa: SLF001
    # A JPEG: a tenth of the PNG's bytes for a photograph of tissue, and quicker for the page to decode.
    import io

    from PIL import Image

    picture = Image.open(io.BytesIO(rendered["png"])).convert("RGB")
    if picture.size != want:
        picture = picture.resize(want, Image.BILINEAR)
    buf = io.BytesIO()
    if only == "outlines":
        # A PNG: a JPEG would ring around every thin line, and the map adds these pixels onto the image's.
        picture.save(buf, format="PNG", compress_level=1)
        return buf.getvalue(), "image/png"
    picture.save(buf, format="JPEG", quality=86)
    return buf.getvalue(), "image/jpeg"
