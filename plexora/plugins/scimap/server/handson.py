"""What a person does by hand on the page, for the assistant to do when asked: set a gate to a number, fill in the
samples' details, set the pixel size, rename markers, bring in an ROI file or another table, rename or delete ROIs, save
cell types as a template, and save a result as a file.

Each goes through the code the page's own controls use, so it is checked, recorded and undone in the same way. A
change returns what was there before, so it can be put back; nothing is guessed: a marker, an image or an ROI that
does not exist is refused with the names that do.

Files are saved in the notebook's Files folder (`pystep.files_of`), where a script reads them and the page downloads
them (`GET /api/notebooks/<id>/files/<name>`). One that is there is never written over.
"""

from __future__ import annotations

import csv
import math
import os
import re
import shutil
from pathlib import Path

from plexora.plugins.scimap.server.adapter import RunError

#: Columns one file of cells takes, and rows written at a time.
COLUMNS = 60
ROWS = 200_000
#: What each kind of file can be, its usual first.
FORMATS = {"plot": ("png", "svg", "pdf"), "picture": ("png",), "table": ("csv", "xlsx"), "numbers": ("csv", "xlsx"), "cells": ("csv", "xlsx"), "data": ("h5ad",),
           "page": ("pdf",), "figure": ("pdf", "png"), "notebook": ("html", "ipynb", "py")}


def _refuse(message, detail=None):
    raise RunError("invalid_input", message, detail)


def _few(names, most=12) -> str:
    names = [str(n) for n in names]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _image(images, asked) -> str:
    """The image a person means: by its name in the data, or its project in Plexora."""
    asked = str(asked).strip()
    for entry in images:
        if asked == entry["name"]:
            return asked
    for entry in images:
        if asked == str(entry.get("project")):
            return entry["name"]
    _refuse(f"There is no image {asked!r}. The images: {_few(e['name'] for e in images)}.")


def _file(notebook_id, path, kinds=()) -> Path:
    """A file the person named: its path on this computer, or its name in the notebook's Files folder."""
    from plexora.plugins.scimap.server import pystep

    said = str(path or "").strip().strip("'\"")
    if not said:
        _refuse("Give the file's path.")
    found = Path(os.path.expanduser(said))
    if not found.is_absolute():
        found = pystep.files_of(notebook_id) / found
    if not found.is_file():
        there = sorted(p.name for p in found.parent.iterdir() if p.is_file() and (not kinds or p.suffix.lower() in kinds)) \
            if found.parent.is_dir() else []
        _refuse(f"There is no file {said!r}." + (f" In that folder: {_few(there)}." if there else ""))
    return found


# -- the data ------------------------------------------------------------------------------------------------------


def set_pixel_size(notebook_id, value, images=None) -> dict:
    """The size of a pixel in µm, of every image or of `images`, kept with the images as Edit data settings keeps it."""
    from plexora.plugins.scimap.server import data, notebooks, regions, store

    value = float(value)
    if not 0.01 <= value <= 100:
        _refuse(f"A pixel of {value:g} µm is not one an image of cells has. It is µm per pixel, usually 0.1 to 2.")
    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    listed = regions.images_of(document, work)
    chosen = {_image(listed, i) for i in images} if images else {e["name"] for e in listed}
    projects = list(dict.fromkeys(e["project"] for e in listed if e["name"] in chosen and e.get("project"))) \
        or ([] if images else list(document["context"]["projects"]))
    if not projects:
        _refuse("No image of this data is tied to a project in Plexora, so there is nowhere to keep its pixel size.")
    held = work.get("pixel_size") if isinstance(work.get("pixel_size"), dict) else {}
    before = {p: held.get(p) for p in projects}
    data.edit_project(notebook_id, projects[0], {"pixel_size": value, "projects": projects[1:]})
    return {"um_per_pixel": value, "images": len(chosen), "before": _alike(before), **_stale(notebook_id)}


def _stale(notebook_id) -> dict:
    """The steps a change put out of date, by number."""
    from plexora.plugins.scimap.server import agentsteps, notebooks, store

    document = store.load(notebook_id)
    stale = [agentsteps._number(document, c["id"]) for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]  # noqa: SLF001
             if c.get("state") == "outdated"]
    return {"out_of_date_now": [n for n in stale if n]} if any(stale) else {}


def rename_markers(notebook_id, names) -> dict:
    """Markers renamed, `{as it is: as it should be}`: in the table itself where it can be written, as Marker names does."""
    from plexora.plugins.scimap.server import data, naming, notebooks, store

    document = store.load(notebook_id)
    held, tables = data.names_as_joined(document)
    # The notebook's name for a marker, and what each table calls it: another name where a rename was kept for the
    # notebook alone, several where the tables spell it differently.
    tables = tables or [{m: m for m in notebooks.work_of(document).get("markers") or ()}]
    known = [m for m in tables[0].values() if all(m in t.values() for t in tables)]
    asked = {naming.markers_of([old], known)[0]: str(new).strip() for old, new in dict(names).items()}
    changed = any(old != new for old, new in asked.items())
    mapping = {**held, **{own: asked[now] for t in tables for own, now in t.items() if now in asked}}
    # A table that cannot be written (a CSV) keeps its names, and so do its gates in the viewer (markernames.py).
    kept = data._rename_targets(document["context"]["projects"])["working_only"]  # noqa: SLF001
    done = data.apply_marker_rename(notebook_id, mapping)
    return {"renamed": asked, "undo": {new: old for old, new in asked.items()}, "written_in": done["written"] or "this notebook's copy",
            "next": "The steps have the new names once they ran again (update_steps).",
            **({"in_the_viewer": "The image viewer still shows the name in the table's own file, which is no .h5ad. The "
                                 "gates stay the same ones."} if kept and changed else {}),
            **({"also_in": done["shared"]} if done.get("shared") else {}), **_stale(notebook_id)}


