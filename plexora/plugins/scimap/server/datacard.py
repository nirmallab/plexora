"""The "Here is your data" card: what the software worked out about the data, confirmed once.

One card in Prepare instead of a string of expert questions (mock-up M8). Each row is pre-filled from
SCIMAP Pro's reader record (kept in the working record by Prepare, `working._reader_facts`) and from a
spacing check on every cell position (`facts.plausibility`); nothing is asked unless it is uncertain, and
then with a picture, never refused:

    cells       how many, in how many images (a sample says so)
    positions   the unit, from the record; the cells' spacing in µm against the 3-30 µm band
    values      what the matrix the steps read holds (`counts`, `log`, `intensity`), from the reader
    features    markers or genes, and the control probes SCIMAP Pro set aside (never genes, never nuclear)
    existing    results the file already holds (adoption): offered once, used only when confirmed
    samples     the sample columns declared, or none

`confirmed` is true while the facts are the ones the person confirmed (`document["data_card"]`); a change
to any of them (a new Prepare, a unit change, an adoption) asks again.

Adoption (`adopt`): the results found in the imported file -- from SCIMAP Pro's own ledger
(`sm.ai.existing`), the embeddings in obsm, and columns named for clusters, cell types or neighborhoods --
are recorded in `document["adopted"][data_id][slot]`; `tools.column_roles` then gives an adopted column
its role before any step's, so the guide and the tools treat them as done. Run details, exports and the
file's own record say they came "from the imported file".
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time

from plexora.plugins.scimap.server.adapter import RunError

MAIN = "main"
#: Where an adopted result came from, in the words run details and exports use.
FROM_FILE = "the imported file"
#: The roles an adopted column may take: those `tools.column_roles` and the tools read.
ADOPTABLE_ROLES = ("clusters", "labels", "neighborhoods", "flags")
#: SCIMAP Pro functions whose obs result has a role.
FUNCTION_ROLES = {"tl.cluster": "clusters", "sp.spatialDomains": "neighborhoods", "sc.phenotype": "labels",
                  "tl.autoPhenotype": "labels", "tl.labelCells": "labels", "sc.annotateCells": "labels",
                  "sc.labelTransfer": "labels", "sc.consensusAnnotation": "labels",
                  "sc.harmonizeAnnotations": "labels", "sp.filterSpatialOutliers": "flags",
                  "pp.flagInvalid": "flags"}
#: A column made outside SCIMAP Pro (no ledger) has a role by its name.
NAME_ROLES = ((re.compile(r"^(leiden|louvain|kmeans|phenograph|clusters?)(_|$|\d)", re.I), "clusters"),
              (re.compile(r"(phenotype|cell_?type|annotation)", re.I), "labels"),
              (re.compile(r"(spatial_?domain|niche|neighbou?rhood)", re.I), "neighborhoods"))
#: obsm keys that are data, not results: the reader's set-aside controls, the positions.
NOT_ADOPTED_OBSM = ("controls", "spatial", "X_spatial", "spatial_centroid")
ROLE_WORDS = {"clusters": "clusters", "labels": "cell types", "neighborhoods": "neighborhoods",
              "flags": "quality flags"}
UNIT_WORDS = {"um": "micrometres", "px": "pixels"}
KIND_WORDS = {"counts": "raw counts", "log": "log values", "intensity": "intensities"}

_cache: dict = {}
_lock = threading.Lock()


# -- what the file holds ----------------------------------------------------------------------------------------

#: The Positions row of a table without positions.
NO_POSITIONS = "Spatial steps are off."

def _names_run(names, most=3) -> str:
    """`CD20`, `CD20 and CD4`, `CD20, CD4, CD8 and 2 more`."""
    names = [str(n) for n in names]
    if len(names) <= most:
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return ", ".join(names[:most]) + f" and {len(names) - most} more"

def _file_key(work):
    import os

    path = (work or {}).get("path")
    try:
        return (str(path), os.stat(path).st_mtime_ns) if path else None
    except OSError:
        return None


def _cached(name, work, compute, where=None, depends=()):
    """`compute()` once per working file and modification time; while a step writes the file, the last
    answer for it (or None). Another reader holding the file is waited for (`working.read_lock`).

    `where` (`keep.folder`) keeps the answer on disk too, under the file's key and `depends` (what else
    `compute` reads), so it outlives a restart."""
    from plexora.plugins.scimap.server import keep, working

    key = _file_key(work)
    if key is None:
        return None
    with _lock:
        if (name, key) in _cache:
            return _cache[(name, key)]
    file_key = keep.file_key(key[0]) if where is not None else None
    kept_key = [file_key, name, list(depends)] if file_key and file_key[1] == key[1] else None
    kept_name = f"{name}:{key[0]}"
    kept = keep.load(where, kept_name, kept_key)
    if kept is not None:
        with _lock:
            _cache[(name, key)] = kept
        return kept
    held = working.read_lock(key[0])
    if held is None:
        with _lock:
            return next((v for (n, k), v in _cache.items() if n == name and k[0] == key[0]), None)
    try:
        with _lock:
            if (name, key) in _cache:  # another request read it while this one waited
                return _cache[(name, key)]
        try:
            value = compute()
        except Exception:  # noqa: BLE001 -- a fact that cannot be read leaves its row as recorded
            value = None
        # Kept before the file is let go of: a request waiting on it finds this answer.
        with _lock:
            if len(_cache) > 64:
                _cache.clear()
            _cache[(name, key)] = value
        if value is not None:
            keep.save(where, kept_name, kept_key, value)
        return value
    finally:
        held.release()


def _ledger(work):
    def read():
        import scimappro as sm

        reader = getattr(getattr(sm, "ai", None), "existing", None)
        return reader(str(work["path"]), detail=True) if reader else None
    return _cached("existing", work, read)


def _spacing(work, where=None):
    """The spacing Prepare measured on every position; for a file prepared before it did, measured now on
    the file (a sample, when Prepare sampled), and kept in `where` (`keep.folder`) when given."""
    if (work or {}).get("spacing"):
        return work["spacing"]
    from plexora.plugins.scimap.server import working

    def read():
        found = working._file_spacing(work["path"], work.get("x_column"), work.get("y_column"),
                                      work.get("image_column"))
        if found and work.get("sample"):
            found["measured"] = "the prepared cells, a sample"
        return found
    return _cached("spacing", work, read, where=where,
                   depends=[work.get(k) for k in ("x_column", "y_column", "image_column", "sample")])


def _picture(work, limit=160):
    """The cells nearest the middle of the largest image, in the coordinates' own units: what the page draws
    at each reading of the unit when it asks."""
    def read():
        import numpy as np

        from plexora.plugins.scimap.server import working

        x, y, image = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid", \
            work.get("image_column") or "imageid"
        obs = working.obs_columns(work["path"], (x, y, image))
        if x not in obs.columns or y not in obs.columns:
            return None
        if image in obs.columns:
            top = obs[image].astype(str).value_counts().index[0]
            obs = obs[obs[image].astype(str) == top]
        xy = np.column_stack([obs[x].to_numpy(dtype=float), obs[y].to_numpy(dtype=float)])
        xy = xy[np.isfinite(xy).all(axis=1)]
        if len(xy) < 3:
            return None
        middle = np.median(xy, axis=0)
        near = np.argsort(((xy - middle) ** 2).sum(axis=1))[:limit]
        pts = xy[near] - xy[near].min(axis=0)
        return {"x": [round(float(v), 3) for v in pts[:, 0]], "y": [round(float(v), 3) for v in pts[:, 1]]}
    return _cached("picture", work, read)


# -- adoption ---------------------------------------------------------------------------------------------------

def _made_by_steps(document) -> set:
    from plexora.plugins.scimap.server import lineage

    out = set()
    for cell in document.get("cells") or []:
        for run in (cell.get("run"), (cell.get("run") or {}).get("previous")):
            if run:
                out |= lineage.columns_made(run)
        # Every result name its runs wrote (`cell["names"]`): a rerun with other settings leaves the earlier
        # column in the data, and that one is the step's own, never "already in the file".
        out |= {str(c) for c in (cell.get("names") or {}).values()}
    return out


def _spec_of(product) -> str | None:
    if isinstance(product, str):
        return product
    if isinstance(product, dict):
        return product.get("spec") or product.get("key")
    return None


def adoptable(document, work) -> list:
    """Results the imported file already holds that a step could use: `[{slot, name, role, label, basis,
    function}]`. Never a column this notebook's steps made, the image column or a sample column."""
    from plexora.plugins.scimap.server import embedding, tools

    if not (work or {}).get("exists"):
        return []
    columns = {c["name"]: c for c in work.get("columns") or [] if c.get("kind") == "category"}
    skip = _made_by_steps(document) | {work.get("image_column") or "imageid"} | set(tools.sample_columns(document))
    found = {}
    report = _ledger(work) or {}
    for result in report.get("results") or []:
        role = FUNCTION_ROLES.get(result.get("function") or "")
        for product in result.get("products") or []:
            kind, _, name = str(_spec_of(product) or "").partition(":")
            if role and kind == "obs" and name in columns and name not in skip:
                found[f"obs:{name}"] = {"role": role, "function": result.get("function"),
                                        "basis": f"SCIMAP Pro's record ({result.get('function')})"}
    for name in columns:
        if name in skip or f"obs:{name}" in found:
            continue
        role = next((r for pattern, r in NAME_ROLES if pattern.search(name)), None)
        if role and (columns[name].get("n") or 0) > 1:
            found[f"obs:{name}"] = {"role": role, "function": None, "basis": "the column's name"}
    try:
        embeddings = _cached("embeddings", work, lambda: embedding.catalogue(work).get("embeddings") or [])
    except Exception:  # noqa: BLE001
        embeddings = []
    made = {f"obsm:{k}" for k in _made_obsm(document)}
    for item in embeddings or []:
        slot = f"obsm:{item['key']}"
        # Only what reads as an embedding by its name (X_umap, umap_2, ...):
        # obsm also holds the reader's controls and the positions.
        named = str(item["key"]).startswith("X_") or embedding.label_of(item["key"]) != item["key"]
        if slot not in made and named and item["key"] not in NOT_ADOPTED_OBSM:
            found[slot] = {"role": "embedding", "function": None, "basis": f"obsm['{item['key']}']",
                           "label": item.get("label") or item["key"]}
    out = []
    for slot, entry in found.items():
        name = slot.partition(":")[2]
        label = entry.get("label") or f"{ROLE_WORDS.get(entry['role'], entry['role'])} ({name})"
        out.append({"slot": slot, "name": name, "label": label, **{k: v for k, v in entry.items() if k != "label"}})
    return out


