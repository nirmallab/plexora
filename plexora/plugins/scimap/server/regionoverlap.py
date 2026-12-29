"""Cells inside two ROIs of different categories that are saved in one column.

A column holds one category per cell, so the ROI sheet asks for these to be settled before it saves: one of the
categories goes to a column of its own, or an outline is cut back to its neighbor's edge (`trim`). ROIs of one
category may overlap (the cell's label is the same), and quality-control ROIs label a column of their own, where
overlaps are kept as both names.

What is checked is the sheet's save before it is written (`regionwrite.plan_writes`, the same body): stored ROIs as
edited, new ones and a file's. A cell counts by its center, as the run counts it (SCIMAP Pro's `contains_xy`), over
every image of the notebook. Outlines are compared at full detail; the sheet draws thinned ones.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict

from plexora.plugins.scimap.server import regions, store
from plexora.plugins.scimap.server.adapter import RunError

#: The part of an outline a trim may leave behind as specks: smaller pieces go.
SPECK = 0.01
#: A trim stops this far from its neighbor, in image pixels, so no cell sits on both edges.
GAP = 0.5
#: Cells whose positions are kept between checks.
_KEEP_CELLS = 5_000_000

_lock = threading.Lock()
_shapes: OrderedDict = OrderedDict()   # (project, id, hash) -> a stored ROI's shape, in image pixels
_inside: OrderedDict = OrderedDict()   # (file, image, frame, shape) -> the cells inside
_places: OrderedDict = OrderedDict()   # (file, image) -> (x, y)


def _kept(cache, key, value, most):
    with _lock:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > most:
            cache.popitem(last=False)
    return value


def _shape(geometry):
    from shapely import make_valid
    from shapely.geometry import shape

    made = shape(geometry)
    return made if made.is_valid else make_valid(made)


def _stored(project, wanted) -> dict:
    """`{id: (hash, shape)}` of the project's stored ROIs in `wanted` (`{id: hash}`)."""
    out, missing = {}, []
    with _lock:
        for rid, digest in wanted.items():
            hit = _shapes.get((project, rid, digest))
            if hit is None:
                missing.append(rid)
            else:
                out[rid] = (digest, hit)
    if missing:
        from plexora.plugins.roi.server import service

        for feature in service.outlines(project, budget=None, ids=missing)["features"]:
            digest = wanted[feature["id"]]
            out[feature["id"]] = (digest, _kept(_shapes, (project, feature["id"], digest),
                                                _shape(feature["geometry"]), 4096))
    return out


def planned(document, work, body, images=None) -> list:
    """Every ROI as the save would leave it, one dict each: `{key, image, project, name, category, column, digest,
    shape}`, for the images where two categories share a column (the others have nothing to compare). `key` is the
    sheet's own (`<project>|<id>` for a stored ROI)."""
    from plexora.plugins.scimap.server import regionstep, regionwrite

    writes = regionwrite.plan_writes(document, work, body)
    cell = regionstep.step_of(document)
    params = {**((cell or {}).get("params") or {}), **regionwrite.step_params(document, work, body)}
    own = regionstep._own_outputs(document, cell["id"]) if cell else []  # noqa: SLF001
    label = str(params.get("label") or "").strip() or regions.free_label(regions.DEFAULT_LABEL, work, own)
    where = regions.column_map(params, label)
    skip = regions.skipped(params)
    chosen = params.get("categories")
    primaries = regions._primaries(document, work)  # noqa: SLF001
    pieces = regions._pieces(document, work)  # noqa: SLF001
    values = {}
    for item in regions.images_of(document, work):
        values.setdefault(item["project"], []).append(item["name"])
    out = []
    for project, names in values.items():
        image = primaries.get(project)
        if image is None or (images is not None and image not in images and not images & set(names)):
            continue
        # An image split into separate samples: its ROIs lie over the cells of every one.
        cells_of = tuple(n for n in names if n in pieces.get(project, ())) or (image,)
        found = regions._inventory_of(project)  # noqa: SLF001
        labels = {c["id"]: c for c in found["categories"]}
        by_fold = {str(c["label"]).casefold(): c["label"] for c in found["categories"]}
        qc = {c["label"] for c in found["categories"] if c.get("qc")}
        write = writes.get(project) or {"create": [], "change": [], "delete": []}
        gone, changed = set(write["delete"]), {c["id"]: c for c in write["change"]}
        rows = []
        for feature in found["features"]:
            if feature.get("solid") or feature["id"] in gone or feature["id"] in skip.get(project, ()):
                continue
            edit = changed.get(feature["id"]) or {}
            category = edit.get("category") or (labels.get(feature["category_id"]) or {}).get("label") \
                or feature["category_id"]
            if chosen is not None and category not in chosen:
                continue
            rows.append({"key": f"{project}|{feature['id']}", "id": feature["id"], "category": category,
                         "name": edit.get("name", feature.get("name")) or "", "hash": feature["hash"],
                         "geometry": edit.get("geometry")})
        for made in write["create"]:
            rows.append({"key": made.get("key"), "id": None, "category": made["category"], "name": made["name"],
                         "geometry": made["geometry"]})
        together = {}
        for row in rows:
            row["category"] = by_fold.get(str(row["category"]).casefold(), row["category"])
            row["column"] = where.get(row["category"], label)
            if row["category"] not in qc:
                together.setdefault(row["column"], set()).add(row["category"])
        rows = [r for r in rows if r["category"] not in qc and len(together[r["column"]]) > 1]
        shapes = _stored(project, {r["id"]: r["hash"] for r in rows if r["geometry"] is None})
        for row in rows:
            geometry = row.pop("geometry")
            if geometry is None:
                if row["id"] not in shapes:
                    continue
                row["digest"], row["shape"] = shapes[row["id"]]
            else:
                row["digest"] = hashlib.sha1(json.dumps(geometry).encode()).hexdigest()
                row["shape"] = _shape(geometry)
            out.append({**row, "image": image, "values": cells_of, "project": project})
    return out