def add_data(notebook_id, items) -> dict:
    """Cell tables (files) or Plexora projects joined to the notebook's data: `[{path|project, split_by?}]`."""
    from plexora.plugins.scimap.server import data

    added = []
    for item in items:
        if bool(item.get("path")) == bool(item.get("project")):
            _refuse("Each item to add is a table's path or a Plexora project's name.")
        try:
            if item.get("project"):
                data.add_projects(notebook_id, [item["project"]])
                added.append(item["project"])
            else:
                path = _file(notebook_id, item["path"])
                added += data.add_table(notebook_id, str(path), item.get("split_by"))["added_all"]
        except RunError as exc:
            if exc.code == "table_spans_images":
                exc.message = (f"This table holds {len(exc.detail.get('images') or ())} images, named in "
                               f"{exc.detail.get('column')!r}. Call again with split_by: {exc.detail.get('column')!r}.")
            if added:
                exc.message += f" Added before that: {_few(added)}."
            exc.args = (exc.message,)
            raise
    return {"added": added, "next": "Their cells are in the notebook once its steps ran again (update_steps).",
            **_stale(notebook_id)}


def leave_out_data(notebook_id, images) -> dict:
    """Images taken out of the notebook's dataset. They stay in Plexora, and can be added again."""
    from plexora.plugins.scimap.server import data, notebooks, regions, store

    document = store.load(notebook_id)
    listed = regions.images_of(document, notebooks.work_of(document))
    names = [_image(listed, i) for i in images]
    projects = list(dict.fromkeys(e.get("project") for e in listed if e["name"] in names and e.get("project")))
    shared = [e["name"] for e in listed if e.get("project") in projects and e["name"] not in names]
    if shared or not projects:
        _refuse("These images share one table with others, so they cannot be taken out of the data. To analyze without them, "
                "run Subset, or give `only` with the images to keep.")
    for project in projects:
        data.remove_project(notebook_id, project)
    return {"taken_out": names, "undo": f"add_data with project: {_few(projects)}.", **_stale(notebook_id)}


# -- gates ---------------------------------------------------------------------------------------------------------


def set_gates(notebook_id, gates, *, by=None, on_step=None) -> dict:
    """Gates at the numbers a person gave: `[{marker, value, image?}]`, without an image in all of them. Kept as set by
    hand would be, in the viewer and the data. Returns each marker's share of cells above its gate, and what the
    changed gates were."""
    from plexora.plugins.scimap.server import autogates, gatestep, naming

    autogates.keepable(notebook_id)
    document, work = autogates._data(notebook_id)  # noqa: SLF001
    listed = gatestep._images(document, work)  # noqa: SLF001
    known = list(work.get("markers") or ())
    names = [naming.markers_of([g["marker"]], known)[0] for g in gates]
    now = gatestep.setup(notebook_id)
    if not now["savable"]:
        _refuse(now["reason"])
    drafts, before, failed = {}, {}, {}
    for item, marker in zip(gates, names):
        images = [_image(listed, item["image"])] if item.get("image") else [e["name"] for e in listed]
        if (item.get("value") is not None) + (item.get("percent") is not None) + bool(item.get("failed")) != 1:
            _refuse("Give each gate its `value`, how far to move it as `percent` (20 is 20% higher), or `failed`.")
        tops = _brightest(work, now, marker) if item.get("failed") else {}
        for image in images:
            held = (now["stored"].get(marker) or {}).get(image)
            if item.get("failed"):    # at its brightest cell, so that none is above: how the viewer keeps a failed stain
                drafts.setdefault(marker, {})[image] = {"value": tops[image]}
                before.setdefault(marker, {})[image] = None if held is None else round(held, 3)
                failed.setdefault(marker, []).append(image)
                continue
            if item.get("percent") is not None and held is None:
                _refuse(f"{marker} has no gate in {image} to move. Gate it first (scimap_gate), or give a value.")
            value = float(item["value"]) if item.get("value") is not None else _moved(held, float(item["percent"]), work, now)
            _in_range(work, now, marker, value)
            drafts.setdefault(marker, {})[image] = {"value": round(value, 4)}
            before.setdefault(marker, {})[image] = None if held is None else round(held, 3)
    markers = list(drafts)
    cell_id, state = autogates._step(notebook_id, None, by)  # noqa: SLF001
    if state == "theirs":
        cell_id = autogates._add(notebook_id, None, by)  # noqa: SLF001
    if on_step:
        on_step(cell_id, "started")
    try:
        ran = _save_gates(notebook_id, cell_id, markers, drafts, by)
        if ran["status"] == "done":
            # A save counts the gates it wrote: an image left alone is counted with them.
            ran = _save_gates(notebook_id, cell_id, markers, {}, by)
    except Exception:
        if on_step:
            on_step(cell_id, "failed")
        raise
    if on_step:
        on_step(cell_id, ran["status"])
    out = {"cell_id": cell_id, **ran}
    if ran["status"] == "done":
        said = autogates._said(notebook_id, cell_id, markers)  # noqa: SLF001
        out.update({k: v for k, v in said.items() if k != "to_review"})
    out["before"] = {m: _alike(per) for m, per in before.items()}
    changed = _what_changed(work, now, before, drafts)
    out["changed"] = changed[:40]
    out["scale"] = now["scale_label"]
    if failed:
        out["failed_stain"] = {m: {"images": per, "note": (
            f"No cell counts as {m}+ there, so a cell type that needs it is missing there, not rare: leave the image out where "
            f"that type is compared (`only`). A rule that asks for {m}- passes there.")} for m, per in failed.items()}
    return {**out, **_stale(notebook_id)}