def _made_obsm(document) -> set:
    out = set()
    for cell in document.get("cells") or []:
        for spec in (cell.get("run") or {}).get("outputs") or []:
            kind, _, name = str(spec).partition(":")
            if kind == "obsm":
                out.add(name)
    return out


def adopted(document, data_id=None) -> dict:
    """`{slot: entry}` adopted for a data object; a subset also keeps the main data's (its columns came
    from it)."""
    every = document.get("adopted") or {}
    out = dict(every.get(MAIN) or {})
    if data_id and data_id != MAIN:
        out.update(every.get(data_id) or {})
    return out


def adopted_roles(document, work, present) -> dict:
    """`{column: role}` of the adopted columns present in `work`, for `tools.column_roles`."""
    out = {}
    for slot, entry in adopted(document, (work or {}).get("data_id")).items():
        kind, _, name = slot.partition(":")
        if kind == "obs" and name in present and entry.get("role") in ADOPTABLE_ROLES:
            out[name] = entry["role"]
    return out


def adopted_inputs(document, cell) -> dict:
    """`{column: "the imported file"}` for the adopted columns a step's run read: run details say so."""
    from plexora.plugins.scimap.server import lineage

    taken = adopted(document, (cell.get("run") or {}).get("data_id"))
    names = {slot.partition(":")[2] for slot in taken}
    return {name: FROM_FILE for name in sorted(lineage.reads(cell) & names)}


