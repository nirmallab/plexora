"""Prepare data's manager: the projects a notebook analyzes, the dataset they
make, their columns, and their sample metadata -- read from and written to
Plexora's own records, never a copy.

Plexora is the one source of truth. Adding a project here adds it to the
dataset in Plexora; editing a project's columns edits the project, so the
viewer and every other notebook read the same answers. The page polls
`api.records_stamp()` and redraws when a record changed anywhere (another tab,
the viewer, the home page), and a notebook's projects are re-read from its
dataset each time it is shown.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from plexora.plugins.scimap.server import context as ctx
from plexora.plugins.scimap.server import licence, lineage, panel, samples, store, working
from plexora.plugins.scimap.server.adapter import RunError

_counts: dict = {}
_counts_lock = threading.Lock()

def cells_in(info) -> int | None:
    """How many cells a project's table holds, from the file's own metadata
    (or a line count for CSV), cached on the file's size and time."""
    src = info.get("src")
    if not src:
        return None
    try:
        stat = os.stat(src)
    except OSError:
        return None
    key = (src, stat.st_mtime_ns, stat.st_size, str(info.get("subset")))
    with _counts_lock:
        if key in _counts:
            return _counts[key]
    n = None
    try:
        kind = info.get("type")
        if kind == "csv" and not info.get("subset"):
            with open(src, "rb") as handle:
                n = sum(chunk.count(b"\n") for chunk in iter(lambda: handle.read(1 << 20), b""))
            with open(src, "rb") as handle:
                handle.seek(max(0, stat.st_size - 1))
                if handle.read(1) != b"\n":
                    n += 1
            n -= 1  # the header
        elif kind in ("parquet", "xenium") and not info.get("subset"):
            import pyarrow.parquet as pq

            n = pq.ParquetFile(src).metadata.num_rows
        elif kind == "anndata" and str(src).endswith(".h5ad") and not info.get("subset"):
            import h5py

            with h5py.File(src, "r") as root:
                # The matrix's shape, as the start page reads it: the obs index may be a group (a newer
                # writer's string array) with no shape of its own.
                matrix = root["X"]
                shape = matrix.shape if isinstance(matrix, h5py.Dataset) else matrix.attrs["shape"]
                n = int(shape[0])
        elif kind in ctx.ANNDATA and not info.get("subset"):
            # An AnnData zarr, or a SpatialData store's table group.
            import zarr

            obs = zarr.open_group(ctx.anndata_path(info), mode="r")["obs"]
            index = obs[obs.attrs.get("_index", "_index")]
            # A newer writer stores strings as a group of arrays (values, mask).
            while not hasattr(index, "shape"):
                index = next(child for _, child in index.members())
            n = int(index.shape[0])
    except Exception:  # noqa: BLE001 -- a count we cannot read is left blank
        n = None
    with _counts_lock:
        _counts[key] = n
    return n


_splits: dict = {}
_splits_lock = threading.Lock()
#: Most values a column may hold to be offered as the image column.
_MAX_IMAGES = 1000


def image_column_offer(info) -> str | None:
    """A flat table with no image column whose cell IDs repeat: the column whose values make each (value,
    cell ID) pair unique, the image column under a name nobody recognised ("Patient_core"). Fewest values
    first; None when the IDs do not repeat or no column splits them. Read over the whole file, two columns at
    a time at most, and cached on the file's size and time."""
    roles = info.get("roles") or {}
    cell = roles.get("cell_id")
    if info.get("type") not in ctx.TABULAR or roles.get("image_id") or not cell or info.get("subset"):
        return None
    src = info.get("src")
    try:
        stat = os.stat(src)
    except (OSError, TypeError):
        return None
    key = (src, stat.st_mtime_ns, stat.st_size, cell)
    with _splits_lock:
        if key in _splits:
            return _splits[key]
    found = None
    try:
        import polars as pl

        if info["type"] == "parquet":
            frame = pl.scan_parquet(src)
        else:
            from plexora.server.models.adapters.flat_table import delimited_options

            frame = pl.scan_csv(src, infer_schema_length=10000, **delimited_options(Path(src)))
        schema = frame.collect_schema()
        taken = {v for v in roles.values() if v}
        markers = set(info.get("markers") or ())
        candidates = [c for c, t in schema.items() if c not in taken and c not in markers
                      and (t in (pl.String, pl.Categorical) or t.is_integer())]
        if cell in schema and candidates:
            counts = frame.select([pl.len().alias("__n"), pl.col(cell).n_unique().alias("__ids"),
                                   *[pl.col(c).n_unique().alias(c) for c in candidates]]).collect().row(0, named=True)
            n = counts["__n"]
            if counts["__ids"] < n:
                for column in sorted((c for c in candidates if 2 <= counts[c] <= _MAX_IMAGES), key=counts.get):
                    pairs = frame.select(pl.struct([column, cell]).n_unique()).collect().item()
                    if pairs == n:
                        found = column
                        break
    except Exception:  # noqa: BLE001 -- no offer rather than a failure
        found = None
    with _splits_lock:
        _splits[key] = found
        while len(_splits) > 512:
            _splits.pop(next(iter(_splits)))
    return found