def _brightest(work, now, marker) -> dict:
    """The marker's highest value in each image, on the scale its gates are set on, rounded up."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding, results, working

    with working.reading(work["path"]):
        image = np.asarray(results.obs_column(work["path"], work.get("image_column") or "imageid")).astype(str)
        values = np.asarray(embedding.marker_values(work, marker, now["layer"]), dtype=float)
    values = np.log1p(np.clip(values, 0, None)) if now["log"] else values
    out = {}
    for name in np.unique(image):
        held = values[(image == name) & np.isfinite(values)]
        out[str(name)] = float(np.ceil(held.max() * 1e4) / 1e4) if len(held) else 0.0
    return out


def _is_logged(work, now) -> bool:
    from plexora.plugins.scimap.server import gatestep

    return bool(now["log"] or gatestep.logged(work, now["layer"]))


def _moved(gate, percent, work, now) -> float:
    """`gate` with the staining it stands at `percent` higher or lower. A gate on a log scale moves in intensity too: 20%
    of a logged number is another change in every image."""
    import math

    times = 1 + percent / 100
    if times <= 0:
        _refuse("A gate cannot be lowered by 100% or more.")
    return math.log1p(math.expm1(gate) * times) if _is_logged(work, now) else gate * times


def _what_changed(work, now, before, drafts) -> list:
    """`[{marker, image, gate, positive}]`, each "before to after": the share of cells above the old gate and the new one."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding, results, working

    out = []
    with working.reading(work["path"]):
        image = np.asarray(results.obs_column(work["path"], work.get("image_column") or "imageid")).astype(str)
        for marker, per in drafts.items():
            values = np.asarray(embedding.marker_values(work, marker, now["layer"]), dtype=float)
            values = np.log1p(np.clip(values, 0, None)) if now["log"] else values
            for name, draft in per.items():
                held, was = values[(image == str(name)) & np.isfinite(values)], before[marker][name]
                if len(held):
                    share = [None if g is None else f"{100 * float((held > np.float32(g)).mean()):.1f}%" for g in (was, draft["value"])]
                    out.append({"marker": marker, "image": name, "gate": f"{was if was is not None else 'none'} to {draft['value']:.3g}",
                                "positive": f"{share[0] or 'not gated'} to {share[1]}"})
    return out


def _save_gates(notebook_id, cell_id, markers, drafts, by) -> dict:
    from plexora.plugins.scimap.server import agentsteps, notebooks

    notebooks.apply_ops(notebook_id, [{"op": "set_params", "id": cell_id, "agent": True, "params": {
        "marker": markers[0], "markerB": markers[1] if len(markers) > 1 else None, "drafts": drafts, "refresh": True}}])
    return agentsteps._run(notebook_id, cell_id, confirm=True, by=(by or {}).get("kind") or "agent")  # noqa: SLF001


def _alike(per) -> dict | float | None:
    values = list(per.values())
    return values[0] if len(set(values)) == 1 else per