# -- the card ---------------------------------------------------------------------------------------------------

def _pixel_size(work):
    sizes = {v for v in ((work or {}).get("pixel_size") or {}).values() if v} \
        if isinstance((work or {}).get("pixel_size"), dict) else set()
    return sizes.pop() if len(sizes) == 1 else None


def positions(work, mode=None, where=None) -> dict:
    """The positions row's facts: the recorded unit, its source, and the spacing check (`where`: the
    notebook's `keep.folder`)."""
    from plexora.plugins.scimap.server import facts

    unit = work.get("coordinates") or "px"
    pixel = _pixel_size(work)
    scale = work.get("microns_per_unit") or (1.0 if unit == "um" else pixel)
    spaced = _spacing(work, where)
    check = facts.plausibility(spaced, unit, scale, pixel_size=pixel, mode=mode)
    source = ("your change" if work.get("coordinates_by") == "user" else
              "the reader's record" if work.get("coordinates_from") == "reader" else
              "the image's pixels" if unit == "px" else "the reader")
    return {**check, "microns_per_unit": scale, "pixel_size": pixel, "source": source,
            "measured": (spaced or {}).get("measured"), "per_image": (spaced or {}).get("per_image") or {}}


def matrix_kinds(work) -> dict:
    """What each matrix holds: the reader's record, else what Prepare knows (`x_logged`)."""
    kinds = dict((work or {}).get("matrix") or {})
    if not kinds.get("X") and work.get("x_logged") is not None:
        kinds["X"] = "log" if work.get("x_logged") else ("counts" if work.get("raw_counts") else "intensity")
    return kinds


