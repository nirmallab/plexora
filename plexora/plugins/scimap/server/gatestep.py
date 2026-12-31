"""The Gate cells step: gating on the data, over the viewer's own gates.

Plexora's gate store (the gating plugin) is the one record of a gate. This
module answers the step's reads; nothing here converts or counts:

* `setup`: the markers, the layers to gate on, the images and the project
  each one is in the viewer, and the viewer's gates *on the step's values*
  (a layer, logged or not), with who set each (`by`). The conversion is SCIMAP Pro's own:
  `hl.syncFromViewer(layer=, log=)` on a copy of the working file held in
  memory, so the file is not written by looking. Whether gates set on those
  values can go back to the viewer is SCIMAP Pro's answer too.
* `draw`: the two-marker plot, SCIMAP Pro's `pl.densityPlot2D` (the page puts
  the gate lines on it), and its `pl.distPlot` of one marker.
* `gmm`: SCIMAP Pro's `tl.gmmGate` of the markers Auto gate asks for.
* `plan`: the run, which is the save: `hl.syncToViewer` writes the unsaved
  gates through the viewer's store, `hl.syncFromViewer` brings `uns["gates"]`
  in line, `tl.gateSummary` counts the positive cells.
"""

from __future__ import annotations

import os
import threading

#: The working file in memory, for `setup` (one at a time, by its stamp).
_COPY: dict = {}
_COPY_LOCK = threading.Lock()


def _copy(path, layer=None, image_column="imageid"):
    """The working file in memory, trimmed to what the step reads: the image
    column, var, uns, and the matrices `layer` needs (`layer` itself, and raw,
    which SCIMAP Pro compares it with to convert gates). Reused while the file
    and the matrices asked for are unchanged; obsm, obsp and other layers stay
    on disk."""
    from plexora.plugins.scimap.server.adapter import scimappro

    layer = "X" if layer in (None, "", "X") else str(layer)
    key = (str(path), os.stat(path).st_mtime_ns, layer, str(image_column))
    with _COPY_LOCK:
        if _COPY.get("key") == key:
            return _COPY["adata"]
        _COPY.clear()          # free the last copy before the next is read
        adata = _slim(path, layer, image_column)
        if adata is None:      # a file the trimmed read cannot take: SCIMAP Pro's own load
            adata = scimappro().io.init(str(path), streamData=False, verbose=False)
        _COPY.update(key=key, adata=adata)
        return adata


def _slim(path, layer, image_column):
    """An AnnData of `path` holding only what gating `layer` reads, or None when
    the file is not an `.h5ad` laid out the usual way (raw as `.raw`, say)."""
    import anndata as ad
    import h5py
    import pandas as pd
    import scipy.sparse as sp
    from anndata.io import read_elem

    if not str(path).endswith(".h5ad"):
        return None
    try:
        with h5py.File(path, "r") as f:
            stored = set(f["layers"].keys()) if "layers" in f else set()
            if "raw" not in stored and "raw" in f:
                return None    # raw as `.raw`, with genes of its own
            wanted = {name for name in (layer, "raw") if name != "X" and name in stored}
            if layer != "X" and layer not in wanted:
                return None
            group = f["obs"]
            index = read_elem(group[group.attrs["_index"]])
            columns = {image_column: read_elem(group[image_column])} if image_column in group else {}
            obs = pd.DataFrame(columns, index=pd.Index(index).astype(str))
            var = read_elem(f["var"])
            uns = read_elem(f["uns"]) if "uns" in f else {}
            layers = {name: read_elem(f["layers"][name]) for name in sorted(wanted)}
            X = read_elem(f["X"]) if layer == "X" and "X" in f else None
    except (OSError, KeyError, TypeError, ValueError):
        return None
    if X is None:
        # The step never reads X here: an empty matrix of its shape costs nothing.
        X = sp.csr_matrix((obs.shape[0], var.shape[0]), dtype="float32")
    adata = ad.AnnData(X=X, obs=obs, var=var, uns=uns, layers=layers)
    try:  # so SCIMAP Pro's viewer sync finds the file the viewer was given
        from scimappro._output import rememberPath

        rememberPath(adata, path)
    except ImportError:
        return None
    return adata


def scale_label(layer, log) -> str:
    name = "raw" if layer == "raw" else ("X" if layer in (None, "", "X") else str(layer))
    return f"log({name} + 1)" if log else name


def defaults(work) -> tuple[str, bool]:
    """Raw intensities, logged, when the file keeps them (what the viewer
    reads); else X as it is."""
    return candidates(work)[0]