def _in_range(work, now, marker, value) -> None:
    """A gate no cell comes near is a number on another scale (an intensity for a logged one, or the reverse)."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding, working

    with working.reading(work["path"]):
        held = np.asarray(embedding.marker_values(work, marker, now["layer"]), dtype=float)
    held = held[np.isfinite(held)]
    if not len(held):
        return
    low, high = float(held.min()), float(held.max())
    if now["log"]:
        low, high = float(np.log1p(max(low, 0))), float(np.log1p(max(high, 0)))
    if not low <= value <= high:
        _refuse(f"{marker} runs from {low:.3g} to {high:.3g} on the scale its gates are set on ({now['scale_label']}), so "
                f"{value:g} is outside it. Was it read on another scale?")


# -- samples -------------------------------------------------------------------------------------------------------


def set_samples(notebook_id, details) -> dict:
    """The samples' details as the person gave them: `[{column, values: {image: value}}]`, merged into the sheet every
    notebook on this data reads. An empty value clears one. A column the data has already starts from the data's own
    values, so that one image can be corrected and the others stay. Returns the columns now, and what the changed ones held."""
    from plexora.plugins.scimap.server import notebooks, regions, samples, store, tools

    document = store.load(notebook_id)
    listed = regions.images_of(document, notebooks.work_of(document))
    table = samples.get(document["context"])
    columns, rows = list(table["columns"]), {k: dict(v) for k, v in table["rows"].items()}
    before, own = {}, tools.image_level_columns(document)
    for item in details:
        name = str(item["column"]).strip()
        column = next((c for c in (*columns, *own) if c.lower() == name.lower()), name)
        if column == samples.KEY or not samples._NAME.match(column):  # noqa: SLF001
            _refuse(f"A column cannot be called {name!r}: letters, numbers, spaces and _ only, starting with a letter.")
        if column not in columns:
            columns.append(column)
        for image, value in (own.get(column) or {}).items():
            row = rows.setdefault(str(image), {})
            if not str(row.get(column) or "").strip():
                row[column] = str(value)
        if item.get("from_step"):
            item = {**item, "values": _measured(notebook_id, item["from_step"], listed)}
        named = {e["name"] for e in listed} | {str(e.get("project")) for e in listed}
        holds = {}    # {a value now: its images}, read before any changes: two groups can swap names
        for e in listed:
            holds.setdefault(str((rows.get(e["name"]) or {}).get(column) or "").strip().casefold(), []).append(e["name"])
        for asked, value in dict(item["values"]).items():
            group = holds.get(str(asked).strip().casefold()) if str(asked).strip() and str(asked).strip() not in named else None
            new = "" if value is None else str(value).strip()
            for image in group or [_image(listed, asked)]:
                row = rows.setdefault(image, {})
                old = str(row.get(column) or "")
                if old and old != new:
                    before.setdefault(column, {})[image] = old
                row[column] = new
    notebooks.save_samples(notebook_id, {"columns": columns, "rows": rows})
    saved = samples.get(store.load(notebook_id)["context"])
    out = {"samples": {}}
    for column in saved["columns"]:
        held = {e["name"]: (saved["rows"].get(e["name"]) or {}).get(column) for e in listed}
        values = {}
        for v in held.values():
            values[v or "(empty)"] = values.get(v or "(empty)", 0) + 1
        out["samples"][column] = values if len(values) <= 12 else f"{len(values)} values"
    if before:
        out["before"] = before
    grouped = [c for c in saved["columns"] if c in {str(i["column"]).strip() for i in details if i.get("from_step")}
               and isinstance(out["samples"].get(c), dict)]
    if grouped:
        out["next"] = (f"Whether age, sex, site or another detail differs between them: `function` tl.cohortDesign with groupBy "
                       f"{grouped[0]}, never read off the sheet.")
    return out


def _measured(notebook_id, asked, listed) -> dict:
    """`{image: value}` for a detail taken from a step's result, or from a number the samples have: the number itself, or
    the groups it is cut into (`_cut`). Images of one patient go together, by their mean."""
    from plexora.plugins.scimap.server import everyimage, naming, store, tools

    if asked.get("cell_id"):
        found = everyimage.values(notebook_id, asked["cell_id"], asked["number"], asked.get("plot"))
    else:
        held = tools._sample_rows(store.load(notebook_id))  # noqa: SLF001
        column = naming.one_of(asked["number"], {str(c) for row in held.values() for c in row or {}})
        if not column:
            _refuse(f"The samples have no {asked['number']}. For a number of a step's result, give its cell_id.")
        found = {i: float(v) for i, row in held.items() if tools._is_number(v := str((row or {}).get(column) or ""))}  # noqa: SLF001
        if not found:
            _refuse(f"{column} holds no numbers.")
    if not asked.get("split"):
        return {image: f"{v:g}" for image, v in found.items()}
    details, held = everyimage.known(store.load(notebook_id))
    patient = next((c for c in details if tools._UNIT_NAME.search(str(c)) and not tools._TRAIT_NAME.search(str(c))), None)
    whose = {i: str((held.get(i) or {}).get(patient) or i) if patient else i for i in found}
    each = {p: sum(v for i, v in found.items() if whose[i] == p) / sum(whose[i] == p for i in found) for p in set(whose.values())}
    group = _cut(each, asked["split"], asked["number"])
    return {i: group[whose[i]] for i in found}


def _cut(each, split, name) -> dict:
    """`{who: group}` of `{who: number}`: "median" or a count cuts into groups of as near the same size as ties allow, and a
    list cuts at those numbers. Equal numbers are never in two groups."""
    import numpy as np

    values = sorted(each.values())
    at = isinstance(split, (list, tuple))
    many = 2 if split == "median" else 0 if at else int(split)
    if len(set(values)) < max(many, 2):
        _refuse(f"{name} is the same in every image: there is no high and low." if len(set(values)) < 2 else
                f"{name} has {len(set(values))} different values, too few for {many} groups.")
    cuts = sorted({float(c) for c in split}) if at else [float(np.quantile(values, k / many)) for k in range(1, many)]
    names = ([f"below {cuts[0]:g}", *(f"{a:g} to {b:g}" for a, b in zip(cuts, cuts[1:])), f"{cuts[-1]:g} and above"] if at else
             {2: ["low", "high"], 3: ["low", "medium", "high"]}.get(many) or
             [f"{k} of {many}" + (" (lowest)" if k == 1 else " (highest)" if k == many else "") for k in range(1, many + 1)])
    # A number equal to the cut is below it, unless nothing is above (0, 1, 1, 1 at the median) or the person gave the cut.
    over = lambda v, cut: v >= cut if at or cut >= values[-1] else v > cut  # noqa: E731
    out = {who: names[sum(over(v, cut) for cut in cuts)] for who, v in each.items()}
    if len(set(out.values())) < 2:
        _refuse(f"Every {name} is {next(iter(out.values()))} (they go from {values[0]:g} to {values[-1]:g}). Cut elsewhere.")
    return out


def samples_from(notebook_id, path) -> dict:
    """A sample sheet (CSV, Excel) read into the samples' details. Its rows are matched to the images by whichever of its
    columns names them, or names something the samples have already (a sheet with one row a patient)."""
    from plexora.plugins.scimap.server import naming, notebooks, regions, samples, store, tools

    file = _file(notebook_id, path, (".csv", ".tsv", ".txt", ".xlsx", ".xls"))
    try:
        frame = samples.sheet(file.name, file.read_bytes())
    except ValueError as exc:
        _refuse(f"{file.name} could not be read: {exc}.")
    document = store.load(notebook_id)
    listed = regions.images_of(document, notebooks.work_of(document))
    held = tools._sample_rows(document)  # noqa: SLF001 -- the sheet's columns and the data's own (a patient column)
    known = {"the image": {e["name"]: [e["name"], str(e.get("project") or "")] for e in listed}}
    for column in {c for row in held.values() for c in row}:
        known[column] = {e["name"]: [str((held.get(e["name"]) or {}).get(column) or "")] for e in listed}
    best, key, by, rows = 0, None, None, {}
    for what, of_image in known.items():
        for column in frame.columns:
            values = [str(v).strip() for v in frame[column]]
            named = set(values) - {""}
            found = {image: next((m for n in names if n and (m := naming.one_of(n, named))), None) for image, names in of_image.items()}
            n = sum(1 for v in found.values() if v)
            # A column of a few words (an arm) matches as many images as the one that names them, and says nothing new.
            if n > best and len(named) == len([v for v in values if v]):
                best, key, by = n, column, what
                rows = {image: values.index(v) for image, v in found.items() if v}
    if not rows:
        _refuse(f"No column of {file.name} names these images. Its columns: {_few(frame.columns)}; the images: "
                f"{_few(e['name'] for e in listed)}. Say which row is which image, as samples.")
    columns = [c for c in frame.columns if c != key]
    if not columns:
        _refuse(f"{file.name} has no column besides {key}.")
    name = lambda c: re.sub(r"[^A-Za-z0-9_ ]+", "_", str(c)).strip("_ ") or "column"  # noqa: E731
    out = set_samples(notebook_id, [{"column": name(c), "values": {i: str(frame[c].iloc[at]).strip() for i, at in rows.items()}}
                                    for c in columns])
    lacking = [e["name"] for e in listed if e["name"] not in rows]
    return {**out, "read_from": file.name, "matched": f"{key} to {by}, {len(rows)} of {len(listed)} images",
            **({"no_row_for": lacking[:12]} if lacking else {})}


# -- ROIs ----------------------------------------------------------------------------------------------------------


def rois_of(notebook_id) -> list:
    """`[{image, id, category, name}]`: the ROIs of this notebook's images."""
    from plexora.plugins.roi.server import service
    from plexora.plugins.scimap.server import notebooks, regions, store

    document = store.load(notebook_id)
    out = []
    for entry in regions.images_of(document, notebooks.work_of(document, regions.data_of(document))):
        if not entry.get("project"):
            continue
        found = service.outlines(entry["project"], budget=8)
        kinds = {c["id"]: c for c in found["categories"]}
        for f in found["features"]:
            kind = kinds.get(f["category_id"]) or {}
            out.append({"image": entry["name"], "id": str(f["id"]), "category": str(kind.get("label") or ""),
                        "name": str(f.get("name") or ""), "locked": bool(f.get("locked") or kind.get("locked"))})
    return out


