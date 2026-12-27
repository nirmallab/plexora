"""The Regions from the viewer step: the regions drawn in Plexora, as columns.

Plexora's ROI store is the one record of a region. The step's run is Scimap
Pro's `hl.syncFromViewer(what="regions")`, which reads the regions out of this
Plexora and labels each cell by the region its center is in: one call for the
whole dataset, or one per project where SCIMAP Pro reads one project at a time. This module answers the step's reads and builds the call:

* `setup`: the categories (QC ones apart), how many regions each image has,
  the columns that already hold regions, and whether each image's cells land
  on the image once their coordinates are mapped (they must, or the labels
  would be wrong without anything looking wrong);
* `plan`: the calls, with the step's choices -- categories, the overlap rule,
  the QC column -- and the fingerprint of the regions used, so a later edit in
  the viewer can be told apart from an edit to a category the step ignores.
"""

from __future__ import annotations

import hashlib
import json

from plexora.plugins.scimap.server import regions

#: How a cell inside two regions is labelled, in the form's words.
OVERLAPS = (("combine", "Both names"), ("smallest", "Smallest ROI"), ("order", "Category order"))


def _own_outputs(document, cell_id) -> list:
    for cell in document.get("cells") or []:
        if cell.get("id") == cell_id:
            run = cell.get("run") or {}
            prev = run if run.get("status") == "done" else run.get("previous") or {}
            return [str(s).partition(":")[2] for s in prev.get("outputs") or [] if str(s).startswith("obs:")]
    return []


def setup(notebook_id, cell_id=None, known=None) -> dict:
    """What the step's form and the ROI sheet read.

    `known`: `{project: digest}` the page already holds the regions of (from an
    earlier answer's `revisions`). Those projects' regions are not sent again
    while their digest is unchanged; `kept` names them, and the page keeps its
    own rows for them. Without `known`, every region is sent."""
    from plexora.plugins.scimap.server import notebooks

    # The cells the ROIs label: the ROI sheet counts, colors and draws the same ones (`data_id`).
    document, work = notebooks._embedding_work(notebook_id)
    data_id = regions.data_of(document)
    if data_id != notebooks.MAIN:
        work = notebooks.work_of(document, data_id)
    projects = list(dict.fromkeys(i["project"] for i in regions.images_of(document, work)))
    revisions = {p: regions.project_digest(p)[:16] for p in projects}
    kept = [p for p in projects if isinstance(known, dict) and known.get(p) == revisions[p]]
    inv = regions.inventory(document, work)
    made = regions.frames(document, work)
    with notebooks._reading(work["path"]):
        try:
            shares = regions.on_image(document, work, made)
        except Exception:  # noqa: BLE001 -- the guard says it could not look
            shares = {}
    own = _own_outputs(document, cell_id) if cell_id else []
    existing = [c for c in regions.existing(document, work) if c["name"] not in own]
    params = {}
    if cell_id:
        for cell in document.get("cells") or []:
            if cell.get("id") == cell_id:
                params = cell.get("params") or {}
    plain, qc = regions.selected(params, inv)
    from plexora.plugins.scimap.server import install

    images = []
    for image in inv["images"]:
        frame = made.get(image["name"]) or {}
        share = shares.get(image["name"])
        problem = frame.get("error") or (
            f"Only {share:.0%} of {image['name']}'s cells land on its image with these coordinates; "
            "its ROIs would label the wrong cells." if share is not None and share < regions.MIN_ON_IMAGE
            and image["regions"] else "")
        images.append({**image, "on_image": share, "problem": problem})
    return {
        "categories": inv["categories"],
        "images": images,
        "chosen": plain,
        "qc_chosen": qc,
        "existing": existing,
        "label": regions.free_label(params.get("label") or regions.DEFAULT_LABEL, work, own),
        "overlaps": [{"value": v, "label": t} for v, t in OVERLAPS],
        "unit": "µm" if (work or {}).get("coordinates") == "um" else "px",
        "digest": regions.digest(document),
        "data_id": data_id,
        # The Regions sheet: every region, what the step leaves out, and what
        # the installed SCIMAP Pro can do (`why` says what it cannot).
        "regions": regions.listing(document, work, only=set(projects) - set(kept) if kept else None),
        # The ROI sheet's ledger: each project's regions by digest, and the
        # working file's version (outlines and cell counts follow both).
        "revisions": revisions,
        "kept": kept,
        "stamp": hashlib.sha1(json.dumps([regions.work_stamp(work), made], default=str).encode()).hexdigest()[:16],
        "skip": {p: sorted(ids) for p, ids in regions.skipped(params).items()},
        "overlap": params.get("overlap") or "combine",
        "step": cell_id,
        "supports": {k: install.supports(k) for k in ("region_pick", "region_ids", "region_files",
                                                      "region_counts")},
        "why": {k: install.why_not(k) for k in ("region_pick", "region_files", "region_counts")},
    }


