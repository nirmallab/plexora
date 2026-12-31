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

#: The notebook's own data object (notebooks.MAIN).
MAIN = "main"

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


def summary_step(run) -> bool:
    """Whether a run is a summary drawn from its inputs at every view (Cell
    composition, Marker expression: no call of its own, so no result in the
    file): it makes nothing, and its stored label was the column it read."""
    effective = (run or {}).get("effective") or {}
    return effective.get("key") is None and bool(effective.get("inputs"))


def label_of(run):
    """The name a run's result is stored under, or None. A summary step's
    label was the column it read: never a product of it (ARCHITECTURE-R5-08,
    QA-STATE-10), so producer() and dependents() do not name it."""
    effective = (run or {}).get("effective") or {}
    label = effective.get("label")
    if label and summary_step(run) and label in set((effective.get("inputs") or {}).values()):
        return None
    return label


def columns_made(run) -> set:
    """The columns a run's result is: its label, and for Regions from the
    viewer each column it writes (`ROI`, `ROI_name`, `ROI_qc`)."""
    effective = (run or {}).get("effective") or {}
    made = {label_of(run)} - {None}
    if (run or {}).get("tool") == "regions" or effective.get("regions"):
        made |= {str(s).partition(":")[2] for s in (run or {}).get("outputs") or [] if str(s).startswith("obs:")}
        made |= {str(s).partition(":")[2] for s in effective.get("writes_columns") or []}
    elif effective.get("writes_columns"):
        # A Python step (pystep.py): every column its script left, of which its label is the first.
        made |= {str(s).partition(":")[2] for s in effective["writes_columns"] if str(s).startswith("obs:")}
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


def readers(document, columns, skip=None, data_id=None) -> list:
    """The steps that go out of date when any of `columns` changes: every
    done step that read one (`skip`, the step that made it, aside). The one
    reader rule, for a delete, a rerun, a version made current and the
    sample metadata alike. In document order, each step once. With
    `data_id`, only the steps on that data object."""
    wanted = set(_columns(columns))
    if not wanted:
        return []
    return [cell for cell in document["cells"]
            if cell["id"] != skip and is_done(cell) and wanted & reads(cell)
            and (data_id is None or (cell.get("data_id") or MAIN) == data_id)]


def mark_readers(document, columns, reason, skip=None, input=_PER_COLUMN, data_id=None,  # noqa: A002
                 untracked=False) -> list:
    """Mark the readers of `columns` out of date. Each mark names the column
    that hit it (the last one, in sorted order), unless `input` is given
    (None: no column). `untracked`: leave out the steps whose read tokens
    already show the change (`tracked`). Returns the steps marked, each once."""
    hit = []
    for column in _columns(columns):
        for cell in readers(document, column, skip=skip, data_id=data_id):
            if untracked and tracked(cell):
                continue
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
        # A reader with read tokens sees the new content stamp itself.
        mark_readers(document, columns_made(run), "The ROIs changed in the viewer.", skip=cell["id"],
                     untracked=True)
    else:
        label = label_of(run)
        # A failed attempt between two good runs replaced nothing: what this run replaced is the result shown.
        previous = shown_run({"run": previous}) or previous or {}
        same = run.get("result_of") and run.get("result_of") == previous.get("result_of", previous.get("run_id"))
        if (label or columns_made(previous)) and previous.get("status") == "done" and not same:
            stamp = time.strftime("%H:%M", time.localtime(run["finished_at"]))
            # Only readers on this step's data object (ARCHITECTURE-R2-01);
            # those with read tokens derive it from the content stamps, a
            # reuse included: a kept version goes back through the bridge with
            # the stamps it wrote (WP07), so a reader whose input is back to
            # what it read is Done again (ARCHITECTURE-R5-04).
            gone = columns_made(previous) if cell["tool"] == "python" else set()  # a column this run no longer makes
            mark_readers(document, columns_made(run) | gone | {label}, f"{name} was rerun at {stamp}.", skip=cell["id"],
                         data_id=None if cell["tool"] == "regions" else cell.get("data_id") or MAIN,
                         untracked=True)


def after_make_current(document, cell, run, previous, name) -> None:
    """A kept version became current: what read its column (or the column it
    replaced) is out of date -- by its tokens when it has them (the restore
    puts back the version's own stamps, so a reader of that version is Done
    again, ARCHITECTURE-R5-04); a reader without tokens is marked."""
    clear(cell)
    label = label_of(run)
    old_label = label_of(previous)
    several = columns_made(run) | columns_made(previous) if cell["tool"] == "python" else set()
    mark_readers(document, {label, old_label} | several, f"{name} v{run['version']} was made current.",
                 skip=cell["id"], input=label, untracked=True)


def dependents(document) -> dict:
    """`{cell_id: {"direct": [...], "later": [...]}}`: the steps a rerun of
    each step marks out of date (`direct`, by the same rule `after_run`
    applies), and those that read them in turn (`later`), which go out of
    date when they are rerun. Steps no rerun would touch are left out."""
    direct = {}
    for cell in document.get("cells") or []:
        # A step whose last attempt failed still shows (and its readers still read) its earlier result.
        run = shown_run(cell)
        if not run:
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