def _meant(there, item) -> list:
    """The ROIs one instruction is about: those that match everything it names."""
    listed = [r for r in there if all(not item.get(k) or str(item[k]).lower() == r[k].lower()
                                      for k in ("image", "category", "name", "id"))]
    if not any(item.get(k) for k in ("image", "category", "name", "id")):
        _refuse("Say which ROIs: by category, name or image.")
    if not listed:
        kinds = sorted({r["category"] for r in there})
        _refuse(f"No ROI matches {_few(f'{k} {item[k]}' for k in ('category', 'name', 'image', 'id') if item.get(k))}. "
                + (f"The categories: {_few(kinds)}." if kinds else "No ROI is drawn on these images."))
    return listed


def change_rois(notebook_id, rois, *, by=None, on_step=None) -> dict:
    """ROIs renamed, moved to another category or deleted: `[{category?, name?, image?, id?, to_category?, to_name?,
    delete?}]`. Undone as the page undoes its own (`undo_rois`)."""
    from plexora.plugins.scimap.server import regionwrite

    there = rois_of(notebook_id)
    change, gone, was = {}, {}, []
    for item in rois:
        to = {k: str(item[f"to_{k}"]).strip() for k in ("category", "name") if str(item.get(f"to_{k}") or "").strip()}
        if bool(item.get("delete")) == bool(to):
            _refuse("Each instruction either deletes ROIs or gives them a new category or name.")
        meant = _meant(there, item)
        locked = [r for r in meant if r["locked"]]
        if locked:
            _refuse(f"{len(locked)} of these ROIs {'is' if len(locked) == 1 else 'are'} locked. The person unlocks them in the viewer.")
        if to.get("name") and len(meant) > 1:
            _refuse(f"{len(meant)} ROIs match. Only one can be called {to['name']}: name the image and the ROI.")
        for r in meant:
            key = (r["image"], r["id"])
            if to:
                change.setdefault(key, {"image": r["image"], "id": r["id"]}).update(to)
            else:
                gone[key] = {"image": r["image"], "id": r["id"]}
            was.append({k: r[k] for k in ("image", "category", "name")})
    saved = regionwrite.save(notebook_id, {"change": [c for k, c in change.items() if k not in gone],
                                           "delete": list(gone.values()), "run": True, "by": by})
    out = {"changed": len([k for k in change if k not in gone]), "deleted": len(gone), "were": was[:20]}
    out.update(_ran_regions(saved, on_step))
    out["undo"] = "Call again with undo_rois: true. It holds until the next change of ROIs."
    return {k: v for k, v in out.items() if v not in (None, 0, [], "")}


def rois_from(notebook_id, files, *, by=None, on_step=None) -> dict:
    """ROI files (QuPath, OMERO, GeoJSON) drawn on the images they are of: `[{path, image?, scale?, offset_x?, offset_y?}]`.
    Placed first: a file whose outlines fall off the image is refused with where they fall, and nothing is kept."""
    from plexora.plugins.scimap.server import regionfiles, regionwrite

    placed, said = [], []
    for item in files:
        file = _file(notebook_id, item["path"], tuple(regionfiles._SUFFIXES))  # noqa: SLF001
        read = regionfiles.parse(notebook_id, file.name, file.read_bytes())
        image = _image(read["images"], item["image"]) if item.get("image") else None
        parts = [(image, None)] if image or not read["parts"] else [(p["match"], p["ids"]) for p in read["parts"]]
        for where, ids in parts:
            where = where or read["match"]
            if not where:
                _refuse(f"{file.name} does not say which image it is of. Give `image`: {_few(i['name'] for i in read['images'])}.")
            scale, offset = float(item.get("scale") or 1), [float(item.get("offset_x") or 0), float(item.get("offset_y") or 0)]
            looked = regionfiles.preview(notebook_id, read["file"], where, scale, offset)
            mine = [r for r in read["regions"] if ids is None or r["id"] in ids]
            off = [r for r in mine if r["id"] in looked["off"]]
            cells = {r["id"]: (looked["cells"] or {}).get(r["id"], 0) for r in mine}
            if len(off) * 2 > len(mine) or not any(cells.values()):
                far = [max(r["bounds"][2] for r in mine), max(r["bounds"][3] for r in mine)]
                _refuse(f"The ROIs of {file.name} do not lie on {where}: they reach {far[0]:.0f} × {far[1]:.0f} in the file"
                        + (f", and the image is {looked['size'][0]} × {looked['size'][1]} pixels" if looked.get("size") else "")
                        + ". Drawn on a smaller copy they need `scale` (file pixels per image pixel, such as 0.25), or they are of "
                          "another image.")
            placed.append({"file": read["file"], "image": where, "scale": scale, "offset": offset, **({"ids": ids} if ids is not None else {})})
            said.append({"file": file.name, "image": where, "rois": len(mine), "cells": sum(cells.values()),
                         "categories": sorted({r["category"] or r["name"] for r in mine})[:12],
                         **({"partly_off_the_image": len(off)} if off else {})})
    saved = regionwrite.save(notebook_id, {"files": placed, "run": True, "by": by})
    return {"read": said, **_ran_regions(saved, on_step), "undo": "Call again with undo_rois: true."}


def _ran_regions(saved, on_step) -> dict:
    """How the ROIs step went that a save of ROIs ran."""
    from plexora.plugins.scimap.server import agentsteps, runner

    cell_id, ran = saved.get("cell"), saved.get("ran") or {}
    if not cell_id:
        return {}
    if on_step:
        on_step(cell_id, "started")
    job = (runner.wait(ran["job_id"], agentsteps.WAIT_SECONDS) if ran.get("job_id") else None) or {}
    status = job.get("status") or ("failed" if ran.get("error") else "done")
    if on_step:
        on_step(cell_id, status)
    return {"cell_id": cell_id, "status": status, "error": ran.get("error") or job.get("error")}


def undo_rois(notebook_id) -> dict:
    from plexora.plugins.scimap.server import regionwrite, store

    if not (store.load(notebook_id).get(regionwrite.UNDO_KEY) or {}).get("receipts"):
        _refuse("There is no change of ROIs to undo.")
    done = regionwrite.undo(notebook_id)
    return {"put_back": done.get("undone") or [], "changed_since_and_left": done.get("left") or []}


