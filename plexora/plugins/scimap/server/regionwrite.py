"""The Regions sheet's one save: regions into Plexora's ROI store, choices into the step, then its run.

Whatever the way a region was made -- drawn over the cells in the notebook, read from a QuPath or OMERO file,
or drawn in the viewer -- it ends in the project's ROI store, the one record the viewer shows and edits too
(with `origin` saying where it came from). The notebook keeps only its choices: which regions it leaves out
(`skip`), the column, the overlap rule. The step's run then labels the cells through SCIMAP Pro as before.

Outlines drawn over the cells arrive in the working file's coordinates and are stored in the image's level-0
pixels (`regions.frames`); a file's outlines arrive in the file's own pixels and are placed with the scale and
offset the person confirmed. Each project is written once, as one revision (one undo in the viewer), and its
viewers are told.
"""

from __future__ import annotations

import time

from plexora.plugins.scimap.server import regions, store
from plexora.plugins.scimap.server.adapter import RunError

#: Undo receipts kept with the notebook: the last save's, one per project.
UNDO_KEY = "regions_undo"


def _by_image(document, work) -> dict:
    return {image["name"]: image["project"] for image in regions.images_of(document, work)}


def _color(value):
    """A `#rrggbb` colour for a new category, or None."""
    import re

    return value if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else None


def _geometry(value):
    if not isinstance(value, dict) or value.get("type") not in ("Polygon", "MultiPolygon"):
        raise RunError("invalid_input", "An ROI's outline is a polygon.")
    return value


def _file_to_pixels(geometry, scale, offset):
    """A file's outline in the image's level-0 pixels: the file was drawn at
    `scale` file pixels per image pixel, its origin at `offset` (file pixels)."""
    s = float(scale or 1.0)
    if s <= 0:
        raise RunError("invalid_input", "A file's scale is a positive number.")
    ox, oy = (float(v) for v in (offset or (0.0, 0.0)))
    return regions._affine([[1.0 / s, 0.0, -ox / s], [0.0, 1.0 / s, -oy / s]], geometry)


def plan_writes(document, work, body) -> dict:
    """`{project: {create, change, delete}}` in level-0 pixels, from the sheet's save."""
    from plexora.plugins.scimap.server import regionfiles

    projects = _by_image(document, work)
    made = regions.frames(document, work)
    out = {}

    def slot(image):
        project = projects.get(str(image))
        if project is None:
            raise RunError("invalid_input", f"{image} is not an image of this notebook.")
        return out.setdefault(project, {"create": [], "change": [], "delete": [], "categories": []})

    def frame(image):
        found = made.get(str(image)) or {}
        if "xy" not in found:
            raise RunError("invalid_input", found.get("error") or f"{image}'s cells cannot be placed on its image.")
        return found

    for item in body.get("create") or []:
        entry = {"category": str(item.get("category") or "Region"), "name": str(item.get("name") or ""),
                 "geometry": regions.to_pixels(frame(item.get("image")), _geometry(item.get("geometry"))),
                 "method": "lasso", "origin": {"source": "notebook", "at": time.strftime("%Y-%m-%dT%H:%M:%S")}}
        if _color(item.get("color")):
            entry["color"] = _color(item.get("color"))
        if item.get("locked"):
            entry["locked"] = True
        slot(item.get("image"))["create"].append(entry)
    for item in body.get("change") or []:
        entry = {"id": str(item.get("id"))}
        if "name" in item:
            entry["name"] = str(item.get("name") or "")
        if item.get("category"):
            entry["category"] = str(item["category"])
        if item.get("geometry"):
            entry["geometry"] = regions.to_pixels(frame(item.get("image")), _geometry(item["geometry"]))
        if "locked" in item:
            entry["locked"] = bool(item["locked"])
        slot(item.get("image"))["change"].append(entry)
    for item in body.get("categories") or []:
        # A category's colour or lock, on the project of one image.
        entry = {"label": str(item.get("label") or "")}
        if _color(item.get("color")):
            entry["color"] = _color(item.get("color"))
        if "locked" in item:
            entry["locked"] = bool(item["locked"])
        if entry["label"] and len(entry) > 1:
            slot(item.get("image"))["categories"].append(entry)
    for item in body.get("delete") or []:
        slot(item.get("image"))["delete"].append(str(item.get("id")))
    for item in body.get("files") or []:
        # Regions from a file the person dropped, placed on one image.
        read = regionfiles.regions_of(document, str(item.get("file") or ""))
        wanted = set(str(i) for i in item.get("ids") or [r["id"] for r in read["regions"]])
        # Renamed or put in another category on the sheet before saving.
        names = item.get("names") if isinstance(item.get("names"), dict) else {}
        categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
        colors = item.get("colors") if isinstance(item.get("colors"), dict) else {}
        for region in read["regions"]:
            if region["id"] not in wanted:
                continue
            category = str(categories.get(region["id"]) or region.get("category") or read["tool"].capitalize())
            slot(item.get("image"))["create"].append({
                **({"color": _color(colors.get(category))} if _color(colors.get(category)) else {}),
                "category": category,
                "name": str(names[region["id"]]) if region["id"] in names else (region.get("name") or ""),
                "geometry": _file_to_pixels(region["full"], item.get("scale"), item.get("offset")),
                "method": "imported",
                "origin": {"source": read["tool"], "file": read["name"], "id": region["id"],
                           "at": time.strftime("%Y-%m-%dT%H:%M:%S")}})
    return out


