"""The Regions from the viewer step: the regions drawn in Plexora, as columns.

Plexora's ROI store is the one record of a region. The step's run is Scimap
Pro's `hl.syncFromViewer(what="regions")`, which reads the regions out of this
Plexora and labels each cell by the region its center is in: one call for the
whole dataset, or one per project where SCIMAP Pro reads one project at a time. This module answers the step's reads and builds the call:

* `setup`: the categories (QC ones apart), how many regions each image has,
  the columns that already hold regions, and whether each image's cells land
  on the image once their coordinates are mapped (they must, or the labels
  would be wrong without anything looking wrong);
* `plan`: the calls, with the step's choices -- categories, the column each
  is saved in, the QC column -- and the fingerprint of the regions used, so a later edit in
  the viewer can be told apart from an edit to a category the step ignores.
"""

from __future__ import annotations

import hashlib
import json

from plexora.plugins.scimap.server import regions

#: How a cell inside two regions of one column is labelled: both names joined, unless an older notebook chose
#: another rule. The ROI sheet asks for overlaps between categories to be settled instead (regionoverlap.py).
OVERLAPS = ("combine", "smallest", "order")

#: ROI labels added to a column that came with the data (`added`): the column as it came is kept beside it under this
#: ending, every run starts from it, and it goes back when the labels do. The ROIs' own columns are `<column>_ROI`.
BEFORE = "_before_ROIs"


def step_of(document) -> dict | None:
    """The notebook's ROIs step (the last one), or None."""
    return next((c for c in reversed(document.get("cells") or []) if c.get("tool") == "regions"), None)


def _own_outputs(document, cell_id) -> list:
    """The columns the step made. A column of the data it added labels to is not one: that stays the data's."""
    made = _written(document, cell_id)
    return [name for name in made if f"{name}{BEFORE}" not in made]


def _written(document, cell_id) -> list:
    for cell in document.get("cells") or []:
        if cell.get("id") == cell_id:
            run = cell.get("run") or {}
            prev = run if run.get("status") == "done" else run.get("previous") or {}
            # Columns an earlier run wrote and this one did not (a category moved to another) are its own too.
            earlier = ((prev.get("effective") or {}).get("regions") or {}).get("made") or []
            wrote = list(prev.get("outputs") or []) + list((prev.get("effective") or {}).get("writes_columns") or [])
            now = list(dict.fromkeys(str(s).partition(":")[2] for s in wrote if str(s).startswith("obs:")))
            return now + [c for c in earlier if c not in now]
    return []


def id_columns(document) -> set:
    """The `<column>_id` columns the ROIs steps made (a deleted step's too): the codes that tell two "Tumor 1" apart.
    Plexora counts by them; they are left out of every list of columns, unless a step was run on one."""
    from plexora.plugins.scimap.server import lineage

    cells = document.get("cells") or []
    out = set()
    for cell in [*cells, *((d or {}).get("cell") or {} for d in document.get("deleted") or [])]:
        if cell.get("tool") != "regions":
            continue
        for run in (cell.get("run") or {}, lineage.shown_run(cell) or {}):
            made = lineage.columns_made(run) | set(((run.get("effective") or {}).get("regions") or {}).get("made") or [])
            out |= {name for name in made if name.endswith("_id") and name[:-len("_id")] in made}
    return out - {name for cell in cells for name in lineage.reads(cell)} if out else out


def hide_ids(document, work) -> dict:
    """`work` with those columns marked as ids, the kind no picker offers and no role is given."""
    hidden = id_columns(document)
    if not any(c.get("name") in hidden and c.get("kind") == "category" for c in work.get("columns") or []):
        return work
    return {**work, "columns": [{"name": c["name"], "kind": "id", "n": c.get("n")} if c.get("name") in hidden else c
                                for c in work["columns"]]}


def added_to(run) -> dict:
    """`{column of the data: the ROIs' own column}` a run added labels to."""
    return dict((((run or {}).get("effective") or {}).get("regions") or {}).get("added") or {})


