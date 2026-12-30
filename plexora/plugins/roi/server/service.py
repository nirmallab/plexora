"""ROI annotations for a caller that is not the ROI panel.

The panel edits the document through `routes.py`, one batch of operations at a
time against the revision it last read. An agent does the same thing -- through
the same `ROIRepository.apply`, so the revision check, the lock and the
validation are the panel's own -- but it asks in terms of one region at a
time, and it names categories by label rather than by id. That translation is
all this module adds.

Everything takes the `ProjectData` it is handed and reads the table through
it, so a caller holding provider-backed handles (plexora/agent/session.py)
never loads the project the viewer has open. Nothing here writes columns onto
the cells: `cells_in_roi` answers "which cells", and writing the answer into
the table stays `roi.map_to_cells`, an explicit act.
"""

from __future__ import annotations

import uuid

from plexora.plugins.roi.server import geometry as geometry_rules
from plexora.plugins.roi.server import mapping, schema
from plexora.plugins.roi.server.repository import ConflictError, ROIRepository

__all__ = ["ConflictError", "cells_in_roi", "create_roi", "delete_roi", "delete_rois",
           "digest", "get_roi", "inventory", "list_rois", "outlines", "save_regions",
           "update_roi", "summarize"]


def new_id(prefix="roi"):
    """An id the schema accepts, and that nothing else is likely to have."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _state(ds):
    return ROIRepository(ds.name).load()


def _features(state, image=schema.DEFAULT_IMAGE):
    return schema.image_entry(state, image)["features"]


def _category_by_id(state):
    return {category["id"]: category for category in state["categories"]}


def summarize(feature, categories, *, max_vertices=None):
    """One region as an agent sees it: what it is, where it is, how big."""
    bounds = geometry_rules.geometry_bounds(feature["geometry"])
    category = categories.get(feature["category_id"]) or {}
    out = {
        "id": feature["id"],
        "name": feature.get("name") or "",
        "category_id": feature["category_id"],
        "category": category.get("label") or "",
        "color": category.get("color") or schema.DEFAULT_COLOR,
        "locked": bool(feature.get("locked")),
        "visible": bool(feature.get("visible", True)),
        "bounds": list(bounds) if bounds else None,
        "vertex_count": geometry_rules.vertex_count(feature["geometry"]),
        "geometry_type": feature["geometry"].get("type"),
        "notes": feature.get("notes") or "",
        "updated_at": feature.get("updated_at"),
        # Which tool drew it (schema.FEATURE_METHODS); None for shapes drawn
        # before that was recorded.
        "method": (feature.get("flags") or {}).get("method"),
        # Where it was made when not in this viewer (the notebook, a file).
        "origin": dict(feature["origin"]) if feature.get("origin") else None,
        # Which planes of a z-stack it covers; "all" on a flat image.
        "extent": dict(feature.get("extent") or {"kind": "all"}),
        # Its shape through those planes, in brief (the outlines themselves
        # are in the document, and in get_roi's `solid_planes` when asked).
        **({"solid": solid_summary(feature["solid"])} if feature.get("solid") else {}),
    }
    if max_vertices is not None:
        geometry = feature["geometry"]
        if out["vertex_count"] <= max_vertices:
            out["geometry"] = geometry
            out["geometry_truncated"] = False
        else:
            out["geometry"] = None
            out["geometry_truncated"] = True
    return out


def solid_summary(solid):
    """What a region's shape through the planes is, without its outlines."""
    if solid["kind"] in ("contours", "labels"):
        zs = sorted(int(z) for z in solid["planes"])
        out = {"kind": solid["kind"], "planes": len(zs), "z0": zs[0], "z1": zs[-1],
               "keys": list(solid.get("keys") or []), "t": solid.get("t", 0)}
        if solid["kind"] == "labels":
            out["cells"] = len(solid["ids"])
            out["ids"] = list(solid["ids"][:50])
        return out
    return {"kind": "ellipsoid", "z": solid["z"], "rz": solid["rz"], "t": solid.get("t", 0)}


def footprint_of(planes):
    """The outline covering every plane's outline: what a 3-D region covers
    seen from above, stored as its 2-D geometry (geometry.footprint)."""
    return geometry_rules.validate_geometry(geometry_rules.footprint(planes))