def columns_of(info) -> dict:
    """The table's columns, for the role choosers: `{columns, positions}`.
    Header only for a flat table; obs and obsm names for an AnnData."""
    src, kind = info.get("src"), info.get("type")
    out = {"columns": [], "positions": []}
    try:
        if kind == "csv":
            import csv

            with open(src, newline="", encoding="utf-8-sig") as handle:
                out["columns"] = next(csv.reader(handle), [])
        elif kind == "parquet":
            import pyarrow.parquet as pq

            out["columns"] = list(pq.ParquetFile(src).schema_arrow.names)
        elif kind == "anndata" and str(src).endswith(".h5ad"):
            import h5py

            with h5py.File(src, "r") as root:
                order = root["obs"].attrs.get("column-order", [])
                out["columns"] = [c.decode() if isinstance(c, bytes) else str(c) for c in order]
                for key in (root["obsm"].keys() if "obsm" in root else []):
                    shape = getattr(root["obsm"][key], "shape", None)
                    if shape and len(shape) == 2 and shape[1] >= 2:
                        out["positions"] += [f"{key}[:, 0]", f"{key}[:, 1]"]
                x_count = root["X"].attrs.get("shape") if "X" in root else None
                out["n_vars"] = int(x_count[1]) if x_count is not None else None
                out["raw"] = "raw" in root
    except Exception:  # noqa: BLE001 -- no columns rather than a failure
        pass
    return out


def _row(name) -> dict:
    info = ctx.table_of(name)
    if not info.get("has_table"):
        return {"project": name, "has_table": False, "ok": False,
                "status": "No cell table", "missing": ["table"]}
    roles = info["roles"]
    # A cell ID column is not needed: without one the reader numbers the cells (QuPath and HALO write none).
    # Nor are positions (owner, 2026-12-18): a table without them is prepared for expression-only steps, and
    # the spatial steps are off. Only half a pair is a problem.
    missing = working.half_position(roles)
    no_positions = working.no_positions(info)
    words = {"cell_id": "Cell ID", "x": "X", "y": "Y", "image_id": "image"}
    if missing:
        names = [words.get(m, m) for m in missing]
        status = (" and ".join(names) if len(names) <= 2 else ", ".join(names)) + " not set"
    elif no_positions:
        status = "No positions: expression only"
    else:
        have = [words[r] for r in ("cell_id", "x", "y") if roles.get(r)]
        status = ", ".join(have) + (", image set" if info.get("image") else "")
    columns = columns_of(info)
    header = columns.get("columns") or []
    confirmed = set(info.get("confirmed") or ())
    # What the table's reading guessed and no one has confirmed: shown as
    # "Suggested" until the Columns step saves it.
    suggested = [r for r in ("cell_id", "x", "y", "image_id", "celltype")
                 if roles.get(r) and f"role:{r}" not in confirmed]
    if info["type"] in ctx.TABULAR and "markers" not in confirmed:
        suggested.append("markers")
    # No image-ID column and no "One image" answer: Prepare reads the table as one image, but the viewer's
    # gating refuses a project that never said so (gating's `image_id` requirement). Checking the columns
    # records the answer.
    if info["type"] in ctx.TABULAR and not roles.get("image_id") and not info.get("single_image"):
        suggested.append("image_id")
        # Cell IDs that repeat, split by a column under a name nobody recognised: offered as the image column
        # (shown as Detected, saved when the Columns step is).
        offer = image_column_offer(info)
        if offer:
            roles = {**roles, "image_id": offer}
    return {"project": name, "has_table": True, "ok": not missing and info["supported"],
            "type": info["type"], "kind": {"csv": "CSV", "parquet": "Parquet", "anndata": "AnnData", "xenium": "Xenium run",
                                           "spatialdata": "SpatialData"}.get(info["type"], info["type"]),
            "file": info["file"], "src": info["src"], "cells": cells_in(info),
            "markers": len(info["markers"]), "marker_names": info["markers"],
            "metadata": info.get("metadata") or [], "roles": roles, "missing": missing,
            "no_positions": no_positions,
            "status": status if info["supported"] else
            (f"{info['type']} tables on a data node are not supported yet" if info.get("on_node")
             else f"{info['type']} tables are not supported yet"),
            "pixel_size": info.get("pixel_size"), "image": info.get("image"), "mask": info.get("mask"),
            "log_transformed": info.get("log_transformed"),
            "values": ctx.values_of(info), "log_default": working.log_default(info)
            if info["type"] in ctx.TABULAR else None,
            "confirmed": sorted(confirmed), "suggested": suggested,
            "single_image": bool(info.get("single_image")),
            "columns": header if info["type"] in ctx.TABULAR else [],
            # Tables with the same header are sorted once, together.
            "header_key": _header_key(header) if info["type"] in ctx.TABULAR and header else None,
            # Tables whose columns other than markers are the same, answered alike, are sorted once too: hundreds
            # of tables whose panels differ by a marker or two are one Columns step, not hundreds.
            "shape_key": _shape_key(info.get("metadata") or [], roles, info.get("single_image"))
            if info["type"] in ctx.TABULAR and header else None,
            "on_node": bool(info.get("on_node")), "supported": bool(info["supported"]),
            "subset": dict(info.get("subset") or {})}


def _save_each(names, edits, roles, pixel, table, single) -> None:
    """The Columns step's answers written to each project of a group."""
    from plexora import api

    for each in names:
        markers, metadata = edits.get("markers"), edits.get("metadata")
        if len(names) > 1 and (markers is not None or metadata is not None):
            # A group of tables whose panels differ: each keeps its own markers.
            markers, metadata = _own_lists(each, markers, metadata)
        try:
            api.update_project(each, roles=roles, markers=markers,
                               metadata=metadata, pixel_size=pixel,
                               table_src=str(Path(os.path.expanduser(table))) if table else None,
                               single_image=single or None)
        except (KeyError, ValueError) as exc:
            raise RunError("invalid_input", f"{each}: " + str(exc.args[0] if exc.args else exc)) from exc


