"""What the notebook needs to know about the regions drawn in Plexora.

The regions themselves reach the working file through SCIMAP Pro: the Regions
from the viewer step calls `hl.syncFromViewer(what="regions")`, which reads them
out of this Plexora and labels each cell with the region it is in. Nothing here
labels a cell. This module answers, from the ROI plugin's store, the questions
the page asks before and between runs:

* which project each image of the working file is (`images_of`, shared with
  the gate steps);
* one digest of every project's stored regions, cheap enough for the page's
  four-second poll (`digest`);
* what regions there are, by category and image (`inventory`);
* a fingerprint of the regions a step uses, and what changed since it ran
  (`fingerprint`, `diff`), so an edit to a category the step does not use
  changes nothing;
* how the working file's coordinates map onto each image's pixels
  (`frames`), the frame the regions were drawn in;
* which columns of the working file already hold regions (`existing`).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path

#: The columns a Regions step writes, by default.
DEFAULT_LABEL = "ROI"
#: A cell in no region.
OUTSIDE = "Outside"
#: The cells of an image with no regions among those chosen.
NO_REGIONS = "No regions"
#: The share of an image's cells that must land on the image, once the
#: coordinates are mapped, before its regions are applied.
MIN_ON_IMAGE = 0.9

#: Categorical columns whose names say they hold regions.
_NAMED = re.compile(r"^(roi|rois|region|regions|annotation|annotations)([_ ].*)?$", re.I)


def _projects(document) -> list:
    return [str(p) for p in ((document.get("context") or {}).get("projects") or [])]


def images_of(document, work) -> list[dict]:
    """`[{name, project}]`: each image value of the working file and its
    project, from the one registry (`images.build`). A value no project
    claims is left out."""
    from plexora.plugins.scimap.server import images

    mapping = images.build(document, work)
    out = [{"name": e["value"], "project": e["project"]} for e in mapping["entries"] if e["project"]]
    if not out and not (work or {}).get("images"):
        # Before Prepare: the projects themselves.
        out = [{"name": p, "project": p} for p in _projects(document)[:1]]
    return out


def _primaries(document, work) -> dict:
    """`{project: image value its image shows}` (None when it cannot be told). An image split into separate
    samples (`images` status `pieces`) is named by its own image, which every piece sits on."""
    from plexora.plugins.scimap.server import images

    if not (work or {}).get("images"):
        return {p: p for p in _projects(document)}
    return {p: (v.get("parent") if v["status"] == "pieces" else v["primary"])
            for p, v in images.build(document, work)["projects"].items()}


def _pieces(document, work) -> dict:
    """`{project: {piece values}}` of the images split into separate samples: a region of the image is on each."""
    from plexora.plugins.scimap.server import images

    if not (work or {}).get("images"):
        return {}
    return {p: set(v["values"]) for p, v in images.build(document, work)["projects"].items()
            if v["status"] == "pieces"}


def digest(document) -> str:
    """One digest of every project's stored regions (store bytes only): the notebook's projects and the
    viewer projects of its tissue pieces (pieceprojects.py), where regions drawn after the split are kept."""
    from plexora.plugins.roi.server import service

    pieces = ((document or {}).get("working") or {}).get("piece_projects") or {}
    parts = []
    for project in dict.fromkeys(_projects(document) + sorted(str(p) for p in pieces.values())):
        try:
            parts.append(f"{project}:{service.digest(project)}")
        except Exception:  # noqa: BLE001 -- a project that cannot be read has none
            parts.append(f"{project}:?")
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


#: Each project's inventory by its store digest, and each working file's
#: on-image shares by its stamp: the ROI sheet asks for both on every open, and
#: a cohort's ROI documents and cell coordinates are slow to read again.
_cache_lock = threading.Lock()
_inventories: dict = {}
_shares: dict = {}


def project_digest(project) -> str:
    """The store digest of one project's regions ("" when it has none)."""
    from plexora.plugins.roi.server import service

    try:
        return service.digest(project)
    except Exception:  # noqa: BLE001 -- a project that cannot be read has none
        return ""