def candidates(work) -> list[tuple[str, bool]]:
    """`[(layer, log)]` the step can open on, best first: raw logged, then X
    (logged unless it already is). Both are values gates can be saved from."""
    layers = work.get("layers") or ["X"]
    out = [("raw", True)] if "raw" in layers else []
    return out + [("X", not bool(work.get("x_logged")))]


#: hl.syncFromViewer's words when the viewer simply holds no gates yet. With
#: nothing after them it is an empty answer, not a refusal.
_EMPTY = "The viewer had nothing to bring back"


def empty_answer(message) -> bool:
    text = str(message or "")
    return text.startswith(_EMPTY) and ": " not in text


_empty_answer = empty_answer


#: SCIMAP Pro's reasons a gate did not reach the viewer (hl.syncToViewer's
#: receipts, hl._gateScale's scale checks), as one plain clause each. The raw
#: reason stays with the receipt, behind Details.
_PLAIN = (
    ("matches no matrix of this dataset", "the viewer's values don't match this dataset's"),
    ("pp.rescale", "these values were rescaled per image"),
    ("no raw intensities to check", "there are no raw intensities to check these values against"),
    ("is not the raw intensities", "these values are normalised, not intensities"),
    ("holds 0/1 calls", "these values are 0/1 calls, not intensities"),
    ("different matrices", "the viewer reads a different matrix"),
    ("not a number", "the converted gate is not a number"),
    ("is not a marker of the viewer", "the viewer's image has no such marker"),
    ("already has a gate", "the viewer already has a gate"),
    # gating's requirements (agent/registry.py); in practice the image answer, as Prepare asks the rest
    ("is missing what gating", "the table isn't marked as one image (Prepare data, Columns: Image ID, One image)"),
)
_BY_STATUS = {
    "not convertible": "these values don't convert to the viewer's",
    "locked": "locked in the viewer",
    "conflict": "changed in the viewer since this step read it",
    "skipped": "skipped by the viewer",
    # hl.syncToViewer's `varies`: pieces of one image (separate samples) share one gate in the viewer.
    "varies": "it shares one image in the viewer with other images, which take one gate, and theirs differ",
}


def record_written(receipts, fitted=(), document=None) -> None:
    """After the viewer took the step's gates: say in its record how each was set. The write goes through
    the viewer's agent tool, whose own row reads "Set by agent"; a gate the person set on the step's plot
    is theirs (`manual`), and one Auto gate filled is `gmm` (2026-12-22: hand gates read "Set by agent",
    and GMM ones counted as gated by the person)."""
    fitted = {(str(i), str(m)) for i, m in fitted}
    try:
        from plexora import api
        from plexora.plugins.gating.server import provenance
        from plexora.plugins.scimap.server import markernames
    except Exception:  # noqa: BLE001 -- a gating plugin without provenance
        return
    for r in receipts:
        if not isinstance(r, dict) or r.get("status") != "written" or not r.get("project"):
            continue
        try:
            name = api.project_data(r["project"]).name
            value = float(r.get("thresholdViewer"))
            gmm = (str(r.get("image")), str(r.get("marker"))) in fitted
            provenance.record(name, markernames.own(document, r["project"], str(r["marker"])), method="gmm" if gmm else "manual", principal="user",
                              value_low=value, written_low=value, operation_id=r.get("operationId") or None,
                              detail={"from": "Gate step"})
        except Exception:  # noqa: BLE001 -- provenance records a write; it never undoes one
            continue


def plain_reason(receipt) -> str:
    """One plain clause for why a receipt's gate did not reach the viewer."""
    status = str(receipt.get("status") or "")
    if status == "locked":
        return _BY_STATUS["locked"]
    reason = str(receipt.get("reason") or "")
    for words, plain in _PLAIN:
        if words in reason:
            return plain
    if status in _BY_STATUS:
        return _BY_STATUS[status]
    # A reason with no plain wording yet is said as SCIMAP Pro gave it: a bare "refused" hides the cause
    # (2026-12-11: `varies` read as "the viewer refused it").
    first = reason.split(". ")[0].strip().rstrip(".")
    return f"the viewer refused it ({first[:200]})" if first else "the viewer refused it"


