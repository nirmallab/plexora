"""Regions from other tools' files: QuPath's GeoJSON and OMERO's CSV.

The analysis notebook reads these through SCIMAP Pro (`hl.rois.read`). The ROI
tool cannot: SCIMAP Pro is not part of a plain install or the website. So this
is a reader of its own, written to give the same regions as SCIMAP Pro's for
the same file -- which annotations count, what is skipped and why, what a
region is called and which category it lands in. The rules are SCIMAP Pro's
(scimappro/hl/_viewers/qupath.py and hl/addExternalROI.py `_omeroRegions`);
`plugins/roi/tests/test_roi_external.py` holds the two readers to each other
when SCIMAP Pro is installed.

A QuPath export (Objects > Export as GeoJSON) is a FeatureCollection, a bare
array of Features or one Feature, in full-resolution image pixels, y down: the
frame the ROI store keeps. Only annotations are regions; detections, cells and
tiles are counted and skipped, as are points and lines.

An OMERO export is a CSV: either the exporter's own layout (`Name`, `type`,
`all_points`, one row per shape) or a table of WKT polygons in a `geometry`,
`polygon` or `roi` column. Ellipses become polygons; points, lines and labels
enclose nothing and are skipped. A table may name each region's image.

Neither format says what image size it was drawn at, so a file drawn on a
downsampled copy is placed with a scale (file pixels per image pixel) and an
offset (file pixels), as in the notebook: `file = scale * pixel + offset`.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from pathlib import Path

#: The tools this reader knows, and the category a region with none lands in.
TOOL_LABELS = {"qupath": "QuPath", "omero": "OMERO"}

_SUFFIXES = {".geojson": "json", ".json": "json", ".csv": "csv", ".tsv": "csv", ".txt": "csv"}

#: QuPath 0.2 wrote an object's class in `id`, before `objectType` existed.
_LEGACY_TYPES = {
    "PathAnnotationObject": "annotation",
    "PathDetectionObject": "detection",
    "PathCellObject": "cell",
    "PathTileObject": "tile",
    "TMACoreObject": "tma_core",
}

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")

#: Vertices kept in an ellipse's outline: SCIMAP Pro buffers a unit circle at
#: 64 segments a quadrant, which this matches.
_ELLIPSE_QUAD_SEGS = 64


class NotExternal(ValueError):
    """The file is a Plexora export, which the ordinary import reads."""


def kind_of(filename, text):
    """`"qupath"`, `"omero"` or `"plexora"` for a file's name and text."""
    suffix = Path(str(filename or "")).suffix.lower()
    if _SUFFIXES.get(suffix) == "csv":
        return "omero"
    document = _json(filename, text)
    if isinstance(document, dict) and isinstance(document.get("plexora"), dict):
        return "plexora"
    return "qupath"


def read(filename, text):
    """`{tool, regions, skipped, images}` of one file.

    `regions`: one dict per region -- `id`, `name`, `category`, `color` (a
    `#rrggbb` the file gave the category, or None), `image` (OMERO's image
    column, or None), `bounds` (`[minx, miny, maxx, maxy]`, file pixels) and
    `geometry` (GeoJSON Polygon or MultiPolygon, file pixels). `skipped`: a
    count per reason. `images`: the distinct images an OMERO table names.

    Raises NotExternal for a Plexora export and ValueError for anything that
    cannot be read, with the reason in words.
    """
    tool = kind_of(filename, text)
    if tool == "plexora":
        raise NotExternal("a Plexora export")
    if tool == "qupath":
        regions, skipped = _qupath(_json(filename, text))
    else:
        regions, skipped = _omero(filename, text)
    for region in regions:
        region["bounds"] = _bounds(region["geometry"])
    images = sorted({r["image"] for r in regions if r["image"] is not None})
    return {"tool": tool, "regions": regions, "skipped": skipped, "images": images}


def placed(geometry, scale=1.0, offset=(0.0, 0.0)):
    """A file's outline in image pixels: `pixel = (file - offset) / scale`."""
    s = float(scale if scale is not None else 1.0)
    if not math.isfinite(s) or s <= 0:
        raise ValueError("the scale is a positive number (file pixels per image pixel)")
    ox, oy = (float(v) for v in (offset or (0.0, 0.0)))
    if not (math.isfinite(ox) and math.isfinite(oy)):
        raise ValueError("the offset is two numbers, in file pixels")

    def ring(points):
        return [[(x - ox) / s, (y - oy) / s] for x, y, *_ in points]

    if geometry["type"] == "Polygon":
        return {"type": "Polygon", "coordinates": [ring(r) for r in geometry["coordinates"]]}
    return {"type": "MultiPolygon",
            "coordinates": [[ring(r) for r in part] for part in geometry["coordinates"]]}