def _inventory_of(project) -> dict:
    from plexora.plugins.roi.server import service

    stamp = project_digest(project)
    if stamp:
        with _cache_lock:
            hit = _inventories.get(project)
        if hit and hit[0] == stamp:
            return hit[1]
    try:
        found = service.inventory(project)
    except Exception:  # noqa: BLE001
        return {"revision": None, "categories": [], "features": []}
    # Only a stored document is kept: one with none has nothing worth keeping,
    # and "" would match any later empty read.
    if stamp:
        with _cache_lock:
            if len(_inventories) > 256:
                _inventories.clear()
            _inventories[project] = (stamp, found)
    return found


def inventory(document, work) -> dict:
    """`{images: [{name, project, regions}], categories: [...]}`.

    Categories are merged by label across projects (each project keeps its own
    ids): `{label, color, qc, ids, count, images: {image: n}}`."""
    images = images_of(document, work)
    primaries = _primaries(document, work)
    split = _pieces(document, work)
    by_project = {}
    for image in images:
        by_project.setdefault(image["project"], []).append(image["name"])
    merged, order = {}, []
    out_images, unresolved = [], []
    for project, names in by_project.items():
        found = _inventory_of(project)
        labels = {c["id"]: c for c in found["categories"]}
        shown = primaries.get(project)
        if shown is None:
            # Several image values and nothing says which the image shows:
            # its regions are listed, placed on no cells until the person picks.
            if found["features"]:
                unresolved.append(project)
            shown = f"\0{project}"
        per = {}
        for feature in found["features"]:
            category = labels.get(feature["category_id"]) or {"label": feature["category_id"], "qc": False}
            key = category["label"]
            if key not in merged:
                merged[key] = {"label": key, "color": category.get("color"), "qc": bool(category.get("qc")),
                               "ids": [], "count": 0, "images": {}, "solid": 0}
                order.append(key)
            entry = merged[key]
            if feature["category_id"] not in entry["ids"]:
                entry["ids"].append(feature["category_id"])
            entry["count"] += 1
            entry["images"][shown] = entry["images"].get(shown, 0) + 1
            entry["solid"] += 1 if feature.get("solid") else 0
            per[shown] = per.get(shown, 0) + 1
        for name in names:
            piece = name in split.get(project, ())
            out_images.append({"name": name, "project": project, "regions": per.get(shown if piece else name, 0),
                               "shown": piece or name == shown})
    return {"images": out_images, "categories": [merged[k] for k in order], "unresolved": unresolved}


def selected(params, inv) -> tuple[list, list]:
    """`(categories, qc_categories)` a step uses, by label: what it chose, or
    every non-QC category when it chose nothing."""
    known = {c["label"]: c for c in inv["categories"]}
    chosen = params.get("categories")
    if chosen is None:
        chosen = [c["label"] for c in inv["categories"] if not c["qc"]]
    plain = [c for c in chosen if c in known and not known[c]["qc"]]
    qc = [c for c in (params.get("qc") or []) if c in known and known[c]["qc"]]
    return plain, qc


def listing(document, work, only=None) -> list:
    """Every region of every image, one row each, for the Regions sheet:
    `{id, project, image, name, category, color, qc, method, origin, solid,
    locked, cat_locked}`.
    A region is its project's (ids are unique within a project only), placed
    on the image value its project's image shows. `only`: the projects to
    list (the rest are left out), for a page that has the others already."""
    primaries = _primaries(document, work)
    rows = []
    seen = set()
    for image in images_of(document, work):
        project = image["project"]
        if project in seen or (only is not None and project not in only):
            continue
        seen.add(project)
        shown = primaries.get(project)
        found = _inventory_of(project)
        labels = {c["id"]: c for c in found["categories"]}
        for feature in found["features"]:
            category = labels.get(feature["category_id"]) or {"label": feature["category_id"]}
            rows.append({"id": feature["id"], "project": project, "image": shown,
                         "name": feature.get("name") or "", "category": category["label"],
                         "color": category.get("color"), "qc": bool(category.get("qc")),
                         "method": feature.get("method"), "origin": feature.get("origin") or "viewer",
                         "solid": bool(feature.get("solid")), "hash": feature["hash"],
                         "locked": bool(feature.get("locked")), "cat_locked": bool(category.get("locked"))})
    return rows