# -- cell types kept for other data ----------------------------------------------------------------------------------


def save_template(notebook_id, name, cell_id=None) -> dict:
    """The rules of a Cell types step kept under a name, for any notebook (`template`)."""
    from plexora.plugins.scimap.server import notebooks, phenostep, store

    document = store.load(notebook_id)
    steps = [c for c in document["cells"] if c.get("tool") == "celltypes" and (cell_id in (None, c["id"]))]
    if not steps:
        _refuse("Which cell types? There is no such step." if cell_id else "Name the cells first: a template is the rules of a Cell types step.")
    name = str(name or "").strip()
    if not name:
        _refuse("What should the template be called?")
    if any(t["name"].casefold() == name.casefold() for t in phenostep.library()):
        _refuse(f"There is a template {name!r} already. Ask for another name: one is never written over.")
    try:
        phenostep.save(notebooks.work_for(document, steps[-1]), steps[-1].get("params") or {}, name)
    except (ValueError, KeyError) as exc:
        _refuse(str(exc))
    return {"saved": name, "types": next((t["types"] for t in phenostep.library() if t["name"] == name), None),
            "use": "In any notebook: tool celltypes, params {\"template\": \"" + name + "\"}."}


# -- what is out of date --------------------------------------------------------------------------------------------


def update_steps(notebook_id, *, on_step=None) -> dict:
    """Every step whose result is out of date, run again in order with its own settings (the page's Update all), and
    those that failed on a result that was missing when they were updated."""
    import time

    from plexora.plugins.scimap.server import agentsteps, notebooks, runner, store

    queued = notebooks.run_all(notebook_id, outdated=True, retry=True)
    if not queued:
        return {"updated": [], "note": "No step is out of date."}
    until, updated, failed = time.monotonic() + agentsteps.WAIT_SECONDS, [], []
    for item in queued:
        error = item.get("error")
        cell_id = item.get("cell_id") or (runner.get(item["job_id"]) or {}).get("cell_id")
        if on_step and not error:
            on_step(cell_id, "started")
        job = (runner.wait(item["job_id"], max(1, until - time.monotonic())) if item.get("job_id") else None) or {}
        status = "failed" if error else job.get("status") or "done"
        if on_step and not error:
            on_step(cell_id, status)
        n = agentsteps._number(store.load(notebook_id), cell_id)  # noqa: SLF001
        if status == "done":
            updated.append(n)
        else:
            why = error or job.get("error") or {}
            failed.append({"step": n, "cell_id": cell_id, "status": status,
                           **({"why": why.get("message") if isinstance(why, dict) else str(why)} if why else {})})
    return {"updated": updated, **({"not_updated": failed} if failed else {})}


# -- files ---------------------------------------------------------------------------------------------------------


def _slug(text) -> str:
    return re.sub(r"[^\w.-]+", "_", str(text or "")).strip("._")[:80] or "file"


def _free(folder, name) -> Path:
    """A path in `folder` that is not taken: `name`, else `name-2`..."""
    stem, end = os.path.splitext(name)
    path, n = folder / name, 2
    while path.exists():
        path, n = folder / f"{stem}-{n}{end}", n + 1
    return path


def keep(notebook_id, name, end, data) -> dict:
    """`data` as a file of the notebook's Files folder: `{file, size}`."""
    from plexora.plugins.scimap.server import pystep

    path = _free(pystep.files_of(notebook_id), f"{_slug(name)}.{end}")
    path.write_bytes(data)
    return {"file": path.name, "size": len(data)}


def file_of(notebook_id, name) -> Path:
    """The file `name` of the notebook's Files folder, and nothing outside it."""
    from plexora.plugins.scimap.server import pystep

    folder = pystep.files_of(notebook_id).resolve()
    path = (folder / str(name)).resolve()
    if path.parent != folder or not path.is_file():
        raise RunError("not_found", f"There is no file {os.path.basename(str(name))!r} in this notebook.")
    return path


def has_file(notebook_id, name) -> bool:
    """Whether the notebook's Files folder still holds `name`."""
    try:
        return bool(file_of(notebook_id, name))
    except RunError:
        return False


def save_file(notebook_id, what, *, cell_id=None, name=None, columns=None, fmt=None, filename=None, settings=None, rows=None,
              typed=False, text=None, measures=None, panels=None, by=None, on_step=None) -> dict:
    """One file for the person. `what`: a step's `plot` or the `numbers` it shows (`name`: the plot's id), a step's
    `table` (`name`: which, when it has several; `rows`: one laid out by the assistant instead), the `cells` with chosen columns, the `data` or the `notebook`.
    `measures`: a table of one row a patient instead, a column for each number named in words (`cellsets.of_each`).
    `page`: `text` with the plots it names, as a PDF (writeup.py). `figure`: `panels` as one figure with `text` as its legend (figurebook.py). `typed`: those rows were written out in the call, not computed by a script.
    Returns `{file, size, rows?, link}`."""
    from plexora.plugins.scimap.server import agentsteps, everyimage, pystep, store

    if what not in FORMATS:
        _refuse(f"what is one of {', '.join(FORMATS)}.")
    if measures and what in ("numbers", "table"):
        from plexora.plugins.scimap.server import cellsets

        whole = cellsets.of_each(notebook_id, measures, (settings or {}).get("source"), by=by, on_step=on_step)
        saved = save_file(notebook_id, "table", fmt=fmt, filename=filename or "each patient", rows=[whole["columns"], *whole["rows"]])
        return {**saved, "table": {"columns": whole["columns"], "rows": whole["rows"][:40], "of": len(whole["rows"])},
                **({"cells_named": whole["named"]} if whole["named"] else {})}
    fmt = str(fmt or FORMATS[what][0]).lower().lstrip(".")
    if fmt not in FORMATS[what]:
        _refuse(f"{what} is saved as {' or '.join(FORMATS[what])}, not {fmt}.")
    document = store.load(notebook_id)
    cell = next((c for c in document.get("cells") or [] if c["id"] == cell_id), None)
    if what in ("plot", "numbers", "table") and cell is None and not rows:
        _refuse(f"Which step? Give the cell_id its {what} is in.")
    again = everyimage.typed_again(notebook_id, rows) if rows and what == "table" and typed else None
    if again:
        _refuse(f"{agentsteps.step_name(again)} ({again['id']}) holds these numbers: save its table with that cell_id, which has "
                "every image with its patient and groups. For another layout, build `rows` in run_program from "
                f"scimap_read_notebook with table \"{everyimage.NAME}\". Numbers and groups are never typed again by hand.")
    folder = pystep.files_of(notebook_id)
    base = agentsteps.step_name(cell) if cell else document.get("title") or "notebook"
    path = _free(folder, _slug(Path(str(filename)).stem if filename else
                               f"{base} {name}" if name and what != "cells" else f"{base} cells" if what == "cells" else base) + f".{fmt}")
    part = path.with_name(path.name + ".part")
    try:
        said = {"rows": _write(part, rows[0], rows[1:])} if rows and what == "table" else {
            "plot": _plot, "picture": _picture, "numbers": _numbers, "table": _table, "cells": _cells, "data": _data_file,
            "notebook": _notebook, "page": _page, "figure": _figure}[what](
                notebook_id, part, cell=cell, name=name, columns=columns, fmt=fmt, settings=settings, text=text, panels=panels, title=filename)
        if fmt == "xlsx":
            _as_excel(part, said.get("rows"))
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    return {"file": path.name, "size": path.stat().st_size, **said,
            "where": "The notebook's Files folder. The person has a Download button for it in the chat."}


