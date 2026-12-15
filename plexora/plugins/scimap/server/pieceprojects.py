"""A viewer project for each piece of an image split into separate samples.

Separate samples (pieces.py) gives each piece of an image its own image value
(`<image>_s1`, `<image>_s2`). The viewer keeps one gate per marker for a
project, so a piece needs a project of its own to be gated on its own (owner,
2026-12-11: "we should be able to propagate this separation to the viewer").

Each piece project is a copy of its image's project (the same image, mask and
gates to start from) whose cell table holds only that piece's cells, written
from the working file: its cell ids, positions and raw intensities, the values
the viewer showed for them. The viewer draws only the cells in a project's
table (Settings > General), so the other pieces' cells are not on it.

They are filed in a dataset of their own, `<notebook's dataset> · separate
samples`, never in the notebook's: a change to that dataset's members asks for
Prepare again, which would read the pieces as tables of their own. A copy lands
in its original's dataset first and is moved after, so while `make` runs the
notebook does not re-read its dataset (`making`, read by data.sync): seen in that
window, the copies marked Prepare out of date (owner, 2026-12-11). The notebook
keeps `{piece: project}` as `piece_projects` in its working record, and
images.build maps a piece to its project from there.

Undoing the split (pieces of one sample again) deletes the projects made here,
and only those.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from pathlib import Path

log = logging.getLogger(__name__)

#: The notebooks whose piece projects are being made now: `{notebook id: count}`.
_MAKING: dict = {}
_MAKING_LOCK = threading.Lock()


def making(notebook_id) -> bool:
    """Whether piece projects are being made for this notebook now (its dataset's members are passing)."""
    with _MAKING_LOCK:
        return bool(_MAKING.get(notebook_id))

#: The dataset the piece projects are filed in: `<the notebook's dataset><DATASET_SUFFIX>`.
DATASET_SUFFIX = " · separate samples"


def parents_of(document, work, parents) -> dict:
    """`{parent image value: its project}`, as images.build maps the image before it was split."""
    from plexora.plugins.scimap.server import images

    plain = {**(work or {}), "images": sorted(set(parents)), "image_pieces": {}, "piece_projects": {}}
    return {e["value"]: e["project"] for e in images.build(document, plain)["entries"] if e["project"]}


def write_table(path, piece, image_column, cell_column, x_column, y_column, markers, out) -> tuple:
    """The piece's cells as a CSV at `out`: cell id, X, Y, the image value and each marker's raw intensity,
    the values its image's project holds: Prepare keeps them as the `raw` layer (`adata.raw` in an older
    file; X only where the file has neither). `(cells, markers written)`: the markers are those of `markers`
    the file has, so the project declares no marker its table lacks (Prepare leaves DNA and AF out)."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    adata = ad.read_h5ad(path)
    rows = np.flatnonzero(adata.obs[image_column].astype(str).to_numpy() == str(piece))
    if not rows.size:
        return 0, []
    names = [str(n) for n in adata.var_names]
    if "raw" in adata.layers:
        values = adata.layers["raw"]
    elif adata.raw is not None:
        names = [str(n) for n in adata.raw.var_names]
        values = adata.raw.X
    else:
        values = adata.X
    keep = [m for m in markers if m in names] or names
    cols = [names.index(m) for m in keep]
    matrix = values[rows][:, cols]
    matrix = matrix.toarray() if hasattr(matrix, "toarray") else np.asarray(matrix)
    obs = adata.obs.iloc[rows]
    lead = {}
    for column in (cell_column, x_column, y_column):
        if column and column in obs.columns:
            lead[column] = obs[column].to_numpy()
    ids = lead.get(cell_column)
    if ids is not None and ids.dtype.kind == "f" and np.isfinite(ids).all() and np.all(ids == np.round(ids)):
        # Cell ids as the image's table writes them (55948, never 55948.0): the viewer matches them as text.
        lead[cell_column] = ids.astype(np.int64)
    lead[image_column] = [str(piece)] * rows.size
    frame = pd.concat([pd.DataFrame(lead), pd.DataFrame(matrix, columns=keep)], axis=1)
    frame.to_csv(out, index=False)
    return int(rows.size), keep


def _dataset_for(document, projects) -> None:
    """File `projects` in the notebook's pieces dataset (made when there is none)."""
    from plexora import api

    base = (document.get("context") or {}).get("name") or (document.get("title") or "Notebook")
    name = f"{base}{DATASET_SUFFIX}"
    held = next((d for d in api.list_datasets() if d.get("name") == name), None)
    if held is None:
        api.create_dataset(name, projects=list(projects))
    else:
        members = list(dict.fromkeys(list(held.get("projects") or []) + list(projects)))
        api.update_dataset(held["id"], projects=members)


def make(document, work, renamed, *, say=None) -> dict:
    """`{piece: project}` for every piece in `renamed` (`{piece: parent value}`): its project, made now when it
    has none yet. A piece whose image has no project, or whose project cannot be copied, is left out (said in
    the log): its cells then sit on its image's project, as before."""
    from plexora import api

    say = say or (lambda *_a, **_k: None)
    known = dict((work or {}).get("piece_projects") or {})
    have = set(api.list_projects())
    out = {p: known[p] for p in renamed if known.get(p) in have}
    todo = [p for p in renamed if p not in out]
    if not todo:
        return out
    parents = parents_of(document, work, {renamed[p] for p in todo})
    key = (document or {}).get("id")
    with _MAKING_LOCK:
        _MAKING[key] = _MAKING.get(key, 0) + 1
    try:
        return _make(document, work, renamed, todo, out, have, parents, say)
    finally:
        with _MAKING_LOCK:
            _MAKING[key] -= 1
            if not _MAKING[key]:
                del _MAKING[key]


def _make(document, work, renamed, todo, out, have, parents, say) -> dict:
    from plexora import api, paths
    from plexora.server.models import bundles

    image_column = work.get("image_column") or "imageid"
    cell_column = work.get("cell_column")
    x_column, y_column = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"
    made = []
    for piece in todo:
        project = parents.get(renamed[piece])
        if not project or project not in have:
            continue
        say(f"Making a viewer project for {piece}")
        try:
            info = api.project_info(project)
            copied = bundles.copy_project(project, as_name=piece)
            # `target`: the copy's name (`name` is the project it was copied from).
            name = next((p.get("target") for p in copied.get("projects") or [] if p.get("target")), None)
            if not name or name == project or name in have:
                # Never the image's own project, or another one already there: its table is not rewritten.
                log.warning("the copy of %s for %s came back as %r; not used", project, piece, name)
                continue
            target = paths.project_dir(name)
            target.mkdir(parents=True, exist_ok=True)
            table = target / f"{piece}.csv"
            with tempfile.TemporaryDirectory(prefix="plexora-piece-") as tmp:
                part = Path(tmp) / table.name
                _n, written = write_table(work["path"], piece, image_column, cell_column, x_column, y_column,
                                          list(info.get("markers") or []), part)
                part.replace(table)
            roles = {k: v for k, v in (info.get("roles") or {}).items() if k in ("cell_id", "x", "y") and v}
            api.update_project(name, table_src=str(table), roles=roles or None,
                               markers=written, metadata=[image_column], single_image=True)
            try:
                match_scale(name, project)
            except Exception:  # noqa: BLE001 -- the piece stands; the viewer asks how to read its values
                log.warning("the scale of %s was not matched to %s", name, project, exc_info=True)
            out[piece] = name
            made.append(name)
        except Exception:  # noqa: BLE001 -- the split stands; the piece stays on its image's project
            log.warning("no viewer project made for %s", piece, exc_info=True)
    if made:
        try:
            _dataset_for(document, made)
        except Exception:  # noqa: BLE001 -- the projects stand outside a dataset
            log.warning("the piece projects were not filed in a dataset", exc_info=True)
    return out


def _kind(project) -> str:
    """`raw`, `logged`, `scaled` or `unclear`: what the matrix `project` reads holds as stored, from a sample."""
    from plexora.api import features
    from plexora.api.records import values_kind

    try:
        return values_kind(features.sample(project, project.feature_source, 2000))
    except Exception:  # noqa: BLE001 -- unreadable: nothing is assumed
        return "unclear"


def match_scale(name, parent, *, copied=True) -> bool | None:
    """Put piece project `name` on its image's scale: the numbers its image's project shows, so a gate or a
    threshold said on one means the same on the other. A piece's table holds the working file's raw
    intensities (`write_table`) while its image may show them logged (a `log` layer, or log1p on read): read
    as they stood, a piece showed 2441 where its image showed 7.8 (2026-12-15). The piece reads its values
    with log1p when its image shows logged values and its own are raw, and as they are otherwise; the choice
    is confirmed when the image's was (a person chose it), else the viewer asks it.

    `copied`: the piece's gates are its image's, copied with it and so already on the scale it is put on --
    the plugins are not told (gating would convert them a second time). False for a piece whose gates were
    set on it as it read before (`repair`): told, so they move with the change. Returns the piece's log1p
    switch, or None when either matrix cannot be told (nothing changed: the viewer asks)."""
    from plexora.api import features
    from plexora.server.models.project import Project

    mine, theirs = Project.find(name), Project.find(parent)
    if mine is None or theirs is None or not mine.has_table or not theirs.has_table:
        return None
    own = _kind(mine)
    if own not in ("raw", "logged"):
        return None
    shown = "logged" if theirs.log_transformed else _kind(theirs)
    if shown not in ("raw", "logged"):
        return None
    log = shown == "logged" and own == "raw"
    confirm = "features" in set(theirs.confirmed)
    if not copied:
        features.apply(name, features_log=log, confirm=confirm)
        return log

    def _set(record):
        record = record.with_log_transform(log)
        return record.with_confirmed(("features",)) if confirm else record

    Project.mutate(name, _set)
    features.reload_if_loaded(name)
    return log


def repair(pieces) -> dict:
    """`{piece project: log1p switch}` for piece projects made before `match_scale` (`{piece project: its
    image's project}`) whose matrix nobody confirmed: put on their image's scale, their gates moved with it."""
    from plexora.server.models.project import Project

    out = {}
    for name, parent in (pieces or {}).items():
        mine = Project.find(name)
        if mine is None or "features" in set(mine.confirmed):
            continue
        out[name] = match_scale(name, parent, copied=False)
    return out


def sizes(projects) -> dict:
    """`{project: µm per pixel}` as each piece project's record has it (a copy of its image's), for the working
    record: once split, a piece's pixel size is its own project's, read and set there."""
    from plexora import api

    out = {}
    for name in dict.fromkeys(projects or ()):
        try:
            out[name] = api.project_info(name).get("pixel_size_effective")
        except Exception:  # noqa: BLE001 -- unreadable: no size, asked for like any other
            out[name] = None
    return out


def forget(document, projects) -> list:
    """Delete a deleted notebook's piece projects (`remove`), and its pieces' dataset once it holds none
    (owner, 2026-12-11: deleting a notebook left `_s1`, `_s1_2`, ... behind). Returns those deleted."""
    from plexora import api

    gone = remove(projects)
    base = (document.get("context") or {}).get("name") or (document.get("title") or "Notebook")
    name = f"{base}{DATASET_SUFFIX}"
    try:
        held = next((d for d in api.list_datasets() if d.get("name") == name), None)
        if held is not None and not (held.get("projects") or []):
            api.delete_dataset(held["id"])
    except Exception:  # noqa: BLE001 -- an empty dataset left is said nowhere, harmless
        log.warning("the pieces' dataset %s was not deleted", name, exc_info=True)
    return gone


def remove(projects) -> list:
    """Delete the piece projects in `projects` (the ones this module made). Returns those deleted."""
    from plexora import api

    have = set(api.list_projects())
    gone = []
    for name in projects:
        if name not in have:
            continue
        try:
            api.delete_project(name)
            gone.append(name)
        except Exception:  # noqa: BLE001 -- a project that cannot go is left, and said
            log.warning("the piece project %s was not deleted", name, exc_info=True)
    return gone