def _shape_key(metadata, roles, single) -> str:
    import json

    return _header_key([json.dumps([sorted(map(str, metadata)), sorted((k, str(v)) for k, v in (roles or {}).items() if v),
                                    bool(single)])])


def _own_lists(name, markers, metadata) -> tuple[list, list]:
    """A group's markers and metadata as one table of it holds them: a column the group's lists name goes where
    they put it, a marker only this table has stays a marker, and nothing the table lacks is written."""
    info = ctx.table_of(name)
    header = columns_of(info).get("columns") or list(info.get("markers") or ()) + list(info.get("metadata") or ())
    to_meta, to_markers, current = set(metadata or ()), set(markers or ()), set(info.get("markers") or ())
    own = [c for c in header if c in to_markers or (c not in to_meta and c in current)]
    chosen = set(own)
    return own, [c for c in header if c not in chosen]


def _header_key(header) -> str:
    import hashlib

    return hashlib.sha1("\0".join(header).encode("utf-8")).hexdigest()[:12]


def sync(document) -> dict:
    """The notebook's context as Plexora has it now: a dataset's members are
    re-read from the dataset. Returns the (possibly updated) document."""
    context = document.get("context") or {}
    if context.get("kind") != "dataset":
        return document
    from plexora.plugins.scimap.server import pieceprojects

    if pieceprojects.making(document.get("id")):
        # Piece projects pass through this dataset while they are made: not a change of its members.
        return document
    try:
        found = ctx.dataset(context["id"])
    except ctx.ContextError:
        return document
    if found["projects"] != context.get("projects") or found["name"] != context.get("name"):
        def change(doc):
            before = list(doc["context"].get("projects") or [])
            doc["context"] = {**doc["context"], "projects": list(found["projects"]), "name": found["name"]}
            if set(before) != set(found["projects"]):
                lineage.mark_done([c for c in doc["cells"] if c["tool"] == "prepare"],
                                  "The dataset's projects changed.")
        document = store.mutate(document["id"], change)
    return document


def view(notebook_id) -> dict:
    """Everything the Prepare manager draws."""
    from plexora import api

    document = sync(store.load(notebook_id))
    context = document["context"]
    rows = [_row(name) for name in context["projects"]]
    member = set(context["projects"])
    in_dataset = {}
    for d in ctx.datasets():
        for name in d["projects"]:
            in_dataset[name] = d["name"]
    # The projects that could be added, from Plexora's records alone: no table
    # is opened, so a project on a share that is gone cannot hold the view.
    # Cell counts are shown once a project's table is read in (`rows`).
    available = []
    for name in api.list_projects():
        if name in member:
            continue
        info = ctx.table_of(name)
        available.append({"project": name, "has_table": bool(info.get("has_table")),
                          "type": info.get("type"), "dataset": in_dataset.get(name)})
    # The join's markers as Prepare will make them (panel.py): the person's renames, then the names written
    # differently matched; what could be one marker under another name is suggested, never applied.
    params = _prepare_params(document)
    tables = {r["project"]: list(r.get("marker_names") or []) for r in rows if r.get("has_table")}
    match = {str(k): str(v) for k, v in (params.get("match") or {}).items()}
    keep = list(params.get("keep_apart") or ())
    # What Prepare will join (the person's renames, the matches they confirmed, the names kept apart), and,
    # from the tables as they are, every match on offer, each marked as taken or not.
    joined = panel.plan(tables, rename={**(params.get("rename") or {}), **match}, keep_apart=keep,
                        strip=params.get("strip"), suggest=False)
    offered = panel.plan(tables, rename=params.get("rename"), strip=params.get("strip"))
    common, extra = joined["common"], joined["left_out"]
    joined["matched"] = [{**m, "kept_apart": bool(set([m["to"], *m["names"]]) & set(keep))}
                         for m in offered["matched"]]
    joined["suggest"] = [{**s, "accepted": all(match.get(n) == s["to"] for n in s["names"])}
                         for s in offered["suggest"]]
    table = samples.get(context)
    from plexora.plugins.scimap.server import notebooks

    work = notebooks.work_of(document)
    # The working file's images, while it was made from these projects; once a
    # project joins or leaves, the projects are what the next one will hold.
    made_from = {s.get("project") for s in work.get("sources") or ()}
    current = work.get("exists") and made_from == set(context["projects"])
    if current:
        images = work.get("images")
        aliases = {p: v for v, p in (work.get("image_projects") or {}).items()}
    else:
        # As Prepare will name them: after their file, for a project that is one image (working.image_names).
        aliases = samples.image_aliases(context["projects"])
        images = [aliases.get(p, p) for p in context["projects"]]
    # A sheet filled in under the projects' names shows, and is saved, under the images' own.
    table = samples.rekey(table, aliases)
    return {
        "context": context,
        "rows": rows,
        "available": available,
        "dataset": {"id": context["id"], "name": context["name"]} if context["kind"] == "dataset" else None,
        "markers": {"common": common, "left_out": extra, "matched": joined["matched"],
                    "suggest": [{**x, "tables": {n: _where(t, len(rows)) for n, t in x["tables"].items()}}
                                for x in joined["suggest"]],
                    "only_in": {n: _where(t, len(rows)) for n, t in joined["only_in"].items()},
                    "union": len(common) + len(extra),
                    "channels": working.non_marker_channels(common, _prepare_params(document).get("strip")),
                    # Whether DNA, AF and background are left out when nobody chose (working.drop_dna_default).
                    "drop_default": working.drop_dna_default(context["projects"], document.get("working"))},
        "samples": table,
        "images": images,
        "match": samples.matched(table, images),
        "results_dir": document.get("results_dir"),
        "default_results_dir": ctx.default_results_dir(context),
        "memory": document.get("memory") or "auto",
        "problems": [f"Fix {r['project']}'s columns first" for r in rows if r.get("has_table") and r["missing"]]
                    + [f"{r['project']} has no cell table" for r in rows if not r.get("has_table")]
                    + _log_problem(document, rows),
        "cells": sum(r.get("cells") or 0 for r in rows),
        "cap": _cap(),
        "stamp": api.records_stamp(),
        # Whether this Plexora can make the cell table a project lacks (Segment & Quantify).
        "segments": _segments(),
    }