def _num(value) -> str:
    return f"{value:.3g}" if value < 100 else f"{value:,.0f}"


def build(document, work, mode=None) -> dict | None:
    """The card, or None before Prepare."""
    if not (work or {}).get("exists"):
        return None
    from plexora.plugins.scimap.server import tools, working

    rows = []
    n_cells = int(work.get("n_cells") or 0)
    images = work.get("images") or []
    note = f"in {len(images)} image" + ("s" if len(images) != 1 else "")
    if work.get("sample"):
        note += " · a random sample"
    rows.append({"key": "cells", "label": "Cells", "value": f"{n_cells:,}", "note": note, "state": "ok"})

    from plexora.plugins.scimap.server import keep

    from plexora.plugins.scimap.server import pieces

    where = positions(work, mode, keep.folder(document.get("id")))
    placed = not pieces.no_positions(work)
    unit = where["unit"]
    word = UNIT_WORDS.get(unit, "not recorded")
    low, high = where["band"]
    if where["state"] == "skip":
        note = where["why"]
    elif where["state"] == "ok" and unit == "um":
        note = f"cells {_num(where['spacing'])} µm apart (typical {low:g}–{high:g})"
    elif where["state"] == "ok":
        note = (f"cells {_num(where['spacing'])} px apart · {_num(where['spacing_um'])} µm at "
                f"{where['microns_per_unit']:g} µm/px")
    elif where["state"] == "unknown":
        note = f"cells {_num(where['spacing'])} px apart · no pixel size to check them against"
    else:
        note = where["why"]
    # WP29 (D12, QA-DATA-16, QA-R5-09): an image with no pixel size is asked for once, images in different
    # units are said, and cells without a position are counted.
    from plexora.plugins.scimap.server import units

    scale = work.get("spatial_scale") or units.scale(document, work)
    state = "check" if where["state"] == "check" else "ok"
    if scale.get("refuse"):
        note, state = scale["refuse"], "check"
    elif scale.get("convert"):
        note += " · each image converted to µm by its own pixel size"
    unplaced = units.unplaced(document, work)
    if unplaced:
        note += f" · {units.unplaced_text(unplaced)}"
    ask = units.ask_text(scale)
    if not placed:
        # A table without positions (owner, 2026-12-18): prepared for expression-only steps. No unit, pixel
        # size or pieces to ask about.
        ask = None
        rows.append({"key": "positions", "label": "Positions", "value": "none", "note": NO_POSITIONS,
                     "state": "ok", "source": where["source"]})
    else:
        rows.append({"key": "positions", "label": "Positions", "value": word, "note": note,
                     "state": state, "source": where["source"],
                     **({"ask": {"kind": "pixel_size", "images": scale.get("ask"), "text": ask}} if ask else {}),
                     **({"unplaced": unplaced} if unplaced else {}),
                     "action": {"kind": "unit", "label": "Change"}})
    if ask or (placed and scale.get("refuse")):
        where = {**where, "ask": {"images": scale.get("ask") or [], "text": ask or scale["refuse"]}}

    kinds = matrix_kinds(work)
    read = kinds.get("X")
    if read == "counts":
        note = "the Normalise step scales them"
    elif read == "log" and kinds.get("raw") == "intensity":
        note = "log1p of the intensities · the originals stay in raw"
    elif read == "log":
        note = "log-transformed"
    elif read == "intensity":
        note = "each step logs them as it reads"
    else:
        note = "not recorded by the reader"
    imported = any((c or {}).get("function") == "io.readIntensityTable" for c in work.get("calls") or ())
    rows.append({"key": "values", "label": "Values", "value": KIND_WORDS.get(read, "unknown"), "note": note,
                 "state": "ok", "kinds": kinds,
                 "action": {"kind": "setup", "step": "preprocess", "label": "Change"} if imported else None})

    markers = [str(m) for m in work.get("markers") or ()]
    controls = work.get("controls") or {}
    st = str(mode or "").startswith("st-")
    listed = []
    def count(word):
        return f"{len(markers):,} {word}" + ("" if len(markers) == 1 else "s")

    stray = tools.controls_in_matrix({**work, "data_mode": mode}) if st else []
    features_state, features_action = "ok", None
    if st and stray:
        # INTERPRETATION-R5-03, UX-R5-08: read from the file's feature names with SCIMAP Pro's control rule,
        # never from the Prepare record alone (a file prepared before the readers set controls aside).
        genes = [m for m in markers if m not in set(stray)]
        value = f"{len(genes):,} gene" + ("" if len(genes) == 1 else "s")
        note = (f"{len(stray):,} control probe{'s are' if len(stray) != 1 else ' is'} still analysed as genes"
                " · Prepare again to set them aside")
        listed = [{"title": "Control probes, still in the data", "names": stray}]
        features_state, features_action = "check", {"kind": "prepare_again", "label": "Prepare again"}
    elif st:
        value = count("gene")
        note = (f"{controls['n']:,} control probes set aside for quality checks" if controls.get("n")
                else "no control probes")
        listed = [{"title": "Control probes, set aside", "names": controls.get("names") or []}] if controls else []
    else:
        value = count("marker" if mode == "imaging" else "feature")
        parts = []
        # Set aside by Prepare (DNA, AF, background), kept as metadata; or still among the markers.
        aside = work.get("stains_left_out") or []
        stains = working.non_marker_channels(markers) if mode == "imaging" else []
        if aside:
            parts.append(f"{len(aside)} stain{'s' if len(aside) != 1 else ''} left out")
            listed.append({"title": "Stains and background, left out (kept as metadata)", "names": aside})
        if stains:
            parts.append(f"{len(stains)} " + ("is a stain" if len(stains) == 1 else "are stains") + ", not markers")
            listed.append({"title": "Stains and background, not markers", "names": stains})
        # One value in every cell: separates no cells (S20's CD20, all zero). Named, with Leave out.
        constant = {m: t for m, t in (work.get("constant_markers") or {}).items() if m in set(markers)}
        if constant:
            names = sorted(constant)
            n_tables = len(work.get("sources") or ()) or 1
            scope = "" if all(len(t) >= n_tables for t in constant.values()) else " of some images"
            parts.insert(0, f"{_names_run(names)} {'has' if len(names) == 1 else 'have'} one value in every cell{scope}")
            listed.append({"title": "One value in every cell", "names": names})
            features_state = "check"
            features_action = {"kind": "leave_out", "markers": names, "label": "Leave out"}
        by_you = work.get("markers_left_out") or []
        if by_you:
            parts.append(f"{len(by_you)} left out by you")
            listed.append({"title": "Left out by you (kept as metadata)", "names": by_you})
        dropped = work.get("markers_dropped") or []
        if dropped:
            parts.append(f"{len(dropped)} left out when joining")
            listed.append({"title": "Left out when joining (not in every table)", "names": dropped})
        # Names matched across the tables (panel.py): written differently by themselves, by the scientist otherwise.
        matched = work.get("matched") or []
        renamed = work.get("renamed") or {}
        if matched or renamed:
            pairs = [f"{old} → {new}" for old, new in renamed.items()] or \
                [f"{', '.join(m['names'])} → {m['to']}" for m in matched]
            parts.append(f"{len(pairs)} renamed or matched across tables")
            listed.append({"title": "Renamed or matched across tables", "names": pairs})
        note = " · ".join(parts)
    rows.append({"key": "features", "label": "Features", "value": value, "note": note, "state": features_state,
                 "lists": listed, "action": features_action or ({"kind": "show", "label": "Show"} if listed else None),
                 **({"controls_in_matrix": len(stray)} if stray else {})})

    # What reading changed to read the tables at all (working.reader_copy and the readers): a blank column
    # name named, text among a marker's numbers read as missing, cells numbered for want of a cell ID.
    notes = [str(n) for n in work.get("read_notes") or ()]
    if notes:
        missing = [n for n in notes if "read as missing" in n]
        rows.append({"key": "reading", "label": "Reading", "value": f"{len(notes)} change" + ("" if len(notes) == 1 else "s"),
                     "note": notes[0] if len(notes) == 1 else (f"{len(missing)} column{'s' if len(missing) != 1 else ''} "
                                                                "with values read as missing" if missing else notes[0]),
                     "state": "check" if missing else "ok",
                     "lists": [{"title": "What reading changed", "names": notes}],
                     "action": {"kind": "show", "label": "Show"}})

    candidates = adoptable(document, work)
    taken = adopted(document)
    if candidates or taken:
        shown = [c for c in candidates] or [{"slot": s, **e} for s, e in taken.items()]
        words = list(dict.fromkeys(_short(c) for c in shown))
        using = bool(taken) and all(c["slot"] in taken for c in candidates)
        rows.append({"key": "existing", "label": "Already in the file", "value": " · ".join(words[:4]),
                     "note": ("in use" if using else "not used until you say so"), "state": "ok",
                     "candidates": candidates, "adopted": sorted(taken),
                     "action": {"kind": "unadopt", "label": "Stop using"} if using
                     else {"kind": "adopt", "label": "Use these"}})

    # The tissue pieces (pieces.py): asked here, before any step measures an image (owner, 2026-12-11). Not
    # without positions: the Positions row says the spatial steps are off.
    try:
        found = pieces.prepared(document, work) if placed else None
    except Exception:  # noqa: BLE001 -- the card stands without the row
        found = None
    if found and found.get("skipped"):
        rows.append({"key": "pieces", "label": "Tissue pieces", "value": "not checked", "note": found["skipped"],
                     "state": "ok"})
    elif found:
        multi = found["multi"]
        if not multi:
            value, note = "one per image", "no image holds separate pieces of tissue"
        else:
            k = len(multi)
            value = f"{k:,} image{'' if k == 1 else 's'} hold{'s' if k == 1 else ''} more than one"
            words = {"separate": "separate samples", "same": "pieces of one sample", "one": "not separate"}
            said = sorted({words[v] for v in found["answers"].values()})
            if found["missing"]:
                note = "say what they are before Check quality"
            elif found["answers_pending"]:
                note = " · ".join(said) + " · not applied yet"
            else:
                note = " · ".join(said)
        state = "check" if multi and (found["missing"] or found["answers_pending"]) else "ok"
        rows.append({"key": "pieces", "label": "Tissue pieces", "value": value, "note": note, "state": state,
                     "pieces": found,
                     "action": {"kind": "pieces", "label": "Answer" if found["missing"] else "Show"}
                     if multi else None})

    columns = tools.sample_columns(document)
    rows.append({"key": "samples", "label": "Samples",
                 "value": ", ".join(columns) if columns else "none declared",
                 "note": "" if columns else "add later for comparisons", "state": "ok",
                 "action": {"kind": "samples", "label": "Edit" if columns else "Add"}})

    signature = _signature(work, where, kinds, markers, controls, taken)
    said = document.get("data_card") or {}
    picture = _picture(work) if where["state"] == "check" else None
    return {"rows": rows, "positions": {**where, "picture": picture}, "signature": signature,
            "confirmed": said.get("signature") == signature, "confirmed_at": said.get("at"),
            "checks": sum(1 for r in rows if r["state"] == "check")}


