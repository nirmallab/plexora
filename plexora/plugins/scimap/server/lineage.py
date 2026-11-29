"""Lineage: what a step read, what it made, and when its result is out of date.

The one seam for staleness (proposal A0, ARCHITECTURE-R2-05). Every place
that reads or writes a step's stored `stale` mark, works out which steps read
a column, or decides whether two runs are the same, asks this module. Later
work changes the inside of these functions (typed read tokens, derived
state); the callers and the wire stay as they are: `cell["stale"]` keeps its
shape (`reason`, `at`, optional `input`) and the state words stay
"done" / "outdated".

Today's rule, unchanged: a step reads its inputs and the column its plot is
coloured by; a run makes its label (and, for Regions, each column it
writes); a rerun, a delete or a version made current marks every finished
step that read what changed.
"""

from __future__ import annotations

import hashlib
import json
import time

#: A legacy run (made before the notebook's schema recorded lineage) carries
#: this under `run["lineage"]`. Nothing reads it yet; derived state will show
#: such a run as "Not verified" rather than guess.
LEGACY = {"recorded": False}

_PER_COLUMN = object()


# -- the stored mark ---------------------------------------------------------------


def stale(cell) -> dict | None:
    """The stored out-of-date mark of a step, or None."""
    return (cell or {}).get("stale") or None


def is_done(cell) -> bool:
    return ((cell or {}).get("run") or {}).get("status") == "done"


def state(cell) -> str:
    """The state of a step whose run is done, from its stored mark alone."""
    return "outdated" if stale(cell) else "done"


def done_state(cell, *causes) -> tuple:
    """`(state, stale)` of a step whose run is done: its stored mark, else
    the first of `causes` that reports a change. Each cause is a callable
    returning a stale dict (`reason`, ...) or None, asked only while the
    step still reads done. Nothing derived is stored."""
    if stale(cell):
        return "outdated", stale(cell)
    for cause in causes:
        found = cause()
        if found:
            return "outdated", found
    return "done", None


def mark(cell, reason, input=None, at=None) -> None:  # noqa: A002 - the wire key is `input`
    """Mark a step out of date, with the reason (and the column, if one)."""
    entry = {"reason": reason, "at": time.time() if at is None else at}
    if input is not None:
        entry["input"] = input
    cell["stale"] = entry


def clear(cell) -> None:
    cell["stale"] = None


def unmark(cells, reason) -> None:
    """Clear the mark on every step marked for exactly `reason` (an undone delete)."""
    for cell in cells:
        if (stale(cell) or {}).get("reason") == reason:
            clear(cell)


def mark_done(cells, reason) -> list:
    """Mark each finished step in `cells` out of date. Returns those marked."""
    hit = [cell for cell in cells if is_done(cell)]
    for cell in hit:
        mark(cell, reason)
    return hit


# -- reads and writes --------------------------------------------------------------


def columns_made(run) -> set:
    """The columns a run's result is: its label, and for Regions from the
    viewer each column it writes (`ROI`, `ROI_name`, `ROI_qc`)."""
    effective = (run or {}).get("effective") or {}
    made = {effective.get("label")} - {None}
    if (run or {}).get("tool") == "regions" or effective.get("regions"):
        made |= {str(s).partition(":")[2] for s in (run or {}).get("outputs") or [] if str(s).startswith("obs:")}
        made |= {str(s).partition(":")[2] for s in effective.get("writes_columns") or []}
    return made


def reads(cell) -> set:
    """The columns a step's current run read: its inputs, and the column its plot is colored by."""
    effective = (cell.get("run") or {}).get("effective") or {}
    out = set((effective.get("inputs") or {}).values())
    out.add((effective.get("display") or {}).get("color"))
    return out


def _columns(columns) -> list:
    if columns is None:
        return []
    if isinstance(columns, str):
        columns = [columns]
    return sorted({c for c in columns if c})


def readers(document, columns, skip=None) -> list:
    """The steps that go out of date when any of `columns` changes: every
    done step that read one (`skip`, the step that made it, aside). The one
    reader rule, for a delete, a rerun, a version made current and the
    sample metadata alike. In document order, each step once."""
    wanted = set(_columns(columns))
    if not wanted:
        return []
    return [cell for cell in document["cells"]
            if cell["id"] != skip and is_done(cell) and wanted & reads(cell)]


def mark_readers(document, columns, reason, skip=None, input=_PER_COLUMN) -> list:  # noqa: A002
    """Mark the readers of `columns` out of date. Each mark names the column
    that hit it (the last one, in sorted order), unless `input` is given
    (None: no column). Returns the steps marked, each once."""
    hit = []
    for column in _columns(columns):
        for cell in readers(document, column, skip=skip):
            mark(cell, reason, input=column if input is _PER_COLUMN else input)
            if cell not in hit:
                hit.append(cell)
    return hit