def _names(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def refusal_lines(receipts) -> list[str]:
    """`["imgB: <why>, so CD3 and PANCK can't be shared with the viewer."]`:
    one sentence per image and reason."""
    groups = {}
    for r in receipts:
        why = r.get("why") or plain_reason(r)
        groups.setdefault((str(r.get("image")), why), []).append(str(r.get("marker")))
    return [f"{image}: {why}, so {_names(markers)} can't be shared with the viewer."
            for (image, why), markers in groups.items()]


def _images(document, work) -> list[dict]:
    """`[{name, project}]`: each image value and the project whose gates its
    cells take (table scope, from the one registry)."""
    from plexora.plugins.scimap.server import regions

    return regions.images_of(document, work)


def _viewer_state(project, document=None) -> dict:
    """`{status: {marker: locked|approved}, revision}` from the store."""
    from plexora import api
    from plexora.plugins.gating.server import model, provenance
    from plexora.plugins.scimap.server import markernames

    ds, here = api.project_data(project), markernames.shown(document, project)
    return {"status": {here.get(m, m): how for m, how in provenance.protected(ds.name).items()}, "revision": model.revision(ds)}


#: How the page says a gate was set, from gating's provenance `method`: "auto" is a mixture's fit, which Auto
#: gate may fit again; "ai" an AI run's or an agent's; every other one is the person's own ("hand").
_SET_AS = {"gmm": "auto", "ai_accepted": "ai", "ai_refined": "ai", "ai_conditional": "ai", "agent_set": "ai",
           "transfer_aligned": "ai", "group_aligned": "ai", "ai_panel": "ai", "needs_review": "ai"}


def set_by(document, images, stored) -> dict:
    """`{marker: {image: "auto"|"ai"}}` for the viewer's gates in `stored` that no person set. Read from the
    gating store's own record of each gate; a gate it says nothing of is the person's, and is left out."""
    from plexora.plugins.scimap.server import gates, markernames

    fitted = gates.gmm_drafted(document)
    out = {}
    for project, names in viewer_groups(images).items():
        try:
            rows = markernames.provenance(document, project)
        except Exception:  # noqa: BLE001 -- who set them is a note; the gates stand without it
            continue
        for marker, row in rows.items():
            how = _SET_AS.get(row.get("method"))
            if row.get("method") == "agent_set" and marker in fitted:
                how = "auto"
            if how:
                for name in names:
                    if name in (stored.get(marker) or {}):
                        out.setdefault(marker, {})[name] = how
    return out


def scale_data(document, work):
    """The working file with every cell the viewer shows, when the step runs on a subset (Passed quality...):
    SCIMAP Pro matches the viewer's per-marker numbers, which cover all its cells, on it (`scaleData`), since
    removed cells move them (2026-12-11: a QC subset keeping 59% of an image's cells sat 30% off and matched
    nothing). None on the main data, or with a SCIMAP Pro that does not take it."""
    from pathlib import Path

    from plexora.plugins.scimap.server import install, notebooks

    if (work.get("data_id") or notebooks.MAIN) == notebooks.MAIN:
        return None
    main = (document.get("working") or {}).get("path")
    if not main or main == work.get("path") or not Path(main).exists():
        return None
    return main if install.has_param("hl.syncFromViewer", "scaleData") else None


def saved_scale(document, work) -> bool | None:
    """Whether the Gate step that last saved this data's gates read raw intensities logged (True) or as they
    are (False); None when no Gate step on those values saved them. Another step that brings the gates back
    (Cell types) reads them on this scale, so `uns["gates"]` keeps the content the Gate step wrote and the
    Gate step stays Done (2026-12-11: Cell types read them unlogged, and Gate on the data went Out of date)."""
    from plexora.plugins.scimap.server import lineage, notebooks

    data_id = (work or {}).get("data_id") or notebooks.MAIN
    base = "raw" if (work or {}).get("raw", True) else "X"    # what Cell types rescales
    best = None
    for cell in document.get("cells") or []:
        if cell.get("tool") != "gate" or notebooks.data_id_of(document, cell) != data_id:
            continue
        run = lineage.shown_run(cell) or {}
        kwargs = (run.get("effective") or {}).get("kwargs") or {}
        if (kwargs.get("layer") or "X") != base or "log" not in kwargs:
            continue
        at = float(run.get("finished_at") or 0)
        if best is None or at > best[0]:
            best = (at, bool(kwargs["log"]))
    return None if best is None else best[1]


def _stored(adata, images, layer, log, image_column, scale=None):
    """`({marker: {image: value}}, savable, reason)`: the viewer's gates on the
    step's values, through SCIMAP Pro's hl.syncFromViewer. `scale`: `scale_data`."""
    import math

    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    out = {}
    reason = ""
    # Only what the viewer holds now: a gates table the file already had (an
    # earlier run's, on its own scale) must not show through.
    for key in ("gates", "gates_provenance"):
        adata.uns.pop(key, None)
    # One read per viewer image, with every table image on it (pieces of a split image, images sharing one
    # cell table): the viewer keeps one gate for them, and its numbers cover all their cells, so matching them
    # on one piece's cells alone sits off (2026-12-11).
    for project, names in viewer_groups(images).items():
        try:
            sm.hl.syncFromViewer(adata, what="gates", viewer="plexora", project=project,
                                 subset=names, imageId=image_column, overwrite=True,
                                 layer=None if layer in (None, "", "X") else layer, log=bool(log),
                                 recompute=True, peer="inprocess", verbose=False, progress=False,
                                 **({"scaleData": scale} if scale else {}))
        except ValueError as exc:
            # No gates in the viewer yet is not a reason the values cannot be saved.
            if not _empty_answer(exc):
                reason = str(exc).splitlines()[0][:300]
            continue
        except Exception as exc:  # noqa: BLE001 -- a bridge refusal: said, not raised
            reason = reason or (str(exc).splitlines() or [type(exc).__name__])[0][:300]
            continue
        table = adata.uns.get("gates")
        for name in names:
            if table is None or name not in getattr(table, "columns", []):
                continue
            for marker, value in table[name].items():
                if value is None or (isinstance(value, float) and math.isnan(value)):
                    continue
                out.setdefault(str(marker), {})[name] = float(value)
    return out, reason


def without_removed(path, ungated) -> dict | None:
    """`uns["gates"]` of the working file with the gates removed in the viewer since left blank, as a table
    argument (`tools.frame`) for `pp.rescale`, which fits a blank one by GMM; None when there are none.

    `ungated`: `{marker: [image]}`, what the viewer holds no gate for now (`gates.ungated`). SCIMAP Pro's sync
    adds and replaces gates and never takes one out, so a removed gate stayed in the file and went on naming
    cells. Only a gate that came from the viewer has a row in `uns["gates_provenance"]`; one an earlier rescale
    fitted has none, and is kept."""
    import h5py
    from anndata.io import read_elem

    from plexora.plugins.scimap.server import tools

    try:
        with h5py.File(str(path), "r") as f:
            if "uns/gates" not in f or "uns/gates_provenance" not in f:
                return None
            table, came = read_elem(f["uns/gates"]), read_elem(f["uns/gates_provenance"])
    except (OSError, KeyError):
        return None
    if "markers" in table.columns:
        table = table.set_index("markers")
    table.index = table.index.astype(str)
    removed = [(m, i) for m, i in zip(came["marker"].astype(str), came["image_id"].astype(str))
               if i in (ungated.get(m) or ()) and i in table.columns and m in table.index]
    if not removed:
        return None
    for marker, image in removed:
        table.loc[marker, image] = float("nan")
    return tools.frame(["markers", *map(str, table.columns)],
                       [[m, *(None if v != v else float(v) for v in row)]
                        for m, row in zip(table.index, table.to_numpy(dtype=float))])


def viewer_groups(listed) -> dict:
    """`{viewer project: [image values on it]}`, in the order given. The viewer keeps one gate per marker for
    a project, so every image on one is gated, fitted, matched and saved together: the step's unit for gates
    is the viewer project, never the image value alone (2026-12-11)."""
    out = {}
    for item in listed:
        out.setdefault(item["project"], []).append(item["name"])
    return out


def _matches(document) -> dict | None:
    """The Cell types step's confirmed marker matches (`{channel: marker}`, "" or "not" set aside), or None."""
    cells = [c for c in (document or {}).get("cells") or [] if c.get("tool") == "celltypes"]
    matches = (cells[-1].get("params") or {}).get("matches") if cells else None
    return {str(k): v for k, v in matches.items()} if isinstance(matches, dict) and matches else None


def pairs(document, markers) -> dict:
    """`{channel: [{a, b, why, source, confidence}]}`: the marker graph's partners for the biplot
    (SCIMAP Pro's `catalog.dataset.gatePairs`), with the Cell types step's matches when it has them. Empty when
    the installed SCIMAP Pro has no `gatePairs` or the graph cannot be read: the page keeps its own
    default then."""
    from plexora.plugins.scimap.server import install
    from plexora.plugins.scimap.server.adapter import scimappro

    if not markers or not install.supports("gate_pairs"):
        return {}
    try:
        out = scimappro().catalog.dataset.gatePairs([str(m) for m in markers], matches=_matches(document))
    except Exception:  # noqa: BLE001 -- a suggestion only; the step works without it
        return {}
    wanted = {str(m) for m in markers}
    return {str(ch): [dict(row) for row in rows if str(row.get("b")) in wanted]
            for ch, rows in (out.get("pairs") or {}).items() if str(ch) in wanted and rows}


def _savable(work, layer) -> tuple[bool, str]:
    """Whether gates on `layer` can be turned back into the viewer's values.

    SCIMAP Pro decides when it writes (hl.syncToViewer reports a layer it
    cannot convert); here only the layers that are plainly not a transform
    of the intensities are named before the user works on them."""
    if layer in (None, "", "X", "raw"):
        return True, ""
    name = str(layer).lower()
    if name in ("gated", "normalized", "log") or "rescal" in name or "scaled" in name:
        return False, (f"Gates set on {layer} cannot be turned back into the viewer's values "
                       "(it is not a fixed transform of the intensities): explore here, save on raw or X.")
    return True, ""


def logged(work, layer) -> bool:
    """Whether `layer` already holds log-scaled values: X when the file says so,
    a layer named for its log (`log`, `log1p`, `logcounts`). Log on it again
    would take the log twice."""
    if layer in (None, "", "X"):
        return bool(work.get("x_logged"))
    return layer != "raw" and "log" in str(layer).lower()


def setup(notebook_id, layer=None, log=None, cell_id=None) -> dict:
    """What the Gate step's page draws, on the data the step works on (`cell_id`): a step on a subset sees only
    the subset's images and cells, the ones Apply saves (2026-12-11: a piece whose every cell failed quality
    was offered and GMM-gated on All cells, then dropped by the save, and stayed "not applied yet")."""
    from plexora.plugins.scimap.server import markernames, notebooks

    document, work = notebooks._embedding_work(notebook_id, cell_id)
    layers = list(work.get("layers") or ["X"])
    d_layer, d_log = defaults(work)
    chosen = layer in layers          # the person's choice; else the step picks
    given_log = log is not None
    layer = layer if chosen else d_layer
    log = d_log if log is None else bool(log)
    images = _images(document, work)
    image_column = work.get("image_column") or "imageid"

    status, revision, refused = {}, {}, ""
    for image in images:
        try:
            state = _viewer_state(image["project"], document)
        except Exception as exc:  # noqa: BLE001
            refused = f"{image['project']} could not be read in the viewer: {exc}"
            continue
        revision[image["name"]] = state["revision"]
        for marker, value in state["status"].items():
            status[marker] = value

    def read(at_layer, at_log):
        ok, because = _savable(work, at_layer)
        with notebooks._reading(work["path"]):
            adata = _copy(work["path"], at_layer, image_column)
        # SCIMAP Pro's sync reads the working file again: under its lock (WP18 lock audit). The GMM lock
        # is never held while the file's is taken, so the order cannot deadlock.
        scale = scale_data(document, work)
        with notebooks._reading(work["path"]), _GMM_LOCK, markernames.running(document):  # the same copy tl.gmmGate works on
            got, reason = _stored(adata, images, at_layer, at_log, image_column, scale)
        if reason and ok and not got:
            ok, because = False, reason
        return got, ok, because

    stored, savable, why = read(layer, log)
    if not savable and not chosen:
        # Nobody chose these values: open on ones the gates can be saved from, when there are some.
        for c_layer, c_log in candidates(work):
            if c_layer == layer:
                continue
            c_log = log if given_log else c_log
            got, ok, because = read(c_layer, c_log)
            if ok:
                layer, log, stored, savable, why = c_layer, c_log, got, ok, because
                break
    # On values that cannot be saved, the one-click way back to some that can.
    switch = None
    if not savable:
        for c_layer, c_log in candidates(work):
            if c_layer != layer:
                switch = {"layer": c_layer, "log": c_log}
                break

    by_project = {}
    for image in images:
        by_project.setdefault(image["project"], []).append(image["name"])
    sharing = [names for names in by_project.values() if len(names) > 1]
    shares = ("Images that share one cell table in the viewer share one gate: "
              + "; ".join(", ".join(n) for n in sharing) + ".") if sharing else ""

    from plexora.plugins.scimap.server.context import has_image

    pictured = {project: has_image(project) for project in by_project}
    names = {"raw": "raw", "X": "X"}
    hints = {"raw": "intensities", "X": "the matrix the steps read"}
    markers = list(work.get("markers") or [])
    return {
        "markers": markers,
        "pairs": pairs(document, markers),
        "layer": layer, "log": log, "scale_label": scale_label(layer, log),
        "layers": [{"name": name, "label": names.get(name, name), "hint": hints.get(name, ""),
                    "savable": _savable(work, name)[0], "logged": logged(work, name)} for name in layers],
        # `picture`: the step opens on, and gating on the image goes to, an image that has one.
        "images": [{**image, "picture": pictured[image["project"]]} for image in images],
        "stored": stored,
        "by": set_by(document, images, stored),
        "status": status,
        "revision": revision,
        # The step's data, for the page's caches: a subset rebuilt is new values.
        "data_stamp": f"{work.get('data_id') or 'main'}:{work.get('mtime') or ''}",
        "savable": savable,
        "reason": why,
        "switch": switch,
        "note": refused,
        "shares": shares,
    }


# -- gates proposed by a mixture ------------------------------------------------

#: One SCIMAP Pro call at a time on the shared copy (setup reads it too).
_GMM_LOCK = threading.Lock()


def gmm(notebook_id, markers, layer=None, log=None, cell_id=None) -> dict:
    """`{marker: {image: gate}}`: SCIMAP Pro's `tl.gmmGate` on the step's
    values, per image, on the copy held in memory (the file is not written).
    Nothing is saved here: the page takes them as unsaved changes when Auto gate is pressed."""
    import math

    from plexora.plugins.scimap.server import notebooks
    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    if not hasattr(sm.tl, "gmmGate"):
        raise ValueError("This SCIMAP Pro has no tl.gmmGate; update SCIMAP Pro to propose gates.")
    document, work = notebooks._embedding_work(notebook_id, cell_id)
    known = set(work.get("markers") or [])
    wanted = [m for m in markers if m in known]
    if not wanted:
        return {}
    layers = list(work.get("layers") or ["X"])
    d_layer, d_log = defaults(work)
    layer = layer if layer in layers else d_layer
    log = d_log if log is None else bool(log)
    image_column = work.get("image_column") or "imageid"
    listed = _images(document, work)
    images = [i["name"] for i in listed]
    fit_on = fit_groups(listed)
    with notebooks._reading(work["path"]):
        adata = _copy(work["path"], layer, image_column)
    out = {}
    with _GMM_LOCK:
        column = image_column
        if any(key != image for image, key in fit_on.items()):
            # Pieces of one image share its one gate in the viewer: one fit on all their cells (2026-12-11).
            column = _FIT_COLUMN
            adata.obs[column] = adata.obs[image_column].astype(str).map(lambda v: fit_on.get(v, v))
        try:
            sm.tl.gmmGate(adata, markers=wanted, layer=None if layer in (None, "", "X") else layer, log=log,
                          imageId=column, subset=sorted(set(fit_on.values())), label="gmmGate", recompute=True,
                          verbose=False, progress=False)
        finally:
            if column == _FIT_COLUMN:
                del adata.obs[column]   # the copy is shared: leave it as it was read
        table = adata.uns.get("gmmGate")
        for image in images:
            key = fit_on.get(image, image)
            if table is None or key not in getattr(table, "columns", []):
                continue
            for marker, value in table[key].items():
                if marker in wanted and value is not None and not (isinstance(value, float) and math.isnan(value)):
                    out.setdefault(str(marker), {})[image] = float(value)
    return out


#: The copy's column the fit groups pieces by (removed after the fit).
_FIT_COLUMN = "_plexora_gate_fit"


def fit_groups(listed) -> dict:
    """`{image: fit key}`: an image fits on its own cells; the images of one viewer project (`viewer_groups`)
    fit as one, since the viewer keeps one gate per marker for them and refuses ones whose gates differ."""
    return {name: (name if len(names) == 1 else "pieces of " + project)
            for project, names in viewer_groups(listed).items() for name in names}


# -- the plots ------------------------------------------------------------------


def spec(which, opts, work) -> dict:
    """The SCIMAP Pro call one plot makes."""
    layer = opts.get("layer")
    layer = None if layer in (None, "", "X") else str(layer)
    image_column = work.get("image_column") or "imageid"
    images = [str(i) for i in opts.get("images") or []] or None
    log = True if opts.get("log") else None
    if which == "dist":
        kwargs = {"markers": [str(opts.get("marker"))], "layer": layer, "subset": images,
                  "imageId": image_column, "plotGrid": False, "_log": log}
        if opts.get("byImage"):
            kwargs["groupBy"] = image_column
        return {"fn": "distPlot", "title": str(opts.get("marker")), "kwargs": kwargs}
    return {"fn": "densityPlot2D", "title": f"{opts.get('marker')} against {opts.get('markerB')}",
            "kwargs": {"markerA": str(opts.get("marker")), "markerB": str(opts.get("markerB")),
                       "layer": layer, "subset": images, "imageId": image_column,
                       "hline": None, "vline": None, "_log": log}}


def draw(notebook_id, which, opts, cell_id=None) -> dict:
    """One of the step's plots as the page draws it: `{figure}` or `{error}`."""
    import inspect
    import json

    from plexora.plugins.scimap.server import figures, notebooks
    from plexora.plugins.scimap.server.adapter import scimappro
    from plexora.plugins.scimap.server.notebooks import RunError

    if which not in ("dist", "two"):
        raise RunError("invalid_input", "The Gate cells plots are dist and two.")
    document, work = notebooks._embedding_work(notebook_id, cell_id)
    markers = set(work.get("markers") or [])
    if opts.get("marker") not in markers or (which == "two" and opts.get("markerB") not in markers):
        raise RunError("invalid_input", "Choose markers of the working file.")
    made = spec(which, opts, work)
    fn = getattr(scimappro().pl, made["fn"])
    accepted = inspect.signature(inspect.unwrap(fn)).parameters
    # A release without per-image overlays draws the images pooled.
    made["kwargs"] = {k: v for k, v in made["kwargs"].items() if k.startswith("_") or k in accepted}

    def work_fn(job):
        try:
            with notebooks._reading(work["path"]):
                out = figures._call(made, work["path"], interactive=True, returnFig=True)
            figure = out[0] if isinstance(out, tuple) else out
            fig, _note = figures.restyle(json.loads(figure.to_json()), made, {})
            # The gate lines are the page's own (dragged, linked across both
            # plots); lines the plot draws by itself ("auto") would sit
            # beside them as a second, stale gate.
            fig.setdefault("layout", {})["shapes"] = []
            fig["layout"]["annotations"] = [a for a in fig["layout"].get("annotations") or []
                                            if not str(a.get("text") or "").strip().replace(".", "").isdigit()]
            fig.setdefault("layout", {})["showlegend"] = bool(made["kwargs"].get("groupBy"))
            return {"figure": fig, "title": made["title"], "call": figures.call_text(made)}
        except Exception as exc:  # noqa: BLE001 -- said on the plot, not raised
            return {"error": figures._first_line(exc), "title": made["title"]}

    return notebooks._on_runner("view", work_fn, notebook_id, None, 120)


# -- the run: the save --------------------------------------------------------------


def _refresh(document, work, p, image_column, images, markers, layer, log) -> dict:
    """Count again, on an outdated step with nothing new: the gates as they are, read back from the viewer onto the data
    as it is now and counted again. Nothing is written to the viewer. A step goes outdated when the data under it
    is made again (Prepare, Check quality); without this its only way on was Keep as is, which keeps the old
    counts."""
    # Every image: the data was made again, so its gate table may have lost any of them (the step's own image
    # choice is where the page is looking, not what the data holds).
    chosen = sorted(images)
    if not chosen:
        raise ValueError("There is no image to read the gates of.")
    layer_arg = None if layer == "X" else layer
    scale = scale_data(document, work)
    before = []
    for project in sorted({images[c] for c in chosen}):
        shown = [c for c in chosen if images[c] == project]
        before.append({"key": "hl.syncFromViewer", "label": None, "empty_ok": True,
                       "kwargs": {"what": ["gates"], "viewer": "plexora", "project": project,
                                  "subset": shown, "imageId": image_column, "overwrite": True,
                                  "layer": layer_arg, "log": log, "recompute": True,
                                  "peer": "inprocess", **({"scaleData": scale} if scale else {})}})
    pairs = [[p["marker"], p["markerB"]]] if p.get("marker") in markers and p.get("markerB") in markers else None
    # `markers=None`: every marker the viewer has a gate for, as read back just before.
    kwargs = {"layer": layer_arg, "log": log, "markers": None, "pairs": pairs,
              "imageId": image_column, "subset": chosen, "label": "gateSummary", "recompute": True,
              "strict": True}
    return {"key": "tl.gateSummary", "kwargs": {k: v for k, v in kwargs.items() if v is not None or k == "layer"},
            "label": "gateSummary", "before": before, "inputs": {},
            "gate": {"layer": layer, "log": log, "images": chosen, "markers": None, "refresh": True}}


def plan(document, work, p, image_column) -> dict:
    """`{before, key, kwargs, label, receipts}`: the calls Save makes; with nothing to save and `refresh`, the
    gates as they are, counted again on the data as it is now (`_refresh`)."""
    import math

    from plexora.plugins.scimap.server import tools

    drafts = p.get("drafts") or {}
    # Save writes the gate being worked on unless asked for all: the other
    # drafts stay in the step, unsaved.
    only = p.get("only")
    if isinstance(only, str):
        only = [only]
    if only:
        drafts = {m: per for m, per in drafts.items() if m in set(map(str, only))}
    markers = list(work.get("markers") or [])
    layers = list(work.get("layers") or ["X"])
    d_layer, d_log = defaults(work)
    layer = p.get("layer") if p.get("layer") in layers else d_layer
    log = d_log if p.get("log") is None else bool(p.get("log"))
    images = {i["name"]: i["project"] for i in _images(document, work)}
    table = {}
    fitted = set()   # (image, marker) Auto gate filled: the viewer's record says so, not "set by an agent"
    for marker, per in drafts.items():
        if marker not in markers or not isinstance(per, dict):
            continue
        for image, entry in per.items():
            value = entry.get("value") if isinstance(entry, dict) else entry
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if image in images and math.isfinite(value):
                table.setdefault(image, {})[marker] = value
                if isinstance(entry, dict) and entry.get("gmm"):
                    fitted.add((image, marker))
    savable, why = _savable(work, layer)
    if not table and p.get("refresh"):
        if not savable:
            raise ValueError(why)
        return _refresh(document, work, p, image_column, images, markers, layer, log)
    if not table:
        raise ValueError("Move a gate first: there is nothing to save.")
    if not savable:
        raise ValueError(why)
    gated = sorted({m for per in table.values() for m in per})
    columns = sorted(table)
    frame = tools.frame(columns, [[table[c].get(m) for c in columns] for m in gated])
    frame["__frame__"]["index"] = gated
    expected = {str(k): str(v) for k, v in (p.get("revisions") or {}).items() if k in table}
    layer_arg = None if layer == "X" else layer
    scale = scale_data(document, work)
    before = []
    for project in sorted({images[c] for c in columns}):
        shown = [c for c in columns if images[c] == project]
        before.append({"key": "hl.syncToViewer", "label": None, "receipts": True,
                       "fitted": sorted([i, m] for i, m in fitted if i in shown),
                       "kwargs": {"what": "gates", "gates": frame, "layer": layer_arg, "log": log,
                                  "viewer": "plexora", "imageId": image_column, "subset": shown,
                                  "project": project, "markers": gated,
                                  "expectedRevision": expected or None, "overwrite": True,
                                  "peer": "inprocess", **({"scaleData": scale} if scale else {})}})
        # `empty_ok`: where the viewer refused every write (a receipt says why),
        # there is nothing to read back, and the run goes on to say so.
        before.append({"key": "hl.syncFromViewer", "label": None, "empty_ok": True,
                       "kwargs": {"what": ["gates"], "viewer": "plexora", "project": project,
                                  "subset": shown, "imageId": image_column, "overwrite": True,
                                  "layer": layer_arg, "log": log, "recompute": True,
                                  "peer": "inprocess", **({"scaleData": scale} if scale else {})}})
    writes = [i for i, step in enumerate(before) if step["key"] == "hl.syncToViewer"]
    if writes:
        before[writes[-1]]["viewer_done"] = True
    pairs = [[p["marker"], p["markerB"]]] if p.get("marker") in markers and p.get("markerB") in markers else None
    # gates left out: uns["gates"], just brought in line with the viewer.
    kwargs = {"layer": layer_arg, "log": log, "markers": gated, "pairs": pairs,
              "imageId": image_column, "subset": columns, "label": "gateSummary", "recompute": True,
              # The viewer's rule: positive above the gate, not at it.
              "strict": True}
    return {"key": "tl.gateSummary", "kwargs": {k: v for k, v in kwargs.items() if v is not None or k == "layer"},
            "label": "gateSummary", "before": before,
            # `inputs` names the columns a step reads (staleness): none here.
            "inputs": {},
            # `held`: every image of the step's data, so a change for one it does not hold is dropped after.
            "gate": {"layer": layer, "log": log, "images": columns, "markers": gated, "held": sorted(images)}}