def _short(candidate) -> str:
    if candidate.get("role") == "embedding":
        return candidate.get("label") or candidate["name"]
    return ROLE_WORDS.get(candidate.get("role"), candidate.get("role") or "")


def _signature(work, where, kinds, markers, controls, taken) -> str:
    body = [work.get("prepared_at"), where.get("unit"), work.get("coordinates_by"), int(work.get("n_cells") or 0),
            kinds, len(markers), (controls or {}).get("n"), sorted(taken)]
    # The tissue pieces as applied: a split after confirming is confirmed again.
    answers = ((work or {}).get("pieces") or {}).get("answers") or {}
    if answers:
        body.append(sorted(answers.items()))
    return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


# -- what the person does ---------------------------------------------------------------------------------------

def act(notebook_id, body) -> dict:
    """`{action: confirm | unit | adopt | unadopt | leave_out, unit?, slots?, markers?}`; returns the notebook's
    view."""
    from plexora.plugins.scimap.server import notebooks, store

    body = body or {}
    action = body.get("action")
    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    if action == "confirm":
        from plexora.plugins.scimap.server import pieces

        blocked = pieces.blocked(document, work)
        if blocked:
            raise RunError("invalid_input", blocked)
        card = build(document, work, work.get("data_mode"))
        signature = (card or {}).get("signature")

        def change(doc):
            # The matrix kinds confirmed: D7 makes a log layer for clustering
            # only from raw values the person confirmed (tools.raw_confirmed).
            doc["data_card"] = {"signature": signature, "at": time.time(), "kinds": matrix_kinds(work)}
        store.mutate(notebook_id, change)
    elif action == "unit":
        unit = body.get("unit")
        if unit not in UNIT_WORDS:
            raise RunError("invalid_input", "The positions are in micrometres (um) or pixels (px).")

        def change(doc):
            record = doc.setdefault("working", {})
            record.update(coordinates=unit, coordinates_by="user")
            if unit == "um":
                record["microns_per_unit"] = 1.0
            else:
                record.pop("microns_per_unit", None)
            # The data-type menu's correction would say otherwise: one answer.
            (doc.get("data_type") or {}).pop("coordinate_unit", None)
        store.mutate(notebook_id, change)
    elif action in ("adopt", "unadopt"):
        _adopt(notebook_id, document, work, body.get("slots"), on=action == "adopt")
    elif action == "leave_out":
        # Markers left out of the analysis (kept as metadata) by the next Prepare: the page prepares again.
        names = [str(m) for m in body.get("markers") or () if str(m) in set(work.get("markers") or ())]
        if not names:
            raise RunError("invalid_input", "Name the markers to leave out.")

        def change(doc):
            cell = next((c for c in doc.get("cells") or [] if c["tool"] == "prepare"), None)
            if cell is not None:
                params = cell.setdefault("params", {})
                params["leave_out"] = sorted(set(params.get("leave_out") or ()) | set(names))
        store.mutate(notebook_id, change)
    else:
        raise RunError("invalid_input", f"Unknown action {action!r}.")
    return notebooks.view(notebook_id)