def _positions(work, images) -> dict:
    """`{names: (x, y)}`, `images` a list of tuples of image names: their cells, in the working file's coordinates."""
    from scimappro._store import openTable

    import numpy as np

    from plexora.plugins.scimap.server import notebooks

    stamp = regions.work_stamp(work)
    out = {}
    with _lock:
        for image in images:
            if (stamp, image) in _places:
                out[image] = _places[(stamp, image)]
    missing = [i for i in images if i not in out]
    if not missing:
        return out
    image_col = work.get("image_column") or "imageid"
    with notebooks._reading(work["path"]):  # noqa: SLF001
        table = openTable(str(work["path"]), path="", writable=False)
        try:
            xs = np.asarray(table.obsValues(work.get("x_column") or "X_centroid"), dtype=float)
            ys = np.asarray(table.obsValues(work.get("y_column") or "Y_centroid"), dtype=float)
            names = np.asarray(table.obsValues(image_col)).astype(str) if table.hasObs(image_col) else None
        finally:
            table.close()
    for image in missing:
        at = slice(None) if names is None else np.flatnonzero(np.isin(names, image))
        out[image] = (xs[at], ys[at])
        if stamp:
            _kept(_places, (stamp, image), out[image], 4096)
    with _lock:
        held = sum(len(x) for x, _ in _places.values())
        while _places and held > _KEEP_CELLS:
            held -= len(_places.popitem(last=False)[1][0])
    return out


def _cells(work, image, frame, row, x, y):
    """The positions (in the image's own cells) inside one ROI."""
    from shapely import contains_xy

    import numpy as np

    key = (regions.work_stamp(work), image, json.dumps(frame["xy"]), row["digest"])
    with _lock:
        hit = _inside.get(key)
    if hit is not None:
        return hit
    (a, b, c), (d, e, f) = frame["xy"]
    px, py = a * x + b * y + c, d * x + e * y + f
    x0, y0, x1, y1 = row["shape"].bounds
    near = np.flatnonzero((px >= x0) & (px <= x1) & (py >= y0) & (py <= y1))
    found = near[np.asarray(contains_xy(row["shape"], px[near], py[near]), dtype=bool)] if near.size else near
    return _kept(_inside, key, found, 2048)


def _touch(a, b) -> bool:
    ax0, ay0, ax1, ay1 = a.bounds
    bx0, by0, bx1, by1 = b.bounds
    return ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1