def data_columns(document, work) -> list:
    """`[{name, n, values}]`: the columns of groups that came with the data, which ROI labels can be added to. Not the
    image or sample columns, and not what a step made."""
    from plexora.plugins.scimap.server import lineage, sharing, tools

    columns = [c for c in (work or {}).get("columns") or [] if c.get("kind") == "category"]
    names = {c["name"] for c in columns}
    made = set()
    for cell in document.get("cells") or []:
        for run in (cell.get("run") or {}, lineage.shown_run(cell) or {}):
            made |= (lineage.columns_made(run) | sharing._token_names({"run": run}, "writes")) - set(added_to(run))  # noqa: SLF001
    made |= {name for name, role in tools.column_roles(document, work).items() if role in ("details", "states")}
    not_these = made | set(tools.sample_columns(document)) | {(work or {}).get("image_column") or "imageid"}
    return [{"name": c["name"], "n": int(c.get("n") or 0), "values": [str(v) for v in (c.get("categories") or [])[:4]]}
            for c in columns
            if c["name"] not in not_these and not c["name"].endswith(BEFORE) and not tools.is_field_of_view(c["name"])
            and not (c["name"].endswith("_ROI") and f"{c['name'][:-4]}{BEFORE}" in names)]


def added_columns(p, label, plain, document, work, own) -> dict:
    """`{column: the ROIs' own column}` for the data's columns this step's categories go in (`p["added"]`). A name is
    only taken as one when the step says so, so a typed name never lands on the data's own column."""
    where = regions.column_map(p, label)
    wanted = {regions.column_name(name) for name in (p or {}).get("added") or []}
    taken = {c["name"] for c in (work or {}).get("columns") or []} - set(own)
    used = list(dict.fromkeys(where.get(category, label) for category in plain))
    out = {}
    offered = None
    for name in used:
        if name not in wanted or name not in taken:
            continue
        if offered is None:
            offered = {c["name"] for c in data_columns(document, work)}
        if name not in offered or name == label:
            raise ValueError(f"ROI labels cannot be added to {name}; choose another column.")
        from plexora.plugins.scimap.server import sharing

        if work.get("path") and sharing.writers_elsewhere(document, name, work["path"]):
            raise ValueError(f"Another notebook changed {name}; choose another column.")
        stem, i = f"{name}_ROI", 2
        while any(f"{stem}{end}" in taken or f"{stem}{end}" in used for end in ("", "_name", "_id")):
            stem, i = f"{name}_ROI{i}", i + 1
        out[name] = stem
    return out


def _copy_column(obs, source, target) -> None:
    order = [c.decode() if isinstance(c, bytes) else str(c) for c in obs.attrs.get("column-order", [])]
    if target in obs:
        del obs[target]
    obs.copy(obs[source], obs, name=target)
    obs.attrs["column-order"] = order if target in order else [*order, target]


def keep_originals(path, added, left=()) -> None:
    """Before a run adds labels to the data's columns `added`: each is kept as it came, or put back as it came when an
    earlier run kept it, so labels never pile up. The columns `left` get no labels any more and are only put back."""
    import h5py

    from plexora.plugins.scimap.server import commit

    put_back(path, left)
    if not added:
        return
    with commit.committed(path, [f"obs:{n}{end}" for n in added for end in ("", BEFORE)], what="keep_originals"):
        with h5py.File(str(path), "r+") as root:
            for name in added:
                if f"{name}{BEFORE}" in root["obs"]:
                    _copy_column(root["obs"], f"{name}{BEFORE}", name)
                else:
                    _copy_column(root["obs"], name, f"{name}{BEFORE}")


def put_back(path, names) -> list:
    """The data's columns `names` as they came, without ROI labels; those with nothing kept are left alone."""
    import h5py

    from plexora.plugins.scimap.server import adapter, commit

    names = list(names or ())
    if not names:
        return []
    done = []
    with commit.committed(path, [f"obs:{n}{end}" for n in names for end in ("", BEFORE)], what="put_back"):
        with h5py.File(str(path), "r+") as root:
            for name in names:
                if f"{name}{BEFORE}" in root["obs"]:
                    _copy_column(root["obs"], f"{name}{BEFORE}", name)
                    done.append(name)
        adapter.drop_elements(path, [f"obs:{name}{BEFORE}" for name in done])
    return done