def _plot(notebook_id, path, *, cell, name, fmt, settings, **_) -> dict:
    from plexora.plugins.scimap.server import agentsteps, notebooks

    if not name:
        shown = [p["view"] for p in agentsteps.digest(notebook_id, cell["id"], rows=1).get("plots") or []]
        _refuse(f"Which plot? name is one of: {_few(shown, 30)}.")
    opts = agentsteps.settings_of(notebook_id, cell["id"], name, settings)
    entry = notebooks.view_for(notebook_id, cell["id"], name, opts or {})
    if entry.get("error") or entry.get("unavailable"):
        _refuse(entry.get("error") or entry["unavailable"])
    data, _name = notebooks.figure_file(notebook_id, cell["id"], name, fmt, view=name, opts=opts or {})
    path.write_bytes(data)
    return {}


def _picture(notebook_id, path, *, name, settings, **_) -> dict:
    """The tissue, or single cells, as one of the viewer's own abilities draws them (`name`, `settings`: its arguments)."""
    from plexora.agent import registry
    from plexora.plugins.scimap.server import autogates, viewertools

    tool, arguments = viewertools.meant(notebook_id, {"tool": name or "render_region", "arguments": settings})
    cap = viewertools.capabilities()[tool]
    if cap.permission != "read":
        _refuse(f"{tool} draws no picture.")
    outcome = registry.invoke(autogates._session(), cap.name, arguments)
    if not outcome.get("ok"):
        error = outcome.get("error") or {}
        wrong = "; ".join(f"{'.'.join(map(str, d.get('loc') or ()))}: {d.get('msg')}" for d in error.get("detail") or ()
                          if isinstance(d, dict))
        _refuse((error.get("message") or f"{tool} drew nothing.") + (f" {wrong}. {tool} takes " + "; ".join(
            f"{k} ({v})" for k, v in viewertools.takes(cap).items()) if wrong else ""))
    found = outcome.get("_images") or (outcome.get("result") or {}).get("_images") or []
    if not found:
        _refuse(f"{tool} draws no picture. render_region draws the tissue, render_cell_gallery single cells.")
    path.write_bytes(found[0]["data"] if isinstance(found[0], dict) else found[0])
    return {"shows": tool}


#: Rows an Excel sheet holds.
_SHEET = 1_048_576


def _as_excel(path, rows) -> None:
    """The CSV at `path` made an Excel file in its place: numbers as numbers, everything else as text and never a formula."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell

    if (rows or 0) >= _SHEET:
        _refuse(f"An Excel sheet holds {_SHEET:,} rows and this has {rows:,}. Save it as csv.")
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Table")

    def cell(text):
        try:
            number = float(text)
            return (int(number) if re.fullmatch(r"-?\d{1,15}", text) else number) if math.isfinite(number) else text
        except ValueError:
            # Without the mark a CSV's text needs to stay text (`results._csv_cell`): a cell here is typed.
            held = WriteOnlyCell(sheet, value=text[1:] if re.match(r"'[=+\-@\t]", text) else text)
            held.data_type = "s"
            return held

    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f):
            sheet.append([cell(v) if v != "" else None for v in row])
    book.save(path)


def _write(path, columns, rows) -> int:
    from plexora.plugins.scimap.server import results

    n = 0
    # The byte-order mark: Excel otherwise reads µm and other names outside ASCII as Latin-1.
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(",".join(results._csv_cell(c) for c in columns) + "\r\n")  # noqa: SLF001
        for row in rows:
            f.write(",".join(results._csv_cell(v) for v in row) + "\r\n")  # noqa: SLF001
            n += 1
    return n


def _numbers(notebook_id, path, *, cell, name, settings, **_) -> dict:
    from plexora.plugins.scimap.server import agentsteps, notebooks

    if not name:
        _refuse("Which plot's numbers? Give its id as name.")
    entry = notebooks.view_for(notebook_id, cell["id"], name, agentsteps.settings_of(notebook_id, cell["id"], name, settings) or {})
    if entry.get("error") or entry.get("unavailable"):
        _refuse(entry.get("error") or entry["unavailable"])
    found = agentsteps.drawn_table(entry)
    if not found:
        _refuse("This plot has no table of numbers: it is drawn from every cell. Save the cells instead.")
    return {"rows": _write(path, found["columns"], found["rows"])}


def _table(notebook_id, path, *, cell, name, **_) -> dict:
    """A step's table, whole: read where the analysis keeps it when the page shows its first rows only."""
    from plexora.plugins.scimap.server import agentsteps, everyimage, notebooks, pystep

    body = notebooks.summary(notebook_id, cell["id"])
    held = [t for t in [body.get("table"), *(body.get("tables") or ())] if t]
    names = [t["name"] for t in held if t.get("name")]
    if name == everyimage.NAME:
        name = None
    if name and name not in names:
        from plexora.plugins.scimap.server import views

        if views.find(cell["tool"], name) is not None:    # a plot by its name: its numbers are its table
            return _numbers(notebook_id, path, cell=cell, name=name, settings=None)
        _refuse(f"This step has no table {name!r}. " + (f"It has {_few(names)}." if names else "Leave name out."))
    shown = next((t for t in held if t.get("name") == name), None) if name else body.get("table")
    if not shown:
        whole = everyimage.table(notebook_id, body)
        if whole:
            return {"rows": _write(path, whole["columns"], whole["rows"]), "columns": whole["columns"][:40]}
        found = agentsteps.main_table(body, 100_000)
        if not found:
            _refuse("This step has no table. Its plots have numbers: save those (numbers).")
        return {"rows": _write(path, found["columns"], found["rows"]),
                **({"of": found["of"]} if found["of"] > len(found["rows"]) else {})}
    total = int(shown.get("total") or len(shown["rows"]))
    if total > len(shown["rows"]):
        whole = _whole(notebook_id, cell, shown.get("name"), held.index(shown), pystep.TOOL)
        if whole is not None:
            if isinstance(whole, Path):
                shutil.copyfile(whole, path)
            else:
                whole.to_csv(path, index=False, encoding="utf-8-sig")
            return {"rows": total}
    n = _write(path, *everyimage.with_details(notebook_id, [c["label"] for c in shown["columns"]], shown["rows"]))
    return {"rows": n, **({"of": total, "note": f"Only the first {n:,} of {total:,} rows are kept."} if total > n else {})}