def producer(document, label, data_id=None):
    """The step whose current result is the column `label`, and that run.

    With `data_id`, a step on that data object comes first; a step on other
    data (the file a subset was cut from) only when none there made it
    (ARCHITECTURE-R2-01: names are not unique across data objects)."""
    found = []
    for cell in document["cells"]:
        # The result on show: a failed or cancelled rerun leaves it in the
        # file, so it still produces its column (ARCHITECTURE-R5-02).
        run = shown_run(cell) or {}
        if label and run.get("status") == "done" and (label_of(run) == label or (
                cell.get("tool") == "python" and label in columns_made(run))):
            if data_id is None or (cell.get("data_id") or MAIN) == data_id:
                return cell, run
            found.append((cell, run))
    return found[0] if found else (None, None)


def prepare_run(document) -> dict:
    for cell in document["cells"]:
        if cell["tool"] == "prepare" and is_done(cell):
            return cell["run"]
    return {}


def input_versions(document, effective, data_id=None) -> dict:
    """`{column: run}` for each column the call reads: the run behind it now."""
    return {name: producer(document, name, data_id)[1]
            for name in sorted(set((effective.get("inputs") or {}).values()))}


def identity(document, effective, *, prepared, facets, data_id=None) -> str:
    """What makes two runs the same: the call, and exactly which results it
    read (the prepared data, and the version behind each input column).
    `prepared` is the Prepare run, `facets` the data facets the answer
    depends on beyond its call ({} when none). A step on other data than the
    main file names it (ARCHITECTURE-R2-01); on the main file the identity is
    the one it always was."""
    inputs = {name: (run or {}).get("result_of") or (run or {}).get("run_id")
              for name, run in input_versions(document, effective, data_id).items()}
    body = {"key": effective.get("key"), "kwargs": effective.get("kwargs"), "inputs": inputs,
            "advanced": effective.get("advanced"), "before": effective.get("before") or None,
            # Not Clustering's courtesy ranking for Find markers (`tools.cluster_name_calls`, role "markers"): made
            # only while no Find markers step holds its name, it is no part of the clustering's answer.
            "after": [c for c in effective.get("after") or () if c.get("role") != "markers"] or None,
            "gates": effective.get("gates"),
            "regions": (effective.get("regions") or {}).get("fingerprint"),
            **({"qc": (effective.get("checks") or {}).get("qc_revision")}
               if (effective.get("checks") or {}).get("qc_revision") else {}),
            **({"facets": facets} if facets else {}),
            **({"data_id": data_id} if data_id not in (None, MAIN) else {}),
            "data": (prepared or {}).get("run_id")}
    return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def same_identity(runs, record, document=None, sections_of=None) -> list:
    """The kept runs with `record`'s identity (itself aside), oldest first.

    With `document`, a run counts only when what it read is still what is
    in the file (`same_inputs`): the call alone is not the answer when the
    graph, a layer or an input column it read changed since (QA-R5-01,
    ARCHITECTURE-R5-01)."""
    found = [r for r in runs if r.get("status") == "done" and r.get("identity") == record["identity"]
             and r["run_id"] != record["run_id"]]
    if document is None:
        return found
    return [r for r in found if same_inputs(r, document, sections_of)]


def _result_of(cell) -> str | None:
    run = shown_run(cell) or {}
    return run.get("result_of") or run.get("run_id")


def read_values(run, document, sections_of=None, now=False) -> dict | None:
    """`{section: value}` of every read token a run recorded (obs columns,
    obsm, obsp, layers, uns, X): the content stamp it read (`now=False`) or
    the section's stamp in the file now; a token with no stamp counts by its
    producer's result. None when the run recorded no reads to check, or the
    stamps cannot be read."""
    lin = (run or {}).get("lineage") or {}
    if not (lin.get("recorded") and lin.get("file")):
        return None
    sections = (sections_of or workspace_sections)(lin["file"]) if now else {}
    if sections is None:
        return None
    out = {}
    for token in lin.get("reads") or []:
        sec = _sec(token)
        if token.get("stamp"):
            out[sec] = (sections.get(sec) or {}).get("stamp") if now else token["stamp"]
        elif token.get("producer"):
            out[sec] = _result_of(_by_id(document, token["producer"])) if now else token.get("result_of")
    return out


