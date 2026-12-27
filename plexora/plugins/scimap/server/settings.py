"""Edit data settings: what Prepare decided, changed afterwards in place.

A setting here never rewrites the data and never deletes a result. It
re-points the working record (which columns hold the positions, which
project each image value is), and the steps that read the changed facet say
"Data changed" (`facets`). `preview` lists them before anything is changed.

Coordinates: any pair of numeric obs columns can be the positions. The form
offers each plausible pair with its range and, where the image's size is
known, the share of cells that lands on the image under it. A pair is never
applied by itself: the range alone cannot tell micrometres from pixels.
"""

from __future__ import annotations

import re

from plexora.plugins.scimap.server.adapter import RunError

_X = re.compile(r"(^|[_\W])(x)(?=$|[_\W])|^(x)(?=[A-Z_])|(x)(?=_?centroid)", re.I)


def _partner(name) -> str | None:
    """The y column a column named for x pairs with (`X_centroid` ->
    `Y_centroid`, `reg_cycif_centroid_x_whole_px` -> `..._y_whole_px`)."""
    for match in _X.finditer(name):
        i = next(g for g in range(2, 5) if match.group(g) is not None)
        start = match.start(i)
        letter = name[start]
        return name[:start] + ("Y" if letter == "X" else "y") + name[start + 1:]
    return None


def _unit_of(name) -> str | None:
    lowered = name.lower()
    if re.search(r"(^|_)(um|µm|micron|microns)($|_)", lowered):
        return "um"
    if re.search(r"(^|_)(px|pixel|pixels)($|_)", lowered):
        return "px"
    return None


def coordinate_pairs(work) -> list:
    """`[{x_column, y_column, unit, current}]`: numeric obs pairs that look
    like positions, the current pair first."""
    numbers = {c["name"] for c in (work or {}).get("columns") or [] if c.get("kind") == "number"}
    current = ((work or {}).get("x_column"), (work or {}).get("y_column"))
    out = []
    for name in sorted(numbers):
        other = _partner(name)
        if other and other != name and other in numbers:
            pair = (name, other)
            out.append({"x_column": name, "y_column": other, "unit": _unit_of(name) or _unit_of(other),
                        "current": pair == current})
    if current[0] and current[1] and not any(p["current"] for p in out) and \
            current[0] in numbers and current[1] in numbers:
        out.append({"x_column": current[0], "y_column": current[1], "unit": None, "current": True})
    out.sort(key=lambda p: (not p["current"], p["x_column"].lower()))
    return out


def _measure(document, work, pairs) -> None:
    """Add `{range, on_image}` to each pair, read through SCIMAP Pro."""
    import numpy as np
    from scimappro._store import openTable

    from plexora.plugins.scimap.server import images as _images

    shown = _images.image_scope(document, work)
    sizes = {}
    for image in shown:
        try:
            from plexora import api
            from plexora.plugins.roi.server.repository import ROIRepository

            # A project made from a table alone has no image, only a blank
            # frame: there is nothing for its cells to land on, and no share.
            if not (api.project_info(image["project"]) or {}).get("image"):
                continue
            sizes[image["name"]] = ROIRepository(image["project"]).image_size()
        except Exception:  # noqa: BLE001 -- no size, no share
            sizes[image["name"]] = (None, None)
    table = openTable(str(work["path"]), path="", writable=False)
    try:
        column = work.get("image_column") or "imageid"
        names = np.asarray(table.obsValues(column)).astype(str) if table.hasObs(column) else None
        for pair in pairs:
            xs = np.asarray(table.obsValues(pair["x_column"]), dtype=float)
            ys = np.asarray(table.obsValues(pair["y_column"]), dtype=float)
            finite = np.isfinite(xs) & np.isfinite(ys)
            pair["finite"] = float(finite.mean()) if len(xs) else 0.0
            if finite.any():
                pair["range"] = {"x": [float(xs[finite].min()), float(xs[finite].max())],
                                 "y": [float(ys[finite].min()), float(ys[finite].max())]}
            shares = {}
            for image in shown:
                width, height = sizes.get(image["name"]) or (None, None)
                if not width or not height or pair.get("unit") == "um":
                    continue
                rows = finite if names is None else finite & (names == image["name"])
                if rows.any():
                    inside = (xs[rows] >= 0) & (xs[rows] <= width) & (ys[rows] >= 0) & (ys[rows] <= height)
                    shares[image["name"]] = float(inside.mean())
            if shares:
                pair["on_image"] = shares
    finally:
        table.close()