def skipped(params) -> dict:
    """`{project: set(ids)}`: the regions a step leaves out (`skip`)."""
    out = {}
    for project, ids in ((params or {}).get("skip") or {}).items():
        if isinstance(ids, list) and ids:
            out[str(project)] = {str(i) for i in ids}
    return out


def column_name(value) -> str:
    """A column's name as typed, with nothing the file cannot hold (a slash would nest it)."""
    return re.sub(r"[/\\]+", "_", str(value or "")).strip()


def column_map(params, label) -> dict:
    """`{category: column}` of the categories a step saves in a column other than `label` (`columns`)."""
    given = (params or {}).get("columns")
    out = {}
    for category, column in (given.items() if isinstance(given, dict) else ()):
        name = column_name(column)
        if name and name != label:
            out[str(category)] = name
    return out


# -- one region's outline between the image's pixels and the working file ----------


def _affine(matrix, geometry):
    (a, b, c), (d, e, f) = matrix

    def ring(points):
        return [[a * float(x) + b * float(y) + c, d * float(x) + e * float(y) + f] for x, y, *_ in points]

    if geometry["type"] == "Polygon":
        return {"type": "Polygon", "coordinates": [ring(r) for r in geometry["coordinates"]]}
    return {"type": "MultiPolygon", "coordinates": [[ring(r) for r in p] for p in geometry["coordinates"]]}


def inverse(matrix):
    """The 2x3 affine that undoes `matrix`."""
    import numpy as np

    full = np.vstack([np.asarray(matrix, dtype=float), [0.0, 0.0, 1.0]])
    back = np.linalg.inv(full)
    return [list(map(float, back[0])), list(map(float, back[1]))]


def to_pixels(frame, geometry):
    """An outline drawn over the working file's cells, in the image's pixels."""
    return _affine(frame["xy"], geometry)


def from_pixels(frame, geometry):
    """A stored outline (image pixels), in the working file's coordinates."""
    return _affine(inverse(frame["xy"]), geometry)


def features(document, work, categories, skip=None) -> list:
    """`[[image, id, hash, name, category]]` of the regions in `categories`
    (labels), sorted: what a step's labels are made from. `skip`
    (`{project: ids}`) leaves single regions out."""
    wanted = set(categories)
    skip = skip or {}
    rows = []
    images = images_of(document, work)
    primaries = _primaries(document, work)
    by_project = {}
    for image in images:
        by_project.setdefault(image["project"], []).append(image["name"])
    for project, names in by_project.items():
        shown = primaries.get(project)
        if shown is None:
            continue
        found = _inventory_of(project)
        labels = {c["id"]: c["label"] for c in found["categories"]}
        for feature in found["features"]:
            label = labels.get(feature["category_id"], feature["category_id"])
            if feature["id"] in skip.get(project, ()):
                continue
            if label in wanted and not feature.get("solid"):
                rows.append([shown, feature["id"], feature["hash"], feature["name"], label])
    return sorted(rows)


def fingerprint(rows) -> str:
    return hashlib.sha1(repr(rows).encode()).hexdigest()[:16]