def _adopt(notebook_id, document, work, slots, *, on):
    from plexora.plugins.scimap.server import store, working

    candidates = {c["slot"]: c for c in adoptable(document, work)}
    chosen = list(slots) if slots else list(candidates)
    unknown = [s for s in chosen if on and s not in candidates]
    if unknown:
        raise RunError("invalid_input", f"The file holds no result {unknown[0]!r} to use.")
    now = time.time()

    def change(doc):
        every = doc.setdefault("adopted", {})
        mine = every.setdefault(MAIN, {})
        for slot in chosen:
            if on:
                c = candidates[slot]
                mine[slot] = {"role": c["role"], "name": c["name"], "label": c["label"], "from": FROM_FILE,
                              "function": c.get("function"), "basis": c.get("basis"), "at": now}
            else:
                mine.pop(slot, None)
    store.mutate(notebook_id, change)
    # The file's own record says so too (never the person's own file, in place).
    if work.get("mode") != "in_place":
        taken = adopted(store.load(notebook_id))
        try:
            with working.writing(work["path"]):
                working.update_record(work["path"], adopted={s: {"role": e["role"], "from": FROM_FILE}
                                                             for s, e in taken.items()})
        except Exception:  # noqa: BLE001 -- the notebook holds the adoption; the file's note is a courtesy
            pass


__all__ = ["ADOPTABLE_ROLES", "FROM_FILE", "act", "adoptable", "adopted", "adopted_inputs", "adopted_roles",
           "build", "matrix_kinds", "positions"]
