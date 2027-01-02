"""Tissue pieces before the first Prepare: found in the background as soon as the columns are settled.

Prepare data's setup asks what the pieces of tissue are (pieces.py) on a step of its own, before Review, so the
person answers before the data is made (owner, 2026-12-11: "detect pieces before the first prepare ... running
in the background ... if it is not complete yet then show the progress bar").

The look reads three columns of each file (its image, X and Y; never the markers), once however many projects
share the file, names every image as Prepare will (`working.image_names`, `_set_images`), and runs SCIMAP Pro's
own `sp.detectSections` in memory, a batch of images at a time so the page can show how far it is, with Prepare's
two settings (the pieces; every connected part). Nothing is written into any file: the result is kept in the notebook's folder, keyed by a
signature of what it read, so a change to the columns or the tables looks again.

The answers are the notebook's draft (`pieces.DRAFT`), the same the setup keeps after Prepare. The first
Prepare finds the pieces again in the file it made -- the same cells, the same positions and image names, so
the same pieces -- and writes the draft into it (`working._pieces`).

Runs on the runner thread, invisible to the notebook (no notebook id): the notebook is not "running" while it
looks, and a Prepare pressed meanwhile simply queues after it.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

import numpy as np

from plexora.plugins.scimap.server.adapter import RunError

#: Per notebook: `{sig, status: queued|running|done|failed|skipped, done, total, stage, error, job}`.
_STATE: dict = {}
_LOCK = threading.Lock()
#: Cells looked at in one go: whole images, until they hold this many.
BATCH = 1_000_000

SKIP_TYPES = "Tissue pieces are found when the data is prepared: this kind of table is read only then."


def _paths(notebook_id):
    from plexora.plugins.scimap.server import store

    folder = store.notebook_dir(notebook_id)
    return folder / "pieces_early.json", folder / "pieces_early.npz"


def _mtime(path) -> float | None:
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def readable(info) -> bool:
    """Whether a table's image, X and Y can be read before Prepare: a CSV or Parquet table, or an .h5ad whose
    positions are obs columns. A Xenium run, a SpatialData store or a table on a data node waits for Prepare."""
    from plexora.plugins.scimap.server import context as ctx

    if not info.get("has_table") or info.get("on_node") and not info.get("fetched"):
        return False
    roles = info.get("roles") or {}
    if info.get("type") in ctx.TABULAR:
        return bool(roles.get("x") and roles.get("y"))
    return info.get("type") == "anndata" and str(info.get("src", "")).lower().endswith(".h5ad")


def _infos(document):
    """The notebook's tables as Prepare reads them, each with the image name it will be given."""
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    infos = [ctx.table_of(name) for name in document["context"]["projects"]]
    tables = [i for i in infos if i.get("has_table")]
    named = working.image_names(tables)
    return [{**i, "image_name": named[i["project"]]} if i["project"] in named else i for i in tables]


def signature(infos) -> str:
    """What the look depends on: each table's file and its version, the columns chosen, the image names."""
    parts = []
    for i in infos:
        roles = i.get("roles") or {}
        parts.append([i["project"], i.get("type"), str(i.get("src")), _mtime(i.get("src")), roles.get("x"),
                      roles.get("y"), roles.get("image_id"), i.get("subset") or {}, bool(i.get("single_image")),
                      i.get("image_name")])
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _columns(info) -> list:
    """The columns of a table's file the look reads."""
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    roles, subset = info.get("roles") or {}, info.get("subset") or {}
    own_image = roles.get("image_id") and not subset.get("column")
    if info.get("type") in ctx.TABULAR:
        wanted = [roles["x"], roles["y"], roles.get("image_id") if own_image else None]
    else:
        wanted = [roles.get("x") or working.X_COLUMN, roles.get("y") or working.Y_COLUMN,
                  roles.get("image_id") if own_image else working.IMAGE_COLUMN]
    return [c for c in dict.fromkeys([*wanted, subset.get("column")]) if c]


def _file(info) -> str:
    from plexora.plugins.scimap.server import context as ctx

    return str(info["src"] if info.get("type") in ctx.TABULAR else ctx.anndata_path(info))