def _segments() -> bool:
    """Whether Segment & Quantify is here to make a cell table from an image."""
    from flask import current_app, has_app_context

    from plexora.server import plugins

    if not has_app_context():
        return False
    return any(p.name == "segquant" and plugins.unlocked(p) for p in plugins.installed(current_app))


def _where(projects, total) -> dict:
    """The tables a name is in, as the page shows them: how many of how many, and the first few by name
    (hundreds of tables named under every left-out marker made the answer megabytes)."""
    projects = list(projects)
    return {"count": len(projects), "of": int(total), "some": projects[:3]}


#: A row's lists that tables of one dataset mostly share.
_HEADER_LISTS = ("marker_names", "columns", "metadata")


def _delta(base, target):
    """`{"drop": [...], "add": [[position, name], ...]}` that turns `base` into `target`, or None when it
    would not be smaller or would not give `target` back exactly."""
    gone = set(base) - set(target)
    kept = [b for b in base if b not in gone]
    have = set(kept)
    add = [[i, t] for i, t in enumerate(target) if t not in have]
    rebuilt = list(kept)
    for i, t in add:
        rebuilt.insert(i, t)
    if rebuilt != list(target) or len(gone) + 2 * len(add) >= len(target):
        return None
    return {"drop": sorted(gone), "add": add}


def compact(data) -> dict:
    """`view` as sent to the page: a table's long lists as the change from the first table's (`same_as`, its
    row index, and per list a `delta`, or nothing when equal); the page's API rebuilds them (scimapApi.js).
    Hundreds of tables of thousands of markers otherwise send the same names hundreds of times."""
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        return data
    rows = [dict(r) for r in data["rows"]]
    base_index = next((i for i, r in enumerate(rows) if all(isinstance(r.get(k), list) for k in _HEADER_LISTS)), None)
    if base_index is None:
        return data
    base = rows[base_index]
    for index, row in enumerate(rows):
        if index == base_index or not all(isinstance(row.get(k), list) for k in _HEADER_LISTS):
            continue
        deltas, full = {}, False
        for k in _HEADER_LISTS:
            if row[k] == base[k]:
                continue
            d = _delta(base[k], row[k])
            if d is None:
                full = True
                break
            deltas[k] = d
        if full:
            continue
        for k in _HEADER_LISTS:
            row.pop(k)
        row["same_as"] = base_index
        if deltas:
            row["delta"] = deltas
    return {**data, "rows": rows}


def _common_markers(rows) -> list:
    """The markers every table of the notebook has, in the first one's order."""
    markers = [r.get("marker_names") or [] for r in rows if r.get("has_table")]
    return [m for m in markers[0] if all(m in other for other in markers[1:])] if markers else []


def names_as_joined(document) -> tuple:
    """`(renames kept in Prepare, [{name in a table: name in the notebook}])`, one map for each table."""
    from plexora.plugins.scimap.server import panel

    params = _prepare_params(document)
    strip = str(params.get("strip") or "")
    held = {str(k): str(v) for k, v in (params.get("rename") or {}).items()}
    tables = {p: list(map(str, _row(p).get("marker_names") or ())) for p in document["context"]["projects"]}
    tables = {p: names for p, names in tables.items() if names}
    joined = panel.plan(tables, rename={**held, **(params.get("match") or {})}, keep_apart=params.get("keep_apart"),
                        strip=strip or None, suggest=False)["renames"]
    return held, [{n: (joined.get(p) or {}).get(n) or (n.replace(strip, "") if strip else n) for n in names}
                  for p, names in tables.items()]


def _panel(projects) -> list | None:
    """The full panel (`uns["all_markers"]`) the tables were made with, when
    every one is a local .h5ad that keeps one and they agree; else None."""
    from plexora.server.models import marker_names

    panels = []
    for name in projects:
        info = ctx.table_of(name)
        src = str(info.get("src") or "")
        if info.get("type") != "anndata" or not src.endswith(".h5ad") or info.get("on_node"):
            return None
        try:
            panel = marker_names.table_facts(src)["all_markers"]
        except (OSError, KeyError, ValueError):
            return None
        if not panel:
            return None
        panels.append(panel)
    return panels[0] if panels and all(p == panels[0] for p in panels) else None


