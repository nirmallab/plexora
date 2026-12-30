"""View data > Abundance: which cells are above each marker's gate, per image.

The page counts, splits and compares; this module answers two things only Plexora and SCIMAP Pro know:

* `cells` and `parts`: every cell's image, then, as the page shows them, its positivity for a marker and its
  group in a per-cell column (cell types, clusters), as binary answers (`embedding.pack`) in the working file's
  row order so the page can draw any population on the tissue. Only what is shown is computed and sent: a
  panel of a hundred markers on millions of cells costs one bit a cell for each marker looked at. Positivity is SCIMAP Pro's `sc.classify` against the viewer's gates,
  brought onto the data's values by `hl.syncFromViewer` on the in-memory copy the Gate step reads
  (`gatestep._copy`, `gatestep._stored`): the file is not written by looking, and a cell is positive exactly
  where the Gate step and Cell types would call it so.
* `gmm`: Quick GMM for markers an image has no gate for. The viewer's own automatic gate (`model.fit_for`, on
  the cells that passed QC), saved with the viewer's gate write (`set_gate`, receipted, so an open viewer
  reloads) and recorded as `gmm` in the gate's provenance: it is a gate like any other, reviewed in the gating
  view. A marker the person locked or approved is never written.

The groups of images (condition, patient) come with `cells`, and so does the replicate every comparison in the
notebook starts from (`tools.replicate_for`: a column that groups several images inside one condition, such as
a patient, else the image).
"""

from __future__ import annotations

import threading

import numpy as np

from plexora.plugins.scimap.server.adapter import RunError

#: What one data, its gates and a scale share (`_entry`), the last few kept.
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()
_KEEP = 4
#: What the cells' positivity is read into on the throwaway table.
_LABEL = "_abundance"
#: The most per-cell columns offered (their codes are sent only when one is split by).
MAX_CELL_COLUMNS = 40
#: A per-cell column with more groups than this is not a grouping to split by (an id, a barcode).
MAX_GROUPS = 300


def _context(document, data_id):
    from plexora.plugins.scimap.server import dataview, gatestep

    work = dataview._work(document, data_id)
    layer, log = gatestep.defaults(work)
    saved = gatestep.saved_scale(document, work)
    if saved is not None and layer == "raw":
        log = saved          # the scale the Gate step saved on, so nothing it wrote reads as changed
    return work, layer, log


def revision(document, data_id=None) -> str:
    """What the page's copy is valid for: the data's file and every project's stored gates."""
    from plexora.plugins.scimap.server import dataview, gates

    work = dataview._work(document, data_id)
    return f"{work.get('data_id') or 'main'}:{work.get('mtime') or ''}:{gates.revision(document)}"


def _one_per_image(codes, values, n_images, missing):
    """The value of each image when the column holds one per image, else None."""
    keep = (codes != missing) & (values != missing)
    pairs = np.unique(codes[keep].astype(np.int64) * 65536 + values[keep].astype(np.int64))
    image_of, value_of = pairs // 65536, pairs % 65536
    if np.unique(image_of).size != image_of.size:
        return None
    out = np.full(n_images, -1, dtype=np.int64)
    out[image_of] = value_of
    return out


def _columns(document, work, names, codes):
    """`(sample columns [{name, of}], cell columns [{name, groups, codes}], replicate)`. A label column of the
    file that holds one value per image groups images (a condition, a patient); one that varies within images
    groups cells (cell types, clusters). The sample table's columns group images too."""
    from plexora.plugins.scimap.server import embedding, tools

    path = work["path"]
    image_column = work.get("image_column") or "imageid"
    sample, cell = [], []
    for column in [c["name"] for c in work.get("columns") or [] if c.get("kind") == "category"]:
        if column == image_column:
            continue
        try:
            groups, values = embedding.categorical_codes(path, column)
        except (KeyError, OSError, ValueError, TypeError):
            continue
        if values.size != codes.size or len(groups) < 2:
            continue
        per = _one_per_image(codes, values, len(names), embedding.MISSING)
        if per is not None:
            of = {names[k]: groups[int(v)] for k, v in enumerate(per) if v >= 0}
            if len(set(of.values())) >= 2:
                sample.append({"name": column, "of": of})
        elif len(groups) <= MAX_GROUPS and len(cell) < MAX_CELL_COLUMNS:
            cell.append({"name": column, "groups": groups, "codes": values})
    rows = tools._sample_rows(document)
    seen = {s["name"] for s in sample} | {c["name"] for c in cell} | {image_column}
    for column in dict.fromkeys(k for r in rows.values() for k in (r or {})):
        if column in seen:
            continue
        of = {n: str(rows[n][column]).strip() for n in names
              if n in rows and str((rows[n] or {}).get(column) or "").strip()}
        if len(set(of.values())) >= 2:
            sample.append({"name": column, "of": of})
    replicate = tools.replicate_for(document, work, tools.column_roles(document, work))
    return sample, cell, (None if replicate == image_column else replicate)


