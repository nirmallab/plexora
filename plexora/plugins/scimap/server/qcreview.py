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

import os
import time
import uuid

import numpy as np

from plexora.plugins.scimap.server import pieces, qcfindings, qcledger, store
from plexora.plugins.scimap.server.adapter import RunError

#: The Subset step a review makes.
SUBSET_NAME = "Passed quality"
#: Cached ledgers: bumped with the ledger's shape.
LEDGER_KEY = "qcledger:v{version}:{run_id}:{stamp}:{under}"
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


def _arrays_path(notebook_id, run_id, under=pieces.UNDER):
    tail = "" if under == pieces.UNDER else f"_u{under}"
    return store.notebook_dir(notebook_id) / f"qc_review_{run_id}{tail}.npz"


def ledger_for(notebook_id, document, cell, run, work, arrays=False):
    """The run's ledger, built once and kept (`store.put_result`); with `arrays`, also the per-cell arrays
    (`masks`, `codes`, `last`, `rows`: the file's row of each cell the ledger counts). The tissue pieces the run
    found (the parts of the tissue, `sp.detectSections`) give its fragments, a finding at the review's size."""
    from plexora.plugins.scimap.server import notebooks

    under = pieces.under_of(cell.get("review"))
    key = LEDGER_KEY.format(version=qcledger.VERSION, run_id=run.get("run_id"), stamp=work.get("mtime"), under=under)
    ledger = store.get_result(notebook_id, key)
    saved = _arrays_path(notebook_id, run.get("run_id"), under)
    if ledger is not None and (not arrays or saved.is_file()):
        _fresh_words(ledger, run, work)
        if not arrays:
            return ledger
        with np.load(saved) as found:
            return ledger, {k: found[k] for k in found.files}
    base = _base(document, work)
    eff = run.get("effective") or {}
    with notebooks._reading(work["path"]):  # noqa: SLF001
        fragments = pieces.fragment_finding(work["path"], eff.get("checks") or {}, under)
        ledger, per_cell = qcledger.build(work["path"], eff, work, base=base,
                                          arrays=True, extents=_xy(work), extra=[fragments] if fragments else [])
    store.put_result(notebook_id, key, ledger)
    # Written aside and swapped in: a request for the same run (the page asks for several at once) never reads half.
    aside = saved.with_name(f".{saved.stem}_{uuid.uuid4().hex[:8]}.npz")
    try:
        np.savez_compressed(aside, **per_cell)
        os.replace(aside, saved)
    except OSError:
        aside.unlink(missing_ok=True)
    return (ledger, per_cell) if arrays else ledger


def prewarm(notebook_id, cell_id) -> None:
    """Build and keep a finished run's ledger now, on the runner's thread: its card then counts per check and the
    review opens at once."""
    document, cell, run, work = _context(notebook_id, cell_id)
    ledger_for(notebook_id, document, cell, run, work, arrays=True)


_CHECK_COUNTS: dict = {}


def kept_checks(notebook_id, document, cell, run) -> list | None:
    """Each check of a finished run, for its card: `[{key, title, findings, flagged}]`, `flagged` the cells any of
    its findings flags, counted once (Lost across cycles: by the cycle the review starts at, its `through`). Read from the kept ledger only (never built here): None until it is."""
    from plexora.plugins.scimap.server import notebooks

    try:
        work = notebooks.work_for(document, cell["id"])
    except Exception:  # noqa: BLE001 -- no working file: nothing to count
        return None
    under = pieces.under_of(cell.get("review"))
    key = LEDGER_KEY.format(version=qcledger.VERSION, run_id=run.get("run_id"), stamp=work.get("mtime"), under=under)
    if key in _CHECK_COUNTS:
        return _CHECK_COUNTS[key]
    ledger = store.get_result(notebook_id, key)
    if ledger is None:
        return None
    stats = qcledger.impact(ledger, {})["findings"]
    out = []
    for step in qcfindings.checks(ledger["findings"]):
        ids = step["findings"]
        if len(ids) == 1 or qcfindings.CYCLES in ids:
            flagged = sum(int((stats.get(fid) or {}).get("flagged") or 0) for fid in ids)
        else:
            flagged = int(qcledger.impact(ledger, {fid: {"choice": "exclude"} for fid in ids})["excluded"])
        entry = {"key": step["key"], "title": step["title"], "findings": len(ids), "flagged": flagged}
        if qcfindings.CYCLES in ids and ledger.get("cycles"):
            # Lost across cycles counts the cells gone by the cycle the review starts at: the card names it.
            entry["through"] = qcledger.through_of(ledger, {})
        out.append(entry)
    if len(_CHECK_COUNTS) > 64:
        _CHECK_COUNTS.clear()
    _CHECK_COUNTS[key] = out
    return out