def find(document, work, body, images=None) -> list:
    """`[{a, b, column, cells, images: [{image, cells, rois: [[key, key, cells]]}]}]`, one per pair of categories,
    most cells first. `a` is the category with fewer cells: the one to give a column of its own."""
    import numpy as np

    made = regions.frames(document, work)
    per_image = {}
    for row in planned(document, work, body, images):
        if row["shape"].is_empty or "xy" not in (made.get(row["values"][0]) or {}):
            continue
        per_image.setdefault(row["image"], []).append(row)
    near = {}
    for image, rows in per_image.items():
        for i, one in enumerate(rows):
            for other in rows[i + 1:]:
                if one["column"] == other["column"] and one["category"] != other["category"] \
                        and _touch(one["shape"], other["shape"]):
                    near.setdefault(image, []).append((one, other))
    if not near:
        return []
    values = {row["image"]: row["values"] for rows in per_image.values() for row in rows}
    places = _positions(work, sorted({values[image] for image in near}))
    pairs, sizes = {}, {}
    for image, couples in near.items():
        x, y = places[values[image]]
        frame = made[values[image][0]]
        shared = {}
        for one, other in couples:
            if one["category"] > other["category"]:
                one, other = other, one
            mine, theirs = (_cells(work, image, frame, r, x, y) for r in (one, other))
            for row, cells in ((one, mine), (other, theirs)):
                sizes.setdefault(row["category"], {})[(image, row["key"])] = len(cells)
            both = np.intersect1d(mine, theirs, assume_unique=True)
            if both.size:
                entry = shared.setdefault((one["category"], other["category"], one["column"]), {"cells": [], "rois": []})
                entry["cells"].append(both)
                entry["rois"].append([one["key"], other["key"], int(both.size)])
        for key, entry in shared.items():
            pairs.setdefault(key, []).append({"image": image, "cells": int(np.unique(np.concatenate(entry["cells"])).size),
                                              "rois": entry["rois"]})
    out = []
    for (a, b, column), per in pairs.items():
        if sum(sizes[a].values()) > sum(sizes[b].values()):
            a, b = b, a
            for item in per:
                item["rois"] = [[two, one, count] for one, two, count in item["rois"]]
        out.append({"a": a, "b": b, "column": column, "cells": sum(i["cells"] for i in per),
                    "images": sorted(per, key=lambda i: -i["cells"])})
    return sorted(out, key=lambda p: (-p["cells"], p["a"], p["b"]))


def _open(notebook_id):
    from plexora.plugins.scimap.server import notebooks

    document = store.load(notebook_id)
    work = notebooks.work_of(document, regions.data_of(document))
    if not work.get("exists"):
        raise RunError("invalid_input", "Prepare the data first.")
    return document, work


def check(notebook_id, body) -> list:
    """`find` for the sheet: `body` is its save, `images` the ones to look at (every one when not given)."""
    document, work = _open(notebook_id)
    images = body.get("images")
    return find(document, work, body, {str(i) for i in images} if isinstance(images, list) else None)


def trim(notebook_id, body) -> dict:
    """One ROI of the sheet's save (`key`, on `image`) cut back to the edges of the ROIs it overlaps, as an outline
    in the working file's coordinates."""
    from shapely import unary_union
    from shapely.geometry import MultiPolygon, mapping

    document, work = _open(notebook_id)
    image, key = str(body.get("image") or ""), str(body.get("key") or "")
    rows = planned(document, work, body, {image})
    mine = next((r for r in rows if r["key"] == key), None)
    if mine is None:
        raise RunError("invalid_input", "This ROI overlaps no other.")
    others = [r for r in rows if r["column"] == mine["column"] and r["category"] != mine["category"]
              and _touch(r["shape"], mine["shape"]) and r["shape"].intersects(mine["shape"])]
    if not others:
        raise RunError("invalid_input", "This ROI overlaps no other.")
    left = mine["shape"].difference(unary_union([r["shape"].buffer(GAP) for r in others]))
    parts = [p for p in getattr(left, "geoms", [left]) if p.geom_type == "Polygon" and not p.is_empty]
    parts += [q for p in getattr(left, "geoms", []) if p.geom_type == "MultiPolygon" for q in p.geoms]
    parts = [p for p in parts if p.area >= SPECK * mine["shape"].area]
    if not parts:
        names = " and ".join(dict.fromkeys(r["name"] or r["category"] for r in others[:3]))
        raise RunError("invalid_input", f"All of it is inside {names}, so a trim leaves nothing.")
    shape = parts[0] if len(parts) == 1 else MultiPolygon(parts)
    geometry = json.loads(json.dumps(mapping(shape)))
    return {"geometry": regions.from_pixels(regions.frames(document, work)[mine["values"][0]], geometry)}