def _values(adata, layer, marker):
    """One marker's column on `layer`, float32: one column at a time, never the cells x markers matrix."""
    import scipy.sparse as sp

    names = adata.var_names
    if layer in (None, "", "X"):
        matrix = adata.X
    elif layer in adata.layers:
        matrix = adata.layers[layer]
    elif layer == "raw" and adata.raw is not None:   # raw kept as `.raw`, with a var index of its own
        matrix, names = adata.raw.X, adata.raw.var_names
    else:
        raise KeyError(f"the data has no {layer!r} values")
    column = matrix[:, int(np.flatnonzero(np.asarray(names).astype(str) == marker)[0])]
    column = column.toarray() if sp.issparse(column) else np.asarray(column)
    return column.reshape(-1).astype(np.float32, copy=False)


def _positive(adata, gates, layer, log, codes, names, marker):
    """Whether each cell is above `marker`'s gate in its image (`gates`: `{image: value}`), through SCIMAP Pro's
    `sc.classify` on a throwaway table of the images that have a gate; False elsewhere (the page leaves those
    images out). `codes`/`names`: each cell's image, as `embedding.image_codes` gives them."""
    import anndata as ad
    import pandas as pd

    from plexora.plugins.scimap.server.adapter import scimappro

    hit = np.zeros(codes.size, dtype=bool)
    with_gate = [k for k, n in enumerate(names) if n in gates]
    rows = np.flatnonzero(np.isin(codes, with_gate))
    if not rows.size:
        return hit
    values = _values(adata, layer, marker)[rows]
    if log:
        values = np.log1p(np.clip(values, 0, None))
    obs = pd.DataFrame({"imageid": pd.Categorical.from_codes(codes[rows].astype(np.int64), categories=names)
                        .remove_unused_categories()},
                       index=pd.RangeIndex(rows.size).astype(str))
    table = ad.AnnData(X=values.reshape(-1, 1), obs=obs, var=pd.DataFrame(index=[marker]))
    threshold = pd.DataFrame({image: [value] for image, value in gates.items()}, index=[marker])
    scimappro().sc.classify(table, pos=[marker], threshold=threshold, imageId="imageid", label=_LABEL,
                            classifyLabel="pos", failedLabel="neg", collapseFailed=False,
                            verbose=False, progress=False)
    hit[rows] = (table.obs[_LABEL].astype(str) == "pos").to_numpy()
    return hit


def _gmm_images(document, images) -> dict:
    """`{marker: [image]}` whose gate the viewer records as fitted by GMM."""
    from plexora.plugins.scimap.server import markernames

    out, read = {}, {}
    for image in images:
        project = image["project"]
        if project not in read:
            try:
                read[project] = markernames.provenance(document, project)
            except Exception:  # noqa: BLE001 -- no provenance, nothing marked
                read[project] = {}
        for marker, row in read[project].items():
            if (row or {}).get("method") == "gmm":
                out.setdefault(str(marker), []).append(image["name"])
    return out