def _tables(infos):
    """Each of `infos` with the columns read from its file: a file split into a project per image is read once,
    not once per image, and let go when its last project is done."""
    left, wanted = {}, {}
    for info in infos:
        path = _file(info)
        left[path] = left.get(path, 0) + 1
        wanted.setdefault(path, {}).update(dict.fromkeys(_columns(info)))
    held = {}
    for info in infos:
        path = _file(info)
        if path not in held:
            held[path] = _open(info, path, list(wanted[path]))
        yield info, held[path]
        left[path] -= 1
        if not left[path]:
            del held[path]


def _open(info, path, columns):
    """`columns` of one file: a polars frame of a CSV or Parquet table, a pandas one of an .h5ad's obs."""
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    if info.get("type") not in ctx.TABULAR:
        return working.obs_columns(path, columns)
    import polars as pl

    if info["type"] == "parquet":
        return pl.read_parquet(path, columns=columns)
    from plexora.server.models.adapters.flat_table import delimited_options

    return pl.read_csv(path, columns=columns, **delimited_options(Path(path)))


def _read(info, frame):
    """`(image, x, y)` of one table's cells in its file's `frame`: the image as Prepare names it, one name when
    the table is one image, else a name per cell."""
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    roles = info.get("roles") or {}
    subset = info.get("subset") or {}
    own_image = roles.get("image_id") and not subset.get("column")
    name = str(info.get("image_name") or info["project"])
    if info.get("type") in ctx.TABULAR:
        import polars as pl

        if subset.get("column") and subset.get("value") is not None:
            frame = frame.filter(pl.col(subset["column"]).cast(pl.Utf8) == str(subset["value"]))
        xs = frame[roles["x"]].cast(pl.Float64, strict=False).to_numpy()
        ys = frame[roles["y"]].cast(pl.Float64, strict=False).to_numpy()
        return (frame[roles["image_id"]].cast(pl.Utf8).fill_null("None").to_numpy() if own_image else name), xs, ys
    # An .h5ad: its obs columns, the chosen positions or the ones Prepare falls back on.
    x = roles.get("x") or working.X_COLUMN
    y = roles.get("y") or working.Y_COLUMN
    obs = frame
    if x not in obs.columns or y not in obs.columns:
        raise LookupError("Prepare data finds the cell positions of " + info["project"] + "; it looks for the pieces then.")
    if subset.get("column") in obs.columns and subset.get("value") is not None:
        obs = obs[obs[subset["column"]].astype(str) == str(subset["value"])]
    if not own_image and working.IMAGE_COLUMN in obs.columns:
        # The file names its own images, and may be read in place under those names: Prepare looks.
        # Unless both readings agree -- one image, named what Prepare names it -- as a Segment &
        # Quantify table's `imageid` is: its file's one image, under the project's name.
        named = obs[working.IMAGE_COLUMN].astype(str).unique()
        if not (len(named) == 1 and named[0] == name):
            raise LookupError("Tissue pieces are found when the data is prepared: " + info["project"]
                              + " names its own images.")
    image = obs[roles["image_id"]].astype(str).to_numpy() if own_image and roles["image_id"] in obs.columns else name
    return image, obs[x].to_numpy(dtype=float), obs[y].to_numpy(dtype=float)


def _batches(cells) -> list:
    """Images (`cells`: how many each holds) in runs of at most BATCH cells, never cutting one: `[(first, last + 1)]`."""
    out, start, held = [], 0, 0
    for k, n in enumerate(cells):
        if held and held + n > BATCH:
            out.append((start, k))
            start, held = k, 0
        held += n
    return [*out, (start, len(cells))] if len(cells) else out