# The words of a finding, read from the registry each time: a kept ledger keeps its counts, not its wording.
# The cycles suggestion's reason is not one of them: qcledger writes it from this run's own loss.
WORDS = ("short", "what", "rule", "cause", "other", "suggest_why")


def _fresh_words(ledger, run, work):
    try:
        now = {f["id"]: f for f in qcfindings.findings(run.get("effective") or {}, work)}
    except Exception:  # noqa: BLE001 - the kept words still read
        return
    for finding in ledger.get("findings") or []:
        mine = now.get(finding.get("id"))
        if mine:
            finding.update({k: mine[k] for k in WORDS if k in mine
                            and not (k == "suggest_why" and finding["id"] == qcfindings.CYCLES)})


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
            if isinstance(made.get("lost"), bool):
                entry["lost"] = made["lost"]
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
    if "fragments_under" in op:
        # The size under which a part of the tissue is a fragment: the ledger is counted again at it.
        try:
            under = int(op["fragments_under"])
        except (TypeError, ValueError):
            raise RunError("invalid_input", "The fragment size must be a whole number of cells.") from None
        lo, hi = pieces.UNDER_LIMITS
        if not lo <= under <= hi:
            raise RunError("invalid_input", f"The fragment size must be between {lo:,} and {hi:,} cells.")
        if under == pieces.UNDER:
            review.pop("fragments_under", None)
        else:
            review["fragments_under"] = under
    cell["review"] = review


def _light_clean(decisions) -> dict:
    out = {}
    for fid, made in (decisions or {}).items():
        if not isinstance(made, dict):
            continue
        entry = {k: made[k] for k in ("choice", "by", "through") if k in made}
        if isinstance(made.get("lost"), bool):
            entry["lost"] = made["lost"]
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
        # The three settings apart: the lost cells only with `lost`, the images left out either way.
        if qcledger.lost_of(decisions):
            parts.append({"obs": cycles["column"], "min": qcledger.through_of(ledger, decisions)})
        out = qcledger.out_of(ledger, decisions)
        if out:
            parts.append({"not": {"obs": image, "in": out}})
    dropped = set(qcledger.dropped_markers(ledger, decisions))
    markers = [m for m in ledger.get("markers") or [] if m not in dropped] if dropped else None
    if not parts and markers is not None:
        # Only markers leave (later cycles dropped, every cell kept): every cell, as SCIMAP Pro reads an empty `all`.
        return {"all": []}, markers
    return ({"all": parts} if parts else None), markers


def left_out(ledger, impact, decisions) -> dict:
    """What the decisions leave out of later steps, counted: `{reasons: [[title, cells, rule]], images_kept, images,
    per_image: [fewest cells, most]}`. A cell two findings leave out counts under both. `per_image` only where an
    image is left out whole."""
    stats = impact.get("findings") or {}

    def gone(finding):    # lost across cycles leaves cells out by its own three settings: counted where it did
        if finding["id"] == qcfindings.CYCLES:
            return sum(int(s["n"]) for s in impact.get("sets") or [] if qcfindings.CYCLES in s["ids"])
        return int(stats[finding["id"]]["added"] + stats[finding["id"]]["already"])

    reasons = [[f["title"], gone(f), f.get("rule") or ""] for f in ledger["findings"]
               if f["id"] in stats and qcledger.choice(decisions, f) == "exclude" and gone(f)]
    held = [i for i in impact.get("images") or [] if i["n"]]
    out = {"reasons": sorted(reasons, key=lambda r: -r[1]), "images_kept": sum(1 for i in held if i["kept"]),
           "images": len(held)}
    if held and out["images_kept"] < len(held):
        out["per_image"] = [min(i["n"] for i in held), max(i["n"] for i in held)]
    return out