def after_run(document, cell, run, previous, name) -> None:
    """What a finished run outdates. `previous` is the run it replaced and
    `name` the step's display name. The step's own mark is the caller's
    to clear, first."""
    if cell["tool"] == "prepare":
        mark_done([c for c in document["cells"] if c["id"] != cell["id"]], "The data was prepared again.")
    elif run.get("auto"):
        # Following the viewer: the columns are new, the version is not.
        mark_readers(document, columns_made(run), "The regions changed in the viewer.", skip=cell["id"])
    else:
        label = (run.get("effective") or {}).get("label")
        same = run.get("result_of") and run.get("result_of") == previous.get("result_of", previous.get("run_id"))
        if label and previous.get("status") == "done" and not same:
            stamp = time.strftime("%H:%M", time.localtime(run["finished_at"]))
            mark_readers(document, columns_made(run) | {label}, f"{name} was rerun at {stamp}.", skip=cell["id"])


def after_make_current(document, cell, run, previous, name) -> None:
    """A kept version became current: what read its column (or the column it
    replaced) is out of date."""
    clear(cell)
    label = (run.get("effective") or {}).get("label")
    old_label = (previous.get("effective") or {}).get("label")
    mark_readers(document, {label, old_label}, f"{name} v{run['version']} was made current.",
                 skip=cell["id"], input=label)


def dependents(document) -> dict:
    """`{cell_id: {"direct": [...], "later": [...]}}`: the steps a rerun of
    each step marks out of date (`direct`, by the same rule `after_run`
    applies), and those that read them in turn (`later`), which go out of
    date when they are rerun. Steps no rerun would touch are left out."""
    direct = {}
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        if run.get("status") != "done":
            continue
        if cell.get("tool") == "prepare":
            # Preparing again outdates every other step with a result.
            hit = [c["id"] for c in document["cells"] if c["id"] != cell["id"] and is_done(c)]
        else:
            hit = []
            for column in sorted(columns_made(run)):
                hit += [c["id"] for c in readers(document, column, skip=cell["id"]) if c["id"] not in hit]
        if hit:
            direct[cell["id"]] = hit
    out = {}
    for cell_id, first in direct.items():
        seen, later, todo = {cell_id, *first}, [], list(first)
        while todo:
            for nxt in direct.get(todo.pop(0), []):
                if nxt not in seen:
                    seen.add(nxt)
                    later.append(nxt)
                    todo.append(nxt)
        out[cell_id] = {"direct": first, "later": later}
    return out


# -- producers and identity ----------------------------------------------------------


def producer(document, label):
    """The step whose current result is the column `label`, and that run."""
    for cell in document["cells"]:
        run = cell.get("run") or {}
        if run.get("status") == "done" and (run.get("effective") or {}).get("label") == label:
            return cell, run
    return None, None


def prepare_run(document) -> dict:
    for cell in document["cells"]:
        if cell["tool"] == "prepare" and is_done(cell):
            return cell["run"]
    return {}


def input_versions(document, effective) -> dict:
    """`{column: run}` for each column the call reads: the run behind it now."""
    return {name: producer(document, name)[1] for name in sorted(set((effective.get("inputs") or {}).values()))}


def identity(document, effective, *, prepared, facets) -> str:
    """What makes two runs the same: the call, and exactly which results it
    read (the prepared data, and the version behind each input column).
    `prepared` is the Prepare run, `facets` the data facets the answer
    depends on beyond its call ({} when none)."""
    inputs = {name: (run or {}).get("result_of") or (run or {}).get("run_id")
              for name, run in input_versions(document, effective).items()}
    body = {"key": effective.get("key"), "kwargs": effective.get("kwargs"), "inputs": inputs,
            "advanced": effective.get("advanced"), "before": effective.get("before") or None,
            "after": effective.get("after") or None,
            "gates": effective.get("gates"),
            "regions": (effective.get("regions") or {}).get("fingerprint"),
            **({"qc": (effective.get("checks") or {}).get("qc_revision")}
               if (effective.get("checks") or {}).get("qc_revision") else {}),
            **({"facets": facets} if facets else {}),
            "data": (prepared or {}).get("run_id")}
    return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def same_identity(runs, record) -> list:
    """The kept runs with `record`'s identity (itself aside), oldest first."""
    return [r for r in runs if r.get("status") == "done" and r.get("identity") == record["identity"]
            and r["run_id"] != record["run_id"]]


def holds(cell, match) -> bool:
    """Whether the working file already holds `match`: it is the step's
    current, finished, unmarked run."""
    current = cell.get("run") or {}
    return match is not None and not stale(cell) and current.get("status") == "done"


# -- migration ---------------------------------------------------------------------


def _v1_to_v2(document) -> None:
    """Schema 2 records lineage. A run made before it is tagged as such, so
    later work can tell "made before lineage was tracked" from "changed"."""
    for cell in document.get("cells") or []:
        run = cell.get("run")
        for each in (run, (run or {}).get("previous")):
            if isinstance(each, dict) and each.get("status") == "done" and "lineage" not in each:
                each["lineage"] = dict(LEGACY)


#: `{from_version: step}`: each step brings a document up one schema version.
MIGRATIONS = {1: _v1_to_v2}


def migrate(document) -> dict:
    """Bring an older notebook up to today's schema, in place. A document
    with no schema is version 1; one newer than this code is left alone."""
    from plexora.plugins.scimap.server import store

    try:
        version = int(document.get("schema") or 1)
    except (TypeError, ValueError):
        version = 1
    while version < store.SCHEMA_VERSION and version in MIGRATIONS:
        MIGRATIONS[version](document)
        version += 1
    if version > int(document.get("schema") or 1):
        document["schema"] = version
    return document
