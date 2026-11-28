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
    """Add `{range, on_image}` to each pair, read through Scimap Pro."""
    import numpy as np
    from scimappro._store import openTable

    from plexora.plugins.scimap.server import images as _images

    shown = _images.image_scope(document, work)
    sizes = {}
    for image in shown:
        try:
            from plexora.plugins.roi.server.repository import ROIRepository

            sizes[image["name"]] = ROIRepository(image["project"]).image_size()
        except Exception:  # noqa: BLE001 -- no size, no share
            sizes[image["name"]] = (None, None)
    table = openTable(str(work["path"]), path="")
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
    return {
        "coords": {"x_column": work.get("x_column"), "y_column": work.get("y_column"),
                   "unit": work.get("coordinates") or "px", "pairs": pairs},
        "images": _images.build(document, work),
        "projects": [str(p) for p in ((document.get("context") or {}).get("projects") or [])],
    }


def _apply(document, work, changes) -> None:
    """Change `document` in place; refuse anything the data cannot hold."""
    from plexora.plugins.scimap.server import images as _images

    numbers = {c["name"] for c in (work or {}).get("columns") or [] if c.get("kind") == "number"}
    coords = (changes or {}).get("coords")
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
    from plexora.plugins.scimap.server import notebooks, store

    document = store.load(notebook_id)
    work = notebooks.work_of(document)

    def change(doc):
        _apply(doc, work, changes)
    store.mutate(notebook_id, change)
    return notebooks.view(notebook_id)