def said(applied) -> str:
    """An applied review in one line of counts: "1,621 of 2,064 cells left out (Tissue fragments 1,621); 443 cells in
    2 of 11 images go on". Empty where nothing is left out."""
    if not (applied or {}).get("excluded"):
        return ""
    why = ", ".join(f"{title} {n:,}" for title, n, *_rule in applied.get("reasons") or [])
    # A review applied before images were counted (2027-01-01) has None for both.
    of = applied.get("images") or 0
    images = f" in {applied.get('images_kept') or 0:,} of {of:,} images" if of > 1 else ""
    return (f"{applied['excluded']:,} of {applied['n']:,} cells left out" + (f" ({why})" if why else "")
            + f"; {applied['kept']:,} cells{images} go on")


def words(ledger, decisions, impact=None) -> str:
    """The Subset step's settings line: what the review left out, with `impact` how many cells each."""
    gone = {title: n for title, n, _rule in left_out(ledger, impact, decisions)["reasons"]} if impact else {}
    out = [f["title"] + (f" ({gone[f['title']]:,} cells)" if f["title"] in gone else "")
           for f in ledger["findings"] if qcledger.choice(decisions, f) == "exclude"]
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
        moved = review.get("moved") or {}
        moved = set(moved.get("ids") or []) if moved.get("from") == review.get("run_id") else set()
        # A finding whose cut-off was moved in the review changed its count on purpose: its decision stands.
        changed = [fid for fid in decisions if fid in before and fid not in moved
                   and before[fid] != now.get(fid, {}).get("flagged")]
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
        "groups": qcfindings.groups(), "checks": qcfindings.checks(ledger["findings"]),
        "ledger": qcledger.public(ledger),
        "decisions": decisions, "changed": changed, "seen": review.get("seen") or {},
        "applied": applied if applied and applied.get("run_id") == run.get("run_id") else (
            {**applied, "stale": True} if applied else None),
        "subset": {"id": subset["id"], "state": (subset.get("run") or {}).get("status"),
                   **({"left_out": left} if left else {})} if subset is not None else None,
        "image_column": work.get("image_column") or "imageid", "n_images": len(work.get("images") or []),
        "samples": _sample_columns(document, work, ledger),
        "notes": notes, "slide_effect": slide,
        # The fragment size the review counts at (the Tissue fragments finding).
        "under": pieces.under_of(review), "under_limits": list(pieces.UNDER_LIMITS),
        # Some image has a picture under its cells (tissue.pictures): the map offers it; per image, the frame says.
        "linked": _linked(document, work),
    })


def _linked(document, work) -> bool:
    from plexora.plugins.scimap.server import tissue

    try:
        return tissue.linked(document, work)
    except Exception:  # noqa: BLE001 -- the review opens; each image's frame says why it has none
        return bool((document.get("context") or {}).get("projects"))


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


#: Steps that stay on their own data when Passed quality is made: Prepare and Subset make data, and Regions from
#: the viewer labels the data itself (it starts on all cells, as notebooks.add_cell keeps it).
_STAYS = ("prepare", "subset", "regions", "quality")


def steps_after(document, cell_id) -> list:
    """The ids of the steps after `cell_id` that read the data it read: those Passed quality moves onto."""
    from plexora.plugins.scimap.server import notebooks

    cells = document.get("cells") or []
    at = next((i for i, c in enumerate(cells) if c["id"] == cell_id), None)
    if at is None:
        return []
    checked = notebooks.data_id_of(document, cells[at])
    return [c["id"] for c in cells[at + 1:]
            if c.get("tool") not in _STAYS and notebooks.data_id_of(document, c) == checked]