def left_behind(path, was, now) -> list:
    """After a kept version went back: the columns only the replaced run added labels to are put back too."""
    return put_back(path, sorted(set(added_to(was)) - set(added_to(now))))


def columns(p, label, plain, qc=(), ids=False, added=None) -> tuple[dict, list]:
    """`({column: [categories]}, every column made)`: `label` first, then the categories' own columns. A column of the
    data labels are added to (`added`) is not made: the ROIs' own column beside it is."""
    where = regions.column_map(p, label)
    grouped = {}
    for category in plain:
        grouped.setdefault(where.get(category, label), []).append(category)
    grouped = {name: grouped[name] for name in sorted(grouped, key=lambda n: n != label)}
    names = [f"{(added or {}).get(name, name)}{end}" for name in grouped
             for end in ("", "_name") + (("_id",) if ids else ())]
    return grouped, names + ([f"{label}_qc"] if qc else [])


def refuse_taken(names, taken) -> None:
    """A column this step did not make, or one asked for twice, is never written."""
    for name in names:
        if name in taken:
            raise ValueError(f"The working file has a column named {name} that this step did not make; "
                             "choose another name.")
        if names.count(name) > 1:
            raise ValueError(f"Two columns would be named {name}; choose another name.")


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
        # The categories saved in a column of their own, and the names a new column cannot take.
        "columns": regions.column_map(params, regions.free_label(params.get("label") or regions.DEFAULT_LABEL, work, own)),
        "taken": sorted({c["name"] for c in work.get("columns") or []} - set(own)),
        # The data's own columns, which labels can be added to when they are chosen from the list.
        "data_columns": data_columns(document, work),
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
        "step": cell_id,
        # Whether that step's labels are in the data (a run that failed or was refused left none).
        "labeled": bool(cell_id) and any(c.get("id") == cell_id and (c.get("run") or {}).get("status") == "done"
                                         for c in document.get("cells") or []),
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
    added = added_columns(p, label, plain, document, work, own)
    grouped, names_made = columns(p, label, plain, qc, ids, added)
    refuse_taken(names_made, taken)
    overlap = p.get("overlap") if p.get("overlap") in OVERLAPS else "combine"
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
        # Labels added to a column of the data name one category per cell.
        rule = "smallest" if overlap == "combine" and column in added.values() else overlap
        options = {"overlap": rule, "outsideLabel": regions.OUTSIDE, "noRegionsLabel": regions.NO_REGIONS,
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
        for column, categories in grouped.items():
            column = added.get(column, column)
            calls.append(call(project, names, column, categories, f"{column}_name"))
        if qc:
            calls.append(call(project, names, f"{label}_qc", qc, None))
    if not calls:
        raise ValueError("No image of this notebook has ROIs to use.")
    main = calls[-1]
    rows = regions.features(document, work, plain + qc, skip)
    if not rows and skip:
        raise ValueError("Every ROI is left out. Tick at least one ROI.")
    # The cells inside get their category in the data's column; every other cell keeps what it had.
    after = [{"key": "tl.labelCells", "label": column, "writes": [f"obs:{column}"],
              "kwargs": {"where": {made_in: [category]}, "value": category, "label": column, "overwrite": True}}
             for column, made_in in added.items() for category in grouped[column]]
    outputs = [f"obs:{name}" for name in [*names_made, *(f"{n}{end}" for n in added for end in ("", BEFORE))]]
    used = {"fingerprint": regions.fingerprint(rows), "features": rows,
            "digest": regions.digest(document), "categories": plain, "qc": qc, "overlap": overlap,
            # The categories' colors as drawn: the column wears them in every later step (notebooks._inherit_colors).
            "colors": {c["label"]: c["color"] for c in inv["categories"] if c["label"] in plain + qc and c.get("color")}}
    if skip:
        used["skip"] = {project: sorted(found) for project, found in skip.items()}
    shown = label
    if grouped and list(grouped) != [label]:
        used["columns"] = grouped
        # Every category in a column of its own: the step is named for the first of them.
        shown = next(iter(grouped))
        if qc:
            used["qc_column"] = f"{label}_qc"
    if set(own) - set(names_made):
        used["made"] = sorted({n for n in own if not n.endswith(BEFORE)} | set(names_made))
    if added:
        used["added"] = added
    left = [n for n in _written(document, cell_id) if f"{n}{BEFORE}" in own and n not in added] if cell_id else []
    if left:
        used["left"] = left
    return {"key": main["key"], "kwargs": main["kwargs"], "label": shown, "before": calls[:-1],
            **({"after": after} if after else {}), "inputs": {}, "writes_columns": outputs, "regions": used}


_OUTCOMES: dict = {}


def outcome(notebook_id, cell_id) -> dict | None:
    """What a done step wrote, read back from the working file: per column, the
    cells in each category and in each named ROI, and the cells in none.

    `{label, cells, images, columns: [{name, kind, groups: [{label, cells, color}],
    outside, none}], names: [{label, category, cells, column}]}`; None before a run.
    Kept per (file, mtime, run) so the step's body costs one read per run.
    """
    import numpy as np

    from plexora.plugins.scimap.server import notebooks, results, store, working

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
        with working.read_turn(path):
            values = np.asarray(results.obs_column(path, column)).astype(str)
        labels, counts = np.unique(values, return_counts=True)
        return {str(k): int(v) for k, v in zip(labels, counts)}

    total = int(work.get("n_cells") or 0)
    columns = []
    grouped = used.get("columns") or {label: list(used.get("categories") or [])}
    # Labels added to a column of the data are counted in the ROIs' own column: its values may be the data's too.
    added = used.get("added") or {}
    qc_column = used.get("qc_column") or f"{label}_qc"
    for name, kind in (*((name, "regions") for name in grouped), (qc_column, "qc")):
        if added.get(name, name) not in names:
            continue
        found = counted(added.get(name, name))
        total = total or sum(found.values())
        groups = sorted(({"label": k, "cells": v, "color": colors.get(k)} for k, v in found.items() if k not in empty),
                        key=lambda g: -g["cells"])
        outside, none = int(found.get(regions.OUTSIDE, 0)), int(found.get(regions.NO_REGIONS, 0))
        columns.append({"name": name, "kind": kind, "groups": groups,
                        **({"outside": 0, "none": 0, "kept": outside + none} if name in added else
                           {"outside": outside, "none": none})})
    per_name = []
    # A feature row: [image, id, hash, name, category].
    every = [f for f in used.get("features") or [] if len(f) > 4]
    for column, categories in grouped.items():
        column = added.get(column, column)
        rows = every if len(grouped) == 1 else [f for f in every if f[4] in categories]
        held = [str(f[3] or "") for f in rows]
        by_id = counted(f"{column}_id") if len(set(held)) < len(held) and f"{column}_id" in names else {}
        if by_id and set(by_id) - empty <= {str(f[1]) for f in rows} and len({f[1] for f in rows}) == len(rows):
            # Two images may each have a "Tumor 1": counted by id, with the image said, never summed into one.
            per_name += [{"label": str(f[3] or f[4]), "category": f[4], "cells": by_id.get(str(f[1]), 0),
                          **({"image": f[0]} if held.count(str(f[3] or "")) > 1 else {})} for f in rows]
        elif f"{column}_name" in names:
            found = counted(f"{column}_name")
            category_of = {str(f[3] or ""): f[4] for f in rows}
            per_name += [{"label": k, "category": category_of.get(k), "cells": v} for k, v in found.items()
                         if k not in empty]
    per_name.sort(key=lambda g: -g["cells"])
    images = {str(f[0]) for f in used.get("features") or [] if f}
    out = {"label": label, "cells": total, "images": len(images), "rois": len(used.get("features") or []),
           "columns": columns, "names": per_name[:50], "name_column": f"{added.get(label, label)}_name", "written": [
               c for c in (*added, *(f"{added.get(name, name)}{end}" for name in grouped for end in ("", "_name")),
                           qc_column) if c in names]}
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