def _entry(document, data_id):
    """What every read of this data, these gates and this scale shares, made once: the cells' images, the
    viewer's gates on the data's values, and the page's description of them (`head`)."""
    from plexora.plugins.scimap.server import embedding, gatestep, markernames, notebooks

    work, layer, log = _context(document, data_id)
    stamp = revision(document, data_id)
    key = (stamp, layer, bool(log))
    with _CACHE_LOCK:
        if key in _CACHE:
            return _CACHE[key]
    names, codes = embedding.image_codes(work)
    image_column = work.get("image_column") or "imageid"
    listed = gatestep._images(document, work)
    markers = list(work.get("markers") or [])
    with notebooks._reading(work["path"]):
        adata = gatestep._copy(work["path"], layer, image_column)
    scale = gatestep.scale_data(document, work)
    with notebooks._reading(work["path"]), gatestep._GMM_LOCK, markernames.running(document):   # the shared copy, as the Gate step reads it
        stored, reason = gatestep._stored(adata, listed, layer, log, image_column, scale)
    stored = {m: v for m, v in stored.items() if m in markers and v}
    if adata.n_obs != codes.size:
        raise RunError("busy", "The data changed while it was read; open the tab again.")
    sample, cell, replicate = _columns(document, work, names, codes)
    counts = np.bincount(codes[codes != embedding.MISSING], minlength=len(names))
    gmm = _gmm_images(document, listed)
    project_of = {i["name"]: i["project"] for i in listed}
    meta = {
        "revision": stamp,
        "n": int(codes.size),
        "images": [{"name": n, "n": int(c), "project": project_of.get(n)} for n, c in zip(names, counts)],
        "markers": [{"name": m, "gated": sorted(stored.get(m) or {}),
                     "gmm": sorted(set(gmm.get(m) or []) & set(stored.get(m) or {}))} for m in markers],
        "sample": [{"name": s["name"], "of": s["of"]} for s in sample],
        "cell": [{"name": c["name"], "groups": c["groups"]} for c in cell],
        "replicate": replicate,
        "scale": gatestep.scale_label(layer, log),
        "note": reason,
    }
    entry = {"key": key, "work": work, "layer": layer, "log": log, "image_column": image_column,
             "names": names, "codes": codes, "stored": stored, "cell": {c["name"]: c for c in cell},
             "bits": {}, "lock": threading.Lock(),
             "head": embedding.pack(meta, [("image", _small(codes, len(names)))])}
    with _CACHE_LOCK:
        while len(_CACHE) >= _KEEP:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = entry
    return entry


def _small(codes, n_groups):
    """Codes as uint8 when they fit (255 stands for none), else uint16 (65535): half the bytes for most data."""
    from plexora.plugins.scimap.server import embedding

    if n_groups < 255:
        out = codes.astype(np.uint8)
        out[codes == embedding.MISSING] = 255
        return out
    return codes


def cells(document, data_id=None) -> bytes:
    """What the page needs before it draws anything, as `embedding.pack` bytes: every marker with the images
    it has a gate in, the columns of images and of cells with their groups, and one array, `image` (each
    cell's image; uint8 with 255 for none when there are fewer than 255 images, else uint16 with 65535).
    Positivity and a cell column's codes come with `parts`, for what the page shows."""
    return _entry(document, data_id)["head"]


#: The most markers and columns one `parts` read computes.
MAX_PARTS = 64


def parts(document, data_id=None, markers=(), columns=()) -> bytes:
    """Positivity of the `markers` asked (`m:<name>`, one bit a cell, little-endian: cell i is bit i % 8 of
    byte i // 8) and the codes of the cell `columns` asked (`c:<name>`, uint8 or uint16 as `cells`' image), as
    `embedding.pack` bytes. Each is computed once per data and gates; a marker without a gate is all zeros."""
    from plexora.plugins.scimap.server import embedding, gatestep, notebooks

    entry = _entry(document, data_id)
    known = set(entry["work"].get("markers") or [])
    markers = [m for m in dict.fromkeys(markers or ()) if m in known][:MAX_PARTS]
    columns = [c for c in dict.fromkeys(columns or ()) if c in entry["cell"]][:MAX_PARTS]
    with entry["lock"]:
        todo = [m for m in markers if m not in entry["bits"]]
        if todo:
            work = entry["work"]
            with notebooks._reading(work["path"]):
                adata = gatestep._copy(work["path"], entry["layer"], entry["image_column"])
            if adata.n_obs != entry["codes"].size:
                raise RunError("busy", "The data changed while it was read; open the tab again.")
            for marker in todo:
                try:
                    hit = _positive(adata, entry["stored"].get(marker) or {}, entry["layer"], entry["log"],
                                    entry["codes"], entry["names"], marker)
                except Exception as exc:  # noqa: BLE001 -- said on the page, not a crash
                    raise RunError("invalid_input", f"SCIMAP Pro could not apply the {marker} gates: {exc}") from exc
                entry["bits"][marker] = np.packbits(hit, bitorder="little")
    arrays = [("m:" + m, entry["bits"][m]) for m in markers]
    arrays += [("c:" + c, _small(entry["cell"][c]["codes"], len(entry["cell"][c]["groups"]))) for c in columns]
    return embedding.pack({"revision": entry["key"][0]}, arrays)