def apply(notebook_id, cell_id, decisions, *, use_suggestions=False, run=True, switch=None, by=None) -> dict:
    """Make or update the "Passed quality" step from the decisions, and run it.

    Every finding needs a decision, or `use_suggestions` to give the undecided theirs (recorded as such). SCIMAP
    Pro's count of the compiled expression must equal the ledger's, or nothing is made. `switch`: steps that
    move onto Passed quality once it is made (the scope note's one click). `by`: who made it, when not the person.
    Returns `{subset, impact, view}`."""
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
                    entry.setdefault("lost", True)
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
              "markers_dropped": impact["markers"]["dropped"], **left_out(ledger, impact, decisions)}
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
              "review": {"cell": cell_id, "run_id": shown.get("run_id"), "words": words(ledger, decisions, impact)}}
    if markers is not None:
        params["markers"] = markers
    made = {}
    if not switch and existing is None:
        # The analysis goes on on the cells that passed: every step after Check quality on the data it checked
        # moves onto Passed quality when it is first made (the user, 2026-12-22: after QC the steps stayed on every
        # cell). A later Apply leaves a step moved back by hand where it is.
        switch = steps_after(document, cell_id)

    def change(doc):
        target = notebooks._find(doc, cell_id)  # noqa: SLF001
        step = review_subset(doc, cell_id, label)
        if step is None:
            op = {"op": "add_cell", "tool": "subset", "params": params, "after": cell_id, "offer": True,
                  "data_id": target.get("data_id") or notebooks.MAIN, "switch": list(switch or []),
                  **({"by": by} if by else {})}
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