def inputs_identity(run, document, sections_of=None, now=False) -> str | None:
    """The hash of a run's read tokens (`read_values`): two runs with one
    call read the same results exactly when these match."""
    values = read_values(run, document, sections_of, now=now)
    if values is None:
        return None
    return hashlib.sha1(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def same_inputs(run, document, sections_of=None) -> bool:
    """Whether everything a kept run read is still what the file holds
    (its tokens' stamps, or their producers' results). A run that recorded
    no reads cannot say, and is never reused."""
    then = inputs_identity(run, document, sections_of)
    return then is not None and then == inputs_identity(run, document, sections_of, now=True)


def holds(cell, match) -> bool:
    """Whether the working file already holds `match`: it is the step's
    current, finished, unmarked run."""
    current = cell.get("run") or {}
    return match is not None and not stale(cell) and current.get("status") == "done"


# -- recorded reads and tokens (proposal A2) -------------------------------------------
#
# A finished run stores `run["lineage"]`:
#   {recorded: True, file, data, source, reads: [token], writes: [token]}
# `file` is the spatialbridge workspace of the working file, `data` the
# notebook's data object. A token is `{slot, name, stamp, producer,
# result_of}`: the key `(file, data, slot, name)`, the bridge's content stamp
# of that section when the run finished, and the step (and the result) that
# made it. Reads come from what SCIMAP Pro recorded at run time (its ledger,
# `catalog.dataset.lineage`), else from what it predicts for the call (`catalog.dataset.reads`),
# plus the columns the step was given. Writes come from the adapter's
# `written` sections and the ledger, never from the form.
#
# The state of a step is derived from these on every view: a token whose
# section stamp moved is Out of date, a slot that is gone Needs fixing, and a
# producer that now writes another name offers Switch / Keep. Keep stores the
# stamps the person accepted (`cell["accepted"]`). A content stamp does not
# move on a reuse or an identical rerun, so those outdate nothing; it does
# move when Regions rewrite their columns under the same run.

#: Slot kinds as the bridge names its sections.
_KINDS = {"layer": "layers", "layers": "layers", "obs": "obs", "obsm": "obsm", "obsp": "obsp", "uns": "uns",
          "var": "var", "varm": "varm", "X": "X"}

#: Sections every SCIMAP Pro call reads in passing; never a token.
_PASSING = ("uns:scimappro", "uns:spatialbridge", "uns:plexora_analysis")


def section(slot) -> str | None:
    """A slot in the bridge's spelling: `layer:raw` -> `layers:raw`,
    `~obsp:distances` -> `obsp:distances`, `X` stays. None for anything else."""
    text = str(slot or "").lstrip("~")
    if text == "X":
        return "X"
    kind, _, name = text.partition(":")
    kind = _KINDS.get(kind)
    if not kind or not name or "{" in name:
        return None
    if kind == "var":
        return "var"
    return f"{kind}:{name}"


def _split(sec):
    kind, _, name = sec.partition(":")
    return kind, name or kind


def _sec(token) -> str:
    """A token's bridge section (`X` and `var` have no name of their own)."""
    return token["slot"] if token["slot"] in ("X", "var") else f"{token['slot']}:{token['name']}"


def key(file, data, slot, name) -> str:
    """The one key of a slot: `(file, data, slot, name)` (ARCHITECTURE-R2-01)."""
    return f"{file or '-'}|{data or MAIN}|{slot}:{name}"


def token_key(lin, token) -> str:
    return key(lin.get("file"), lin.get("data"), token["slot"], token["name"])


def tracked(cell) -> bool:
    """Whether a step's shown result carries read tokens the view can check."""
    lin = (shown_run(cell) or {}).get("lineage") or {}
    return bool(lin.get("recorded") and lin.get("file"))


def shown_run(cell) -> dict | None:
    """The run whose result a step shows: its current one when done, else
    the done result a failed or cancelled rerun kept."""
    run = (cell or {}).get("run") or {}
    if run.get("status") == "done":
        return run
    previous = run.get("previous") or {}
    return previous if previous.get("status") == "done" else None


def workspace_sections(file) -> dict | None:
    """`{section: {stamp, writer, revision, execution_id}}` of a bridge
    workspace: one JSON read, no file opened. None when there is none."""
    if not file:
        return None
    try:
        from spatialbridge import workspace as _workspace

        return dict(_record(file).get("sections") or {})
    except Exception:  # noqa: BLE001 -- no bridge, no workspace: nothing derived
        return None


def workspace_pending(file) -> dict:
    """`{run_id: record}` of the steps writing into a bridge workspace, or
    that died writing (commit.py): one JSON read. Empty when there is none."""
    if not file:
        return {}
    try:
        return dict(_record(file).get("plexora_writing") or {})
    except Exception:  # noqa: BLE001
        return {}


def _record(file) -> dict:
    from spatialbridge import workspace as _workspace

    found = _workspace.open_workspace(file)
    mtime = found.path.stat().st_mtime_ns
    cached = _SECTIONS.get(file)
    if cached and cached[0] == mtime:
        return cached[1]
    data = found.read()
    _SECTIONS[file] = (mtime, data)
    return data


#: `{workspace id: (mtime_ns of workspace.json, record)}`: a view reads each once.
_SECTIONS: dict = {}


def _ledger_reads(path, call, ran):
    """`(reads, writes, source)` of one call, in bridge sections."""
    reads_, writes, source = set(), set(), "predicted"
    try:
        from scimappro.catalog import dataset as _dataset
    except Exception:  # noqa: BLE001
        _dataset = None
    label = call.get("label")
    record = None
    if _dataset is not None and label and callable(getattr(_dataset, "lineage", None)):
        try:
            record = _dataset.lineage(str(path), label)
        except Exception:  # noqa: BLE001 -- no ledger record: predicted
            record = None
    if record and record.get("readsRecorded") and record.get("function") == call.get("key"):
        source = "ledger"
        reads_ |= {section(s) for s in record.get("reads") or []}
        writes |= {section(w.get("spec") or w.get("key")) for w in record.get("writes") or []}
        writes |= {section(w.get("spec")) for w in record.get("alsoWrote") or []}
    elif _dataset is not None and callable(getattr(_dataset, "reads", None)) and call.get("key"):
        try:
            said = _dataset.reads(call["key"], str(path), call.get("kwargs") or {})
            reads_ |= {section(s) for s in said.get("reads") or []}
            writes |= {section(s) for s in said.get("writes") or []}
            writes |= {section(s) for s in said.get("may_write") or []}
        except Exception:  # noqa: BLE001 -- a call SCIMAP Pro cannot describe reads nothing recorded
            pass
    writes |= {section(s) for s in (ran or {}).get("written") or []}
    writes |= {section(s) for s in call.get("writes") or []}
    return reads_ - {None}, writes - {None}, source


def _producer_of(document, sec, data_id, skip):
    """The step whose current result wrote `sec` on this data: by its
    recorded writes, else (a column) by its label."""
    for cell in document.get("cells") or []:
        if cell["id"] == skip or (cell.get("data_id") or MAIN) != data_id:
            continue
        lin = (shown_run(cell) or {}).get("lineage") or {}
        if any(_sec(t) == sec for t in lin.get("writes") or []):
            return cell
    kind, name = _split(sec)
    if kind == "obs":
        found, _run = producer(document, name, data_id)
        if found is not None and found["id"] != skip:
            return found
    if kind in ("layers", "obsm", "obsp", "X"):
        for cell in document.get("cells") or []:
            if cell.get("tool") == "prepare" and is_done(cell):
                return cell
    return None


def record(document, cell, effective, work, calls, file=None) -> dict:
    """`run["lineage"]` for a run that just finished. `calls` is
    `[(call, ran)]` in the order made: each call `{key, kwargs, label,
    writes}` and what the adapter returned."""
    data_id = cell.get("data_id") or MAIN
    path = (work or {}).get("path")
    reads_, writes, sources = [], set(), set()
    for call, ran in calls:
        got, wrote, source = _ledger_reads(path, call, ran) if path else (set(), set(), "none")
        sources.add(source)
        # A slot an earlier call of this step wrote is the step's own work.
        reads_ += [s for s in sorted(got) if s not in writes and s not in reads_]
        writes |= wrote
        file = file or (ran or {}).get("workspace")
    for column in sorted(set((effective.get("inputs") or {}).values())
                         | {(effective.get("display") or {}).get("color")} - {None}):
        if f"obs:{column}" not in reads_:
            reads_.append(f"obs:{column}")
    # The tables of other steps a Custom plot was drawn from (plotstep.plan).
    reads_ += [s for s in effective.get("reads_sections") or () if s not in reads_]
    # Prepare's own bookkeeping columns are nobody's input, though a call that scans every column lists them.
    reads_ = [s for s in reads_ if s not in _PASSING and not s.startswith("obs:plexora_")]
    sections_now = workspace_sections(file) or {}
    stamp = lambda sec: (sections_now.get(sec) or {}).get("stamp")  # noqa: E731

    def token(sec, producer_cell=None):
        kind, name = _split(sec)
        out = {"slot": kind, "name": name, "stamp": stamp(sec)}
        if producer_cell is not None:
            out["producer"] = producer_cell["id"]
            run = producer_cell.get("run") or {}
            out["result_of"] = run.get("result_of") or run.get("run_id")
        return out

    if sections_now:
        # A key SCIMAP Pro looked for and did not find (`obsm:auto`, a graph
        # it then built under another name) was not read.
        reads_ = [s for s in reads_ if stamp(s) is not None]
    return {"recorded": True, "file": file, "data": data_id,
            "source": "ledger" if sources == {"ledger"} else "predicted" if "predicted" in sources else "none",
            "reads": [token(s, _producer_of(document, s, data_id, cell["id"])) for s in reads_],
            # Only what is in the file now: a declared output the call did
            # not write (SCIMAP Pro predicts more than it makes) is no write.
            "writes": [token(s) for s in sorted(writes - set(_PASSING))
                       if not sections_now or stamp(s) is not None]}


def _present(work) -> dict:
    """What the data object holds now, per kind it lists (no X; obsp only
    when the listing names it)."""
    work = work or {}
    out = {"obs": {c.get("name") for c in work.get("columns") or []},
           "layers": set(work.get("layers") or []), "obsm": set(work.get("obsm") or []),
           "uns": set(work.get("uns") or [])}
    if "obsp" in work:
        out["obsp"] = set(work.get("obsp") or [])
    return out


def _gone(token, present, sections) -> bool:
    held = present.get(token["slot"])
    if held is not None and present.get("obs"):
        if token["slot"] == "layers" and not held:
            return False  # an older listing names no layers: unknown, not gone
        return token["name"] not in held
    # The bridge drops a section a commit found gone, and an observed one
    # keeps its record with no stamp.
    return bool(sections is not None and token.get("stamp") and not (sections.get(_sec(token)) or {}).get("stamp"))


#: The kinds of output that are a step's result as much as its column: an
#: embedding, a graph, a layer. One that is gone is "no longer in the data"
#: (QA-R5-06: another notebook's Prepare left PCA & neighbors and UMAP Done).
_HELD = ("obs", "obsm", "obsp", "layers")


def _gone_results(run, present, sections) -> list:
    """The run's write tokens that are its result (its label columns, every
    embedding, graph and layer it wrote) and are no longer in the data."""
    lin = (run or {}).get("lineage") or {}
    made = columns_made(run)
    return [t for t in lin.get("writes") or []
            if t["slot"] in _HELD and (t["slot"] != "obs" or t["name"] in made) and _gone(t, present, sections)]


def _name_of(cell):
    from plexora.plugins.scimap.server import tools

    from plexora.plugins.scimap.server import pseudo

    tool = (cell or {}).get("tool")
    return (tools.TOOLS.get(tool) or pseudo.TOOLS.get(tool) or {}).get("name") or "A step"


def _by_id(document, cell_id):
    return next((c for c in document.get("cells") or [] if c["id"] == cell_id), None)


def _writes_of(cell) -> dict:
    run = shown_run(cell)
    lin = (run or {}).get("lineage") or {}
    return {_sec(t): t.get("stamp") for t in lin.get("writes") or []} \
        if run is not None and lin.get("recorded") else {}


def _cause(document, lin, token, current, data_id, record=None):
    """Why a read token no longer matches, in the words the stored marks used."""
    sec = _sec(token)
    if (record or {}).get("writer") == "external":
        # Seen by observe(): a script or another program wrote the file, never
        # a notebook (ARCHITECTURE-R5-05, QA-R5-05).
        return f"{token['name']} was changed outside Plexora."
    owner = _by_id(document, token.get("producer"))
    candidates = ([owner] if owner else []) + [c for c in document.get("cells") or []
                                               if c is not owner and (c.get("data_id") or MAIN) == data_id]
    for cell in candidates:
        if _writes_of(cell).get(sec) == current:
            run = shown_run(cell)
            if run.get("auto"):
                return "The ROIs changed in the viewer."
            at = time.strftime("%H:%M", time.localtime(run.get("finished_at") or time.time()))
            if cell is owner:
                return f"{_name_of(cell)} was rerun at {at}."
            return f"{_name_of(cell)} rewrote {token['name']} at {at}."
    return f"{token['name']} changed since this ran."


def derive(cell, document, work, sections_of=None) -> dict | None:
    """The derived state of a step's shown result, from its tokens:
    `{state, cause, input?, switch?, fix?}` with state `done`, `outdated`,
    `needs_fixing` or `not_verified` (made before reads were recorded).
    None when nothing can be derived (no run, no bridge)."""
    run = shown_run(cell)
    if run is None:
        return None
    lin = run.get("lineage")
    if not isinstance(lin, dict):
        return None
    if not lin.get("recorded"):
        if lin.get("overwritten"):
            # Found on the notebook's first open (recheck_legacy): another
            # step wrote over this result before Plexora tracked writes, or
            # the stored result names groups its column does not hold
            # (ARCHITECTURE-R5-06, UX-R5-20). Only a run puts it right.
            return {"state": "needs_fixing", "cause": OVERWRITTEN, "fix": (cell or {}).get("id"),
                    "keep": False, "legacy": True}
        return {"state": "not_verified", "cause": "Made before Plexora recorded what each step read."}
    if not lin.get("file"):
        return None
    sections = (sections_of or workspace_sections)(lin["file"])
    if sections is None:
        return None
    present = _present(work)
    accepted = (cell or {}).get("accepted") or {}
    data_id = lin.get("data") or MAIN
    made = columns_made(run)
    pending = workspace_pending(lin["file"]) if sections_of is None else {}
    stuck = interrupted(cell, lin, {k: v for k, v in pending.items() if k != run.get("run_id")})
    if stuck:
        return stuck
    for token in _gone_results(run, present, sections):
        return {"state": "needs_fixing", "cause": f"Its result {token['name']} is no longer in the data.",
                "fix": cell.get("id")}
    from plexora.plugins.scimap.server import commit

    writing_now = any(r.get("cell") == (cell or {}).get("id") and commit.alive(r) for r in pending.values())
    for found in [] if writing_now else moved(run, document, lambda _file: sections):
        # The file no longer holds this run's result (ARCHITECTURE-03): Keep
        # cannot accept that, only a kept version made current or a rerun.
        out = {"state": "needs_fixing", "cause": f"Its result {found['name']} was changed by {found['by']}.",
               "fix": cell.get("id"), "not_in_file": True}
        other = _other_notebook(sections.get(found["section"]), document)
        if other:
            out["elsewhere"] = other
        return out
    for token in lin.get("reads") or []:
        if token.get("stamp") and _gone(token, present, sections):
            return {"state": "needs_fixing", "input": token["name"],
                    "cause": f"It reads {token['name']}, which is no longer in the data.",
                    "fix": token.get("producer")}
    for token in lin.get("reads") or []:
        owner = _by_id(document, token.get("producer"))
        slot = token["slot"]
        if slot not in ("obs", "uns") or owner is None or accepted.get("pin:" + token_key(lin, token)):
            continue
        if slot == "uns" and token["name"] not in ((run.get("effective") or {}).get("inputs") or {}).values():
            continue  # a shared record it happens to read, not the result it was pointed at
        now = _writes_of(owner)
        label = label_of(shown_run(owner))
        if label in ((cell or {}).get("params") or {}).values():
            continue  # switched already: it runs on the new name next time
        if now and f"{slot}:{token['name']}" not in now and label and label != token["name"] \
                and f"{slot}:{label}" in now:
            return {"state": "outdated", "input": token["name"],
                    "cause": f"{_name_of(owner)} now writes {label}.",
                    "switch": {"from": token["name"], "to": label, "producer": owner["id"]}}
    for token in lin.get("reads") or []:
        current = (sections.get(_sec(token)) or {}).get("stamp")
        if not token.get("stamp") or not current or current == token["stamp"]:
            continue
        if accepted.get(token_key(lin, token)) == current:
            continue
        if _same_gates(cell, run, token, document):
            continue
        out = {"state": "outdated", "input": token["name"],
               "cause": _cause(document, lin, token, current, data_id, sections.get(_sec(token)))}
        if summary_step(run) and not lin.get("writes"):
            # A summary is drawn from its inputs at every view: Keep would
            # keep a headline no new view agrees with (ARCHITECTURE-R5-03).
            out["keep"] = False
        other = _other_notebook(sections.get(_sec(token)), document)
        if other:
            # Another notebook on this shared file changed it: the action is
            # this notebook's own copy, not a rerun that changes theirs back
            # (BEGINNER-R4-03).
            out.update(cause=f"{token['name']} was changed in \u201c{other}\u201d.", elsewhere=other)
        return out
    return {"state": "done", "cause": None}


def _same_gates(cell, run, token, document) -> bool:
    """A Gate step whose copy of the gates in the file was written again by a step that reads them (Cell types), while
    the viewer's gates, which it counted, are the ones it left: its counts stand."""
    if (cell or {}).get("tool") != "gate" or _sec(token) != "uns:gates" or not run.get("gates_revision"):
        return False
    from plexora.plugins.scimap.server import gates

    try:
        return gates.revision(document) == run["gates_revision"]
    except Exception:  # noqa: BLE001 -- the store unreadable: it is said as outdated
        return False


def _other_notebook(record, document) -> str | None:
    """The other notebook whose run last wrote a section, or None."""
    if not str((record or {}).get("execution_id") or "").startswith("ex_scimap_"):
        return None
    try:
        from plexora.plugins.scimap.server import sharing

        return sharing.writer_notebook(record, document)
    except Exception:  # noqa: BLE001 -- a view never fails on the registry
        return None


def own_results(run) -> list:
    """The write tokens that are the run's result itself: its label columns,
    its layer, obsm and uns records named after the label. Shared products
    (a graph, `uns:neighbors`) are not: another step may rebuild them."""
    lin = (run or {}).get("lineage") or {}
    if not (lin.get("recorded") and lin.get("file")):
        return []
    label = label_of(run) or ""
    made = columns_made(run)
    out = []
    for token in lin.get("writes") or []:
        if not token.get("stamp"):
            continue
        name = str(token.get("name") or "")
        if (token["slot"] == "obs" and name in made) or (
                label and token["slot"] in ("layers", "obsm", "obsp", "uns")
                and (name == label or name.startswith(label + "_"))):
            out.append(token)
    return out


def describe_writer(record, document=None) -> str:
    """Who last wrote a bridge section, in words: a step of this notebook,
    or something outside it."""
    record = record or {}
    execution = str(record.get("execution_id") or "")
    if execution.startswith("ex_scimap_"):
        run_id = execution[len("ex_scimap_"):]
        # Steps, and the pseudo-steps every hand-made write is recorded on.
        for cell in list((document or {}).get("cells") or []) + list((document or {}).get("pseudo") or []):
            for run in (cell.get("run") or {}, (cell.get("run") or {}).get("previous") or {}):
                # A reuse put back the version it names (`result_of`, QA-R5-04).
                if run_id in (run.get("run_id"), run.get("result_of")):
                    version = f" v{run['version']}" if run.get("version") else ""
                    return f"{_name_of(cell)}{version}"
        other = _other_notebook(record, document)
        return f"the notebook \u201c{other}\u201d" if other else "another notebook"
    if record.get("writer") in (None, "external"):
        return "a program outside Plexora"
    return str(record["writer"])


def moved(run, document=None, sections_of=None) -> list:
    """The run's own result sections whose content stamp is no longer the one
    it wrote: `[{name, section, by}]`. One JSON read (no file opened). Empty
    for a run with no recorded writes, or a section that is gone (the gone
    check is `derive`'s)."""
    tokens = own_results(run)
    if not tokens:
        return []
    sections = (sections_of or workspace_sections)(run["lineage"]["file"])
    if not sections:
        return []
    out = []
    for token in tokens:
        current = sections.get(_sec(token)) or {}
        if current.get("stamp") and current["stamp"] != token["stamp"]:
            out.append({"name": token["name"], "section": _sec(token),
                        "by": describe_writer(current, document)})
    return out


def not_in_file(run, document=None, sections_of=None) -> str | None:
    """Why a run's result is no longer the one in the file, or None. Views,
    figures and exports say this and never recompute (ADVQA-R4-03). An
    embedding, graph or layer the run wrote counts like its column
    (QA-R5-06)."""
    lin = (run or {}).get("lineage") or {}
    if lin.get("recorded") and lin.get("file"):
        sections = (sections_of or workspace_sections)(lin["file"])
        gone = _gone_results(run, {}, sections) if sections else []
        if gone:
            return (f"This result is no longer in the file: {gone[0]['name']} is no longer in the data. "
                    "Run the step again.")
    found = moved(run, document, sections_of)
    if not found:
        return None
    first = found[0]
    return (f"This result is no longer in the file: {first['name']} was changed by {first['by']}. "
            "Make a kept version current or run the step again.")


def writes_digest(run) -> str:
    """A short digest of the content stamps a run wrote: part of every cached
    summary and figure key, so a result rewritten under the same run (Regions
    following the viewer) never serves an old figure (PRINCIPLES-04)."""
    lin = (run or {}).get("lineage") or {}
    stamps = sorted((_sec(t), t.get("stamp") or "") for t in lin.get("writes") or [])
    if not stamps:
        return ""
    return hashlib.sha1(json.dumps(stamps).encode()).hexdigest()[:12]


def interrupted(cell, lin, pending) -> dict | None:
    """A step whose sections a dead `writing:<run>` record names (a run that
    died mid-write, not yet put back): Needs fixing (ADVQA-R4-01)."""
    if not pending:
        return None
    mine = {_sec(t) for t in (lin.get("reads") or []) + (lin.get("writes") or [])}
    from plexora.plugins.scimap.server import commit

    for record in pending.values():
        touched = mine & set(record.get("sections") or [])
        if touched and not commit.alive(record):
            name = sorted(touched)[0].partition(":")[2] or sorted(touched)[0]
            return {"state": "needs_fixing", "input": name,
                    "cause": f"A run was interrupted while it wrote {name}. Open its notebook to put the "
                             "earlier result back, or run that step again.",
                    "fix": record.get("cell")}
    return None


def stale_of(derived) -> dict | None:
    """A derived state as the wire's `stale` mark, or None when it is done."""
    if not derived or derived.get("state") not in ("outdated", "needs_fixing"):
        return None
    out = {"reason": derived.get("cause") or "", "derived": derived["state"]}
    if derived.get("input"):
        out["input"] = derived["input"]
    return out


def keep(cell, sections_of=None) -> None:
    """Keep as is: the stamps the result was read against now are accepted,
    and a producer's new name is not followed (`pin:`)."""
    clear(cell)
    run = shown_run(cell) or {}
    lin = run.get("lineage") or {}
    if not lin.get("recorded"):
        return
    sections = (sections_of or workspace_sections)(lin.get("file")) or {}
    accepted = dict(cell.get("accepted") or {})
    for token in lin.get("reads") or []:
        current = (sections.get(_sec(token)) or {}).get("stamp")
        if current:
            accepted[token_key(lin, token)] = current
        if token["slot"] == "obs" and token.get("producer"):
            accepted["pin:" + token_key(lin, token)] = True
    cell["accepted"] = accepted


#: Said when a summary step (no result of its own) is asked for a view its
#: inputs have moved under (ARCHITECTURE-R5-03).
REDRAW_REFUSED = "This view would show the new clusters: run the step again."


def keepable(cell, document, sections_of=None) -> bool:
    """Whether Keep as is can keep anything. A summary step stores no result:
    every view is drawn from its inputs, so once they moved there is nothing
    to keep (ARCHITECTURE-R5-03). A producer's new name can still be pinned
    while the inputs it read are unchanged."""
    run = shown_run(cell) or {}
    if not summary_step(run) or ((run.get("lineage") or {}).get("writes")):
        return True
    if (run.get("lineage") or {}).get("recorded") and \
            inputs_identity(run, document, sections_of, now=True) is None:
        return True  # the stamps cannot be read now: nothing to say otherwise
    return same_inputs(run, document, sections_of)


def redraw_refused(cell, document, sections_of=None) -> str | None:
    """Why a new view, figure or summary of a summary step may not be drawn:
    its inputs no longer hold what the run read, so the drawing would show
    another result under this one's name. None when it may be drawn (a step
    with its own result, or a legacy run that recorded no reads)."""
    run = shown_run(cell) or {}
    lin = run.get("lineage") or {}
    if not summary_step(run) or lin.get("writes") or not (lin.get("recorded") and lin.get("file")):
        return None
    then = inputs_identity(run, document, sections_of)
    now = inputs_identity(run, document, sections_of, now=True)
    if then is None or now is None:
        return None  # what it read, or what the file holds, cannot be told
    return None if then == now else REDRAW_REFUSED


def switch(cell, field, to) -> None:
    """Switch: the step now reads `to` in its `field`. Its result stays on
    show, out of date until it is run again."""
    cell["params"] = {**(cell.get("params") or {}), field: to}
    mark(cell, f"Switched to {to}: run it to update.", input=to)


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


#: The cause on a legacy result another step wrote over (ARCHITECTURE-R5-06).
OVERWRITTEN = "Another step overwrote this result before Plexora tracked it."


def legacy(run) -> bool:
    """A finished run made before lineage was recorded."""
    lin = (run or {}).get("lineage")
    return (run or {}).get("status") == "done" and isinstance(lin, dict) and not lin.get("recorded")


def _claimed(run) -> set:
    """The result sections a run claims as its own: its label column, and the
    embedding, layer, graph and uns records named after its label. A legacy
    run says so in `outputs`; a tracked one in its write tokens."""
    label = label_of(run)
    if not label:
        return set()
    lin = (run or {}).get("lineage") or {}
    if lin.get("recorded"):
        return {_sec(t) for t in own_results(run)}
    named = lambda sec: sec.partition(":")[2] == label or sec.partition(":")[2].startswith(label + "_")  # noqa: E731
    outputs = [str(o) for o in (run or {}).get("outputs") or []]
    if not outputs and (run.get("effective") or {}).get("key"):
        outputs = [f"obs:{label}", f"uns:{label}"]
    return {o for o in outputs if o == f"obs:{label}"
            or (o.partition(":")[0] in ("uns", "obsm", "obsp", "layers") and named(o))}


def _stored_groups(body) -> list | None:
    """The group names a stored summary drew: its `categories`."""
    if not isinstance(body, dict):
        return None
    groups = body.get("categories")
    return [str(g) for g in groups] if isinstance(groups, list) else None


def recheck_legacy(document, stored_of=None, categories_of=None) -> list:
    """On a notebook's first open after the rebuild, judge each legacy run
    once, by what can be checked cheaply (ARCHITECTURE-R5-06, UX-R5-20):

    - another step on the same data wrote one of its result sections after
      it (finished_at order): INTERPRETATION-23's two Spatial distance steps
      that both wrote `uns['spatialDistance']`;
    - its stored summary names groups its declared source column does not
      hold (`stored_of(run_id)` the cached summary, `categories_of(cell,
      column)` the column's categories now, None when unknown).

    Either tags `lineage.overwritten` (derive: Needs fixing). Every legacy
    run is tagged `checked`, so this runs once. Returns the run ids tagged
    overwritten; the caller saves the document."""
    cells = document.get("cells") or []
    done = [(cell, run) for cell in cells
            for run in ((cell.get("run") or {}), (cell.get("run") or {}).get("previous") or {})
            if run.get("status") == "done"]
    hit = []
    for cell, run in done:
        lin = run.get("lineage")
        if not legacy(run) or lin.get("checked"):
            continue
        mine = _claimed(run)
        data_id = cell.get("data_id") or MAIN
        at = float(run.get("finished_at") or 0)
        found = None
        for other, theirs in done:
            if other is cell or (other.get("data_id") or MAIN) != data_id:
                continue
            if float(theirs.get("finished_at") or 0) > at and mine & _claimed(theirs):
                found = {"name": sorted(mine & _claimed(theirs))[0].partition(":")[2], "by": other["id"]}
                break
        source = ((run.get("effective") or {}).get("inputs") or {}).get("source")
        if found is None and source and stored_of and categories_of:
            stored = _stored_groups(stored_of(run.get("run_id")))
            held = categories_of(cell, source)
            if stored and held is not None and set(stored) - {str(c) for c in held}:
                found = {"name": source, "mixed": sorted(set(stored) - {str(c) for c in held})[:5]}
        lin["checked"] = True
        if found:
            lin["overwritten"] = found
            hit.append(run.get("run_id"))
    return hit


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
