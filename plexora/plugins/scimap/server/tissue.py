"""The notebook's tissue viewer: the image under a map's cells, read without loading the project.

Every map of the notebook (ScimapEmbed, static/scimapTissue.js) draws one image of the working file. This module
says where that image's pixels sit under the cells and serves them as tiles the page colours itself:

* `frame(notebook_id, image)` lines the working file's coordinates up with the project's full-resolution pixels.
  Each of the image's rows is found among the project's cells (`embedding.identity`, the viewer's own rule), and a
  straight fit of the table's positions to the viewer's gives the scale and offset on each axis, whatever the
  units. It also lists the channels, each one's quantisation window and the default display range in it.
* `tile(...)` is one 512-pixel tile of one channel as 8-bit greyscale WebP, quantised over a fixed window, so the
  page applies colour, contrast and opacity with no request (the main viewer's tile format and shader).
* `label_tile(...)` is the cell mask's labels as RGBA PNG (uint32 little-endian, as the main viewer's segmentation
  tiles), from which the page draws outlines or cells filled by any result's colours.

Pixels are read through `source_image.SHELF` (the agent's renders read the same way) and the mask through
`plexora.api.SegHandle`, never through `data_model`, which holds the one project the main viewer has loaded:
asking it for another would reload the user's open project.
"""

from __future__ import annotations

import collections
import hashlib
import json
import math
import threading

import numpy as np

from plexora.plugins.scimap.server.adapter import RunError

#: Tile side in pixels.
TILE = 512
#: Levels the mask is served past full resolution, so outlines stay one screen pixel wide however far one zooms.
BEYOND = 4
#: Cells used to fit the table's positions to the image's.
FIT_CELLS = 5000
#: Encoded tiles kept in memory (bytes).
TILE_BYTES = 192 * 1024 * 1024
#: Bump to drop every cached frame (its shape changed).
FRAME_VERSION = 1

_FRAMES: dict = {}
_FRAMES_LOCK = threading.Lock()
_SESSION: dict = {}
_WINDOWS: dict = {}
_MASKS: dict = {}


class _Bytes:
    """A small LRU of encoded tiles, by bytes held."""

    def __init__(self, budget):
        self.budget = budget
        self.used = 0
        self.items = collections.OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            hit = self.items.get(key)
            if hit is not None:
                self.items.move_to_end(key)
            return hit

    def put(self, key, value):
        size = len(value[0])
        if size > self.budget // 8:
            return
        with self.lock:
            old = self.items.pop(key, None)
            if old is not None:
                self.used -= len(old[0])
            self.items[key] = value
            self.used += size
            while self.used > self.budget and self.items:
                _k, gone = self.items.popitem(last=False)
                self.used -= len(gone[0])

    def clear(self):
        with self.lock:
            self.items.clear()
            self.used = 0


_TILES = _Bytes(TILE_BYTES)


def _session():
    """One data session for the image reads, made on first use and kept (as the crops keep theirs)."""
    from plexora.agent import AgentSession

    lock = _SESSION.setdefault("lock", threading.Lock())
    with lock:
        if "session" not in _SESSION:
            _SESSION["session"] = AgentSession(table_limit=2)
        return _SESSION["session"]


_STAMPS: dict = {}
#: How long a stamp is trusted before the files are looked at again (seconds): a tile request costs no stat.
STAMP_TTL = 2.0


def _image_stamp(project) -> str:
    """What changes when the project's image or mask file changes: part of every tile's address."""
    import time

    now = time.monotonic()
    held = _STAMPS.get(project)
    if held and now - held[0] < STAMP_TTL:
        return held[1]
    value = _read_stamp(project)
    _STAMPS[project] = (now, value)
    return value