# -- Quick GMM ----------------------------------------------------------------

#: Why a fit gave no gate, in the page's words.
NO_FIT = "the fit found one group of cells, not two"
# An image no viewer project claims: a gate lives on a project, so there is nowhere to save one (the map says the same).
NO_PROJECT = "not tied to a project yet: choose its project in Edit data settings"


def gmm(document, data_id, wanted) -> dict:
    """Fit and save the viewer's automatic gate for each `{marker: [image]}` asked, per viewer project (pieces
    of one image share its gate). `{marker: {"done": [image], "failed": reason or None}}`."""
    from plexora import api
    from plexora.agent import AgentSession, registry
    from plexora.plugins.gating.server import model, provenance
    from plexora.plugins.scimap.server import dataview, gatestep, markernames

    work = dataview._work(document, data_id)
    known = set(work.get("markers") or [])
    project_of = {i["name"]: i["project"] for i in gatestep._images(document, work)}
    try:
        registry.get("set_gate")
    except Exception:  # noqa: BLE001 -- the gating plugin's capabilities, not registered in this process yet
        registry.discover(["gating"])
    session = AgentSession()

    def notify(project, plugin, kind, body):   # an open viewer on the project reloads its gates
        api.notify_viewers(project, plugin, kind, body)

    out = {}
    for marker, images in (wanted or {}).items():
        if marker not in known or not isinstance(images, list):
            continue
        row = out.setdefault(marker, {"done": [], "failed": None})
        projects = {}
        loose = []
        for image in images:
            if str(image) in project_of:
                projects.setdefault(project_of[str(image)], []).append(str(image))
            else:
                loose.append(str(image))
        if loose:
            # Said, never skipped in silence: the list would still read "Not gated" with no reason.
            row["failed"] = (loose[0] if len(loose) == 1 else f"{len(loose)} images") + " " + NO_PROJECT
        for project, names in projects.items():
            try:
                ds, own = api.project_data(project), markernames.own(document, project, marker)
                if provenance.status_of(ds.name, own) in provenance.PROTECTED:
                    row["failed"] = f"its gate on {project} is locked or approved"
                    continue
                fit = model.fit_for(ds, own)
                gate = None if fit is None else fit.get("gate")
                if gate is None:
                    row["failed"] = NO_FIT
                    continue
                current = model.get_gate(ds, own)
                if current is None:
                    row["failed"] = f"{marker} is not a marker of {project}"
                    continue
                low, high = model.snap_to_grid(float(gate), float(current["high"]),
                                               model._description(ds).get(own) or {})
                if not low < high:
                    row["failed"] = NO_FIT
                    continue
                answer = registry.invoke(session, "set_gate", {"project": project, "marker": own,
                                                               "low": low, "high": high}, notify=notify)
            except Exception as exc:  # noqa: BLE001 -- one project's refusal is said, the rest go on
                row["failed"] = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
                continue
            if not answer.get("ok"):
                problem = answer.get("error")
                message = getattr(problem, "message", None) or (problem.get("message") if isinstance(problem, dict) else None)
                row["failed"] = message or "the viewer did not take the gate"
                continue
            try:   # after set_gate's own row (`agent_set`): this gate was fitted, and the gating view says so
                provenance.record(ds.name, own, status="accepted", method="gmm", value_low=low, value_high=high,
                                  written_low=low, written_high=high, operation_id=answer.get("operation_id"),
                                  state=None, confidence=None, principal="user",
                                  detail={"review": None, "from": "View data > Abundance"})
            except Exception:  # noqa: BLE001 -- provenance records a write; it never undoes one
                pass
            row["done"].extend(names)
    return out