def move_cutoff(notebook_id, cell_id, finding_id, value, *, run=True) -> dict:
    """Move one finding's cut-off for the whole Check quality step, and run it again.

    The step's `cutoffs` param holds it (`tools.quality_cutoffs`): MADs from each image's median, or for Isolated
    the fewest neighbors. `value` None puts the finding back on the step's strictness. The finding is marked
    `moved` on the review, so the rerun keeps its decision instead of asking again (its count moved on purpose).
    Returns `{value, view, queued}`."""
    from plexora.plugins.scimap.server import notebooks, tools

    document, cell, run_, work = _context(notebook_id, cell_id)
    ledger = ledger_for(notebook_id, document, cell, run_, work)
    finding = _finding(ledger, finding_id)
    move = (finding.get("measure") or {}).get("move")
    if not move:
        raise RunError("invalid_input", f"The cut-off of {finding['title']} cannot be moved here.")
    if value is not None:
        lo, hi = tools.CUTOFF_LIMITS["neighbors" if move["kind"] == "neighbors" else "mads"]
        try:
            value = int(round(float(value))) if move["kind"] == "neighbors" else round(float(value), 2)
        except (TypeError, ValueError):
            raise RunError("invalid_input", "The cut-off must be a number.") from None
        if not lo <= value <= hi:
            unit = "neighbors" if move["kind"] == "neighbors" else "MADs"
            raise RunError("invalid_input", f"The cut-off must be between {lo:g} and {hi:g} {unit}.")
        if move["kind"] == "mads" and abs(value - float(move.get("default") or 0)) < 1e-9:
            value = None  # the strictness's own: nothing to keep apart
        if move["kind"] == "neighbors" and value == int(move.get("default") or 1):
            value = None

    def change(doc):
        target = notebooks._find(doc, cell_id)  # noqa: SLF001
        params = dict(target.get("params") or {})
        cut = dict(params.get("cutoffs") or {}) if isinstance(params.get("cutoffs"), dict) else {}
        if value is None:
            cut.pop(finding_id, None)
        else:
            cut[finding_id] = value
        if cut:
            params["cutoffs"] = cut
        else:
            params.pop("cutoffs", None)
        target["params"] = params
        review = dict(target.get("review") or {})
        review["moved"] = {"from": run_.get("run_id"),
                           "ids": sorted(set((review.get("moved") or {}).get("ids") or []) | {finding_id})}
        target["review"] = review
    store.mutate(notebook_id, change)
    queued = notebooks.run_cell(notebook_id, cell_id) if run else None
    return {"value": value, "queued": queued, "view": notebooks.view(notebook_id)}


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
    """Each counted cell's flag for one finding (the cycles finding: lost before the cycle chosen, when the lost
    cells leave, and every cell of an image left out)."""
    if finding["id"] == qcfindings.CYCLES:
        through = qcledger.through_of(ledger, decisions or {})
        out = set(qcledger.out_of(ledger, decisions or {}))
        if qcledger.lost_of(decisions or {}):
            lost = arrays["last"] < (through if through is not None else -1)
        else:
            lost = np.zeros(len(arrays["last"]), dtype=bool)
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
    cut-offs are per image (pooled raw values would put one image's normal cells past another's cut-off).

    A finding whose cut-off the review can move (`measure.move`) also gets `move`: the cut-off now and the
    strictness's, the image's centre (to turn a value into MADs) and a fine histogram of the drawn axis, so the
    page counts what a dragged cut-off would flag before anything runs."""
    from plexora.plugins.scimap.server import notebooks, results

    document, cell, run, work = _context(notebook_id, cell_id)
    ledger, arrays = ledger_for(notebook_id, document, cell, run, work, arrays=True)
    finding = _finding(ledger, finding_id)
    measure = finding.get("measure")
    if not measure:
        return None
    if measure.get("kind") == "images":
        return _image_medians(work["path"], measure, ledger, (run.get("effective") or {}).get("checks") or {})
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
    move = dict(measure.get("move") or {}) or None
    side = measure.get("side")
    codes = arrays["codes"]
    if image is not None or len(names) == 1 or measure.get("same_scale") or (move and move.get("kind") == "neighbors"):
        # One image in its own units; or a cut-off that is one number for every image (the fewest neighbors, the
        # share of the panel bright), whose pooled raw values mislead no one.
        one = str(image) if image is not None else (str(names[0]) if len(names) == 1 else None)
        v, fl = (values[pick], flagged[pick]) if one is not None else (values, flagged)
        log = _use_log(v)
        low, high = cuts.get(one, (None, None)) if one is not None else cuts.get(str(names[0]), (None, None))
        body = _histogram(v, fl, log)
        body.update(scale="log" if log else "linear", relative=False, image=one, low=low, high=high,
                    axis=measure.get("title") or measure.get("column"))
        if move:
            move["axis"] = "raw"
            if move["kind"] == "mads" and one is not None:
                move["center"] = _center_of(measure, values, codes, names, ledger["images"].index(one))
            move["fine"] = _fine(np.log10(v) if log else v, log)
            move["always"] = int((~np.isfinite(v) & fl).sum())
    elif move and move.get("kind") == "mads":
        # Pooled, each cell in MADs from its own image's median on the scale the cut-off was drawn on: every image's
        # cut-off is then the same line, at the MADs the step used.
        z = _deviations(measure, values, codes, names)
        k = float(move["value"])
        body = _histogram(z, flagged, False)
        body.update(scale="linear", relative=True, image=None, unit="MADs from each image's median",
                    low=-k if side in ("low", "both") else None, high=k if side in ("high", "both") else None,
                    axis=measure.get("column"))
        move["axis"] = "mads"
        move["fine"] = _fine(z, False)
        move["always"] = int((~np.isfinite(z) & flagged).sum())
    else:
        # Relative to each image's median: log2 fold for positive values, else MADs.
        rel = np.full(len(values), np.nan)
        lows, highs = [], []
        positive = np.nanmin(values) > 0 if np.isfinite(values).any() else False
        for code, name in enumerate(names):
            rows = codes == code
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
    if move:
        move["side"] = side
        body["move"] = move
    body.update(side=side, finding=finding_id)
    return results.clean(body)


#: Bins of the fine histogram a dragged cut-off is counted on.
FINE = 1200


def _fine(t, log) -> dict:
    """A fine histogram of the drawn axis (`t`, already log10 when the axis is), to count cells past a cut-off."""
    finite = t[np.isfinite(t)]
    if not len(finite):
        return {"lo": 0.0, "hi": 1.0, "counts": [], "log": bool(log)}
    lo, hi = float(finite.min()), float(finite.max())
    if hi <= lo:
        hi = lo + 1.0
    counts, _ = np.histogram(finite, bins=FINE, range=(lo, hi))
    return {"lo": lo, "hi": hi, "counts": counts.tolist(), "log": bool(log)}


def _min_cells():
    from plexora.plugins.scimap.server.tools import MIN_IMAGE_CELLS

    return MIN_IMAGE_CELLS


def _scale_center(measure, values, rows):
    """`(scaled values, median, deviation, log)` of `rows` on the scale the step's cut-off was drawn on:
    `pp.filterCells`' (log1p for a size or a count) or, for crowding, `filterSpatialOutliers`' raw neighbors."""
    if measure.get("mads") is not None:
        mine = values[rows]
        median = float(np.median(mine)) if len(mine) else np.nan
        dev = 1.4826 * float(np.median(np.abs(mine - median))) if len(mine) else np.nan
        if not dev:
            dev = float(np.std(mine)) or 1.0
        return values, median, dev, False
    from scimappro.pp.filterCells import _center, _logged  # noqa: PLC0415 -- SCIMAP Pro's own maths, so the line is its

    log = bool(_logged(str(measure.get("column")), values))
    median, dev = _center(values[rows], log)
    scaled = np.log1p(np.maximum(values, 0)) if log else values
    return scaled, float(median), float(dev), log


def _groups_of(measure, codes, names):
    """Each image's rows, and the rows of the images too small to judge alone (pooled, as `pp.filterCells` does;
    crowding judges every image alone)."""
    sizes = np.bincount(codes, minlength=len(names))
    small = (sizes < _min_cells()) if measure.get("mads") is None else np.zeros(len(names), dtype=bool)
    return small


def _deviations(measure, values, codes, names):
    """Each cell's distance from its image's median, in that image's MADs, on the cut-off's own scale: a cell is
    flagged at k MADs exactly when it lies past k here."""
    small = _groups_of(measure, codes, names)
    z = np.full(len(values), np.nan)
    for code in range(len(names)):
        rows = codes == code
        if small[code] or not rows.any():
            continue
        scaled, median, dev, _log = _scale_center(measure, values, rows)
        z[rows] = (scaled[rows] - median) / dev
    pooled = small[codes]
    if pooled.any():
        together = pooled if np.isfinite(values[pooled]).sum() >= 3 else np.ones(len(values), dtype=bool)
        scaled, median, dev, _log = _scale_center(measure, values, together)
        z[pooled] = (scaled[pooled] - median) / dev
    return z


def _center_of(measure, values, codes, names, code) -> dict:
    """One image's centre on the cut-off's scale, to turn a value on its axis into MADs on the page."""
    small = _groups_of(measure, codes, names)
    rows = codes == code
    if small[code]:
        pooled = small[codes]
        rows = pooled if np.isfinite(values[pooled]).sum() >= 3 else np.ones(len(values), dtype=bool)
    _scaled, median, dev, log = _scale_center(measure, values, rows)
    return {"median": median, "dev": dev, "log": log}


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
        if fixed.get("high") is not None:
            high = float(fixed["high"])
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


def _image_medians(path, measure, ledger, checks=None) -> dict | None:
    """Images unlike the rest: each image's median of each measure, with the ones that failed as a whole, and per
    measure what it is (`measures`: its words, which way an image fails, the others' median and range), so the
    page can say why in numbers."""
    table = _cut_table(path, measure["groups"])
    if table is None or not len(table):
        return None
    checks = checks or {}
    rows = []
    for _, r in table.iterrows():
        rows.append({"image": str(r["group"]), "name": "transcripts" if r["name"] == "total_counts" else str(r["name"]),
                     "median": _finite(r["median"]), "fail": bool(r["groupFail"]), "pooled": bool(r["pooled"]),
                     "n": int(r["nCells"])})
    measures = []
    for name in dict.fromkeys(r["name"] for r in rows):
        mine = [r for r in rows if r["name"] == name]
        others = [r["median"] for r in mine if not r["fail"] and not r["pooled"] and r["median"] is not None]
        if name == checks.get("size"):
            title, side, what = "Cell size", "both", "median cell size"
        elif name == "transcripts":
            title, side, what = "Transcripts per cell", "below", "median transcripts per cell"
        elif name == checks.get("dna"):
            title, side, what = f"Nuclear stain ({name})", "below", f"median {name} (nuclear stain)"
        else:
            title, side, what = name, "both", f"median {name}"
        measures.append({"name": name, "title": title, "what": what, "side": side,
                         "center": float(np.median(others)) if others else None,
                         "low": float(min(others)) if others else None, "high": float(max(others)) if others else None,
                         "n_others": len(others)})
    return {"kind": "images", "rows": rows, "measures": measures, "mads": checks.get("image_mads"),
            "finding": "images"}
    return {"kind": "images", "rows": rows, "finding": "images"}


def _image_cells(notebook_id, cell_id, image):
    """One image's cells as the ledger counts them: the context, the ledger, its arrays and the image's pick."""
    document, cell, run, work = _context(notebook_id, cell_id)
    ledger, arrays = ledger_for(notebook_id, document, cell, run, work, arrays=True)
    if str(image) not in ledger["images"]:
        raise RunError("invalid_input", "That image is not in this run.")
    pick = arrays["codes"] == ledger["images"].index(str(image))
    return work, ledger, arrays, pick


def points(notebook_id, cell_id, image) -> bytes:
    """One image's cell positions for the review's zoomable map: x, y interleaved as little-endian float32, in
    the ledger's order of that image's cells (the order of `flags`). A position not measured is NaN."""
    from plexora.plugins.scimap.server import notebooks

    work, _ledger, arrays, pick = _image_cells(notebook_id, cell_id, image)
    rows = arrays["rows"][pick]
    x_name, y_name = _xy(work)
    with notebooks._reading(work["path"]):  # noqa: SLF001
        xs = _values(work["path"], {"column": x_name, "source": "obs"}, rows)
        ys = _values(work["path"], {"column": y_name, "source": "obs"}, rows)
    xy = np.empty(2 * len(rows), dtype="<f4")
    xy[0::2] = xs
    xy[1::2] = ys
    return xy.tobytes()


def flags(notebook_id, cell_id, finding_id, image, decisions=None) -> bytes:
    """One finding's flag for each of one image's cells, one byte each (1 flagged), in the order of `points`."""
    _work, ledger, arrays, pick = _image_cells(notebook_id, cell_id, image)
    lit = _flagged(ledger, arrays, _finding(ledger, finding_id), decisions)[pick]
    return lit.astype(np.uint8).tobytes()


def setting_values(notebook_id, cell_id, finding_id, image) -> bytes:
    """Each of one image's cells on a movable cut-off's own scale, as little-endian float32 in the order of
    `points`: MADs from its image's median for a cut-off in MADs, the neighbors counted for the fewest neighbors.
    The page flags a cell at a dragged setting k exactly as the step would (past -k or k; fewer than k), so the map
    follows the slider with nothing run. NaN: a cell with no value, flagged or not as the run left it."""
    from plexora.plugins.scimap.server import notebooks

    document, cell, run, work = _context(notebook_id, cell_id)
    ledger, arrays = ledger_for(notebook_id, document, cell, run, work, arrays=True)
    finding = _finding(ledger, finding_id)
    measure = finding.get("measure") or {}
    move = measure.get("move") or {}
    if move.get("kind") not in ("mads", "neighbors"):
        raise RunError("invalid_input", "This finding's cut-off cannot be moved.")
    if str(image) not in ledger["images"]:
        raise RunError("invalid_input", "That image is not in this run.")
    names = np.asarray(ledger["images"])
    codes = arrays["codes"]
    pick = codes == ledger["images"].index(str(image))
    with notebooks._reading(work["path"]):  # noqa: SLF001
        values = _values(work["path"], measure, arrays["rows"])
    # MADs need every image: the ones too small to judge alone are pooled, as the step pools them.
    scale = _deviations(measure, values, codes, names) if move["kind"] == "mads" else values
    return np.asarray(scale[pick], dtype="<f4").tobytes()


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