def diff(before, after) -> dict:
    """`{added, reshaped, renamed, moved, deleted}` between two `features` lists."""
    old = {(r[0], r[1]): r for r in before or []}
    new = {(r[0], r[1]): r for r in after or []}
    out = {"added": 0, "reshaped": 0, "renamed": 0, "moved": 0, "deleted": 0}
    for key, row in new.items():
        was = old.get(key)
        if was is None:
            out["added"] += 1
            continue
        if was[2] != row[2]:
            out["reshaped"] += 1
        if was[3] != row[3]:
            out["renamed"] += 1
        if was[4] != row[4]:
            out["moved"] += 1
    out["deleted"] = sum(1 for key in old if key not in new)
    return out


def describe_diff(change) -> str:
    words = [("added", "added"), ("reshaped", "reshaped"), ("renamed", "renamed"),
             ("moved", "moved to another category"), ("deleted", "deleted")]
    return " · ".join(f"{change[k]} {w}" for k, w in words if change.get(k))


# -- coordinates ----------------------------------------------------------------


def _correction_scales(project) -> dict:
    """The x/y scales the viewer reads this project's table with (a table
    correction), `{}` when it reads it as written."""
    from plexora import api
    from plexora.server.models import table_correction

    try:
        spec = api.project_data(project).project.dataset
    except Exception:  # noqa: BLE001
        return {}
    return table_correction._scales(getattr(spec, "correction", None))


def frames(document, work) -> dict:
    """`{image: {"xy": [[a, b, c], [d, e, f]]}}`, the working file's
    coordinates to the image's pixels, or `{image: {"error": why}}`.

    The working file keeps its reader's coordinates: microns for a Xenium run
    (the record says `coordinates: "um"`), else the table's own numbers. The
    viewer draws regions in the image's level-0 pixels and reads a table
    through its correction, so microns are divided by the pixel size and a
    corrected table is scaled as the viewer scales it."""
    unit = (work or {}).get("coordinates") or "px"
    pixel = (work or {}).get("pixel_size") or {}
    out = {}
    for image in images_of(document, work):
        project = image["project"]
        if unit == "um":
            size = pixel.get(project) if isinstance(pixel, dict) else None
            try:
                size = float(size)
            except (TypeError, ValueError):
                size = 0.0
            if size <= 0:
                out[image["name"]] = {"error": f"{project} has no pixel size, so its microns cannot be "
                                               "placed on the image. Set the pixel size in the viewer."}
                continue
            sx = sy = 1.0 / size
        else:
            scales = _correction_scales(project)
            sx, sy = float(scales.get("x", 1.0)), float(scales.get("y", 1.0))
        out[image["name"]] = {"xy": [[sx, 0.0, 0.0], [0.0, sy, 0.0]]}
    return out


def on_image(document, work, made) -> dict:
    """`{image: share}` of each image's cells that land on the image once
    mapped by `made` (frames); None where it cannot be told, or where the
    project is a cell table with no image (its blank frame says nothing)."""
    from plexora.plugins.scimap.server import context
    from plexora.plugins.roi.server.repository import ROIRepository
    from scimappro._store import openTable

    import numpy as np

    x_col = work.get("x_column") or "X_centroid"
    y_col = work.get("y_column") or "Y_centroid"
    image_col = work.get("image_column") or "imageid"
    listed = images_of(document, work)
    sizes = {p: ROIRepository(p).image_size() if context.has_image(p) else None
             for p in dict.fromkeys(i["project"] for i in listed)}
    # The same file, mapping and image sizes give the same shares: read the
    # cells' coordinates once, not on every open of the ROI sheet.
    key = json.dumps([work_stamp(work), x_col, y_col, image_col, made,
                      [[i["name"], i["project"], list(sizes[i["project"]] or ())] for i in listed]],
                     default=str)
    with _cache_lock:
        if key in _shares:
            return dict(_shares[key])
    from plexora.plugins.scimap.server import working

    out = {}
    with working.read_turn(work["path"]):
        table = openTable(str(work["path"]), path="", writable=False)
        try:
            xs = np.asarray(table.obsValues(x_col), dtype=float)
            ys = np.asarray(table.obsValues(y_col), dtype=float)
            names = (np.asarray(table.obsValues(image_col)).astype(str)
                     if table.hasObs(image_col) else np.repeat("", len(xs)))
        finally:
            table.close()
    for image in listed:
        frame = made.get(image["name"]) or {}
        if "xy" not in frame:
            out[image["name"]] = None
            continue
        width, height = sizes[image["project"]] or (None, None)
        rows = names == image["name"] if names.size and (names != "").any() else np.ones(len(xs), bool)
        if not width or not height or not rows.any():
            out[image["name"]] = None
            continue
        (a, b, c), (d, e, f) = frame["xy"]
        px = a * xs[rows] + b * ys[rows] + c
        py = d * xs[rows] + e * ys[rows] + f
        inside = (px >= 0) & (px <= width) & (py >= 0) & (py <= height)
        out[image["name"]] = float(inside.mean())
    if work_stamp(work):
        with _cache_lock:
            if len(_shares) > 32:
                _shares.clear()
            _shares[key] = dict(out)
    return out