def marker_rename_plan(notebook_id, body) -> dict:
    """What Preprocess's Marker names would rename, from what the scientist
    gave: `text` (a pasted list or mapping, `marker_names.parse`), `path` (a
    file: one column, two columns, or a panel file's `marker_name`) or
    `mapping` (typed one by one). Markers are the table's own names; a name
    with the removed text taken out also finds its marker."""
    from plexora.server.models import marker_names
    from plexora.server.utils import channel_file

    document = store.load(notebook_id)
    projects = document["context"]["projects"]
    markers = _common_markers([_row(name) for name in projects])
    strip = str(_prepare_params(document).get("strip") or "")
    aliases = {m.replace(strip, ""): m for m in markers} if strip else {}
    try:
        if body.get("path"):
            parsed = marker_names.from_grid(channel_file.read_grid(path=str(body["path"])))
        elif isinstance(body.get("mapping"), dict):
            parsed = {"kind": "mapping", "pairs": [[str(k), str(v)] for k, v in body["mapping"].items()]}
        else:
            parsed = marker_names.parse(body.get("text"))
    except (marker_names.RenameError, channel_file.ChannelFileError) as exc:
        raise RunError("invalid_input", str(exc)) from exc
    panel = _panel(projects) if parsed.get("kind") == "list" else None
    targets = _rename_targets(projects)
    # The markers Prepare analyses (DNA left out, a subset chosen), as the page
    # counts them: a list of that many names goes over those.
    kept = [str(m) for m in (body.get("analysed") or []) if str(m) in markers]
    plan = marker_names.plan_from_input(markers, parsed, all_markers=panel, aliases=aliases,
                                        orders=[kept] if kept and len(kept) != len(markers) else [])
    return {"kind": parsed.get("kind"), "plan": plan, "panel": len(panel) if panel else None,
            "files": [Path(p).name for p in targets["files"]], "working_only": targets["working_only"],
            "shared": targets["shared"]}


def _rename_targets(projects) -> dict:
    """Where a rename of these projects' markers goes: `files`, the local .h5ad
    tables renamed in place (so the viewer and its gates follow); `working_only`,
    the projects whose table cannot be (a CSV), renamed in the working file
    only; `shared`, other projects reading one of those files, renamed too."""
    from plexora.server.models import marker_names
    from plexora.server.models.project import Project

    files, working_only = [], []
    for name in projects:
        path, _ = marker_names.table_file(Project.find(name))
        if path is None:
            working_only.append(name)
        elif path not in files:
            files.append(path)
    shared = sorted({other for path in files for other in marker_names.projects_on(path)} - set(projects))
    return {"files": files, "working_only": working_only, "shared": shared}


def apply_marker_rename(notebook_id, mapping) -> dict:
    """Rename the notebook's markers: in each local .h5ad table itself
    (`marker_names.rename_table`, the viewer's own path, which moves the
    viewer's gates), and for a table that cannot be written (a CSV) in the
    working file only, as Prepare's `rename`. Prepare is marked out of date:
    the file it made still has the old names."""
    from plexora.server.models import marker_names

    document = store.load(notebook_id)
    projects = document["context"]["projects"]
    tables = [r.get("marker_names") or [] for r in map(_row, projects) if r.get("has_table")]
    mapping = {str(k): str(v).strip() for k, v in (mapping or {}).items()
               if str(v).strip() and str(k) != str(v).strip()}
    try:
        # Table by table: "CD3" in one and "cd3" in another are one marker, and take one name.
        everywhere = {m for names in tables for m in names}
        marker_names.check_mapping(tables[0] if tables else [], {k: v for k, v in mapping.items() if k not in everywhere})
        for names in tables:
            marker_names.check_mapping(names, {k: v for k, v in mapping.items() if k in names})
    except marker_names.RenameError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    targets = _rename_targets(projects)
    written = []
    for path in targets["files"]:
        here = set(marker_names.table_facts(path)["markers"])
        part = {k: v for k, v in mapping.items() if k in here}
        if not part:
            continue
        try:
            marker_names.rename_table(path, part)
        except marker_names.RenameError as exc:
            raise RunError("invalid_input", f"{Path(path).name}: {exc}") from exc
        written.append(Path(path).name)
    kept = None
    if targets["working_only"]:
        names = {m for name in targets["working_only"] for m in (ctx.table_of(name).get("markers") or [])}
        kept = {k: v for k, v in mapping.items() if k in names} or None

    def change(doc):
        for cell in doc["cells"]:
            if cell["tool"] != "prepare":
                continue
            params = dict(cell.get("params") or {})
            before = params.pop("rename", None)
            if kept:
                params["rename"] = kept
            cell["params"] = params
            if written or (kept or None) != (before or None):
                lineage.mark_done([cell], "The marker names were changed in the table.")

    store.mutate(notebook_id, change)
    return {"written": written, "working_only": targets["working_only"], "kept": kept,
            "shared": targets["shared"], "renamed": len(mapping)}


def _prepare_params(document) -> dict:
    prepare = next((c for c in document.get("cells") or [] if c["tool"] == "prepare"), None)
    return (prepare or {}).get("params") or {}


def _log_problem(document, rows) -> list:
    """Tables whose values look logged beside raw ones, with no log1p choice
    made for all of them (`working.plan` refuses the same case)."""
    prepare = next((c for c in document.get("cells") or [] if c["tool"] == "prepare"), None)
    if (prepare and (prepare.get("params") or {}).get("log") is not None) or len(rows) < 2:
        return []
    mixed = working.mixed_scales([r for r in rows if r.get("has_table")])
    return [mixed] if mixed else []


def _cap():
    try:
        value = licence.max_cells()
        return int(value) if value else None
    except Exception:  # noqa: BLE001 -- no cap known is no notice
        return None


def project_columns(name) -> dict:
    """The edit form under a project's row."""
    info = ctx.table_of(name)
    if not info.get("has_table"):
        return {"project": name, "has_table": False}
    return {**_row(name), **columns_of(info)}