def labels_solid(ds, ids, *, t=0, simplify_px=0.5):
    """A `labels` solid for cells `ids` of the project's 3-D mask: each plane's
    outline of those cells, and the ids themselves (membership is by id).

    Reads the mask once over the cells' bounding box: from the object table's
    `bbox_*` columns when the project has them (measure_objects), else found
    in the mask itself. LookupError when the mask is not a 3-D label volume or
    none of the ids is in it.
    """
    import numpy as np

    from plexora.server.utils import mask_polygon

    volume = ds.segmentation.label_volume(t)
    if volume is None:
        raise LookupError("this project's mask is not a 3-D label volume (one id per cell "
                          "across planes), so no region can be made of its cells")
    wanted = np.asarray(sorted({int(v) for v in ids if int(v) > 0}), dtype=np.int64)
    if not wanted.size:
        raise LookupError("name at least one cell (a label id above 0)")
    box = _label_box(ds, wanted, t, volume)
    if box is None:
        raise LookupError("none of those cells is in the mask")
    z0, z1, y0, y1, x0, x1 = box
    planes = {}
    rows, cols = slice(y0, y1 + 1), slice(x0, x1 + 1)
    for z in range(z0, z1 + 1):
        mask = np.isin(volume.read(0, z, z, rows, cols)[0], wanted)
        if not mask.any():
            continue
        shape = mask_polygon.mask_to_shape(mask, (x0, y0), 1.0)
        geometry = (mask_polygon.to_geojson(shape, simplify_px=simplify_px,
                                            max_vertices=mask_polygon.MAX_VERTICES)
                    if shape is not None else None)
        if geometry is not None:
            planes[str(z)] = geometry
    if not planes:
        raise LookupError("none of those cells is in the mask")
    return schema.normalize_solid({"kind": "labels", "ids": wanted.tolist(), "planes": planes,
                                   "t": t})


def _label_box(ds, wanted, t, volume):
    """(z0, z1, y0, y1, x0, x1) around cells `wanted`, inclusive, or None."""
    import numpy as np

    frame = ds.table.geometry() if (ds.table.available and ds.schema) else None
    names = set(frame.columns) if frame is not None else set()
    bbox = {"bbox_z0", "bbox_z1", "bbox_y0", "bbox_y1", "bbox_x0", "bbox_x1", "label"}
    if bbox <= names:
        rows = np.isin(frame["label"].to_numpy(), wanted)
        if "t" in names:
            rows &= frame["t"].to_numpy() == int(t)
        if rows.any():
            part = frame.filter(rows)
            return (int(part["bbox_z0"].min()), int(part["bbox_z1"].max()),
                    int(part["bbox_y0"].min()), int(part["bbox_y1"].max()),
                    int(part["bbox_x0"].min()), int(part["bbox_x1"].max()))
    # No object table: found in the mask, plane by plane in strips.
    found = None
    strip = 1024
    for z in range(volume.depth):
        for y in range(0, volume.height, strip):
            block = volume.read(0, z, z, slice(y, min(volume.height, y + strip)),
                                slice(None))[0]
            hit = np.isin(block, wanted)
            if not hit.any():
                continue
            ys, xs = np.nonzero(hit)
            box = (z, z, y + int(ys.min()), y + int(ys.max()), int(xs.min()), int(xs.max()))
            found = box if found is None else (
                min(found[0], box[0]), max(found[1], box[1]), min(found[2], box[2]),
                max(found[3], box[3]), min(found[4], box[4]), max(found[5], box[5]))
    return found


def digest(project):
    """A fingerprint of a project's stored regions; "" when it has none.

    Cheap: the stored bytes are hashed, not parsed. For readers that poll, such
    as the Analyze notebook's stamp, to notice a change without loading every
    project's document every few seconds.
    """
    return ROIRepository(project).digest()