#: The most cells one positions preview draws.
POINTS = 4000


def _pixel_size(work, project) -> float | None:
    """Micrometres per pixel of `project`'s image, when known."""
    pixel = (work or {}).get("pixel_size")
    value = pixel.get(project) if isinstance(pixel, dict) else pixel
    if isinstance(value, dict):
        value = value.get("x") or value.get("value")
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def points(document, work, *, x_column=None, y_column=None, obsm=None, axes=(0, 1), unit=None,
           image=None, limit=POINTS) -> dict:
    """Where a candidate pair puts the cells of one image, to draw over that
    image's thumbnail: a seeded sample of positions in image pixels (µm are
    divided by the image's pixel size), the image's size and its project.

    `{image, project, width, height, unit, pixel_size, n, of, on_image,
    x: [...], y: [...]}`; `x`/`y` are None where the position is missing.
    Read through SCIMAP Pro's table reader; nothing is written.
    """
    import numpy as np
    from scimappro._store import openTable

    from plexora.plugins.scimap.server import images as _images

    if not (work or {}).get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    shown = _images.image_scope(document, work)
    if not shown:
        raise RunError("image_unresolved", "No image of this data is matched to a project's image.")
    target = next((s for s in shown if image in (s.get("name"), s.get("project"))), None) if image else shown[0]
    if target is None:
        raise RunError("invalid_input", f"{image} is not an image of this notebook.")
    project = target["project"]
    try:
        from plexora import api
        from plexora.plugins.roi.server.repository import ROIRepository

        # No image (a table alone): no frame to measure the positions against.
        width, height = (ROIRepository(project).image_size()
                         if (api.project_info(project) or {}).get("image") else (None, None))
    except Exception:  # noqa: BLE001 -- drawn without the image's frame
        width, height = None, None
    numbers = {c["name"] for c in work.get("columns") or [] if c.get("kind") == "number"}
    if obsm:
        if obsm not in (work.get("obsm") or []):
            raise RunError("invalid_input", f"The data has no obsm[{obsm!r}].")
    else:
        x_column = str(x_column or work.get("x_column") or "")
        y_column = str(y_column or work.get("y_column") or "")
        for name in (x_column, y_column):
            if name not in numbers:
                raise RunError("invalid_input", f"The data has no number column {name!r} for the positions.")
    unit = unit or (_unit_of(str(obsm)) if obsm else (_unit_of(x_column) or _unit_of(y_column))) or "px"
    per_pixel = _pixel_size(work, project)

    table = openTable(str(work["path"]), path="", writable=False)
    try:
        column = work.get("image_column") or "imageid"
        rows = None
        if table.hasObs(column):
            names = np.asarray(table.obsValues(column)).astype(str)
            rows = np.flatnonzero(names == str(target["name"]))
        if obsm:
            a, b = (int(v) for v in list(axes or (0, 1))[:2])
            block = np.asarray(table.obsm(obsm, rows=rows), dtype=float)
            xs, ys = block[:, a], block[:, b]
        else:
            xs = np.asarray(table.obsValues(x_column, rows=rows), dtype=float)
            ys = np.asarray(table.obsValues(y_column, rows=rows), dtype=float)
    finally:
        table.close()
    if unit == "um":
        if not per_pixel:
            raise RunError("precondition_missing",
                           "These positions are in µm and the image has no pixel size to place them with.")
        xs, ys = xs / per_pixel, ys / per_pixel
    finite = np.isfinite(xs) & np.isfinite(ys)
    on_image = None
    if width and height and finite.any():
        inside = finite & (xs >= 0) & (xs <= width) & (ys >= 0) & (ys <= height)
        on_image = float(inside.sum() / max(1, finite.sum()))
    n = len(xs)
    pick = np.arange(n)
    if n > limit:
        pick = np.sort(np.random.default_rng(0).choice(n, size=int(limit), replace=False))

    def listed(values):
        return [round(float(v), 1) if np.isfinite(v) else None for v in values[pick]]

    return {"image": target["name"], "project": project, "display": target.get("display") or project,
            "width": width, "height": height, "unit": unit, "pixel_size": per_pixel,
            "n": int(len(pick)), "of": int(n), "on_image": on_image,
            "range": ({"x": [float(xs[finite].min()), float(xs[finite].max())],
                       "y": [float(ys[finite].min()), float(ys[finite].max())]} if finite.any() else None),
            "x": listed(xs), "y": listed(ys)}