def _read_stamp(project) -> str:
    from plexora.server.utils import source_image

    try:
        data = _session().image_data(project)
        identity = source_image.SHELF.identity_of(data)
        stamp = source_image.SHELF._stamp_of(data)  # noqa: SLF001 - the shelf's own notion of "changed"
    except Exception:  # noqa: BLE001 - an address is never worth failing a frame for
        identity, stamp = None, None
    record = _session().project(project)
    seg = getattr(record, "segmentation", None)
    mask = str(getattr(seg, "derived", "") or "") if seg is not None else ""
    raw = json.dumps([str(identity), str(stamp), mask, FRAME_VERSION], default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def _microns(record):
    """Microns per full-resolution pixel, for the scale bar; None when the image is not calibrated."""
    try:
        from plexora.server.utils.pixel_scale import pixel_size

        found = pixel_size(record)
    except Exception:  # noqa: BLE001
        return None
    return float(found["value"]) if found and found.get("value") else None


def _cache_file(notebook_id, image, stamp):
    from plexora.plugins.scimap.server import store

    safe = hashlib.sha1(f"{image}|{stamp}".encode()).hexdigest()[:16]
    return store.notebook_dir(notebook_id) / "cache" / f"tissue-frame-{safe}.json"


#: Why a map shows no image, in the words every map shows (`none`); `link` says the link dialog can give it one.
NO_PROJECT = "These cells come from a file, not a Plexora project, so there is no image to show under them."
NOT_TIED = "This image's cells are not tied to a project yet. Choose its project in Edit data settings."


def no_picture(project) -> str:
    """Why a table-only project's cells have no image under them."""
    return f"{project} has a cell table and no image, so there is no picture to show under its cells."


def pictures(document, work) -> dict:
    """`{value: {project, picture, none?, link?}}` for every image of the working file: whether a map of that
    image's cells can show a picture under them (`context.has_image` of its project, from the record alone), and
    when not, why (`none`) and whether linking an image to its project gives it one (`link`). Per image, so a
    dataset of a project with an image and one without offers the overlay for the first only."""
    from plexora.plugins.scimap.server import context, images

    projects = [str(p) for p in ((document or {}).get("context") or {}).get("projects") or []]
    values = [str(v) for v in (work or {}).get("images") or []]
    if not projects:
        return {v: {"project": None, "picture": False, "none": NO_PROJECT} for v in values}
    try:
        scope = images.table_scope(document or {}, work or {})
    except Exception:  # noqa: BLE001 -- no mapping: no image is tied
        scope = {}
    has = {}
    out = {}
    for value in values:
        project = scope.get(value)
        if project is None:
            out[value] = {"project": None, "picture": False, "none": NOT_TIED}
            continue
        if project not in has:
            has[project] = context.has_image(project)
        out[value] = ({"project": project, "picture": True} if has[project] else
                      {"project": project, "picture": False, "none": no_picture(project), "link": True})
    return out


def linked(document, work, image=None) -> bool:
    """Whether a map of this data can show an image under its cells: some image's project has a picture
    (`pictures`), or, for `image`, that image's does. Step views offer their Image overlay on this."""
    found = pictures(document, work)
    if image in (None, ""):
        return any(v["picture"] for v in found.values())
    return bool((found.get(str(image)) or {}).get("picture"))


#: How the cells were keyed to the mask when a frame was fitted (`embedding._identity`): a frame kept from an older
#: keying is fitted again.
IDS = "cellid-v6"


def frame(notebook_id, image, *, cell_id=None, data_id=None) -> dict:
    """Where `image`'s pixels sit under the map: `{project, width, height, transform: [ax, bx, ay, by], ...}`
    (pixel = a * value + b on each axis), or `{none, link}` when the cells have no image to show."""
    from plexora.plugins.scimap.server import embedding, images, notebooks, store

    document, work = notebooks._embedding_work(notebook_id, cell_id, data_id=data_id)  # noqa: SLF001
    image = str(image or "")
    if image not in [str(v) for v in work.get("images") or []]:
        raise RunError("invalid_input", "That image is not in this data.")
    projects = [str(p) for p in (document.get("context") or {}).get("projects") or []]
    if not projects:
        return {"none": NO_PROJECT}
    project = images.project_of(document, work, image)
    if project is None:
        return {"none": NOT_TIED}
    from plexora.plugins.scimap.server import context

    if not context.has_image(project):
        # Said from the record before anything is read: a table-only project has no picture to line up.
        return {"none": no_picture(project), "link": True, "project": project}
    try:
        stamp = _image_stamp(project)
    except Exception as exc:  # noqa: BLE001
        return {"none": f"{project} cannot be opened ({exc}).", "link": True, "project": project}
    key = (notebook_id, work.get("path"), work.get("mtime"), image, stamp)
    with _FRAMES_LOCK:
        if key in _FRAMES and _FRAMES[key].get("ids") == IDS:
            return _FRAMES[key]
    disk = _cache_file(notebook_id, image, f"{work.get('path')}|{work.get('mtime')}|{stamp}")
    try:
        found = json.loads(disk.read_text(encoding="utf-8"))
        # A frame kept before it named its cells' project (2026-12-16) is made again.
        # A frame fitted on cells keyed by their row instead of their CellID (before 2026-12-22) is made again.
        if found.get("key") == [str(k) for k in key[1:]] and (found.get("frame") or {}).get("ids") == IDS:
            out = found["frame"]
            with _FRAMES_LOCK:
                _FRAMES[key] = out
            return out
    except (OSError, ValueError, KeyError):
        pass
    out = _fit(document, work, image, project, projects, store.notebook_dir(notebook_id) / "cache", embedding,
               notebooks)
    if out.get("none"):
        return out
    out["version"] = stamp
    out["image"] = image
    with _FRAMES_LOCK:
        _FRAMES[key] = out
    try:
        disk.parent.mkdir(parents=True, exist_ok=True)
        tmp = disk.with_suffix(".part")
        tmp.write_text(json.dumps({"key": [str(k) for k in key[1:]], "frame": out}), encoding="utf-8")
        tmp.replace(disk)
    except OSError:
        pass
    return out


def _fit(document, work, image, project, projects, cache, embedding, notebooks) -> dict:
    session = _session()
    with notebooks._reading(work["path"]):  # noqa: SLF001
        xy, _extent = embedding.positions(work, image)
        known, codes, labels = embedding.identity(work, projects, cache)
    xs, ys = np.asarray(xy[0::2], dtype=np.float64), np.asarray(xy[1::2], dtype=np.float64)
    mine = np.isfinite(xs) & np.isfinite(ys)
    codes, labels = np.asarray(codes), np.asarray(labels)
    # A piece's own viewer project (Separate samples) shows the image, but its cells were read from the project
    # of the image it was cut from: they are found under that one (2026-12-16: every piece's Image overlay said
    # "…_s1 is not one of this notebook's projects" and stayed off).
    source = project
    if source not in known:
        from plexora.plugins.scimap.server import images

        source = images.source_of(document, work, project)
    if source not in known:
        return {"none": f"{project} is not one of this notebook's projects."}
    here = np.flatnonzero(mine & (labels > 0) & (codes == known.index(source)))
    try:
        record = session.project(project)
    except Exception as exc:  # noqa: BLE001
        return {"none": f"{project} cannot be opened ({exc}).", "link": True, "project": project}
    src = getattr(record.image, "src", None)
    if not src or not record.image.real_channels:
        return {"none": no_picture(project), "link": True, "project": project}
    import os

    remote = (getattr(record, "resources", None) or {}).get("image") is not None
    if not remote and os.path.isabs(str(src)) and not os.path.exists(str(src)):
        return {"none": f"The image of {project} is not where the project says ({src}).", "link": True,
                "project": project}
    if len(here) < 3:
        return {"none": "These cells are not found in the linked image's cells, so the image cannot be lined up."}
    if len(here) > FIT_CELLS:
        here = here[np.linspace(0, len(here) - 1, FIT_CELLS).astype(np.int64)]
    try:
        from plexora.agent.cell_gallery import table_cells

        ids, px, py, _keep = table_cells(session.data(project))
    except FileNotFoundError as exc:
        return {"none": f"The cell table of {project} is not where the project says ({exc.filename or 'its file'})."}
    position = {int(c): k for k, c in enumerate(np.asarray(ids).tolist())}
    pairs = [(i, position.get(int(labels[i]))) for i in here]
    pairs = [(i, k) for i, k in pairs if k is not None]
    if len(pairs) < 3:
        return {"none": "Too few of these cells are found in the image's cells to line the image up."}
    a = np.array([i for i, _k in pairs])
    b = np.array([k for _i, k in pairs])
    px, py = np.asarray(px, dtype=np.float64), np.asarray(py, dtype=np.float64)
    ax, bx = np.polyfit(xs[a], px[b], 1)
    ay, by = np.polyfit(ys[a], py[b], 1)
    error = float(np.median(np.hypot(ax * xs[a] + bx - px[b], ay * ys[a] + by - py[b])))
    from plexora.agent.presets import nuclear_channel

    names = [c.get("fullname") or c.get("name") for c in record.image.real_channels]
    from plexora.server.utils import brightfield, source_image

    bright = any(source_image.channel_key(c) == brightfield.RGB_CHANNEL_KEY for c in record.image.real_channels)
    kind = "brightfield" if bright else "fluorescence"
    out = {"project": project, "width": int(record.image.width), "height": int(record.image.height),
           # The project the cells are listed under in `embedding.identity`: a piece's own project shows the image,
           # its cells were read from the image it was cut from, and the page colours the mask's labels by it.
           "cells_project": source,
           "transform": [float(ax), float(bx), float(ay), float(by)], "error_px": error, "matched": len(pairs),
           "channels": names, "nuclear": nuclear_channel(names), "mask": bool(record.segmentation.available),
           "kind": kind, "remote": bool(remote), "um_per_px": _microns(record), "tile": TILE, "beyond": BEYOND,
           "ids": IDS}
    if error > 5:
        out["warn"] = f"The cells line up with the image only to within {error:.0f} pixels."
    if out["mask"]:
        # The overlay colours the mask's labels by the cell each row is keyed to (`embedding._identity`): by its
        # CellID, or by its place among its image's rows when there is none. Neither can be told right from the
        # table: S&Q's CellID is 1, 2, 3... in row order, exactly a row number, and right; the same numbers in a
        # table filtered or re-exported since are not. The mask says: a cell's label sits under its centroid.
        # Keyed wrong, every cell would wear another's colour, so the cells are drawn as dots, which come from
        # their positions and are always right, and the page says why (owner, 2026-12-22).
        own = labels[mine & (labels > 0) & (codes == known.index(source))]
        repeated = 1.0 - len(np.unique(own)) / len(own) if len(own) else 0.0
        agree = _mask_agreement(project, [(ax * xs[i] + bx, ay * ys[i] + by, int(labels[i])) for i in a],
                                out["width"], out["height"])
        out["mask_agree"] = agree
        if repeated > 0.01:
            out["mask"] = False
            out["keying_note"] = (f"{repeated:.0%} of these cells share a cell id with another, so the mask's "
                                  "outlines cannot be colored by cell: the cells are drawn as dots.")
        elif agree is not None and agree < MASK_AGREE:
            # Cells whose positions lie within the image are on its pixels (S&Q's, MCMICRO's), and need no fit.
            inside = mine & (xs >= 0) & (ys >= 0) & (xs <= out["width"] * 1.01) & (ys <= out["height"] * 1.01)
            pixels = bool(mine.any() and inside.sum() >= 0.99 * mine.sum())
            # The fit may be what is wrong, and not the keying: a project that names no cell-id role counts its
            # cells 0, 1, 2..., one off a CellID that starts at 1, and every pair was then a cell and its neighbor
            # (2026-12-27, an .h5ad CosMx run: 657 px off, every overlay in dots).
            straight = _mask_agreement(project, [(xs[i], ys[i], int(labels[i])) for i in a],
                                       out["width"], out["height"]) if pixels else None
            if pixels:
                out["transform"] = [1.0, 0.0, 1.0, 0.0]
                out.pop("warn", None)
            if straight is not None and straight >= MASK_AGREE:
                out.update(mask_agree=straight, error_px=0.0)
            else:
                out["mask"] = False
                out["keying_note"] = (f"The cell ids match the segmentation mask's labels for only {agree:.0%} of the "
                                      "cells checked, so the outlines would be colored by the wrong cells: the cells "
                                      "are drawn as dots. Check the cell id column in Prepare.")
    return out


#: The share of sampled cells whose own label must sit under their centroid for the overlay to colour the mask by
#: cell. Keyed right it is most of them (a centroid can fall outside a curved cell); keyed wrong, nearly none.
MASK_AGREE = 0.5
#: Cells read back from the mask per frame.
MASK_CHECK_CELLS = 120


def _mask_agreement(project, points, width, height):
    """The share of `points` `[(x, y, label)]` (image pixels) whose mask label at `(x, y)` is `label`, from up to
    MASK_CHECK_CELLS of them read at full resolution, one 512-pixel block per block they fall in; None when the
    mask cannot be read (the overlay then stays as it was)."""
    if not points:
        return None
    if len(points) > MASK_CHECK_CELLS:
        points = [points[int(k)] for k in np.linspace(0, len(points) - 1, MASK_CHECK_CELLS)]
    try:
        provider, lock = _mask(project)
    except Exception:  # noqa: BLE001 -- no mask to read: nothing said
        return None
    blocks, hits, seen = {}, 0, 0
    try:
        for x, y, label in points:
            if not (0 <= x < width and 0 <= y < height):
                continue
            bx, by = int(x) // TILE, int(y) // TILE
            if (bx, by) not in blocks:
                box = (bx * TILE, by * TILE, min(width, (bx + 1) * TILE), min(height, (by + 1) * TILE))
                with lock:
                    read = provider.read_region(0, box)
                read = np.asarray(read[0] if isinstance(read, tuple) else read)
                blocks[(bx, by)] = read.reshape(read.shape[-2:]) if read.ndim > 2 else read
            block = blocks[(bx, by)]
            row, col = int(y) - by * TILE, int(x) - bx * TILE
            if row >= block.shape[0] or col >= block.shape[1]:
                continue
            seen += 1
            hits += int(block[row, col]) == label
    except Exception:  # noqa: BLE001 -- an unreadable mask is no evidence either way
        return None
    return hits / seen if seen else None


def _channel(project, name):
    """(index, key, record) of a channel named by fullname, name or key."""
    from plexora.agent.render import resolve_channel
    from plexora.server.utils import source_image

    record = _session().project(project)
    channels = list(record.image.real_channels)
    index, found = resolve_channel(name, channels)
    return index, source_image.channel_key(found), found


def window(project, name) -> dict:
    """`{qmin, qmax, lo, hi, source}` of one channel: the tile is quantised over [qmin, qmax]; [lo, hi] is where
    its display starts (the project's stored calibration, else its 1st-99.9th percentile)."""
    from plexora.server.utils import source_image

    stamp = _image_stamp(project)
    key = (project, str(name), stamp)
    if key in _WINDOWS:
        return _WINDOWS[key]
    session = _session()
    _index, ckey, found = _channel(project, name)
    full = found.get("fullname") or found.get("name")
    lo = hi = None
    origin = "auto"
    try:
        from plexora.agent.evidence import calibration as display

        record = display.load_current(session, project)
        if record is not None:
            calibrated, how = display.window_for(record, full)
            if calibrated is not None:
                lo, hi, origin = float(calibrated[0]), float(calibrated[1]), str(how)
    except Exception:  # noqa: BLE001 - no calibration is the ordinary case
        pass
    with source_image.SHELF.reader(session.image_data(project)) as source:
        stats = source_image.channel_stats(source, ckey)
    if lo is None or not (hi > lo):
        lo, hi = float(stats["p01"]), float(stats["p999"])
        if not hi > lo:
            lo, hi = float(stats["min"]), max(float(stats["min"]) + 1.0, float(stats["max"]))
        origin = f"auto:p01-p999@level{stats['level']}"
    # Room to brighten past the starting window, without spending the 8 bits on a few hot pixels.
    top = max(hi, min(float(stats["max"]), lo + 4.0 * (hi - lo)))
    if "int" in str(stats.get("dtype", "")):
        top = max(top, hi + 1.0)
    out = {"qmin": 0.0 if lo >= 0 else lo, "qmax": float(top), "lo": lo, "hi": hi, "source": origin}
    _WINDOWS[key] = out
    return out


def _box(width, height, level, x, y, beyond=0):
    """The full-resolution box of tile (level, x, y) of a pyramid whose finest real level is drawn one image pixel
    a screen pixel, `beyond` virtual levels past it. Returns (box, (ow, oh), scale) or None past the edge."""
    full = int(math.ceil(math.log2(max(width, height, 2))))
    if level > full + beyond or level < 0:
        return None
    s = 2.0 ** (level - full)
    lw, lh = math.ceil(width * s), math.ceil(height * s)
    ow = min(TILE, lw - x * TILE)
    oh = min(TILE, lh - y * TILE)
    if ow <= 0 or oh <= 0:
        return None
    return (x * TILE / s, y * TILE / s, (x * TILE + ow) / s, (y * TILE + oh) / s), (int(ow), int(oh)), s


def tile(project, name, level, x, y) -> tuple[bytes, str]:
    """One tile of one channel, 8-bit grey WebP over the channel's window (RGB WebP for a brightfield image)."""
    from plexora.server.models.data_model import encode_tile_array
    from plexora.server.utils import source_image

    stamp = _image_stamp(project)
    cache_key = ("c", project, stamp, str(name), int(level), int(x), int(y))
    hit = _TILES.get(cache_key)
    if hit is not None:
        return hit
    session = _session()
    record = session.project(project)
    where = _box(int(record.image.width), int(record.image.height), int(level), int(x), int(y))
    if where is None:
        raise RunError("invalid_input", "That tile is outside the image.")
    box, (ow, oh), scale = where
    data = session.image_data(project)
    from plexora.server.utils import brightfield

    bright = any(source_image.channel_key(c) == brightfield.RGB_CHANNEL_KEY for c in record.image.real_channels)
    if not bright:
        # The channel's window before this tile takes a reader: `window` takes one of its own, and a tile holding
        # one while it waits for another deadlocked once the page asked for as many tiles at once as the shelf
        # keeps readers per image (2026-12-16, the first Image overlay after a restart never drew).
        index, _ckey, _found = _channel(project, name)
        win = window(project, name)
    with source_image.SHELF.reader(data) as source:
        if source.is_brightfield:
            lv = source_image.choose_view_level(source, box[2] - box[0], ow)
            div = 2 ** lv
            plane = source.read_rgb(lv, (box[0] / div, box[1] / div, box[2] / div, box[3] / div))
            plane = _fit_to(np.asarray(plane), ow, oh, rgb=True)
            out = encode_tile_array(np.ascontiguousarray(plane[..., :3]), False, "webp")
        else:
            if bright:  # the record said RGB and the file does not: read the window here, as before
                index, _ckey, _found = _channel(project, name)
                win = window(project, name)
            lv = source_image.choose_view_level(source, box[2] - box[0], ow)
            div = 2 ** lv
            plane, _clipped = source.read(index, lv, (box[0] / div, box[1] / div, box[2] / div, box[3] / div))
            plane = _fit_to(np.asarray(plane), ow, oh)
            span = max(1.0, win["qmax"] - win["qmin"]) if np.issubdtype(plane.dtype, np.integer) else \
                max(1e-9, win["qmax"] - win["qmin"])
            if plane.dtype == np.uint16 and win["qmin"] == 0:
                out = encode_tile_array(plane, False, "webp", 0, span)
            else:
                q = np.clip(np.rint((plane.astype(np.float32) - win["qmin"]) / span * 255), 0, 255).astype(np.uint8)
                import io

                from PIL import Image

                buf = io.BytesIO()
                Image.fromarray(q, mode="L").save(buf, "WEBP", quality=90, method=0)
                out = (buf.getvalue(), "image/webp")
    _TILES.put(cache_key, out)
    return out


def _fit_to(plane, ow, oh, rgb=False):
    """A plane read at a pyramid level, resized to the tile's (ow, oh): nearest is exact on the dyadic pyramid's
    own scale, and bilinear (PIL) for the rare in-between."""
    h, w = plane.shape[:2]
    if (w, h) == (ow, oh):
        return plane
    if w == 0 or h == 0:
        return np.zeros((oh, ow, 3) if rgb else (oh, ow), dtype=plane.dtype)
    from PIL import Image

    if rgb:
        return np.asarray(Image.fromarray(np.ascontiguousarray(plane[..., :3]).astype(np.uint8)).resize(
            (ow, oh), Image.BILINEAR))
    # Float32 for every dtype: Pillow infers its mode from the array ("F"); a mode named for 16 bits is refused
    # by newer Pillow for some arrays (a big-endian or strided read). The encoder quantises after.
    return np.asarray(Image.fromarray(np.ascontiguousarray(plane, dtype=np.float32)).resize((ow, oh), Image.BILINEAR))


def _mask(project):
    """The project's mask reader (`read_region(level, box, max_pixels)`), opened once per project and stamp."""
    from plexora import api

    stamp = _image_stamp(project)
    held = _MASKS.get(project)
    if held and held[0] == stamp:
        return held[1], held[2]
    record = _session().project(project)
    if not record.segmentation.available:
        raise RunError("precondition_missing", "This image has no cell mask.")
    if held:
        close = getattr(held[1], "close", None)
        if callable(close):
            close()
    # One reader kept per project (as render's mask cache keeps one), read by one thread at a time.
    provider = api.SegHandle(record).provider()
    lock = threading.Lock()
    _MASKS[project] = (stamp, provider, lock)
    return provider, lock


def label_tile(project, level, x, y) -> tuple[bytes, str]:
    """The cell mask's labels under one tile, as RGBA PNG (each id's four little-endian bytes), at every level and
    BEYOND levels past full resolution, as the main viewer serves its mask: a level the mask's pyramid lacks is
    derived from the finest one below it (`label_overlay.label_region`)."""
    from plexora.server.utils import fast_png
    from plexora.server.utils.label_overlay import resize_labels_nearest

    stamp = _image_stamp(project)
    cache_key = ("m", project, stamp, int(level), int(x), int(y))
    hit = _TILES.get(cache_key)
    if hit is not None:
        return hit
    record = _session().project(project)
    width, height = int(record.image.width), int(record.image.height)
    full = int(math.ceil(math.log2(max(width, height, 2))))
    where = _box(width, height, int(level), int(x), int(y), beyond=BEYOND)
    if where is None:
        raise RunError("invalid_input", "That tile is outside the image.")
    box, (ow, oh), _scale = where
    provider, lock = _mask(project)
    lv = max(0, full - int(level))
    div = 2 ** lv
    region = (int(math.floor(box[0] / div)), int(math.floor(box[1] / div)),
              int(math.ceil(box[2] / div)), int(math.ceil(box[3] / div)))
    with lock:
        try:
            labels = provider.read_region(lv, region)
        except Exception:  # noqa: BLE001 - a mask with one level only, read at full resolution only near it
            if lv > 1:
                raise
            region = (int(math.floor(box[0])), int(math.floor(box[1])), int(math.ceil(box[2])),
                      int(math.ceil(box[3])))
            labels = provider.read_region(0, region)
    labels = np.asarray(labels[0] if isinstance(labels, tuple) else labels)
    if labels.ndim > 2:
        labels = labels.reshape(labels.shape[-2:])
    labels = resize_labels_nearest(labels.astype(np.uint32, copy=False), ow, oh)
    packed = np.ascontiguousarray(labels.astype("<u4", copy=False)).view(np.uint8).reshape(oh, ow, 4)
    out = (fast_png.encode_rgba8_png(packed), "image/png")
    _TILES.put(cache_key, out)
    return out


def clear():
    """Forget every frame, window and tile (a test, or a project rewritten in place)."""
    with _FRAMES_LOCK:
        _FRAMES.clear()
    _WINDOWS.clear()
    _STAMPS.clear()
    for held in list(_MASKS.values()):
        close = getattr(held[1], "close", None)
        if callable(close):
            close()
    _MASKS.clear()
    _TILES.clear()