def plan(document, work, p, image_column, cell_id=None) -> dict:
    """`{key, kwargs, before, label, regions}`: the calls the step's run makes."""
    inv = regions.inventory(document, work)
    plain, qc = regions.selected(p, inv)
    if not plain and not qc:
        if not inv["categories"]:
            raise ValueError("There are no ROIs yet. Add some with ROIs: draw them in the viewer or on "
                             "the tissue map, or bring them in from a file.")
        raise ValueError("Choose at least one category of ROIs.")
    own = _own_outputs(document, cell_id) if cell_id else []
    label = str(p.get("label") or "").strip() or regions.free_label(regions.DEFAULT_LABEL, work, own)
    taken = {c["name"] for c in work.get("columns") or []} - set(own)
    from plexora.plugins.scimap.server import install

    skip = regions.skipped(p)
    if skip and not install.supports("region_pick"):
        raise ValueError(install.why_not("region_pick"))
    # Each cell's region id: new steps ask for it, where SCIMAP Pro can write it.
    ids = bool(p.get("ids")) and install.supports("region_ids")
    for name in (label, f"{label}_name", f"{label}_qc") + ((f"{label}_id",) if ids else ()):
        if name in taken:
            raise ValueError(f"The working file has a column named {name} that this step did not make; "
                             "choose another name.")
    overlap = p.get("overlap") if p.get("overlap") in {v for v, _ in OVERLAPS} else "combine"
    if inv.get("unresolved"):
        from plexora.plugins.scimap.server import images

        project = inv["unresolved"][0]
        raise images.unresolved_error(project, images.values_of(document, work, project),
                                      work.get("image_column") or "imageid")
    made = regions.frames(document, work)
    counts = {i["name"]: i["regions"] for i in inv["images"]}
    for image, frame in made.items():
        if frame.get("error") and counts.get(image):
            raise ValueError(frame["error"])
    if work.get("path"):
        # Refused rather than mislabelled: cells that do not land on their
        # image under the mapping would be given the wrong regions silently.
        try:
            shares = regions.on_image(document, work, made)
        except Exception:  # noqa: BLE001 -- the file cannot be read here; the run will say
            shares = {}
        for image, share in shares.items():
            if share is not None and share < regions.MIN_ON_IMAGE and counts.get(image):
                raise ValueError(f"Only {share:.0%} of {image}'s cells land on its image with these coordinates, "
                                 "so its ROIs would label the wrong cells. Check the project's pixel size "
                                 "or its table correction in the viewer.")
    shown = {i["name"] for i in inv["images"] if i["shown"]}
    by_project = {}
    for image in regions.images_of(document, work):
        if image["name"] in shown:
            by_project.setdefault(image["project"], []).append(image["name"])

    def call(project, names, column, categories, name_column):
        """`project`: one project, or `{image: project}` for all of them."""
        options = {"overlap": overlap, "outsideLabel": regions.OUTSIDE, "noRegionsLabel": regions.NO_REGIONS,
                   "categories": categories,
                   "transform": {n: made[n]["xy"] for n in names if "xy" in (made.get(n) or {})}}
        if name_column:
            options["nameLabel"] = name_column
            if ids:
                options["idLabel"] = f"{column}_id"
        # Only when something is left out: an option that is not passed keeps
        # an older step's call, and its identity, as it was.
        out = {rid for each in dict.fromkeys(project.values()) for rid in skip.get(each) or ()} \
            if isinstance(project, dict) else set(skip.get(project) or ())
        if out:
            options["excludeRegions"] = sorted(out)
        return {"key": "hl.syncFromViewer", "label": None,
                "kwargs": {"what": ["regions"], "viewer": "plexora", "project": project, "subset": names,
                           "imageId": image_column, "regionsLabel": column, "regionsBy": "category",
                           "regionOptions": options, "recompute": True, "peer": "inprocess"}}

    calls = []
    # A region is left out by its id: two projects that hold the same id (one
    # was copied from the other) and do not both leave it out are read apart.
    held = {}
    for project in by_project:
        for feature in regions._inventory_of(project)["features"] if skip else ():  # noqa: SLF001
            held.setdefault(feature["id"], set()).add(project)
    clash = any(held.get(rid, set()) - {each for each in by_project if rid in (skip.get(each) or ())}
                for left_out in skip.values() for rid in left_out)
    if len(by_project) > 1 and install.many_projects() and not clash:
        together = {name: project for project, names in sorted(by_project.items()) for name in names}
        groups = [(together, sorted(together))]
    else:
        groups = sorted(by_project.items())
        # SCIMAP Pro refuses a call that finds no ROI while the column is not there yet: a project that has some goes
        # first and makes it. The order is left alone when it already does, so an older step keeps its identity.
        drawn = [bool(regions._inventory_of(project)["features"]) for project, _ in groups]  # noqa: SLF001
        if groups and not drawn[0] and any(drawn):
            groups.insert(0, groups.pop(drawn.index(True)))
    for project, names in groups:
        if plain:
            calls.append(call(project, names, label, plain, f"{label}_name"))
        if qc:
            calls.append(call(project, names, f"{label}_qc", qc, None))
    if not calls:
        raise ValueError("No image of this notebook has ROIs to use.")
    main = calls[-1]
    rows = regions.features(document, work, plain + qc, skip)
    if not rows and skip:
        raise ValueError("Every ROI is left out. Tick at least one ROI.")
    outputs = (([f"obs:{label}", f"obs:{label}_name"] + ([f"obs:{label}_id"] if ids else [])) if plain else []) \
        + ([f"obs:{label}_qc"] if qc else [])
    used = {"fingerprint": regions.fingerprint(rows), "features": rows,
            "digest": regions.digest(document), "categories": plain, "qc": qc, "overlap": overlap,
            # The categories' colors as drawn: the column wears them in every later step (notebooks._inherit_colors).
            "colors": {c["label"]: c["color"] for c in inv["categories"] if c["label"] in plain + qc and c.get("color")}}
    if skip:
        used["skip"] = {project: sorted(found) for project, found in skip.items()}
    return {"key": main["key"], "kwargs": main["kwargs"], "label": label, "before": calls[:-1],
            "inputs": {}, "writes_columns": outputs, "regions": used}