def _whole(notebook_id, cell, name, at, python):
    """The table with every row: the file a script left, or the frame in the data; None when neither is there."""
    import pandas as pd

    from plexora.plugins.scimap.server import notebooks, results

    _cell, _run, work, eff, _display = notebooks._figure_inputs(notebook_id, cell["id"])  # noqa: SLF001
    if cell.get("tool") == python:
        held = Path(eff.get("files") or "") / f"table_{at}.csv"
        return held if held.is_file() else None
    try:
        frame = results._uns_frame(work["path"], name or eff.get("label"))  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- a table worked out for the page alone
        return None
    if not isinstance(frame, pd.DataFrame):
        return None
    return frame if isinstance(frame.index, pd.RangeIndex) else frame.reset_index()


def _cells(notebook_id, path, *, cell, columns, **_) -> dict:
    """One row a cell: its name, image and position, then what was asked for: columns of the data, or markers."""
    import anndata as ad
    import pandas as pd

    from plexora.plugins.scimap.server import notebooks, store, working

    document = store.load(notebook_id)
    work = notebooks.work_for(document, cell["id"]) if cell else \
        notebooks.work_of(document, document.get("data_current") or notebooks.MAIN)
    if not work.get("exists"):
        _refuse("Prepare the data first.")
    with working.reading(work["path"]):
        backed = ad.read_h5ad(work["path"], backed="r")
        try:
            held, markers = [str(c) for c in backed.obs.columns], [str(m) for m in backed.var_names]
            wanted = [str(c) for c in columns or ()]
            lacking = [c for c in wanted if c not in held and c not in markers]
            if lacking:
                _refuse(f"There is no {_few(lacking)}. The columns: {_few(held, 40)}. The markers: {_few(markers, 40)}.")
            if len(wanted) > COLUMNS:
                _refuse(f"At most {COLUMNS} columns fit one file of cells. Save the data instead.")
            first = [c for c in (work.get("image_column") or "imageid", work.get("x_column"), work.get("y_column"),
                                 working.X_COLUMN, working.Y_COLUMN) if c in held]
            obs = [c for c in dict.fromkeys([*first, *wanted]) if c in held]
            genes = [c for c in dict.fromkeys(wanted) if c not in held]
            at = [markers.index(g) for g in genes]
            for start in range(0, backed.n_obs, ROWS):
                stop = min(start + ROWS, backed.n_obs)
                part = backed.obs.iloc[start:stop][obs].copy()
                if genes:
                    values = backed.X[start:stop]
                    values = values.toarray() if hasattr(values, "toarray") else values
                    part = pd.concat([part, pd.DataFrame(values[:, at], columns=genes, index=part.index)], axis=1)
                part.index.name = "cell"
                part.to_csv(path, mode="a" if start else "w", header=not start,
                            encoding="utf-8" if start else "utf-8-sig", quoting=csv.QUOTE_MINIMAL)
            n = int(backed.n_obs)
        finally:
            backed.file.close()
    return {"rows": n, "columns": ["cell", *obs, *genes]}


def _data_file(notebook_id, path, *, cell, **_) -> dict:
    """The data as the notebook has it now, with every result, as one `.h5ad`: a copy, so the notebook keeps its own."""
    from plexora.plugins.scimap.server import notebooks, store, working

    document = store.load(notebook_id)
    work = notebooks.work_for(document, cell["id"]) if cell else \
        notebooks.work_of(document, document.get("data_current") or notebooks.MAIN)
    if not work.get("exists"):
        _refuse("Prepare the data first.")
    size = os.path.getsize(work["path"])
    if shutil.disk_usage(path.parent).free < size * 1.1:
        _refuse(f"The data is {size / 1e9:.1f} GB and there is no room for a copy.")
    with working.reading(work["path"]):
        shutil.copyfile(work["path"], path)
    return {"cells": work.get("n_cells")}


def _page(notebook_id, path, *, text, settings, **_) -> dict:
    from plexora.plugins.scimap.server import writeup

    return writeup.write(notebook_id, path, text, pages=(settings or {}).get("pages"))


def _figure(notebook_id, path, *, fmt, panels, text, title, **_) -> dict:
    from plexora.plugins.scimap.server import figurebook

    return figurebook.make(notebook_id, path, fmt=fmt, panels=panels, title=Path(str(title)).stem.replace("_", " ") if title else None, legend=text)


def _notebook(notebook_id, path, *, fmt, **_) -> dict:
    from plexora.plugins.scimap.server import export

    _name, _kind, payload = export.build(notebook_id, fmt)
    path.write_bytes(payload if isinstance(payload, bytes) else str(payload).encode("utf-8"))
    return {}