def to_document(found, filename, scale=1.0, offset=(0.0, 0.0), image=None, ids=None):
    """The regions as a document `geojson.import_features` takes.

    Every region keeps its file's name and id in `origin`, and lands in the
    category its file gave it -- or one named for the tool -- matched by label
    against the categories this project already has.
    """
    tool = found["tool"]
    wanted = set(str(i) for i in ids) if ids is not None else None
    name = Path(str(filename or "")).name
    features = []
    for region in found["regions"]:
        if wanted is not None and region["id"] not in wanted:
            continue
        if image is not None and region["image"] is not None and region["image"] != image:
            continue
        properties = {
            "name": region["name"],
            "category": region["category"] or TOOL_LABELS[tool],
            "method": "imported",
            "origin": {"source": tool, "file": name, "id": region["id"]},
        }
        if region["color"]:
            properties["category_color"] = region["color"]
        features.append({"type": "Feature", "id": region["id"],
                         "geometry": placed(region["geometry"], scale, offset),
                         "properties": properties})
    return {"type": "FeatureCollection", "features": features}


# -- QuPath -------------------------------------------------------------------


def _json(filename, text):
    try:
        # utf-8-sig: Windows tools start a file with a byte-order mark.
        if isinstance(text, bytes):
            text = text.decode("utf-8-sig")
        return json.loads(text.lstrip("\ufeff"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"{Path(str(filename or 'the file')).name} is not a GeoJSON file ({exc})") from exc


def _features(document):
    if isinstance(document, list):
        return document
    if isinstance(document, dict) and document.get("type") == "FeatureCollection":
        return list(document.get("features") or [])
    if isinstance(document, dict) and document.get("type") == "Feature":
        return [document]
    found = document.get("type") if isinstance(document, dict) else type(document).__name__
    raise ValueError("a QuPath export is a GeoJSON FeatureCollection, an array of Features "
                     f"or one Feature; this is '{found}'")


def _object_type(feature):
    properties = feature.get("properties") or {}
    kind = properties.get("objectType")
    if kind:
        return str(kind).lower()
    # A Feature that says nothing of its class is taken as drawn by hand.
    return _LEGACY_TYPES.get(str(feature.get("id") or "")) or "annotation"


def _classification(properties):
    """`(name, colour)` of a QuPath classification; `("", None)` without one."""
    found = properties.get("classification")
    if isinstance(found, str):
        return found, None
    if not isinstance(found, dict):
        return "", None
    name = str(found.get("name") or "")
    rgb = found.get("color")
    if isinstance(rgb, (list, tuple)) and len(rgb) >= 3:
        try:
            return name, "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(v))) for v in rgb[:3]))
        except (TypeError, ValueError):
            return name, None
    packed = found.get("colorRGB")
    if isinstance(packed, int) and not isinstance(packed, bool):
        return name, "#{:06x}".format(packed & 0xFFFFFF)
    return name, None


def _qupath(document):
    regions, skipped, counters = [], {}, {}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    for index, feature in enumerate(_features(document)):
        if not isinstance(feature, dict):
            skip("empty")
            continue
        kind = _object_type(feature)
        if kind != "annotation":
            skip(kind)
            continue
        geometry = feature.get("geometry")
        if not geometry:
            skip("empty")
            continue
        if geometry.get("type") not in ("Polygon", "MultiPolygon"):
            skip("no area")
            continue
        area = _area_geometry(geometry)
        if area is None:
            skip("no area")
            continue
        properties = dict(feature.get("properties") or {})
        category, color = _classification(properties)
        # QuPath 0.3+ gives every object a UUID; a 0.2 export only its class.
        fid = feature.get("id")
        fid = str(fid) if fid and str(fid) not in _LEGACY_TYPES else f"qupath-{index}"
        # An unnamed region is called after its category, numbered within it,
        # as SCIMAP Pro calls it: "Stroma 1", "Stroma 2", "Region 1".
        counters[category] = counters.get(category, 0) + 1
        name = str(properties.get("name") or "") or f"{category or 'Region'} {counters[category]}"
        regions.append({"id": fid, "name": name, "category": category,
                        "color": color, "image": None, "geometry": area})
    return regions, skipped


# -- OMERO --------------------------------------------------------------------


def _omero(filename, text):
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig")
    text = text.lstrip("\ufeff")
    suffix = Path(str(filename or "")).suffix.lower()
    delimiter = "\t" if suffix == ".tsv" else ","
    if suffix == ".txt":
        try:
            delimiter = csv.Sniffer().sniff(text[:4096], delimiters=",\t;").delimiter
        except csv.Error:
            delimiter = ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    columns = list(rows[0].keys()) if rows else next(csv.reader(io.StringIO(text), delimiter=delimiter), [])
    lowered = {str(c).strip().lower(): c for c in columns if c is not None}
    naming = lowered.get("name")
    if naming is None:
        raise ValueError(f"an OMERO ROI table names its regions in a 'Name' column; this one has "
                         f"{', '.join(str(c) for c in columns) or 'no columns'}")

    regions, skipped = [], {}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    if "all_points" in lowered:
        points_column, type_column = lowered["all_points"], lowered.get("type")
        id_column = lowered.get("id")
        seen = set()
        for row in rows:
            # One region per shape: a shape listed twice is one region.
            if id_column is not None:
                key = row.get(id_column)
                if key in seen:
                    continue
                seen.add(key)
            numbers = [float(v) for v in _NUMBER.findall(str(row.get(points_column) or ""))]
            points = [numbers[i:i + 2] for i in range(0, len(numbers) - 1, 2)]
            kind = str(row.get(type_column) or "Polygon").strip() if type_column is not None else "Polygon"
            if kind in ("Rectangle", "Polygon", "Polyline"):
                # A polyline is closed: someone who drew round a region with
                # the line tool meant the region.
                geometry = _area_geometry({"type": "Polygon", "coordinates": [points]}) if len(points) >= 3 else None
            elif kind == "Ellipse":
                geometry = _ellipse(points) if len(points) >= 4 else None
            elif kind in ("Point", "Line", "Label"):
                geometry = None
            else:
                raise ValueError(f"unrecognised OMERO ROI type '{kind}': polygons, polylines, rectangles "
                                 f"and ellipses enclose an area; points, lines and labels are skipped")
            if geometry is None:
                skip(kind.lower() if kind in ("Point", "Line", "Label") else "no area")
                continue
            regions.append(_omero_region(row, len(regions), naming, geometry, lowered, (points_column, naming)))
    else:
        geometry_column = next((lowered[name] for name in ("geometry", "polygon", "roi")
                                if name in lowered and lowered[name] != naming), None)
        if geometry_column is None:
            raise ValueError("an OMERO ROI table needs an all_points column (OMERO's export) or a "
                             "geometry, polygon or roi column of WKT polygons")
        for row in rows:
            value = row.get(geometry_column)
            geometry = _wkt_area(value) if isinstance(value, str) and value.strip() else None
            if geometry is None:
                skip("no area")
                continue
            regions.append(_omero_region(row, len(regions), naming, geometry, lowered, (geometry_column, naming)))
    return regions, skipped


def _omero_region(row, index, naming, geometry, lowered, taken):
    """One region; `index` counts the regions kept, as SCIMAP Pro numbers them."""
    image_column = next((lowered[name] for name in ("imageid", "image_id", "image")
                         if name in lowered and lowered[name] not in taken), None)
    image = row.get(image_column) if image_column is not None else None
    return {"id": str(index), "name": str(row.get(naming) or ""), "category": "", "color": None,
            "image": str(image) if image not in (None, "") else None, "geometry": geometry}


def _ellipse(points):
    """The ellipse OMERO exports as its four ends: two vertices, two co-vertices."""
    from shapely import affinity
    from shapely.geometry import Point, mapping

    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = (tuple(p) for p in points[:4])
    cx, cy = (x1 + x2 + x3 + x4) / 4.0, (y1 + y2 + y3 + y4) / 4.0
    width = math.hypot(x2 - x1, y2 - y1)
    height = math.hypot(x4 - x3, y4 - y3)
    if width <= 0 or height <= 0:
        return None
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    circle = Point(cx, cy).buffer(1.0, quad_segs=_ELLIPSE_QUAD_SEGS)
    shape = affinity.rotate(affinity.scale(circle, width / 2, height / 2), angle, origin=(cx, cy))
    return _as_area(mapping(shape))


def _wkt_area(value):
    from shapely import wkt
    from shapely.geometry import mapping

    try:
        shape = wkt.loads(value)
    except Exception:  # shapely raises its own error types for bad WKT
        return None
    if shape.geom_type not in ("Polygon", "MultiPolygon"):
        return None
    return _area_geometry(mapping(shape))


# -- geometry -----------------------------------------------------------------


def _area_geometry(geometry):
    """A Polygon or MultiPolygon that encloses an area, made valid as SCIMAP
    Pro makes it (`make_valid`), as plain GeoJSON lists; None for none."""
    from shapely import make_valid
    from shapely.geometry import mapping, shape

    try:
        found = shape(geometry)
    except Exception:  # malformed coordinates
        return None
    if not found.is_valid:
        found = make_valid(found)
    if found.is_empty or found.area <= 0:
        return None
    return _as_area(mapping(found))


def _as_area(mapped):
    """Only the polygons of a (possibly mixed) geometry, as lists."""
    def ring(coords):
        return [[float(x), float(y)] for x, y, *_ in coords]

    polygons = []

    def collect(item):
        kind = item.get("type")
        if kind == "Polygon":
            polygons.append([ring(r) for r in item["coordinates"]])
        elif kind == "MultiPolygon":
            polygons.extend([[ring(r) for r in part] for part in item["coordinates"]])
        elif kind == "GeometryCollection":
            for child in item.get("geometries") or []:
                collect(child)

    collect(mapped)
    if not polygons:
        return None
    if len(polygons) == 1:
        return {"type": "Polygon", "coordinates": polygons[0]}
    return {"type": "MultiPolygon", "coordinates": polygons}


def _bounds(geometry):
    xs, ys = [], []
    parts = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    for part in parts:
        for x, y in part[0]:
            xs.append(x)
            ys.append(y)
    return [min(xs), min(ys), max(xs), max(ys)]