# -- edits, written to Plexora --------------------------------------------


def _unique_name(base, taken):
    taken = {t.casefold() for t in taken}
    name, i = base, 2
    while name.casefold() in taken:
        name, i = f"{base} {i}", i + 1
    return name


def add_projects(notebook_id, names) -> dict:
    """Add projects to the notebook's data. A project notebook becomes a
    dataset notebook: a dataset is made in Plexora with both."""
    from plexora import api

    document = sync(store.load(notebook_id))
    context = document["context"]
    names = [n for n in names or [] if n not in context["projects"]]
    known = set(api.list_projects())
    unknown = [n for n in names if n not in known]
    if unknown:
        raise RunError("invalid_input", f"There is no project called {unknown[0]!r}.")
    if not names:
        return view(notebook_id)
    try:
        if context["kind"] == "dataset":
            api.update_dataset(context["id"], projects=list(context["projects"]) + names)
            made = ctx.resolve("dataset", context["id"])
        else:
            title = document.get("title") or context["name"]
            base = title if title not in ("Analysis",) and not title.startswith("Analysis ") else f"{context['name']} and more"
            taken = [d["name"] for d in api.list_datasets()]
            dataset = api.create_dataset(_unique_name(base, taken), list(context["projects"]) + names)
            made = ctx.resolve("dataset", dataset["id"])
    except ValueError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    _set_context(notebook_id, made)
    return view(notebook_id)


def remove_project(notebook_id, name) -> dict:
    from plexora import api

    document = sync(store.load(notebook_id))
    context = document["context"]
    if context["kind"] != "dataset" or name not in context["projects"]:
        raise RunError("invalid_input", "Only a dataset's projects can be removed here.")
    rest = [p for p in context["projects"] if p != name]
    if not rest:
        raise RunError("invalid_input", "A dataset keeps at least one project.")
    try:
        api.update_dataset(context["id"], projects=rest)
    except ValueError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    _set_context(notebook_id, ctx.resolve("dataset", context["id"]))
    return view(notebook_id)


def rename_dataset(notebook_id, name) -> dict:
    from plexora import api

    document = store.load(notebook_id)
    context = document["context"]
    name = str(name or "").strip()
    if context["kind"] != "dataset" or not name:
        raise RunError("invalid_input", "Give the dataset a name.")
    try:
        api.update_dataset(context["id"], name=name)
    except ValueError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    _set_context(notebook_id, ctx.resolve("dataset", context["id"]))
    return view(notebook_id)


def _set_context(notebook_id, made):
    def change(doc):
        before = list(doc["context"].get("projects") or [])
        doc["context"] = made
        if set(before) != set(made["projects"]):
            lineage.mark_done([c for c in doc["cells"] if c["tool"] == "prepare"], "The dataset's projects changed.")
    store.mutate(notebook_id, change)


def _answers(name):
    """What a project's record says Prepare reads (`columns`) and its pixel size, or None when it cannot be
    read: then an edit counts as a change of columns, as every edit did before."""
    from plexora import api

    try:
        info = api.project_info(name)
    except Exception:  # noqa: BLE001 -- unreadable: treated as changed
        return None
    roles = {k: v for k, v in (info.get("roles") or {}).items() if v}
    # `single_image` is left out: with no image-ID column Prepare reads the table as one image either way
    # (working.py), so recording "One image" changes nothing it made.
    return {"columns": (roles, list(info.get("markers") or ()), list(info.get("metadata_columns") or ()),
                        info.get("src"), info.get("table")),
            "pixel": info.get("pixel_size_effective")}


def piece_projects(document) -> set:
    """The viewer projects of this notebook's split pieces (pieceprojects.py): part of its data after the split,
    every later step names a piece by its own project."""
    held = dict(((document or {}).get("working") or {}).get("piece_projects") or {})
    try:
        from plexora.plugins.scimap.server import notebooks

        held.update((notebooks.work_of(document) or {}).get("piece_projects") or {})
    except Exception:  # noqa: BLE001 -- the file unreadable: the notebook's copy of its record
        pass
    return {str(v) for v in held.values() if v}


