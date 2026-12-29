"""Regions the Regions sheet reads: files dropped on it, stored outlines, and cells per region.

Every reading of a region file and every count goes through SCIMAP Pro (`hl.rois.read`, `hl.rois.count`), the
same reading and point-in-polygon test the step's run uses, so a count shown before saving is the count the run
writes. Plexora only keeps the dropped file in the notebook's folder and converts coordinates.

Three frames meet here:

* the working file's coordinates, in which the sheet draws the cells (and any outline over them);
* the image's level-0 pixels, in which the ROI store keeps every region (`regions.frames` maps the first to
  this one, per image);
* a file's own pixels: a QuPath or OMERO export of the same image, perhaps at another resolution. The person
  confirms a scale (file pixels per image pixel) and an offset; `file = scale * pixel + offset`.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path

from plexora.plugins.scimap.server import regions, store
from plexora.plugins.scimap.server.adapter import RunError

#: Largest region file accepted.
MAX_BYTES = 50 * 1024 * 1024
#: Vertices per outline sent to the page for drawing.
BUDGET = 300
#: What SCIMAP Pro's reader leaves out, as the sheet says it.
SKIPPED = {"no area": "with no area (a line or a point)"}
_SUFFIXES = {".geojson": "json", ".json": "json", ".csv": "csv", ".tsv": "csv", ".txt": "csv"}

_cache_lock = threading.Lock()
_counts_cache: dict = {}
_reads_cache: dict = {}


def _folder(notebook_id) -> Path:
    folder = store.notebook_dir(notebook_id) / "region_files"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _need(feature):
    from plexora.plugins.scimap.server import install

    if not install.supports(feature):
        raise RunError("not_available", install.why_not(feature))


def _given_name(path: Path) -> str:
    """The name the person's file had (kept beside it), not the token it is stored under."""
    meta = path.with_suffix(".meta.json")
    try:
        return json.loads(meta.read_text(encoding="utf-8")).get("name") or path.name
    except (OSError, ValueError):
        return path.name


#: The columns an OMERO table names its image in, the readable one first (`image_id` is a number of the server's).
_IMAGE_COLUMNS = ("image_name", "imagename", "image", "imageid", "image_id")
#: The columns it names a region in.
_NAME_COLUMNS = ("name", "roi_name", "text", "label")
_SHAPES = ("all_points", "geometry", "polygon", "roi")
_IMAGE = "__image__"


