"""What a notebook does: its edits, its runs, and how its steps relate.

The routes and the agent capabilities both call these functions, so a button
and an agent's call change a notebook in exactly the same way.

A step's state is derived, never typed in: queued or running while it has a
job in the runner; otherwise its last run's status, unless something it read
has changed since ("Input changed"), which is said with the reason and never
acted on without the user. A step whose result another step reads keeps
working as it was when that step ran; nothing reruns by itself.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import secrets
import threading
import time

from plexora.plugins.scimap.server import (
    commit, context as ctx, edits, figures, install, lexicon, licence, lineage, markernames, modes, overlay, pseudo, resultpairs,
    results, runner, store, summaries, tissueshare, tools, units, usage, versions, views, working)
from plexora.plugins.scimap.server.adapter import RunError


def _version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


#: The shape of a cached result summary; a change here recomputes old ones.
SUMMARY_VERSION = 80  # 80: a zone, patches, hotspots that meet and a share of the tissue set against chance inside images are told as seen, without a p; 77: a pair against chance inside images is told without its p, an adjusted Association says a corrected p, a log-rank p says how it was counted; 76: no p over the cells of one image or under three patients, the chance model said with a pair; 75: Cell types from gates says how many cells have no type and why; 48: Cell-cell interaction names two different types first; 47: Check these by cell type, and the types a step counted as 0 whose gate failed; 46: a step's reach is said in µm where the pixel size is known; 45: Cell-cell interaction and Boundaries say in how much of the tissue or the edge, Hotspots, Proximity score and Cell aggregates how much of it their places cover; 44: Normalize says what the cells held before scaling, PCA & neighbors whether a component follows the counts per cell; 43: Batch correction reads its mixing against shuffled images and names the cell type that lost the most; 41: a comparison leads with what passes, Mixed model names only that and says the rest as notes; 38: Cell composition and Marker expression between two regions read across patients; 36: Cell aggregates counts its patches, against chance and across patients; 35: Find markers says which groups' markers hold across patients; 34: Spatially variable genes ranked by strength, counted against the control probes and tested across patients; 33: Proximity score says whether its zone is more than chance; 32: Distance gradients leads with a trend tested across the patients, inside the cells that carry the marker; 31: Hotspots says where several are concentrated together and whether they meet more than by chance; 30: Boundaries around one region say who stands at its edge, tested across patients; 29: small images still name the pair the test across them reads, and a pair left out of some images says so; Spatial distance names two different types, how many images agree, and the pairs its test across images finds; 27: neighborhoods counted by patient when one has several images, and those most of whose cells come from one named in the notes; 25: Cell polarization over several images leads with a pair that passes its test across them, names the markers that point one way whatever the neighbor, and counts the markers that share one direction; 23: over several images the polarization headline leads with a pair tested in the most images, "in 1 of 4 images" when not all, and in how many its adjusted p passed; 22: Cell polarization names the cell types it never tested in its notes (3 named, the rest counted); 21: the share of labels a neighbor decided is said on Cell types only, compact ("32 cells (<0.1%) labelled partly from their neighbors (spill 32)"), never on the spatial steps after it; 20: Find markers carries `hidden` and `prevalence` for the page-drawn Top markers view; 19: distance headline and "In your result" leave out an image's pair under 20 cells of the target kind ("N pairs left out: ..."), its distances written out ("8,780 px", never "8.78e+03"); 18: numbered compare groups said with their column ("dead = 1"); the heatmap tip names the values its means read, in the plot note's words; batch "Image mixing rose: 3.26 → 5.94 (12 = fully mixed)"; a kind with itself "cluster 2 cells next to each other"; SVG says no clear pattern when no feature passes SCIMAP Pro's adjusted p < 0.05; 17: result-text audit -- "In your result" names labels with their column ("cluster 7"), ratios under 1 said as "0.77x", never "1.3x less"; spatially variable features ranked by their median over images; distance says when no pair sits farther than chance; "Looks fine" never under a warning; the top-marker note says its 1.5x rule; 16:headlines name groups by their column ("cluster 7") and never say a column key; hotspots, boundary, aggregates, gradients, proximity, fold change, distance, markers and quality headlines in one or two sentences, method and caveats as notes; readable neighborhood names; 15: interaction headline in one sentence, its caveats as notes; batch says "the Harmony-corrected values", not the key; 14: Check these sums the negative-parent "(likely)" calls by type (WP37e); 13: numbers for "In your result" (PCA, Normalize, UMAP colour groups, region target; WP19); 12: Check these under Cell types, neighbor-decided labels on spatial steps (WP36); 11: compare without a fold against the pseudocount, composition by condition and per mm² (WP33); 10: near duplicates, domain enrichment, SVG within (WP32); 9: distance kinds floor, region bars, pooled names, ranks-only p (WP31); 8: interaction kinds, avoidance, unit (WP25); 7: clustering warnings (QA-R5-08); 6: per-image quality, image check, clusters by image; 5: A7 headlines


def software() -> dict:
    return {"scimappro": _version("scimappro"), "plexora": _version("plexora"),
            "anndata": _version("anndata"), "numba": _version("numba"),
            "python": platform.python_version()}


# -- creating and reading -------------------------------------------------


def create(kind, ref, title=None, workflow_mode=None, data=None) -> dict:
    """A new notebook. Made from the page it asks Guided or Custom first
    (`workflow_mode` None); an agent's starts Custom.

    `data` answers "This data already has a working file" when another
    notebook uses it (owner D1): "copy" copies it now, with a fresh bridge
    id; "same" shares it; "ask" leaves the question for the page
    (`data_choice`, answered by op `choose_data`). None keeps the old rule
    (share), for callers that predate the question."""
    from plexora.plugins.scimap.server import workflow

    context = ctx.resolve(kind, ref)
    folder = ctx.default_results_dir(context)
    document = {"title": title or _default_title(context), "context": context,
                "results_dir": folder, "working": None, "cells": [],
                "workflow": {**workflow.new_notebook(), "mode": workflow_mode}}
    attach_working(document, data)
    if not title:
        # Unique among the notebooks on the same data too, so the copy-or-same
        # question and the notebook menu can tell them apart (UX-R5-09).
        document["title"] = _default_title(context, _titles_on(document))
    document["cells"].append(_new_cell("prepare"))
    made = store.create(document)
    usage.use("notebook.book.create")
    if (made.get("working") or {}).get("shared") and not made.get("data_choice"):
        if adopt_prepare(made["id"]):
            made = store.load(made["id"])
    return made


def attach_working(document, data=None) -> None:
    """The working file a new (or imported) notebook starts on: the context's
    own when it exists, asked, copied or shared as `data` says (owner D1)."""
    from pathlib import Path

    from plexora.plugins.scimap.server import sharing

    context, folder = document["context"], document["results_dir"]
    path, _mode = working.target(context, folder)
    users = []
    if path and Path(path).is_file() and (_mode == "in_place" or sharing.from_here(path)):
        # Never a file another library prepared in the same folder: every step here would write into it.
        document["working"] = {"path": path, "file": Path(path).name,
                               "results_dir": folder, "mode": _mode, "reused": True}
        users = sharing.users(path, context_id=context["id"])
        if users and data == "ask":
            # Nothing is used until the page has the answer.
            document["data_choice"] = {"file": Path(path).name, "size": sharing.size_of(path),
                                       "notebooks": [u["title"] for u in users]}
        elif users and data == sharing.COPY:
            document["working"] = sharing.copy_working(document)
        elif users:
            document["working"]["shared"] = True


def choose_data(notebook_id, choice) -> dict:
    """The page's answer to "This data already has a working file": copy it
    now (fresh bridge id, owner D1) or use the same file."""
    from plexora.plugins.scimap.server import sharing

    if choice not in (sharing.COPY, sharing.SAME):
        raise RunError("invalid_input", "Choose Make a copy of the data or Use the same data.")
    document = store.load(notebook_id)
    if not document.get("data_choice"):
        return view(notebook_id)
    record = sharing.copy_working(document) if choice == sharing.COPY else \
        {**(document.get("working") or {}), "shared": True}

    def change(doc):
        doc["working"] = record
        doc.pop("data_choice", None)
        _rebind(doc, record)
    store.mutate(notebook_id, change)
    if choice == sharing.SAME:
        adopt_prepare(notebook_id)
    return view(notebook_id)


def adopt_prepare(notebook_id) -> dict | None:
    """"Use the same data" adopts the file as it is prepared (UX-R5-11): the
    notebook's Prepare step is done with the settings and record of the
    notebook that prepared it, so it opens on its steps, and the shared file
    is never prepared again behind the other notebook's back. Returns the
    adopted run, or None when no notebook on the file has prepared it."""
    import copy

    from plexora.plugins.scimap.server import sharing

    document = store.load(notebook_id)
    path = (document.get("working") or {}).get("path")
    mine = next((c for c in document.get("cells") or [] if c.get("tool") == "prepare"), None)
    if not path or mine is None or (mine.get("run") or {}).get("status") == "done":
        return None
    real = os.path.realpath(path)
    source = None
    for other in sharing.users(path, skip=notebook_id, context_id=(document.get("context") or {}).get("id")):
        for cell in other["document"].get("cells") or []:
            run = lineage.shown_run(cell) if cell.get("tool") == "prepare" else None
            made = (run or {}).get("working") or {}
            if run and made.get("path") and os.path.realpath(made["path"]) == real:
                source = (other, cell, run)
                break
        if source:
            break
    if source is None:
        return None
    other, theirs, run = source
    adopted = {k: copy.deepcopy(v) for k, v in run.items() if k not in ("previous", "job_id")}
    adopted.update(run_id="run_" + secrets.token_hex(6), cell_id=mine["id"], version=1, parent=None,
                   adopted={"notebook": other["title"], "notebook_id": other["id"], "run_id": run["run_id"]})
    store.put_run(notebook_id, adopted)

    def change(doc):
        cell = _find(doc, mine["id"])
        if (cell.get("run") or {}).get("status") == "done":
            return
        cell["run"] = adopted
        cell["params"] = dict(theirs.get("params") or {})
        cell["collapsed"] = True
        made = dict(adopted.get("working") or {})
        valid = made.pop("valid_data", None)
        doc["working"] = {**(doc.get("working") or {}), **made, "shared": True}
        _register_valid(doc, valid)
    store.mutate(notebook_id, change)
    return adopted


def _rebind(doc, record):
    from plexora.plugins.scimap.server import sharing

    copied = record.get("copied_from") or {}
    sharing.rebind(doc, copied.get("workspace_from"), copied.get("workspace"))


def own_copy(notebook_id) -> dict:
    """Make this notebook's own copy of a shared working file (the action when
    another notebook changed what this one read, BEGINNER-R4-03): the file as
    it is now, with a fresh bridge id; the other notebooks keep the original."""
    from plexora.plugins.scimap.server import sharing

    document = store.load(notebook_id)
    if not (document.get("working") or {}).get("path"):
        raise RunError("invalid_input", "Prepare the data first.")
    if any(_busy(notebook_id, c) for c in document["cells"]):
        raise RunError("invalid_input", "Wait for the running steps to finish first.")
    record = sharing.copy_working(document, why="own_copy")

    def change(doc):
        doc["working"] = record
        _rebind(doc, record)
    store.mutate(notebook_id, change)
    return view(notebook_id)


def _titles_on(document) -> set:
    """The titles of the other notebooks on this notebook's working file."""
    from plexora.plugins.scimap.server import sharing

    path = (document.get("working") or {}).get("path")
    return {u["title"] for u in sharing.users(path)} if path else set()


def _default_title(context, taken=()):
    existing = {n["title"] for n in store.list_all()
                if (n.get("context") or {}).get("id") == context["id"]} | set(taken)
    base = "Analysis" if context["kind"] == "project" else "Dataset analysis"
    title, i = base, 2
    while title in existing:
        title, i = f"{base} {i}", i + 1
    return title


#: Settings a new step starts with that differ from the field's default. The
#: default stays what steps made before kept, so their reruns do not change.
NEW_STEP_PARAMS = {"quality": {"edge": True},
                   # D7: clustering reads log expression; with no log layer and
                   # raw values the data card confirmed, it makes one first.
                   "cluster": {"on_log": True},
                   # A7: distances against the label-shuffle expectation.
                   # The share of cells near another type, for Compare groups (`reach`).
                   "distance": {"shuffles": 20, "reach": 20},
                   # Strict rules (the marker-graph engine with workflow=); a step saved before keeps the classic one.
                   "celltypes": {"engine": "strict"}}


def _new_cell(tool_id, params=None):
    params = {**NEW_STEP_PARAMS.get(tool_id, {}), **dict(params or {})}
    return {"id": store.new_cell_id(), "tool": tool_id, "params": params,
            "collapsed": False, "run": None, "stale": None, "job_id": None,
            "created_at": time.time()}


def for_context(kind, ref) -> list:
    return [n for n in store.list_all() if (n.get("context") or {}).get("kind") == kind
            and (n.get("context") or {}).get("id") == ref]


def work_of(document, data_id=None) -> dict:
    """The working file as the page and the tools see it: the record Prepare
    left, plus what the file holds now. `exists` False before Prepare.

    `data_id` names one of the notebook's data objects (`data_list`): a
    subset is read from its own file, with the main file's record (its
    columns' roles, its coordinates) carried over."""
    record = dict(document.get("working") or {})
    if data_id and data_id != MAIN:
        obj = data_object(document, data_id)
        if obj is None or not record.get("path") or not obj.get("path"):
            # No file yet (an imported notebook's subset before its step runs).
            return {"exists": False, "missing": True, "data_id": data_id}
        from pathlib import Path

        source = data_object(document, obj.get("source")) or {}
        # WP36: what the subset kept, and from how many cells, so a step on it can give both counts.
        record = {**record, "path": obj["path"], "file": Path(obj["path"]).name,
                  "data_id": data_id, "data_name": obj.get("name"), "data_where": obj.get("where"),
                  "data_from_cells": source.get("n_cells")}
    path = record.get("path")
    if not path:
        return {"exists": False}
    from plexora.plugins.scimap.server import keep

    info = working.describe(path, image_column=record.get("image_column"), keep=keep.folder(document.get("id")))
    if not info.get("exists"):
        return {**record, "exists": False, "missing": True}
    if not record.get("image_column"):
        record.setdefault("image_column", working.IMAGE_COLUMN)
        record.setdefault("x_column", working.X_COLUMN)
        record.setdefault("y_column", working.Y_COLUMN)
    work = {**record, **info}
    # Prepare's look for tissue pieces (pieces.detect) is its own bookkeeping, asked about on its card: never a
    # column to colour by, group by or pick.
    from plexora.plugins.scimap.server import pieces as _pieces

    hidden = set(_pieces.columns(_pieces.FOUND))
    hidden |= tools.join_copy(work)  # the image again: listed as a phenotype beside the cell types
    if hidden & {c.get("name") for c in work.get("columns") or []}:
        work["columns"] = [c for c in work["columns"] if c.get("name") not in hidden]
    work = _notebook_colors(document, work)
    from plexora.plugins.scimap.server import regionstep

    work = regionstep.hide_ids(document, work)
    work = _inherit_colors(document, work)
    work = _column_names(document, work, data_id or MAIN)
    # The kind of data (imaging, single-cell RNA, spots, bins) and the unit of
    # its coordinates: which matrix a step reads, what a radius is in.
    facts_ = modes.work_facts(document, work)
    if data_id and data_id != MAIN:
        # A subset is the same tissue: what its own file does not say of the coordinates (their unit, the pixel
        # size) is what the data it came from said, or its distances fell back to pixels.
        facts_ = {k: v for k, v in facts_.items() if v is not None or record.get(k) is None}
    work = {**work, **facts_}
    # The markers a step leaves out by default: nuclear stains by their whole name, on imaging only
    # (BEGINNER-R5-07: DNAAF1 is a gene). The page reads this list rather than a pattern of its own.
    work["stains"] = [str(m) for m in work.get("markers") or () if tools.is_stain(m, work)]
    # The unit a radius is entered in, image by image (WP29): µm, px, converted per image, or asked for.
    try:
        work["spatial_scale"] = units.scale(document, work)
    except Exception:  # noqa: BLE001 -- the steps then read the coordinates as they are
        work["spatial_scale"] = None
    return work


#: Whether opening a notebook's page reads its working file in the background (`warm_open`). None: yes,
#: except in a test run, whose temporary folders such a thread could outlive and write into.
WARM_OPEN = None
_warming: dict = {}
_warming_lock = threading.Lock()


def warm_open(notebook_id):
    """Read what the page's first view needs -- the working file's description and colours, SCIMAP Pro's
    reading of it, the cells' spacing -- on a thread of its own while the page loads, so the view finds it
    in memory (or on disk, `keep`). One thread per notebook at a time; returns it, or None when off."""
    import sys

    allowed = WARM_OPEN if WARM_OPEN is not None else not (
        "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"))
    if not allowed or not store.valid_id(notebook_id):
        return None
    with _warming_lock:
        running = _warming.get(notebook_id)
        if running is not None and running.is_alive():
            return running
        thread = threading.Thread(target=_warm_work, args=(notebook_id,), name=f"scimap-open-{notebook_id}",
                                  daemon=True)
        _warming[notebook_id] = thread
    thread.start()
    return thread


def join_warm(timeout=60.0) -> None:
    """Wait for every `warm_open` thread (a test that turned them on, before its folders go)."""
    with _warming_lock:
        threads = list(_warming.values())
    for thread in threads:
        thread.join(timeout)


def _warm_work(notebook_id) -> None:
    import logging

    try:
        from plexora.plugins.scimap.server import datacard, keep

        document = store.load(notebook_id)
        work = work_of(document)
        if work.get("exists"):
            datacard._spacing(work, keep.folder(notebook_id))
        # The bridge the opening view's outside-write check asks (its import: a quarter second, once).
        commit._bridge()
    except Exception:  # noqa: BLE001 -- an optimisation: the view reads whatever this did not
        logging.getLogger(__name__).debug("warming notebook %s", notebook_id, exc_info=True)
    finally:
        with _warming_lock:
            if _warming.get(notebook_id) is threading.current_thread():
                _warming.pop(notebook_id, None)


def _notebook_colors(document, work) -> dict:
    """Every label column in the notebook's own colours (WP35,
    INTERPRETATION-R5-06): one map per column, kept with the notebook, so a
    category has one colour in every step, data object and download, and a new
    category takes a free colour, never one another category has. The working
    file is not written."""
    from plexora.plugins.scimap.server import palette

    columns = [c for c in work.get("columns") or [] if c.get("kind") == "category"]
    if not columns:
        return work
    try:
        mapped = palette.settle(document.get("id"), columns)
    except Exception:  # noqa: BLE001 -- the file's own colours stand
        return work
    out = []
    for column in work.get("columns") or []:
        colors = mapped.get(column.get("name")) if column.get("kind") == "category" else None
        out.append({**column, "colors": {**(column.get("colors") or {}), **colors}} if colors else column)
    return {**work, "columns": out}


def _column_colors(work, column) -> dict | None:
    """One label column's colours as the notebook keeps them (WP35)."""
    for info in work.get("columns") or ():
        if info.get("name") == column and info.get("kind") == "category":
            return dict(info.get("colors") or {}) or None
    return None


def _roi_colors(document) -> dict:
    """`{column: {category: color}}` of the columns the ROIs steps wrote: an ROI category's color as it was drawn,
    and greys for the cells in none."""
    from plexora.plugins.scimap.server import regions

    out = {}
    for cell in document.get("cells") or ():
        if cell.get("tool") != "regions":
            continue
        effective = (_shown_run(cell) or {}).get("effective") or {}
        used = effective.get("regions") or {}
        colors = used.get("colors")
        label = effective.get("label")
        for name in (*(used.get("columns") or (label,)), *(used.get("added") or {}).values(),
                     used.get("qc_column") or f"{label}_qc") if colors and label else ():
            out[name] = {regions.OUTSIDE: "#AEB6C2", regions.NO_REGIONS: "#DCE1E8", **colors}
    return out


def _inherit_colors(document, work) -> dict:
    """A column written by Name groups keeps the colours of the groups it was
    named from (PRINCIPLES-11): a named or merged group takes the colour of the
    first group it was made of, an unnamed group keeps its own, and a colour a
    person picked for a named group stands. Without this
    every colour is reassigned by the new names' order. The page's swatches,
    the views (`customColors`) and the overlay (`palette.inherit`) all read it;
    the working file is not written."""
    from plexora.plugins.scimap.server import palette

    columns = work.get("columns") or []
    by_name = {c.get("name"): c for c in columns if c.get("kind") == "category"}
    changed = False
    for name, colors in _roi_colors(document).items():
        target = by_name.get(name)
        if not target:
            continue
        chosen = palette.picked(document.get("id")).get(name) or {}
        derived = {c: colors[c] for c in map(str, target.get("categories") or ()) if c in colors and c not in chosen}
        if derived:
            if not changed:
                columns = [dict(c) for c in columns]
                by_name.update({c.get("name"): c for c in columns if c.get("kind") == "category"})
                changed = True
            by_name[name]["colors"] = {**(by_name[name].get("colors") or {}), **derived}
            palette.inherit(work.get("path"), name, by_name[name]["colors"])
    for cell in document.get("cells") or ():
        if cell.get("tool") != "name_groups":
            continue
        run = _shown_run(cell)
        kwargs = ((run or {}).get("effective") or {}).get("kwargs") or {}
        target, source = by_name.get(kwargs.get("toColumn")), by_name.get(kwargs.get("fromColumn"))
        if not target or not source or not source.get("colors"):
            continue
        made_of = {str(new): [str(o) for o in olds] for new, olds in (kwargs.get("rename") or {}).items()}
        old_colors = source["colors"]
        derived = {}
        for category in target.get("categories") or ():
            olds = [o for o in (made_of.get(category) or [category]) if o in old_colors]
            if not olds:
                derived = None
                break
            derived[category] = old_colors[olds[0]]
        if not derived:
            continue
        chosen = palette.picked(document.get("id")).get(target["name"]) or {}
        derived.update({c: v for c, v in chosen.items() if c in derived})
        if not changed:
            columns = [dict(c) for c in columns]
            by_name.update({c.get("name"): c for c in columns if c.get("kind") == "category"})
            changed = True
        by_name[target["name"]].update(colors=derived, colors_from=source["name"])
        palette.inherit(work.get("path"), target["name"], derived)
    for cell in document.get("cells") or () if changed else ():
        # The patches and the zone of a column named from another: in the colors its groups have now.
        eff = (_shown_run(cell) or {}).get("effective") or {}
        source = by_name.get((eff.get("inputs") or {}).get("source"))
        if cell.get("tool") not in ("aggregates", "proximity") or not (source or {}).get("colors_from"):
            continue
        for name in (eff.get("label"), f"{eff.get('label')}_zone"):
            kin = palette.kin((by_name.get(name) or {}).get("categories") or (), [source], {source["name"]: source["colors"]})
            if kin:
                kin.update({c: v for c, v in (palette.picked(document.get("id")).get(name) or {}).items() if c in kin})
                by_name[name].update(colors=kin, colors_from=source["name"])
                palette.inherit(work.get("path"), name, kin)
    return {**work, "columns": columns} if changed else work


#: The id of the data Prepare made: every cell of every image.
MAIN = "main"


def data_list(document) -> list:
    """The notebook's data objects: the prepared data (`main`) first, then
    each subset a Subset step made. A notebook from before data objects has
    only `main`, made from its working record."""
    record = document.get("working") or {}
    main = {"id": MAIN, "name": "All cells", "kind": "main", "path": record.get("path"),
            "saved": True, "source": None, "n_cells": record.get("n_cells")}
    stored = [d for d in document.get("data") or [] if isinstance(d, dict) and d.get("id") != MAIN]
    for entry in document.get("data") or []:
        if isinstance(entry, dict) and entry.get("id") == MAIN:
            main = {**main, **{k: v for k, v in entry.items() if k in ("name", "n_cells")}}
    return [main, *stored]


def data_object(document, data_id) -> dict | None:
    for entry in data_list(document):
        if entry["id"] == (data_id or MAIN):
            return entry
    return None


def off_removed(document) -> str | None:
    """New steps moved off the cells a removed Subset step kept, to the cells it was cut from: the data they start on
    now, None where nothing moved. Whoever removes the step (the page, the assistant): a new step on a removed
    step's data read cells no step on the page made."""
    there = {c["id"] for c in document["cells"]}
    at, to = document.get("data_current") or MAIN, None
    while at != MAIN:
        held = data_object(document, at) or {}
        source = held.get("source") or MAIN
        if held.get("cell_id") and held["cell_id"] not in there:
            to = source
        at = source
    if to:
        document["data_current"] = to
    return to


def data_id_of(document, cell_or_id) -> str:
    """The data a step works on. A step whose data was removed keeps asking
    for it (its run refuses with the reason) rather than moving silently to
    all cells."""
    cell = cell_or_id if isinstance(cell_or_id, dict) else next(
        (c for c in document.get("cells") or [] if c["id"] == cell_or_id), None)
    return (cell or {}).get("data_id") or MAIN


def work_for(document, cell_or_id) -> dict:
    """`work_of` the data a step works on."""
    return work_of(document, data_id_of(document, cell_or_id))


#: At most this many of SCIMAP Pro's recipe steps follow a step's own `next` edges on counts data.
RECIPE_NEXT = 3


def _next_by_cell(document, work, status, availability, said=None) -> dict:
    """`{cell_id: [{tool, why, ask}]}`: the "Suggested next" row of each finished
    step (plan 4.3, WP39). `graph.recommend`'s `next` edges whose `when` holds
    and whose tool is available, then on counts data up to RECIPE_NEXT steps
    of SCIMAP Pro's recipe in its order. Repairs stay with "Out of date / Run
    affected". One `graph.evaluate` for the whole page. A tool the sidebar
    has off (not installed, hidden for this data) is not suggested."""
    from plexora.plugins.scimap.server import graph

    if not status.get("installed") or not status.get("compatible"):
        return {}
    try:
        known = graph.load()["tools"]
        gctx = graph.Context(document, work, status)
        states = graph.evaluate(gctx)
        out = {}
        for cell in document.get("cells") or []:
            if cell.get("tool") not in known or (lineage.shown_run(cell) or {}).get("status") != "done":
                continue
            picks, recipe = [], 0
            for found in graph.recommend(gctx, after=cell, states=states, said=said):
                if found["kind"] not in ("next", "recipe") \
                        or not (availability.get(found["tool"]) or {}).get("enabled"):
                    continue
                if found["kind"] == "recipe":
                    if recipe >= RECIPE_NEXT:
                        continue
                    recipe += 1
                picks.append({"tool": found["tool"], "why": found["why"],
                              **({"ask": found["ask"]} if found.get("ask") else {}),
                              **({"params": found["params"]} if found.get("params") else {})})
            if picks:
                out[cell["id"]] = picks
        return out
    except Exception:  # noqa: BLE001 -- the page always opens; the row is a suggestion
        import logging

        logging.getLogger(__name__).exception("suggested next steps")
        return {}


def _offer_fixes(document, work, status, availability, said=None) -> None:
    """C2 (UX-10, UX-11): each blocked row's way forward, named, and the rows
    this data is not for. Adds to `availability` in place:

    - `fix`: `{label, action, tool?, cell?}`. `action` is `add` (a step that
      unlocks it, the first in the chain that can be added now), `go` (that
      step is already in the notebook: go to it, never add a second Prepare)
      or `samples` (Prepare's sample details). Only a step to add or go to is
      offered; something outside the notebook is said as `text`.
    - `not_for`: `{reason, instead}`: the tool does not fit this data (the
      graph's rule, or SCIMAP Pro's roadmap for a hidden tool)."""
    from plexora.plugins.scimap.server import graph

    if not status.get("installed") or not status.get("compatible"):
        return
    gctx = graph.Context(document, work, status)
    cells = document.get("cells") or []

    def name(tool_id):
        worded = (modes.TEXT.get(tool_id) or {}).get("name") or tools.TOOLS[tool_id]["name"]
        return lexicon.fill(worded, ((said or {}).get("facts") or {}).get("mode"))

    for tool_id, said_row in availability.items():
        if tool_id in ("prepare", "gating"):
            continue
        try:
            offered = graph.offer(tool_id, gctx)
        except KeyError:
            continue
        if said_row.get("hidden") or offered.get("not_for"):
            off = offered.get("not_for") or {}
            said_row["not_for"] = {"reason": off.get("reason") or "Does not fit this data",
                                   "instead": off.get("instead")}
        if said_row.get("enabled") or said_row.get("hidden"):
            continue
        fix = offered.get("fix") or {}
        target, need = fix.get("tool"), fix.get("need")
        if tool_id == "compare" and need == "replicates":
            # Owner D14 (mock-up M2, UX-R5-19): the reason stays, and the row adds the step as a description:
            # shares side by side per image, no test. With images enough and no groups yet, what is missing is their
            # groups: the row opens Sample details (2026-12-29: it added a step comparing "batch").
            prepare = next((c for c in cells if c.get("tool") == "prepare"), None)
            if prepare and len((work or {}).get("images") or ()) >= 2 * tools.MIN_SAMPLES \
                    and not tools.image_groups(document, work):
                said_row["fix"] = {"label": "Add sample details", "action": "samples", "cell": prepare["id"]}
                continue
            said_row["fix"] = {"label": "Add anyway", "action": "add", "tool": "compare",
                               "params": {"describe": True}}
            continue
        # Follow the chain to the first step that can be added now
        # (Clustering -> PCA -> Normalize on counts).
        seen = set()
        while target and target not in seen and target != "prepare" \
                and not any(c.get("tool") == target for c in cells) \
                and not (availability.get(target) or {}).get("enabled"):
            seen.add(target)
            target = ((graph.offer(target, gctx).get("fix") or {}).get("tool")) if target in graph.load()["tools"] else None
        if target == "prepare":
            prepare = next((c for c in cells if c.get("tool") == "prepare"), None)
            if prepare is None:
                said_row["fix"] = {"label": "Add Prepare data", "action": "add", "tool": "prepare"}
            elif need == "samples":
                said_row["fix"] = {"label": "Add sample details", "action": "samples", "cell": prepare["id"]}
            else:
                said_row["fix"] = {"label": "Go to Prepare data", "action": "go", "cell": prepare["id"]}
        elif target and target in tools.TOOLS:
            have = next((c for c in cells if c.get("tool") == target), None)
            if have is not None:
                said_row["fix"] = {"label": "Go to " + name(target), "action": "go", "tool": target, "cell": have["id"]}
            elif (availability.get(target) or {}).get("enabled"):
                said_row["fix"] = {"label": "Add " + name(target), "action": "add", "tool": target}
        elif fix.get("text"):
            said_row["fix"] = {"label": fix["text"], "action": None}


def _recheck_legacy(notebook_id, document, work) -> None:
    """The first open of a notebook made before lineage was recorded: judge
    its legacy runs once (lineage.recheck_legacy) and save the verdicts with
    the document (ARCHITECTURE-R5-06, UX-R5-20)."""
    if not any(lineage.legacy(r) and not r["lineage"].get("checked")
               for c in document.get("cells") or []
               for r in ((c.get("run") or {}), (c.get("run") or {}).get("previous") or {})):
        return
    works = {}

    def categories_of(cell, column):
        data_id = data_id_of(document, cell)
        if data_id not in works:
            works[data_id] = work if data_id == MAIN else work_of(document, data_id)
        found = next((c for c in works[data_id].get("columns") or [] if c.get("name") == column), None)
        return found.get("categories") if found and found.get("kind") == "category" else None

    def stored_of(run_id):
        return store.get_result(notebook_id, run_id) if run_id else None

    try:
        lineage.recheck_legacy(document, stored_of, categories_of if work.get("exists") else None)
    except Exception:  # noqa: BLE001 -- a notebook always opens
        import logging

        logging.getLogger(__name__).exception("legacy recheck of %s", notebook_id)
        return
    verdicts = {r["run_id"]: r["lineage"] for c in document.get("cells") or []
                for r in ((c.get("run") or {}), (c.get("run") or {}).get("previous") or {})
                if lineage.legacy(r) and r.get("run_id")}

    def keep(doc):
        for c in doc.get("cells") or []:
            for r in ((c.get("run") or {}), (c.get("run") or {}).get("previous") or {}):
                if r.get("run_id") in verdicts and lineage.legacy(r):
                    r["lineage"] = dict(verdicts[r["run_id"]])
    try:
        saved = store.mutate(notebook_id, keep)
        document["revision"] = saved["revision"]
    except Exception:  # noqa: BLE001 -- judged again on the next open
        pass


def _pin_use(notebook_id, document) -> None:
    """A Clustering or UMAP step that ran before Batch correction existed has no Use value: pinned, the first
    time the notebook opens, to what it read (the marker values), so a rerun that changes another setting never
    switches it onto a correction made since (`tools.unpinned_use`). A new step still starts on Automatic."""
    found = {c["id"]: v for c in document.get("cells") or [] for v in [tools.unpinned_use(c)] if v}
    if not found:
        return

    def change(doc):
        for c in doc.get("cells") or []:
            if c["id"] in found and not str((c.get("params") or {}).get("use") or "").strip():
                c["params"] = {**(c.get("params") or {}), "use": found[c["id"]]}
                c["pinned"] = sorted(set(c.get("pinned") or ()) | {"use"})
    try:
        saved = store.mutate(notebook_id, change)
        document.update(cells=saved["cells"], revision=saved["revision"])
    except Exception:  # noqa: BLE001 -- pinned on the next open
        pass


def _check_outside(notebook_id, document, work) -> list:
    """Writes to the working file from outside Plexora (a script, the SCIMAP
    Pro agent), on opening the notebook and when its page comes back into
    focus: one stat of the file against the bridge's last commit; only when
    it moved outside a commit is the file observed and re-stamped. Readers
    with read tokens then say "changed outside Plexora" from the stamps;
    those without are marked with the same words (ARCHITECTURE-R5-05,
    QA-R5-05). Returns the sections seen changed."""
    if not work.get("exists") or not work.get("path"):
        return []
    files = sorted({(lineage.shown_run(c) or {}).get("lineage", {}).get("file") or ""
                    for c in document.get("cells") or []} - {""})
    found = commit.outside(work["path"], files[0] if len(files) == 1 else None)
    columns = sorted(s.partition(":")[2] for s in found if s.startswith("obs:"))
    if not columns:
        return found

    def mark(doc):
        for column in columns:
            lineage.mark_readers(doc, column, f"{column} was changed outside Plexora.", data_id=MAIN,
                                 untracked=True)
    try:
        saved = store.mutate(notebook_id, mark)
        document.update(cells=saved["cells"], revision=saved["revision"])
    except Exception:  # noqa: BLE001 -- the tokens still show it
        pass
    return found


def view(notebook_id, guide=True, check=False, guide_catalog=False) -> dict:
    """Everything the page draws: the document with each step's derived state,
    the working file, the tools' availability and the licence.

    While a guide is active it carries `guide` (that guide's evaluated state,
    from the same availability, roles and step states the page draws); with
    none active the only cost is one read of the stored progress. `guide`
    False leaves it out (the guide routes compute it themselves). `check`
    (the page opening, or coming back into focus) looks for writes made to
    the working file outside Plexora first (`_check_outside`). `guide_catalog`
    (the page opening) adds the guide catalogue as `GET .../guide` answers it,
    from this view rather than another one."""
    from plexora.plugins.scimap.server import data as _data

    document = _data.sync(store.load(notebook_id))
    document = _reconcile(document)
    work = work_of(document)
    _recheck_legacy(notebook_id, document, work)
    _pin_use(notebook_id, document)
    if check:
        # A notebook split before its originals were marked (2026-12-17): marked now, once a process.
        from plexora.plugins.scimap.server import pieceprojects

        pieceprojects.mark_once({**document, "id": notebook_id}, work)
    # Every reader, the assistant and a run included, not only the page: a table changed outside Plexora leaves the
    # steps that read it out of date for all of them. One stat of the file when nothing moved.
    try:
        _check_outside(notebook_id, document, work)
    except Exception:  # noqa: BLE001 -- the page always opens
        import logging

        logging.getLogger(__name__).exception("outside-write check of %s", notebook_id)
    status = install.probe()
    main_roles = tools.column_roles(document, work)
    # New steps start on `data_current`: what they can do, and the roles of
    # its columns, are read from it (Check quality writes into Measured cells).
    start = work
    if document.get("data_current") not in (None, MAIN):
        other = work_of(document, document["data_current"])
        if other.get("exists"):
            start = other
    roles = main_roles if start is work else tools.column_roles(document, start)
    # SCIMAP Pro's reading of the data: what it is, which analyses fit it, its
    # standard workflow. A tool that does not fit is neither listed nor
    # suggested: it is off, and marked so.
    said = _advice(document, work)
    data_type = {key: (said.get("facts") or {}).get(key) for key in DATA_TYPE_KEYS}
    leave_out = modes.hidden(said, work)
    availability = {tid: ({"enabled": False, "reason": "", "link": None, "hidden": True} if tid in leave_out
                          else tools.availability(tid, document, start, status)) for tid in tools.TOOLS}
    _offer_fixes(document, start, status, availability, said)
    for sid, row in tools.SHORTCUTS.items():
        availability[sid] = tools.shortcut_availability(sid, availability.get(row["opens"]) or {}, document, start)
    counts = {}
    for run in store.runs(notebook_id):
        counts[run["cell_id"]] = counts.get(run["cell_id"], 0) + 1
    works = {MAIN: (work, main_roles)}

    def for_cell(cell):
        data_id = data_id_of(document, cell)
        if data_id not in works:
            other = work_of(document, data_id)
            works[data_id] = (other, tools.column_roles(document, other) if other.get("exists") else {})
        return works[data_id]

    cells = [_cell_seen(c, document, for_cell) for c in document["cells"]]
    for cell in cells:
        # The chip in the head (v3) and the Run button's "Run as v4".
        n = counts.get(cell["id"], 0)
        # The chip names the version on show: after a failed or cancelled
        # attempt that is the last good one (QA-R5-07).
        shown = lineage.shown_run(cell) or cell.get("run") or {}
        current = shown.get("version")
        attempt = cell.get("attempt") or {}
        if (current is None or (attempt and attempt.get("version") is None)) and cell.get("run") and n:
            known = _versions(notebook_id, cell["id"])
            if current is None:
                current = _version_of(known, shown.get("run_id"))
            if attempt and attempt.get("version") is None:
                attempt["version"] = _version_of(known, cell["run"].get("run_id"))
            n = max([r["version"] for r in known] or [n])
        cell["version"] = current
        cell["versions"] = n
        if cell.get("tool") in edits.EDITABLE:
            # v1-edit: the step shows its groups as merged in Related (owner 2026-12-16).
            made = edits.public(edits.edit_of(document, _find(document, cell["id"]) or cell), current)
            if made:
                cell["edit"] = made
        cell["next_version"] = max(n, current or 0, attempt.get("version") or 0) + 1
        if attempt and current and attempt.get("version") and attempt["version"] != current:
            # "Showing v2 (v3 was cancelled)": the head says which result is on show.
            happened = "was cancelled" if attempt.get("status") == "cancelled" else "failed"
            cell["showing"] = f"Showing v{current} (v{attempt['version']} {happened})"
    from plexora.plugins.scimap.server import export

    # C8: the deleted steps Undo can bring back, newest last (their records stay in the document).
    deleted = [{"id": d["cell"]["id"], "tool": d["cell"]["tool"], "name": export._step_name(d["cell"]),  # noqa: SLF001
                "at": d.get("at"), "dropped": d.get("dropped", False)}
               for d in document.get("deleted") or [] if d.get("cell", {}).get("tool") in tools.TOOLS]
    from plexora.plugins.scimap.server import subsets

    from plexora.plugins.scimap.server import images as _images, palette

    out = {"notebook": {**document, "cells": cells, "deleted": deleted, "data_pending": pending_data(document),
                        summaries.KEY: summaries.public(document, cells)},
           "working": _public_work(work),
           # The projects the viewer opens on: a piece's own after Separate samples (images.viewer_projects).
           "viewer_projects": _images.viewer_projects(document, work),
           "data": _data_view(document),
           # Clustering's suggested names, per column: the one lookup every legend and table reads.
           "names": _names_view(notebook_id, document),
           # The colors picked for groups, by the person or the assistant: a page redraws when one changes elsewhere.
           "picked": palette.picked(notebook_id),
           # The tree of subsets: every Subset step's node and the definitions not built yet.
           "subsets": subsets.view(document),
           "availability": availability, "roles": roles,
           # Every data object's roles: a guided stage is done when its result
           # exists in any of them.
           "workflow_roles": {**{k: v for _, r in works.values() for k, v in r.items()}, **roles},
           "catalog": modes.catalog(said, work), "data_type": data_type,
           # "Suggested next" under each finished step, from the graph (WP39).
           "next_by_cell": _next_by_cell(document, start, status, availability, said),
           # UX-11: Custom analysis's start cards for this kind of data.
           "start": modes.start_cards((data_type or {}).get("mode")),
           "running": runner.active(notebook_id), "warmed": runner.warmed()}
    # Label cells and Sample details runs (A6): history and lineage read them;
    # `drawn_by_hand` names the label columns a test may only describe.
    out["pseudo"] = pseudo.public(document)
    out["drawn_by_hand"] = sorted(p["key"] for p in out["pseudo"]
                                  if p["tool"] == "label_cells" and p["drawn_by_hand"] and p.get("key"))
    try:
        from plexora.plugins.scimap.server import datacard

        out["data_card"] = datacard.build(document, work, data_type.get("mode"))
    except Exception:  # noqa: BLE001 -- the card never stops the notebook from opening
        import logging

        logging.getLogger(__name__).exception("data card for %s", notebook_id)
        out["data_card"] = None
    # Which steps a rerun of each step would mark out of date.
    depends = dependents(document)
    if depends:
        out["dependents"] = depends
    if guide:
        _guide_into(out, notebook_id, document, work)
    _workflow_into(out, notebook_id, document, work)
    _slide_into(out, document, for_cell)
    prepared = any(c.get("tool") == "prepare" and (c.get("run") or {}).get("status") == "done"
                   for c in document.get("cells") or [])
    if work.get("exists"):
        # The image registry, so the page shows each image by its display name.
        from plexora.plugins.scimap.server import images as _images

        try:
            out["images"] = _images.build(document, work)
        except Exception:  # noqa: BLE001
            out["images"] = None
    if work.get("exists") and prepared:
        # Before Prepare an in-place file is not yet read with its own
        # image column: its report would be about the wrong column.
        from plexora.plugins.scimap.server import validate

        try:
            out["checks"] = validate.report(document, work)
        except Exception:  # noqa: BLE001 -- the report never stops the notebook from opening
            out["checks"] = None
    if guide_catalog:
        _guide_catalog_into(out, notebook_id)
    return out


def _guide_catalog_into(out, notebook_id) -> None:
    """`out["guide_catalog"]`: `{catalog, progress}`, what `GET .../guide` answers, read from this view's
    notebook, working file and bits -- the same inputs that route reads from a view of its own."""
    from plexora.plugins.scimap.server import guide as _guide

    try:
        progress = _guide.progress_of(notebook_id)
        out["guide_catalog"] = {"catalog": _guide.catalog(out["notebook"], out["working"], guide_bits(out), progress),
                                "progress": progress}
    except Exception:  # noqa: BLE001 -- the page asks the guide route instead
        import logging

        logging.getLogger(__name__).exception("guide catalogue for %s", notebook_id)


def check_again(notebook_id) -> dict:
    """Prepare's deep checks, made again on the file as it is now."""
    from plexora.plugins.scimap.server import validate

    document = store.load(notebook_id)
    work = work_of(document)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    with _reading(work["path"]):
        found = validate.deep(document, work)
        # Writes that bypassed the bridge (the viewer, a script) are recorded
        # now, so every step's derived state sees them (ADVQA-R4-02).
        commit.observe(work["path"])

    def keep(doc):
        doc.setdefault("working", {})["checks"] = found
    store.mutate(notebook_id, keep)
    return view(notebook_id)


def _slide_into(out, document, for_cell) -> None:
    """Each step's slide effect note (`slide.notes`) as `slide_note` on its view: Check quality's verdict and
    offer, a Clustering step's offer or warning. After the workflow, whose guided stage it reads."""
    from plexora.plugins.scimap.server import slide

    try:
        said = slide.notes(document, lambda c: for_cell(c)[0], out.get("workflow"))
    except Exception:  # noqa: BLE001 -- a note never stops the notebook from opening
        import logging

        logging.getLogger(__name__).exception("slide effect notes")
        return
    for cell in out["notebook"]["cells"]:
        if cell["id"] in said:
            cell["slide_note"] = said[cell["id"]]


def _workflow_into(out, notebook_id, document, work):
    """The guided workflow's derived state; a pointer that moved on, or a
    workflow just completed, is stored once (completion is sticky)."""
    from plexora.plugins.scimap.server import workflow

    try:
        # D6: the projects with no tissue image (table-only), for the route
        # cards, View in tissue and the "link an image" prompt.
        out["images_missing"] = ctx.images_missing((document.get("context") or {}).get("projects") or [])
    except Exception:  # noqa: BLE001 -- never stops the notebook from opening
        out["images_missing"] = []
    try:
        bits = guide_bits(out)
        bits["images_missing"] = out["images_missing"]
        change = workflow.sync(document, work, bits)
        if change:
            def keep(doc):
                if isinstance(doc.get("workflow"), dict):
                    doc["workflow"].update(change)
            store.mutate(notebook_id, keep)
            document = {**document, "workflow": {**document["workflow"], **change}}
            out["notebook"]["workflow"] = document["workflow"]
        out["workflow"] = workflow.view(document, work, bits)
        out["workflow"]["intros_seen"] = workflow.intros_seen(notebook_id)
    except Exception:  # noqa: BLE001 -- the workflow never stops the notebook from opening
        import logging

        logging.getLogger(__name__).exception("workflow state for %s", notebook_id)
        out["workflow"] = {"mode": workflow.CUSTOM, "error": True}


def workflow_ops(notebook_id, ops) -> dict:
    """Guided/Custom, skip, unskip, choose, done, undone, finish: applied in one write."""
    from plexora.plugins.scimap.server import workflow

    document = store.load(notebook_id)
    work = work_of(document)
    if any(isinstance(op, dict) and op.get("op") == "finish" for op in ops or []):
        # Finish analysis once every required step is done, skipped or not possible here: as the page shows it.
        shown = view(notebook_id).get("workflow") or {}
        if shown.get("mode") == workflow.GUIDED and not shown.get("complete") and not shown.get("ready"):
            stage = next((s for s in shown.get("stages") or [] if s.get("id") == shown.get("current")), None)
            where = f" Step {stage['index']}, {stage['title']}, is still to do." if stage else ""
            raise RunError("precondition_missing", "Finish the required steps first." + where,
                           {"stage": stage["id"] if stage else None})

    def change(doc):
        for op in ops or []:
            workflow.apply(doc, op, work)
    store.mutate(notebook_id, change)
    return view(notebook_id)


def open_celltypes(notebook_id) -> str | None:
    """Ready the notebook for the Cell Type Builder, as `?open=celltypes` asks (SCIMAP Pro's
    `sm.hl.viewImage(data, tool="celltypes")`): Custom when no way of working was chosen yet, a Cell types
    step on strict rules (the builder's) unless one is there, and Prepare data started when there is no
    working file. Returns the step's id, or None when the notebook still waits on a question only the page
    can ask (copy the data, or use the same file)."""
    from plexora.plugins.scimap.server import workflow

    document = store.load(notebook_id)
    if document.get("data_choice"):
        return None
    if not (document.get("workflow") or {}).get("mode"):
        workflow_ops(notebook_id, [{"op": "choose_mode", "mode": workflow.CUSTOM}])
        document = store.load(notebook_id)
    cell = next((c for c in document["cells"]
                 if c.get("tool") == "celltypes" and (c.get("params") or {}).get("engine") == "strict"), None)
    if cell is None:
        ops = [{"op": "add_cell", "tool": "celltypes", "params": {"engine": "strict"}}]
        apply_ops(notebook_id, ops)
        cell_id = ops[0].get("_created")
    else:
        cell_id = cell["id"]
    document = store.load(notebook_id)
    prepare = next((c for c in document["cells"] if c.get("tool") == "prepare"), None)
    if prepare is not None and not document.get("working") and not runner.find(notebook_id, prepare["id"]):
        try:
            run_cell(notebook_id, prepare["id"])
        except RunError:
            pass  # the page shows Prepare data's own message and its Run button
    return cell_id


def _data_view(document) -> list:
    """The data objects as the page lists them: name, cells, saved or not,
    where, which step made each, and whether its file is still there."""
    import os

    out = []
    column = (document.get("working") or {}).get("image_column")
    for entry in data_list(document):
        path = entry.get("path")
        exists = bool(path) and os.path.exists(path)
        shown = {**entry, "exists": exists, "missing": bool(path) and not exists}
        if exists:
            # What the page keys a subset's reads on (its column tables), as `working.mtime` for All cells.
            try:
                shown["mtime"] = os.path.getmtime(path)
            except OSError:
                pass
        if exists and entry.get("kind") != "main" and shown.get("n_images") is None:
            # A data object from before images were counted: read once,
            # cached on the file's modification time.
            try:
                images = working.describe(path, image_column=column).get("images")
                shown["n_images"] = len(images) if isinstance(images, list) else None
            except Exception:  # noqa: BLE001 -- shown without the count
                pass
        out.append(shown)
    return out


def workflow_bits(document) -> dict:
    """What `guide_bits` gives, without drawing a view: every data object's
    roles and SCIMAP Pro's data type (both cached), and the steps. Used where
    a step is added, so the guided lock sees the stages the page sees."""
    work = work_of(document)
    roles = {}
    ids = [MAIN] + [c.get("data_id") for c in document.get("cells") or [] if c.get("data_id")]
    ids.append(document.get("data_current") or MAIN)
    for data_id in dict.fromkeys(ids):
        other = work if data_id == MAIN else work_of(document, data_id)
        if other.get("exists"):
            roles.update(tools.column_roles(document, other))
    said = _advice(document, work)
    return {"availability": {}, "roles": roles,
            "data_type": {key: (said.get("facts") or {}).get(key) for key in DATA_TYPE_KEYS},
            "cells": document.get("cells") or []}


def guide_bits(view_out) -> dict:
    """What the guide's evaluator reads from a view: the same availability,
    roles, data type and step states the page draws."""
    return {"availability": view_out.get("availability") or {},
            "roles": view_out.get("workflow_roles") or view_out.get("roles") or {},
            "data_type": view_out.get("data_type") or {}, "cells": (view_out.get("notebook") or {}).get("cells") or []}


def _guide_into(out, notebook_id, document, work):
    from plexora.plugins.scimap.server import guide as _guide

    try:
        progress = _guide.progress_of(notebook_id)
        active = progress.get("active")
        if not active:
            return
        out["guide"] = {"state": _guide.state(active, document, work, guide_bits(out), progress),
                        "active": active, "hidden": bool(progress.get("hidden"))}
    except _guide.UnknownGuide:
        return
    except Exception:  # noqa: BLE001 -- a guide never stops the notebook from opening
        import logging

        logging.getLogger(__name__).exception("guide state for %s", notebook_id)


#: What the page is told about the data: enough to word and list the tools, never the provenance detail.
DATA_TYPE_KEYS = ("mode", "chip", "modality", "resolution", "platform", "coordinate_unit", "microns_per_unit",
                  "bin_size_um", "n_features", "raw_counts", "normalised", "panel", "source")


def _advice(document, work) -> dict:
    """`modes.advice`; when it cannot be read, nothing, which lists every tool as the notebook did before."""
    try:
        return modes.advice(document, work)
    except Exception:  # noqa: BLE001 -- the notebook still opens, with every tool listed
        return {"facts": {}, "states": {}, "recipe": {}}


def name_lookup(names) -> dict:
    """`{cluster: {name, tier, top: [[name, confidence]], markers, other, note}}`: what every place a cluster id is
    shown reads beside it (the page's `ctx.nameOf`), from Clustering's result summary (`results.cluster_names`).
    `markers`: the top candidate's supporting markers, by contribution, at most `results.HOVER_MARKERS`."""
    out = {}
    for r in names or ():
        candidates = r.get("candidates") or []
        out[str(r["cluster"])] = {"name": r.get("name"), "tier": r.get("tier"),
                                  "top": [[c["name"], c.get("confidence")] for c in candidates],
                                  "markers": list((candidates[0].get("support") or [])[:results.HOVER_MARKERS])
                                  if candidates else [],
                                  "other": r.get("other"), "note": results.lead_note(r.get("notes"), r.get("tier"))}
        if r.get("made"):
            out[str(r["cluster"])]["made"] = list(r["made"])
    return out


def _niche_names(rows) -> list:
    """Neighborhood detection's suggested names as Clustering's records, so a legend, an axis and the Name groups
    table read one lookup: "domain_2" beside "B cell". `made`: the cell types that define it. One nothing could be
    named by is "unknown", so it is never filled in for the person."""
    out = []
    for r in rows or ():
        name, made = str(r.get("name") or ""), [str(t.get("kind")) for t in r.get("types") or ()]
        if not name or name == str(r.get("id")):
            continue
        no_type = all(k.lower() in _no_type() for k in made)
        out.append({"cluster": str(r["id"]), "name": name, "tier": "unknown" if no_type else "likely",
                    "candidates": [], "made": made})
    return out


def _no_type() -> frozenset:
    from plexora.plugins.scimap.server import headlines

    return headlines.NOT_A_TYPE


def _cluster_names(notebook_id, document, data_id=None, work=None) -> dict:
    """`{data_id: {column: names records}}` of every Clustering and Neighborhood detection step whose shown result has suggested names, read
    from its cached summary (no file is opened; a summary not built yet adds nothing until it is). Keyed by the data
    object too: two clusterings on different data that share a column name never share names. `work` is the data
    object's record when the caller is building it (`work_of` -> `_column_names`): never `work_of` again, which
    would recurse."""
    out = {}
    works = {data_id: work} if work is not None else {}
    for cell in document.get("cells") or ():
        if cell.get("tool") not in ("cluster", "neighborhoods") or not notebook_id:
            continue
        where = data_id_of(document, cell)
        if data_id is not None and where != data_id:
            continue
        run = _shown_run(cell) or {}
        label = (run.get("effective") or {}).get("label")
        if not label or not run.get("run_id"):
            continue
        niches = cell["tool"] == "neighborhoods"
        if where not in works and not niches:
            works[where] = work_of(document, where)
        if not niches and not tools.run_on_expression(run.get("effective"), document, works[where]):
            continue  # a clustering of a spatial or aggregated layer: never named (owner, 2026-12-06)
        try:
            cached = store.get_result(notebook_id, run["run_id"]) or {}
        except Exception:  # noqa: BLE001 -- names are a courtesy; the page draws without them
            continue
        names = _niche_names((cached.get("niches") or {}).get("rows")) if niches else cached.get("names")
        if names:
            out.setdefault(where, {})[label] = names
    return out


def _names_view(notebook_id, document) -> dict:
    """`{data_id: {column: name_lookup}}`: the page's one lookup (`ScimapUi.names`)."""
    return {data: {column: name_lookup(records) for column, records in columns.items()}
            for data, columns in _cluster_names(notebook_id, document).items()}


def _column_names(document, work, data_id) -> dict:
    """Each cluster column of this data object with its suggested names (`names`: {cluster: name}), as columns
    carry their colours: what the figures' labels and the legends read."""
    try:
        found = _cluster_names(document.get("id"), document, data_id, work=work).get(data_id) or {}
    except Exception:  # noqa: BLE001 -- names are a courtesy
        return work
    if not found or not work.get("columns"):
        return work
    columns = []
    for column in work["columns"]:
        records = found.get(column.get("name"))
        columns.append({**column, "names": {str(r["cluster"]): r["name"] for r in records if r.get("name")}}
                       if records and column.get("kind") == "category" else column)
    return {**work, "columns": columns}


def _public_work(work):
    hidden = {"calls"}
    return {k: v for k, v in work.items() if k not in hidden}


def _cell_seen(cell, document, for_cell) -> dict:
    """`_cell_view`, where a step nothing can read shows as failed and the rest of the notebook opens: one stored value
    of the wrong shape kept a whole notebook shut (2027-01-01)."""
    try:
        return _cell_view(cell, document, *for_cell(cell))
    except Exception as exc:  # noqa: BLE001 -- the page always opens
        import logging

        logging.getLogger(__name__).exception("step %s of %s cannot be shown", cell.get("id"), document.get("id"))
        return {**cell, "state": "failed", "choices": {}, "choice_defaults": {}, "data_id": cell.get("data_id") or MAIN,
                "unreadable": True,
                "run": {"status": "failed", "error": {
                    "code": "invalid_input", "title": "This step cannot be read",
                    "message": f"Its stored settings could not be read ({type(exc).__name__}: {exc}). "
                               "Delete the step and add it again."}}}


def _cell_view(cell, document, work, roles):
    out = dict(cell)
    job = runner.get(cell["job_id"]) if cell.get("job_id") else None
    if job and job["status"] in ("queued", "running"):
        out["state"] = job["status"]
        out["job"] = job
    elif job and time.time() - (job.get("finished_at") or 0) < 5:
        # The step still names a job that has just finished: this view read
        # the notebook before its result was recorded. Still running, so the
        # page asks again.
        out["state"] = "running"
        out["job"] = job
    elif job and job["status"] == "failed" and not cell.get("run"):
        # A job that failed before it could record a run: its error, not idle.
        out["state"] = "failed"
        out["run"] = {"status": "failed", "error": job.get("error") or {}}
    else:
        run = cell.get("run") or {}
        status = run.get("status")
        if status == "done":
            out["state"], why, derived = _shown_state(cell, document, work)
            if why is not None:
                out["stale"] = why
            if derived is not None:
                out["derived"] = _derived_view(derived, cell, why)
                if out["state"] == "outdated" and not lineage.keepable(cell, document):
                    out["derived"]["keep"] = False  # nothing stored to keep (ARCHITECTURE-R5-03)
            if cell["tool"] == "regions" and cell.get("regions_pending"):
                # The viewer's regions changed: said at once, rerun when idle.
                out["pending"] = cell["regions_pending"]
        elif status in ("failed", "cancelled"):
            out["state"] = status
            # The result a failed rerun kept on show is judged like any other
            # (ARCHITECTURE-R2-02, QA-STATE-01): its staleness is the shown
            # run's, whatever the last attempt did (QA-R5-07). A cancelled
            # attempt changed nothing, so the step reads as its shown result
            # (Done or Out of date); a failure keeps its error on show.
            shown_state, why, derived = _shown_state(cell, document, work)
            if shown_state != "idle":
                if status == "cancelled":
                    out["state"] = shown_state
                if why is not None:
                    out["stale"] = why
                out["attempt"] = {"version": run.get("version"), "status": status}
            if derived is not None:
                out["derived"] = _derived_view(derived, cell, why)
        else:
            out["state"] = "idle"
    tool = tools.TOOLS.get(cell["tool"], {})
    # The settings in the head are the shown result's, not a failed or
    # cancelled attempt's (QA-R5-07).
    shown = lineage.shown_run(cell) or cell.get("run") or {}
    if shown.get("effective"):
        out["chips"] = tools.chips(cell["tool"], shown["effective"], work, ran=(shown.get("lineage") or None))
    # The choices of each label field, so the form can offer them.
    # Never the step's own output (PRINCIPLES-02: Neighborhoods offered itself).
    mine = tools.own_outputs(cell)
    out["choices"] = {f["name"]: [c for c in tools.columns_for(f.get("role"), roles, work) if c not in mine]
                      for f in tool.get("fields", []) if f["kind"] in ("column", "columns")}
    # Clustering's and UMAP's Use: the marker values and each Batch correction of this data (none: no field).
    out["choices"].update({f["name"]: tools.use_choices(document, work)
                           for f in tool.get("fields", []) if f["kind"] == "representation"})
    if any(f["kind"] == "representation" for f in tool.get("fields", [])):
        # Whether the step reads a correction, and which markers that was made on (the Markers field says it).
        out["correction"] = tools.correction_read(cell.get("params"), document, work)
    # Each cycle's nuclear stain: every channel, in imaging order where the project says it.
    out["choices"].update({f["name"]: tools.channel_choices(work)
                           for f in tool.get("fields", []) if f["kind"] == "channels"})
    # The column a step reads when none is chosen: what it ran on once it has
    # run (pinned, no drift), else the latest one made.
    roles_of = {f["name"]: f.get("role") for f in tool.get("fields", [])}
    ran = tools.ran_on(cell)
    # `no_default`: left empty it reads nothing, so it never names the latest column (Clustering's Split further).
    unset = {f["name"] for f in tool.get("fields", []) if f.get("no_default")}
    out["choice_defaults"] = {name: ran.get(name) or None if name in unset else ran.get(name) or tools.default_choice(roles_of.get(name), choices, roles,
                                                                         document, exclude=mine,
                                                                         tool=cell["tool"], cell_id=cell["id"])
                              for name, choices in out["choices"].items()}
    # Count each: the column it will count, named on the field (it read "Automatic", and what that was, nowhere).
    if work.get("exists") and "replicate" in out["choices"] and roles_of.get("replicate") == "replicates" \
            and not ran.get("replicate"):
        try:
            counted = tools.replicate_for(document, work, roles)
        except Exception:  # noqa: BLE001 -- a guess at the unit never stops the page
            counted = None
        if counted in out["choices"]["replicate"]:
            out["choice_defaults"]["replicate"] = counted
            out["counts"] = counted
    if work.get("exists") and any(f["kind"] == "label" for f in tool.get("fields", [])):
        # The name an empty Result name field shows: what the next run would write (tools.auto_label).
        try:
            out["default_label"] = tools.preview_label(
                document, work, cell, (cell.get("params") or {}).get("source") or out["choice_defaults"].get("source"))
        except Exception:  # noqa: BLE001 -- the form falls back to its own guess
            pass
    # What each column a label is chosen from holds (Boundaries' Edge of, Hotspots' Cell type): the page's own list is
    # the whole data's, which lacks a column made on a subset of the cells.
    lists = {f["of"] for f in tool.get("fields", [])
             if f["kind"] in ("category", "categories") and not str(f.get("of") or "@").startswith("@")}
    if lists:
        from plexora.plugins.scimap.server import palette

        held = {c["name"]: c.get("categories") or () for c in work.get("columns") or []}
        # Never the cells in no patch: they are no region and no cell type.
        out["column_values"] = {c: [str(v) for v in held[c] if str(v) != palette.NO_PATCH]
                                for of in lists for c in out["choices"].get(of) or () if c in held}
    if cell["tool"] == "composition" and "split_by" in out["choices"]:
        # Split by never offers the step's own Cell labels column.
        reads = (cell.get("params") or {}).get("source") or out["choice_defaults"].get("source")
        out["choices"]["split_by"] = [c for c in out["choices"]["split_by"] if c != reads]
    if any(f.get("show_if_area") for f in tool.get("fields", [])):
        # The fields shown only when another field reads ROIs, neighborhoods or aggregates (Marker expression's
        # comparison) read this list.
        out["areas"] = tools.columns_for("parts", roles, work)
    if any(f.get("show_if_chance") for f in tool.get("fields", [])):
        # The distance results that hold each image's distance against chance (Compare groups' Distance setting).
        out["chance"] = [r for r in tools.columns_for("result", roles, work) if resultpairs.has_chance(work, r)]
    if out["choices"].get("result"):
        # Each by its step ("08 Spatial distance"), what it holds in words where a step has several.
        named = {r: said for r in out["choices"]["result"] if (said := resultpairs.step_said(document, r, work))}
        if named:
            out["choice_names"] = named
    if any(f.get("show_if_pairs") for f in tool.get("fields", [])) and tools.install_has("tl.compareGroups", "features"):
        # The cell types each spatial result holds pairs of (Compare groups' Between and And); a polarization's
        # markers, what they were tested toward, and the cells.
        kinds = {c["name"]: [str(v) for v in c.get("categories") or ()] for c in work.get("columns") or []}
        out["pair_kinds"] = {r: tools.pair_kinds(document, r, kinds, work)
                             for r in tools.columns_for("result", roles, work)}
    if cell["tool"] == "survival":
        # What the step reads when none is chosen, as the run picks it: the event that goes with the time, and
        # groups that are neither of them nor the patient (tools.survival_pair).
        chosen = {k: v for k, v in (cell.get("params") or {}).items() if v}
        now = {**ran, **chosen}
        for one, other in tools.SURVIVAL_PAIR.items():
            if chosen.get(one, ran.get(one)) != ran.get(one) and other not in chosen:
                now.pop(other, None)
        followed, event = tools.survival_pair(now, roles, work)
        out["choice_defaults"].update(time=followed, event=event)
        replicate = now.get("replicate") or tools.replicate_for(document, work, roles)
        out["choice_defaults"]["replicate"] = replicate  # Adjusted for leaves it out too
        groups = tools.survival_groups(roles, work, (followed, event, replicate))
        if "group" in out["choices"]:
            kept = [c for c in out["choices"]["group"] if c == chosen.get("group") and c not in groups]
            out["choices"]["group"] = groups + kept
            out["choice_defaults"]["group"] = ran.get("group") or (groups[0] if groups else None)
    if cell["tool"] in ("compare", "mixed_model", "fold_change") and "by" in out["choice_defaults"] and not ran.get("by") \
            and work.get("exists"):
        # The form shows what the step will compare: the condition compare_prefill proposes, never the first
        # sample column in table order, a patient id (PRINCIPLES-24). Mixed model's Patient likewise.
        proposed = tools.compare_prefill(document, work, roles)
        if proposed["by"]:
            out["choice_defaults"]["by"] = proposed["by"]
        if cell["tool"] == "mixed_model" and not ran.get("patient") \
                and proposed["replicate"] != (work.get("image_column") or "imageid"):
            out["choice_defaults"]["patient"] = proposed["replicate"]
    # Label columns that came with the data are marked in the pickers (PR-6).
    listed = {c for values in out["choices"].values() for c in values}
    from_file = listed & tools.file_columns(document, work) if listed else set()
    if from_file:
        out["from_file"] = sorted(from_file)
    # What a radius or a neighbor count means in this data, under the field (PR-6).
    notes = tools.field_notes(cell["tool"], cell.get("params") or {}, work) if work.get("exists") else {}
    if notes:
        out["field_notes"] = notes
        out["field_basis"] = tools.field_basis(work)
    if cell["tool"] in units.SPATIAL and work.get("exists"):
        # D12: an image with no pixel size is asked for on the step, once, and the step runs in pixels
        # meanwhile; cells without a position are said to be left out (QA-R5-09).
        asked = units.ask_text(work.get("spatial_scale"))
        if asked:
            out["pixel_ask"] = asked
            # What the note's "Set pixel size" sets in place: each project without a size and its images,
            # and the one size the others have, offered first.
            out["pixel_set"] = units.ask_projects(document, work, work.get("spatial_scale"))
        unplaced = units.unplaced_text(units.unplaced(document, work))
        if unplaced:
            out["unplaced"] = unplaced
    if cell["tool"] == "compare" and work.get("exists"):
        prefill = compare_confirm(document, cell, work, roles)
        if prefill:
            out["confirm"] = prefill
            out["choice_defaults"].update(by=prefill["by"], replicate=prefill["replicate"])
    # A chosen or pinned column the data no longer holds: said on the field,
    # and the step cannot run until another is chosen (QA-DATA-11).
    if work.get("exists"):
        invalid = []
        for f in tool.get("fields", []):
            if f["kind"] not in tools.PINNED_KINDS or f.get("display") or f.get("role") == "nuclear":
                continue
            value = (cell.get("params") or {}).get(f["name"]) or (ran.get(f["name"]) if cell.get("run") else None)
            if f["kind"] == "representation" and value == tools.MARKER_VALUES:
                continue  # the marker values are always there
            if value and not isinstance(value, str):
                # A stored value of the wrong shape (a list where one column goes): said on the field.
                invalid.append({"field": f["name"], "value": str(value), "reason": f"{f.get('label') or f['name']} takes one value."})
            elif value and value not in out["choices"].get(f["name"], []):
                reason = (f"{value} is this step's own result." if value in mine
                          else "Split by a column other than the cell labels."
                          if f["name"] == "split_by" and value in tools.columns_for("splits", roles, work)
                          else tools.gone(value, f.get("role")))
                invalid.append({"field": f["name"], "value": value, "reason": reason})
        if invalid:
            out["invalid"] = invalid
    note = scope_note(document, cell)
    if note:
        out["scope_note"] = note
    if cell.get("interrupted"):
        out["interrupted"] = cell["interrupted"]
    if cell["tool"] == "celltypes":
        from plexora.plugins.scimap.server import gates

        out["gated"] = sorted(gates.state(document))
    out["data_id"] = data_id_of(document, cell)
    if cell["tool"] == "function":
        from plexora.plugins.scimap.server import functionstep

        out["function"] = functionstep.form(cell, document, work, roles)
    if cell.get("opened_as") in tools.SHORTCUTS:
        out["named"] = tools.SHORTCUTS[cell["opened_as"]]["name"]  # the row that was clicked, not the step behind it
    if cell["tool"] == "custom_plot":
        from plexora.plugins.scimap.server import plotstep

        out["named"] = plotstep.title(cell.get("params"))
    if cell["tool"] == "python":
        from plexora.plugins.scimap.server import pystep

        out["named"] = pystep.title(cell.get("params"))
    if cell["tool"] == "subset":
        # By what it holds: a list of steps all called "Subset" did not say which was the tumor.
        made = data_object(document, f"d_{cell['id']}")
        if made and made.get("name") and made["name"] != "Subset":
            out["named"] = made["name"] if made["name"].startswith("Subset ") else f"Subset: {made['name']}"
            if out.get("chips") and made.get("n_cells"):
                out["chips"] = [f"{made['n_cells']:,} cells", *out["chips"]]
    if document.get("adopted") and (cell.get("run") or {}).get("status") == "done":
        from plexora.plugins.scimap.server import datacard

        taken = datacard.adopted_inputs(document, cell)
        if taken:
            # Run details: an input that came with the data, not from a step.
            out["adopted_inputs"] = taken
    followups = _followups(cell, document)
    if followups:
        out["followups"] = followups
    status = review_status(document, cell)
    if status:
        out["review_status"] = status
    # The stored run id becomes a yes or no for the page: an older run's choice is not this run's.
    out.pop("flags_ignored", None)
    if flags_ignored(document, cell):
        out["flags_ignored"] = True
    if work.get("exists") and out.get("state") in ("idle", "outdated", "failed", "cancelled"):
        auto = auto_values(cell["tool"], cell.get("params") or {}, work)
        if auto:
            out["auto"] = auto
        cost = run_cost(cell["tool"], cell.get("params") or {}, work)
        if cost:
            out["cost"] = cost
    return out


def _upstream(cell, document, seen) -> dict | None:
    """Outdating that follows data objects (POWER-USER-R5-08): a Subset whose
    condition reads a column made by a step that is now out of date is out
    of date too, and so is every step on a subset whose Subset step is out
    of date. Asked only while the step still reads Done."""
    if cell["id"] in seen or len(seen) > 32:
        return None
    seen = seen | {cell["id"]}
    shown = lineage.shown_run(cell) or {}
    if cell["tool"] == "subset":
        from plexora.plugins.scimap.server import subsets

        moved = subsets.changed(document, cell, shown)
        if moved:
            return moved
        data_id = cell.get("data_id") or MAIN
        for field, column in sorted(((shown.get("effective") or {}).get("inputs") or {}).items()):
            if not str(field).startswith("where:"):
                continue
            maker, _run = lineage.producer(document, column, data_id)
            if maker is None or maker["id"] in seen:
                continue
            state, _why, _derived = _shown_state(maker, document, {}, seen)
            if state == "outdated":
                return {"reason": f"{tools.TOOLS.get(maker['tool'], {}).get('name', 'A step')} is out of date, "
                                  f"and this subset keeps cells by its {column}.", "input": column}
    else:
        # Any other step that reads a column made by a step now out of date (Cell types after its gates
        # changed, say) cannot be read as current either: its comparison would rest on labels about to change.
        data_id = cell.get("data_id") or MAIN
        for _field, column in sorted(((shown.get("effective") or {}).get("inputs") or {}).items()):
            if not isinstance(column, str) or not column:
                continue
            maker, _run = lineage.producer(document, column, data_id)
            if maker is None or maker["id"] in seen:
                continue
            state, why, derived = _shown_state(maker, document, {}, seen)
            if (why or {}).get("derived") and (derived or {}).get("not_in_file"):
                continue  # its column was written over: this step's own reads say whether it read what is there now
            if state == "outdated":
                return {"reason": f"{tools.TOOLS.get(maker['tool'], {}).get('name', 'A step')} is out of date, "
                                  f"and this step reads its {column}.", "input": column}
    data_id = cell.get("data_id") or MAIN
    if data_id != MAIN:
        made_by = (data_object(document, data_id) or {}).get("cell_id")
        maker = next((c for c in document.get("cells") or [] if c["id"] == made_by), None)
        if maker is not None and maker["id"] not in seen:
            state, _why, _derived = _shown_state(maker, document, {}, seen)
            if state == "outdated":
                name = (data_object(document, data_id) or {}).get("name") or "Subset"
                return {"reason": f"The subset {name} is out of date: its cells may change."}
    return None


def _shown_state(cell, document, work, _seen=frozenset()) -> tuple:
    """`(state, stale, derived)` of the result a step shows: its stored mark,
    a data facet or the gates it read, else its read tokens, else a data
    object it works on that is out of date. The one answer the page, the
    reuse check (`_reuse`) and a failed or cancelled attempt share.
    `("idle", None, None)` when nothing is on show."""
    shown = lineage.shown_run(cell)
    if shown is None:
        return "idle", None, None
    # Judged as the shown run, whatever the last attempt was (QA-R5-07).
    as_shown = {**cell, "run": shown}

    def facet_changed():
        from plexora.plugins.scimap.server import facets

        facet = facets.changed(as_shown, facets.current(document, work)) if work.get("exists") else None
        return facets.stale_of(facet) if facet else None

    def gates_changed():
        changed = _gates_changed(as_shown, document) if cell["tool"] == "celltypes" else ""
        return {"reason": changed} if changed else None

    derived = lineage.derive(cell, document, work)
    state, why = lineage.done_state(cell, facet_changed, gates_changed, lambda: lineage.stale_of(derived),
                                    lambda: _upstream(cell, document, _seen))
    return state, why, derived


def step_states(notebook_id) -> list:
    """Each step as `{id, state, cause}`, judged as the page judges it (`_shown_state`), without the rest of the
    view: for prose that cites steps by number (an answer in the conversation), so it can say a step it rests on
    went out of date."""
    document = store.load(notebook_id)
    out = []
    for cell in document["cells"]:
        try:
            state, why, _derived = _shown_state(cell, document, work_for(document, cell))
        except Exception:  # noqa: BLE001 -- a step that cannot be judged is not said to be out of date
            state, why = "idle", None
        out.append({"id": cell["id"], "state": state, "cause": (why or {}).get("reason") if isinstance(why, dict) else None})
    return out


def auto_values(tool_id, params, work) -> dict:
    """C9: what each field left automatic resolves to on this data, and where
    that comes from, said beside the field (`Automatic: log, from Prepare`)."""
    out = {}
    for f in tools.TOOLS[tool_id].get("fields") or ():
        if f["kind"] != "layer" or params.get(f["name"]):
            continue
        layers = work.get("layers") or []
        if f["name"] == "counts":
            out[f["name"]] = "Automatic: raw, the counts the reader kept" if "raw" in layers else "Automatic: X"
            continue
        try:
            chosen = tools.expression_layer(work)
        except ValueError as exc:
            out[f["name"]] = str(exc)
            continue
        layer = chosen.get("layer")
        if layer == tools.LOG_LAYER:
            out[f["name"]] = "Automatic: log, written by " + ("Normalize" if tools._rna(work) else "Prepare")
        elif layer == "raw":
            out[f["name"]] = "Automatic: raw, logged for this step (no log layer)"
        else:
            out[f["name"]] = "Automatic: X" + (", logged for this step" if chosen.get("log") else "")
    return out


#: The calls whose run time grows with a repeat count, and the field that sets it.
_REPEATS = {"distance": ("sp.spatialDistance", "shuffles", 0),
            "interaction": ("sp.spatialCooccurrence", "permutations", 1000)}
#: Below this many seconds a run is not announced.
COST_NOTICE_S = 20


def run_cost(tool_id, params, work) -> dict | None:
    """WP10 left: SCIMAP Pro's rough estimate of a run that repeats its work
    (label shuffles, permutations), said before the run when it is long:
    `{seconds, basis, text}`. None when short, or when SCIMAP Pro cannot say."""
    if tool_id not in _REPEATS:
        return None
    key, field, default = _REPEATS[tool_id]
    count = params.get(field, default)
    try:
        count = int(count or 0)
        from scimappro.catalog import registry as _registry
        from scimappro.catalog import costs as _costs

        seconds, basis, _ = _costs.estimate(_registry.get(key), int(work.get("n_cells") or 0),
                                            len(work.get("markers") or ()) or 1,
                                            {"nPerms": count, "permutation": count}, 1)
    except Exception:  # noqa: BLE001 -- no estimate is said rather than a wrong one
        return None
    if seconds < COST_NOTICE_S:
        return None
    took = f"About {round(seconds)} s" if seconds < 90 else f"About {round(seconds / 60)} min"
    return {"seconds": round(float(seconds), 1), "basis": basis, "text": took + " (rough estimate)"}


def _derived_view(derived, cell, why) -> dict:
    """The derived state on the wire (`derived`, beside the unchanged
    `state`/`stale`): Done, Out of date or Needs fixing with its cause. A
    stored mark (a delete, Prepare again) wins over a token that still
    matches."""
    out = dict(derived)
    if out.get("state") == "not_verified" and cell.get("tool") == "prepare":
        # Prepare makes the data, not a result to check: no chip on it.
        out = {"state": "done", "cause": None}
    if out.get("state") == "not_verified":
        # The page shows "Made by an older Plexora · run again to check"
        # beside the state, never plain Done (ARCHITECTURE-R5-06).
        out["verified"] = False
    if out.get("state") in ("done", "not_verified") and why:
        out.update(state="outdated", cause=why.get("reason"))
    return out


def _followups(cell, document) -> list:
    """Actions a result offers next, each a prefilled step to add after it. Check quality's flagged cells are
    decided in its QC review (`qcreview`), whose state the card reads from `review_status`: none here."""
    return []


#: Check quality's reasons the leave-out keeps unless ticked ("kept, flagged"):
#: a lone or a crowded cell is as often biology as an error (BIOLOGIST-R5-04).
KEPT_FLAGS = ("isolated", "crowded")


def _leave_out_step(document, label, cell_id=None):
    """The Subset step that leaves Check quality's flagged cells out: the one its QC review made
    (`params.review.cell`, when `cell_id` names the step, else the run whose label it is), else an older one
    that reads its flag column `label`, or None."""
    owners = {cell_id} if cell_id else {c["id"] for c in document.get("cells") or [] if c.get("tool") == "quality"
                                        and ((c.get("run") or {}).get("effective") or {}).get("label") == label}
    for other in document.get("cells") or []:
        made = (other.get("params") or {}).get("review") or {}
        if other.get("tool") == "subset" and made.get("cell") in owners:
            return other
    for other in document.get("cells") or []:
        where = (other.get("params") or {}).get("where") or {}
        if other.get("tool") == "subset" and isinstance(where, dict) and label in where:
            return other
    return None


def review_status(document, cell) -> dict | None:
    """Where a Check quality step's QC review stands, for its card: `{state: open|draft|applied|stale,
    reviewed, excluded, kept, n, subset}`. None before a finished run."""
    run = cell.get("run") or {}
    if cell.get("tool") != "quality" or run.get("status") != "done" or not run.get("run_id"):
        return None
    review = cell.get("review") or {}
    applied = review.get("applied") or {}
    decided = {k: v for k, v in (review.get("decisions") or {}).items()
               if isinstance(v, dict) and v.get("choice") in ("exclude", "keep")}
    out = {"state": "open", "reviewed": len(decided) if review.get("run_id") == run["run_id"] else 0}
    if applied:
        out.update(excluded=applied.get("excluded"), kept=applied.get("kept"), n=applied.get("n"),
                   subset=applied.get("subset"), reasons=[r[:2] for r in applied.get("reasons") or []],
                   images_kept=applied.get("images_kept"), images=applied.get("images"),
                   out=sum(1 for v in (applied.get("decisions") or {}).values() if v.get("choice") == "exclude"),
                   kept_findings=sum(1 for v in (applied.get("decisions") or {}).values()
                                     if v.get("choice") == "keep"))
        out["state"] = "applied" if applied.get("run_id") == run["run_id"] else "stale"
    elif out["reviewed"]:
        out["state"] = "draft"
    flagged = _flagged_count(document, run)
    if flagged is not None:
        out["flagged"] = flagged
    # Each check with what it flagged, once the run's ledger is built (at the end of the run).
    try:
        from plexora.plugins.scimap.server import qcreview

        checks = qcreview.kept_checks(document.get("id"), document, cell, run) if document.get("id") else None
    except Exception:  # noqa: BLE001 -- the card shows the total without the checks
        checks = None
    if checks:
        out["checks"] = checks
    return out


def _left_out(document, subset) -> dict | None:
    """What a finished leave-out did: `{applied, data_id, name, left_out, kept, subset}`, or None."""
    if (subset.get("run") or {}).get("status") != "done":
        return None
    made = ((subset["run"].get("effective") or {}).get("data") or {})
    entries = {d["id"]: d for d in data_list(document)}
    narrow = entries.get(made.get("id") or f"d_{subset['id']}")
    if narrow is None:
        return None
    wide = entries.get(narrow.get("source") or made.get("source") or MAIN) or {}
    n_wide, n_narrow = wide.get("n_cells"), narrow.get("n_cells")
    if n_wide is None or n_narrow is None:
        return None
    left = max(int(n_wide) - int(n_narrow), 0)
    return {"applied": True, "subset": subset["id"], "data_id": narrow["id"], "name": narrow.get("name"),
            "left_out": left, "kept": int(n_narrow), "of": int(n_wide),
            "text": leave_out_words(left, int(n_wide), applied=True, name=narrow.get("name"))}


def flag_words(reasons) -> str:
    """"edge-flagged", "edge- or isolated-flagged": the reasons a leave-out takes, or "flagged" when not known.
    The other flagged cells stay by design (KEPT_FLAGS), so the bar says which ones go."""
    words = [str(r).strip().lower() for r in reasons or () if str(r).strip()]
    if not words:
        return "flagged"
    if len(words) == 1:
        return f"{words[0]}-flagged"
    return ", ".join(f"{w}-" for w in words[:-1]) + f" or {words[-1]}-flagged"


def leave_out_words(left, of, applied=False, name=None, reasons=None) -> str:
    """The leave-out bar (UX-R5-04): a proposal until it is applied, then what was done. `reasons`: the flags it
    leaves out ("Leave out 631 edge-flagged cells?")."""
    stay = of - left
    said = flag_words(reasons)
    if applied:
        return f"{left:,} {said} cells left out; {stay:,} stay in {name or 'the filtered data'}."
    return f"Leave out {left:,} {said} cells? {stay:,} would stay. Nothing is deleted."


def _gates_changed(cell, document) -> str:
    """Why a Cell types result no longer matches the gates, or ""."""
    from plexora.plugins.scimap.server import gates

    used = ((cell.get("run") or {}).get("effective") or {}).get("gates")
    if not used:
        return ""
    try:
        now = gates.revision(document)
    except Exception:  # noqa: BLE001
        return ""
    if now in (used, cell.get("gates_kept")):
        return ""
    return "The gates changed in Gating since this ran."


INTERRUPTED = "Plexora was closed while this step ran."


def _reconcile(document):
    """A job that no longer exists (the app restarted mid-run) leaves its step
    failed as "interrupted", with its previous result intact (QA-STATE-03):
    the run's pending write in the bridge is put back from the kept copy
    (commit.recover), what it added is dropped, and its version record says
    Interrupted instead of Running for ever."""
    changed = False
    for cell in document["cells"]:
        job_id = cell.get("job_id")
        if job_id and runner.get(job_id) is None:
            cell["job_id"] = None
            message = _recover(document, cell)
            run = dict(cell.get("run") or {})
            if run.get("status") in (None, "queued", "running"):
                run.update(status="failed", error={"code": "interrupted", "message": message})
                cell["run"] = run
            elif message != INTERRUPTED:
                cell["interrupted"] = {"message": message, "at": time.time()}
            changed = True
    if changed:
        document = store.save(document)
    return document


def _recover(document, cell) -> str:
    """Put back what a vanished run of `cell` half wrote, and close its
    version record. Returns the words the step shows."""
    message = INTERRUPTED
    try:
        work = work_for(document, cell)
    except Exception:  # noqa: BLE001
        work = {}
    path = work.get("path")
    if cell.get("tool") == "prepare" and path and any(r.get("status") in ("queued", "running")
                                                      for r in store.runs(document["id"], cell["id"])):
        # Prepare writes a temporary file beside the working file and renames it at the end: stopped before the
        # rename, the working file is as it was, and the half-made copy is only taking room.
        from pathlib import Path

        try:
            Path(path).with_name(Path(path).stem + ".part.h5ad").unlink(missing_ok=True)
        except OSError:
            pass
        message = f"{INTERRUPTED} The data is as it was before: prepare it again to finish."
    ws = commit.workspace(path, create=False) if path and work.get("exists", True) else None
    for run_id, record in commit.records(ws).items():
        if record.get("notebook") != document["id"] or record.get("cell") != cell["id"] or commit.alive(record):
            continue
        try:
            with working.writing(path):
                out = commit.recover(ws, path, record)
        except Exception:  # noqa: BLE001 -- the step still says it was interrupted
            out = {"left": record.get("sections") or []}
        if out.get("restored"):
            message = f"{INTERRUPTED} The earlier result (v{out['restored']}) was put back."
        elif out.get("left"):
            message = f"{INTERRUPTED} Part of the new result may be in the file: run it again."
            lineage.mark(cell, "This step was interrupted while it wrote its result. Run it again.")
        elif out.get("dropped"):
            message = f"{INTERRUPTED} What it had written was removed."
    for run in store.runs(document["id"], cell["id"]):
        if run.get("status") in ("queued", "running") and run["run_id"] != (cell.get("run") or {}).get("run_id"):
            store.put_run(document["id"], {**run, "status": "failed", "finished_at": run.get("finished_at"),
                                           "error": {"code": "interrupted", "message": message}})
    return message


_SWEPT = False


def reconcile_all() -> int:
    """Once per process, on the first notebook list: reconcile every
    notebook a run was interrupted in (the startup half of QA-STATE-03).
    Returns how many were reconciled."""
    global _SWEPT
    if _SWEPT:
        return 0
    _SWEPT = True
    done = 0
    for item in store.list_all():
        try:
            document = store.load(item["id"])
            if any(c.get("job_id") and runner.get(c["job_id"]) is None for c in document.get("cells") or []):
                _reconcile(document)
                done += 1
        except Exception:  # noqa: BLE001 -- one notebook never stops the rest
            continue
    return done


# -- edits ----------------------------------------------------------------


#: Deleted steps kept with the notebook for Undo (C8).
DELETED_KEPT = 20

#: Ops that change only how the page shows a step: never refused as stale.
_LAYOUT_OPS = frozenset({"set_collapsed", "dismiss_interrupted", "dismiss_failure", "ignore_flags", "show_edit",
                         "fold_summary", "remove_summary", "restore_summary", "settle_doubt"})
#: Ops that change what a step's next run does: they move its `edited_rev`.
_SETTINGS_OPS = frozenset({"set_params", "reset_params", "switch", "set_data", "branch"})


def apply_ops(notebook_id, ops, expected_revision=None) -> dict:
    """`expected_revision`: the revision the page drew the notebook at. An op
    on a step whose settings changed after it (another tab, an agent) is
    refused with a conflict, so the page reloads that step's form; ops on
    steps nobody else touched apply, so a run finishing in between never
    refuses an edit (QA-STATE-06)."""
    def change(document):
        for op in ops or []:
            if op.get("id") and any(p.get("id") == op["id"] for p in document.get("pseudo") or []):
                raise RunError("invalid_input", "This is the record of a change, not a step to edit.")
            target = op.get("id") if op.get("op") not in _LAYOUT_OPS else None
            if target and expected_revision is not None:
                found = next((c for c in document["cells"] if c["id"] == target), None)
                if found is not None:
                    _check_revision(document, found, expected_revision)
            _apply(document, op)
            if target and op.get("op") in _SETTINGS_OPS:
                found = next((c for c in document["cells"] if c["id"] == target), None)
                if found is not None:
                    found["edited_rev"] = int(document.get("revision") or 0) + 1
                    # A setting the person changed makes the step theirs; a
                    # form's own first save (`auto`) does not.
                    if not op.get("auto"):
                        found.pop("staged", None)
                        if found.get("by"):
                            # A person's change on the assistant's step (or back) is said on it.
                            found["by"] = {**found["by"], "edited": not op.get("agent")}
            elif target and op.get("op") == "move_cell":
                found = next((c for c in document["cells"] if c["id"] == target), None)
                if found is not None:
                    found.pop("staged", None)
    store.mutate(notebook_id, change)
    for op in ops or []:
        if op.get("_move"):
            # The notebook's own folder follows its results.
            try:
                store.move(notebook_id, op["_move"])
            except OSError:
                pass
    return view(notebook_id)


def _after_last(order, before) -> int:
    """Where a step goes in `order`: right after the last of the steps that stood before it."""
    return max((order.index(i) + 1 for i in before if i in order), default=0)


def _order_kept(document) -> list:
    """The ids of the notebook's steps with the removed ones still among them, each where it stood: what a step is
    restored by. Several removed and put back in another order each came back at the place it had held in a shorter
    notebook: a UMAP that was step 4 returned as the last step (2027-01-01)."""
    order = [c["id"] for c in document["cells"]]
    for gone in document.get("deleted") or ():
        if "before" in gone and gone["cell"]["id"] not in order:
            order.insert(_after_last(order, gone["before"]), gone["cell"]["id"])
    return order


def _restored_at(document, gone) -> int:
    """The index a removed step comes back at: after the last step there that stood before it when it was removed."""
    if "before" not in gone:
        return gone["index"]    # removed before the order was kept
    return _after_last([c["id"] for c in document["cells"]], gone["before"])


def is_unused(document, cell) -> bool:
    """A step the page added from the tool list that was never used: no
    run, no job, no setting changed, not moved. Picking another tool
    replaces it."""
    return bool(cell.get("staged") and not cell.get("run") and not cell.get("job_id")
                and not runner.find(document["id"], cell["id"]))


def _find(document, cell_id):
    for cell in document["cells"]:
        if cell["id"] == cell_id:
            return cell
    # A pseudo-step (Label cells, Sample details): its history and versions.
    found = pseudo.find(document, cell_id)
    if found is not None:
        return found
    raise RunError("invalid_input", "That step no longer exists.")


def _measured(document) -> dict:
    """The working record with the size of a unit of its positions (`units.scale`): what a new step's lengths are
    worked out from."""
    work = document.get("working") or {}
    try:
        return {**work, "spatial_scale": units.scale(document, work)}
    except Exception:  # noqa: BLE001 -- lengths then stay in the positions' own unit
        return work


def _apply(document, op):
    kind = op.get("op")
    if summaries.apply(document, op):
        return
    if kind == "settle_doubt":
        from plexora.plugins.scimap.server import secondlook

        secondlook.settle(document, op)
        return
    if kind == "add_cell":
        tool_id = op.get("tool")
        if tool_id not in tools.TOOLS or tools.TOOLS[tool_id].get("viewer"):
            raise RunError("invalid_input", f"unknown tool {tool_id!r}")
        from plexora.plugins.scimap.server import workflow

        # A tool picked on the page in place of the last pick nobody used:
        # the unused step gives up its place to the new one, with no Undo
        # entry (there was nothing in it to keep).
        replaced_at = None
        old = next((c for c in document["cells"] if c["id"] == op.get("replace_staged")), None)
        if old is not None and is_unused(document, old):
            replaced_at = document["cells"].index(old)
            document["cells"].remove(old)
            op["_replaced"] = old["id"]
            if any(c.get("run") or c["tool"] == "gate" for c in document["cells"][replaced_at:]):
                # Steps have run after it since (gates applied): the new one may read them, so it comes last.
                replaced_at = None
        if not op.get("offer"):
            # A result's own offer (Merge 3 and 4, Leave flagged cells out) is
            # a step the result asks for: a guided analysis lets it through
            # (owner, 2026-12-05). Anything else waits for its stage.
            workflow.check_add(document, tool_id)
        measured = _measured(document) if tools.lengths(tool_id) else {}
        cell = _new_cell(tool_id, tools.lengths_kept(tool_id, op.get("params"), measured))
        if op.get("views"):
            # A shortcut row (Cell density) opens the step on one of its views: display only.
            from plexora.plugins.scimap.server import views as _views

            cell["views"] = _views.clean_panels(tool_id, op["views"]) or None
            shown = json.dumps(cell["views"] or [])
            cell["opened_as"] = next((k for k, row in tools.SHORTCUTS.items()
                                      if row["opens"] == tool_id and f'"{row["view"]}"' in shown), None)
        # Only a page's tool pick is staged; an agent's or a follow-up's step never is.
        if op.get("staged") and tool_id != "prepare":
            cell["staged"] = True
        if isinstance(op.get("by"), dict):
            # Who added it, when it was not the person: the assistant, with its conversation and message
            # (agentsteps.py). The step is an ordinary one in every other way.
            cell["by"] = {k: op["by"][k] for k in ("kind", "conversation", "turn", "role", "input", "measure") if op["by"].get(k)}
        if isinstance(op.get("taken"), dict):
            # Another notebook on this data has this step's result: the run takes it over (elsewhere.py).
            cell["taken"] = dict(op["taken"])
        # A radius from the cells' own spacing, for new steps only (PR-6). Polarization keeps its own 60 px:
        # at one ring of neighbors most cells have too few carriers to score.
        if tool_id != "polarization" and "radius" in {f["name"] for f in tools.TOOLS[tool_id].get("fields", [])} \
                and "radius" not in (op.get("params") or {}):
            radius = tools.derived_radius(measured)
            if radius:
                cell["params"]["radius"] = radius
        elif tool_id == "polarization" and "radius" not in (op.get("params") or {}) and units.per_px(measured):
            cell["params"]["radius"] = units.start(tools.defaults(tool_id)["radius"], measured)
        if tool_id == "distance" and "reach" not in (op.get("params") or {}):
            # Spatial distance's Count within: about the first ring of neighbors too.
            cell["params"]["reach"] = tools.derived_radius(measured) or cell["params"]["reach"]
        sized = tissueshare.STEPS.get(tool_id)
        if sized and sized["field"] not in (op.get("params") or {}):
            # Where two types meet, or a type gathers along an edge: squares 200 µm wide.
            cell["params"][sized["field"]] = tissueshare.side_for(document, document.get("working") or {},
                                                                  cell["params"].get("radius"))
        # A new step starts on the data last used (a subset just made, or the
        # one a step was switched to), unless the page says which.
        # ROIs too: labelled on all cells, a subset made before them never got the column, and no later step on it
        # could split by ROI.
        wanted = op.get("data_id") or document.get("data_current")
        if tool_id != "prepare" and wanted and data_object(document, wanted) is not None:
            cell["data_id"] = wanted
        _wait_for_pending(document, cell, op)
        if tool_id not in ("prepare", "regions", "subset"):
            _follow_producer(document, cell, cell["params"])
        if tool_id == "subset" and op.get("switch"):
            # QA-R5-12: the steps that asked for the filtered data move onto
            # this subset once it is made (`_register_subset`).
            known = {c["id"] for c in document["cells"]}
            cell["switch_after"] = [str(s) for s in op["switch"] if str(s) in known][:50]
        after = op.get("after")
        index = len(document["cells"])
        if replaced_at is not None:
            index = replaced_at
        elif after:
            for i, c in enumerate(document["cells"]):
                if c["id"] == after:
                    index = i + 1
        document["cells"].insert(index, cell)
        summaries.moved_on(document)
        op["_created"] = cell["id"]
    elif kind == "remove_cell":
        cell = _find(document, op["id"])
        if runner.find(document["id"], cell["id"]):
            raise RunError("invalid_input", "Stop the step before deleting it.")
        # A summary step's stored label was the column it read: deleting it
        # outdates and drops nothing (ARCHITECTURE-R5-08).
        # The result on show, not a failed rerun's attempt: that attempt's label (its new settings) was never
        # written, and readers of the shown column were left Done while it stayed in the file.
        label = lineage.label_of(lineage.shown_run(cell) or cell.get("run"))
        index = next(i for i, c in enumerate(document["cells"]) if c["id"] == cell["id"])
        before = _order_kept(document)
        before = before[:before.index(cell["id"])]
        document["cells"] = [c for c in document["cells"] if c["id"] != cell["id"]]
        summaries.step_removed(document, cell["id"], index)
        # C8: a deleted step is kept with the notebook, so its Undo lasts
        # past a reload (the last DELETED_KEPT of them).
        kept = {k: v for k, v in cell.items() if k not in ("state", "job", "chips", "choices", "stale_view")}
        document["deleted"] = ([d for d in document.get("deleted") or [] if d["cell"]["id"] != cell["id"]]
                               + [{"cell": kept, "index": index, "before": before, "at": time.time(),
                                   "dropped": bool((label or cell["tool"] == "python") and op.get("drop_column"))}])[-DELETED_KEPT:]
        shown = lineage.shown_run(cell)
        for made in sorted(lineage.columns_made(shown) - {label}) if cell["tool"] == "python" else ():
            _mark_dependents(document, made, f"{tools.TOOLS[cell['tool']]['name']} was deleted.")
        if label:
            _mark_dependents(document, label, f"{tools.TOOLS[cell['tool']]['name']} was deleted.")
        if op.get("drop_column") and cell["tool"] == "python":
            _drop_made(document, cell, shown)
        elif label and op.get("drop_column"):
            _drop_column(document, cell, label)
        off_removed(document)
    elif kind == "restore_deleted":
        # C8: the lasting Undo -- the step kept at its delete (the latest, or
        # `id`) comes back where it was.
        kept = document.get("deleted") or []
        found = next((d for d in reversed(kept) if not op.get("id") or d["cell"]["id"] == op["id"]), None)
        if found is None:
            raise RunError("invalid_input", "There is no deleted step to restore.")
        _apply(document, {"op": "restore_cell", "cell": found["cell"], "index": _restored_at(document, found)})
        op["_restored"] = found["cell"]["id"]
    elif kind == "restore_cell":
        # Undo of a delete: the step comes back as it was, run and all. Its
        # result is still in the working file (a quick delete never drops it).
        cell = op.get("cell") or {}
        if not isinstance(cell, dict) or cell.get("tool") not in tools.TOOLS or not cell.get("id"):
            raise RunError("invalid_input", "That step cannot be restored.")
        if any(c["id"] == cell["id"] for c in document["cells"]):
            raise RunError("invalid_input", "That step is already in the notebook.")
        cell = {k: v for k, v in cell.items() if k not in ("state", "job", "chips", "choices", "stale_view")}
        cell["job_id"] = None
        at = max(0, min(int(op.get("index", len(document["cells"]))), len(document["cells"])))
        document["cells"].insert(at, cell)
        summaries.step_restored(document, cell["id"])
        document["deleted"] = [d for d in document.get("deleted") or [] if d["cell"]["id"] != cell["id"]]
        name = tools.TOOLS[cell["tool"]]["name"]
        lineage.unmark(document["cells"], f"{name} was deleted.")
    elif kind == "move_cell":
        cell = _find(document, op["id"])
        cells = [c for c in document["cells"] if c["id"] != cell["id"]]
        to = max(0, min(int(op.get("to", 0)), len(cells)))
        cells.insert(to, cell)
        document["cells"] = cells
    elif kind == "set_params":
        cell = _find(document, op["id"])
        given = op.get("params") or {}
        if any(isinstance(given.get(name), str) for name in tools.lengths(cell["tool"])):
            given = tools.lengths_kept(cell["tool"], given, _measured(document))
        cell["params"] = {**cell.get("params", {}), **given}
        for key in op.get("clear") or []:
            cell["params"].pop(key, None)
        # A value the person set is theirs, no longer the pinned default.
        touched = set(given) | set(op.get("clear") or [])
        for one, other in tools.SURVIVAL_PAIR.items():
            if cell["tool"] == "survival" and one in touched and other not in touched \
                    and other in (cell.get("pinned") or []):
                cell["params"].pop(other, None)
                cell["pinned"] = [f for f in cell["pinned"] if f != other]
        if cell.get("pinned") and touched & set(cell["pinned"]):
            cell["pinned"] = [f for f in cell["pinned"] if f not in touched]
        _follow_producer(document, cell, given)
    elif kind == "reset_params":
        cell = _find(document, op["id"])
        # The new-step defaults, from one place (PRINCIPLES-25): Reset does
        # not quietly switch off what a new step starts with.
        cell["params"] = dict(NEW_STEP_PARAMS.get(cell["tool"], {}))
        cell.pop("pinned", None)
    elif kind == "show_edit":
        # History's switch between a step's edited version (v1-edit) and its own (owner 2026-12-16).
        cell = _find(document, op["id"])
        if op.get("shown", True):
            cell.pop("edit_off", None)
        else:
            cell["edit_off"] = True
    elif kind == "set_collapsed":
        cell = _find(document, op["id"]) if op.get("id") else None
        targets = [cell] if cell else document["cells"]
        for c in targets if cell else [*targets, *(document.get(summaries.KEY) or ())]:
            c["collapsed"] = bool(op.get("collapsed"))
    elif kind == "dismiss_interrupted":
        _find(document, op["id"]).pop("interrupted", None)
    elif kind == "dismiss_failure":
        # A failed step's message closed: the step reads as before the attempt (its last good run, else not
        # run). A failed attempt wrote nothing, so nothing else changes.
        cell = _find(document, op["id"])
        run = cell.get("run") or {}
        job = runner.get(cell["job_id"]) if cell.get("job_id") else None
        if job and job.get("status") in ("queued", "running"):
            raise RunError("invalid_input", "This step is running.")
        if run.get("status") == "failed":
            previous = run.get("previous")
            if previous:
                cell["run"] = previous
            else:
                cell.pop("run", None)
        cell.pop("job_id", None)
    elif kind == "set_review":
        # The QC review's draft decisions on a Check quality step (qcreview): saved as they are made.
        from plexora.plugins.scimap.server import qcreview

        qcreview.set_review(document, op)
    elif kind == "ignore_flags":
        # Check quality's flags kept and no longer said after it, for this run only (`flags_ignored`).
        cell = _find(document, op["id"])
        run = cell.get("run") or {}
        if cell.get("tool") != "quality" or run.get("status") != "done" or not run.get("run_id"):
            raise RunError("invalid_input", "Only a finished Check quality has flags to ignore.")
        if op.get("ignore", True):
            cell["flags_ignored"] = run["run_id"]
        else:
            cell.pop("flags_ignored", None)
    elif kind == "keep":
        kept = _find(document, op["id"])
        if (lineage.stale(kept) or {}).get("kind") == "imported":
            raise RunError("invalid_input", "This result came with the exported notebook. Run the step to make it here.")
        if not lineage.keepable(kept, document):
            # A summary step stores no result: there is nothing to keep once
            # its inputs moved (ARCHITECTURE-R5-03).
            raise RunError("invalid_input", lineage.REDRAW_REFUSED)
        if (lineage.derive(kept, document, {}) or {}).get("legacy"):
            raise RunError("invalid_input", lineage.OVERWRITTEN + " Run it again.")
        # The stamps it was read against now are accepted (proposal A2).
        lineage.keep(kept)
        if kept.get("tool") == "celltypes":
            from plexora.plugins.scimap.server import gates

            kept["gates_kept"] = gates.revision(document)
    elif kind == "switch":
        # "Clustering now writes leiden_r0p5: Switch": read the new name.
        cell = _find(document, op["id"])
        old, new = str(op.get("from") or ""), str(op.get("to") or "")
        inputs = (((cell.get("run") or {}).get("effective") or {}).get("inputs") or {})
        field = op.get("field") or next((f for f, column in inputs.items() if column == old), None)
        names = {f["name"] for f in tools.TOOLS[cell["tool"]].get("fields") or [] if f["kind"] == "column"}
        if not new or field not in names:
            raise RunError("invalid_input", "That step does not read that column.")
        lineage.switch(cell, field, new)
    elif kind == "set_data":
        # Which data a step works on. A result made on other data no longer
        # matches it: outdated, with the reason, never rerun by itself.
        cell = _find(document, op["id"])
        wanted = op.get("data_id") or MAIN
        target = data_object(document, wanted)
        if target is None:
            raise RunError("invalid_input", "That data is no longer in the notebook.")
        if cell.get("tool") == "prepare":
            raise RunError("invalid_input", "Prepare data makes the data; it does not work on it.")
        if cell.get("tool") == "subset" and wanted == f"d_{cell['id']}":
            raise RunError("invalid_input", "A subset cannot be made from itself.")
        before = data_id_of(document, cell)
        cell["data_id"] = wanted
        document["data_current"] = wanted
        document.pop("data_pending", None)
        if before != wanted:
            lineage.mark_done([cell], f"Now on {target['name']}; this result was made on other data.")
    elif kind == "set_subsets":
        # The Subset sheet's tree, as a whole: undo on the page sends the tree back as it was.
        from plexora.plugins.scimap.server import subsets

        try:
            nodes = subsets.normalise(document, op.get("nodes"))
        except ValueError as exc:
            raise RunError("invalid_input", str(exc)) from exc
        subsets.save(document, nodes)
        for node in nodes:
            # A built node's data takes its name.
            data_id = subsets.data_id_of_node(document, node) if node.get("cell") else None
            for entry in document.get("data") or []:
                if data_id and entry.get("id") == data_id:
                    entry["name"] = node["name"]
    elif kind == "rename_data":
        name = str(op.get("name") or "").strip()[:60]
        if not name:
            raise RunError("invalid_input", "Give the data a name.")
        for entry in document.get("data") or []:
            if entry.get("id") == op.get("data_id"):
                entry["name"] = name
    elif kind == "set_title":
        title = str(op.get("title") or "").strip()[:120]
        if title:
            document["title"] = title
    elif kind == "set_results_dir":
        document["results_dir"] = working.check_folder(op.get("path"))
        op["_move"] = document["results_dir"]
    elif kind == "set_memory":
        choice = op.get("memory")
        if choice not in ("auto", "memory", "stream"):
            raise RunError("invalid_input", "Memory is Automatic, In memory or Streamed.")
        document["memory"] = choice
    elif kind == "branch":
        # The version's settings become the step's, to change and run as a
        # new version whose parent is that one.
        cell = _find(document, op["id"])
        run = {r["version"]: r for r in _versions(document["id"], cell["id"])}.get(int(op.get("version", 0)))
        if run is None:
            raise RunError("invalid_input", "That version no longer exists.")
        cell["params"] = dict(run.get("params") or {})
        cell["base"] = run["version"]
    elif kind == "copy_version":
        cell = _find(document, op["id"])
        run = {r["version"]: r for r in _versions(document["id"], cell["id"])}.get(int(op.get("version", 0)))
        if run is None:
            raise RunError("invalid_input", "That version no longer exists.")
        params = {k: v for k, v in (run.get("params") or {}).items() if k != "label"}
        new = _new_cell(cell["tool"], params)
        index = next(i for i, c in enumerate(document["cells"]) if c["id"] == cell["id"])
        document["cells"].insert(index + 1, new)
        op["_created"] = new["id"]
    elif kind == "set_views":
        # How a step's result is drawn: display only. It never marks a result
        # outdated and drops no cached figure (each is cached by its view).
        from plexora.plugins.scimap.server import views as _views

        cell = _find(document, op["id"])
        cell["views"] = _views.clean_panels(cell["tool"], op.get("views"))
    elif kind == "set_display":
        cell = _find(document, op["id"])
        run = cell.get("run") or {}
        effective = run.get("effective") or {}
        effective["display"] = {**(effective.get("display") or {}), **(op.get("display") or {})}
        cell["params"] = {**cell.get("params", {}), **(op.get("display") or {})}
        if run:
            store.drop_result_cache(document["id"], run.get("run_id"))
    else:
        raise RunError("invalid_input", f"unknown operation {kind!r}")


# What a step read and made, and who goes out of date: the lineage seam.
_columns_made = lineage.columns_made
_reads = lineage.reads
_readers = lineage.readers
dependents = lineage.dependents


def _follow_producer(document, cell, given):
    """A step reads a column on the data its producer wrote it to
    (BEGINNER-02): Name groups after a Clustering on "Passed quality" works on
    "Passed quality", not on all cells where that column does not exist."""
    if cell.get("tool") in ("prepare", "regions", "subset"):
        return
    names = {f["name"] for f in tools.TOOLS.get(cell["tool"], {}).get("fields") or ()
             if f["kind"] == "column" and not f.get("display")}
    mine = cell.get("data_id") or MAIN
    for name in names & set(given or {}):
        column = given.get(name)
        if not column:
            continue
        here, _run = lineage.producer(document, column, mine)
        if here is not None and (here.get("data_id") or MAIN) == mine:
            return  # made on this step's own data
        if here is None:
            return  # not made by a step: a column of the data itself
        theirs = here.get("data_id") or MAIN
        if theirs in _ancestors(document, mine):
            return  # a subset cut from the producer's data carries its columns
        if data_object(document, theirs) is not None and theirs != mine:
            if theirs == MAIN:
                cell.pop("data_id", None)
            else:
                cell["data_id"] = theirs
            return


def compare_confirm(document, cell, work, roles=None) -> dict | None:
    """What Compare groups will compare and count, pre-filled and confirmed
    once before its first run (RC-5, PRINCIPLES-24): `{by, replicate, text}`.
    None once confirmed, after a run, or with nothing to compare."""
    params = cell.get("params") or {}
    # A description added anyway (owner D14) tests nothing, so there is no comparison to confirm.
    if params.get("confirmed") or params.get("describe") or tools.ran_on(cell):
        return None
    roles = roles if roles is not None else tools.column_roles(document, work)
    prefill = tools.compare_prefill(document, work, roles)
    by = params.get("by") or prefill["by"]
    replicate = params.get("replicate") or prefill["replicate"]
    if not by:
        return None
    from plexora.plugins.scimap.server import headlines

    # "counting each image once", never the image column's key ("each imageid once").
    one = headlines._replicate_word(replicate, headlines._words(work).get("sample") or "image")[0]  # noqa: SLF001
    return {"by": by, "replicate": replicate,
            "text": f"Compare {by}, counting each {one} once. Confirm before the first run."}


def _ancestors(document, data_id) -> set:
    """The data objects `data_id` was cut from, nearest first."""
    entries = {d["id"]: d for d in data_list(document)}
    out, at = set(), entries.get(data_id)
    while at and at.get("source") and at["source"] not in out:
        out.add(at["source"])
        at = entries.get(at["source"])
    return out


def scope_note(document, cell) -> dict | None:
    """BEGINNER-03: a step working on wider data than the latest filter made
    from it says so. `{text, data_id, subset}` or None. A filter that keeps
    under half of the cells is a group picked to look at (the T cells, the
    PD-1 positive ones), not cells left out: a step beside it says nothing."""
    if cell.get("tool") in ("prepare", "regions", "subset", "gate"):
        return None
    mine = cell.get("data_id") or MAIN
    cells = document.get("cells") or []
    index = next((i for i, c in enumerate(cells) if c["id"] == cell["id"]), None)
    if index is None:
        return None
    entries = {d["id"]: d for d in data_list(document)}
    for i in range(index - 1, -1, -1):
        other = cells[i]
        if other.get("tool") != "subset" or (other.get("run") or {}).get("status") != "done":
            continue
        made = ((other["run"].get("effective") or {}).get("data") or {})
        narrower = entries.get(made.get("id"))
        source = made.get("source") or (narrower or {}).get("source") or MAIN
        if narrower is None or source != mine or made.get("id") == mine:
            continue
        wide, narrow = (entries.get(mine) or {}).get("n_cells"), narrower.get("n_cells")
        if not wide or narrow is None or wide <= narrow:
            return None
        if 2 * narrow < wide:
            continue
        return {"text": f"Includes {int(wide) - int(narrow):,} cells you left out in step {i + 1:02d}.",
                "data_id": narrower["id"], "name": narrower.get("name"), "subset": other["id"],
                "left_out": int(wide) - int(narrow)}
    return _flagged_note(document, cell, mine, index)


def _flagged_note(document, cell, mine, index) -> dict | None:
    """QA-R5-12: a step after Check quality, on the data it flagged, while no
    leave-out exists yet, says it "includes 7,352 flagged cells"; the page's
    one click adds the leave-out and moves this step onto it (`switch_after`)."""
    if cell.get("tool") == "quality":
        return None
    cells = document.get("cells") or []
    for i in range(index - 1, -1, -1):
        other = cells[i]
        run = other.get("run") or {}
        if other.get("tool") != "quality" or run.get("status") != "done":
            continue
        if (other.get("data_id") or MAIN) != mine:
            return None
        label = (run.get("effective") or {}).get("label")
        if not label or _leave_out_step(document, label, other["id"]) is not None \
                or flags_ignored(document, other):
            return None
        flagged = _flagged_count(document, run)
        if not flagged:
            return None
        # The one click opens Check quality's QC review; its Apply moves this step onto Passed quality.
        return {"text": f"Includes {flagged:,} flagged cells.", "data_id": None, "name": "Passed quality",
                "quality": other["id"], "flagged": flagged, "review": other["id"]}
    return None


def flags_ignored(document, cell) -> bool:
    """Whether the person chose to keep this Check quality run's flagged cells and not be told again
    (`ignore_flags`): set on that run, with no leave-out made from it. Keyed to the run, so a new run asks
    again. The flag column stays in the data and the leave-out stays on offer."""
    run = cell.get("run") or {}
    if cell.get("tool") != "quality" or run.get("status") != "done" or not run.get("run_id"):
        return False
    # Stored as the run's id; a step's view says True once it has checked the run (`_cell_view`).
    if cell.get("flags_ignored") not in (True, run["run_id"]):
        return False
    label = (run.get("effective") or {}).get("label")
    return not (label and _leave_out_step(document, label, cell["id"]) is not None)


_QUALITY_PLANS: dict = {}


def quality_plan(notebook_id, cell_id) -> dict:
    """What a Check quality step would run on this data, for its card before the run: `{checks: [{key, title,
    text}], order: [key], slide: bool}`, the checks in the review's order and `order` the order they run in. Planned only (nothing runs); kept per settings and
    working file. `checks` is empty when the data is not prepared or the plan cannot be made yet."""
    import json

    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    if cell.get("tool") != "quality":
        raise RunError("invalid_input", "Only a Check quality step has checks to list.")
    work = work_for(document, cell_id)
    if not work.get("exists"):
        return {"checks": [], "order": [], "slide": False}
    params = {**tools.ran_on(cell), **(cell.get("params") or {})}
    key = (notebook_id, cell_id, json.dumps(params, sort_keys=True, default=str), work.get("mtime"),
           json.dumps((document.get("context") or {}).get("projects") or [], sort_keys=True, default=str))
    if key in _QUALITY_PLANS:
        return _QUALITY_PLANS[key]
    try:
        effective = tools.effective("quality", params, work, document, cell_id)
    except Exception:  # noqa: BLE001 -- the card lists nothing; the run says what is missing
        return {"checks": [], "order": [], "slide": False}
    out = {"checks": tools.quality_steps(effective), "order": tools.quality_run_order(effective),
           "slide": bool(((effective.get("checks") or {}).get("slide")))}
    if len(_QUALITY_PLANS) > 64:
        _QUALITY_PLANS.clear()
    _QUALITY_PLANS[key] = out
    return out


def _flagged_count(document, run) -> int:
    """How many cells a Check quality run flagged, from its kept summary."""
    if not document.get("id") or not run.get("run_id"):
        return 0
    try:
        body = store.get_result(document["id"], run["run_id"]) or {}
    except Exception:  # noqa: BLE001 -- no summary kept: nothing said
        return 0
    return int(body.get("flagged") or 0)


def _mark_dependents(document, label, reason):
    lineage.mark_readers(document, label, reason)


def clash(document, cell, work, effective) -> dict | None:
    """A real clash (owner D1, ADVQA-R4-07): the step would write a column
    that is in the file and is not its own current result -- another step's,
    another notebook's, or one that came with the imported file. A step's
    own rerun is no clash: it replaces its own result, kept as a version.

    `{name, kind: step|notebook|imported, from, keep_both}` or None."""
    from plexora.plugins.scimap.server import sharing

    label = effective.get("label")
    tool = tools.TOOLS.get(cell["tool"]) or {}
    if not label or not effective.get("key"):
        return None
    if label in ((effective.get("regions") or {}).get("added") or {}):
        return None  # a column of the data chosen for ROI labels: added to, with the column kept (regionstep.BEFORE)
    # The slot the typed name lands in: an obs column, an obsm entry (UMAP)
    # or a layer (Normalize). A name equal to one already there is the same
    # question, Overwrite or Keep both (WP08 left, ADVQA-R4-07).
    slot = CLASH_SLOTS.get(tool.get("produces"))
    if slot is None:
        # A table is kept beside the data under its name: one a step of another kind goes by would take that step's
        # own record (an interaction called `tumor_types`, as the cell types it reads).
        made, _run = lineage.producer(document, label, data_id_of(document, cell))
        if made is None or made["tool"] == cell["tool"] or label not in _slot_names(work, "obs"):
            return None
        slot = "obs"
    names = _slot_names(work, slot)
    if label not in names:
        return None
    shown = lineage.shown_run(cell) or {}
    kind, source = None, None
    if (shown.get("effective") or {}).get("label") == label:
        # Its own column -- unless another notebook or another step of this
        # one wrote it since. A program outside Plexora (or a crash) leaves it
        # the step's own: the rerun repairs it.
        moved = lineage.moved(shown, document)
        record = (lineage.workspace_sections(shown["lineage"]["file"]) or {}).get(moved[0]["section"]) \
            if moved else None
        other = sharing.writer_notebook(record, document) if record else None
        step = _writer_step(document, record) if record and not other else None
        if other:
            kind, source = "notebook", other
        elif step is not None and step["id"] != cell["id"]:
            kind, source = "step", tools.TOOLS[step["tool"]]["name"]
        elif not (shown.get("adopted") and sharing.writers_elsewhere(document, label, work.get("path"))):
            return None
    if kind is None:
        made, _run = lineage.producer(document, label, data_id_of(document, cell))
        if made is not None and made["id"] != cell["id"]:
            kind, source = "step", tools.TOOLS[made["tool"]]["name"]
    if kind is None:
        elsewhere = sharing.writers_elsewhere(document, label, work.get("path"))
        if elsewhere:
            kind, source = "notebook", elsewhere[0]
    if kind is None and cell["tool"] == "regions":
        from plexora.plugins.scimap.server import regionstep

        if label in regionstep._own_outputs(document, cell["id"]):  # noqa: SLF001
            return None  # a column of an earlier run whose categories moved out, chosen again
    if kind is None and label in set(tools.own_names(cell).values()):
        # Its own column from earlier settings, kept as a version when the step moved on: no clash.
        return None
    if kind is None:
        kind = "imported"
    if kind == "notebook" and cell.get("taken"):
        from plexora.plugins.scimap.server import elsewhere as _elsewhere

        if _elsewhere.twin(document, cell, effective):
            return None  # the same result: the step takes it over and writes nothing
    said = {"step": f"from the {source} step", "notebook": f"from the notebook “{source}”",
            "imported": "from the imported file"}[kind]
    return {"name": label, "kind": kind, "from": said, "source": source, "slot": slot,
            "keep_both": sharing.keep_both_name(label, names)}


#: Where each kind of step's typed name is written, for `clash`.
CLASH_SLOTS = {**{p: "obs" for p in tools.COLUMN_PRODUCTS}, "embedding": "obsm", "layer": "layers",
               "representation": "obsm"}


def _slot_names(work, slot) -> set:
    if slot == "obs":
        return {c["name"] for c in work.get("columns") or []}
    if slot == "obsm":
        return {str(k) for k in work.get("obsm") or []}
    return {str(k) for k in work.get("layers") or []} - {"X"}


def _writer_step(document, record):
    """The step of this notebook whose run wrote a bridge section, or None."""
    execution = str((record or {}).get("execution_id") or "")
    run_id = execution[len("ex_scimap_"):] if execution.startswith("ex_scimap_") else None
    from plexora.plugins.scimap.server import sharing

    for c in document.get("cells") or [] if run_id else []:
        if run_id in sharing.run_ids(c):
            return c
    return None


IMPORTED = "imported"


def _keep_imported(notebook_id, path, name, slot="obs") -> dict | None:
    """Before Overwrite replaces a column (an obsm entry, a layer) that came
    with the imported file, keep it as version 0, so the choice can be undone
    (BEGINNER-R4-02). The caller holds `working.writing(path)`."""
    dest = store.notebook_dir(notebook_id) / IMPORTED / working.safe_name(name)
    if versions.is_saved(dest):
        return {"name": name, "dir": str(dest)}
    saved = versions.save(path, [f"{slot}:{name}"], name, dest)
    if saved.get("refused"):
        return None
    return {"name": name, "dir": str(dest), "at": time.time()}


def restore_imported(notebook_id, cell_id, timeout=600) -> dict:
    """Put the imported column a step overwrote back (its version 0)."""
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    if _busy(notebook_id, cell):
        raise RunError("invalid_input", "Wait for the step to finish first.")
    kept = (cell.get("imported") or {})
    dest = kept.get("dir")
    if not dest or not versions.is_saved(Path(dest)):
        raise RunError("invalid_input", "No imported column is kept for this step.")
    work = work_for(document, cell)

    def change(doc):
        c = _find(doc, cell_id)
        c.pop("imported", None)
        lineage.mark(c, f"The imported {kept['name']} was put back.")
        lineage.mark_readers(doc, kept["name"], f"The imported {kept['name']} was put back.", skip=cell_id)

    def work_fn(job):
        with working.writing(work["path"]):
            with commit.committed(work["path"], versions.sections_of(Path(dest)), what="restore_imported"):
                versions.restore(work["path"], Path(dest))
            store.mutate(notebook_id, change)  # in the job (ARCHITECTURE-R2-03)
        return True

    job = runner.submit(runner.Job("restore", work_fn, notebook_id=notebook_id, cell_id=cell_id,
                                   label=f"Putting back the imported {kept['name']}"))
    _await_write(job, timeout)
    return view(notebook_id)


def _drop_column(document, cell, label):
    work = work_for(document, cell)
    if not work.get("exists"):
        return
    still = any(label in set(((c.get("run") or {}).get("effective") or {}).get("inputs", {}).values())
                for c in document["cells"])
    if still:
        return
    from plexora.plugins.scimap.server import sharing

    # On a shared file, a column another notebook reads (or wrote) is never
    # dropped: the step goes, the column stays (ADVQA-R4-05).
    if sharing.readers_elsewhere(document, [label], work["path"]) or \
            sharing.writers_elsewhere(document, label, work["path"]):
        return
    from plexora.plugins.scimap.server.adapter import drop_result

    def go(job):
        from plexora.plugins.scimap.server import regionstep

        # A column of the data the ROIs step added labels to goes back as it came; it is never dropped.
        added = regionstep.added_to(lineage.shown_run(cell)) if cell.get("tool") == "regions" else {}
        with working.writing(work["path"]):
            regionstep.put_back(work["path"], added)
            return {"dropped": [] if label in added else drop_result(work["path"], label)}

    runner.submit(runner.Job("drop", go, notebook_id=document["id"], label=f"Removing {label}"))


def _drop_made(document, cell, run):
    """A deleted Python step's columns, layers and the rest go from the data; a column something still reads stays."""
    from plexora.plugins.scimap.server import adapter, pystep, sharing

    work = work_for(document, cell)
    read = {v for c in document["cells"] for v in ((((c.get("run") or {}).get("effective") or {}).get("inputs") or {}).values())}
    gone = [s for s in pystep.made_by(run) if s.partition(":")[2] not in read] if work.get("exists") else []
    gone = [s for s in gone if not s.startswith("obs:") or not (
        sharing.readers_elsewhere(document, [s[4:]], work["path"]) or sharing.writers_elsewhere(document, s[4:], work["path"]))]
    if not gone:
        return

    def go(job):
        with working.writing(work["path"]), commit.committed(work["path"], (), what="drop"):
            return {"dropped": adapter.drop_elements(work["path"], gone)}

    runner.submit(runner.Job("drop", go, notebook_id=document["id"], label=f"Removing what {pystep.title(cell.get('params'))} made"))


# -- runs -----------------------------------------------------------------


def _busy(notebook_id, cell):
    """The step's own run while it is queued or running. A finished run's job
    that is still drawing its figures does not count: the step is done."""
    job = runner.find(notebook_id, cell["id"])
    return job if job is not None and job.id == cell.get("job_id") else None


#: Stages a Gate cells save says once the viewer has answered its writes.
VIEWER_SAVED = "Saved to the viewer"
VIEWER_REFUSED = "The viewer refused some gates"


_enqueue_guard = threading.Lock()
_enqueue_locks: dict = {}


def _enqueue_lock(notebook_id) -> threading.RLock:
    """One lock per notebook from the busy check to the job's submission, so
    a double-click, two tabs or the page and an agent never queue one step
    twice (ARCHITECTURE-06). Re-entrant: a run queues its Regions first."""
    with _enqueue_guard:
        return _enqueue_locks.setdefault(notebook_id, threading.RLock())


def _check_revision(document, cell, revision):
    """The page ran (or edited) the step from the notebook as it was at
    `revision`. When the step's settings changed after that, in another tab
    or by an agent, its form is stale: refuse, so it reloads (QA-STATE-06)."""
    if revision is None:
        return
    try:
        seen = int(revision)
    except (TypeError, ValueError):
        return
    if int(cell.get("edited_rev") or 0) > seen:
        raise store.ConflictError(document.get("revision"))


def run_cell(notebook_id, cell_id, *, sample=None, initiated_by="viewer", auto=False,
             on_clash=None, confirm=False, keep_as=None, revision=None) -> dict:
    """Queue a step's run. `auto` is Regions from the viewer following the
    viewer: the run replaces the current version instead of adding one, and
    the steps that read its columns go outdated with the viewer as the reason.

    `on_clash` answers a real clash of its result name (owner D1):
    "overwrite", or "keep_both", which runs a sibling step that writes
    `<name>_<yymmdd>_<hhmmss>` while this step and its readers stay as they
    are. `confirm` answers Prepare again on a shared file. `revision` is the
    notebook revision the page's form was drawn from (QA-STATE-06)."""
    try:
        with _enqueue_lock(notebook_id):
            return _run_cell(notebook_id, cell_id, sample=sample, initiated_by=initiated_by, auto=auto,
                             on_clash=on_clash, confirm=confirm, keep_as=keep_as, revision=revision)
    except RunError as exc:
        usage.run_refused(notebook_id, cell_id, exc, initiated_by=initiated_by, auto=auto)
        raise


def _run_cell(notebook_id, cell_id, *, sample, initiated_by, auto, on_clash, confirm, keep_as, revision):
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    if cell.get("pseudo"):
        raise RunError("invalid_input", "This is the record of a change, not a step to run.")
    if _busy(notebook_id, cell):
        raise RunError("invalid_input", "This step is already queued.", {"reason": "queued"})
    _check_revision(document, cell, revision)
    status = install.probe()
    if not status["compatible"]:
        raise RunError("not_installed", "SCIMAP Pro is not installed here." if not status["installed"]
                       else f"SCIMAP Pro {status['version']} is older than this notebook needs.")
    tool_id = cell["tool"]
    if on_clash == "keep_both":
        return _keep_both(notebook_id, cell, sample=sample, keep_as=keep_as)
    if tool_id == "subset" and (cell.get("params") or {}).get("node"):
        document, cell = _onto_base(notebook_id, document, cell)
    if tool_id == "quality" and data_id_of(document, cell) == MAIN:
        # What counts as an image decides what Check quality measures per image: the tissue pieces Prepare found
        # are answered first, on its card (pieces.py).
        from plexora.plugins.scimap.server import pieces

        blocked = pieces.blocked(document, work_of(document))
        if blocked:
            raise RunError("precondition_missing", blocked)
    from plexora.plugins.scimap.server import sharing

    path = work_for(document, cell).get("path") or (document.get("working") or {}).get("path")
    if path:
        # Another notebook's Run all on this file finishes queueing first, so
        # this run waits behind its whole chain (BEGINNER-R4-03).
        sharing.wait_for_chain(path)
    # Checked now so a refusal reaches the button at once -- unless another
    # step of this notebook is queued ahead, whose result this one may read
    # (Run all): then the arguments are settled when the step starts.
    # A figure being drawn is not a step ahead (ARCHITECTURE-R5-07).
    ahead = any(j["cell_id"] != cell_id for j in runner.active(notebook_id, draws=False))
    now = None
    if not ahead:
        now = _effective_now(document, cell_id, tool_id, sample, confirm=confirm, on_clash=on_clash)
    run_id = "run_" + secrets.token_hex(6)
    known = _versions(notebook_id, cell_id)
    # A new version comes from the one on show (the last good result), not
    # from a failed attempt after it -- unless the user branched from one.
    shown = _shown_run(cell) or {}
    current = shown.get("version") or _version_of(known, shown.get("run_id"))
    stamp = {"version": max([r["version"] for r in known] or [0]) + 1,
             "parent": cell.get("base") or current,
             "params": dict(cell.get("params") or {})}
    if auto and shown.get("run_id"):
        run_id = shown["run_id"]
        stamp = {"version": current or stamp["version"] - 1, "parent": shown.get("parent"),
                 "params": dict(cell.get("params") or {}), "auto": True}
        store.drop_result_cache(notebook_id, run_id)

    def work_fn(job):
        if not stamp.get("auto"):
            # The number is taken when the run starts, from the runs recorded
            # by then: two runs never share one (ARCHITECTURE-06).
            stamp["version"] = max([r["version"] for r in _versions(notebook_id, cell_id)] or [0]) + 1
        try:
            effective = _effective_now(store.load(notebook_id), cell_id, tool_id, sample,
                                       confirm=confirm, on_clash=on_clash)
        except RunError as exc:
            now = time.time()
            _finish(notebook_id, cell_id, {"run_id": run_id, "cell_id": cell_id, "tool": tool_id,
                                           "started_at": now, "finished_at": now, "status": "failed",
                                           "error": exc.to_dict(), **stamp})
            raise
        _pin(notebook_id, cell_id, tool_id, effective, stamp)
        stamp["initiated_by"] = initiated_by
        return _execute(notebook_id, cell_id, run_id, tool_id, effective, job, stamp)

    job = runner.Job("run", work_fn, notebook_id=notebook_id, cell_id=cell_id,
                     label=tools.TOOLS[tool_id]["name"] + (" (making its cells again)" if initiated_by == "rebuild"
                                                    else " (following the viewer)" if auto else ""))

    def mark(document):
        c = _find(document, cell_id)
        c["job_id"] = job.id
        if auto:
            c["regions_running"] = (c.get("regions_pending") or {}).get("fingerprint")
        if not (auto and c["tool"] in FOLDS):
            c["collapsed"] = False
        c.pop("base", None)
        if not c.get("folder"):
            index = next(i for i, x in enumerate(document["cells"]) if x["id"] == cell_id)
            c["folder"] = versions.step_folder(store.notebook_dir(notebook_id), c, index)
    if not auto and initiated_by != "subset_first":
        # A step on a subset of the tree whose build is missing or out of date
        # (its filter, or one above it, changed) queues that build first; its
        # own base is built first in turn.
        for maker_id in _subset_builds_first(document, cell):
            try:
                _run_cell(notebook_id, maker_id, sample=None, initiated_by="subset_first", auto=False,
                          on_clash=None, confirm=False, keep_as=None, revision=None)
            except RunError:
                pass
    if now is not None and not auto:
        # Regions from the viewer is the only writer of region columns
        # (ARCHITECTURE-08): a step reading regions the viewer changed since
        # queues that Regions step's own run first, ahead of itself.
        for regions_id in _stale_regions(document, work_for(document, cell), now, cell_id):
            if _busy(notebook_id, _find(document, regions_id)):
                continue
            try:
                _run_cell(notebook_id, regions_id, sample=None, initiated_by="regions_first", auto=True,
                          on_clash=None, confirm=False, keep_as=None, revision=None)
            except RunError:
                pass
    store.mutate(notebook_id, mark)
    usage.run_of(job, document, cell, initiated_by=initiated_by, auto=auto)
    runner.submit(job)
    out = {"job_id": job.id, "run_id": run_id}
    waiting = sharing.reserved_by(path, notebook_id) if path else None
    if waiting:
        out["waiting_for"] = waiting
    return out


def _onto_base(notebook_id, document, cell):
    """A tree node's Subset step reads from the node's base as it is now (an
    ancestor built since moves it there). Returns the document and step as
    stored after."""
    from plexora.plugins.scimap.server import subsets

    nodes = subsets.nodes_of(document)
    node = subsets.find(nodes, cell["params"]["node"])
    if node is None:
        return document, cell
    base, _ = subsets.base_of(document, nodes, node["id"])
    if (cell.get("data_id") or MAIN) == base:
        return document, cell

    def move(doc):
        _find(doc, cell["id"])["data_id"] = base
    store.mutate(notebook_id, move)
    document = store.load(notebook_id)
    return document, _find(document, cell["id"])


def _subset_builds_first(document, cell) -> list:
    """The Subset steps of the tree to run before `cell`, base first: the one
    that makes the data `cell` works on, when its file is missing or its
    build is out of date, and so on up."""
    from plexora.plugins.scimap.server import subsets

    out, seen = [], set()
    current = cell
    while True:
        data_id = current.get("data_id") or MAIN
        if data_id == MAIN or data_id in seen:
            break
        seen.add(data_id)
        obj = data_object(document, data_id) or {}
        maker = next((c for c in document.get("cells") or [] if c["id"] == obj.get("cell_id")), None)
        if maker is None or not (maker.get("params") or {}).get("node") or runner.find(document["id"], maker["id"]):
            break
        missing = not obj.get("path") or not os.path.isfile(obj["path"])
        shown = lineage.shown_run(maker)
        stale = shown is None or missing or (lineage.stale(maker) or subsets.changed(document, maker, shown))
        if not stale:
            state, _why, _derived = _shown_state(maker, document, {})
            stale = state == "outdated"
        if stale:
            out.insert(0, maker["id"])
        current = maker
    return out


def _keep_both(notebook_id, cell, sample=None, keep_as=None) -> dict:
    """Keep both (owner D1, BEGINNER-R4-01): a sibling step, a copy of this
    one that writes `<name>_<yymmdd>_<hhmmss>`, is added after it and run.
    This step, and every step reading its column, stay as they are."""
    document = store.load(notebook_id)
    effective = _effective_now(document, cell["id"], cell["tool"], sample, on_clash="overwrite")
    found = effective.get("overwrite") or _kept_name(document, cell, effective)
    if not found:
        # The name is not in the file any more: an ordinary run.
        return run_cell(notebook_id, cell["id"], sample=sample)
    name = found["keep_both"]
    # The name the radio showed, when it is still free.
    columns = {c["name"] for c in work_for(document, cell).get("columns") or []}
    if keep_as and str(keep_as).startswith(found["name"] + "_") and keep_as not in columns \
            and len(str(keep_as)) <= len(name) + 4:
        name = str(keep_as)
    params = {**(cell.get("params") or {}), "label": name}
    params.pop("on_clash", None)
    readers = [c["id"] for c in lineage.readers(document, [found["name"]])]
    created = {}

    def add(doc):
        sibling = _new_cell(cell["tool"], params)
        sibling["params"] = params
        if cell.get("data_id"):
            sibling["data_id"] = cell["data_id"]
        sibling["kept_both"] = {"name": found["name"], "from": found["from"], "readers": readers}
        index = next(i for i, c in enumerate(doc["cells"]) if c["id"] == cell["id"])
        doc["cells"].insert(index + 1, sibling)
        created["id"] = sibling["id"]
    store.mutate(notebook_id, add)
    out = run_cell(notebook_id, created["id"], sample=sample)
    return {**out, "cell_id": created["id"], "kept_both": name}


def _kept_name(document, cell, effective) -> dict | None:
    """Keep both was asked and `clash` finds none (the step's own column,
    changed by a program outside Plexora): while the name is in the file the
    answer is still a sibling, never a plain run over it (QA-R5-04)."""
    from plexora.plugins.scimap.server import sharing

    label = effective.get("label")
    slot = CLASH_SLOTS.get((tools.TOOLS.get(cell["tool"]) or {}).get("produces"))
    if not label or slot is None:
        return None
    names = _slot_names(work_for(document, cell), slot)
    if label not in names:
        return None
    own = ((lineage.shown_run(cell) or {}).get("effective") or {}).get("label") == label
    said = f"from the {tools.TOOLS[cell['tool']]['name']} step" if own else "from the file"
    return {"name": label, "from": said, "keep_both": sharing.keep_both_name(label, names)}


def _pin(notebook_id, cell_id, tool_id, effective, stamp):
    """Store the columns this run resolved for the fields left empty, marked
    default (proposal A5): the form shows them and a rerun reads them."""
    found = {}

    def change(doc):
        c = _find(doc, cell_id)
        made = tools.pins(tool_id, c.get("params"), effective)
        if not made:
            return
        c["params"] = {**(c.get("params") or {}), **made}
        c["pinned"] = sorted(set(c.get("pinned") or ()) | set(made))
        found.update(made)
    store.mutate(notebook_id, change)
    if found:
        stamp["params"] = {**stamp.get("params", {}), **found}


def prepare_plan(document, folder=None) -> dict:
    """What this notebook's Prepare will do (`working.plan`), with its own
    settings and its own file: a notebook's copy is the file it remakes, so
    the Output card names that file (BEGINNER-R5-14, POWER-USER-R5-09)."""
    cell = next((c for c in document.get("cells") or [] if c.get("tool") == "prepare"), None) or {}
    options = prepare_options(document, cell.get("params") or {})
    options.pop("metadata", None)
    return working.plan(document["context"], folder if folder is not None else document.get("results_dir"), options)


def prepare_options(document, params) -> dict:
    """Prepare's options from its step's params: what the plan and the run both read."""
    own = document.get("working") or {}
    drop = params.get("drop_dna")
    return {"markers": params.get("markers") or None, "log": params.get("log"),
            "strip": str(params.get("strip") or "").strip() or None,
            # {table's own name: new name}, from Preprocess's Marker names.
            # With the matches confirmed on Preprocess's Marker names across tables (panel.py's suggestions).
            "rename": {**(params.get("rename") or {}), **(params.get("match") or {})} or None,
            # Names written differently that the person keeps apart (panel.py matches the rest across tables).
            "keep_apart": list(params.get("keep_apart") or ()) or None,
            # Markers left out from the data card (one value in every cell), named as the working file has them.
            "leave_out": list(params.get("leave_out") or ()) or None,
            # DNA, AF and background are no markers: left out unless switched off for a flat table,
            # kept unless switched on for a table read as it is (working.drop_dna_default).
            "drop_dna": bool(drop) if drop is not None else working.drop_dna_default(
                document["context"]["projects"], own),
            "file": params.get("file"),
            "path": own.get("path") if own.get("copied_from") else None,
            # Prepared under another name, since the data's own was taken by someone else's file.
            "beside": own.get("path") if own.get("beside") else None,
            "metadata": _sample_metadata(document)}


def _effective_now(document, cell_id, tool_id, sample=None, *, confirm=False, on_clash=None) -> dict:
    """The step's exact call, from the notebook as it is now, or a refusal.

    `confirm`: Prepare again on a file other notebooks share. `on_clash`:
    "overwrite" or "keep_both", the answer when the step's result name is
    already in the file and is not its own (owner D1)."""
    from plexora.plugins.scimap.server import sharing

    cell = _find(document, cell_id)
    work = work_for(document, cell_id)
    if tool_id == "prepare":
        folder = document.get("results_dir")
        params = cell.get("params") or {}
        planned = prepare_plan(document, folder)
        if planned["problems"]:
            raise RunError("invalid_input", " ".join(planned["problems"]))
        shared = sharing.users(planned["path"], skip=document.get("id"),
                               context_id=document["context"].get("id")) if planned.get("exists") else []
        if shared and not confirm:
            names = " and ".join(f"“{u['title']}”" for u in shared)
            raise RunError("invalid_input",
                           f"{names} {'uses' if len(shared) == 1 else 'use'} this data too. "
                           "Preparing it again removes their results as well.",
                           {"reason": "shared", "notebooks": [u["title"] for u in shared]})
        return {"key": "io.readIntensityTable", "kwargs": {}, "label": None, "inputs": {},
                "results_dir": folder, "sample": sample,
                "options": prepare_options(document, params)}
    if not work.get("exists"):
        data_id = data_id_of(document, cell)
        if data_id != MAIN:
            obj = data_object(document, data_id)
            if obj is None:
                raise RunError("precondition_missing",
                               "This step's data was removed from the notebook; choose other data for it.")
            raise RunError("precondition_missing",
                           f"The file of {obj['name']} is missing; locate it, or rebuild it from its Subset step.")
        raise RunError("precondition_missing", "Prepare the data first.")
    from plexora.plugins.scimap.server import validate

    validate.check_run(document, work, tool_id)
    # A step that ran reads what it ran on, never the newest column
    # (PRINCIPLES-02): a run made before inputs were pinned is held to its record.
    params = {**tools.ran_on(cell), **(cell.get("params") or {})}
    if tool_id == "compare" and not params.get("confirmed") and not params.get("describe") \
            and not tools.ran_on(cell):
        prefill = compare_confirm(document, cell, work)
        raise RunError("invalid_input", prefill["text"] if prefill else "Confirm what to compare first.",
                       {"reason": "confirm", "confirm": prefill})
    try:
        effective = tools.effective(tool_id, params, work, document, cell_id)
        # Region columns the viewer changed since are rewritten by their own
        # Regions run, queued first by run_cell, never inside this run
        # (ARCHITECTURE-08).
    except tools.StepFirst as exc:
        raise RunError("invalid_input", str(exc), {"reason": "first", "first": exc.step, "params": exc.params}) from exc
    except ValueError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    found = clash(document, cell, work, effective)
    if found and on_clash not in ("overwrite", "keep_both"):
        noun = {"obsm": "embedding", "layers": "layer"}.get(found.get("slot"), "column")
        raise RunError("invalid_input", f"The {noun} {found['name']} already exists ({found['from']}).",
                       {"reason": "clash", "clash": found})
    if found and on_clash == "overwrite":
        effective["overwrite"] = found
    cap = licence.max_cells()
    if cap and work.get("n_cells", 0) > cap and effective.get("key"):
        raise RunError("license_required",
                       f"SCIMAP Pro Starter analyzes up to {cap:,} cells; this table has "
                       f"{work['n_cells']:,}. Add a license, or prepare a sample of the cells.",
                       {"reason": "limit_exceeded", "max_cells": cap, "n_cells": work["n_cells"]})
    return effective


def _stale_regions(document, work, effective, cell_id) -> list:
    """The Regions from the viewer steps a step must run before its own: those
    whose columns it reads and whose regions changed in the viewer since."""
    reads = set((effective.get("inputs") or {}).values()) | {(effective.get("display") or {}).get("color")}
    reads |= set(effective.get("reads_columns") or [])
    reads.discard(None)
    if not reads:
        return []
    from plexora.plugins.scimap.server import regionstep

    out = []
    for other in document.get("cells") or []:
        run = other.get("run") or {}
        if other.get("tool") != "regions" or other["id"] == cell_id or run.get("status") != "done":
            continue
        if not (_columns_made(run) & reads):
            continue
        try:
            if regionstep.current(document, work, other) is None:
                continue
        except ValueError:
            continue
        out.append(other["id"])
    return out


#: Seconds the viewer's regions must stay unchanged before Regions from the
#: viewer follows them: a reshape is several saves, and one rerun is enough.
SETTLE_SECONDS = 3.0


def sync_regions(notebook_id) -> dict:
    """Follow the viewer's regions: `{cell_id: pending}` for the page.

    Called from the page's poll. A change to the regions a Regions step uses
    is written into the notebook at once (`regions_pending`, with what
    changed); once it has held still for SETTLE_SECONDS and nothing of this
    notebook is running, the step reruns by itself, replacing its current
    version. Its readers go outdated; they are not rerun."""
    from plexora.plugins.scimap.server import regions as _regions
    from plexora.plugins.scimap.server import regionstep

    document = store.load(notebook_id)
    cells = [c for c in document.get("cells") or []
             if c.get("tool") == "regions" and (c.get("run") or {}).get("status") == "done"]
    if not cells:
        return {}
    now_digest = _regions.digest(document)
    if all(c.get("regions_seen") == now_digest and not c.get("regions_pending") for c in cells):
        return {}
    work = work_of(document)
    if not work.get("exists"):
        return {}
    updates, start = {}, []
    busy = bool(runner.active(notebook_id))
    for cell in cells:
        if cell.get("job_id"):
            continue
        change = regionstep.current(document, work, cell)
        if change is None:
            updates[cell["id"]] = {"regions_seen": now_digest, "regions_pending": None}
            continue
        pending = cell.get("regions_pending") or {}
        if pending.get("fingerprint") == change["fingerprint"]:
            if not busy and time.time() - float(pending.get("at") or 0) >= SETTLE_SECONDS:
                start.append(cell["id"])
            updates[cell["id"]] = {"regions_seen": now_digest}
            continue
        updates[cell["id"]] = {"regions_seen": now_digest, "regions_pending": {
            "fingerprint": change["fingerprint"], "diff": change["diff"],
            "text": _regions.describe_diff(change["diff"]) or "ROIs changed", "at": time.time()}}

    if updates:
        def change_fn(doc):
            for c in doc.get("cells") or []:
                for key, value in (updates.get(c["id"]) or {}).items():
                    c[key] = value
        store.mutate(notebook_id, change_fn)
    for cell_id in start[:1]:  # one at a time: the next poll starts the next
        try:
            run_cell(notebook_id, cell_id, initiated_by="sync", auto=True)
        except RunError:
            _no_rois_left(notebook_id, cell_id)
    document = store.load(notebook_id)
    return {c["id"]: c.get("regions_pending") for c in document.get("cells") or []
            if c.get("tool") == "regions" and c.get("regions_pending")}


def _no_rois_left(notebook_id, cell_id) -> None:
    """Every ROI is deleted, so the step cannot run: a column of the data it had added labels to goes back as it came."""
    from plexora.plugins.scimap.server import regionstep

    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    work = work_for(document, cell)
    held = {c["name"] for c in work.get("columns") or []}
    names = [n for n in regionstep.added_to(lineage.shown_run(cell)) if f"{n}{regionstep.BEFORE}" in held]
    if not names or (regionstep.current(document, work, cell) or {}).get("features"):
        return

    def go(job):
        with working.writing(work["path"]):
            return {"put_back": regionstep.put_back(work["path"], names)}

    runner.submit(runner.Job("restore", go, notebook_id=notebook_id, label=f"Putting back {', '.join(names)}"))


def _unverified(cell, document) -> bool:
    """A step showing a result an older Plexora made, which nothing could
    check (derived `not_verified`): "Re-run the notebook" runs it again."""
    return cell.get("tool") != "prepare" and lineage.is_done(cell) and \
        (lineage.derive(cell, document, {}) or {}).get("state") == "not_verified"


def run_all(notebook_id, unverified=False, outdated=False, retry=False) -> list:
    """Queue every step that needs a run, in order. The whole chain is
    queued while the working file is reserved for this notebook, so a Run all
    (or a single run) from another notebook on the same file queues behind
    it, never between its steps (BEGINNER-R4-03). `unverified`: "Re-run the
    notebook", which also runs every result an older Plexora made
    (ARCHITECTURE-R5-06). `outdated`: "Update all", only the steps with a result that is out of date, so one never
    run, or still to be confirmed, holds nothing up. `retry`: also the steps that had a result, went out of date and
    then failed on what they read, which may be there again."""
    from plexora.plugins.scimap.server import sharing

    document = store.load(notebook_id)
    due_states = ("outdated",) if outdated else ("idle", "failed", "outdated", "cancelled")
    again = {c["id"] for c in document["cells"] if (unverified and _unverified(c, document))
             or (retry and c.get("stale") and _cell_view(c, document, {}, {})["state"] == "failed")}
    # C8 (WP06 left): what is refused whatever runs before it is said now, every one of them: a Compare groups
    # never confirmed would otherwise fail only when its turn came. The other steps run: nothing reads its result.
    refused = []
    for cell in document["cells"]:
        if _cell_view(cell, document, {}, {})["state"] not in due_states \
                and cell["id"] not in again:
            continue
        if cell["tool"] == "compare" and not tools.ran_on(cell) \
                and not {**(cell.get("params") or {})}.get("confirmed"):
            try:
                prefill = compare_confirm(document, cell, work_for(document, cell))
            except Exception:  # noqa: BLE001 -- the refusal stands without a pre-fill
                prefill = None
            refused.append({"cell_id": cell["id"], "error": RunError(
                "invalid_input", prefill["text"] if prefill else "Confirm what to compare first.",
                {"reason": "confirm", "confirm": prefill}, title="Confirm the comparison first").to_dict()})
    unready = {r["cell_id"] for r in refused}
    queued = refused
    path = (document.get("working") or {}).get("path") or ""
    # The steps that read a step queued here go out of date only once it finishes, so a Run all stopped one
    # level down and needed a click per level. Everything downstream of a queued step comes along; a step
    # whose inputs turn out unchanged reuses its result (same call, same read stamps).
    due = {c["id"] for c in document["cells"]
           if _cell_view(c, document, {}, {})["state"] in due_states} | again
    reach = lineage.dependents(document)
    downstream = set()
    for cell_id in due:
        downstream |= set((reach.get(cell_id) or {}).get("direct") or ()) | set((reach.get(cell_id) or {}).get("later") or ())
    with sharing.chain(path, notebook_id, document.get("title") or "another notebook") as jobs:
        for cell in document["cells"]:
            if cell["id"] in unready:
                continue
            shown = _cell_view(cell, document, {}, {})
            state = shown["state"]
            if cell["id"] in downstream and cell["id"] not in due and cell["tool"] != "prepare" \
                    and (state == "done" or not outdated):
                state = "outdated"
            if (shown.get("derived") or {}).get("switch") and not lineage.stale(cell) and cell["id"] not in again:
                # The step it reads now writes another column (a rerun with other settings): it keeps
                # reading the old one until the person keeps it or switches. Running it again changes nothing.
                continue
            if state in due_states or cell["id"] in again:
                try:
                    queued.append(run_cell(notebook_id, cell["id"]))
                    jobs.append(queued[-1]["job_id"])
                except RunError as exc:
                    queued.append({"cell_id": cell["id"], "error": exc.to_dict()})
                    if cell["tool"] in tools.STAT_TOOLS:
                        # No step reads a Statistics result, so its refusal (too few samples, a column
                        # missing) holds back nothing after it: with 4 images Compare groups can never test,
                        # and stopping there left every later step unrun.
                        continue
                    break
    return queued


def cancel_cell(notebook_id, cell_id) -> bool:
    job = runner.find(notebook_id, cell_id)
    return runner.cancel(job.id) if job else False


def _execute(notebook_id, cell_id, run_id, tool_id, effective, job, stamp=None):
    """On the runner thread: run one step and record what happened."""
    from plexora.plugins.scimap.server import adapter, facets, registry

    started = time.time()
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    record = {"run_id": run_id, "cell_id": cell_id, "tool": tool_id, "started_at": started,
              "status": "running", "effective": effective, "software": software(),
              "licence": licence.state()["tier"], **(stamp or {}),
              "identity": _identity(document, effective, data_id_of(document, cell)),
              "inputs_at": _inputs_at(document, effective)}
    if tool_id != "prepare":
        try:
            record["facets"] = facets.for_run(document, work_for(document, cell_id), tool_id)
        except Exception:  # noqa: BLE001 -- a run without facets is never marked by them
            pass
        from plexora.plugins.scimap.server import validate

        left = validate.left_out_for(document, data_id_of(document, cell))
        if left:
            record["left_out"] = left
    store.put_run(notebook_id, record)
    if stamp:
        versions.write_params(_version_dir(notebook_id, cell, stamp["version"]), record)
    reused = None
    # Each call the step made, and what the adapter returned: its recorded
    # reads and writes (lineage.record).
    calls_made = []
    try:
        # A save (Gate cells) is never an earlier answer: it writes the viewer.
        if tool_id not in ("prepare", "gate") and not (stamp or {}).get("auto") \
                and effective.get("key") and effective.get("label"):
            from plexora.plugins.scimap.server import elsewhere

            reused = _reuse(notebook_id, cell, record, job) or elsewhere.outcome(notebook_id, cell, record, job)
        if reused is not None:
            outcome = reused
        elif tool_id == "prepare":
            document = store.load(notebook_id)
            target = (document.get("working") or {}).get("path")
            with working.writing(target):
                # Prepare writes a temporary file and renames it at the end:
                # until the rename, Cancel stops it at once (QA-DATA-09).
                stoppable = runner.interruptible(job)
                try:
                    with stoppable:
                        made = working.prepare(document["context"], effective["results_dir"],
                                               sample=effective.get("sample"), say=job.say,
                                               options=effective.get("options"), settle=stoppable.close,
                                               previous=document.get("working"),
                                               pieces_draft=((document.get("pieces_draft") or {}).get("answers")))
                except BaseException:
                    working.discard_partial()
                    raise
                for key in ("copied_from", "shared"):
                    # A notebook's own copy stays its own when prepared again.
                    if (document.get("working") or {}).get(key):
                        made[key] = document["working"][key]
                # Prepare always ends by asking SCIMAP Pro how it will read the
                # file; every later step opens it with the same setting.
                job.say("Asking SCIMAP Pro how to read it")
                from plexora.plugins.scimap.server import memory as _memory

                try:
                    made["reading"] = _memory.report(made["path"], document.get("memory") or "auto")
                except Exception as exc:  # noqa: BLE001 -- the card says it could not ask
                    made["reading"] = {"error": str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__}
                # Prepare's deep checks, one pass through SCIMAP Pro.
                from plexora.plugins.scimap.server import validate

                try:
                    made["checks"] = validate.deep({**document, "working": made}, {**made, "exists": True},
                                                   say=job.say)
                except Exception as exc:  # noqa: BLE001 -- the data is prepared; the report says it could not check
                    made["checks"] = {"error": str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__}
                made["invalid_policy"] = validate.policy(document)
                kept = validate.leave_out(notebook_id, document, made, say=job.say)
                if kept:
                    made["left_out"] = kept["left_out"]
                    made["valid_data"] = kept["data"]
            outcome = {"outputs": [], "experimental_unit": None, "warnings": [], "working": made}
        elif effective.get("key"):
            document = store.load(notebook_id)
            work = work_for(document, cell_id)
            own = registry.added(tool_id)
            with working.writing(work["path"]):
                if own is not None and own.make is not None:
                    # Worked out first, on a copy (a Python step): what it will write is known before the write begins,
                    # and a script that fails has touched nothing.
                    own.make(notebook_id, effective, document, work,
                             _version_dir(notebook_id, _find(document, cell_id), record["version"]), job)
                # Two-phase commit (proposal A3): keep the result about to be
                # replaced, mark the step writing in the bridge for all its
                # calls, and end the mark after the last one. A run that
                # raises is put back at once; one whose process died is put
                # back by _reconcile.
                me = _find(document, cell_id)
                kept = None
                if not (stamp or {}).get("auto"):
                    kept = _keep_current(notebook_id, me, work["path"], job)
                over = effective.get("overwrite") or {}
                if over.get("kind") == "imported":
                    # Overwrite of a column that came with the file: kept as
                    # version 0 first, so it can be put back (BEGINNER-R4-02).
                    job.say(f"Keeping the imported {over['name']}")
                    imported = _keep_imported(notebook_id, work["path"], over["name"], over.get("slot") or "obs")
                    if imported:
                        store.mutate(notebook_id, lambda d: _find(d, cell_id).__setitem__("imported", imported))
                shown = _shown_run(me) or {}
                declared = _declared(me, effective)
                # Other steps' records this one rewrites in passing (Gate's gates, under Cell types): kept too,
                # so a run stopped half-way leaves them as they were (2026-12-11).
                shared = commit.keep_shared(work["path"], declared, kept,
                                            store.notebook_dir(notebook_id) / "before" / run_id)
                writing = commit.begin(work["path"], run_id=run_id, notebook_id=notebook_id, cell_id=cell_id,
                                       job_id=getattr(job, "id", None), sections=declared,
                                       kept=kept, version=int(kept.name[1:]) if kept else None,
                                       restores=shown.get("run_id") if kept else None, shared=shared)
                try:
                    if tool_id == "regions":
                        from plexora.plugins.scimap.server import regionstep

                        used = effective.get("regions") or {}
                        regionstep.keep_originals(work["path"], used.get("added") or (), used.get("left") or ())
                    outcome, _receipts = _calls(work, effective, document, run_id, job, calls_made, own, record)
                    if tool_id == "subset":
                        # Written from the data it subsets, and carrying its bridge id: a file of its own from the
                        # start, before a page reads it (ARCHITECT-R4-04).
                        from plexora.plugins.scimap.server import sharing

                        made = str((effective.get("data") or {}).get("path") or "")
                        if made and os.path.isfile(made):
                            sharing.fresh_identity(made)
                    if job.cancel_requested and outcome.get("mode") == "out-of-core" and effective.get("label"):
                        adapter.drop_result(work["path"], effective["label"])
                        raise runner.Cancelled()
                except BaseException:
                    if writing is not None:
                        try:
                            writing.rollback()
                        except Exception:  # noqa: BLE001 -- the record stays; _reconcile tries again
                            pass
                    raise
                if writing is not None:
                    writing.commit()
        else:
            entry = registry.added(tool_id)
            if entry is not None and entry.run is not None:
                # A tool that keeps files of its own (Custom plot): made here, so what goes wrong fails the run.
                document = store.load(notebook_id)
                outcome = entry.run(notebook_id, effective, document, work_for(document, cell_id),
                                    _version_dir(notebook_id, _find(document, cell_id), record["version"]), job)
            else:
                job.say("Summarizing")
                outcome = {"outputs": [], "experimental_unit": None, "warnings": []}
    except runner.Cancelled:
        _finish(notebook_id, cell_id, {**record, "status": "cancelled", "finished_at": time.time()})
        raise
    except RunError as exc:
        _finish(notebook_id, cell_id, {**record, "status": "failed", "error": exc.to_dict(),
                                       "finished_at": time.time()})
        raise
    except Exception as exc:  # noqa: BLE001
        from plexora.plugins.scimap.server import errors

        _finish(notebook_id, cell_id, {**record, "status": "failed", "finished_at": time.time(),
                                       "error": errors.translate(exc, log=False).to_dict()})
        raise
    finished = time.time()
    done = {**record, "status": "done", "finished_at": finished,
            "seconds": round(finished - started, 2),
            "outputs": outcome.get("outputs"), "warnings": outcome.get("warnings"),
            "mode": outcome.get("mode"), "experimental_unit": outcome.get("experimental_unit"),
            "cache": outcome.get("cache") or {"kind": "computed"},
            "result_of": outcome.get("result_of") or run_id}
    if tool_id == "regions":
        # Every column the step wrote, not only its last call's (a category can have a column of its own).
        done["outputs"] = list(dict.fromkeys([*(done["outputs"] or []), *(effective.get("writes_columns") or [])]))
    if outcome.get("receipts"):
        done["receipts"] = outcome["receipts"]
    effective["experimental_unit"] = outcome.get("experimental_unit")
    if tool_id == "name_groups":
        # Which of Clustering's suggested names were used: an addition, absent from runs before it.
        try:
            suggested = usage.names_used(store.load(notebook_id), cell, effective)
        except Exception:  # noqa: BLE001 -- the names are written; only this note is missing
            suggested = None
        if suggested:
            done["suggested_names"] = suggested
    if tool_id == "prepare":
        done["working"] = {k: v for k, v in outcome["working"].items() if k != "columns"}
    else:
        done["lineage"] = _lineage_of(notebook_id, cell_id, effective, calls_made, outcome)
    if tool_id == "cluster":
        # QA-R5-08: the quick stability check after every clustering, on a
        # sample of at most STABILITY_CELLS cells, before the step shows done,
        # so its verdict is in the first headline the page draws.
        try:
            # A run that reused an earlier clustering (same call, same inputs, its labels still in the file)
            # keeps that run's check: the same labels, sample and seeds give the same verdict (2026-12-22:
            # the check ran again on every run). A check that failed is tried again.
            kept = None
            if done["result_of"] != run_id or done.get("adopted"):
                kept = store.get_result(notebook_id, STABILITY_KEY.format(run_id=done["result_of"]))
            if isinstance(kept, dict) and kept.get("verdict") != "failed":
                found = kept
            else:
                job.say("Checking stability")
                work = work_for(store.load(notebook_id), cell_id)
                with working.reading(work["path"]):
                    found = results.stability_check(work["path"], effective, work)
            store.put_result(notebook_id, STABILITY_KEY.format(run_id=run_id), found)
        except Exception:  # noqa: BLE001 -- the check is offered on the step instead
            import logging
            logging.getLogger(__name__).warning("stability after clustering failed", exc_info=True)
    _slide_onto(notebook_id, cell_id, effective, outcome, done)
    _finish(notebook_id, cell_id, done)
    # The summary and figures now, on this thread and while the file is warm,
    # so the page draws at once. Under the file's lock: the cell shows done
    # already, and a label typed now waits for this read (QA-STATE-05).
    try:
        read_path = (work_for(store.load(notebook_id), cell_id) or {}).get("path")
    except Exception:  # noqa: BLE001 -- no working file, nothing to hold
        read_path = None
    try:
        with working.reading(read_path):
            summary(notebook_id, cell_id)
            _build_figures(notebook_id, cell_id)
    except Exception:  # noqa: BLE001 -- drawn on demand instead
        pass
    if effective.get("check"):
        # Check quality: the review's ledger now, so the card counts per check and the review opens at once.
        try:
            from plexora.plugins.scimap.server import qcreview

            qcreview.prewarm(notebook_id, cell_id)
        except Exception:  # noqa: BLE001 -- built when the review opens instead
            import logging
            logging.getLogger(__name__).warning("QC review ledger after the run failed", exc_info=True)
    _notify(notebook_id, effective.get("label"))
    return {"run_id": run_id}


#: Said when a Cell types run keeps the rescaled values, on its progress line and on its result.
REUSED_NOTE = "Gates unchanged since the last run: the rescaled values were reused."
#: The calls that make Cell types' rescaled layer: the gates read out of the viewer, then pp.rescale.
_GATED_CALLS = frozenset({"hl.syncFromViewer", "pp.rescale"})
#: What pp.rescale read to make it (its ledger's `reads`): a later call that wrote one of them makes it stale.
_GATED_READS = frozenset({"layer:raw", "layers:raw", "obs:imageid", "X"})


def _gated_stamp(path):
    """SCIMAP Pro's stamp of the rescaled layer (`layers["gated"]`) in the working file at `path`, from its
    ledger, or None: no such layer, a .zarr, or a layer something rewrote since -- the raw values or the image
    column written by a later call. Never raises."""
    import h5py

    layer = tools.GATED_LAYER
    try:
        if not str(path).lower().endswith(".h5ad"):
            return None
        with h5py.File(path, "r") as root:
            if "layers" not in root or layer not in root["layers"]:
                return None
            ledger = versions._ledger(root)  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- unreadable: rescaled again
        return None

    def loads(value):
        try:
            return json.loads(value) if isinstance(value, str) else (value or {})
        except ValueError:
            return {}

    entry = ledger.get(layer) if isinstance(ledger, dict) else None
    if not isinstance(entry, dict) or entry.get("function") != "pp.rescale":
        return None
    stamp = loads(entry.get("stamps")).get(f"layer:{layer}")
    made = str(entry.get("when") or "")
    if not stamp or not made:
        return None
    for name, other in ledger.items():
        if name == layer or not isinstance(other, dict) or str(other.get("when") or "") <= made:
            continue
        wrote = {str(w).lstrip("~") for ws in loads(other.get("products")).values() for w in (ws or ())}
        if wrote & _GATED_READS:
            return None
    return str(stamp)


def _gated_reuse(path, effective, document):
    """The rescaled layer's stamp when a done run of a step (this one or another on the same file) made it from
    the same gates, scale and GMM choices (`effective["gated_key"]`, tools.py) and it is still the file's;
    else None, and the gates are read and rescaled as before."""
    key = effective.get("gated_key")
    if not key:
        return None
    stamp = _gated_stamp(path)
    if not stamp:
        return None
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        eff = run.get("effective") or {}
        if run.get("status") == "done" and eff.get("gated_key") == key and eff.get("gated_stamp") == stamp:
            return stamp
    return None


def _calls(work, effective, document, run_id, job, calls_made, own=None, record=None):
    """On the runner thread, inside the step's pending write: every call the
    step makes, in order. Returns `(outcome of the main call, receipts)`."""
    from plexora.plugins.scimap.server import adapter

    # Calls the step makes first (Check quality measures before it
    # flags; Cell types from gates rescales a copy of the raw values;
    # Normalize scales the counts before it logs them).
    receipts = []
    calls = len(effective.get("before") or []) + 1 + len(effective.get("after") or [])
    index = 0
    # Cell types from gates: the same gates, scale and GMM choices as a run whose rescaled layer is still the
    # file's -- reused, not read from the viewer and rescaled again (owner, 2026-12-22).
    reused = _gated_reuse(work["path"], effective, document)
    if reused:
        effective["gated_stamp"] = reused
        effective["gated_reused"] = True
        job.say(REUSED_NOTE)
    for step in effective.get("before") or []:
        if job.cancel_requested:
            raise runner.Cancelled()
        index += 1
        if reused and step["key"] in _GATED_CALLS:
            continue
        if step.get("ungated"):
            from plexora.plugins.scimap.server import gatestep

            held = gatestep.without_removed(work["path"], step["ungated"])
            if held is not None:
                step = {**step, "kwargs": {**step["kwargs"], "gate": held}}
        job.say(f"Running {step['key']}")
        job.quality_check = step.get("check")
        try:
            with _progress_step(step["key"], index, calls), markernames.running(document):
                ran = adapter.execute(work["path"], step["key"], step["kwargs"], label=step.get("label"),
                                      say=job.say, run_id=run_id, memory=document.get("memory") or "auto",
                                      writes=step.get("writes") or ())
        except Exception as exc:  # noqa: BLE001 -- re-raised unless it is an empty answer
            # The Gate step reads back an image whose write the viewer refused (its
            # receipt says why): no gates there is an empty answer, not a failure.
            from plexora.plugins.scimap.server import gatestep

            if step.get("empty_ok") and gatestep.empty_answer(exc):
                continue
            raise
        calls_made.append((step, ran))
        if effective.get("gated_key") and step["key"] == "pp.rescale":
            effective["gated_stamp"] = _gated_stamp(work["path"])
        if step.get("receipts"):
            from plexora.plugins.scimap.server import gatestep

            for r in ran.get("returned") or []:
                if isinstance(r, dict) and r.get("status") not in ("written", "unchanged"):
                    r["why"] = gatestep.plain_reason(r)
                receipts.append(r)
            gatestep.record_written(ran.get("returned") or [], step.get("fitted") or (), document)
        if step.get("viewer_done"):
            # The last write to the viewer: a page waiting to show
            # the gates there goes now (the rest is the notebook's).
            took = all(r.get("status") in ("written", "unchanged") for r in receipts)
            job.say(VIEWER_SAVED if took else VIEWER_REFUSED)
    refused_all(receipts)
    index += 1
    job.quality_check = effective.get("check")
    with _progress_step(effective["key"], index, calls):
        if own is not None and own.write is not None:
            # A step that worked its result out itself (a Python step) writes it here, under the same pending write.
            outcome = own.write(document["id"], effective, document, work, run_id,
                                _version_dir(document["id"], _find(document, record["cell_id"]), record["version"]), job)
        else:
            outcome = adapter.execute(work["path"], effective["key"], effective["kwargs"],
                                      label=effective.get("label"), say=job.say, run_id=run_id,
                                      memory=document.get("memory") or "auto",
                                      derives=bool(effective.get("derives")))
    calls_made.append(({"key": effective["key"], "kwargs": effective["kwargs"],
                        "label": effective.get("label")}, outcome))
    # Calls on what the step wrote (Check quality folds its other
    # checks into the reasons it wrote).
    for step in effective.get("after") or []:
        if job.cancel_requested:
            raise runner.Cancelled()
        index += 1
        job.say(f"Running {step['key']}")
        job.quality_check = step.get("check")
        try:
            with _progress_step(step["key"], index, calls), markernames.running(document):
                ran = adapter.execute(work["path"], step["key"], step["kwargs"], label=step.get("label"),
                                      say=job.say, run_id=run_id, memory=document.get("memory") or "auto",
                                      writes=step.get("writes") or ())
        except Exception as exc:  # noqa: BLE001 -- re-raised unless the call is an optional check
            if not step.get("optional"):
                raise
            # A check beside the step (the slide effect) or a reading of its result (Clustering's names): its
            # failure is logged and the step's result stands; one with a `skip_note` says why on the card.
            import logging

            logging.getLogger(__name__).warning("optional call %s failed", step["key"], exc_info=True)
            outcome = {**outcome, "skipped_after": [*(outcome.get("skipped_after") or []), step.get("label")]}
            if step.get("skip_note"):
                from plexora.plugins.scimap.server import errors

                said = errors.translate(exc, log=False).to_dict().get("message") or str(exc)
                outcome["warnings"] = [*(outcome.get("warnings") or []), f"{step['skip_note']}: {said}"]
            continue
        calls_made.append((step, ran))
        unit = (ran or {}).get("experimental_unit") or {}
        if step.get("unit") and unit.get("unit"):
            # The call that tests across replicates sets the run's unit; what
            # the main call counted stays as the descriptive n (POWER-USER-R5-01).
            outcome = {**outcome, "experimental_unit": {**unit,
                                                        "descriptive": outcome.get("experimental_unit")}}
    if receipts:
        outcome["receipts"] = receipts
    return outcome, receipts


def _slide_onto(notebook_id, cell_id, effective, outcome, done) -> None:
    """The slide effect check's verdict on the finished run (`done["slide_effect"]`, `slide.digest_of`), read
    once from the working file, so the offers, the guided rail and the summary's attention rows read it from the
    notebook without opening the file. Nothing when the run made no such check, or it was skipped."""
    from plexora.plugins.scimap.server import slide

    call = slide.call_of(effective)
    if call is None or call.get("label") in (outcome.get("skipped_after") or ()):
        return
    try:
        document = store.load(notebook_id)
        work = work_for(document, cell_id) or {}
        path = work.get("path")
        with working.reading(path):
            found = results.slide_effect(path, call["label"])
            if found and found.get("nested"):
                # A condition on its own images: a slide, batch or run column that holds several conditions per
                # level can be corrected by instead, and keeps the condition (slide.by_column).
                found["by_column"] = slide.by_column(path, work, tools.column_roles(document, work),
                                                     found.get("condition"))
        if found:
            done["slide_effect"] = slide.digest_of(found)
    except Exception:  # noqa: BLE001 -- the result is still shown; only the verdict is left out
        import logging

        logging.getLogger(__name__).warning("reading the slide effect check failed", exc_info=True)


def refused_all(receipts) -> None:
    """Every write the viewer was asked for refused: the run stops with the
    viewer's own reason, not with what the calls after it make of nothing."""
    if not receipts or any(r.get("status") in ("written", "unchanged") for r in receipts):
        return
    from plexora.plugins.scimap.server import gatestep

    # The plain sentence on the step; SCIMAP Pro's own reasons behind Details.
    raw = "\n".join(f"{r.get('marker')} ({r.get('image')}): {r.get('reason') or r.get('status')}" for r in receipts)
    raise RunError("invalid_input", " ".join(gatestep.refusal_lines(receipts)), {"raised": raw},
                   title="Not saved to the viewer")


def _declared(cell, effective) -> list:
    """The bridge sections a run may write: what the result it replaces
    wrote, and the label records and declared writes of each call."""
    out = set()
    shown = _shown_run(cell) or {}
    for token in ((shown.get("lineage") or {}).get("writes") or []):
        out.add(lineage._sec(token))  # noqa: SLF001
    for spec in versions.specs_of(shown) if shown else []:
        out.add(versions.section_of(spec))
    for call in (effective.get("before") or []) + [effective] + (effective.get("after") or []):
        label = call.get("label")
        if label:
            out |= {f"obs:{label}", f"uns:{label}_params", f"uns:{label}_samples"}
            if call.get("key") == "sp.spatialDistance" and (call.get("kwargs") or {}).get("nPerms"):
                out.add(f"uns:{label}_null")  # the label-shuffle expectation (A7)
        for spec in call.get("writes") or ():
            out.add(lineage.section(spec))
    out |= {lineage.section(spec) for spec in effective.get("writes_columns") or ()}
    return sorted(s for s in out if s)


def _progress_step(key, index, total):
    """SCIMAP Pro's step label for its progress (`settings.progressStep`):
    "step 2 of 3" while a run makes several calls. Nothing on a release
    without it."""
    import contextlib
    import sys

    sm = sys.modules.get("scimappro")
    step = getattr(getattr(sm, "settings", None), "progressStep", None) if sm else None
    if not callable(step) or total < 2:
        return contextlib.nullcontext()
    try:
        return step(key=key, index=index, total=total)
    except Exception:  # noqa: BLE001 -- a label is never worth failing a run
        return contextlib.nullcontext()


def record_names(cell, run) -> None:
    """Before a finished run becomes the step's shown one: the automatic name it wrote, under its key
    (`tools.auto_label`). The same settings on the same columns write the same column again, and its earlier
    columns stay its own. Started from the name an older run gave, so that column is not taken for another
    step's; `named_on` keeps the columns its names are made on from now (an older step's: what its shown run read,
    as its names were keyed)."""
    named = (run.get("effective") or {}).get("named")
    label = (run.get("effective") or {}).get("label")
    if not (named and label):
        return
    names = tools.own_names(cell)
    names[named] = label
    cell["names"] = names
    if cell.get("named_on") is None:
        first = tools.first_inputs(cell)
        cell["named_on"] = first if first is not None else tools.run_inputs(cell["tool"], run.get("effective"))


#: Steps that set up cells for others: folded to their one line once they ran (owner, 2026-12-28). One following the
#: viewer stays as the person left it, and one that failed stays open with its reason.
FOLDS = ("regions", "subset")


def _finish(notebook_id, cell_id, run):
    store.put_run(notebook_id, run)
    same = {}
    if run["status"] == "done":
        from plexora.plugins.scimap.server import subsets

        same = subsets.unchanged(store.load(notebook_id), skip=cell_id)

    def change(document):
        cell = _find(document, cell_id)
        cell["job_id"] = None
        cell.pop("interrupted", None)
        previous = cell.get("run") or {}
        if run["status"] == "done":
            record_names(cell, run)
            cell["run"] = run
            lineage.clear(cell)
            if cell["tool"] == "gate":
                from plexora.plugins.scimap.server import gates

                _drop_saved_drafts(cell, run)
                run["gates_revision"] = gates.revision(document)
                if (document.get("workflow") or {}).get("mode") == "guided" and not (run.get("params") or {}).get("only"):
                    # Done applied every gate: the step folds, and its Next (Open next step) is the way on
                    # (owner, 2026-12-11). One marker applied to view it keeps the step open.
                    cell["collapsed"] = True
            if cell["tool"] in FOLDS and not run.get("auto"):
                cell["collapsed"] = True
            if cell["tool"] == "subset":
                _register_subset(document, cell, run, previous)
            if cell["tool"] == "prepare":
                # Done once, read rarely: the design folds it to one line.
                cell["collapsed"] = True
                document["working"] = dict(run.get("working") or {})
                document["results_dir"] = (run.get("working") or {}).get("results_dir") or document.get("results_dir")
                _register_valid(document, document["working"].pop("valid_data", None))
            elif run.get("auto"):
                cell["regions_pending"] = None
                cell.pop("regions_running", None)
            elif cell["tool"] == "regions":
                cell["regions_pending"] = None
            lineage.after_run(document, cell, run, previous, tools.TOOLS[cell["tool"]]["name"])
            for other in document["cells"]:
                if other["id"] in same:
                    other["accepted"] = {**(other.get("accepted") or {}), **same[other["id"]]}
        else:
            # A failed or cancelled run keeps the last good result on show,
            # however many attempts failed since (ARCHITECTURE-R5-02). The
            # attempt is `run`; the result on show is its one `previous`, never
            # a chain: the slot holds the shown run itself.
            kept = lineage.shown_run(cell) or {}
            kept = {k: v for k, v in kept.items() if k != "previous"}
            cell["run"] = {**run, "previous": kept} if kept else run
    store.mutate(notebook_id, change)


def _register_valid(document, made):
    """Prepare's Measured cells (validate.leave_out): one of the notebook's
    data objects, and the one new steps start on. A Prepare that left
    nothing out removes an earlier one."""
    from plexora.plugins.scimap.server import validate

    entries = [d for d in document.get("data") or [] if isinstance(d, dict) and d.get("id") != validate.VALID_ID]
    if made:
        entries.append(made)
        document["data_current"] = validate.VALID_ID
    elif document.get("data_current") == validate.VALID_ID:
        document["data_current"] = MAIN
    document["data"] = entries


def _register_subset(document, cell, run, previous):
    """A Subset step's file becomes (or stays) one of the notebook's data
    objects. The first time, new steps start on it; on a rerun, the steps
    working on it go outdated."""
    made = (run.get("effective") or {}).get("data") or {}
    if not made.get("id"):
        return
    column = (document.get("working") or {}).get("image_column")
    info = working.describe(made["path"], image_column=column) if made.get("path") else {}
    entries = [d for d in document.get("data") or [] if isinstance(d, dict)]
    old = next((d for d in entries if d.get("id") == made["id"]), None)
    entry = {**(old or {}), "id": made["id"], "name": made.get("name") or "Subset", "kind": "subset",
             "path": made["path"], "saved": bool((old or {}).get("saved")), "source": made.get("source"),
             "where": made.get("where"), "cell_id": cell["id"], "n_cells": info.get("n_cells"),
             "n_images": len(info["images"]) if isinstance(info.get("images"), list) else None,
             "made_at": run.get("finished_at")}
    document["data"] = [entry if d.get("id") == made["id"] else d for d in entries] if old else [*entries, entry]
    pending = document.get("data_pending")
    if pending == made["id"]:
        # "Use for analysis" chose it before it was made.
        document["data_current"] = made["id"]
        document.pop("data_pending", None)
    if old is None:
        if pending in (None, made["id"]):
            document["data_current"] = made["id"]
        waiting = set(cell.pop("switch_after", None) or [])
        moved = [c for c in document["cells"] if c["id"] in waiting and c["id"] != cell["id"]]
        for other in moved:
            other["data_id"] = made["id"]
        lineage.mark_done(moved, f"Now on {entry['name']}; this result was made on other data.")
    elif previous.get("status") == "done" and not run.get("auto"):
        # A rebuild of a file no one saved (`remake_data`, same version, same conditions) makes the
        # same cells: the steps on them stay current.
        lineage.mark_done([c for c in document["cells"] if c.get("data_id") == made["id"]],
                          f"The subset {entry['name']} was rebuilt.")


# -- data objects: saving, finding, locating -----------------------------------------


def save_data(notebook_id, items) -> dict:
    """Save each `{data_id, path}` among the user's files, through Scimap
    Pro's `io.writeH5ad`. A subset moves there and the notebook then reads it
    from there; the prepared data is copied (its file stays the working file).
    A name with no folder goes in the results folder. A file already there is
    replaced only when the person says so (`overwrite`), and never one this
    notebook works on; nothing is written until every place is good.
    Returns the page's view."""
    import os

    from plexora.plugins.scimap.server.adapter import scimappro

    document = store.load(notebook_id)
    # A subset's file moves: a step still reading or writing it would lose it.
    if any(i.get("data_id") != MAIN for i in items or []) and runner.active(notebook_id, draws=False):
        raise RunError("busy", "A step is still running. Save when it has finished.")
    home = document.get("results_dir") or str(store.cache_dir(notebook_id) / "data")
    working_on = {os.path.realpath(d["path"]): d["name"] for d in data_list(document) if d.get("path")}
    done, writes = {}, []
    for item in items or []:
        obj = data_object(document, item.get("data_id"))
        dest = str(item.get("path") or "").strip()
        if obj is None or not dest:
            continue
        folder = dest.endswith(("/", os.sep))
        dest = os.path.abspath(os.path.join(home, os.path.expanduser(dest)))
        if folder or os.path.isdir(dest):
            dest = os.path.join(dest, os.path.basename(obj["path"] or f"{obj['id']}.h5ad"))
        elif not dest.lower().endswith(".h5ad"):
            dest += ".h5ad"
        if obj.get("path") and os.path.abspath(obj["path"]) == dest:
            done[obj["id"]] = dest
            continue
        if not obj.get("path") or not os.path.exists(obj["path"]):
            raise RunError("precondition_missing", f"The file of {obj['name']} is missing; locate it first.")
        name = os.path.basename(dest)
        if os.path.realpath(dest) in working_on:
            raise RunError("invalid_input", f"{name} is the file of {working_on[os.path.realpath(dest)]}, which this "
                                            f"notebook works on. Choose another name.")
        if any(dest == other for _obj, other, _over in writes):
            raise RunError("invalid_input", f"Two of these would be saved as {name}. Give each its own name.")
        if os.path.exists(dest) and not item.get("overwrite"):
            raise RunError("invalid_input", f"{name} is already in that folder.",
                           {"reason": "exists", "data_id": obj["id"], "path": dest})
        writes.append((obj, dest, bool(item.get("overwrite"))))
    sm = scimappro() if writes else None
    for obj, dest, overwrite in writes:
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with working.reading(obj["path"]):
                sm.io.writeH5ad(obj["path"], outputDir=dest, overwrite=overwrite, verbose=False, progress=False)
        except OSError as exc:
            raise RunError("invalid_input", f"{os.path.basename(dest)} could not be written in "
                                            f"{os.path.dirname(dest)}. Check that you may write there and that there is "
                                            f"room.", {"error": str(exc)[:300]}) from exc
        done[obj["id"]] = dest
    if not done:
        return view(notebook_id)
    moved = []

    def change(doc):
        entries = [d for d in doc.get("data") or [] if isinstance(d, dict)]
        for data_id, dest in done.items():
            if data_id == MAIN:
                entries = [d for d in entries if d.get("id") != MAIN] + [
                    {**(next((d for d in entries if d.get("id") == MAIN), {})), "id": MAIN, "copy": dest}]
                continue
            for entry in entries:
                if entry.get("id") == data_id:
                    if entry.get("path") and entry["path"] != dest and not entry.get("saved"):
                        moved.append(entry["path"])
                    entry.update(path=dest, saved=True, saved_at=time.time())
        doc["data"] = entries
    store.mutate(notebook_id, change)
    for old in moved:  # the unsaved copy in the notebook's folder
        try:
            os.remove(old)
        except OSError:
            pass
    return view(notebook_id)


def check_data(notebook_id) -> list:
    """`check_files(notebook_id)["missing"]`."""
    return check_files(notebook_id)["missing"]


def check_files(notebook_id) -> dict:
    """`{missing, remade}`: the data objects whose file is not where the
    notebook left it, and the names of those being made again.

    Each is looked for first at its path, then under its own file name in the
    results folder and the notebook's folder; one found there is taken up
    without asking. What is left is for the page's missing-files modal."""
    import os

    document = store.load(notebook_id)
    missing, found, remake = [], {}, []
    for obj in data_list(document):
        path = obj.get("path")
        if not path or os.path.exists(path):
            continue
        name = os.path.basename(path)
        places = [document.get("results_dir"), str(store.cache_dir(notebook_id) / "data"),
                  str(store.notebook_dir(notebook_id) / "data"), str(store.notebook_dir(notebook_id))]
        hit = next((os.path.join(p, name) for p in places if p and os.path.exists(os.path.join(p, name))), None)
        if hit:
            found[obj["id"]] = hit
        elif obj.get("kind") == "subset" and not obj.get("saved") and (obj.get("cell_id") or obj.get("system")):
            # Data no one saved is made again from how it was made -- its Subset step, or
            # Prepare's rule for Measured cells -- without asking (owner, 2026-12-05).
            remake.append(obj)
        else:
            missing.append({"id": obj["id"], "name": obj["name"], "kind": obj["kind"], "path": path,
                            "n_cells": obj.get("n_cells"), "rebuild": obj["kind"] == "subset"
                            and bool(obj.get("cell_id"))})
    if found:
        store.mutate(notebook_id, lambda doc: _repoint(doc, found))
    remade = []
    for obj in remake:
        try:
            remake_data(notebook_id, obj)
            remade.append(obj["name"])
        except RunError:
            missing.append({"id": obj["id"], "name": obj["name"], "kind": obj["kind"], "path": obj.get("path"),
                            "n_cells": obj.get("n_cells"), "rebuild": bool(obj.get("cell_id"))})
    return {"missing": missing, "remade": remade}


def remake_data(notebook_id, obj) -> None:
    """Make an unsaved data object's file again from its record. A Subset
    step reruns as the same version (`auto`): the cells and every step on
    them stay as they were. Measured cells are Prepare's rule, applied to
    the prepared file again. Queued; nothing to wait for here."""
    if obj.get("cell_id"):
        document = store.load(notebook_id)
        cell = next((c for c in document.get("cells") or [] if c["id"] == obj["cell_id"]), None)
        if cell is None or runner.find(notebook_id, cell["id"]):
            return
        _run_cell(notebook_id, cell["id"], sample=None, initiated_by="rebuild", auto=True,
                  on_clash=None, confirm=False, keep_as=None, revision=None)
        return
    from plexora.plugins.scimap.server import validate

    if obj.get("id") != validate.VALID_ID:
        raise RunError("invalid_input", f"{obj.get('name') or 'This data'} cannot be made again here.")

    def work_fn(job):
        document = store.load(notebook_id)
        made = dict(document.get("working") or {})
        if not made.get("path"):
            return {}
        with working.writing(made["path"]):
            kept = validate.leave_out(notebook_id, document, made, say=job.say)
        if kept:
            def change(doc):
                doc["data"] = [kept["data"] if d.get("id") == validate.VALID_ID else d for d in doc.get("data") or []]
            store.mutate(notebook_id, change)
        return {}
    runner.submit(runner.Job("rebuild", work_fn, notebook_id=notebook_id, label="Making the measured cells again"))


def _repoint(document, found):
    from pathlib import Path

    for data_id, path in found.items():
        if data_id == MAIN:
            record = dict(document.get("working") or {})
            record.update(path=path, file=Path(path).name)
            document["working"] = record
            continue
        for entry in document.get("data") or []:
            if entry.get("id") == data_id:
                entry["path"] = path


def locate_data(notebook_id, data_id, path) -> dict:
    """Point a data object at a file found elsewhere, if it holds the same
    cells (count and names); refused with the reason otherwise."""
    import os

    document = store.load(notebook_id)
    obj = data_object(document, data_id)
    if obj is None:
        raise RunError("invalid_input", "That data is no longer in the notebook.")
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(path):
        raise RunError("invalid_input", "There is no file there.")
    info = working.describe(path)
    expected = obj.get("n_cells") or (working.describe(obj["path"]).get("n_cells") if obj.get("path")
                                      and os.path.exists(obj["path"]) else None)
    if data_id == MAIN and not expected:
        expected = ((document.get("working") or {}).get("n_cells"))
    if expected and int(info.get("n_cells") or 0) != int(expected):
        raise RunError("invalid_input", f"That file has {int(info.get('n_cells') or 0):,} cells; "
                                        f"{obj['name']} had {int(expected):,}. It is not the same data.")
    store.mutate(notebook_id, lambda doc: _repoint(doc, {data_id: path}))
    return view(notebook_id)


def remove_data(notebook_id, data_id) -> dict:
    """Take a subset out of the notebook. Its steps stay, asking for data."""
    if data_id == MAIN:
        raise RunError("invalid_input", "The prepared data cannot be removed; prepare it again instead.")

    def change(doc):
        doc["data"] = [d for d in doc.get("data") or [] if d.get("id") != data_id]
        if doc.get("data_current") == data_id:
            doc["data_current"] = MAIN
    store.mutate(notebook_id, change)
    return view(notebook_id)


def _owned_files(document) -> list:
    """The data files a notebook made that deleting it could also delete:
    its working file (never a table read in place -- that is the person's own
    file) and the subsets someone saved. Unsaved subsets are Plexora's cache
    and go with the notebook whatever is chosen."""
    from plexora.plugins.scimap.server import sharing

    out = []
    work = document.get("working") or {}
    path = work.get("path")
    if path and work.get("mode") != "in_place" and os.path.isfile(path) \
            and (sharing.made_by(path) is None or sharing.from_here(path)):
        out.append({"kind": "working", "name": os.path.basename(path), "path": path, "size": os.path.getsize(path)})
    for obj in data_list(document):
        if obj.get("kind") != "subset" or not obj.get("saved"):
            continue
        p = obj.get("path")
        if p and os.path.isfile(p):
            out.append({"kind": "subset", "name": obj.get("name") or os.path.basename(p), "path": p,
                        "size": os.path.getsize(p)})
    return out


def _folder_size(folder) -> int:
    total = 0
    for base, _dirs, names in os.walk(folder):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(base, name))
    return total


def _imported_table(name) -> dict | None:
    """`{name, size}` when project `name` is a table the start page imported
    (`ctx.remember_sources`) and holds nothing else: no image, no mask, not on
    a data node. Its folder is Plexora's own (the CSV was copied in), so
    deleting the project never reaches the person's file; a folder that holds
    the table's source is never offered."""
    from plexora import api, paths

    source = ctx.source_folder(name)
    if not source:
        return None
    try:
        info = api.project_info(name)
    except KeyError:
        return None
    if info.get("image") or info.get("mask") or info.get("on_node"):
        return None
    folder = Path(paths.project_state_dir(name)).resolve()
    held = Path(source).resolve()
    if held == folder or folder in held.parents:
        return None
    return {"name": name, "size": _folder_size(folder) if folder.is_dir() else 0}


def _library_of(document) -> dict:
    """`{dataset, projects, size, source}`: what importing the notebook's tables
    put in Plexora's library -- the dataset (`{id, name}`, None for a project
    notebook) and its projects, each a table copied in (`_imported_table`).
    A dataset holding anything else (an image project, a table added another
    way) is the person's grouping: nothing of it is offered."""
    from plexora import api

    context = document.get("context") or {}
    dataset, names = None, list(context.get("projects") or [])
    if context.get("kind") == "dataset":
        found = next((d for d in api.list_datasets() if d.get("id") == context.get("id")), None)
        if found is None:
            return {"dataset": None, "projects": [], "size": 0, "source": None}
        dataset, names = {"id": found["id"], "name": found["name"]}, list(found.get("projects") or [])
    tables = [t for t in (_imported_table(n) for n in names) if t]
    if not names or len(tables) != len(names):
        return {"dataset": None, "projects": [], "size": 0, "source": None}
    sources = {ctx.source_folder(t["name"]) for t in tables}
    return {"dataset": dataset, "projects": tables, "size": sum(t["size"] for t in tables),
            "source": sources.pop() if len(sources) == 1 else None}


def _library_users(library, skip=()) -> list:
    """The notebooks (`[{id, title, context}]`, `skip` aside) on a library's
    dataset or any of its projects: while one is left, the entries stay."""
    names = {t["name"] for t in library["projects"]}
    dataset_id = (library.get("dataset") or {}).get("id")
    out = []
    for summary in store.list_all():
        context = summary.get("context") or {}
        if summary["id"] in skip:
            continue
        if (dataset_id and context.get("kind") == "dataset" and context.get("id") == dataset_id) \
                or names & set(context.get("projects") or ()):
            out.append({"id": summary["id"], "title": summary["title"], "context": context.get("name")})
    return out


def delete_plan(notebook_id) -> dict:
    """`{title, files, library, shared}`: what deleting the notebook could also
    delete -- its files (`_owned_files`) and what importing its tables put in
    Plexora's library (`_library_of`: the dataset and its projects, each a copy
    of a table; the person's own tables are never in it) -- and the other
    notebooks on the same working file or library entries
    (`[{id, title, context}]`), which the page offers to delete with it."""
    from plexora.plugins.scimap.server import sharing

    document = store.load(notebook_id)
    path = (document.get("working") or {}).get("path")
    shared = [{"id": u["id"], "title": u["title"],
               "context": ((u.get("document") or {}).get("context") or {}).get("name")}
              for u in (sharing.users(path, skip=notebook_id) if path else [])]
    library = _library_of(document)
    if library["projects"]:
        known = {s["id"] for s in shared}
        shared += [u for u in _library_users(library, skip={notebook_id}) if u["id"] not in known]
    return {"title": document.get("title") or "Untitled notebook", "files": _owned_files(document),
            "library": {"dataset": library["dataset"], "projects": [t["name"] for t in library["projects"]],
                        "size": library["size"], "source": library["source"]},
            "shared": shared}


def _delete_library(library, skip) -> tuple:
    """Delete what importing a notebook's tables put in the library (its
    projects, then its dataset) unless a notebook left uses them. `(removed,
    kept)`, each `[{kind, name, ...}]`."""
    from plexora import api

    users = _library_users(library, skip=skip)
    named = [("dataset", library["dataset"]["name"])] if library.get("dataset") else []
    named += [("project", t["name"]) for t in library["projects"]]
    if users:
        return [], [{"kind": kind, "name": name, "by": [u["title"] for u in users]} for kind, name in named]
    removed, kept = [], []
    for table in library["projects"]:
        try:
            done = api.delete_project(table["name"])
        except KeyError:
            continue  # gone already
        except (PermissionError, OSError) as exc:
            kept.append({"kind": "project", "name": table["name"], "by": [], "why": str(exc)})
            continue
        removed.append({"kind": "project", "name": table["name"]})
        if done.get("left_on_disk"):
            kept.append({"kind": "folder", "name": table["name"], "path": done["left_on_disk"], "by": [],
                         "why": "Part of its folder could not be removed."})
    ctx.forget_sources([r["name"] for r in removed])
    if library.get("dataset"):
        if not kept:
            try:
                api.delete_dataset(library["dataset"]["id"])
                removed.insert(0, {"kind": "dataset", "name": library["dataset"]["name"]})
            except ValueError:
                pass  # deleted already
        else:
            kept.insert(0, {"kind": "dataset", "name": library["dataset"]["name"], "by": [],
                            "why": "Some of its projects could not be deleted."})
    return removed, kept


def _tidy_results(folders) -> None:
    """Remove a results folder's `notebooks/` and the `scimap_analysis/` folder
    itself once a delete left them empty. Nothing that holds a file goes."""
    for folder in folders:
        if not folder:
            continue
        base = Path(folder)
        with contextlib.suppress(OSError):
            (base / "notebooks").rmdir()
        if base.name == ctx.RESULTS_DIRNAME:
            with contextlib.suppress(OSError):
                base.rmdir()


def delete_notebooks(ids, data=False) -> dict:
    """Delete notebooks (their steps, records and cached data) and, with
    `data`, the files they made and what importing their tables put in the
    library (`_library_of`), as far as no notebook left uses them. Anything
    another notebook still works on is kept and said; the person's own tables
    are never touched. `{deleted, removed, kept, library: {removed, kept}}`."""
    import shutil

    from plexora.plugins.scimap.server import assistant, commands, sharing, study

    documents = {}
    for notebook_id in dict.fromkeys(str(i) for i in ids):
        if store.exists(notebook_id):
            documents[notebook_id] = store.load(notebook_id)
    files, libraries = {}, []
    if data:
        for document in documents.values():
            for f in _owned_files(document):
                files.setdefault(os.path.realpath(f["path"]), f)
            library = _library_of(document)
            key = ((library.get("dataset") or {}).get("id"), tuple(t["name"] for t in library["projects"]))
            if library["projects"] and key not in {k for k, _ in libraries}:
                libraries.append((key, library))
    folders = {d.get("results_dir") for d in documents.values()}
    # The viewer projects of each notebook's split pieces (pieceprojects.py): theirs alone, deleted with them.
    pieces = []
    for notebook_id, document in documents.items():
        document = {**document, "id": document.get("id") or notebook_id}
        try:
            record = work_of(document)
        except Exception:  # noqa: BLE001 -- the file unreadable: the notebook's copy of its record
            record = {}
        held = {**((document.get("working") or {}).get("piece_projects") or {}),
                **((record or {}).get("piece_projects") or {})}
        if held:
            pieces.append((document, (document.get("working") or {}).get("path"), sorted(set(held.values()))))
    deleted = []
    for notebook_id in documents:
        shutil.rmtree(store.cache_dir(notebook_id), ignore_errors=True)
        assistant.forget(notebook_id)
        commands.forget(notebook_id)
        study.left(notebook_id)
        store.delete(notebook_id)
        deleted.append(notebook_id)
    removed, kept = [], []
    for f in files.values():
        users = sharing.users(f["path"])
        if users:
            kept.append({"name": f["name"], "path": f["path"], "by": [u["title"] for u in users]})
            continue
        try:
            os.remove(f["path"])
            removed.append(f["path"])
            folders.add(os.path.dirname(f["path"]))
        except OSError as exc:
            kept.append({"name": f["name"], "path": f["path"], "by": [], "why": exc.strerror or str(exc)})
    library = {"removed": [], "kept": []}
    from plexora.plugins.scimap.server import pieceprojects

    for document, path, projects in pieces:
        # Kept while a notebook left works on the same data file: its pieces are those projects too.
        users = sharing.users(path) if path else []
        if users:
            library["kept"] += [{"kind": "project", "name": p, "by": [u["title"] for u in users]} for p in projects]
            pieceprojects.unmark(document, keep_for=users[0])
            continue
        library["removed"] += [{"kind": "project", "name": p} for p in pieceprojects.forget(document, projects)]
        pieceprojects.unmark(document)
    for _key, each in libraries:
        gone, stays = _delete_library(each, skip=set(deleted))
        library["removed"] += gone
        library["kept"] += stays
    _tidy_results(folders)
    return {"deleted": deleted, "removed": removed, "kept": kept, "library": library}


def rebuild_data(notebook_id, data_id) -> dict:
    """Run again the Subset step that made a data object whose file is gone."""
    document = store.load(notebook_id)
    obj = data_object(document, data_id)
    if obj is None or not obj.get("cell_id"):
        raise RunError("invalid_input", "Only a subset made in this notebook can be rebuilt.")
    return run_cell(notebook_id, obj["cell_id"])


def subset_count(notebook_id, cell_id, where) -> dict:
    """`{count, of}`: how many cells of a step's data its conditions keep."""
    from plexora.plugins.scimap.server import subsetstep

    document = store.load(notebook_id)
    work = work_for(document, cell_id) if cell_id else work_of(document)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    if not install.supports("subset"):
        raise RunError("not_available", install.why_not("subset"))
    from plexora.plugins.scimap.server import errors

    try:
        with _reading(work["path"]):
            n = subsetstep.count(document, work, where)
    except RunError:
        raise
    except Exception as exc:  # noqa: BLE001 -- a count that cannot be made is said, never a 500
        raise errors.translate(exc) from exc
    return {"count": n, "of": int(work.get("n_cells") or 0)}


def subset_preview(notebook_id, cell_id, where, image=None, by=None) -> dict:
    """The live preview of a Subset step's conditions (`subsetstep.preview`)."""
    from plexora.plugins.scimap.server import errors, subsetstep

    document = store.load(notebook_id)
    work = work_for(document, cell_id) if cell_id else work_of(document)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    if not install.supports("subset"):
        raise RunError("not_available", install.why_not("subset"))
    try:
        with _reading(work["path"]):
            out = subsetstep.preview(document, work, where, image=image, by=by)
    except RunError:
        raise
    except Exception as exc:  # noqa: BLE001 -- a preview that cannot be made is said, never a 500
        raise errors.translate(exc) from exc
    out["source"] = {"id": work.get("data_id") or MAIN, "name": work.get("data_name") or "All cells",
                     "n_cells": work.get("n_cells"), "images": len(work.get("images") or [])}
    return out


def use_subset(notebook_id, node_id, steps=None) -> dict:
    """Use a node of the subset tree for analysis: it gets its Subset step
    (once), which runs when its file is missing or out of date. New steps
    start on it; `steps` move onto it once it is made (at once, if it is)."""
    from plexora.plugins.scimap.server import subsets

    if not install.supports("subset"):
        raise RunError("not_available", install.why_not("subset"))
    found = {}

    def change(doc):
        nodes = subsets.nodes_of(doc)
        node = subsets.find(nodes, node_id)
        if node is None:
            raise RunError("invalid_input", "That subset is no longer in the tree.")
        known = {c["id"] for c in doc["cells"]}
        wanted = [str(s) for s in steps or [] if str(s) in known][:50]
        # Steps not run yet on the data in use until now follow the choice: they have no result to lose.
        before = {doc.get("data_pending"), doc.get("data_current") or MAIN} - {None}
        wanted += [c["id"] for c in doc["cells"] if c["id"] not in wanted and _follows_data(c, before)]
        if node.get("system"):
            data_id = node["data"]
            found["data_id"] = data_id
            _unwait(doc, wanted)
        else:
            cell = next((c for c in doc["cells"] if c["id"] == node.get("cell")), None)
            if cell is None:
                cell = _new_cell("subset", {"node": node["id"], "name": node["name"]})
                cell["data_id"] = subsets.base_of(doc, nodes, node["id"])[0]
                doc["cells"].append(cell)
                node["cell"] = cell["id"]
            found["cell"] = cell["id"]
            data_id = subsetstep_data_id(cell["id"])
            found["data_id"] = data_id
            _unwait(doc, wanted)
            if data_object(doc, data_id) is None:
                cell["switch_after"] = sorted(set(cell.get("switch_after") or []) | set(wanted))
                wanted = []
        moved = [c for c in doc["cells"] if c["id"] in wanted and c.get("tool") not in ("prepare", "subset")]
        for other in moved:
            if (other.get("data_id") or MAIN) != data_id:
                other["data_id"] = data_id
                lineage.mark_done([other], "Now on this subset; this result was made on other data.")
        if data_object(doc, data_id) is not None:
            doc["data_current"] = data_id
            doc.pop("data_pending", None)
        else:
            # Chosen now, made in a moment: the page shows it as the data in use at once, new steps
            # wait for it, and it becomes `data_current` when it is made (`_register_subset`), unless
            # another is chosen first.
            doc["data_pending"] = data_id
        subsets.save(doc, nodes)

    store.mutate(notebook_id, change)
    out = dict(found)
    if found.get("cell"):
        document = store.load(notebook_id)
        cell = _find(document, found["cell"])
        obj = data_object(document, subsetstep_data_id(cell["id"]))
        shown = lineage.shown_run(cell)
        missing = obj is None or not obj.get("path") or not os.path.isfile(obj["path"])
        state = _shown_state(cell, document, {})[0] if shown else "idle"
        if missing or state != "done":
            if not runner.find(notebook_id, cell["id"]):
                out.update(run_cell(notebook_id, cell["id"]))
    return out


def _follows_data(cell, data_ids) -> bool:
    """Whether a step moves with the data in use: on one of `data_ids`, never
    run and not running, and one that works on data (not Prepare, Regions or a Subset)."""
    return ((cell.get("data_id") or MAIN) in data_ids and not cell.get("run") and not cell.get("job_id")
            and cell.get("tool") not in ("prepare", "regions", "subset"))


def _unwait(document, ids) -> None:
    """Steps chosen for other data no longer wait for a Subset step being made."""
    gone = set(ids)
    if not gone:
        return
    for cell in document["cells"]:
        if cell.get("switch_after"):
            cell["switch_after"] = [i for i in cell["switch_after"] if i not in gone]


def pending_data(document) -> dict | None:
    """The subset chosen for analysis that is still being made: `{id, name,
    cell_id}`, or None (none chosen, or its step is gone, failed or was
    cancelled: the data in use is then `data_current` as it was)."""
    pending = document.get("data_pending")
    if not pending or data_object(document, pending) is not None:
        return None
    maker = next((c for c in document.get("cells") or [] if subsetstep_data_id(c["id"]) == pending), None)
    if maker is None or (maker.get("run") or {}).get("status") in ("failed", "cancelled"):
        return None
    name = (maker.get("params") or {}).get("name") or "Subset"
    try:
        from plexora.plugins.scimap.server import subsets

        node = next((n for n in subsets.nodes_of(document) if n.get("cell") == maker["id"]), None)
        name = (node or {}).get("name") or name
    except Exception:  # noqa: BLE001 -- the step's own name
        pass
    return {"id": pending, "name": name, "cell_id": maker["id"]}


def _wait_for_pending(document, cell, op) -> None:
    """A step added while the subset chosen for analysis is still being made
    starts on it once it is made (the Subset step's `switch_after`), as the
    page already shows it in use. A page that named the data says which."""
    pending = pending_data(document)
    if not pending or op.get("data_id") or cell.get("tool") in ("prepare", "regions", "subset"):
        return
    maker = _find(document, pending["cell_id"])
    maker["switch_after"] = sorted(set(maker.get("switch_after") or []) | {cell["id"]})


def subsetstep_data_id(cell_id) -> str:
    from plexora.plugins.scimap.server import subsetstep

    return subsetstep.data_id(cell_id)


def subset_fields(notebook_id, node_id=None, data_id=None) -> dict:
    """What a node's filter can read: the columns, markers and layers of the
    data it is read from (its base, or `data_id` named outright), with each
    column's kind and role."""
    from plexora.plugins.scimap.server import subsets

    document = store.load(notebook_id)
    nodes = subsets.nodes_of(document)
    if data_id and data_object(document, data_id) is not None:
        base = data_id
    else:
        base = subsets.base_of(document, nodes, node_id)[0] if node_id and subsets.find(nodes, node_id) else MAIN
    work = work_of(document, base)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first." if base == MAIN
                       else "Make the subset this one is read from first.")
    roles = tools.column_roles(document, work)
    columns = []
    for column in work.get("columns") or []:
        entry = {"name": column["name"], "kind": column.get("kind"), "n": column.get("n"),
                 "role": roles.get(column["name"])}
        if column.get("kind") == "category":
            entry["categories"] = [str(v) for v in (column.get("categories") or [])][:200]
            if column.get("colors"):
                entry["colors"] = column["colors"]
        columns.append(entry)
    return {"base": base, "base_name": (data_object(document, base) or {}).get("name") or "All cells",
            "columns": columns, "markers": [str(m) for m in work.get("markers") or []],
            # adata.var: its columns, one value per marker, so markers can be chosen by them.
            "var": _var_table(work),
            "layers": [str(layer) for layer in work.get("layers") or []],
            "gated": tools.GATED_LAYER if tools.GATED_LAYER in (work.get("layers") or []) else None,
            "stains": work.get("stains") or [],
            "image_column": work.get("image_column"), "x_column": work.get("x_column"),
            "y_column": work.get("y_column"), "images": [str(i) for i in work.get("images") or []],
            "n_cells": work.get("n_cells")}


_var_cache: dict = {}


def _var_table(work) -> dict:
    """`{names, columns: [{name, kind, values}]}`: adata.var's columns, read
    through SCIMAP Pro's store, at most VAR_COLUMNS of them over VAR_ROWS markers
    (a wider var is chosen by name). Cached on the file's time."""
    import numpy as np

    path = work.get("path")
    if not path:
        return {"names": [], "columns": []}
    key = (path, work.get("mtime"))
    if key in _var_cache:
        return _var_cache[key]
    out = {"names": [], "columns": []}
    try:
        from scimappro._store import openTable

        with _reading(path):
            table = openTable(str(path), path="", writable=False)
            try:
                names = [str(v) for v in table.varNames]
                out["names"] = names
                if len(names) <= VAR_ROWS:
                    for column in list(table.varColumnNames())[:VAR_COLUMNS]:
                        values = table.varColumn(column).values
                        array = np.asarray(values)
                        if array.dtype.kind in "biuf" and array.dtype.kind != "b":
                            numbers = [None if not np.isfinite(v) else float(v) for v in array.astype(float)]
                            out["columns"].append({"name": str(column), "kind": "number", "values": numbers})
                        else:
                            text = [str(v) for v in values]
                            if len(set(text)) <= 200:
                                out["columns"].append({"name": str(column), "kind": "category", "values": text})
            finally:
                table.close()
    except Exception:  # noqa: BLE001 -- markers are still chosen by name
        pass
    if len(_var_cache) > 8:
        _var_cache.clear()
    _var_cache[key] = out
    return out


#: The most var columns, and markers, sent to choose markers by.
VAR_COLUMNS = 40
VAR_ROWS = 30000


def subset_evaluate(notebook_id, nodes, selected=None, describe=None) -> bytes:
    """Every node of the page's tree counted, and the selected node's cells,
    as one binary frame (`subsets.evaluate`)."""
    from plexora.plugins.scimap.server import embedding, subsets

    meta, arrays = subsets.evaluate(notebook_id, nodes, selected=selected, describe=describe)
    return embedding.pack(meta, arrays)


def _images_refused(run, marker) -> set:
    """The images whose `marker` gate the viewer refused in this run (kept as changes, with the reason)."""
    return {str(r.get("image")) for r in run.get("receipts") or []
            if str(r.get("marker")) == str(marker) and r.get("status") not in ("written", "unchanged")}


def _drop_saved_drafts(cell, run):
    """Gate cells: a gate the viewer took (or already had) is no longer an
    unsaved change; one it refused (locked, changed since, not convertible)
    stays, with the reason on the step."""
    done = {(str(r.get("marker")), str(r.get("image"))) for r in run.get("receipts") or []
            if r.get("status") in ("written", "unchanged")}
    # The images the save could write: the step's data holds no other (a subset none of an image's cells
    # passed into), so a change there is dropped, never left as "not applied yet" (2026-12-11).
    saved = ((run.get("effective") or {}).get("gate") or {})
    held = set(map(str, saved.get("held") or ()))
    drafts = dict((cell.get("params") or {}).get("drafts") or {})
    for marker in list(drafts):
        per = {img: v for img, v in (drafts[marker] or {}).items()
               if (marker, img) not in done and (not held or img in held or img in _images_refused(run, marker))}
        if per:
            drafts[marker] = per
        else:
            drafts.pop(marker)
    cell["params"] = {**(cell.get("params") or {}), "drafts": drafts}


def _notify(notebook_id, label):
    """Tell open viewers a column changed, so an overlay of it redraws."""
    record = overlay.get()
    if not record or record.get("notebook_id") != notebook_id:
        return
    try:
        from plexora import api

        for project in record.get("projects") or []:
            api.notify_viewers(project, "core", "dataset.changed",
                               {"sections": [f"obs:{overlay.ANNOTATION}"]})
    except Exception:  # noqa: BLE001
        pass


# -- results --------------------------------------------------------------


class _reading:
    """`working.reading`, refusing with a plain reason when a run holds the file."""

    def __init__(self, path):
        self._inner = working.reading(path)

    def __enter__(self):
        try:
            self._inner.__enter__()
        except TimeoutError as exc:
            raise RunError("busy", "A step is writing the working file; try again when it finishes.") from exc
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)


def _shown_run(cell):
    run = cell.get("run") or {}
    if run.get("status") == "done":
        return run
    previous = run.get("previous") or {}
    return previous if previous.get("status") == "done" else None


def hand_drawn(document) -> set:
    """The label columns drawn by hand in this notebook (Label cells runs
    with `drawn_by_hand`): a test grouped by one describes (BEGINNER-R4-12).
    The regions a Regions from the viewer step brought in are drawn by eye
    too, so every region tool carries the hand-drawn note (BIOLOGIST-R5-12)."""
    drawn = {p["key"] for p in pseudo.public(document)
             if p["tool"] == "label_cells" and p["drawn_by_hand"] and p.get("key")}
    return drawn | viewer_regions(document)


def drawn_for(document, effective) -> set:
    """The hand-drawn columns whose use leaves a run describing. A comparison of two ROIs of the same images counts
    patients, each against itself: the test is read, with what the ROIs were drawn on named as no finding. Cells
    labelled by hand still only describe."""
    from plexora.plugins.scimap.server import results

    hand = hand_drawn(document)
    return hand - viewer_regions(document) if results.pairs_regions(effective) else hand


def viewer_regions(document) -> set:
    """The obs columns a done Regions from the viewer step wrote (`ROI`,
    `ROI_name`): regions drawn by eye in the viewer."""
    out = set()
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        if cell.get("tool") != "regions" or run.get("status") != "done":
            continue
        for spec in run.get("outputs") or []:
            kind, _, name = str(spec).partition(":")
            if kind == "obs" and name:
                out.add(name)
    return out


def summary(notebook_id, cell_id, refresh=False) -> dict:
    """A step's result summary, with the guided post-run check line
    (`check`, BEGINNER-R2-05) worked out from it, and its one
    interpretation line (`interpretation`, C7), always a hypothesis."""
    from plexora.plugins.scimap.server import reading, workflow

    body = _summary(notebook_id, cell_id, refresh)
    document = tool = None
    try:
        document = store.load(notebook_id)
        shown = _find(document, cell_id) or {}
        tool = shown.get("tool")
        found = workflow.check_line(tool, body, document, shown)
    except Exception:  # noqa: BLE001 -- a result never fails for want of its check line
        found = None
    if found:
        body = {**body, "check": found}
    try:
        # A Cell types run that kept the rescaled values: said on the result, where it stays (the run's own
        # progress line was replaced at once, 2026-12-22).
        ran = ((_shown_run(shown) or {}).get("effective") or {}) if document else {}
    except Exception:  # noqa: BLE001
        ran = {}
    try:
        # How it was tested, by code, from the step's own table and call (howtested.py): on the step, and under an
        # answer that cites it.
        from plexora.plugins.scimap.server import howtested

        number = next((i for i, c in enumerate(document["cells"], 1) if c["id"] == cell_id), None) if document else None
        how = howtested.of(body, ran, number)
    except Exception:  # noqa: BLE001 -- a result never fails for want of it
        how = None
    if how:
        body = {**body, "how_tested": how}
    doubt = workflow._caution(document, shown) if document else None  # noqa: SLF001
    if doubt:  # each group is its own batch: said on the comparison itself, whoever ran it
        body = {**body, "notes": [{"kind": "design", "text": doubt}, *(body.get("notes") or ())]}
    if ran.get("gated_reused"):
        body = {**body, "notes": [*(body.get("notes") or ()), {"kind": "reused", "text": REUSED_NOTE}]}
    warned = False
    edited = bool(body.get("edited"))
    if tool == "cluster" and body.get("run_id") and not edited:
        # QA-R5-08: the quick stability check that ran after the clustering, in its headline.
        from plexora.plugins.scimap.server import headlines

        kept = store.get_result(notebook_id, STABILITY_KEY.format(run_id=body["run_id"]))
        if kept:
            body = {**body, "stability": kept,
                    "headline": headlines.with_cluster_checks(body.get("headline"), (), kept)}
            # Each cluster's call in the Suggested names table's Stable column (the neighborhoods table's words).
            named, checked = results.cluster_stable(body.get("names"), kept)
            if checked:
                body["names"] = named
                body["stable_checked"] = True
            # The check line read again with the verdict: never "Looks fine" under "Not reproducible".
            again = workflow.check_line(tool, body, document, shown) if document else None
            if again:
                body["check"] = again
        warned = bool(body.get("warnings")) or (kept or {}).get("verdict") in ("unstable", "continuum")
    niche_said = None
    if tool == "neighborhoods" and edited and not body.get("niches"):
        # A Name groups run from before it computed the merged neighborhoods' own table (owner 2026-12-16).
        by = (_find(document, (body.get("edited") or {}).get("by")) or {}) if document else {}
        word = by.get("title") or edits.STEP_WORDS["neighborhoods"]
        body = {**body, "notes": [*(body.get("notes") or ()), {
            "kind": "edit_pending", "text": f"Each neighborhood across images is worked out on the merged groups when "
                                            f"{word} runs: run {word} again to see it here."}]}
    if tool == "neighborhoods" and body.get("niches"):
        # Each neighborhood across images, with the stability check's call once it ran (owner, 2026-12-04).
        body, niche_said = _niches_read(notebook_id, cell_id, document, body, edited=edited)
    try:
        said = reading.line(tool, body, work_for(document, cell_id).get("data_mode")) if document else None
    except Exception:  # noqa: BLE001 -- nor for want of its reading line
        said = None
    if said and warned:
        # Not "each group is a different cell type" when the checks doubt it (QA-R5-08).
        from plexora.plugins.scimap.server import headlines

        said = {"kind": "hypothesis", "text": headlines.doubt_sentence(body.get("stability"))}
    if tool == "markers" and body.get("shared_leader") and document:
        said, body = _shared_leader(document, body, said)
    if tool in ("cluster", "neighborhoods") and body.get("near_duplicates") and document and not edited:
        # An edited version's merges are made in Related: no Merge offers on the merged groups.
        said, body = _near_duplicates(document, tool, body, said)
    if tool == "cluster" and document and not edited:
        split = _split_offer(document, body)
        if split:
            body = {**body, "notes": [*(body.get("notes") or ()), split]}
    if niche_said:
        # Which neighborhoods hold up and which to check, by name, in place of "each is a compartment".
        near = said.get("text") if said and body.get("near_duplicates") else None
        said = {"kind": "hypothesis", "text": niche_said + (f" {near}" if near else "")}
    return {**body, "interpretation": said} if said else body


def _niches_read(notebook_id, cell_id, document, body, edited=False):
    """Neighborhood detection's per-neighborhood table: the stability check's call merged in when it ran,
    the verdict words where the signals agree, the headline naming them, and the two offers -- "Use these
    names" (a Name groups step pre-filled with the suggested names) and "Compare by" (a Compare groups step
    on the neighborhoods' shares per sample, one per sample column). Returns `(body, hypothesis or None)`."""
    from plexora.plugins.scimap.server import headlines

    # The stability check regrouped the step's own neighborhoods: an edited version's merged ones were not checked.
    kept = store.get_result(notebook_id, STABILITY_KEY.format(run_id=body["run_id"])) \
        if body.get("run_id") and not edited else None
    niches = results.niche_calls(body["niches"], kept)
    source = body.get("column") or body.get("label")
    if source:
        names = {r["id"]: r["name"] for r in niches["rows"] if r.get("name")}
        if any(k != v for k, v in names.items()) and not edited:
            niches["name_offer"] = {"label": "Use these names", "tool": "name_groups",
                                    "text": "Adds a Name groups step with these names, in a new column; the "
                                            "original column is kept. Edit any name before running it.",
                                    "params": {"source": source, "names": names}}
        niches["compare"] = _niche_compare(document, cell_id, source, niches.get("n_images") or 0)
    body = {**body, "niches": niches}
    if kept and kept.get("text"):
        body["stability"] = kept
    one = headlines.niche_one(niches)
    if one:
        body["notes"] = [*(body.get("notes") or ()), one]
    line = headlines.niche_sentence(niches)
    if line and body.get("headline"):
        body["headline"] = {**body["headline"], "rest": (body["headline"].get("rest") or "").rstrip() + " " + line}
    return body, headlines.niche_hypothesis(niches)


def _niche_compare(document, cell_id, source, n_images) -> dict:
    """"Compare by": one Compare groups step per sample column (each sample counted once), or why not."""
    if n_images < 2:
        return {"offers": [], "reason": "One image: neighborhoods cannot be compared between groups of samples."}
    try:
        work = work_for(document, cell_id) or {}
        roles = tools.column_roles(document, work)
        columns = tools.columns_for("samples", roles, work)
        if tools._sample_rows(document):  # noqa: SLF001
            # What Compare groups can compare: never the patient itself, nor a name each image has of its own.
            unit = tools.compare_prefill(document, work, roles).get("replicate")
            sizes = {c: tools.group_tally(document, work, c, unit).values() for c in tools.image_groups(document, work)
                     if c in columns and c != unit}
            columns = [c for c, n in sizes.items() if len(n) > 1 and max(n) > 1]
            first = tools.compare_prefill(document, work, roles).get("by")
            columns.sort(key=lambda c: c != first)
    except Exception:  # noqa: BLE001 -- an offer never fails the result
        columns = []
    if not columns:
        return {"offers": [], "reason": "No sample column (such as condition) to compare by; add one in Prepare "
                                        "data."}
    return {"offers": [{"label": column, "tool": "compare",
                        "params": {"what": "composition", "source": source, "by": column}} for column in columns],
            "text": "Adds a Compare groups step: the share of each neighborhood per sample, compared between "
                    "the groups, each sample counted once."}


def _merge_offer(source, members, noun, name=None):
    """A Name groups step that gives `members` one name, in a new column; `source` is kept (WP32). `name`: the
    suggested name the members share (`_shared_name`), proposed in place of "a+b"."""
    from plexora.plugins.scimap.server import headlines

    words = headlines.short_names(members)
    if all(re.fullmatch(r"-?\d+", str(m)) for m in members):
        # "clusters 1 and 5", never a bare "1 and 5".
        words = f"{noun}s {words}"
    joined = name or headlines.short_names(members, joiner="+")
    return {"kind": "merge", "text": f"Adds a Name groups step that names {words} as one {noun}"
                                     + (f", {name}," if name else ",") + " in a new column; the original column is kept.",
            "offer": {"label": f"Merge {words}" + (f" as {name}" if name else ""), "tool": "name_groups",
                      "params": {"source": source, "names": {str(m): joined for m in members}}}}


def _split_offer(document, body):
    """A Clustering step that divides the clusters whose markers say two kinds of cell, the others kept. None once made."""
    from plexora.plugins.scimap.server import headlines

    source, found = body.get("column") or body.get("label"), headlines.two_kinds(body)
    if not source or not found or not tools.install_has("tl.cluster", "collapseLabels") or any(
            c.get("tool") == "cluster" and (c.get("params") or {}).get("within") == source for c in document.get("cells") or []):
        return None
    several = len(found) > 1
    kinds = "; ".join(said + (f" in {k}" if several else "") for k, said in found.items())
    words = f"cluster{'s' if several else ''} {headlines.short_names(list(found))}"
    return {"kind": "split", "text": f"{words[0].upper()}{words[1:]} hold{'' if several else 's'} more than one kind of cell by the markers ({kinds}). "
                                     f"This adds a Clustering step that divides {'them' if several else 'it'}; every other cell keeps its cluster.",
            "offer": {"label": f"Split {words}", "tool": "cluster", "params": {"within": source, "parts": list(found)}}}


#: Suggestion tiers that name no cell type, so never a merged name.
_NO_NAME_TIERS = frozenset({"unknown", "mixed", "artifact"})


def _shared_name(names, members) -> str | None:
    """The suggested name every one of `members` shares, or None. tl.nameClusters names near-duplicate siblings
    apart ("T cell 1", "T cell (CD8-high)") and keeps the name they share in `sibling` ({group: the set, name}):
    that name first; then one name they all have; then one cell type, in the surest member's words for it."""
    by = {str(r.get("cluster")): r for r in names or () if isinstance(r, dict)}
    rows = [by.get(str(m)) for m in members]
    if len(rows) < 2 or any(r is None or r.get("tier") in _NO_NAME_TIERS for r in rows):
        return None
    sibs = [r.get("sibling") or {} for r in rows]
    if all(s.get("name") for s in sibs) and len({(str(s.get("group")), s["name"]) for s in sibs}) == 1:
        return str(sibs[0]["name"])  # one sibling set
    group = {str(m) for m in members}
    for r, sib in zip(rows, sibs):
        if sib.get("name") and str(sib.get("group")) in group - {str(r["cluster"])}:
            return str(sib["name"])  # a sibling named by its cluster
    if len({r.get("name") for r in rows}) == 1 and rows[0].get("name"):
        return str(rows[0]["name"])
    types = {r.get("type") for r in rows}
    if len(types) == 1 and rows[0].get("type"):
        surest = min(rows, key=lambda r: list(results.NAME_TIERS).index(r.get("tier") or "unknown"))
        first = (surest.get("candidates") or [{}])[0]
        return str(first.get("name") if first.get("type") == surest.get("type") and first.get("name")
                   else surest.get("name") or rows[0]["type"])
    return None


def _near_duplicates(document, tool, body, said):
    """WP32: near-duplicate neighborhoods (BIOLOGIST-13, BEGINNER-R5-09) or clusters that agree but for one
    feature (BIOLOGIST-R5-06). The line "each neighborhood is a compartment" is not said; each set gets a
    Merge offer, and clusters an offer to leave the feature out and cluster again (WP30's)."""
    source = body.get("column") or body.get("label")
    notes = list(body.get("notes") or ())
    if tool == "neighborhoods":
        said = {"kind": "hypothesis", "text": "Could mean: fewer compartments than neighborhoods. Merge the near "
                                              "duplicates, or ask for fewer neighborhoods."}
        groups = len(body.get("groups") or ())
        for members in body["near_duplicates"]:
            # Every neighborhood alike: merging them all leaves one value, so only "ask for fewer" is offered.
            if source and not (groups > 1 and len(members) >= groups):
                notes.append(_merge_offer(source, members, "neighborhood"))
        return said, {**body, "notes": notes}
    pairs = body["near_duplicates"][:3]
    for pair in pairs:
        if source:
            notes.append(_merge_offer(source, pair["groups"], "cluster",
                                      _shared_name(body.get("names"), pair["groups"])))
    genes = sorted({g.strip() for pair in pairs for g in str(pair.get("left_out") or "").split(",") if g.strip()
                    and not pair.get("same_without")})
    if genes and source:
        from plexora.plugins.scimap.server import lexicon

        word = lexicon.words((document.get("working") or {}).get("data_mode")).get("feature") or "marker"
        notes.append({"kind": "leave_out",
                      "text": f"Adds a Clustering step that reads every {word} but {', '.join(genes)}.",
                      "offer": {"label": f"Leave {', '.join(genes)} out and cluster again", "tool": "cluster",
                                "params": _recluster_params(document, source, genes)}})
    return said, {**body, "notes": notes}


def _recluster_params(document, source, features):
    """The params of the Clustering step that made `source`, with `features` added to its leave_out (WP30)."""
    for other in document.get("cells") or []:
        eff = ((other.get("run") or {}).get("effective") or {})
        if other.get("tool") == "cluster" and source and eff.get("label") == source:
            params = {k: v for k, v in (other.get("params") or {}).items() if k not in ("label", "leave_out")}
            params["leave_out"] = sorted({*((other.get("params") or {}).get("leave_out") or ()), *features})
            return params
    return {"leave_out": sorted(features)}


def _shared_leader(document, body, said):
    """Find markers where one feature leads more than 3 groups (WP30, BIOLOGIST-R5-06): the line "a group's
    top genes name its cell type" is not said of those groups, and the result offers to leave the feature out
    and cluster again (a new Clustering step with the clustering's own settings; offered, never a default)."""
    shared = body["shared_leader"]
    feature, led = shared["feature"], [str(g) for g in shared["groups"]]
    n_groups = len(body.get("tops") or {})
    if said:
        if n_groups and len(led) >= n_groups:
            said = None
        else:
            listed = ", ".join(led[:-1]) + " and " + led[-1] if len(led) > 1 else led[0]
            said = {**said, "text": said["text"].rstrip(".") + f". Not {listed}: {feature} leads them all."}
    params = _recluster_params(document, body.get("column"), [feature])
    from plexora.plugins.scimap.server import lexicon

    word = lexicon.words((document.get("working") or {}).get("data_mode")).get("feature") or "marker"
    note = {"kind": "shared", "text": f"Adds a Clustering step that reads every {word} but {feature}.",
            "offer": {"label": f"Leave {feature} out and cluster again", "tool": "cluster", "params": params}}
    return said, {**body, "notes": [*(body.get("notes") or ()), note]}


def _summary(notebook_id, cell_id, refresh=False) -> dict:
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    run = _shown_run(cell)
    if run is None:
        raise RunError("invalid_input", "This step has no result yet.")
    if run.get("imported"):
        # A run of the exported notebook: its numbers as exported, never
        # recomputed here (QA-STATE-09).
        cached = store.get_result(notebook_id, run["run_id"])
        if cached is None:
            raise RunError("precondition_missing", IMPORTED_NO_RESULT)
        return {**cached, "imported": True}
    _in_file(document, cell, run)
    work = work_for(document, cell_id)
    # v1-edit (owner 2026-12-16): the step's groups as merged in Related, kept apart from its own summary.
    edit = edits.edit_of(document, cell, work)
    kept_as = run["run_id"] + edits.key(edit)
    stamps = lineage.writes_digest(run) + edits.key(edit)
    if not refresh:
        cached = store.get_result(notebook_id, kept_as)
        if cached is not None and cached.get("v") == SUMMARY_VERSION and cached.get("stamps", "") == stamps:
            return _expression_names_only(cached, cell, run, document)
    _redraw_ok(document, cell)
    if cell["tool"] == "prepare":
        body = {"working": _public_work({k: v for k, v in work.items() if k != "columns"}),
                "unit": None}
    else:
        if not work.get("exists"):
            raise RunError("precondition_missing", "The working file is missing.")
        effective = dict(edits.effective(run.get("effective") or {}, edit, work=work))
        effective["experimental_unit"] = run.get("experimental_unit")
        _own_files(notebook_id, cell, run, effective)
        if cell["tool"] in ("umap", "pca"):
            effective["display"] = {"color": _umap_color(cell, document, work)}
        if cell["tool"] == "quality":
            effective["types_column"] = _types_column(document, work, exclude=effective.get("label"))
        try:
            # Under the file's lock, on whichever thread builds it (WP18 lock audit).
            with working.reading(work["path"]):
                body = results.summarize(cell["tool"], effective, work["path"], work,
                                         hand=drawn_for(document, effective), warnings=run.get("warnings") or ())
        except KeyError as exc:
            raise RunError("precondition_missing",
                           f"The result {exc.args[0] if exc.args else ''} is no longer in the working file. "
                           "Run the step again.") from exc
    body["run_id"] = run["run_id"]
    feature = lexicon.words(work.get("data_mode"))["Feature"]
    if feature != "Marker":  # Counted data: the tables' Marker column holds genes.
        for column in (body.get("table") or {}).get("columns") or ():
            if column.get("label") == "Marker":
                column["label"] = feature
    body["v"] = SUMMARY_VERSION
    body["stamps"] = stamps
    if edits.shown(edit):
        body["edited"] = {"column": edit["column"], "from": edit["from"], "by": edit["by"]}
    store.put_result(notebook_id, kept_as, body)
    return _expression_names_only(body, cell, run, document)


def _expression_names_only(body, cell, run, document):
    """A Clustering result's suggested names only when it clustered expression (owner, 2026-12-06,
    `tools.run_on_expression`): a summary kept from before the rule, of a spatial or aggregated layer, says none.
    Also, when served (never kept with the summary): the label columns' colours a step's tables draw their swatches
    in (Clustering, Find markers, Name groups)."""
    if cell.get("tool") == "name_groups" and body.get("mapping"):
        # Mapping's swatches in the plots' colours: the new labels' and the groups they were named from, read from
        # the data the step ran on (a subset's columns are not in the page's main-data lookup).
        work = work_of(document, data_id_of(document, cell))
        source = ((run.get("effective") or {}).get("inputs") or {}).get("source") or (cell.get("params") or {}).get("source")
        colors = _column_colors(work, body.get("column")) if body.get("column") else None
        source_colors = _column_colors(work, source) if source else None
        return {**body, **({"colors": colors} if colors else {}), **({"source_colors": source_colors} if source_colors else {})}
    if cell.get("tool") == "neighborhoods" and body.get("column"):
        # Related neighborhoods' swatches, as below: before a column's first plot the page's own ten colors stood
        # in, and with 12 neighborhoods the tumor and the macrophages had one color.
        colors = _column_colors(work_of(document, data_id_of(document, cell)), body["column"])
        return {**body, "colors": colors} if colors else body
    if cell.get("tool") in ("markers", "composition") and body.get("column"):
        # Top markers' swatches, and Cell composition's table's, in the colours the plots use, read from the data the step ran on (as below).
        colors = _column_colors(work_of(document, data_id_of(document, cell)), body["column"])
        return {**body, "colors": colors} if colors else body
    if cell.get("tool") != "cluster" or not (body.get("names") or body.get("names_note")):
        return body
    work = work_of(document, data_id_of(document, cell))
    if tools.run_on_expression(run.get("effective"), document, work):
        # The table's swatches in the plot's colours: the column is on the data the step ran on (a subset's,
        # often), which the page's main-data lookup does not hold. Read when served, never kept with the summary.
        colors = _column_colors(work, body.get("column") or body.get("label") or (run.get("effective") or {}).get("label"))
        return {**body, "colors": colors} if colors else body
    return {k: v for k, v in body.items() if k not in ("names", "names_note")}


# -- figures (SCIMAP Pro's own plots) ----------------------------------------


#: An imported step whose result the .scimap file did not carry.
IMPORTED_NO_RESULT = "From the exported notebook, exported without its result. Run the step to compute it here."


def _figure_inputs(notebook_id, cell_id):
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    run = _shown_run(cell)
    if run is None or cell["tool"] == "prepare":
        raise RunError("invalid_input", "This step has no figures.")
    if run.get("imported"):
        raise RunError("precondition_missing", "From the exported notebook: run the step here to draw its plots.")
    work = work_for(document, cell_id)
    if not work.get("exists"):
        raise RunError("precondition_missing", "The working file is missing.")
    _in_file(document, cell, run)
    edit = edits.edit_of(document, cell, work)
    effective = dict(edits.effective(run.get("effective") or {}, edit, work=work))
    _own_files(notebook_id, cell, run, effective)
    display = {"color": _umap_color(cell, document, work)} if cell["tool"] in ("umap", "pca") else {}
    if results.hand_used(effective, drawn_for(document, effective)):
        work = {**work, "_hand": True}  # a comparison of labels drawn by hand shows no p, as its table
    if edits.shown(edit):
        # v1-edit: its plots are kept apart from the step's own (the figure keys read `display`).
        display["edited"] = edit["run_id"]
    from plexora.plugins.scimap.server import palette, tissue

    if tissue.linked(document, work):
        # An image is linked: the step offers its Image overlay (views._overlay).
        display["linked"] = True
    size = views._um_per_px(work)  # noqa: SLF001
    if size:
        # A plot says its lengths in µm with the pixel size: one set or changed since draws it again.
        display["microns"] = size

    if cell["tool"] in views.BY_IMAGE_GROUPS and len(work.get("images") or ()) > 1:
        # By image stands its images group by group: read from the sample table as it is now.
        display["image_groups"] = tools.image_groups(document, work)
        display["images_by"] = tools.images_stood_by(document, work)
    if cell["tool"] == "svg":
        # The cell types a gene's map is set beside: is the pattern only theirs?
        roles = tools.column_roles(document, work)
        named = [c for c in tools.columns_for("labels", roles) if roles.get(c) != "regions"]
        if named:
            display["labels"] = tools.spatial_labels(document, named, roles)
    picked = palette.picked_digest(notebook_id)
    if picked:
        # Colours a person picked: a plot drawn before the pick is drawn again (views read only "color").
        display["palette"] = picked
    return cell, run, work, effective, display


def _own_files(notebook_id, cell, run, effective) -> None:
    """Where a step that keeps files of its own finds this run's (Custom plot). Told when it is read, never stored:
    a notebook's folder can move."""
    from plexora.plugins.scimap.server import registry

    entry = registry.added(cell["tool"])
    if entry is not None and (entry.run or entry.make) is not None and run.get("version"):
        effective["files"] = str(_version_dir(notebook_id, cell, run["version"]))


def _files_kept(cell, dest) -> bool:
    """Whether a version of such a step still has them."""
    from plexora.plugins.scimap.server import plotstep

    return cell["tool"] == plotstep.TOOL and plotstep.kept(dest)


def _in_file(document, cell, run):
    """Refuse a view, figure or export of a result the file no longer holds
    (its content stamps moved): say so and never recompute (ADVQA-R4-03)."""
    if cell.get("tool") in ("prepare", "gate"):
        return  # Prepare has no result; a gate step follows the viewer's gates by design
    why = lineage.not_in_file(run, document)
    if why:
        raise RunError("precondition_missing", why, {"reason": "not_in_file"})


def _redraw_ok(document, cell):
    """Refuse a new drawing of a summary step whose inputs moved since it ran
    (Cell composition after a recluster): it would show the new result under
    this run's name. What was drawn before is still served from the cache
    (ARCHITECTURE-R5-03)."""
    why = lineage.redraw_refused(cell, document)
    if why:
        raise RunError("precondition_missing", why, {"reason": "inputs_changed"})


def _set_key(run, cell, display):
    from plexora.plugins.scimap.server import views as _views

    return figures.key(run["run_id"], {"display": display, "stamps": lineage.writes_digest(run),
                                       "panels": _views.clean_panels(cell["tool"], cell.get("views"))})


def _view_key(run, view, opts, display):
    # The stamps the run wrote are part of the key (PRINCIPLES-04): a result
    # rewritten under the same run never serves the figure drawn before.
    from plexora.plugins.scimap.server import related

    # The tree views (Related clusters, Related neighborhoods) carry their own version: a change to what they send
    # redraws them alone, never every figure (FIGURE_VERSION).
    tree = {"tree": related.VERSION} if view == "related" else {}
    return figures.key(run["run_id"], {"display": display, "view": view, "opts": opts or {},
                                       "stamps": lineage.writes_digest(run), **tree})


def _catalogue(cell, effective, work, display):
    from plexora.plugins.scimap.server import views as _views

    c = _views.context(cell["tool"], effective, work, display)
    return _views.catalogue(cell["tool"], c), _views.panels_of(cell, c)


def _build_figures(notebook_id, cell_id) -> dict:
    """On the runner thread: build (or reuse) one step's panels. Each panel is
    cached by its own view and settings, so a view drawn once (a switch back
    and forth, a panel added) is not drawn again."""
    cell, run, work, effective, display = _figure_inputs(notebook_id, cell_id)
    key = _set_key(run, cell, display)
    cached = store.get_result(notebook_id, key)
    if cached is not None:
        return cached
    catalogue, panels = _catalogue(cell, effective, work, display)
    out = []
    for panel in panels:
        entry = _drawn(notebook_id, cell, run, work, effective, display, panel["view"], panel["opts"])
        out.append({"name": panel["id"], "opts": panel["opts"], **entry, **({"back": panel["back"]} if panel.get("back") else {})})
    body = {"run_id": run["run_id"], "display": display, "catalogue": catalogue, "figures": out}
    store.put_result(notebook_id, key, body)
    return body


def _own_view(effective, view):
    """Related reads the step's own groups even in its edited version (v1-edit): it is where merges are made."""
    if view in edits.OWN_VIEWS and effective.get("edited"):
        return {**{k: v for k, v in effective.items() if k != "edited"}, "label": effective["edited"]["from"]}
    return effective


def _drawn(notebook_id, cell, run, work, effective, display, view, opts, compute=False):
    """One view, from the cache or drawn here (on the runner thread)."""
    effective = _own_view(effective, view)
    key = _view_key(run, view, opts, display)
    cached = store.get_result(notebook_id, key)
    if cached is not None:
        return cached
    data = None
    # Under the file's lock: a label written meanwhile waits for this read (WP18 lock audit).
    with working.reading(work["path"]):
        if compute:
            data = figures.computed(run["run_id"], cell["tool"], effective, work["path"], work)
        elif view == "radii":
            data = figures.held(run["run_id"], work)  # no other view reads it: it holds none of the step's results
        entry = figures.draw(cell["tool"], effective, work["path"], work, view, opts, display, data=data)
    if not entry.get("needs_compute") and not entry.get("error"):
        entry["in_result"] = _in_result(notebook_id, cell, view, opts, entry, work)
        store.put_result(notebook_id, key, entry)
    return entry


def _in_result(notebook_id, cell, view, opts, entry, work) -> list:
    """WP19: "In your result", the sentences on the numbers behind this view, read from the step's summary and
    what the figure shows; cached with the figure, so they follow its view, image and top-N."""
    from plexora.plugins.scimap.server import reading

    try:
        body = _summary(notebook_id, cell["id"])
    except Exception:  # noqa: BLE001 -- the figure never fails for want of its sentences
        return []
    return reading.in_result(cell["tool"], view, body, opts=opts, entry=entry, mode=work.get("data_mode"))


def figures_for(notebook_id, cell_id, timeout=180) -> dict:
    """One step's figures, from the cache or drawn next on the runner."""
    shown = _shown_run(_find(store.load(notebook_id), cell_id) or {})
    if shown and shown.get("imported"):
        # An imported result: its headline and tables show, its plots need a
        # run here (QA-STATE-09).
        return {"run_id": shown["run_id"], "display": {}, "catalogue": [], "figures": [], "imported": True}
    cell, run, work, effective, display = _figure_inputs(notebook_id, cell_id)
    key = _set_key(run, cell, display)
    cached = store.get_result(notebook_id, key)
    if cached is not None:
        return _with_reading(_fresh_catalogue(cached, cell, effective, work, display), cell, work)
    # A new set of panels whose views were each drawn before (a panel taken
    # out, the order changed, a view switched back) is put together from the
    # run's stored figures, with no file read and never behind a running
    # step (proposal A10).
    catalogue, panels = _catalogue(cell, effective, work, display)
    out = []
    for panel in panels:
        entry = store.get_result(notebook_id, _view_key(run, panel["view"], panel["opts"], display))
        if entry is None:
            out = None
            break
        out.append({"name": panel["id"], "opts": panel["opts"], **entry, **({"back": panel["back"]} if panel.get("back") else {})})
    if out is not None:
        body = {"run_id": run["run_id"], "display": display, "catalogue": catalogue, "figures": out}
        store.put_result(notebook_id, key, body)
        return _with_reading(body, cell, work)
    _redraw_ok(store.load(notebook_id), cell)
    return _with_reading(_on_runner("figures",lambda job: _build_figures(notebook_id, cell_id),
                                    notebook_id, cell_id, timeout, key=f"{notebook_id}:{key}"), cell, work)


def _fresh_catalogue(body, cell, effective, work, display) -> dict:
    """A kept set of figures with today's views (2026-12-16): the catalogue a set was drawn with is kept with it,
    so a view added since (Related neighborhoods) never showed on a step drawn before. Some steps' views read
    the working file (an interaction's top pairs), so it is built under the file's lock; while a step writes the
    file the kept one is served, never waiting behind the run (A10). The figures are untouched."""
    if not isinstance(body, dict) or not isinstance(body.get("catalogue"), dict):
        return body
    path = (work or {}).get("path")
    lock = working.read_lock(path, wait=2.0) if path else None
    if path and lock is None:
        return body
    try:
        return {**body, "catalogue": _catalogue(cell, effective, work, display)[0]}
    except Exception:  # noqa: BLE001 -- the kept one still draws
        return body
    finally:
        if lock is not None:
            lock.release()


def _with_reading(body, cell, work) -> dict:
    """The figures body with each view's How to read this (C7). Added on the
    way out, so the cached body and its key are unchanged."""
    from plexora.plugins.scimap.server import reading, views as _views

    if not isinstance(body, dict):
        return body
    try:
        return {**body, "catalogue": reading.decorate(body.get("catalogue"), cell["tool"], work.get("data_mode"),
                                                       _views.unit_of(work))}
    except Exception:  # noqa: BLE001 -- the plots never fail for want of their reading help
        return body


def view_for(notebook_id, cell_id, view, opts=None, compute=False, timeout=180) -> dict:
    """One view of a step's result with its settings, drawn from what the run
    stored: switching a view never runs the analysis again. `compute` makes
    what a compute view needs (Across radii) in memory first."""
    from plexora.plugins.scimap.server import views as _views

    cell, run, work, effective, display = _figure_inputs(notebook_id, cell_id)
    opts = _views.clean_opts(opts)
    if _views.find(cell["tool"], view) is None:
        raise RunError("invalid_input", f"This step has no view {view!r}.")
    cached = store.get_result(notebook_id, _view_key(run, view, opts, display))
    if cached is not None:
        return cached
    _redraw_ok(store.load(notebook_id), cell)
    return _on_runner("view",lambda job: _drawn(notebook_id, cell, run, work, effective, display,
                                                 view, opts, compute=compute),
                      notebook_id, cell_id, timeout,
                      key=f"{notebook_id}:{_view_key(run, view, opts, display)}:{bool(compute)}")


def figure_file(notebook_id, cell_id, name, fmt, view=None, opts=None, timeout=180) -> tuple[bytes, str]:
    """One figure for a paper: matplotlib through SCIMAP Pro, as PNG/PDF/SVG.
    `view` and `opts` draw the view as the page shows it now."""
    from plexora.plugins.scimap.server import views as _views

    cell, run, work, effective, display = _figure_inputs(notebook_id, cell_id)
    effective = _own_view(effective, view)
    opts = _views.clean_opts(opts)
    _redraw_ok(store.load(notebook_id), cell)

    def draw(job):
        try:
            with working.reading(work["path"]):
                data = figures.computed(run["run_id"], cell["tool"], effective, work["path"], work) \
                    if view == "radii" else None
                return figures.export(cell["tool"], effective, work["path"], work, name, fmt, display,
                                      cell=cell, view=view, opts=opts, data=data)
        except KeyError as exc:
            raise RunError("invalid_input", f"This step has no figure {name!r}.") from exc
        except ValueError as exc:
            raise RunError("invalid_input", str(exc)) from exc

    import hashlib
    import json

    wanted =hashlib.sha1(json.dumps([name, fmt, view, opts or {}], sort_keys=True, default=str).encode()).hexdigest()[:12]
    return _on_runner("figure_file", draw, notebook_id, cell_id, timeout,
                      key=f"{notebook_id}:{figures.key(run['run_id'], display)}:file:{wanted}")


def _on_runner(kind, work_fn, notebook_id, cell_id, timeout, key=None):
    """Draw on the runner, next in line. With `key` (the figure's cache key),
    a request for a figure already queued or drawing waits on that job, and a
    queued job no request waits on any more is dropped (ARCHITECTURE-R5-07)."""
    job = runner.submit(runner.Job(kind, work_fn, notebook_id=notebook_id, cell_id=cell_id,
                                   label="Drawing", key=key), front=True)
    try:
        state = runner.wait(job.id, timeout) or {}
    finally:
        runner.release(job)
    if state.get("status") != "done":
        error = state.get("error") or {}
        if state.get("status") in ("queued", "running"):
            raise RunError("busy", "Another step is running; the figure is drawn when it finishes.")
        raise RunError(error.get("code") or "internal_error",
                       error.get("message") or "The figure could not be drawn.")
    return job.result


#: The cache key of a clustering's stability check, per run.
STABILITY_KEY = "{run_id}:stability:1"


def stability(notebook_id, cell_id, compute=False, timeout=900) -> dict | None:
    """A clustering's stability check, on demand (QA-DATA-01, COMPUTATIONAL-R4-15):
    reseeded runs against the stored clusters and the separation against
    shuffled markers, on a sample read into memory. Nothing is written to the
    data. Kept per run; `compute=False` returns what is kept, or None."""
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    if cell.get("tool") not in ("cluster", "neighborhoods"):
        # COMPUTATIONAL-R5-08 (WP32): Neighborhood detection has the check too.
        raise RunError("invalid_input", "Only a Clustering or Neighborhood detection step has a stability check.")
    run = _shown_run(cell)
    if not run or run.get("status") != "done":
        raise RunError("precondition_missing", "Run the clustering first.")
    key = STABILITY_KEY.format(run_id=run["run_id"])
    cached = store.get_result(notebook_id, key)
    if cached is not None or not compute:
        return _stability_read(cached, cell, document)
    work = work_for(document, cell_id)
    if not work.get("exists"):
        raise RunError("precondition_missing", "The working file is missing.")
    effective = dict(run.get("effective") or {})

    def check(job):
        with _reading(work["path"]):
            body = results.stability_check(work["path"], effective, work)
        store.put_result(notebook_id, key, body)
        return body

    return _stability_read(_on_runner("stability", check, notebook_id, cell_id, timeout), cell, document)


def _stability_read(found, cell, document):
    """The stability check with its "In your result" sentences (WP19), added on the way out."""
    if not isinstance(found, dict):
        return found
    from plexora.plugins.scimap.server import reading

    try:
        mode = work_for(document, cell["id"]).get("data_mode")
    except Exception:  # noqa: BLE001
        mode = None
    said = reading.stability(found, cell.get("tool"), mode)
    return {**found, "in_result": said} if said else found


def column_summary(notebook_id, name, cell_id=None) -> dict:
    """Sizes and highest markers of each group of one label column, for the
    annotation and merge tables. `cell_id`: read on the data that step works
    on (BEGINNER-R5-01, BEGINNER-02: Name groups on a subset), else All cells."""
    document = store.load(notebook_id)
    if cell_id:
        _find(document, cell_id)
    work = work_for(document, cell_id) if cell_id else work_of(document)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    if name not in {c["name"] for c in work.get("columns") or []}:
        raise RunError("invalid_input", f"The working file has no column {name!r}.")
    with _reading(work["path"]):
        body = results.clean(results.labels_summary(work["path"], name, work))
    # The dots in the plots' colors, as the step's own tables have them (_expression_names_only).
    colors = _column_colors(work, name)
    return {**body, "colors": colors} if colors else body


FLAGS_BY_TYPE_KEY = "{run_id}:flags_by_type:{types}:{stamp}"


def flagged_by_type(notebook_id, cell_id, keep=None) -> dict | None:
    """Check quality's "Flagged by cell type" (BIOLOGIST-R5-04, BIOLOGIST-R2-01):
    the share of each cell type the leave-out would remove when the reasons
    in `keep` stay (default `KEPT_FLAGS`), read on the step's data by SCIMAP
    Pro (`results.flags_by_type`, kept per run, types column and file) and
    worded by `results.by_type_report`. None when the data holds no labels."""
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    run = _shown_run(cell) or {}
    if cell.get("tool") != "quality" or run.get("status") != "done":
        raise RunError("invalid_input", "Only a finished Check quality step reports flags by cell type.")
    label = (run.get("effective") or {}).get("label")
    work = work_for(document, cell_id)
    if not label or not work.get("exists"):
        return None
    types = _types_column(document, work, exclude=label)
    if not types:
        return None
    key = FLAGS_BY_TYPE_KEY.format(run_id=run.get("run_id"), types=types, stamp=work.get("mtime"))
    counts = store.get_result(notebook_id, key)
    if counts is None:
        with _reading(work["path"]):
            counts = results.flags_by_type(work["path"], label, types)
        if counts is None:
            return None
        store.put_result(notebook_id, key, counts)
    keep = list(KEPT_FLAGS) if keep is None else [str(k) for k in keep]
    return results.clean(results.by_type_report(counts, types, keep, title=_types_title(types, work)))


def _types_column(document, work, exclude=None):
    """The latest cell-type labels of the data (cell types, names, clusters); with none, the image column. Never a
    column of the file named like a batch, slide or patient (`tools._BATCH_NAME`): a `batch` column that came with
    the data is not a cell type. None without an image column either."""
    roles = tools.column_roles(document, work)
    image = (work or {}).get("image_column") or "imageid"
    joined = tools.join_copy(work)
    choices = [c for c, r in roles.items() if c != exclude and c != image and c not in joined and
               (r == "clusters" or (r == "labels" and not tools._BATCH_NAME.search(str(c))))]  # noqa: SLF001
    if choices:
        return tools.default_choice("labels", choices, roles, document)
    present = {c.get("name") for c in (work or {}).get("columns") or []}
    return image if image in present or not present else None


def _types_title(types, work) -> str | None:
    """The leave-out's "Flagged by" heading for the image column: "Image"; else None (the column's own words)."""
    return "Image" if types and types == ((work or {}).get("image_column") or "imageid") else None


def display_of(notebook_id, cell_id) -> dict:
    """What a step's plots are drawn with unless a plot says otherwise: a UMAP's color."""
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    return {"color": _umap_color(cell, document, work_for(document, cell_id))} if cell["tool"] in ("umap", "pca") else {}


def _umap_color(cell, document, work):
    roles = tools.column_roles(document, work)
    shown = _shown_run(cell) or {}
    chosen = (cell.get("params") or {}).get("color") or \
        ((shown.get("effective") or {}).get("display") or {}).get("color")
    if chosen and chosen in roles:
        return chosen
    # What the cells are (types, clusters), whenever it was made: neighborhoods, aggregates and ROIs say where they sit.
    choices = [c for c in tools.columns_for("labels", roles) if roles[c] in ("labels", "clusters")] \
        or tools.columns_for("labels", roles)
    return tools.default_choice("labels", choices, roles, document)


def color_codes(notebook_id, cell_id, column) -> dict:
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    run = _shown_run(cell)
    work = work_for(document, cell_id)
    if run is None or not work.get("exists"):
        raise RunError("invalid_input", "This step has no result yet.")
    label = edits.effective(run.get("effective") or {}, edits.edit_of(document, cell, work), work=work).get("label")
    with _reading(work["path"]):
        scatter = results.scatter(work["path"], label)  # same sample, same order
    import numpy as np

    n = scatter["n_total"]
    idx = np.arange(n)
    if scatter["sampled"]:
        rng = np.random.default_rng(0)
        idx = np.sort(rng.choice(n, results.SCATTER_MAX, replace=False))
    with _reading(work["path"]):
        return results.clean(results.color_codes(work["path"], column, idx))


def lasso(notebook_id, cell_id, polygon, color=None) -> dict:
    import numpy as np

    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    run = _shown_run(cell)
    work = work_for(document, cell_id)
    if run is None or not work.get("exists"):
        raise RunError("invalid_input", "This step has no result yet.")
    label = edits.effective(run.get("effective") or {}, edits.edit_of(document, cell, work), work=work).get("label")
    with _reading(work["path"]):
        out, inside = results.lasso(work["path"], label, polygon, color)
        images = results.obs_column(work["path"], work.get("image_column") or "imageid").astype(str)
    path = store.notebook_dir(notebook_id) / f"selection_{cell_id}.npy"
    np.save(path, np.flatnonzero(inside))
    per = {}
    for image in np.unique(images[inside]).tolist():
        per[image] = int((images[inside] == image).sum())
    out["per_project"] = per
    return results.clean(out)


# -- the viewer -----------------------------------------------------------


def show_in_viewer(notebook_id, cell_id, *, focus=None, selection=False, project=None, cells=None,
                   image=None, column=None, data_id=None, pair=None, polar=None) -> dict:
    """Record what to colour, and where to open the viewer. `cells`: a bitmask
    over the working file's rows the page chose (Gate cells' quadrant), kept
    as the step's selection first. `image`: the image value the page is
    showing; the viewer opens that image's project. `column`: the category
    column a map is coloured by now (its Color by), in place of the step's own;
    with no `cell_id` (a map that is no step's: View data, ROIs, Subsets) the
    viewer is opened on the notebook's data `data_id` with it. `pair`: the
    pair of cell types an interaction or distance map shows ("See in tissue"),
    `{from, to, links, density, scale, range, stops}`; the viewer colours it as
    the map does and draws its lines and density (overlay `kind` "pair"). `polar`: the marker, pair, layers,
    colour and sliders a Cell polarization map shows; the viewer colours the cells and draws the arrows (overlay
    `kind` "polar")."""
    from plexora.plugins.scimap.server import images as _images

    document = store.load(notebook_id)
    cell = _find(document, cell_id) if cell_id else None
    run = _shown_run(cell) if cell else None
    work = work_for(document, cell_id) if cell_id else work_of(document, data_id or MAIN)
    if not work.get("exists"):
        raise RunError("invalid_input", "Prepare the data first.")
    if column is not None:
        known = {c.get("name") for c in work.get("columns") or [] if isinstance(c, dict)}
        if str(column) not in known:
            raise RunError("invalid_input", f"There is no column {column!r} in these cells.")
        column = str(column)
    chosen_column = column
    tool_id = cell["tool"] if cell else None
    effective = edits.effective((run or {}).get("effective") or {}, edits.edit_of(document, cell, work), work=work) \
        if cell else (run or {}).get("effective") or {}
    column = None
    if tool_id is None:
        pass
    elif tool_id in tools.LABEL_TOOLS:
        column = effective.get("label")
    elif tool_id in ("composition", "expression", "distance", "interaction", "markers", "compare", "association",
                     "survival", "mixed_model", "fold_change", "polarization"):
        column = (effective.get("inputs") or {}).get("source")
    elif tool_id == "proximity":
        # The zone's cells, each in its type's color; with an older SCIMAP Pro the chosen types' cells it reaches.
        column = effective.get("label")
        if f"{column}_zone" in {c.get("name") for c in work.get("columns") or [] if isinstance(c, dict)}:
            column = f"{column}_zone"
    elif tool_id == "hotspots":
        # All of those looked for together on one map; else the one the headline names first (else the first mapped),
        # as hot / cold / none.
        shown = effective.get("display") or {}
        names = [str(n) for n in shown.get("names") or []]
        top = "where" if shown.get("together") else None
        if top is None and len(names) > 1 and effective.get("label") and work.get("path"):
            try:
                from plexora.plugins.scimap.server import results

                top = results.hotspots_top(work.get("path"), effective.get("label"))
            except Exception:  # noqa: BLE001 -- the first mapped stands
                top = None
        name = top if top in names or shown.get("together") else (names[0] if names else None)
        column = f"{effective.get('label')}_{name}" if name and effective.get("label") else None
    elif tool_id == "gradients":
        # The column the structure is in (its distances are numbers, not groups to colour).
        column = (effective.get("inputs") or {}).get("source")
    elif tool_id == "boundary":
        # Interface or interior; around one region, the four places.
        column = effective.get("label")
        if (effective.get("kwargs") or {}).get("focus"):
            column = f"{column}_zone"
    elif tool_id in ("umap", "pca"):
        column = _umap_color(cell, document, work)
    elif tool_id in ("quality", "python"):
        column = effective.get("label")
    if chosen_column is not None:
        column = chosen_column
    if cell is not None and run is None and tool_id not in ("prepare", "gate"):
        raise RunError("invalid_input", "Run this step first.")
    # A map that is no step's keeps its selection under its own name.
    sel_key = cell_id or "map"
    if cells is not None:
        import numpy as np

        from plexora.plugins.scimap.server import embedding

        chosen = embedding.rows_from_bitmask(cells, int(work.get("n_cells") or 0))
        np.save(store.notebook_dir(notebook_id) / f"selection_{sel_key}.npy", np.flatnonzero(chosen))
        with _reading(work["path"]):
            overlay.save_selection(store.notebook_dir(notebook_id) / f"selection_{sel_key}.npz", work["path"],
                                   work.get("image_column") or "imageid", work.get("cell_column"),
                                   np.flatnonzero(chosen))
        selection = True
    context = document["context"]
    # The projects the cells are on (a piece's own after Separate samples), which the viewer opens on and walks;
    # the overlay is drawn on those and on the notebook's own.
    viewer = _images.viewer_projects(document, work)
    projects = list(dict.fromkeys([*viewer, *context["projects"]]))
    # Each project's cells are the rows whose image value its image shows
    # (the registry), not the rows whose value happens to equal its name.
    shown_by_project = {}
    for shown in _images.image_scope(document, work):
        # Several values on one image (the pieces of an image split into separate samples).
        shown_by_project.setdefault(shown["project"], []).append(shown["name"])
    record = {"notebook_id": notebook_id, "cell_id": cell_id, "path": work["path"],
              "image_column": work.get("image_column") or "imageid",
              "images_by_project": shown_by_project,
              "cell_column": work.get("cell_column"), "projects": projects,
              "context": {"kind": context["kind"], "id": context["id"], "name": context["name"]},
              "title": (f"{tools.TOOLS[tool_id]['name']}" + (f" v{run['version']}" if (run or {}).get("version")
                                                              else "") + (f" ({column})" if column else ""))
              if tool_id else (column or "Selected cells"),
              "column": column, "focus": [str(f) for f in focus] if focus else None, "kind": "labels",
              # Keyed to the file it was made on and the step's version
              # (ARCHITECTURE-14): a record on another file is dropped.
              "data_id": data_id_of(document, cell) if cell else (data_id or MAIN), "version": (run or {}).get("version"),
              "workspace": _file_workspace(work["path"]), "colors": _column_colors(work, column)}
    pair = _pair_request(pair) if tool_id in ("interaction", "distance") and not selection else None
    if pair and column and (pair["from"] or pair["to"]):
        side = lambda v: v or "every cell type"  # noqa: E731
        record.update(kind="pair", focus=None,
                      title=f"{tools.TOOLS[tool_id]['name']}: {side(pair['from'])} \u2192 {side(pair['to'])}",
                      pair={**pair, "tool": tool_id, "effective": effective,
                            # What the viewer's bar offers for From and To, in the notebook's colours.
                            "choices": _pair_choices(work, column), "colors": record.get("colors") or {},
                            "work": {k: work.get(k) for k in ("path", "image_column", "x_column", "y_column",
                                                               "coordinate_unit", "microns_per_unit", "mtime")}})
    if tool_id == "polarization" and polar is None and not selection and run is not None:
        # The step's own View in tissue sends no map state: open on the pair its headline names, so a step
        # run without cell labels (no column to colour) still shows its arrows.
        polar = _polar_default(work, effective)
    if tool_id == "polarization" and isinstance(polar, dict) and not selection:
        record = _polar_record(record, work, effective, column, polar)
        column = record["column"]
    if selection:
        path = store.notebook_dir(notebook_id) / f"selection_{sel_key}.npy"
        if not path.is_file():
            raise RunError("invalid_input", "Draw a selection first.")
        ids = path.with_suffix(".npz")
        record.update(kind="selection", selection=str(path), title="Selected cells",
                      **({"selection_ids": str(ids)} if ids.is_file() else {}))
    if column is None and not selection:
        overlay.clear()
        record = None
    else:
        overlay.put(record)
    from_image = _images.project_of(document, work, image) if image is not None else None
    candidates = viewer or projects
    if project and project in projects:
        target = project
    elif from_image in projects:
        target = from_image
    elif selection:
        target = _project_with_most_selected(record, candidates, _images.table_scope(document, work))
    else:
        target = ctx.last_viewed(candidates) if context["kind"] == "dataset" or len(candidates) > 1 else candidates[0]
    if record is not None and target not in shown_by_project:
        info = _images.build(document, work)["projects"].get(target) or {}
        if info.get("status") == "unresolved":
            raise _images.unresolved_error(target, info.get("values") or [], record["image_column"])
    return {"project": target, "overlay": overlay.public(record) if record else None,
            "annotation": overlay.ANNOTATION if record else None}


def _pair_choices(work, column) -> list:
    """The cell types of `column`, in the notebook's order: what a pair's From and To can be."""
    try:
        from plexora.plugins.scimap.server import embedding

        with _reading(work["path"]):
            cats, _ = embedding.categorical_codes(work["path"], column)
        return [str(c) for c in cats][:500]
    except Exception:  # noqa: BLE001 -- the viewer's bar then offers what the record names
        return []


def _polar_default(work, effective) -> dict:
    """A Cell polarization map's state when the page names none: the strongest pair of the result (marker and
    what it points toward), else the first marker measured."""
    top = None
    if effective.get("label") and work.get("path"):
        try:
            from plexora.plugins.scimap.server import results

            with _reading(work["path"]):
                top = results.polarization_top(work["path"], effective.get("label"))
        except Exception:  # noqa: BLE001 -- an old step or no result: the first marker stands
            top = None
    return {"marker": top[0], "to": top[1]} if top else {}


def _polar_record(record, work, effective, column, polar) -> dict:
    """The overlay record of a Cell polarization map (overlay `kind` "polar"), or `record` unchanged when the
    page's state does not name a marker the step measured."""
    from plexora.plugins.scimap.server import polar as _polar

    params = _polar.step_params(work, effective)
    tested = bool(params.get("tested"))
    # Cells: the cell types results were split by; Toward: what the markers were tested toward.
    choices = [str(g) for g in params.get("groups") or []] if tested else []
    towards = [str(t) for t in params.get("features") or []] if tested else []
    state = overlay.polar_request(polar, params.get("markers") or [], choices, tested, towards)
    if state is None:
        return record
    state.update(tested=tested, markers=[str(m) for m in params.get("markers") or []], choices=choices,
                 towards=towards,
                 colors=record.get("colors") or {}, data_at=time.time(), tool="polarization", effective=effective,
                 work={k: work.get(k) for k in ("path", "image_column", "x_column", "y_column", "coordinate_unit",
                                                 "microns_per_unit", "mtime")})
    return {**record, "kind": "polar", "focus": None,
            "column": params.get("column") or column or effective.get("label") or "polarization",
            "title": overlay.polar_title(tools.TOOLS["polarization"]["name"], state), "polar": state}


def _pair_request(pair) -> dict | None:
    """The page's pair, checked: two sides (a type, or None for every type), the layers, the colour scale, and a
    distance's Near within (its density)."""
    from plexora.plugins.scimap.server import views as _views

    if not isinstance(pair, dict):
        return None
    side = lambda v: str(v)[:200] if isinstance(v, str) and v and v != "*" else None  # noqa: E731
    stops = [str(c) for c in pair.get("stops") or [] if isinstance(c, str) and len(c) <= 9][:32]
    rng = pair.get("range")
    try:
        rng = [float(rng[0]), float(rng[1])] if isinstance(rng, list) and len(rng) == 2 else None
    except (TypeError, ValueError):
        rng = None
    return {"from": side(pair.get("from")), "to": side(pair.get("to")), "links": bool(pair.get("links")),
            "density": bool(pair.get("density")), "scale": "log" if pair.get("scale") == "log" else "linear",
            "range": rng, "stops": stops or None, "near": _views.near_of(pair)}


def _project_with_most_selected(record, projects, project_of=None):
    import numpy as np

    try:
        idx = np.load(record["selection"])
        with _reading(record["path"]):
            images = results.obs_column(record["path"], record["image_column"]).astype(str)[idx]
        values, counts = np.unique(images, return_counts=True)
        best = str(values[int(np.argmax(counts))])
        best = (project_of or {}).get(best, best)
        return best if best in projects else ctx.last_viewed(projects)
    except Exception:  # noqa: BLE001
        return ctx.last_viewed(projects)


# -- versions -------------------------------------------------------------
#
# Every run of a step is a version. The working file holds the current
# version's result; a version a newer run replaced is kept in its folder
# (server/versions.py) and can be made current again, branched from, or
# copied to a new step. A run whose call and inputs equal a kept version's is
# not computed again: that version's result is put back ("Reused v2's
# result"). Nothing in the history is deleted when an upstream step changes:
# the steps that read it say Outdated, with their results kept.


def _versions(notebook_id, cell_id) -> list:
    """The step's runs, oldest first, each with its version number (runs made
    before versions existed are numbered in order)."""
    out = []
    for i, run in enumerate(store.runs(notebook_id, cell_id), start=1):
        run = dict(run)
        run.setdefault("version", i)
        out.append(run)
    seen, numbered = set(), []
    for run in out:  # a legacy number may collide with a stamped one
        while run["version"] in seen:
            run["version"] += 1
        seen.add(run["version"])
        numbered.append(run)
    return numbered


def _version_of(known, run_id):
    for run in known:
        if run["run_id"] == run_id:
            return run["version"]
    return None


def _version_dir(notebook_id, cell, version):
    folder = cell.get("folder") or versions.step_folder(store.notebook_dir(notebook_id), cell, 0)
    return versions.version_dir(store.notebook_dir(notebook_id), folder, version)


_producer = lineage.producer
_prepare_run = lineage.prepare_run


def _identity(document, effective, data_id=None) -> str:
    """What makes two runs the same (lineage.identity), with this notebook's
    Prepare run and data facets, on the step's data object. Automatic cell
    types also carry the version of SCIMAP Pro's assignment rules (D17): a
    result kept from older rules is computed again. An older SCIMAP Pro gives
    none, and the identity is the one it always was."""
    from plexora.plugins.scimap.server import phenostep

    facets = _facets_now(document, effective)
    if phenostep.is_graph(effective):
        engine = install.engine_version()
        if engine:
            facets = {**facets, "engine": engine}
        # A rule off on this machine (the direct match on a marker graph too old for it, WP37c): computed again
        # once it is on.
        off = install.engine_rules_off()
        if off:
            facets = {**facets, "engine_off": list(off)}
    return lineage.identity(document, effective, prepared=_prepare_run(document),
                            facets=facets, data_id=data_id)


def _lineage_of(notebook_id, cell_id, effective, calls_made, outcome) -> dict | None:
    """`run["lineage"]` for a run that just finished: what SCIMAP Pro reports
    it read and wrote, with the bridge's content stamps (proposal A2). A
    reused result keeps the tokens it was made with. None when nothing can
    be recorded (the run is then judged by the stored marks alone)."""
    if isinstance(outcome.get("lineage"), dict):
        return outcome["lineage"]
    try:
        document = store.load(notebook_id)
        cell = _find(document, cell_id)
        work = work_for(document, cell)
        file = next((r.get("workspace") for _c, r in calls_made if (r or {}).get("workspace")), None) \
            or _workspace_of(document, data_id_of(document, cell))
        with working.reading(work["path"]) if work.get("path") else contextlib.nullcontext():
            return lineage.record(document, cell, effective, work, calls_made, file=file)
    except Exception:  # noqa: BLE001 -- a run is never failed for its record
        return None


def _workspace_of(document, data_id):
    """The bridge workspace a data object's runs were recorded in."""
    for cell in document.get("cells") or []:
        lin = ((cell.get("run") or {}).get("lineage") or {})
        if lin.get("file") and (lin.get("data") or MAIN) == data_id:
            return lin["file"]
    return None


def _file_workspace(path):
    from plexora.plugins.scimap.server import sharing

    with _reading(path):
        return sharing.workspace_id(path)


def _facets_now(document, effective) -> dict:
    """The data settings a run's answer depends on beyond its call: the
    image matching (which project each image value is). The other facets
    already show in the call (column names, markers). Only a notebook whose
    images the person matched by hand carries it, so the runs of every
    other notebook keep the identity they had."""
    if not ((document.get("image_links") or {}).get("values")
            or (document.get("image_links") or {}).get("primary")):
        return {}
    try:
        from plexora.plugins.scimap.server import images

        return {"images": images.build(document, work_of(document))["fingerprint"]}
    except Exception:  # noqa: BLE001
        return {}


def _inputs_at(document, effective) -> dict:
    prepared = _prepare_run(document)
    out = {"data": {"version": prepared.get("version") or 1, "at": prepared.get("finished_at"),
                    "file": (document.get("working") or {}).get("file")} if prepared else None,
           "columns": {}}
    for name in sorted(set((effective.get("inputs") or {}).values())):
        cell, run = _producer(document, name)
        if cell is not None:
            out["columns"][name] = {"step": tools.TOOLS[cell["tool"]]["name"],
                                    "version": run.get("version"), "at": run.get("finished_at")}
    return out


def _keep_current(notebook_id, cell, path, job=None):
    """Before a new version replaces the current one in the working file, copy
    the current one's result into its folder (once): phase 1 of the two-phase
    commit. Returns the folder, or None when nothing restorable is kept.

    The file must still hold what that run wrote: when a content stamp moved
    (another notebook, the viewer, a tool), the version is recorded as "not
    restorable - changed by ..." and nothing is copied (ARCHITECT-R4-06)."""
    from plexora.plugins.scimap.server import registry

    current = cell.get("run") or {}
    if current.get("status") != "done":
        current = current.get("previous") or {}
    label = (current.get("effective") or {}).get("label")
    if current.get("status") != "done" or not (label or registry.makes(cell["tool"])) \
            or not (current.get("effective") or {}).get("key"):
        return None
    version = current.get("version") or _version_of(_versions(notebook_id, cell["id"]), current["run_id"])
    dest = _version_dir(notebook_id, cell, version)
    if versions.is_saved(dest):
        return dest
    if versions.refused(dest):
        return None
    if job is not None:
        job.say(f"Keeping v{version}")
    if not (dest / versions.PARAMS).is_file():
        versions.write_params(dest, {**current, "version": version})
    moved = commit.changed(path, current)
    if moved:
        first = moved[0]
        why = (f"{first['name']} is no longer in the file" if first["gone"] else
               f"{first['name']} was changed by "
               + lineage.describe_writer(first, store.load(notebook_id)))
        versions.refuse(dest, label, f"Not restorable: {why}.")
        return None
    saved = versions.save(path, versions.specs_of(current), label, dest)
    return None if saved.get("refused") else dest


def _regions_left(cell, was, now, path) -> None:
    """A kept version went back: of the ROIs step, a column of the data only the other version labeled goes back too;
    of a Python step, what only the other version made goes."""
    from plexora.plugins.scimap.server import registry

    if registry.makes(cell.get("tool")):
        registry.added(cell["tool"]).left(path, was, now)
    if cell.get("tool") == "regions":
        from plexora.plugins.scimap.server import regionstep

        regionstep.left_behind(path, was, now)


def _reuse(notebook_id, cell, record, job):
    """The outcome of a kept version with this run's identity, put back into
    the working file -- or None when there is none and the step must run."""
    if not lineage.same_identity(_versions(notebook_id, cell["id"]), record):
        return None
    current = cell.get("run") or {}
    document = store.load(notebook_id)
    work = work_for(document, cell)
    if work.get("path"):
        # Writes that bypassed the bridge (a script, the viewer) count before
        # anything is judged the same (QA-R5-01).
        with _reading(work["path"]):
            commit.observe(work["path"])
    # Run on a step that is Out of date always computes (QA-R5-01,
    # ARCHITECTURE-R5-01): the state the page shows and the reuse key agree.
    if _shown_state(_find(document, cell["id"]) or cell, document, work)[0] in ("outdated", "needs_fixing"):
        return None
    # The same call is the same answer only on the same inputs: every read
    # token's content stamp (or producer) still what the kept run read.
    known = lineage.same_identity(_versions(notebook_id, cell["id"]), record, document)
    if not known:
        return None
    match = next((r for r in known if r["run_id"] == current.get("run_id")), None)
    # "The working file already holds it" only when its content stamps say so
    # (ARCHITECTURE-03): a result another writer changed is put back or computed.
    if lineage.holds(cell, match) and not commit.changed(work["path"], match):
        source = match
    else:
        source = None
        for run in reversed(known):
            dest = _version_dir(notebook_id, cell, run["version"])
            if versions.is_saved(dest):
                source = run
                break
        if source is None:
            return None
        job.say(f"Reusing v{source['version']}")
        with working.writing(work["path"]):
            _keep_current(notebook_id, cell, work["path"], job)
            dest = _version_dir(notebook_id, cell, source["version"])
            try:
                # Committed under this run, the one the step now holds: the
                # file names the notebook that put it back (QA-R5-04).
                with commit.committed(work["path"], versions.sections_of(dest), run_id=record["run_id"],
                                      what="reuse"):
                    versions.restore(work["path"], dest)
                _regions_left(cell, lineage.shown_run(cell), source, work["path"])
            except versions.Mismatch:
                return None
    return {"outputs": source.get("outputs"), "warnings": source.get("warnings") or [],
            "mode": source.get("mode"), "experimental_unit": source.get("experimental_unit"),
            "cache": {"kind": "reused", "from": source["version"]},
            "result_of": source.get("result_of") or source["run_id"],
            # The reads and writes of the result put back (its tokens).
            **({"lineage": source["lineage"]} if isinstance(source.get("lineage"), dict) else {})}


def _describe_change(run, parent, work) -> str:
    """What a version changed from the one it came from, in the form's words."""
    tool_id = run.get("tool")
    mine = tools.chips(tool_id, run.get("effective") or {}, work) if run.get("effective") else []
    if parent is None or not parent.get("effective"):
        return " · ".join(mine[:4])
    if (run["effective"].get("code") or "") != (parent["effective"].get("code") or ""):
        return "Code changed"
    their_list = tools.chips(tool_id, parent.get("effective") or {}, work)
    theirs = set(their_list)
    changed = [c for c in mine if c not in theirs and not c.startswith("Seed")] or \
        [c for c in mine if c not in theirs]
    gone = [c.split(" = ")[0] + " back to default" for c in their_list if " = " in c and c not in mine]
    return " · ".join((changed + gone)[:3]) or "Same settings"


def _call_text(effective) -> str:
    """The run's calls, one per line: the ones before the step's own (PCA's
    scale and pca before neighbors), the step's, and the ones after, as the
    exported script makes them (POWER-USER-10)."""
    key = effective.get("key")
    if not key:
        return ""
    if effective.get("code"):
        return effective["code"]  # the step's own script (Python), not a call
    def short(v):
        if isinstance(v, dict) and "__frame__" in v:
            return "<table>"
        if isinstance(v, list) and len(v) > 4:
            return f"[{len(v)} markers]" if all(isinstance(x, str) for x in v) else f"[{len(v)} items]"
        return repr(v)

    def line(call_key, kwargs):
        args = ", ".join(f"{k}={short(v)}" for k, v in (kwargs or {}).items() if k != "peer")
        return f"sm.{call_key}(adata, {args})"

    calls = [*(effective.get("before") or []), {"key": key, "kwargs": effective.get("kwargs")},
             *(effective.get("after") or [])]
    return "\n".join(line(c["key"], c.get("kwargs")) for c in calls if c.get("key"))


def history(notebook_id, cell_id) -> dict:
    """The History panel: every version of one step, newest first in the tree
    the page draws (children under their parent)."""
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    work = work_for(document, cell_id)
    known = _versions(notebook_id, cell_id)
    by_version = {r["version"]: r for r in known}
    current = (cell.get("run") or {}).get("run_id")
    base = store.notebook_dir(notebook_id)
    rows = []
    for run in known:
        parent = by_version.get(run.get("parent"))
        dest = _version_dir(notebook_id, cell, run["version"])
        status = run.get("status")
        cache = run.get("cache") or {}
        if status == "done" and cache.get("kind") == "reused":
            how = f"From “{cache['notebook']}” (same inputs)" if cache.get("notebook") \
                else f"Reused v{cache.get('from')} (same inputs)"
        elif status == "done":
            how = f"Computed in {_seconds(run.get('seconds'))}"
        elif status == "cancelled":
            how = f"Stopped after {_seconds((run.get('finished_at') or 0) - (run.get('started_at') or 0))}"
        elif status == "failed":
            how = (run.get("error") or {}).get("message") or "Failed"
        else:
            how = "Running"
        is_current = run["run_id"] == current
        held = is_current or versions.is_saved(dest)
        refused = None if is_current else versions.refused(dest)
        restorable = status == "done" and cell["tool"] != "prepare" and bool(
            (run.get("effective") or {}).get("key")) and (is_current or versions.is_saved(dest)) \
            or status == "done" and _files_kept(cell, dest)
        rows.append({
            "version": run["version"], "parent": run.get("parent"), "run_id": run["run_id"],
            "status": status, "current": is_current, "how": how,
            "change": _describe_change(run, parent, work) if run.get("effective") else "",
            "extra": [f"{k} = {v!r}" for k, v in ((run.get("effective") or {}).get("extra") or {}).items()],
            "started_at": run.get("started_at"), "finished_at": run.get("finished_at"),
            "seconds": run.get("seconds"), "call": _call_text(run.get("effective") or {}),
            "inputs": run.get("inputs_at"), "params": run.get("params") or {},
            "kept": _relative(dest, document) if held and not is_current else None,
            "bytes": versions.size(dest) if versions.is_saved(dest) else None,
            "in_file": is_current, "restorable": restorable, "not_restorable": refused,
            "result": _result_line(notebook_id, run),
            "software": (run.get("software") or {}).get("scimappro"),
            "error": run.get("error"),
            # Who asked for this version: "viewer" (the person), "assistant", "agent" (another program).
            "by": run.get("initiated_by"),
        })
    return {"cell_id": cell_id, "tool": cell["tool"], "versions": rows,
            "current": next((r["version"] for r in rows if r["current"]), None),
            "folder": _relative(base / (cell.get("folder") or ""), document) if cell.get("folder") else None}


def _seconds(value):
    try:
        value = float(value or 0)
    except (TypeError, ValueError):
        return "?"
    return f"{value:.0f} s" if value >= 1 else f"{value:.1f} s"


def _relative(path, document):
    """A version folder as the user knows it: under the results folder."""
    from pathlib import Path

    folder = document.get("results_dir") or ""
    try:
        rel = Path(path).resolve().relative_to(Path(folder).resolve().parent)
        return str(rel) + "/"
    except (ValueError, OSError):
        return str(path)


def _result_line(notebook_id, run) -> str | None:
    cached = store.get_result(notebook_id, run["run_id"]) or {}
    groups = cached.get("groups") or cached.get("clusters")
    if isinstance(groups, list) and groups:
        sizes = sorted((g.get("pct") or 0 for g in groups if isinstance(g, dict)), reverse=True)
        if sizes:
            return f"{len(groups)} groups · largest {sizes[0]:.1f}%, smallest {sizes[-1]:.1f}%"
        return f"{len(groups)} groups"
    from plexora.plugins.scimap.server import headlines

    return headlines.text(cached.get("headline"))


def make_current(notebook_id, cell_id, version, timeout=600, confirm=False) -> dict:
    """Put a kept version's result back into the working file and make it the
    step's current version. Nothing is recomputed; the steps that read the
    step's column say Outdated, with their results kept.

    On a shared file, when another notebook wrote the step's column since,
    it asks first (`confirm`, ADVQA-R4-05)."""
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    if _busy(notebook_id, cell):
        raise RunError("invalid_input", "Wait for the step to finish first.")
    if not confirm:
        other = _written_elsewhere(document, cell)
        if other:
            raise RunError("invalid_input",
                           f"\u201c{other}\u201d changed this step's result after it ran. Making a kept version "
                           "current puts it back over theirs.",
                           {"reason": "shared", "notebooks": [other]})
    known = {r["version"]: r for r in _versions(notebook_id, cell_id)}
    run = known.get(int(version))
    if run is None or run.get("status") != "done":
        raise RunError("invalid_input", "Only a finished version can be made current.")
    if run["run_id"] == (cell.get("run") or {}).get("run_id"):
        return view(notebook_id)
    name = tools.TOOLS[cell["tool"]]["name"]

    def change(doc):
        c = _find(doc, cell_id)
        previous = c.get("run") or {}
        c["run"] = run
        c["params"] = dict(run.get("params") or c.get("params") or {})
        lineage.after_make_current(doc, c, run, previous, name)

    if _files_kept(cell, _version_dir(notebook_id, cell, run["version"])):
        # A Custom plot's picture is with its version: nothing in the working file changes.
        store.mutate(notebook_id, change)
        return view(notebook_id)
    if cell["tool"] == "prepare" or not (run.get("effective") or {}).get("key"):
        # Nothing in the file to put back: the version's settings become the
        # step's, to run again.
        raise RunError("invalid_input", "This version's result is not kept. Branch from it and run it.")
    dest = _version_dir(notebook_id, cell, run["version"])
    if not versions.is_saved(dest):
        why = versions.refused(dest)
        raise RunError("invalid_input", f"{why} Branch from it and run it." if why
                       else "This version's result is not kept. Branch from it and run it.")

    def work_fn(job):
        doc = store.load(notebook_id)
        c = _find(doc, cell_id)
        work = work_for(doc, cell_id)
        with working.writing(work["path"]):
            # The current result is kept first, checked against its stamps;
            # the version goes back through the bridge, so its stamps are
            # the ones the version's run wrote.
            _keep_current(notebook_id, c, work["path"], job)
            job.say(f"Putting back v{run['version']}")
            try:
                with commit.committed(work["path"], versions.sections_of(dest), run_id=run["run_id"],
                                      what="make_current"):
                    versions.restore(work["path"], dest)
                _regions_left(c, lineage.shown_run(c), run, work["path"])
            except versions.Mismatch as exc:
                raise RunError("invalid_input", str(exc)) from exc
            # The job records what it wrote itself: a request that stops
            # waiting never leaves the file changed and the notebook not
            # (ARCHITECTURE-R2-03).
            store.mutate(notebook_id, change)
        _notify(notebook_id, (run.get("effective") or {}).get("label"))
        return True

    job = runner.submit(runner.Job("restore", work_fn, notebook_id=notebook_id, cell_id=cell_id,
                                   label=f"Making v{run['version']} current"))
    _await_write(job, timeout)
    return view(notebook_id)


def _await_write(job, timeout):
    """Wait for a write job that records its own result. Still queued or
    running when the wait ends: the page follows it (it is in `running`);
    failed: say why."""
    state = runner.wait(job.id, timeout) or {}
    if state.get("status") in ("done", "queued", "running"):
        return state
    error = state.get("error") or {}
    raise RunError(error.get("code") or "internal_error", error.get("message") or "That did not finish.")


def _written_elsewhere(document, cell) -> str | None:
    """The other notebook on this file that rewrote the step's current
    result since it ran, or None."""
    from plexora.plugins.scimap.server import sharing

    shown = _shown_run(cell)
    path = work_for(document, cell).get("path")
    if not shown or not path:
        return None
    for moved in commit.changed(path, shown):
        other = sharing.writer_notebook(moved, document, path)
        if other:
            return other
    return None


def compare(notebook_id, cell_id, a, b) -> dict:
    """Two versions side by side: their settings, their results and, for two
    partitions of the same cells, how closely they agree (adjusted Rand
    index, 1 being the same partition)."""
    document = store.load(notebook_id)
    cell = _find(document, cell_id)
    work = work_for(document, cell_id)
    known = {r["version"]: r for r in _versions(notebook_id, cell_id)}
    left, right = known.get(int(a)), known.get(int(b))
    if left is None or right is None:
        raise RunError("invalid_input", "Choose two versions of this step.")
    current = (cell.get("run") or {}).get("run_id")
    rows = []
    lk = (left.get("effective") or {}).get("kwargs") or {}
    rk = (right.get("effective") or {}).get("kwargs") or {}
    if "params" in left and "params" in right:
        rows = _setting_rows(cell["tool"], left, right, work)
    else:
        lchips = tools.chips(cell["tool"], left.get("effective") or {}, work) if left.get("effective") else []
        rchips = tools.chips(cell["tool"], right.get("effective") or {}, work) if right.get("effective") else []
        for i in range(max(len(lchips), len(rchips))):
            x = lchips[i] if i < len(lchips) else "—"
            y = rchips[i] if i < len(rchips) else "—"
            rows.append({"label": "Setting", "left": x, "right": y, "differs": x != y})
    names = sorted(set(lk) | set(rk), key=lambda n: (n not in lk, n))
    calls = [{"name": n, "left": repr(lk[n]) if n in lk else "default",
              "right": repr(rk[n]) if n in rk else "default"} for n in names if lk.get(n) != rk.get(n)]
    agreement = None
    label_l = (left.get("effective") or {}).get("label")
    label_r = (right.get("effective") or {}).get("label")
    if work.get("exists") and label_l and label_r and cell["tool"] in tools.LABEL_TOOLS:
        try:
            with _reading(work["path"]):
                x = versions.labels(work["path"], None if left["run_id"] == current
                                    else _version_dir(notebook_id, cell, left["version"]), label_l)
                y = versions.labels(work["path"], None if right["run_id"] == current
                                    else _version_dir(notebook_id, cell, right["version"]), label_r)
            if x is not None and y is not None and len(x) == len(y):
                from sklearn.metrics import adjusted_rand_score

                agreement = {"ari": round(float(adjusted_rand_score(x, y)), 3), "cells": int(len(x))}
        except RunError:
            raise
        except Exception:  # noqa: BLE001 -- no agreement line rather than a failure
            agreement = None
    # Which steps would say Outdated if the non-current one were made current.
    other = left if right["run_id"] == current else right
    label = (other.get("effective") or {}).get("label")
    readers = []
    for c in document["cells"]:
        eff = (c.get("run") or {}).get("effective") or {}
        reads = set((eff.get("inputs") or {}).values()) | {(eff.get("display") or {}).get("color")}
        if c["id"] != cell_id and label and label in reads:
            readers.append(tools.TOOLS[c["tool"]]["name"])
    return {"left": {"version": left["version"], "current": left["run_id"] == current,
                     "result": _result_line(notebook_id, left)},
            "right": {"version": right["version"], "current": right["run_id"] == current,
                      "result": _result_line(notebook_id, right)},
            "settings": rows, "calls": calls, "agreement": agreement,
            "label": label, "outdated": readers}


def _setting_rows(tool_id, left, right, work) -> list:
    """The compare table's settings: one row per field that differs, in the
    form's words, then one row for those that do not."""
    tool = tools.TOOLS.get(tool_id) or {}
    every = list(work.get("markers") or [])

    def shown(field, value):
        if field["kind"] == "markers":
            if not value:
                auto = [m for m in every if not tools.NUCLEAR.search(m)]
                left_out = [m for m in every if m not in auto]
                return f"{len(auto)}" + (f" ({', '.join(left_out[:2])} out)" if left_out else "")
            out = [m for m in every if m not in value]
            return f"{len(value)}" + (f" ({', '.join(out[:2])} out)" if out else "")
        if field["kind"] in ("mapping", "groups"):
            return f"{len(value or {})} set"
        if field["kind"] == "categories":
            return ", ".join(str(v) for v in value or ()) or "None chosen"
        if field["kind"] == "channels":
            return ", ".join(str(v) for v in value or ()) or "Automatic"
        if field["kind"] == "columns":
            return ", ".join(str(v) for v in value or ()) or "None"
        if field["kind"] == "segmented":
            return dict(field.get("choices") or []).get(value, value)
        if value is None:
            return "Automatic"
        return f"{value:g}" if isinstance(value, float) else str(value)

    rows, same = [], []
    lp, rp = left.get("params") or {}, right.get("params") or {}
    def applies(field, params):
        def holds(k, wanted):
            value = params.get(k, next((f.get("default") for f in tool.get("fields") or [] if f["name"] == k), None))
            return value in wanted if isinstance(wanted, (list, tuple)) else value == wanted
        return all(holds(k, v) for k, v in (field.get("show_if") or {}).items())

    for field in tool.get("fields") or []:
        if field.get("display") or field["kind"] == "label":
            continue
        if not applies(field, lp) and not applies(field, rp):
            continue
        lv = lp.get(field["name"], field.get("default"))
        rv = rp.get(field["name"], field.get("default"))
        a, b = shown(field, lv), shown(field, rv)
        if a != b:
            rows.append({"label": field["label"], "left": a, "right": b, "differs": True})
        elif field["kind"] != "markers" or a:
            same.append((field["label"], a))
    le = (left.get("effective") or {}).get("extra") or {}
    re_ = (right.get("effective") or {}).get("extra") or {}
    for name in sorted(set(le) | set(re_), key=lambda k: (k not in le, k)):
        a = repr(le[name]) if name in le else "default"
        b = repr(re_[name]) if name in re_ else "default"
        if a != b:
            rows.append({"label": name, "left": a, "right": b, "differs": True, "code": True})
    if same:
        labels = [l for l, _ in same[:4]]
        text = ", ".join(labels).lower()
        rows.append({"label": text[:1].upper() + text[1:], "left": " · ".join(v for _, v in same[:4]),
                     "right": " · ".join(v for _, v in same[:4]), "differs": False})
    return rows


def _sample_metadata(document) -> dict | None:
    from plexora.plugins.scimap.server import samples

    return samples.get(document["context"]) or None


# -- the data: how it is read, and its sample metadata --------------------


def reading(notebook_id, memory_choice=None) -> dict:
    """Ask SCIMAP Pro again how it reads the working file (after the Memory
    setting changed). Nothing reruns."""
    from plexora.plugins.scimap.server import memory as _memory

    if memory_choice is not None:
        apply_ops(notebook_id, [{"op": "set_memory", "memory": memory_choice}])
    document = store.load(notebook_id)
    work = work_of(document)
    if not work.get("exists"):
        return {"reading": None, "memory": document.get("memory") or "auto"}

    def ask(job):
        return _memory.report(work["path"], document.get("memory") or "auto")

    report = _on_runner("reading", ask, notebook_id, None, 120)

    def keep(doc):
        if doc.get("working"):
            doc["working"]["reading"] = report
        for cell in doc["cells"]:
            if cell["tool"] == "prepare" and (cell.get("run") or {}).get("working"):
                cell["run"]["working"]["reading"] = report
    store.mutate(notebook_id, keep)
    for cell in document["cells"]:
        if cell["tool"] == "prepare" and cell.get("run"):
            store.drop_result_cache(notebook_id, cell["run"]["run_id"])
    return {"reading": report, "memory": document.get("memory") or "auto"}


def save_samples(notebook_id, table) -> dict:
    """Save the sample metadata to Plexora's records and, when the data is
    prepared, write it into the working file at once."""
    from plexora.plugins.scimap.server import samples

    document = store.load(notebook_id)
    before = samples.get(document["context"])
    saved = samples.put(document["context"], table)
    work = work_of(document)
    changed = _changed_columns(before, saved)
    # Sample details belong to the data, not to one notebook (proposal A4):
    # every notebook on it gets them, and every data object of each, the
    # subsets and Measured cells too (ARCHITECTURE-09); each file is written
    # once, and only the steps reading a column whose values changed go out
    # of date.
    context = document["context"]
    docs = [document]
    for other in for_context(context["kind"], context["id"]):
        if other["id"] != notebook_id:
            try:
                docs.append(store.load(other["id"]))
            except Exception:  # noqa: BLE001
                continue
    targets, seen = [], set()
    for doc in docs:
        for obj in data_list(doc):
            each = work_of(doc, obj["id"])
            if not each.get("exists"):
                continue
            real = os.path.realpath(each["path"])
            if real in seen:
                continue
            seen.add(real)
            targets.append((doc["id"], obj["id"], each["path"], each.get("image_column") or "imageid"))
    run_id = pseudo.new_run_id()
    started = time.time()
    written: dict = {}
    # The call `samples.write_into` makes, as the export replays it (A9a).
    effective = {"key": "tl.addMetadata", "label": None, "inputs": {},
                 "kwargs": samples.call_kwargs(saved, work.get("image_column") or "imageid")}

    def bookkeeping():
        # A Sample details run in each notebook, and its marks (A6).
        for doc in docs:
            mine = doc["id"] == notebook_id
            why = ("The sample metadata changed." if mine else
                   f"Sample details changed in \u201c{document.get('title') or 'another notebook'}\u201d.")
            if changed:
                store.mutate(doc["id"], lambda d, why=why: lineage.mark_readers(d, changed, why, input=None))
            pseudo.record(doc["id"], "sample_details", None, run_id=run_id if mine else pseudo.new_run_id(),
                          params={"columns": list(saved["columns"]), "changed": sorted(changed),
                                  **({} if mine else {"from": document.get("title")})},
                          effective=effective, started=started,
                          extra={"written": written.get(doc["id"], [])})

    if not targets:
        bookkeeping()
        written_here = None
    else:
        def write(job):
            for doc_id, data_id, path, image_column in targets:
                job.say(f"Writing the sample details into {os.path.basename(path)}")
                with working.writing(path):
                    # Through adapter.execute: committed on the bridge, named
                    # by this run.
                    cols = samples.write_into(path, saved, image_column, previous=before.get("columns") or [],
                                              run_id=run_id)
                written.setdefault(doc_id, []).append({"data_id": data_id, "file": os.path.basename(path),
                                                       "columns": cols})
            bookkeeping()  # in the job (ARCHITECTURE-R2-03)
            return written

        job = runner.submit(runner.Job("samples", write, notebook_id=notebook_id,
                                       label="Writing the sample details"))
        state = _await_write(job, 300)
        mine = written.get(notebook_id) or [] if state.get("status") == "done" else []
        main = next((w for w in mine if w["data_id"] == MAIN), None)
        written_here = main["columns"] if main else (mine[0]["columns"] if mine else None)
    images = work.get("images") if work.get("exists") else _images_before(document)
    return {"samples": saved, "written": written_here, "match": samples.matched(saved, images)}


def _changed_columns(before, after) -> set:
    """The sample columns whose value changed for some image (added and
    removed columns included): only their readers go out of date."""
    rows_a, rows_b = (before or {}).get("rows") or {}, (after or {}).get("rows") or {}
    columns = set((before or {}).get("columns") or []) | set((after or {}).get("columns") or [])
    images = set(rows_a) | set(rows_b)
    return {c for c in columns
            if c not in set((before or {}).get("columns") or []) or c not in set((after or {}).get("columns") or [])
            or any(((rows_a.get(i) or {}).get(c) or None) != ((rows_b.get(i) or {}).get(c) or None) for i in images)}


def _images_before(document) -> list:
    """The images a not-yet-prepared notebook will have, as Prepare names them: one per project, after its
    file when it is one image (working.image_names), else the project's name."""
    from plexora.plugins.scimap.server import samples

    projects = list(document["context"].get("projects") or [])
    aliases = samples.image_aliases(projects)
    return [aliases.get(p, p) for p in projects]


# -- the embedding: every cell, its identity in the viewer, labels ----------


def _embedding_work(notebook_id, cell_id=None, data_id=None):
    """The notebook and the data object to read: the step's own (`cell_id`,
    BEGINNER-R5-01: a step run on a subset draws from the subset's file), else
    the data object `data_id` names (View data shows one subset; "main" or
    None is All cells), else the notebook's All cells."""
    document = store.load(notebook_id)
    if cell_id:
        _find(document, cell_id)
        work = work_for(document, cell_id)
    elif data_id and data_id != MAIN:
        if data_object(document, data_id) is None:
            raise RunError("invalid_input", "This notebook has no such data.")
        work = work_of(document, data_id)
        if not work.get("exists"):
            raise RunError("invalid_input", "This data's file is missing.")
    else:
        work = work_of(document)
    if not work.get("exists"):
        raise RunError("invalid_input", "Prepare the data first.")
    return document, work


def embedding_info(notebook_id, cell_id=None, data_id=None) -> dict:
    """What the embedding view offers: the embeddings, the colour-by columns,
    the projects (in the order identity codes index), and which columns were
    made by labelling (only those can be labelled into). `cell_id`: those of
    the data the step ran on; `data_id`: those of that data object."""
    from plexora.plugins.scimap.server import embedding, views

    document, work = _embedding_work(notebook_id, cell_id, data_id=data_id)
    with _reading(work["path"]):
        out = embedding.catalogue(work)
    context = document["context"]
    labelled = [c for c in document.get("label_columns") or []
                if any(col["name"] == c for col in work.get("columns") or [])]
    # The cell types this data has: a map to draw on opens in them (scimapRegionSheet.js).
    types = _types_column(document, work)
    return {**out, "notebook_id": notebook_id, "title": document.get("title"),
            "types": types if types in ((out.get("columns") or {}).get("labels") or ()) else None,
            "projects": list(context.get("projects") or []),
            "context": {"kind": context["kind"], "id": context["id"], "name": context["name"]},
            "label_columns": labelled, "file": os.path.basename(work["path"]),
            # The layer a gene picked on the map is read from (null: X).
            "gene_layer": views.gene_layer_of(work),
            "data_id": work.get("data_id") or MAIN,
            # The roles a hover card reads one row by (the image, the cell id).
            "image_column": work.get("image_column"), "cell_column": work.get("cell_column"),
            # Per image, whether a picture can be shown under its cells, and why not (every map's Image choice).
            "pictures": _pictures(document, work),
            "stamp": work.get("mtime")}


def _pictures(document, work) -> dict:
    from plexora.plugins.scimap.server import tissue

    try:
        return tissue.pictures(document, work)
    except Exception:  # noqa: BLE001 -- unknown: each map asks the frame, which says
        import logging

        logging.getLogger(__name__).exception("tissue pictures")
        return {}


def embedding_coords(notebook_id, key, dims=(0, 1), image=None, cell_id=None, data_id=None) -> bytes:
    """Two coordinates per cell, every cell: an embedding's (`obsm[key]`,
    two of its dimensions) or, for `key="spatial"`, the cells' positions in
    the tissue, those of other images left out when `image` is named (C5)."""
    from plexora.plugins.scimap.server import embedding

    _, work = _embedding_work(notebook_id, cell_id, data_id=data_id)
    meta = {"key": key}
    try:
        with _reading(work["path"]):
            if key == embedding.SPATIAL:
                if not embedding.has_positions(work):
                    raise KeyError(key)
                xy, extent = embedding.positions(work, image)
                meta.update(image=image, y_down=True, equal=True, **embedding.scale_of(work))
            else:
                xy, extent = embedding.coords(work["path"], key, dims)
                meta["dims"] = [int(dims[0]), int(dims[1])]
                meta["frame"] = embedding.frame(xy, extent)
    except KeyError as exc:
        if key == embedding.SPATIAL and image:
            raise RunError("invalid_input", f"The working file has no image {image}.") from exc
        raise RunError("invalid_input", f"The working file has no embedding {key}.") from exc
    return embedding.pack({**meta, "n": int(xy.size // 2), "extent": extent, "stamp": work.get("mtime")},
                          [("xy", xy)])


def embedding_identity(notebook_id, cell_id=None, data_id=None) -> bytes:
    from plexora.plugins.scimap.server import embedding

    document, work = _embedding_work(notebook_id, cell_id, data_id=data_id)
    projects = list(document["context"].get("projects") or [])
    cache = store.notebook_dir(notebook_id) / "cache"
    if work.get("data_id") and work["data_id"] != MAIN:
        # A subset's rows are not All cells' rows: its own cache file, so the
        # two never overwrite each other's on every read.
        cache = cache / ("data-" + re.sub(r"[^A-Za-z0-9_.-]", "_", str(work["data_id"])))
    with _reading(work["path"]):
        names, codes, labels = embedding.identity(work, projects, cache)
        images, image_codes = embedding.image_codes(work)
    matched = int((labels > 0).sum())
    # `images`/`image_codes`: each row's own image value, which a piece of a split image (`_s1`) is not a
    # project's name: the Gate step counts by it (2026-12-11).
    return embedding.pack({"projects": names, "n": int(labels.size), "matched": matched,
                           "stamp": work.get("mtime"), "images": images},
                          [("codes", codes), ("labels", labels), ("image_codes", image_codes)])


def embedding_color(notebook_id, column, layer=None, cell_id=None, data_id=None) -> bytes:
    from plexora.plugins.scimap.server import embedding

    _, work = _embedding_work(notebook_id, cell_id, data_id=data_id)
    try:
        with _reading(work["path"]):
            meta, values = embedding.color(work, column, layer)
    except KeyError as exc:
        raise RunError("invalid_input", f"The working file has no column {column}.") from exc
    except ValueError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    return embedding.pack(meta, [("values", values)])


def gate_values(notebook_id, marker, layer=None, cell_id=None) -> bytes:
    """One marker's value per cell in `layer`, for the Gate cells step's live
    plots and counts (the cells' images come from `embedding_identity`), on the
    data the step `cell_id` works on."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding

    _, work = _embedding_work(notebook_id, cell_id)
    try:
        with _reading(work["path"]):
            values = embedding.marker_values(work, marker, layer)
    except KeyError as exc:
        raise RunError("invalid_input", f"The working file has no {exc.args[0]} to gate on.") from exc
    finite = values[np.isfinite(values)]
    meta = {"marker": marker, "layer": layer or "X",
            "range": [float(finite.min()), float(finite.max())] if finite.size else [0.0, 1.0]}
    return embedding.pack(meta, [("values", values)])


def label_cells(notebook_id, column, label, bitmask: bytes, *, overwrite=False, new=False, cell_id=None) -> dict:
    """Label the chosen cells (a bitmask over the rows of the data `cell_id`
    ran on, else the working file's) in `column`, in place, then tell
    everyone that reads it."""
    from plexora.plugins.scimap.server import embedding

    document, work = _embedding_work(notebook_id, cell_id)
    labelled = list(document.get("label_columns") or [])
    try:
        column = embedding.check_column(column, work, labelled)
        if new and any(c["name"] == column for c in work.get("columns") or []):
            raise embedding.LabelError(f"There is already a column {column}.")
        chosen = embedding.rows_from_bitmask(bitmask, int(work.get("n_cells") or 0))
        if not chosen.any():
            raise embedding.LabelError("Select some cells first.")
    except embedding.LabelError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    # A Label cells run (A6): its own run id names it in the bridge, so
    # "changed by Label cells v2" and history and export all see it.
    run_id = pseudo.new_run_id()

    def write(job):
        started = time.time()
        job.say(f"Labelling {int(chosen.sum()):,} cells in {column}")
        try:
            out = embedding.write_label(work["path"], column, label, chosen, overwrite=overwrite,
                                        undo_path=store.notebook_dir(notebook_id) / "label_undo.npz",
                                        run_id=run_id)
        except embedding.LabelError as exc:
            raise RunError("invalid_input", str(exc)) from exc
        # The column's content stamp after this label: Undo puts the column back
        # only while it still holds this (ADVQA-R4-05).
        section = f"obs:{column}"
        after = commit._stamps(work["path"], [section]).get(section)  # noqa: SLF001
        _record_label(notebook_id, work, column, run_id, started, after,
                      params={"column": column, "label": out["label"], "overwrite": bool(overwrite),
                              "cells": int(chosen.sum()), "labelled": out["labelled"]},
                      chosen=chosen)

        def change(doc):
            cols = list(doc.get("label_columns") or [])
            if column not in cols:
                cols.append(column)
            doc["label_columns"] = cols
            doc["label_undo"] = {"column": column, "label": out["label"], "labelled": out["labelled"],
                                 "at": time.time(), "stamp": after, "run_id": run_id, "cell_id": cell_id}
            _mark_dependents(doc, column, f"Labels in {column} changed.")
        store.mutate(notebook_id, change)
        _labels_changed(document, work, column)
        return {**out, "file": os.path.basename(work["path"]), "run_id": run_id}

    return _label_job(notebook_id, work, write, f"Labelling cells in {column}")


#: How long a label request waits for its job on the runner.
LABEL_WAIT = 300.0


def _label_job(notebook_id, work, write, title):
    """A label write runs on the one runner, like every other write (WP09
    left): SCIMAP Pro is called on the runner thread, never beside a step.
    While a step writes the working file the label is refused at once, as
    before; otherwise it goes next in line and the request waits for it."""
    if working.being_written(work["path"]):
        raise RunError("invalid_input", "A step is writing the working file; label when it finishes.")
    job = runner.submit(runner.Job("label", write, notebook_id=notebook_id, label=title), front=True)
    state = runner.wait(job.id, LABEL_WAIT) or {}
    if state.get("status") == "done":
        return job.result
    if state.get("status") in ("queued", "running"):
        raise RunError("busy", "The label is still waiting for the step ahead of it; it is written when that ends.")
    error = state.get("error") or {}
    raise RunError(error.get("code") or "internal_error", error.get("message") or "The label was not written.")


def _record_label(notebook_id, work, column, run_id, started, stamp, *, params, chosen=None, undoes=None):
    """One Label cells run: the call SCIMAP Pro made, the chosen cells (kept
    as `cells.npz`: row positions and the file's cell count), the stamp it
    wrote, and `drawn_by_hand` (BEGINNER-R4-12)."""
    import numpy as np

    files = {}
    if chosen is not None:
        rows = np.flatnonzero(chosen).astype("int64")
        files["cells.npz"] = lambda dest: np.savez_compressed(dest, rows=rows, n=np.int64(chosen.size))
    effective = {"key": "tl.labelCells", "label": column, "inputs": {},
                 "kwargs": {"cells": "cells.npz" if chosen is not None else None,
                            "value": params.get("label"), "label": column,
                            "overwrite": bool(params.get("overwrite"))},
                 "drawn_by_hand": True}
    if undoes:
        effective = {"key": None, "label": column, "inputs": {}, "kwargs": {}, "undoes": undoes,
                     "drawn_by_hand": True}
    lineage_record = {"recorded": True, "file": work.get("path"),
                      "writes": [{"slot": "obs", "name": column, "stamp": stamp}] if stamp else []}
    return pseudo.record(notebook_id, "label_cells", column, run_id=run_id, params=params,
                         effective=effective, started=started, files=files,
                         extra={"drawn_by_hand": True, "lineage": lineage_record,
                                **({"undoes": undoes} if undoes else {})})


def undo_label(notebook_id) -> dict:
    from plexora.plugins.scimap.server import embedding

    # The last label is undone in the data it was written to (a step's subset).
    document = store.load(notebook_id)
    on = (document.get("label_undo") or {}).get("cell_id")
    if on and not any(c["id"] == on for c in document.get("cells") or []):
        on = None
    document, work = _embedding_work(notebook_id, on)
    last = document.get("label_undo") or {}
    if last.get("stamp") and last.get("column"):
        section = f"obs:{last['column']}"
        if commit._stamps(work["path"], [section]).get(section) != last["stamp"]:  # noqa: SLF001
            # Someone labelled since (another notebook on this file, the
            # viewer, a tool): Undo would wipe their labels too.
            commit.observe(work["path"])
            ws = commit.workspace(work["path"], create=False)
            record = ((ws.read().get("sections") or {}).get(section) if ws is not None else None) or {}
            from plexora.plugins.scimap.server import sharing

            other = sharing.writer_notebook(record, document, work["path"])
            who = f" in \u201c{other}\u201d" if other else ""
            raise RunError("invalid_input",
                           f"{last['column']} was changed{who} after your label. Undo would put back the "
                           "column as it was before and lose that change.",
                           {"reason": "changed_since", "by": other})
    run_id = pseudo.new_run_id()

    def write(job):
        started = time.time()
        job.say("Undoing the last label")
        try:
            out = embedding.undo_label(work["path"], store.notebook_dir(notebook_id) / "label_undo.npz",
                                       run_id=run_id)
        except embedding.LabelError as exc:
            raise RunError("invalid_input", str(exc)) from exc
        column = out["column"]
        # The undo is a run too: a new version that puts the column back (A6).
        section = f"obs:{column}"
        _record_label(notebook_id, work, column, run_id, started,
                      commit._stamps(work["path"], [section]).get(section),  # noqa: SLF001
                      params={"column": column, "undo": True}, undoes=last.get("run_id"))

        def change(doc):
            if out["removed"]:
                doc["label_columns"] = [c for c in doc.get("label_columns") or [] if c != column]
            doc["label_undo"] = None
            _mark_dependents(doc, column, f"Labels in {column} changed.")
        store.mutate(notebook_id, change)
        _labels_changed(document, work, column)
        return out

    return _label_job(notebook_id, work, write, "Undoing the last label")


def _labels_changed(document, work, column):
    """A label column changed: viewers re-read it (an AnnData project whose
    table is the working file shows it in Cell Explorer at once), and an
    overlay of it redraws."""
    try:
        from plexora import api

        for project in document["context"].get("projects") or []:
            api.notify_viewers(project, "core", "dataset.changed", {"sections": [f"obs:{column}"]})
    except Exception:  # noqa: BLE001
        pass
    record = overlay.get()
    if record and record.get("notebook_id") == document["id"] and record.get("column") == column:
        _notify(document["id"], column)


def embedding_for_project(project) -> list:
    """Notebooks whose working file holds `project` and an embedding, newest
    first: what Cell Explorer's "Embedding" opens."""
    out = []
    for item in store.list_all():
        projects = (item.get("context") or {}).get("projects") or []
        if project not in projects:
            continue
        try:
            document = store.load(item["id"])
            work = work_of(document)
        except Exception:  # noqa: BLE001
            continue
        if not work.get("exists"):
            continue
        from plexora.plugins.scimap.server import embedding

        keys = [k for k in work.get("obsm") or [] if embedding.is_embedding(k)]
        if not keys:
            continue
        out.append({"notebook_id": item["id"], "title": item.get("title"), "embeddings": keys,
                    "updated_at": item.get("updated_at")})
    return out


def save_selection(notebook_id, name, bitmask: bytes, cell_id=None) -> list:
    """Keep the chosen cells (a bitmask over the working file's rows) as a
    saved selection named `name` on each image that has some -- Plexora's own
    selections (core `set_selection`), which later steps, the viewer and an
    agent read by name. Ids are the table's cell ids, as the identity gives
    them; a re-save under the same name replaces it."""
    from plexora.agent import AgentSession, registry
    from plexora.agent.core.selection import MAX_IDS
    from plexora.plugins.scimap.server import embedding

    import re

    # Saved selections are named in letters, digits, "_", "." and "-": a
    # name typed with spaces is kept readable with "_".
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name or "").strip()).strip("_")
    if not name:
        raise RunError("invalid_input", "Name the selection first.")
    if len(name) > 64:
        raise RunError("invalid_input", "Keep the name to 64 characters.")
    document, work = _embedding_work(notebook_id, cell_id)
    projects = list(document["context"].get("projects") or [])
    with _reading(work["path"]):
        names, codes, labels = embedding.identity(work, projects, store.notebook_dir(notebook_id) / "cache")
    try:
        chosen = embedding.rows_from_bitmask(bitmask, int(labels.size))
    except embedding.LabelError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    if not chosen.any():
        raise RunError("invalid_input", "Select some cells first.")
    plan = []
    for index, project in enumerate(names):
        ids = labels[chosen & (codes == index) & (labels > 0)]
        if not ids.size:
            continue
        if ids.size > MAX_IDS:
            raise RunError("invalid_input", f"{ids.size:,} cells on {project} is more than a saved selection holds "
                                            f"({MAX_IDS:,}). Select fewer cells.")
        plan.append((project, ids))
    if not plan:
        raise RunError("invalid_input", "None of the selected cells could be matched to an image.")
    try:
        registry.get("set_selection")
    except Exception:  # noqa: BLE001 -- not registered in this process yet
        registry.register_core()
    session = AgentSession()
    saved = []
    for project, ids in plan:
        answer = registry.invoke(session, "set_selection", {
            "project": project, "name": name, "cell_ids": [int(i) for i in ids]})
        if not answer.get("ok"):
            problem = answer.get("error")
            message = getattr(problem, "message", None) or (problem.get("message") if isinstance(problem, dict) else None)
            raise RunError("invalid_input", f"{project}: {message or 'the selection could not be saved'}")
        saved.append({"project": project, "name": name, "n": int(ids.size)})
    return saved


def overlay_column(notebook_id, column, cell_id=None) -> dict:
    """Colour the viewer by `column` of this notebook's working file, or of
    the data `cell_id` ran on (the floating embedding's Color by, for a
    column Cell Explorer does not have)."""
    document, work = _embedding_work(notebook_id, cell_id)
    if not any(c["name"] == column and c.get("kind") == "category" for c in work.get("columns") or []):
        raise RunError("invalid_input", f"{column} is not a label column.")
    from plexora.plugins.scimap.server import images as _images

    context = document["context"]
    # Drawn on the projects the cells are on (a piece's own) and the notebook's own.
    projects = list(dict.fromkeys([*_images.viewer_projects(document, work), *context["projects"]]))
    shown_by_project = {}
    for shown in _images.image_scope(document, work):
        shown_by_project.setdefault(shown["project"], []).append(shown["name"])
    record = {"notebook_id": notebook_id, "cell_id": None, "path": work["path"],
              "image_column": work.get("image_column") or "imageid", "images_by_project": shown_by_project,
              "cell_column": work.get("cell_column"), "projects": projects,
              "context": {"kind": context["kind"], "id": context["id"], "name": context["name"]},
              "title": column, "column": column, "focus": None, "kind": "labels",
              "data_id": MAIN, "workspace": _file_workspace(work["path"]), "colors": _column_colors(work, column)}
    overlay.put(record)
    for project in projects:
        try:
            from plexora import api

            api.notify_viewers(project, "core", "dataset.changed", {"sections": [f"obs:{overlay.ANNOTATION}"]})
        except Exception:  # noqa: BLE001
            pass
    return {"overlay": overlay.public(record), "annotation": overlay.ANNOTATION}


def _polar_step(notebook_id, cell_id, with_document=False):
    document, work = _embedding_work(notebook_id, cell_id)
    cell = _find(document, cell_id)
    eff = (cell.get("run") or {}).get("effective") or {}
    if not eff or cell.get("tool") != "polarization":
        raise RunError("invalid_input", "Run the Cell polarization step first.")
    return (work, eff, document) if with_document else (work, eff)


def _polar_px(document, work, image) -> float:
    """Drawn units per image pixel: 1 when the page draws the cells in pixels, the image's pixel size when it
    draws them in µm (the contact arcs are stored in image pixels)."""
    from plexora.plugins.scimap.server import pairs, units

    coords = [work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"]
    if pairs.unit_words(work, {"coords": coords})["unit"] != "µm":
        return 1.0
    try:
        size = units._image_sizes(document, work).get(str(image))  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- no size known: drawn as pixels
        size = None
    return float(size) if size else 1.0


def embedding_polar(notebook_id, cell_id, image, marker, *, source=None, target=None) -> bytes:
    """One marker of a Cell polarization step on one image (server/polar.py): the rows that carry a vector,
    four bytes each (angle, length, strength, toward the nearest target), and the target rows."""
    from plexora.plugins.scimap.server import embedding, polar

    work, eff, document = _polar_step(notebook_id, cell_id, with_document=True)
    try:
        with _reading(work["path"]):
            meta, arrays = polar.polar(work, eff, image, marker, source or None, target or None,
                                       px=_polar_px(document, work, image))
            if meta.get("column"):
                meta["colors"] = embedding.category_colors(work, meta["column"], meta.get("categories") or [])
    except KeyError as exc:
        raise RunError("invalid_input", f"The working file has no {exc.args[0]}.") from exc
    except polar.PolarError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    return embedding.pack({**meta, "stamp": work.get("mtime")}, arrays)


def embedding_places(notebook_id, cell_id, image, key) -> bytes:
    """The places in one image where two types meet, or one gathers along an edge, as the step found them
    (server/places.py): the squares, a flag per cell, and the shares of every image."""
    from plexora.plugins.scimap.server import embedding, places

    document, work = _embedding_work(notebook_id, cell_id)
    cell = _find(document, cell_id)
    eff = (cell.get("run") or {}).get("effective") or {}
    if not eff:
        raise RunError("invalid_input", "Run the step first.")
    try:
        with _reading(work["path"]):
            meta, arrays = places.places(work, eff, cell.get("tool"), image, key)
    except KeyError as exc:
        raise RunError("invalid_input", f"The working file has no {exc.args[0]}.") from exc
    except places.PlacesError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    return embedding.pack({**meta, "stamp": work.get("mtime")}, arrays)


def polar_cell(notebook_id, cell_id, image, marker, row, *, source=None, target=None) -> dict:
    """One cell's exact polarization numbers, for the hover card."""
    from plexora.plugins.scimap.server import polar

    work, eff = _polar_step(notebook_id, cell_id)
    try:
        with _reading(work["path"]):
            return polar.cell(work, eff, image, marker, int(row), source or None, target or None)
    except KeyError as exc:
        raise RunError("invalid_input", f"The working file has no {exc.args[0]}.") from exc
    except polar.PolarError as exc:
        raise RunError("invalid_input", str(exc)) from exc


def embedding_pair(notebook_id, cell_id, image, *, source=None, target=None, box=None, lines=True) -> bytes:
    """One pair of cell types of an interaction or distance step on one image, as that step scored it
    (server/pairs.py): a flag per cell, the partner counts or distances, and the lines."""
    from plexora.plugins.scimap.server import embedding, pairs

    document, work = _embedding_work(notebook_id, cell_id)
    cell = _find(document, cell_id)
    eff = (cell.get("run") or {}).get("effective") or {}
    if not eff:
        raise RunError("invalid_input", "Run the step first.")
    try:
        with _reading(work["path"]):
            meta, arrays = pairs.pair(work, eff, cell.get("tool"), image, source or None, target or None,
                                      box=box, lines=lines)
            meta["colors"] = embedding.category_colors(work, meta["column"], meta.get("categories") or [])
    except KeyError as exc:
        raise RunError("invalid_input", f"The working file has no {exc.args[0]}.") from exc
    except pairs.PairError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    order = ("flag", "count", "value", "near", "pairs")
    return embedding.pack({**meta, "stamp": work.get("mtime")}, [(k, arrays[k]) for k in order if k in arrays])