def data_of(document) -> str:
    """The data the ROIs label: that of the step there is (a save runs it again), else the data in use, where a new
    step starts. All cells when that data has no file."""
    from plexora.plugins.scimap.server import notebooks

    step = next((c for c in reversed(document.get("cells") or []) if c.get("tool") == "regions"), None)
    wanted = notebooks.data_id_of(document, step) if step else document.get("data_current")
    if not wanted or wanted == notebooks.MAIN or notebooks.data_object(document, wanted) is None:
        return notebooks.MAIN
    return wanted if notebooks.work_of(document, wanted).get("exists") else notebooks.MAIN


def work_stamp(work) -> str:
    """The working file's version: its path, size and modification time ("" when it cannot be read)."""
    path = (work or {}).get("path")
    if not path:
        return ""
    try:
        st = Path(path).stat()
    except OSError:
        return ""
    return f"{path}|{st.st_size}|{st.st_mtime_ns}"


# -- what the working file holds already ----------------------------------------------


def existing(document, work) -> list:
    """`[{name, kind, values}]`: columns of the working file that hold regions.

    A column an earlier Regions step made (`step`), the viewer's "Map to
    cells" pair (`<prefix>_category`, `<prefix>_name`), QC regions synced by
    SCIMAP Pro (`plexora_qc_region`), and categorical columns named for
    regions (`roi`, `region*`, `annotation*`)."""
    columns = {c["name"]: c for c in (work or {}).get("columns") or [] if c.get("kind") == "category"}
    found = {}
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        if cell.get("tool") != "regions" or run.get("status") != "done":
            continue
        made = list(run.get("outputs") or []) + list((run.get("effective") or {}).get("writes_columns") or [])
        added = ((run.get("effective") or {}).get("regions") or {}).get("added") or {}
        for spec in made:
            kind, _, name = str(spec).partition(":")
            if kind == "obs" and name in columns and name not in added and not name.endswith("_before_ROIs"):
                found[name] = "step"
    for name in columns:
        if name in found:
            continue
        if name.endswith("_category") and f"{name[:-len('_category')]}_name" in columns:
            found[name] = "viewer"
            found[f"{name[:-len('_category')]}_name"] = "viewer"
        elif name in ("plexora_qc_region",):
            found[name] = "qc"
        elif _NAMED.match(name):
            found[name] = "named"
    return [{"name": name, "kind": kind, "values": int(columns[name].get("n") or 0)}
            for name, kind in found.items()]


def free_label(base, work, own=()) -> str:
    """`base`, or `<base>_viewer` (then numbered) when the working file has
    a column of that name this step did not make."""
    taken = {c["name"] for c in (work or {}).get("columns") or []} - set(own)
    if base not in taken and f"{base}_name" not in taken:
        return base
    name, i = f"{base}_viewer", 2
    while name in taken or f"{name}_name" in taken:
        name, i = f"{base}_viewer{i}", i + 1
    return name