def edit_project(notebook_id, name, edits) -> dict:
    """Save the Columns step to the project itself -- and to every project
    named in `edits["projects"]` (tables with the same columns, sorted once)."""
    from plexora import api

    document = store.load(notebook_id)
    edits = edits or {}
    names = list(dict.fromkeys([name] + [n for n in edits.get("projects") or [] if n]))
    pieces = piece_projects(document)
    for each in names:
        if each not in document["context"]["projects"] and each not in pieces:
            raise RunError("invalid_input", f"{each} is not part of this notebook's data.")
    if any(each in pieces for each in names) and             any(edits.get(k) not in (None, "", []) for k in ("roles", "markers", "metadata", "table_src", "single_image")):
        # A piece's viewer project holds a table written from the working file: Prepare reads its image's.
        raise RunError("invalid_input", f"{next(e for e in names if e in pieces)} is a piece of a split image: "
                                        "its columns are its image's, set in Prepare data. Only its pixel size "
                                        "is its own.")
    roles = edits.get("roles")
    if roles is not None:
        roles = {k: (v or None) for k, v in roles.items()
                 if k in ("cell_id", "x", "y", "image_id", "celltype")}
    pixel = edits.get("pixel_size")
    if pixel not in (None, ""):
        try:
            pixel = float(pixel)
        except (TypeError, ValueError) as exc:
            raise RunError("invalid_input", "The pixel size is a number of µm per pixel.") from exc
        if pixel < 0:
            raise RunError("invalid_input", "The pixel size is a number of µm per pixel.")
    else:
        pixel = None
    table = edits.get("table_src")
    if table:
        if not Path(os.path.expanduser(str(table))).is_file():
            raise RunError("invalid_input", "That table file does not exist.")
    if table and len(names) > 1:
        raise RunError("invalid_input", "Replace one project's table at a time.")
    single = bool(edits.get("single_image")) and not (roles or {}).get("image_id")
    before = {each: _answers(each) for each in names}
    from plexora.server.models.project import batched_writes

    with batched_writes():
        _save_each(names, edits, roles, pixel, table, single)
    after = {each: _answers(each) for each in names}
    edited = names[0] if len(names) == 1 else f"{len(names)} projects"
    # The columns Prepare read: any change makes its file out of date. A pixel size alone does not (the file
    # holds pixels either way, its record names the size), so the working record takes the new size at once:
    # the image's ask is gone, and each done step that measured a length says "Data changed" (its `coords`
    # facet holds the pixel sizes, facets.py), with Keep as is and Run again. A spatial step's "Set pixel size"
    # and the Columns step both save through here.
    columns = any(before[e] is None or before[e]["columns"] != after[e]["columns"] for e in names
                  if e not in pieces)
    sizes = {e: after[e]["pixel"] for e in names
             if after[e] is not None and (before[e] is None or before[e]["pixel"] != after[e]["pixel"])}

    def change(doc):
        if columns:
            lineage.mark_done([c for c in doc["cells"] if c["tool"] == "prepare"], f"{edited}'s data was edited.")
        held = (doc.get("working") or {}).get("pixel_size")
        if sizes and isinstance(held, dict):
            # A piece's viewer project is recorded under its own name (pieceprojects.sizes), added if it was not.
            held.update({e: v for e, v in sizes.items() if e in held or e in pieces})
    store.mutate(notebook_id, change)
    return view(notebook_id)


# -- a new table ------------------------------------------------------------


def _table_path(path) -> str:
    path = str(path or "").strip()
    if not path:
        raise RunError("invalid_input", "Choose a cell table.")
    resolved = Path(os.path.expanduser(path))
    if not resolved.exists():
        raise RunError("invalid_input", f"There is no file at {path}.")
    suffix = resolved.suffix.lower()
    if suffix not in (".csv", ".tsv", ".txt", ".parquet", ".pq", ".h5ad") and not (
            suffix == ".zarr" and resolved.is_dir()):
        raise RunError("invalid_input", "A cell table is a CSV, TSV, Parquet or .h5ad file. "
                                        "Use More ways to import for images, masks and vendor runs.")
    return str(resolved)


def create_table_project(path, dataset=None, split_by=None) -> dict:
    """A cell table registered as a Plexora project of its own (no image):
    what dropping a table on the page does. Returns `project_info` plus
    `projects`. A table of several images is refused with what the page needs
    to offer one project per image (`table_spans_images`, `detail.images`)."""
    from plexora import api

    try:
        source = _table_path(path)
        made = api.create_table_project(source, dataset=dataset, split_by=split_by or None)
        # A CSV is copied in: remember where it came from, so its results
        # default to a folder beside the person's file.
        ctx.remember_sources(made.get("projects") or [made["name"]], source)
        return made
    except api.TableSpansImages as exc:
        raise RunError("table_spans_images", str(exc),
                       {"path": str(path), "column": exc.column, "images": exc.images}) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise RunError("invalid_input", str(exc)) from exc


def _dataset_target(wanted):
    """Where tables imported as `wanted` are filed: `{"new": name}` -- `wanted`,
    or "wanted 2", "wanted 3"... while a dataset holding projects has the name
    (core refuses a taken name: datasets.create's 409) -- or the id of an
    empty dataset by that name. An empty one is what deleting every project
    of an earlier import leaves (core keeps a dataset whose projects all
    went); it holds nothing, so the import goes back into it under its name
    instead of counting past it."""
    from plexora import api

    by_name = {str(d.get("name") or "").casefold(): d for d in api.list_datasets()}
    out, i = wanted, 2
    while out.casefold() in by_name:
        held = by_name[out.casefold()]
        if not held.get("projects"):
            return held["id"]
        out, i = f"{wanted} {i}", i + 1
    return {"new": out}


def create_tables(paths, dataset=None, split_by=None) -> dict:
    """Several cell tables (a folder the start page inspected), one project
    each, filed in ONE new dataset named `dataset` ("Name 2" when taken).
    `split_by` (`{path: column}`): a table holding several images becomes
    one project per image, by that column, in the same dataset.
    A table that cannot be registered is skipped with its reason, never
    fatal; when every one fails the refusal names each reason. Returns
    `{dataset_id, projects, skipped}`."""
    from plexora import api

    split_by = split_by if isinstance(split_by, dict) else {}
    paths = [str(p) for p in (paths or []) if str(p or "").strip()]
    # A working file Plexora made from tables also given here holds their cells again: skipped, said.
    from plexora.plugins.scimap.server.table_inspect import made_from

    given = {Path(os.path.expanduser(p.strip().strip("'\""))).name for p in paths}
    doubled = []
    for each in list(paths):
        name = Path(os.path.expanduser(each.strip().strip("'\""))).name
        made = [n for n in made_from(os.path.expanduser(each.strip().strip("'\""))) if n in given and n != name]
        if made and len(paths) - len(doubled) > 1:
            doubled.append({"name": Path(name).stem, "reason": f"made from {', '.join(made[:2])}"
                            f"{' and more' if len(made) > 2 else ''}, given too: left out so its cells are not added twice"})
            paths.remove(each)
    if not paths:
        raise RunError("invalid_input", "Choose a cell table.")
    first = Path(os.path.expanduser(paths[0].strip().strip("'\"")))
    name = str(dataset or "").strip() or first.parent.name or "Tables"
    target = _dataset_target(name)
    projects, skipped = [], list(doubled)
    # Not batched (`batched_writes`): registering a table waits for jobs that save it from their own thread.
    target = _register_each(paths, target, split_by, projects, skipped)
    if not projects:
        reasons = "; ".join(f"{s['name']}: {s['reason']}" for s in skipped)
        raise RunError("invalid_input", f"None of the tables could be added. {reasons}",
                       {"skipped": skipped})
    return {"dataset_id": target if isinstance(target, str) else None,
            "projects": projects, "skipped": skipped}