_OUTCOMES: dict = {}


def outcome(notebook_id, cell_id) -> dict | None:
    """What a done step wrote, read back from the working file: per column, the
    cells in each category and in each named ROI, and the cells in none.

    `{label, cells, images, columns: [{name, kind, groups: [{label, cells, color}],
    outside, none}], names: [{label, category, cells}]}`; None before a run.
    Kept per (file, mtime, run) so the step's body costs one read per run.
    """
    import numpy as np

    from plexora.plugins.scimap.server import notebooks, results, store

    document = store.load(notebook_id)
    cell = next((c for c in document.get("cells") or [] if c.get("id") == cell_id), None)
    run = (cell or {}).get("run") or {}
    if run.get("status") != "done":
        return None
    # The data the step ran on: on cells that passed quality, its labels are not in the main data.
    work = notebooks.work_of(document, notebooks.data_id_of(document, cell))
    path = work.get("path")
    if not path or not work.get("exists"):
        return None
    effective = run.get("effective") or {}
    label = str(effective.get("label") or (cell.get("params") or {}).get("label") or regions.DEFAULT_LABEL)
    key = (str(path), work.get("mtime"), run.get("finished_at") or run.get("job_id"), label)
    if key in _OUTCOMES:
        return _OUTCOMES[key]
    used = effective.get("regions") or {}
    names = {c["name"] for c in work.get("columns") or []}
    inv = regions.inventory(document, work)
    colors = {c["label"]: c.get("color") for c in inv.get("categories") or []}
    empty = {regions.OUTSIDE, regions.NO_REGIONS, "", "nan", "None"}

    def counted(column):
        values = np.asarray(results.obs_column(path, column)).astype(str)
        labels, counts = np.unique(values, return_counts=True)
        return {str(k): int(v) for k, v in zip(labels, counts)}

    total = int(work.get("n_cells") or 0)
    columns = []
    for name, kind in ((label, "regions"), (f"{label}_qc", "qc")):
        if name not in names:
            continue
        found = counted(name)
        total = total or sum(found.values())
        groups = sorted(({"label": k, "cells": v, "color": colors.get(k)} for k, v in found.items() if k not in empty),
                        key=lambda g: -g["cells"])
        columns.append({"name": name, "kind": kind, "groups": groups,
                        "outside": int(found.get(regions.OUTSIDE, 0)), "none": int(found.get(regions.NO_REGIONS, 0))})
    per_name = []
    # A feature row: [image, id, hash, name, category].
    rows = [f for f in used.get("features") or [] if len(f) > 4]
    held = [str(f[3] or "") for f in rows]
    by_id = counted(f"{label}_id") if len(set(held)) < len(held) and f"{label}_id" in names else {}
    if by_id and set(by_id) - empty <= {str(f[1]) for f in rows} and len({f[1] for f in rows}) == len(rows):
        # Two images may each have a "Tumor 1": counted by id, with the image said, never summed into one.
        per_name = sorted(({"label": str(f[3] or f[4]), "category": f[4], "cells": by_id.get(str(f[1]), 0),
                            **({"image": f[0]} if held.count(str(f[3] or "")) > 1 else {})} for f in rows),
                          key=lambda g: -g["cells"])
    elif f"{label}_name" in names:
        found = counted(f"{label}_name")
        category_of = {str(f[3] or ""): f[4] for f in rows}
        per_name = sorted(({"label": k, "category": category_of.get(k), "cells": v} for k, v in found.items()
                           if k not in empty), key=lambda g: -g["cells"])
    images = {str(f[0]) for f in used.get("features") or [] if f}
    out = {"label": label, "cells": total, "images": len(images), "rois": len(used.get("features") or []),
           "columns": columns, "names": per_name[:50], "written": [c for c in (label, f"{label}_name", f"{label}_id",
                                                                             f"{label}_qc") if c in names]}
    if len(_OUTCOMES) > 32:
        _OUTCOMES.clear()
    _OUTCOMES[key] = out
    return out


def current(document, work, cell) -> dict | None:
    """`{fingerprint, features, diff}` of the regions a done step uses now,
    or None when they are the ones it ran with (or it has not run)."""
    run = cell.get("run") or {}
    used = (run.get("effective") or {}).get("regions") or {}
    if run.get("status") != "done" or not used:
        return None
    rows = regions.features(document, work, list(used.get("categories") or []) + list(used.get("qc") or []),
                            regions.skipped(cell.get("params")))
    now = regions.fingerprint(rows)
    if now == used.get("fingerprint"):
        return None
    return {"fingerprint": now, "features": rows, "diff": regions.diff(used.get("features"), rows)}