def save(notebook_id, body) -> dict:
    """Write the regions, record the step's choices, and run it.

    `body`: `create` / `change` / `delete` (each with its `image`; outlines in
    the working file's coordinates), `categories` (`{image, label, color?,
    locked?}`), `files` (`{file, image, scale, offset,
    ids}`), `step` (`skip` as `{project: ids}`, `label`, `overlap`), `run`.
    Returns `{view, cell, saved}`.
    """
    from plexora.plugins.roi.server import service
    from plexora.plugins.scimap.server import notebooks

    document = store.load(notebook_id)
    work = notebooks.work_of(document, regions.data_of(document))
    if not work.get("exists"):
        raise RunError("invalid_input", "Prepare the data first.")
    writes = plan_writes(document, work, body)
    saved, receipts = {}, []
    for project, write in writes.items():
        if not (write["create"] or write["change"] or write["delete"] or write["categories"]):
            continue
        try:
            out = service.save_regions(project, create=write["create"], change=write["change"],
                                       delete=write["delete"], categories=write["categories"])
        except ValueError as exc:
            raise RunError("invalid_input", f"{project}: {exc}") from exc
        service.broadcast(project, out["after"])
        saved[project] = {k: out[k] for k in ("created", "changed", "deleted", "after")}
        receipts.append({"project": project, "after": out["after"], "undo": out["undo"]})

    step = body.get("step") if isinstance(body.get("step"), dict) else {}
    cell = next((c for c in reversed(document.get("cells") or []) if c.get("tool") == "regions"), None)
    params = {}
    if "skip" in step:
        known = set(_by_image(document, work).values())
        params["skip"] = {str(p): sorted({str(i) for i in ids}) for p, ids in (step.get("skip") or {}).items()
                          if str(p) in known and isinstance(ids, list) and ids}
    if isinstance(step.get("qc"), list):
        # Quality-control regions label `<label>_qc`, by category.
        params["qc"] = sorted({str(c) for c in step["qc"] if str(c).strip()})
    if step.get("label"):
        params["label"] = str(step["label"])
    if step.get("overlap") in ("combine", "smallest", "order"):
        params["overlap"] = step["overlap"]
    ops = []
    if cell is None:
        from plexora.plugins.scimap.server import install

        if install.supports("region_ids"):
            params["ids"] = True
        ops.append({"op": "add_cell", "tool": "regions", "params": params})
    elif params:
        ops.append({"op": "set_params", "id": cell["id"], "params": params})
    if ops:
        notebooks.apply_ops(notebook_id, ops)
    cell_id = cell["id"] if cell is not None else ops[0].get("_created")

    if receipts:
        def keep(doc):
            doc[UNDO_KEY] = {"at": time.time(), "cell": cell_id, "receipts": receipts}
        store.mutate(notebook_id, keep)

    ran = None
    if body.get("run", True) and cell_id:
        try:
            ran = notebooks.run_cell(notebook_id, cell_id)
        except RunError as exc:
            # Saved all the same: the step says why it cannot run.
            ran = {"error": exc.message}
    return {"view": notebooks.view(notebook_id), "cell": cell_id, "saved": saved, "ran": ran}


def undo(notebook_id) -> dict:
    """Put each project's regions back as they were before the last save, when
    nobody has changed them since (else that project is left as it is)."""
    from plexora.plugins.roi.server import service
    from plexora.plugins.roi.server.repository import ConflictError, ROIRepository
    from plexora.plugins.scimap.server import notebooks

    document = store.load(notebook_id)
    kept = document.get(UNDO_KEY) or {}
    undone, left = [], []
    for receipt in kept.get("receipts") or []:
        try:
            after = ROIRepository(receipt["project"]).apply(receipt["after"], receipt["undo"])
        except (ConflictError, ValueError):
            left.append(receipt["project"])
            continue
        service.broadcast(receipt["project"], after)
        undone.append(receipt["project"])

    def drop(doc):
        doc.pop(UNDO_KEY, None)
    store.mutate(notebook_id, drop)
    return {"view": notebooks.view(notebook_id), "undone": undone, "left": left}