def _register_each(paths, target, split_by, projects, skipped):
    """`create_tables`' loop: each table registered as a project of the dataset `target`. Returns the
    dataset's id once the first table made it."""
    from plexora import api

    for each in paths:
        label = Path(each.strip().strip("'\"").rstrip("/")).stem or each
        try:
            made = create_table_project(each, dataset=target, split_by=split_by.get(each) or None)
            projects.extend(made.get("projects") or [made["name"]])
        except RunError as exc:
            skipped.append({"name": label, "reason": exc.message})
        except Exception as exc:  # noqa: BLE001 -- one bad table never stops the rest
            skipped.append({"name": label, "reason": str(exc) or f"{label} could not be registered."})
        if isinstance(target, dict):
            # The first project made the dataset (its name was free, so one
            # by that name now is ours); the rest join it by id.
            target = next((d["id"] for d in api.list_datasets()
                           if str(d.get("name") or "").casefold() == target["new"].casefold()), target)
    return target


def add_table(notebook_id, path, split_by=None) -> dict:
    """Register a table as a project (or one per image) and add it to the
    notebook's data: to its dataset, or with the notebook's project into a new
    dataset."""
    document = sync(store.load(notebook_id))
    context = document["context"]
    dataset = context["id"] if context["kind"] == "dataset" else None
    made = create_table_project(path, dataset=dataset, split_by=split_by)
    names = made.get("projects") or [made["name"]]
    if dataset:
        _set_context(notebook_id, ctx.resolve("dataset", dataset))
        out = view(notebook_id)
    else:
        from plexora import api

        # A split table made a dataset of its own; its projects now join the
        # notebook's, and the emptied dataset goes.
        left = next((d["id"] for d in api.list_datasets() if names[0] in d.get("projects", ())), None)
        out = add_projects(notebook_id, names)
        if left and not next((d for d in api.list_datasets() if d["id"] == left), {}).get("projects", ["kept"]):
            api.delete_dataset(left)
    return {**out, "added": made["name"], "added_all": names}


def link_image(notebook_id, project, image, mask=None, *, importer=None) -> dict:
    """Link a tissue image, and optionally a segmentation mask, to one of the
    notebook's table-only projects (D6), through the core's own re-import of a
    sample (`import_sample(paths, replace=project)`, what the import dialog
    does for an existing sample, named and replaced): the image becomes the project's reference,
    the mask its segmentation, and the table is read again from where it is.
    The column answers the person had confirmed are put back afterwards, so
    the re-read table means what it meant. Returns the notebook view, with
    `linked` the project."""
    document = sync(store.load(notebook_id))
    projects = list((document.get("context") or {}).get("projects") or [])
    project = str(project or (projects[0] if len(projects) == 1 else "")).strip()
    if project not in projects:
        raise RunError("invalid_input", "Choose one of this notebook's projects to link the image to.",
                       {"projects": projects})
    paths = []
    for what, value in (("image", image), ("mask", mask)):
        value = str(value or "").strip().strip("'\"")
        if not value:
            if what == "image":
                raise RunError("invalid_input", "Choose the image file.")
            continue
        resolved = Path(os.path.expanduser(value))
        if not resolved.exists():
            raise RunError("invalid_input", f"No such file: {value}")
        paths.append(str(resolved))
    info = ctx.table_of(project)
    before = {}
    try:
        from plexora import api

        record = api.project_info(project)
        before = {"roles": {k: v for k, v in (record.get("roles") or {}).items() if v},
                  "markers": list(record.get("markers") or ())}
    except Exception:  # noqa: BLE001 -- nothing to put back
        before = {}
    if info.get("has_table") and info.get("src"):
        paths.append(str(info["src"]))
    answers = {}
    if len(paths) > 1 and mask:
        # The mask is a mask, not a second image: said, never guessed.
        answers[f"mask-or-image:{paths[1]}"] = "mask"
    if importer is None:
        from plexora.server.models import import_sample as importer
    try:
        # Named as well as replaced: the importer files a re-import under the
        # name it is given, and would otherwise make a new project of the image.
        importer.import_sample(paths, answers=answers, name=project, replace=project)
    except Exception as exc:  # noqa: BLE001 -- the importer's refusal, in its words
        raise RunError("invalid_input", str(exc).splitlines()[0][:300] if str(exc) else
                       "The image could not be linked.") from exc
    if before.get("roles") or before.get("markers"):
        try:
            from plexora import api

            api.update_project(project, roles=before.get("roles") or None,
                               markers=before.get("markers") or None)
        except Exception:  # noqa: BLE001 -- the image is linked; the answers can be set again in Setup
            pass
    return {**view(notebook_id), "linked": project}
