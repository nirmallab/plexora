"""The QC review: Check quality's findings decided one by one, then applied once.

The review reads one finished Check quality run. Its findings (`qcfindings`)
and the ledger of every cell's flags (`qcledger`) are built once per run and
kept; the decisions are a draft on the step (`cell["review"]`, the document op
`set_review`) until Apply. Apply compiles the decisions into one `tl.subset`
expression, checks that SCIMAP Pro counts what the ledger counts, and makes or
updates the one "Passed quality" Subset step, which then runs. Nothing is
deleted: the flags stay in the data, and a review applied again edits the same
step.
"""

from __future__ import annotations

import time

import numpy as np

from plexora.plugins.scimap.server import qcfindings, qcledger, store
from plexora.plugins.scimap.server.adapter import RunError

#: The Subset step a review makes.
SUBSET_NAME = "Passed quality"
#: Cached ledgers: bumped with the ledger's shape.
LEDGER_KEY = "qcledger:v{version}:{run_id}:{stamp}"
#: Cells the map draws at most per image (a random sample beyond).
MAP_CELLS = 400_000
#: Bins of a distribution.
BINS = 60


# -- reading the run -------------------------------------------------------------


def _context(notebook_id, cell_id):
    """`(document, cell, run, work)` of a finished Check quality step, or a plain refusal."""
    from plexora.plugins.scimap.server import notebooks

    document = store.load(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    run = notebooks._shown_run(cell)  # noqa: SLF001
    if cell.get("tool") != "quality" or not run:
        raise RunError("invalid_input", "Only a finished Check quality step has findings to review.")
    work = notebooks.work_for(document, cell_id)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    return document, cell, run, work


def _base(document, work):
    """The cells the review decides on: those Prepare did not leave out already (`subsetstep.with_leave_out`)."""
    from plexora.plugins.scimap.server import subsetstep

    base = subsetstep.with_leave_out(document, work, {})
    return base or None


def _arrays_path(notebook_id, run_id):
    return store.notebook_dir(notebook_id) / f"qc_review_{run_id}.npz"


def ledger_for(notebook_id, document, cell, run, work, arrays=False):
    """The run's ledger, built once and kept (`store.put_result`); with `arrays`, also the per-cell arrays
    (`masks`, `codes`, `last`, `rows`: the file's row of each cell the ledger counts)."""
    from plexora.plugins.scimap.server import notebooks

    key = LEDGER_KEY.format(version=qcledger.VERSION, run_id=run.get("run_id"), stamp=work.get("mtime"))
    ledger = store.get_result(notebook_id, key)
    saved = _arrays_path(notebook_id, run.get("run_id"))
    if ledger is not None and (not arrays or saved.is_file()):
        if not arrays:
            return ledger
        with np.load(saved) as found:
            return ledger, {k: found[k] for k in found.files}
    base = _base(document, work)
    with notebooks._reading(work["path"]):  # noqa: SLF001
        ledger, per_cell = qcledger.build(work["path"], run.get("effective") or {}, work, base=base,
                                          arrays=True, extents=_xy(work))
    store.put_result(notebook_id, key, ledger)
    try:
        np.savez_compressed(saved, **per_cell)
    except OSError:
        pass
    return (ledger, per_cell) if arrays else ledger


def _xy(work):
    from plexora.plugins.scimap.server import units

    scale = (work or {}).get("spatial_scale") or {}
    if scale.get("convert"):
        return units.X_UM, units.Y_UM
    return (work or {}).get("x_column") or "X_centroid", (work or {}).get("y_column") or "Y_centroid"


# -- the draft -----------------------------------------------------------------------


def clean_decisions(ledger, decisions) -> dict:
    """The decisions kept: known findings only, a choice of exclude or keep, images that exist."""
    known = {f["id"]: f for f in ledger["findings"]}
    images = set(ledger["images"])
    out = {}
    for fid, made in (decisions or {}).items():
        if fid not in known or not isinstance(made, dict):
            continue
        entry = {}
        if made.get("choice") in ("exclude", "keep"):
            entry["choice"] = made["choice"]
        if made.get("by") in ("suggestion", "you"):
            entry["by"] = made["by"]
        excepted = [str(i) for i in made.get("except") or [] if str(i) in images]
        if excepted:
            entry["except"] = sorted(set(excepted))
        if fid == qcfindings.CYCLES:
            try:
                entry["through"] = int(made["through"])
            except (KeyError, TypeError, ValueError):
                pass
            if isinstance(made.get("out"), list):
                entry["out"] = sorted({str(i) for i in made["out"] if str(i) in images})
        if entry:
            out[fid] = entry
    return out


def set_review(document, op):
    """The document op `set_review`: a Check quality step's draft decisions, for its current run."""
    from plexora.plugins.scimap.server import notebooks

    cell = notebooks._find(document, op["id"])  # noqa: SLF001
    run = notebooks._shown_run(cell)  # noqa: SLF001
    if cell.get("tool") != "quality" or not run:
        raise RunError("invalid_input", "Only a finished Check quality step has findings to review.")
    if op.get("run_id") and op["run_id"] != run.get("run_id"):
        raise RunError("conflict", "Check quality ran again since this review was opened. Open it again.")
    review = dict(cell.get("review") or {})
    decisions = op.get("decisions") if isinstance(op.get("decisions"), dict) else {}
    # Cleaned against the findings the page was given; unknown ids drop out on the next read.
    review.update(run_id=run.get("run_id"), decisions=_light_clean(decisions), updated=time.time())
    if isinstance(op.get("seen"), dict):
        review["seen"] = {str(k): int(v) for k, v in op["seen"].items() if isinstance(v, (int, float))}
    cell["review"] = review


def _light_clean(decisions) -> dict:
    out = {}
    for fid, made in (decisions or {}).items():
        if not isinstance(made, dict):
            continue
        entry = {k: made[k] for k in ("choice", "by", "through") if k in made}
        if entry.get("choice") not in (None, "exclude", "keep"):
            entry.pop("choice")
        for key in ("except", "out"):
            if isinstance(made.get(key), list):
                entry[key] = [str(i) for i in made[key]][:5000]
        out[str(fid)[:80]] = entry
    return out


def carried(previous_review, ledger) -> dict:
    """A rerun's draft: the decisions of the run before, for the findings this run has too. A finding whose
    count moved is marked (`changed`), so the page asks again."""
    if not previous_review:
        return {}
    decisions = clean_decisions(ledger, previous_review.get("decisions") or {})
    return decisions


# -- compiling -------------------------------------------------------------------


def compile_where(ledger, decisions):
    """`(where, markers)`: the expression that keeps the cells the decisions keep, and the markers kept (None for
    all). `where` is None when nothing is left out."""
    image = ledger.get("image_column") or "imageid"
    excluded = []
    for finding in ledger["findings"]:
        if not finding.get("test") or finding.get("bit") is None:
            continue
        if qcledger.choice(decisions, finding) != "exclude":
            continue
        test = finding["test"]
        excepted = sorted((decisions.get(finding["id"]) or {}).get("except") or [])
        if excepted:
            test = {"all": [test, {"not": {"obs": image, "in": excepted}}]}
        excluded.append(test)
    parts = []
    if excluded:
        parts.append({"not": {"any": excluded}})
    cycles = ledger.get("cycles")
    cycle_finding = next((f for f in ledger["findings"] if f["id"] == qcfindings.CYCLES), None)
    if cycles and cycle_finding and qcledger.choice(decisions, cycle_finding) == "exclude":
        parts.append({"obs": cycles["column"], "min": qcledger.through_of(ledger, decisions)})
        out = qcledger.out_of(ledger, decisions)
        if out:
            parts.append({"not": {"obs": image, "in": out}})
    dropped = set(qcledger.dropped_markers(ledger, decisions))
    markers = [m for m in ledger.get("markers") or [] if m not in dropped] if dropped else None
    return ({"all": parts} if parts else None), markers


def words(ledger, decisions) -> str:
    """The Subset step's settings line: what the review left out."""
    out = [f["title"] for f in ledger["findings"] if qcledger.choice(decisions, f) == "exclude"]
    kept = [f["title"] for f in ledger["findings"] if qcledger.choice(decisions, f) == "keep"]
    if not out:
        return "QC review: every finding kept"
    text = "QC review: left out " + ", ".join(out[:4]) + (f" and {len(out) - 4} more" if len(out) > 4 else "")
    if kept:
        text += f"; {len(kept)} finding{'' if len(kept) == 1 else 's'} kept"
    return text


# -- the page's reads --------------------------------------------------------------


def state(notebook_id, cell_id) -> dict:
    """What the review sheet opens with: the findings, the ledger, the draft and what was applied."""
    from plexora.plugins.scimap.server import notebooks, results

    document, cell, run, work = _context(notebook_id, cell_id)
    ledger = ledger_for(notebook_id, document, cell, run, work)
    review = cell.get("review") or {}
    applied = review.get("applied") or None
    if review.get("run_id") == run.get("run_id"):
        decisions = clean_decisions(ledger, review.get("decisions") or {})
        changed = []
    else:
        # A rerun: the decisions carry over to the findings this run has, and those whose count moved are asked
        # again.
        decisions = carried(review, ledger)
        before = review.get("seen") or {}
        now = qcledger.impact(ledger, {})["findings"]
        changed = [fid for fid in decisions if fid in before and before[fid] != now.get(fid, {}).get("flagged")]
        for fid in changed:
            decisions[fid].pop("choice", None)
    subset = review_subset(document, cell_id, (run.get("effective") or {}).get("label"))
    left = notebooks._left_out(document, subset) if subset is not None else None  # noqa: SLF001
    checks = (run.get("effective") or {}).get("checks") or {}
    notes = []
    for said in results._skipped_checks(run.get("effective") or {}):  # noqa: SLF001
        notes.append({"kind": "skipped", "text": said})
    if checks.get("image_skipped"):
        for skip in checks["image_skipped"]:
            notes.append({"kind": "skipped", "text": f"Image QC of {skip.get('project')} not used: {skip.get('why')}"})
    if not checks.get("image") and "image" in checks:
        notes.append({"kind": "skipped", "text": "No image QC in Plexora yet: run QC in the viewer to add its "
                                                 "findings here."})
    slide = None
    summary = None
    try:
        summary = notebooks.summary(notebook_id, cell_id)
    except Exception:  # noqa: BLE001 -- the review opens without the slide note
        summary = None
    if isinstance(summary, dict):
        slide = summary.get("slide_effect")
    return results.clean({
        "cell": cell_id, "run_id": run.get("run_id"), "version": run.get("version"),
        "label": (run.get("effective") or {}).get("label"),
        "groups": qcfindings.groups(), "ledger": qcledger.public(ledger),
        "decisions": decisions, "changed": changed, "seen": review.get("seen") or {},
        "applied": applied if applied and applied.get("run_id") == run.get("run_id") else (
            {**applied, "stale": True} if applied else None),
        "subset": {"id": subset["id"], "state": (subset.get("run") or {}).get("status"),
                   **({"left_out": left} if left else {})} if subset is not None else None,
        "image_column": work.get("image_column") or "imageid", "n_images": len(work.get("images") or []),
        "samples": _sample_columns(document, work, ledger),
        "notes": notes, "slide_effect": slide,
        "linked": bool(document.get("context", {}).get("projects")),
    })


def _sample_columns(document, work, ledger) -> list:
    """Sample columns that group the images (patient, condition): `[{column, values: {image: value}}]`."""
    try:
        from plexora.plugins.scimap.server import samples
    except Exception:  # noqa: BLE001 -- no sample table module: no grouping
        return []
    out = []
    try:
        table = samples.table(document) if hasattr(samples, "table") else None
    except Exception:  # noqa: BLE001
        table = None
    if not isinstance(table, dict):
        return out
    images = set(ledger["images"])
    for column, mapping in (table.get("columns") or {}).items():
        if isinstance(mapping, dict):
            values = {str(k): str(v) for k, v in mapping.items() if str(k) in images and v not in (None, "")}
            if values and len(set(values.values())) > 1:
                out.append({"column": str(column), "values": values})
    return out


def review_subset(document, cell_id, label=None):
    """The Subset step a review of this Check quality step made (`params.review.cell`), else an older leave-out
    step that reads its flag column, else None."""
    for other in document.get("cells") or []:
        if other.get("tool") == "subset" and ((other.get("params") or {}).get("review") or {}).get("cell") == cell_id:
            return other
    if label:
        from plexora.plugins.scimap.server import notebooks

        return notebooks._leave_out_step(document, label)  # noqa: SLF001
    return None


# -- apply -------------------------------------------------------------------------


def apply(notebook_id, cell_id, decisions, *, use_suggestions=False, run=True, switch=None) -> dict:
    """Make or update the "Passed quality" step from the decisions, and run it.

    Every finding needs a decision, or `use_suggestions` to give the undecided theirs (recorded as such). SCIMAP
    Pro's count of the compiled expression must equal the ledger's, or nothing is made. `switch`: steps that
    move onto Passed quality once it is made (the scope note's one click). Returns `{subset, impact, view}`."""
    from plexora.plugins.scimap.server import notebooks, subsetstep

    document, cell, shown, work = _context(notebook_id, cell_id)
    ledger = ledger_for(notebook_id, document, cell, shown, work)
    decisions = clean_decisions(ledger, decisions)
    missing = qcledger.undecided(ledger, decisions)
    if missing and use_suggestions:
        for finding in ledger["findings"]:
            if finding["id"] in missing:
                entry = decisions.setdefault(finding["id"], {})
                entry.update(choice=finding.get("suggest") or "keep", by="suggestion")
                if finding["id"] == qcfindings.CYCLES and ledger.get("cycles"):
                    # The cut and the images out SCIMAP Pro suggests, as the page's "use the suggestions" fills them.
                    entry.setdefault("through", ledger["cycles"].get("suggest_through"))
                    entry.setdefault("out", list(ledger["cycles"].get("suggest_out") or []))
        missing = []
    if missing:
        titles = [f["title"] for f in ledger["findings"] if f["id"] in missing]
        raise RunError("invalid_input", f"{len(missing)} finding{'' if len(missing) == 1 else 's'} not reviewed: "
                                        + ", ".join(titles[:4]) + ". Decide each, or use the suggestions for them.")
    impact = qcledger.impact(ledger, decisions)
    where, markers = compile_where(ledger, decisions)
    label = (shown.get("effective") or {}).get("label")
    existing = review_subset(document, cell_id, label)
    seen = {fid: s["flagged"] for fid, s in qcledger.impact(ledger, {})["findings"].items()}
    record = {"run_id": shown.get("run_id"), "decisions": decisions, "excluded": impact["excluded"],
              "kept": impact["kept"], "n": impact["n"], "at": time.time(),
              "markers_dropped": impact["markers"]["dropped"]}
    if where is None:
        if existing is not None and ((existing.get("params") or {}).get("review") or {}).get("cell") == cell_id:
            raise RunError("invalid_input", "Every finding is kept now. To use every cell again, delete the "
                                            f"{SUBSET_NAME} step, or exclude a finding.")

        def keep_all(doc):
            target = notebooks._find(doc, cell_id)  # noqa: SLF001
            target["review"] = {**(target.get("review") or {}), "run_id": shown.get("run_id"),
                                "decisions": decisions, "seen": seen, "applied": {**record, "subset": None}}
            # Every cell kept: the steps after stop warning of the flags (as Ignore did).
            target["flags_ignored"] = shown.get("run_id")
        store.mutate(notebook_id, keep_all)
        return {"subset": None, "impact": impact, "view": notebooks.view(notebook_id)}
    with notebooks._reading(work["path"]):  # noqa: SLF001
        counted = _count(document, work, where)
    if counted != impact["kept"]:
        raise RunError("conflict", f"The review counts {impact['kept']:,} cells kept but SCIMAP Pro counts "
                                   f"{counted:,}. The data changed since Check quality ran: run it again.")
    params = {"where": where, "name": SUBSET_NAME,
              "review": {"cell": cell_id, "run_id": shown.get("run_id"), "words": words(ledger, decisions)}}
    if markers is not None:
        params["markers"] = markers
    made = {}

    def change(doc):
        target = notebooks._find(doc, cell_id)  # noqa: SLF001
        step = review_subset(doc, cell_id, label)
        if step is None:
            op = {"op": "add_cell", "tool": "subset", "params": params, "after": cell_id, "offer": True,
                  "data_id": target.get("data_id") or notebooks.MAIN, "switch": list(switch or [])}
            notebooks._apply(doc, op)  # noqa: SLF001
            made["id"] = op["_created"]
        else:
            step["params"] = {**{k: v for k, v in (step.get("params") or {}).items() if k != "markers"}, **params}
            step.pop("staged", None)
            made["id"] = step["id"]
            data_id = notebooks.subsetstep_data_id(step["id"])
            wanted = {str(c) for c in switch or []}
            if wanted and notebooks.data_object(doc, data_id) is not None:
                for other in doc["cells"]:
                    if other["id"] in wanted and other.get("tool") not in ("prepare", "subset"):
                        other["data_id"] = data_id
            elif wanted:
                step["switch_after"] = sorted(set(step.get("switch_after") or []) | wanted)
        target.pop("flags_ignored", None)
        target["review"] = {**(target.get("review") or {}), "run_id": shown.get("run_id"),
                            "decisions": decisions, "seen": seen, "applied": {**record, "subset": made["id"]}}
    store.mutate(notebook_id, change)
    if run:
        try:
            notebooks.run_cell(notebook_id, made["id"], initiated_by="viewer")
        except RunError:
            pass  # the step is there and says why it waits; the page offers Run
    return {"subset": made["id"], "impact": impact, "view": notebooks.view(notebook_id)}


def _count(document, work, where) -> int:
    """SCIMAP Pro's count of the cells `where` keeps, as the Subset step will make them."""
    from plexora.plugins.scimap.server import subsetstep
    from plexora.plugins.scimap.server.adapter import scimappro, stream_mode

    full = subsetstep.with_leave_out(document, work, where)
    sm = scimappro()
    return int(sm.tl.subset(str(work["path"]), where=full, countOnly=True, streamData=stream_mode(),
                            verbose=False, progress=False))


# -- evidence ------------------------------------------------------------------------


def _finding(ledger, finding_id):
    found = next((f for f in ledger["findings"] if f["id"] == finding_id), None)
    if found is None:
        raise RunError("invalid_input", "That finding is not in this run.")
    return found


def _flagged(ledger, arrays, finding, decisions=None):
    """Each counted cell's flag for one finding (the cycles finding: lost before the cycle chosen)."""
    if finding["id"] == qcfindings.CYCLES:
        through = qcledger.through_of(ledger, decisions or {})
        out = set(qcledger.out_of(ledger, decisions or {}))
        lost = arrays["last"] < (through if through is not None else -1)
        if out:
            names = np.asarray(ledger["images"])
            lost |= np.isin(names[arrays["codes"]], list(out))
        return lost
    return ((arrays["masks"] >> int(finding["bit"])) & 1).astype(bool)


def _values(path, measure, rows):
    """The measured value of the cells at file rows `rows`: an obs column or a marker."""
    import h5py
    from anndata.io import read_elem

    name = measure.get("column")
    with h5py.File(str(path), "r") as f:
        if measure.get("source") != "marker" and name in f["obs"]:
            values = np.asarray(read_elem(f["obs"][name]), dtype=np.float64)
            return values[rows]
        from plexora.plugins.scimap.server.results import _var_names  # noqa: PLC0415

        names = _var_names(f)
        if name not in names:
            if name in f["obs"]:
                return np.asarray(read_elem(f["obs"][name]), dtype=np.float64)[rows]
            raise RunError("invalid_input", f"{name} is no longer in the data.")
        j = names.index(name)
        X = f["X"]
        if isinstance(X, h5py.Dataset):
            return np.asarray(X[:, j], dtype=np.float64)[rows]
    import anndata

    backed = anndata.read_h5ad(str(path), backed="r")
    try:
        column = backed[:, name].X
        column = column.toarray() if hasattr(column, "toarray") else np.asarray(column)
        return np.asarray(column, dtype=np.float64).ravel()[rows]
    finally:
        backed.file.close()


def _cut_table(path, key):
    from plexora.plugins.scimap.server import results

    try:
        return results._uns_frame(path, key)  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- no cut-offs kept: the distribution draws without them
        return None


def distribution(notebook_id, cell_id, finding_id, image=None) -> dict | None:
    """One finding's measured value: a histogram of the cells that passed and the flagged ones, and the
    cut-off. One image in its own units; all images pooled relative to each image's own median, since the
    cut-offs are per image (pooled raw values would put one image's normal cells past another's cut-off)."""
    from plexora.plugins.scimap.server import notebooks, results

    document, cell, run, work = _context(notebook_id, cell_id)
    ledger, arrays = ledger_for(notebook_id, document, cell, run, work, arrays=True)
    finding = _finding(ledger, finding_id)
    measure = finding.get("measure")
    if not measure:
        return None
    if measure.get("kind") == "images":
        return _image_medians(work["path"], measure, ledger)
    names = np.asarray(ledger["images"])
    pick = np.ones(len(arrays["codes"]), dtype=bool)
    if image is not None:
        if str(image) not in ledger["images"]:
            raise RunError("invalid_input", "That image is not in this run.")
        pick = arrays["codes"] == ledger["images"].index(str(image))
    with notebooks._reading(work["path"]):  # noqa: SLF001
        values = _values(work["path"], measure, arrays["rows"])
        table = _cut_table(work["path"], measure["groups"]) if measure.get("groups") else None
    flagged = _flagged(ledger, arrays, finding)
    cuts = _cuts(measure, table, values, arrays["codes"], names)
    if image is not None or len(names) == 1:
        one = str(image) if image is not None else str(names[0])
        v, fl = values[pick], flagged[pick]
        log = _use_log(v)
        low, high = cuts.get(one, (None, None))
        body = _histogram(v, fl, log)
        body.update(scale="log" if log else "linear", relative=False, image=one, low=low, high=high,
                    axis=measure.get("column"))
    else:
        # Relative to each image's median: log2 fold for positive values, else MADs.
        rel = np.full(len(values), np.nan)
        lows, highs = [], []
        positive = np.nanmin(values) > 0 if np.isfinite(values).any() else False
        for code, name in enumerate(names):
            rows = arrays["codes"] == code
            if not rows.any():
                continue
            mine = values[rows]
            median = float(np.nanmedian(mine)) if np.isfinite(mine).any() else np.nan
            if positive and median > 0:
                rel[rows] = np.log2(mine / median)
                f = (lambda x, m=median: float(np.log2(x / m)) if x and x > 0 else None)
            else:
                mad = 1.4826 * float(np.nanmedian(np.abs(mine - median))) or float(np.nanstd(mine)) or 1.0
                rel[rows] = (mine - median) / mad
                f = (lambda x, m=median, d=mad: (x - m) / d if x is not None else None)
            low, high = cuts.get(str(name), (None, None))
            if low is not None and f(low) is not None:
                lows.append(f(low))
            if high is not None and f(high) is not None:
                highs.append(f(high))
        body = _histogram(rel, flagged, False)
        body.update(scale="linear", relative=True, image=None,
                    unit="log2 fold of the image's median" if positive else "MADs from the image's median",
                    low=float(np.median(lows)) if lows else None, high=float(np.median(highs)) if highs else None,
                    low_range=[min(lows), max(lows)] if lows else None,
                    high_range=[min(highs), max(highs)] if highs else None, axis=measure.get("column"))
    body.update(side=measure.get("side"), finding=finding_id)
    return results.clean(body)


def _cuts(measure, table, values, codes, names) -> dict:
    """Each image's `(low, high)` cut-off: from `pp.filterCells`' table, the fixed bound, or (crowded) the
    image's median plus its MADs, as `filterSpatialOutliers` computes it."""
    out = {}
    fixed = measure.get("fixed") or {}
    for code, name in enumerate(names):
        low = high = None
        if table is not None and len(table):
            rows = table[(table["group"].astype(str) == str(name)) & (table["name"].astype(str)
                                                                       == str(measure.get("column")))]
            if len(rows):
                low = _finite(rows["low"].iloc[0])
                high = _finite(rows["high"].iloc[0])
        if fixed.get("low") is not None:
            low = float(fixed["low"])
        if measure.get("mads") is not None:
            mine = values[codes == code]
            if len(mine):
                median = float(np.median(mine))
                dev = 1.4826 * float(np.median(np.abs(mine - median))) or float(np.std(mine)) or 1.0
                high = median + float(measure["mads"]) * dev
        side = measure.get("side")
        out[str(name)] = (low if side in ("low", "both") else None, high if side in ("high", "both") else None)
    return out


def _finite(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) else None


def _use_log(values) -> bool:
    finite = values[np.isfinite(values)]
    if len(finite) < 20 or finite.min() <= 0:
        return False
    median = float(np.median(finite))
    return median > 0 and float(np.percentile(finite, 99)) / median > 8


def _histogram(values, flagged, log) -> dict:
    finite = np.isfinite(values)
    v = values[finite]
    fl = flagged[finite]
    if log:
        v = np.log10(v)
    if not len(v):
        return {"edges": [], "passed": [], "flagged": [], "n": 0, "n_flagged": 0}
    lo, hi = float(np.percentile(v, 0.1)), float(np.percentile(v, 99.9))
    lo, hi = min(lo, float(v[fl].min()) if fl.any() else lo), max(hi, float(v[fl].max()) if fl.any() else hi)
    if hi <= lo:
        hi = lo + 1.0
    edges = np.linspace(lo, hi, BINS + 1)
    clipped = np.clip(v, lo, hi)
    passed, _ = np.histogram(clipped[~fl], bins=edges)
    bad, _ = np.histogram(clipped[fl], bins=edges)
    return {"edges": (10 ** edges if log else edges).tolist(), "passed": passed.tolist(), "flagged": bad.tolist(),
            "n": int(len(v)), "n_flagged": int(fl.sum()), "missing": int((~finite).sum())}


def _image_medians(path, measure, ledger) -> dict | None:
    """Images unlike the rest: each image's median of each measure, with the ones that failed as a whole."""
    table = _cut_table(path, measure["groups"])
    if table is None or not len(table):
        return None
    rows = []
    for _, r in table.iterrows():
        rows.append({"image": str(r["group"]), "name": "transcripts" if r["name"] == "total_counts" else str(r["name"]),
                     "median": _finite(r["median"]), "fail": bool(r["groupFail"]), "pooled": bool(r["pooled"]),
                     "n": int(r["nCells"])})
    return {"kind": "images", "rows": rows, "finding": "images"}


def map_png(notebook_id, cell_id, finding_id, image, size=520, decisions=None) -> bytes:
    """The tissue map of one image: every cell a dim dot, the finding's cells lit. PNG, `size` px on its long
    side, y down as in the image."""
    from PIL import Image

    from plexora.plugins.scimap.server import notebooks

    document, cell, run, work = _context(notebook_id, cell_id)
    ledger, arrays = ledger_for(notebook_id, document, cell, run, work, arrays=True)
    if str(image) not in ledger["images"]:
        raise RunError("invalid_input", "That image is not in this run.")
    code = ledger["images"].index(str(image))
    pick = arrays["codes"] == code
    rows = arrays["rows"][pick]
    flagged = (_flagged(ledger, arrays, _finding(ledger, finding_id), decisions)[pick]
               if finding_id else np.zeros(int(pick.sum()), dtype=bool))
    x_name, y_name = _xy(work)
    with notebooks._reading(work["path"]):  # noqa: SLF001
        xs = _values(work["path"], {"column": x_name, "source": "obs"}, rows)
        ys = _values(work["path"], {"column": y_name, "source": "obs"}, rows)
    size = int(max(64, min(int(size), 1600)))
    extent = ledger.get("extents", {}).get(str(image)) or [float(np.nanmin(xs)), float(np.nanmin(ys)),
                                                          float(np.nanmax(xs)), float(np.nanmax(ys))]
    x0, y0, x1, y1 = extent
    span = max(x1 - x0, y1 - y0) or 1.0
    w = max(1, int(round(size * (x1 - x0) / span)))
    h = max(1, int(round(size * (y1 - y0) / span)))
    canvas = np.zeros((h, w, 4), dtype=np.uint8)
    px = np.clip(((xs - x0) / span * (size - 1)).astype(np.int64), 0, w - 1)
    py = np.clip(((ys - y0) / span * (size - 1)).astype(np.int64), 0, h - 1)
    ok = np.isfinite(xs) & np.isfinite(ys)
    rest = ok & ~flagged
    canvas[py[rest], px[rest]] = (176, 182, 192, 170)
    lit = ok & flagged
    # Few flagged cells are found by eye only with a ring around each; many make their own patch.
    if 0 < int(lit.sum()) <= 300 and size >= 200:
        ring = [(dx, dy) for dx in range(-7, 8) for dy in range(-7, 8) if 5.5 <= (dx * dx + dy * dy) ** 0.5 <= 7]
        for dx, dy in ring:
            qx = np.clip(px[lit] + dx, 0, w - 1)
            qy = np.clip(py[lit] + dy, 0, h - 1)
            canvas[qy, qx] = (232, 93, 63, 200)
    dot = 2 if size >= 200 else 1
    for dx in range(-dot + 1, dot + 1):
        for dy in range(-dot + 1, dot + 1):
            qx = np.clip(px[lit] + dx, 0, w - 1)
            qy = np.clip(py[lit] + dy, 0, h - 1)
            canvas[qy, qx] = (232, 93, 63, 255)
    import io

    buf = io.BytesIO()
    Image.fromarray(canvas, "RGBA").save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def by_type(notebook_id, cell_id, decisions, suggested=False) -> dict | None:
    """The share of each cell type the decisions leave out, with the warning when one type loses at least twice
    the average (`results.by_type_report`'s rule)."""
    from plexora.plugins.scimap.server import notebooks, results

    document, cell, run, work = _context(notebook_id, cell_id)
    ledger, arrays = ledger_for(notebook_id, document, cell, run, work, arrays=True)
    label = (run.get("effective") or {}).get("label")
    types = notebooks._types_column(document, work, exclude=label)  # noqa: SLF001
    if not types:
        return None
    decisions = clean_decisions(ledger, decisions)
    gone = excluded_cells(ledger, arrays, decisions, suggested)
    with notebooks._reading(work["path"]):  # noqa: SLF001
        try:
            values = results.obs_column(work["path"], types)
        except KeyError:
            return None
    values = np.asarray(values).astype(str)[arrays["rows"]]
    counts = {}
    for name in np.unique(values):
        mine = values == name
        counts[str(name)] = {"keep": int((mine & ~gone).sum()), "out": int((mine & gone).sum())}
    report = results.by_type_report(counts, types, keep=("keep",), title=notebooks._types_title(types, work))  # noqa: SLF001
    if report is not None:
        report["kept"] = []
    return results.clean(report)


def excluded_cells(ledger, arrays, decisions, suggested=False):
    """Each counted cell: whether the decisions leave it out (the per-cell form of `qcledger.impact`)."""
    names = np.asarray(ledger["images"])
    gone = np.zeros(len(arrays["codes"]), dtype=bool)
    for finding in ledger["findings"]:
        if qcledger.effective_choice(decisions, finding, suggested) != "exclude":
            continue
        hit = _flagged(ledger, arrays, finding, decisions)
        excepted = (decisions.get(finding["id"]) or {}).get("except") or []
        if excepted:
            hit &= ~np.isin(names[arrays["codes"]], excepted)
        gone |= hit
    return gone


def view_finding(notebook_id, cell_id, finding_id, image=None) -> dict:
    """Open the viewer on one finding's cells: they become the step's selection, shown alone."""
    from plexora.plugins.scimap.server import notebooks, overlay

    document, cell, run, work = _context(notebook_id, cell_id)
    ledger, arrays = ledger_for(notebook_id, document, cell, run, work, arrays=True)
    finding = _finding(ledger, finding_id)
    hit = _flagged(ledger, arrays, finding, clean_decisions(ledger, (cell.get("review") or {}).get("decisions")))
    if image is not None and str(image) in ledger["images"]:
        hit &= arrays["codes"] == ledger["images"].index(str(image))
    chosen = arrays["rows"][hit]
    if not len(chosen):
        raise RunError("invalid_input", "No cell of this finding in that image.")
    folder = store.notebook_dir(notebook_id)
    np.save(folder / f"selection_{cell_id}.npy", chosen)
    with notebooks._reading(work["path"]):  # noqa: SLF001
        overlay.save_selection(folder / f"selection_{cell_id}.npz", work["path"],
                               work.get("image_column") or "imageid", work.get("cell_column"), chosen)
    if image is None:
        names = np.asarray(ledger["images"])[arrays["codes"][hit]]
        found, counts = np.unique(names, return_counts=True)
        image = str(found[int(np.argmax(counts))])
    return notebooks.show_in_viewer(notebook_id, cell_id, selection=True, image=image)