def _omero_table(path: Path):
    """An OMERO export with its regions named in `Name` and its images, when it says them, in `_IMAGE`.

    The export names the image as OMERO knows it ("501"), never as the notebook does: read as it is, no cell was in
    any region, and a file over several images put them all on one."""
    import pandas as pd

    name = _given_name(path)
    try:
        table = pd.read_csv(path, sep=None, engine="python", encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001 - whatever a file that is no table raises
        raise RunError("invalid_input", f"{name} could not be read as a table.") from exc
    lowered = {str(c).strip().lower(): c for c in table.columns}
    if not any(c in lowered for c in _SHAPES):
        raise RunError("invalid_input", f"{name} holds no ROI outlines. Export the ROIs from OMERO as a CSV with an "
                                        f"all_points column.")
    named = [lowered[c] for c in _NAME_COLUMNS if c in lowered]
    names = pd.Series([None] * len(table), index=table.index, dtype=object)
    for column in named:
        said = table[column].map(lambda v: str(v).strip() if pd.notna(v) and str(v).strip() else None)
        names = names.where(names.notna(), said)
    images = next((table[lowered[c]].map(lambda v: "" if pd.isna(v) else str(v)) for c in _IMAGE_COLUMNS
                   if c in lowered), None)
    table = table.drop(columns=[lowered[c] for c in _IMAGE_COLUMNS if c in lowered])
    table["Name"] = [v or f"ROI {i + 1}" for i, v in enumerate(names)]
    if images is not None:
        table[_IMAGE] = images
    return table


def _tool_of(path: Path):
    """`(tool, roi)`: which reader, and what to hand it. A Plexora export from
    another project names that project's image: the name is dropped, the
    person places the file on an image here."""
    if _SUFFIXES.get(path.suffix.lower()) == "csv":
        return "omero", _omero_table(path)
    try:
        # utf-8-sig: Windows tools start a file with a byte-order mark, which plain utf-8 refused.
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise RunError("invalid_input", f"{_given_name(path)} is not a GeoJSON file, or it is cut short.") from exc
    if isinstance(document, dict) and isinstance(document.get("plexora") or document.get("bridge"), dict):
        member = dict(document.get("plexora") or document.get("bridge"))
        member.pop("image_id", None)
        member.pop("datasource", None)
        features = []
        for feature in document.get("features") or []:
            properties = {k: v for k, v in (feature.get("properties") or {}).items() if k != "image_id"}
            features.append({**feature, "properties": properties})
        return "plexora", {"type": "FeatureCollection", "features": features, "plexora": member}
    return "qupath", document


def _skipped_words(skipped) -> str:
    left = ", ".join(f"{v} {SKIPPED.get(k, k)}" for k, v in (skipped or {}).items() if v)
    return f" to use ({left} skipped)" if left else ""


def parse(notebook_id, filename, data: bytes) -> dict:
    """Keep a dropped file with the notebook and read its regions."""
    _need("region_files")
    name = Path(str(filename or "regions.geojson")).name
    suffix = Path(name).suffix.lower()
    if suffix not in _SUFFIXES:
        raise RunError("invalid_input", f"{name}: an ROI file is .geojson, .json or .csv (OMERO).")
    if len(data) > MAX_BYTES:
        raise RunError("invalid_input", f"{name} is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    token = uuid.uuid4().hex[:12]
    path = _folder(notebook_id) / f"{token}{suffix}"
    path.write_bytes(data)
    (path.with_suffix(".meta.json")).write_text(json.dumps({"name": name, "file": path.name}), encoding="utf-8")
    document = store.load(notebook_id)
    try:
        read = regions_of(document, token)
    except RunError:
        # A file that cannot be read is not kept: it and its name file stayed behind on every failed drop.
        path.unlink(missing_ok=True)
        path.with_suffix(".meta.json").unlink(missing_ok=True)
        raise
    if not read["regions"]:
        path.unlink(missing_ok=True)
        path.with_suffix(".meta.json").unlink(missing_ok=True)
        raise RunError("invalid_input", f"{name} holds no ROIs{_skipped_words(read['skipped'])}.")
    from plexora.plugins.scimap.server import notebooks

    work = notebooks.work_of(document, regions.data_of(document))
    images = [{"name": i["name"], "project": i["project"]} for i in regions.images_of(document, work)]
    names = [i["name"] for i in images]
    said = list(dict.fromkeys(r["image"] for r in read["regions"] if r["image"]))
    by_name = match_image(name, names)
    # A file over several images is placed image by image; one image named in the file beats the file's name.
    parts = [{"image": s, "match": match_image(s, names), "ids": [r["id"] for r in read["regions"] if r["image"] == s]}
             for s in said] if len(said) > 1 else []
    return {"file": token, "name": name, "tool": read["tool"], "skipped": read["skipped"],
            "regions": [{k: v for k, v in r.items() if k != "full"} for r in read["regions"]],
            "match": (match_image(said[0], names) if len(said) == 1 else None) or by_name, "parts": parts,
            "images": images}


def _path_of(document, token) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", token or ""):
        raise RunError("invalid_input", "That ROI file is not one this notebook kept.")
    folder = store.notebook_dir(document["id"]) / "region_files"
    found = [p for p in folder.glob(f"{token}.*") if not p.name.endswith(".meta.json")] if folder.exists() else []
    if not found:
        raise RunError("invalid_input", "That ROI file is gone; drop it again.")
    return found[0]


def regions_of(document, token) -> dict:
    """`{tool, name, regions: [{id, name, category, bounds, area, outline, full}], skipped}` of a kept file,
    in the file's own pixels (`full` is the whole outline, `outline` thinned for drawing)."""
    from scimappro.hl import rois

    from plexora.plugins.roi.server.service import _thinned

    path = _path_of(document, token)
    key = (str(path), path.stat().st_mtime)
    with _cache_lock:
        if key in _reads_cache:
            return _reads_cache[key]
    tool, roi = _tool_of(path)
    try:
        read = rois.read(roi, tool=tool, imageId=_IMAGE, vertexBudget=0)
    except Exception as exc:  # noqa: BLE001 - a wrong outline raises the geometry library's own errors
        raise RunError("invalid_input", f"{_given_name(path)}: {exc}") from exc
    # The cells are counted on the image the person chose, whatever the file calls it.
    if tool == "omero":
        roi = roi.drop(columns=[_IMAGE], errors="ignore")
    meta_path = path.with_suffix(".meta.json")
    name = json.loads(meta_path.read_text(encoding="utf-8")).get("name") if meta_path.exists() else path.name
    out = {"tool": tool, "name": name, "path": str(path), "roi": roi, "skipped": read["skipped"], "regions": [
        {"id": r["id"], "name": r["name"], "category": r["category"] or r["name"] or "", "bounds": r["bounds"],
         "area": r["area"], "image": (r.get("image") or None) if tool == "omero" else None,
         "outline": _thinned(r["outline"], BUDGET), "full": r["outline"]} for r in read["regions"]]}
    with _cache_lock:
        _reads_cache[key] = out
    return out


def match_image(filename, names) -> str | None:
    """The image a file is most likely of: the longest image name in its file
    name (case and separators ignored), or the only image."""
    if len(names) == 1:
        return names[0]
    flat = re.sub(r"[^a-z0-9]", "", str(filename).lower())
    best = None
    for name in names:
        key = re.sub(r"[^a-z0-9]", "", str(name).lower())
        if key and key in flat and (best is None or len(key) > len(re.sub(r"[^a-z0-9]", "", best.lower()))):
            best = name
    return best


def _combined(frame, scale, offset):
    """Cells -> file pixels: the image's frame, then the file's scale and offset."""
    s = float(scale or 1.0)
    ox, oy = (float(v) for v in (offset or (0.0, 0.0)))
    (a, b, c), (d, e, f) = frame["xy"]
    return [[s * a, s * b, s * c + ox], [s * d, s * e, s * f + oy]]


def _context(notebook_id, image):
    from plexora.plugins.scimap.server import notebooks

    document = store.load(notebook_id)
    work = notebooks.work_of(document, regions.data_of(document))
    if not work.get("exists"):
        raise RunError("invalid_input", "Prepare the data first.")
    project = next((i["project"] for i in regions.images_of(document, work) if i["name"] == image), None)
    if project is None:
        raise RunError("invalid_input", f"{image} is not an image of this notebook.")
    frame = regions.frames(document, work).get(image) or {}
    if "xy" not in frame:
        raise RunError("invalid_input", frame.get("error") or f"{image}'s cells cannot be placed on its image.")
    return document, work, project, frame


def _count(work, roi, tool, image, transform, ids=None) -> dict:
    from scimappro.hl import rois

    from plexora.plugins.scimap.server import notebooks

    with notebooks._reading(work["path"]):
        return rois.count(str(work["path"]), roi, tool=tool, imageId=work.get("image_column") or "imageid",
                          xCoordinate=work.get("x_column") or "X_centroid",
                          yCoordinate=work.get("y_column") or "Y_centroid",
                          subset=[image], transform={image: transform}, regions=ids)


def preview(notebook_id, token, image, scale=1.0, offset=(0.0, 0.0)) -> dict:
    """A file placed on `image`: the cells inside each of its regions, and the
    regions that fall mostly off the image (a wrong scale, or the wrong image)."""
    from plexora.plugins.roi.server.repository import ROIRepository

    _need("region_counts")
    document, work, project, frame = _context(notebook_id, image)
    read = regions_of(document, token)
    width, height = ROIRepository(project).image_size()
    s = float(scale or 1.0)
    ox, oy = (float(v) for v in (offset or (0.0, 0.0)))
    off = []
    for region in read["regions"]:
        x0, y0, x1, y1 = region["bounds"]
        # The region's box in image pixels, and how much of it is on the image.
        px0, py0, px1, py1 = (x0 - ox) / s, (y0 - oy) / s, (x1 - ox) / s, (y1 - oy) / s
        if width and height:
            iw = max(0.0, min(px1, width) - max(px0, 0.0))
            ih = max(0.0, min(py1, height) - max(py0, 0.0))
            area = max(1e-9, (px1 - px0) * (py1 - py0))
            if iw * ih / area < 0.5:
                off.append(region["id"])
    counted = _count(work, read["roi"], read["tool"], image, _combined(frame, scale, offset))
    return {"cells": counted["cells"], "of": counted["of"], "off": off,
            "size": [width, height] if width and height else None,
            # The file's outlines in the working file's coordinates, to draw over the cells.
            "matrix": regions.inverse(_combined(frame, scale, offset))}


def counts(notebook_id, image) -> dict:
    """`{cells: {id: n}, of}`: the cells inside each stored region of `image`'s
    project, as the step's run would find them. Kept until the regions or the
    working file change."""
    from plexora.plugins.roi.server import geojson
    from plexora.plugins.roi.server.repository import ROIRepository

    _need("region_counts")
    document, work, project, frame = _context(notebook_id, image)
    repo = ROIRepository(project)
    state = repo.load()
    try:
        stamp = Path(work["path"]).stat().st_mtime
    except OSError:
        stamp = None
    key = (notebook_id, image, project, state["revision"], str(work["path"]), stamp, json.dumps(frame["xy"]))
    with _cache_lock:
        if key in _counts_cache:
            return _counts_cache[key]
    document_out = geojson.export_document(state, project, "notebook")
    document_out["plexora"].pop("image_id", None)
    document_out["plexora"].pop("datasource", None)
    for feature in document_out["features"]:
        feature["properties"].pop("image_id", None)
    counted = _count(work, document_out, "plexora", image, frame["xy"])
    out = {"cells": counted["cells"], "of": counted["of"]}
    with _cache_lock:
        if len(_counts_cache) > 64:
            _counts_cache.clear()
        _counts_cache[key] = out
    return out


def outlines(notebook_id, image) -> dict:
    """The stored regions of `image`'s project, outlined in the working file's
    coordinates (thinned for drawing), with their categories."""
    from plexora.plugins.roi.server import service

    document, work, project, frame = _context(notebook_id, image)
    found = service.outlines(project, budget=BUDGET)
    for feature in found["features"]:
        feature["geometry"] = regions.from_pixels(frame, feature["geometry"])
    found["project"] = project
    found["image"] = image
    return found