def _shape_hash(geometry):
    import hashlib
    import json

    text = json.dumps(geometry, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def inventory(project):
    """What regions a project has, small enough to compare and show.

    Returns:
        dict: `revision`, `categories` (id, label, color, `qc` for a QC
        category, `count`), and `features` (id, name, category_id, `hash` of
        the outline, `planes` when it covers only some planes of a stack,
        `solid` when it has a 3-D shape of its own). No geometry: a reader
        that wants the outlines exports the document.
    """
    state = ROIRepository(project).load()
    features = _features(state)
    counts = {}
    for feature in features:
        counts[feature["category_id"]] = counts.get(feature["category_id"], 0) + 1
    return {
        "revision": state["revision"],
        "categories": [{
            "id": category["id"],
            "label": category["label"],
            "color": category.get("color"),
            "qc": str(category["id"]).startswith("qc_"),
            "count": counts.get(category["id"], 0),
            **({"locked": True} if category.get("locked") else {}),
        } for category in state["categories"]],
        "features": [{
            "id": feature["id"],
            "name": feature.get("name") or "",
            "category_id": feature["category_id"],
            "hash": _shape_hash(feature["geometry"]),
            **({"origin": feature["origin"]["source"]} if feature.get("origin") else {}),
            **({"method": feature["flags"]["method"]}
               if (feature.get("flags") or {}).get("method") else {}),
            **({"planes": list(schema.extent_planes(feature["extent"]))}
               if feature.get("extent") and schema.extent_planes(feature["extent"]) else {}),
            **({"solid": True} if feature.get("solid") else {}),
            **({"locked": True} if feature.get("locked") else {}),
        } for feature in features],
    }


def list_rois(ds):
    """(revision, [summary]) for every region on the project's image."""
    state = _state(ds)
    categories = _category_by_id(state)
    return state["revision"], [summarize(feature, categories) for feature in _features(state)]


def get_roi(ds, roi_id, *, max_vertices=2_000):
    """(revision, summary with geometry) for one region; KeyError if absent."""
    state = _state(ds)
    _, feature = schema.find(_features(state), roi_id)
    if feature is None:
        raise KeyError(f"no ROI {roi_id!r} in {ds.name!r}")
    return state["revision"], summarize(feature, _category_by_id(state),
                                        max_vertices=max_vertices)


def _resolve_category(state, label, color=None):
    """(category_id, ops) for a category named `label`, creating it if needed.

    Matched case-insensitively, the rule `_require_unique_label` enforces: two
    categories whose names differ only in case are two the user cannot tell
    apart, so they are the same one here.
    """
    label = schema.clean_text(label)
    if not label:
        raise ValueError("a region needs a category")
    folded = label.casefold()
    for category in state["categories"]:
        if category["label"].casefold() == folded:
            return category["id"], []
    category_id = new_id("cat")
    return category_id, [{"op": "category.create", "category": {
        "id": category_id, "label": label,
        "color": color or schema.DEFAULT_COLOR}}]


def _polygon(points):
    return {"type": geometry_rules.POLYGON,
            "coordinates": [geometry_rules.close_ring([list(map(float, p)) for p in points])]}


def create_roi(ds, *, category, geometry=None, points=None, name="", notes="",
               color=None, base_revision=None, method=None, extent=None, solid=None):
    """Add one region. Returns (before_revision, after_revision, summary).

    `geometry` is GeoJSON (Polygon/MultiPolygon) in full-resolution image
    pixels, or `points` a list of [x, y] vertices for one ring. `method` is
    the tool that drew it (schema.FEATURE_METHODS), kept as `flags.method`.
    """
    repo = ROIRepository(ds.name)
    state = repo.load()
    base = state["revision"] if base_revision is None else base_revision
    if geometry is None:
        if not points:
            raise ValueError("a region needs geometry or points")
        geometry = _polygon(points)
    geometry = geometry_rules.validate_geometry(geometry)
    category_id, ops = _resolve_category(state, category, color)
    roi_id = new_id()
    feature = {"id": roi_id, "category_id": category_id,
               "name": schema.clean_text(name), "geometry": geometry}
    if notes:
        feature["notes"] = notes
    if method:
        feature["flags"] = schema.normalize_flags({"method": method})
    if extent is not None:
        feature["extent"] = extent
    if solid is not None:
        # schema.normalize_solid; the extent follows from it.
        feature["solid"] = solid
        if solid.get("kind") in ("contours", "labels"):
            feature["geometry"] = footprint_of(schema.normalize_solid(solid)["planes"])
    ops.append({"op": "roi.create", "feature": feature})
    after = repo.apply(base, ops)
    _, created = get_roi(ds, roi_id)
    return base, after, created


def update_roi(ds, roi_id, *, name=None, notes=None, category=None, geometry=None,
               points=None, visible=None, locked=None, base_revision=None, method=None,
               extent=None, solid=None, flatten=False):
    """Change one region. Returns (before_revision, after_revision, before, after)."""
    repo = ROIRepository(ds.name)
    state = repo.load()
    base = state["revision"] if base_revision is None else base_revision
    _, before = get_roi(ds, roi_id)
    ops = []
    changes = {}
    if name is not None:
        changes["name"] = name
    if notes is not None:
        changes["notes"] = notes
    if visible is not None:
        changes["visible"] = bool(visible)
    if locked is not None:
        changes["locked"] = bool(locked)
    if extent is not None:
        changes["extent"] = extent
    if category is not None:
        category_id, category_ops = _resolve_category(state, category)
        ops.extend(category_ops)
        changes["category_id"] = category_id
    if changes:
        ops.append({"op": "roi.update_properties", "id": roi_id, "changes": changes})
    if geometry is None and points:
        geometry = _polygon(points)
    if solid is not None or flatten:
        # The shape through the planes, its footprint and its planes together.
        op = {"op": "roi.set_solid", "id": roi_id, "solid": None if flatten else solid}
        if solid is not None and solid.get("kind") == "contours":
            op["geometry"] = footprint_of(schema.normalize_solid(solid)["planes"])
        elif geometry is not None:
            op["geometry"] = geometry
        if flatten and extent is not None:
            op["extent"] = extent
        ops.append(op)
        geometry = None
    if geometry is not None:
        op = {"op": "roi.update_geometry", "id": roi_id, "geometry": geometry}
        if method:
            flags = dict((before or {}).get("flags") or {})
            flags["method"] = method
            op["flags"] = flags
        ops.append(op)
    if not ops:
        return base, base, before, before
    after_revision = repo.apply(base, ops)
    _, after = get_roi(ds, roi_id)
    return base, after_revision, before, after


def delete_roi(ds, roi_id, *, base_revision=None):
    """Remove one region. Returns (before_revision, after_revision, deleted)."""
    repo = ROIRepository(ds.name)
    state = repo.load()
    base = state["revision"] if base_revision is None else base_revision
    _, before = get_roi(ds, roi_id, max_vertices=geometry_rules.MAX_VERTICES)
    after = repo.apply(base, [{"op": "roi.delete", "id": roi_id}])
    return base, after, before


def delete_rois(ds, roi_ids, *, base_revision=None):
    """Remove several regions in one write. Returns (before_revision,
    after_revision, {roi_id: deleted}).

    One load and one write however many there are -- `delete_roi` in a loop
    loads, validates and rewrites the whole document per region, which at a
    few hundred regions takes minutes. A region not on the image, or locked
    (itself or its category), is left out of `deleted` rather than refusing
    the rest; with nothing to delete nothing is written.
    """
    repo = ROIRepository(ds.name)
    state = repo.load()
    base = state["revision"] if base_revision is None else base_revision
    features = {feature["id"]: feature for feature in _features(state)}
    categories = _category_by_id(state)
    deleted = {}
    for roi_id in dict.fromkeys(roi_ids):
        feature = features.get(roi_id)
        if feature is None or feature.get("locked") \
                or (categories.get(feature.get("category_id")) or {}).get("locked"):
            continue
        deleted[roi_id] = summarize(feature, categories,
                                    max_vertices=geometry_rules.MAX_VERTICES)
    if not deleted:
        return base, base, deleted
    after = repo.apply(base, [{"op": "roi.bulk_delete", "ids": list(deleted)}])
    return base, after, deleted


def outlines(project, *, budget=200, ids=None):
    """Every region's outline, simplified for drawing over a map of cells.

    Each outline keeps about `budget` vertices (the largest ring's share),
    enough to see a region on a scatter of the whole slide; the stored shape is
    untouched. Returns {revision, categories, features: [{id, name,
    category_id, method, origin, locked, bounds, geometry}]}. `ids` limits it to those regions.
    """
    state = ROIRepository(project).load()
    wanted = set(ids) if ids is not None else None
    out = []
    for feature in _features(state):
        if wanted is not None and feature["id"] not in wanted:
            continue
        geometry = feature["geometry"]
        out.append({
            "id": feature["id"],
            "name": feature.get("name") or "",
            "category_id": feature["category_id"],
            "method": (feature.get("flags") or {}).get("method"),
            "origin": dict(feature["origin"]) if feature.get("origin") else None,
            "locked": bool(feature.get("locked")),
            "changed": feature.get("updated_at") != feature.get("created_at"),
            "solid": bool(feature.get("solid")),
            "bounds": list(geometry_rules.geometry_bounds(geometry) or []),
            "geometry": _thinned(geometry, budget),
        })
    return {"revision": state["revision"],
            "categories": [{"id": c["id"], "label": c["label"], "color": c.get("color"),
                            "qc": str(c["id"]).startswith("qc_"), "locked": bool(c.get("locked"))}
                           for c in state["categories"]],
            "features": out}


def _thinned(geometry, budget):
    """Every `k`-th vertex of each ring, so the whole outline has about
    `budget` vertices; rings stay closed and keep at least four points."""
    count = geometry_rules.vertex_count(geometry)
    if not budget or count <= budget:
        return geometry
    step = max(1, count // budget)

    def ring(points):
        if len(points) <= 8:
            return points
        kept = points[:-1][::step]
        if len(kept) < 4:
            kept = points[:-1][::max(1, (len(points) - 1) // 4)]
        return kept + [kept[0]]

    if geometry["type"] == geometry_rules.POLYGON:
        return {"type": geometry["type"], "coordinates": [ring(r) for r in geometry["coordinates"]]}
    return {"type": geometry["type"],
            "coordinates": [[ring(r) for r in polygon] for polygon in geometry["coordinates"]]}


def save_regions(project, *, create=(), change=(), delete=(), categories=(), base_revision=None):
    """The analysis notebook's one write to a project's regions: new regions,
    changes and deletions together, as one revision (one undo in the panel).

    `create`: [{category (a label), name, geometry, method, origin, color?,
    locked?}]; `change`: [{id, name?, category?, geometry?, locked?}];
    `delete`: [ids]; `categories`: [{label, color?, locked?}], existing
    categories by label (a label the project lacks is skipped). Locked
    regions cannot be reshaped or deleted (the panel's rule): they are
    refused, never skipped in silence. A lock set in the same write comes
    after the region's other edits; one lifted comes before them.

    Returns {before, after, created: [ids], changed: [ids], deleted: [ids],
    undo: ops}. `undo` reverses the write (`ROIRepository.apply(after, undo)`):
    the new regions deleted, the deleted ones made again, the changed ones put
    back.
    """
    repo = ROIRepository(project)
    state = repo.load()
    base = state["revision"] if base_revision is None else base_revision
    features = {feature["id"]: feature for feature in _features(state)}
    ops, undo, created, changed = [], [], [], []
    # Categories by label: unlocks (and colours) before the regions' edits, locks after them.
    after_ops, after_undo = [], []
    folded = {c["label"].casefold(): c for c in state["categories"]}
    for item in categories or ():
        category = folded.get(schema.clean_text(item.get("label")).casefold())
        if category is None:
            continue
        changes, back = {}, {}
        if item.get("color"):
            changes["color"] = schema.color(item["color"])
            back["color"] = category.get("color") or schema.DEFAULT_COLOR
        if "locked" in item and bool(item["locked"]) != bool(category.get("locked")):
            changes["locked"] = bool(item["locked"])
            back["locked"] = bool(category.get("locked"))
        if not changes:
            continue
        op = {"op": "category.update", "id": category["id"], "changes": changes}
        reverse = {"op": "category.update", "id": category["id"], "changes": back}
        if changes.get("locked"):
            after_ops.append(op)
            after_undo.append(reverse)
        else:
            ops.append(op)
            undo.append(reverse)
    lock_new = []
    for item in create or ():
        category_id, category_ops = _resolve_category(state, item.get("category") or "Region",
                                                      item.get("color"))
        if category_ops:
            ops.extend(category_ops)
            # The next region of this label finds the category just made.
            state["categories"].append(category_ops[0]["category"])
        feature = {"id": new_id(), "category_id": category_id,
                   "name": schema.clean_text(item.get("name")),
                   "geometry": geometry_rules.validate_geometry(item.get("geometry"))}
        if item.get("method"):
            feature["flags"] = schema.normalize_flags({"method": item["method"]})
        if item.get("locked"):
            # Locked by its own step after it is made, so the undo unlocks it before deleting it.
            lock_new.append(feature["id"])
        origin = schema.normalize_origin(item.get("origin"))
        if origin:
            feature["origin"] = origin
        created.append(feature)
    if created:
        ops.append({"op": "roi.bulk_create", "features": created})
        undo.append({"op": "roi.bulk_delete", "ids": [f["id"] for f in created]})
        for roi_id in lock_new:
            ops.append({"op": "roi.update_properties", "id": roi_id, "changes": {"locked": True}})
            undo.append({"op": "roi.update_properties", "id": roi_id, "changes": {"locked": False}})
    for item in change or ():
        feature = features.get(item.get("id"))
        if feature is None:
            raise ValueError(f"no region {item.get('id')!r} in {project!r}")
        changes, back = {}, {}
        if "name" in item:
            changes["name"] = schema.clean_text(item["name"])
            back["name"] = feature.get("name") or ""
        if item.get("category"):
            category_id, category_ops = _resolve_category(state, item["category"])
            if category_ops:
                ops.extend(category_ops)
                state["categories"].append(category_ops[0]["category"])
            changes["category_id"] = category_id
            back["category_id"] = feature["category_id"]
        if "locked" in item and bool(item["locked"]) != bool(feature.get("locked")):
            changes["locked"] = bool(item["locked"])
            back["locked"] = bool(feature.get("locked"))
        props = [({"op": "roi.update_properties", "id": feature["id"], "changes": changes},
                  {"op": "roi.update_properties", "id": feature["id"], "changes": back})] if changes else []
        shape = [({"op": "roi.update_geometry", "id": feature["id"],
                   "geometry": geometry_rules.validate_geometry(item["geometry"])},
                  {"op": "roi.update_geometry", "id": feature["id"], "geometry": feature["geometry"]})
                 ] if item.get("geometry") else []
        # Locked here: reshaped first. Unlocked here: unlocked first.
        for op, reverse in (shape + props if changes.get("locked") else props + shape):
            ops.append(op)
            undo.append(reverse)
        if changes or item.get("geometry"):
            changed.append(feature["id"])
    deleted = [roi_id for roi_id in dict.fromkeys(delete or ()) if roi_id in features]
    if deleted:
        ops.append({"op": "roi.bulk_delete", "ids": deleted})
        undo.append({"op": "roi.bulk_create", "features": [features[i] for i in deleted]})
    ops.extend(after_ops)
    undo.extend(after_undo)
    if not ops:
        return {"before": base, "after": base, "created": [], "changed": [], "deleted": [], "undo": []}
    after = repo.apply(base, ops)
    # Undone last-first: a region deleted and one made in the same write come back in order.
    return {"before": base, "after": after, "created": [f["id"] for f in created],
            "changed": changed, "deleted": deleted, "undo": list(reversed(undo))}


def broadcast(project, revision):
    """Tell the viewers showing `project` that its regions changed, as the
    panel's own saves do (routes._broadcast)."""
    try:
        from plexora import api

        api.notify_viewers(project, "roi", "roi.saved", {"revision": revision})
    except Exception:  # noqa: BLE001 - a broadcast never fails the save
        pass


def cells_in_roi(ds, roi_id, *, max_ids=1_000, keep=None):
    """Which cells' centroids fall inside one region -- counted, not written.

    Returns {roi_id, n_cells, n_total, fraction, cell_ids (bounded),
    truncated}. The containment rule is `mapping.assign`'s: holes are outside,
    and the boundary is strict. `keep` (one bool per table row, False for a
    cell QC leaves out) adds `n_qc_excluded` and `n_cells_passing`.
    """
    repo = ROIRepository(ds.name)
    state = repo.load()
    _, feature = schema.find(_features(state), roi_id)
    if feature is None:
        raise KeyError(f"no ROI {roi_id!r} in {ds.name!r}")
    # The guard an edit gets: a region drawn on an image of another size
    # would be counted against this image's cells and look valid.
    repo._require_matching_image(state)
    if ds.schema is None or not ds.table.available:
        raise LookupError("this project has no cell table")
    x_column, y_column = ds.schema.x, ds.schema.y
    frame = ds.table.geometry()
    missing = [c for c in (x_column, y_column) if not c or c not in frame.columns]
    if missing:
        raise LookupError(f"coordinate column {missing[0]!r} is not in this project's table")
    import numpy as np
    import shapely
    from shapely import geometry as sgeom

    # The predicate `mapping.assign` uses (strict containment, holes outside),
    # asked of one polygon directly rather than through the labelling it
    # produces -- a region's category label is not a membership test.
    polygon = mapping._shapely(feature["geometry"], sgeom)
    inside = np.asarray(shapely.contains_xy(
        polygon, frame[x_column].to_numpy().astype("float64"),
        frame[y_column].to_numpy().astype("float64")), dtype=bool)
    # A region limited to some planes of a z-stack holds only the cells on
    # them -- when the table says where each cell is in z. One with a shape
    # through the planes holds the cells inside its outline on their plane.
    extent = feature.get("extent")
    z_column = ds.schema.get("z")
    z_applied = bool(extent and z_column and z_column in frame.columns)
    id_column = ds.schema.cell_id if ds.schema.cell_id in frame.columns else "id"
    if (feature.get("solid") or {}).get("kind") == "labels" and id_column in frame.columns:
        # A region that is some cells of the mask holds exactly those cells.
        inside = np.isin(frame[id_column].to_numpy(), np.asarray(feature["solid"]["ids"]))
        z_applied = False
        feature = {**feature, "solid": None}
    if z_applied and feature.get("solid"):
        xs = frame[x_column].to_numpy().astype("float64")
        ys = frame[y_column].to_numpy().astype("float64")
        with np.errstate(invalid="ignore"):
            planes = np.floor(frame[z_column].to_numpy().astype("float64") + 0.5)
        inside = np.zeros(frame.height, dtype=bool)
        for plane, geometry in mapping.solid_sections(feature, feature["solid"]):
            on = planes == plane
            if on.any():
                inside[on] |= np.asarray(shapely.contains_xy(
                    mapping._shapely(geometry, sgeom), xs[on], ys[on]), dtype=bool)
    elif z_applied:
        inside &= mapping.planes_mask(
            [feature], np.zeros(frame.height, dtype=int),
            frame[z_column].to_numpy().astype("float64"))
    # A time series' table: a region drawn on one frame holds that frame's rows.
    t_column = ds.schema.get("t")
    if extent and t_column and t_column in frame.columns:
        inside &= mapping.frames_mask([feature], np.zeros(frame.height, dtype=int),
                                      frame[t_column].to_numpy())
    ids = frame[id_column].to_numpy()[inside] if id_column in frame.columns else np.empty(0)
    total = int(frame.height)
    count = int(inside.sum())
    passing = {}
    if keep is not None and np.asarray(keep).shape[0] == inside.shape[0]:
        left_out = int((inside & ~np.asarray(keep, dtype=bool)).sum())
        passing = {"n_qc_excluded": left_out, "n_cells_passing": count - left_out}
    return {**passing,
        "roi_id": roi_id,
        "n_cells": count,
        "n_total": total,
        "fraction": (count / total) if total else None,
        "cell_ids": [v.item() if hasattr(v, "item") else v for v in ids[:max_ids]],
        "truncated": count > max_ids,
        "id_column": id_column,
        "extent": dict(extent or {"kind": "all"}),
        # A limited region on a table with no z: counted through every plane,
        # and said so rather than passed off as the limited count.
        **({"z_ignored": "the table has no z column, so every plane was counted"}
           if extent and not z_applied else {}),
    }