def _look(notebook_id, infos, sig, job):
    """The runner's work: read the positions, then find the pieces one image at a time."""
    import anndata as ad
    import pandas as pd

    from plexora.plugins.scimap.server import pieces
    from plexora.plugins.scimap.server.adapter import scimappro

    def mark(**fields):
        with _LOCK:
            state = _STATE.get(notebook_id)
            if state and state.get("sig") == sig:
                state.update(fields)

    mark(status="running", stage="Reading the cell positions")
    codes, xs, ys, known = [], [], [], {}
    try:
        for info, frame in _tables(infos):
            image, x, y = _read(info, frame)
            if isinstance(image, str):
                codes.append(np.full(len(x), known.setdefault(image, len(known)), dtype=np.int32))
            else:
                own, names = pd.factorize(image)
                codes.append(np.asarray([known.setdefault(str(n), len(known)) for n in names], dtype=np.int32)[own])
            xs.append(np.asarray(x, dtype=float))
            ys.append(np.asarray(y, dtype=float))
    except LookupError as exc:
        mark(status="skipped", reason=str(exc), stage="")
        return {"skipped": str(exc)}
    from plexora.plugins.scimap.server.results import natural

    code = np.concatenate(codes) if codes else np.asarray([], dtype=np.int32)
    x = np.concatenate(xs) if xs else np.asarray([], dtype=float)
    y = np.concatenate(ys) if ys else np.asarray([], dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    code, x, y = code[ok], x[ok], y[ok]
    # The images with a placed cell, in the order they are shown; the cells put image by image.
    there = np.bincount(code, minlength=len(known))
    names = natural([n for n, k in known.items() if there[k]])
    rank = np.zeros(len(known), dtype=np.int32)
    rank[[known[n] for n in names]] = np.arange(len(names))
    code = rank[code]
    order = np.argsort(code, kind="stable")
    ends = np.append(0, np.cumsum(np.bincount(code, minlength=len(names))))
    mark(total=len(names), done=0, stage="Looking for separate pieces of tissue")
    sm = scimappro()
    piece_col, part_col = pieces.columns(pieces.FOUND)
    uniq_pieces, piece_codes = [], np.zeros(len(code), dtype=np.int32)
    part_n = np.zeros(len(code), dtype=np.int64)
    piece_tables, part_tables = [], []
    for first, last in _batches(np.diff(ends)):
        mine = order[ends[first]:ends[last]]
        obs = pd.DataFrame({"imageid": pd.Categorical.from_codes(code[mine] - first, categories=names[first:last]),
                            "X_centroid": x[mine], "Y_centroid": y[mine]}, index=np.arange(len(mine)).astype(str))
        adata = ad.AnnData(obs=obs)
        common = {"imageId": "imageid", "xCoordinate": "X_centroid", "yCoordinate": "Y_centroid",
                  "verbose": False, "progress": False}
        # Prepare's two looks (pieces.detect): the pieces, and every connected part.
        adata = sm.sp.detectSections(adata, label=piece_col, **common) or adata
        adata = sm.sp.detectSections(adata, label=part_col, minCells=1, minFraction=0.0, **common) or adata
        held = adata.obs[piece_col].astype("category").cat
        piece_codes[mine] = held.codes.to_numpy() + len(uniq_pieces)
        uniq_pieces.extend(map(str, held.categories))
        parts = pd.DataFrame(adata.uns[part_col])
        part = adata.obs[part_col].astype("category").cat
        sizes = dict(zip(parts["section"].astype(str), parts["nCells"].astype(np.int64)))
        part_n[mine] = np.asarray([sizes.get(str(c), 0) for c in part.categories], dtype=np.int64)[part.codes.to_numpy()]
        piece_tables.append(pd.DataFrame(adata.uns[piece_col]))
        part_tables.append(parts)
        mark(done=last)
    found = _found(piece_tables, part_tables)
    # The map's arrays, as pieces.arrays keeps them for the working file.
    json_path, npz_path = _paths(notebook_id)
    np.savez(npz_path, stamp=np.asarray(sig), images=np.asarray(names, dtype=str), image=code,
             pieces=np.asarray(uniq_pieces, dtype=str), piece=piece_codes, part_n=part_n,
             x=x.astype(np.float32), y=y.astype(np.float32))
    json_path.write_text(json.dumps({"sig": sig, "found": found, "at": time.time()}), encoding="utf-8")
    mark(status="done", stage="")
    return {"images": len(names)}


def _found(piece_tables, part_tables) -> dict:
    """`pieces.found`'s shape, from the section tables of each image."""
    from plexora.plugins.scimap.server import pieces
    from plexora.plugins.scimap.server.results import natural

    by_image = {}
    for table in piece_tables:
        for _, row in table.iterrows():
            image = str(row["image"])
            by_image.setdefault(image, {"image": image, "pieces": [], "parts": []})
            by_image[image]["pieces"].append({"name": str(row["section"]), "n": int(row["nCells"])})
    for table in part_tables:
        for image, rows in table.groupby(table["image"].astype(str), sort=False):
            if image in by_image:
                by_image[image]["parts"] = sorted(int(v) for v in rows["nCells"])[:pieces.MAX_PARTS]
    images = [by_image[i] for i in natural(list(by_image))]
    return {"images": images, "multi": [i["image"] for i in images if len(i["pieces"]) > 1]}


def _cached(notebook_id, sig) -> dict | None:
    json_path, _ = _paths(notebook_id)
    try:
        saved = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return saved["found"] if saved.get("sig") == sig else None


def state(document, found, sig) -> dict:
    """The panel's `P` (pieces.prepared's shape) before Prepare: the draft answers, nothing applied."""
    from plexora.plugins.scimap.server import palette, pieces

    multi = found.get("multi") or []
    said = ((document or {}).get(pieces.DRAFT) or {}).get("answers") or {}
    answers = pieces.with_default(pieces.clean_answers(said, multi), multi)
    return {"images": found.get("images") or [], "multi": multi, "answers": answers,
            "missing": [i for i in multi if i not in answers], "applied": {}, "pending": False,
            "answers_pending": False, "projects_missing": [], "refused": None,
            "rename_refused": pieces.rename_refusal(document), "colors": palette.pool()[:24],
            "under": pieces.UNDER, "early": True, "stamp": sig}


def status(notebook_id, *, start=True) -> dict:
    """Where the look stands: `{status, done, total, stage, pieces?}`, starting it when it has not run for the
    columns as they are. `waiting`: a table's positions are not chosen yet; `skipped`: nothing can be read
    before Prepare (it looks then); `prepared`: the data is made, and Prepare's own look is the answer."""
    from plexora.plugins.scimap.server import notebooks, runner, store

    document = store.load(notebook_id)
    if notebooks.work_of(document).get("exists"):
        return {"status": "prepared"}
    infos = _infos(document)
    if not infos:
        return {"status": "waiting"}
    from plexora.plugins.scimap.server import context as ctx

    if any(i.get("type") in ctx.TABULAR and not ((i.get("roles") or {}).get("x") and (i.get("roles") or {}).get("y"))
           for i in infos):
        return {"status": "waiting"}
    if not all(readable(i) for i in infos):
        return {"status": "skipped", "reason": SKIP_TYPES}
    from plexora.plugins.scimap.server import install

    if not install.has_function("sp.detectSections"):
        return {"status": "skipped", "reason": "The installed SCIMAP Pro cannot find tissue pieces yet."}
    sig = signature(infos)
    found = _cached(notebook_id, sig)
    if found is not None:
        return {"status": "done", "pieces": state(document, found, sig)}
    with _LOCK:
        now = _STATE.get(notebook_id)
        if now and now.get("sig") == sig and now.get("status") in ("queued", "running", "failed", "skipped"):
            out = {k: now.get(k) for k in ("status", "done", "total", "stage", "error", "reason")}
            return out
        if not start:
            return {"status": "idle"}
        _STATE[notebook_id] = {"sig": sig, "status": "queued", "done": 0, "total": 0,
                               "stage": "Waiting for the step that is running"}

    def work(job):
        try:
            return _look(notebook_id, infos, sig, job)
        except Exception as exc:  # noqa: BLE001 -- said on the step; Prepare looks again anyway
            with _LOCK:
                if (_STATE.get(notebook_id) or {}).get("sig") == sig:
                    _STATE[notebook_id].update(status="failed", error=str(exc) or type(exc).__name__)
            raise

    job = runner.submit(runner.Job("pieces_early", work, label="Looking for separate pieces of tissue"))
    with _LOCK:
        if (_STATE.get(notebook_id) or {}).get("sig") == sig:
            _STATE[notebook_id]["job"] = job.id
    return {"status": "queued", "done": 0, "total": 0, "stage": "Waiting for the step that is running"}


def found_of(notebook_id, document=None) -> tuple[dict, str] | tuple[None, None]:
    """`(found, sig)` of the finished look for the columns as they are, or `(None, None)`."""
    from plexora.plugins.scimap.server import store

    document = document or store.load(notebook_id)
    infos = _infos(document)
    if not infos:
        return None, None
    sig = signature(infos)
    found = _cached(notebook_id, sig)
    return (found, sig) if found is not None else (None, None)


def arrays(notebook_id) -> dict:
    """The map's per-cell arrays of the finished look (pieces.arrays' shape)."""
    found, sig = found_of(notebook_id)
    if found is None:
        raise RunError("precondition_missing", "The tissue pieces are still being looked for.")
    _, npz_path = _paths(notebook_id)
    with np.load(npz_path, allow_pickle=False) as hit:
        if str(hit["stamp"]) != sig:
            raise RunError("precondition_missing", "The tissue pieces are still being looked for.")
        return {k: hit[k] for k in hit.files}