def options(document, work) -> dict:
    """What the form offers: the current settings and the choices."""
    from plexora.plugins.scimap.server import images as _images

    if not (work or {}).get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    pairs = coordinate_pairs(work)
    try:
        _measure(document, work, pairs)
    except Exception:  # noqa: BLE001 -- the choices stand without their measures
        pass
    from plexora.plugins.scimap.server import install

    return {
        "coords": {"x_column": work.get("x_column"), "y_column": work.get("y_column"),
                   "unit": work.get("coordinates") or "px", "pairs": pairs,
                   # Positions kept in obsm, copied into two new obs columns when chosen.
                   "obsm": [{"key": k, "unit": _unit_of(k)} for k in work.get("obsm") or []
                            if re.search(r"spatial|centroid|coord|position", k, re.I)]
                   if install.has_function("pp.coordinatesFromObsm") else []},
        "images": _images.build(document, work),
        "projects": [str(p) for p in ((document.get("context") or {}).get("projects") or [])],
    }


def _apply(document, work, changes) -> None:
    """Change `document` in place; refuse anything the data cannot hold."""
    from plexora.plugins.scimap.server import images as _images

    numbers = {c["name"] for c in (work or {}).get("columns") or [] if c.get("kind") == "number"}
    coords = (changes or {}).get("coords")
    if coords and coords.get("obsm"):
        if coords["obsm"] not in (work.get("obsm") or []):
            raise RunError("invalid_input", f"The data has no obsm[{coords['obsm']!r}].")
        coords = None  # copied by a job first (`apply`), then re-pointed
    if coords:
        x, y = str(coords.get("x_column") or ""), str(coords.get("y_column") or "")
        for name in (x, y):
            if name not in numbers:
                raise RunError("invalid_input", f"The data has no number column {name!r} for the positions.")
        if x == y:
            raise RunError("invalid_input", "Choose two different columns for x and y.")
        unit = coords.get("unit") or "px"
        if unit not in ("px", "um"):
            raise RunError("invalid_input", "The positions are in pixels (px) or micrometres (um).")
        record = document.setdefault("working", {})
        record.update({"x_column": x, "y_column": y, "coordinates": unit})
    chosen = (changes or {}).get("policy")
    if chosen is not None:
        from plexora.plugins.scimap.server import validate

        if chosen not in validate.POLICIES:
            raise RunError("invalid_input", "Unmeasured values are left out (leave_out) or kept (keep).")
        document.setdefault("working", {})["invalid_policy"] = chosen
    links = (changes or {}).get("images")
    if links:
        projects = {str(p) for p in ((document.get("context") or {}).get("projects") or [])}
        values = {str(v) for v in work.get("images") or []}
        for value, project in (links.get("values") or {}).items():
            if str(value) not in values:
                raise RunError("invalid_input", f"{value} is not an image value of this data.")
            if str(project) not in projects:
                raise RunError("invalid_input", f"{project} is not a project of this notebook.")
            _images.link(document, value=value, project=project)
        for project, value in (links.get("primary") or {}).items():
            if str(project) not in projects:
                raise RunError("invalid_input", f"{project} is not a project of this notebook.")
            if value is not None and str(value) not in values:
                raise RunError("invalid_input", f"{value} is not an image value of this data.")
            _images.link(document, value=value, primary_of=project)


def preview(notebook_id, changes) -> dict:
    """`{affected: [{id, tool, name, facet}]}`: the steps the change would mark."""
    import copy

    from plexora.plugins.scimap.server import facets, notebooks, store, tools

    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    before = facets.current(document, work)
    trial = copy.deepcopy(document)
    _apply(trial, work, changes)
    after = facets.current(trial, notebooks.work_of(trial))
    out = []
    for item in facets.affected(document, before, after):
        out.append({**item, "name": tools.TOOLS.get(item["tool"], {}).get("name", item["tool"])})
    return {"affected": out}


def apply(notebook_id, changes) -> dict:
    from plexora.plugins.scimap.server import notebooks, store, validate

    document = store.load(notebook_id)
    work = notebooks.work_of(document)

    def change(doc):
        _apply(doc, work, changes)
    store.mutate(notebook_id, change)
    document = store.load(notebook_id)
    if ((changes or {}).get("coords") or {}).get("obsm"):
        _queue_obsm(notebook_id, changes["coords"])
    if ((changes or {}).get("policy") == "leave_out" and notebooks.data_object(document, validate.VALID_ID) is None
            and validate.flagged_cells((document.get("working") or {}).get("checks"))):
        _queue_leave_out(notebook_id)
    return notebooks.view(notebook_id)


def obsm_columns(key, taken) -> tuple:
    """Two new obs column names for `obsm[key]`, never ones the data has."""
    base = re.sub(r"[^A-Za-z0-9]+", "_", str(key)).strip("_") or "obsm"
    x, y, i = f"{base}_x", f"{base}_y", 2
    while x in taken or y in taken:
        x, y, i = f"{base}_x{i}", f"{base}_y{i}", i + 1
    return x, y


def _queue_obsm(notebook_id, coords):
    """Positions from obsm: SCIMAP Pro copies two of its columns into two
    new obs columns (`pp.coordinatesFromObsm`, nothing overwritten), then
    the record points at them."""
    from plexora.plugins.scimap.server import adapter, install, notebooks, runner, store, working

    if not install.has_function("pp.coordinatesFromObsm"):
        raise RunError("not_available", "Positions from obsm need SCIMAP Pro 0.1.31 or newer.")
    key = str(coords["obsm"])
    axes = [int(a) for a in (coords.get("axes") or (0, 1))][:2]
    unit = coords.get("unit") or _unit_of(key) or "px"

    def work_fn(job):
        document = store.load(notebook_id)
        work = notebooks.work_of(document)
        taken = {c["name"] for c in work.get("columns") or []}
        x, y = obsm_columns(key, taken)
        with working.writing(work["path"]):
            adapter.execute(work["path"], "pp.coordinatesFromObsm",
                            {"key": key, "axes": axes, "xColumn": x, "yColumn": y},
                            writes=(f"obs:{x}", f"obs:{y}"))

        def point(doc):
            doc.setdefault("working", {}).update({"x_column": x, "y_column": y, "coordinates": unit,
                                                  "coords_source": {"obsm": key, "axes": axes}})
        store.mutate(notebook_id, point)
        return {"x_column": x, "y_column": y}

    runner.submit(runner.Job("coords", work_fn, notebook_id=notebook_id,
                             label=f"Copying positions from obsm[{key}]"))


def _queue_leave_out(notebook_id):
    """Flag and leave out, after the fact: Prepare's own last calls, as a job."""
    from plexora.plugins.scimap.server import notebooks, runner, store, validate, working

    def work_fn(job):
        document = store.load(notebook_id)
        made = {**(document.get("working") or {}), "n_cells": notebooks.work_of(document).get("n_cells")}
        with working.writing(made.get("path")):
            kept = validate.leave_out(notebook_id, document, made, say=job.say)
        if kept:
            def keep(doc):
                doc.setdefault("working", {})["left_out"] = kept["left_out"]
                notebooks._register_valid(doc, kept["data"])
            store.mutate(notebook_id, keep)
        return {"left_out": (kept or {}).get("left_out")}

    runner.submit(runner.Job("leave_out", work_fn, notebook_id=notebook_id,
                             label="Leaving out cells with unmeasured values"))
