"""What the notebook tells telemetry, in one place (plexora/telemetry/catalogue.py).

Three kinds of thing are said, and only as catalogue ids, enums and bands:

* **a step's run**, when it ends (`run_of` hangs on the runner's job, so a run
  cancelled in the queue is told too). Runs nobody asked for by themselves are
  not told: Regions following the viewer, a subset built because a step on it
  runs, a file made again;
* **where a visit went** (`step`): a visit starts when a notebook is opened
  and ends when its page is gone for longer than `GRACE` -- seeing a result in
  the tissue and coming back, or a reload, is one visit. Each move between two
  steps of a flow is counted once a visit, and the flow ends `completed` or
  `abandoned` with it;
* **what became of a suggestion** (`names_used`, `phenotype_*`): the names a
  clustering suggested and the labels a phenotyping run gave are judged when
  the person moves on (the visit ends) or exports, never at each edit.

Only a person's own actions move a flow; an agent's runs are told as runs, with
their driver. Nothing here raises, and with telemetry off nothing is kept.
"""

from __future__ import annotations

import atexit
import contextlib
import functools
import logging
import threading
import time

from plexora.telemetry import agent_hooks, schema
from plexora.telemetry.client import telemetry

_log = logging.getLogger(__name__)

#: A page gone for this long is not coming back: the visit is over.
GRACE = 30 * 60
#: The runs a person or an agent asked for; the rest follow another run.
ASKED = frozenset({"viewer", "agent", "assistant"})
#: A phenotyping step is told as a phenotyping run, every other as a step's.
RUN_ID = {"celltypes": "notebook.workflow.run"}
#: Refusals: the run was turned away before or instead of being computed.
REFUSED = frozenset({"license_required", "not_installed", "precondition_missing", "too_few_samples",
                     "validation_blocked", "not_available", "invalid_input", "unknown_image",
                     "image_unresolved"})
#: Asked again with an answer, or simply too early: not an outcome of a run.
NOT_A_RUN = frozenset({"conflict", "busy", "interrupted", "workflow_locked"})
#: Refusals that only ask something first (a `reason` in the detail): the Run comes back with the answer.
QUESTIONS = frozenset({"queued", "confirm", "clash", "shared"})
#: The settings that say what a result is called or that a choice was confirmed, not how it is computed.
NOT_SETTINGS = frozenset({"label", "names", "confirmed", "matches_ok", "drafts"})

#: The analysis flow's step each tool belongs to. A tool not here moves nothing.
ANALYSIS = {"quality": "quality", "gate": "gate", "gating": "gate", "cluster": "cluster", "celltypes": "cluster",
            "name_groups": "name",
            **dict.fromkeys(("distance", "interaction", "neighborhoods", "region_enrichment", "region_expression",
                             "svg", "proximity", "aggregates", "hotspots", "gradients", "boundary",
                             "polarization"), "spatial"),
            **dict.fromkeys(("compare", "association", "survival", "mixed_model", "fold_change"), "compare")}
#: A flow whose last step is one of these ended with what it was for.
FINISHED_AT = {"phenotype": ("run", "review", "name"), "subset_tree": ("analyse", "merge"),
               "qc_review": ("apply",), "analysis": ("export",)}
MAX_NAMES = 64


def _quiet(fn):
    """Telemetry never breaks what it counts."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not telemetry.enabled:
            return None
        try:
            return fn(*args, **kwargs)
        except Exception:  # noqa: BLE001
            _log.debug("notebook usage was not counted", exc_info=True)
            return None
    return wrapper


def _by_a_person() -> bool:
    return telemetry.driver.get() is None


# -- gestures ---------------------------------------------------------------------------------------------------


@_quiet
def use(feature, how=None):
    telemetry.use(feature, how)


@_quiet
def ops_done(notebook_id, ops):
    """The page's notebook operations that are a person's completed gesture."""
    for op in ops or []:
        kind = op.get("op")
        if kind == "add_cell" and op.get("_created"):
            telemetry.use("notebook.step.add")
        elif kind == "copy_version" and op.get("_created"):
            telemetry.use("notebook.step.add")
        elif kind == "remove_cell":
            telemetry.use("notebook.step.delete")
            deleted(notebook_id, op.get("id"))
        elif kind in ("restore_cell", "restore_deleted"):
            telemetry.friction("notebook.step.delete", "undo")
        elif kind == "set_review":
            step(notebook_id, "qc_review", "decide")


@_quiet
def guided(ops):
    """A guide started, finished or left, never which one. One taken again after it was finished saves a restart
    and a start together, which is one start; one carried on after a reload saves neither."""
    kinds = {op["op"] for op in ops or []}
    if kinds & {"start", "restart"}:
        telemetry.use("notebook.guide.start")
    for op in ops or []:
        if op["op"] == "exit":
            telemetry.use("notebook.guide.finish" if op.get("finished") else "notebook.guide.leave")


@_quiet
def subsets_of(notebook_id):
    from plexora.plugins.scimap.server import store, subsets

    return {n.get("id") for n in subsets.nodes_of(store.load(notebook_id)) if not n.get("system")}


@_quiet
def subsets_saved(notebook_id, before):
    """The Subset sheet saves its whole tree a moment after each change: the nodes it did not have are new."""
    made = (subsets_of(notebook_id) or set()) - (before or set())
    if made:
        telemetry.use("notebook.subset.create", None, len(made))
        step(notebook_id, "subset_tree", "subset")


# -- a step's run -------------------------------------------------------------------------------------------------


def _tool(tool_id, run):
    key = str(((run or {}).get("effective") or {}).get("key") or "")
    if schema.STEP_TOOL.check(key):
        return key
    named = f"px.{tool_id}"
    return named if schema.STEP_TOOL.check(named) else "other"


@_quiet
def asked_for(tool_id):
    """The analysis an agent's call names, told only when it is one there is: a made-up name is the model's words."""
    from plexora.plugins.scimap.server import registry, tools

    known = tool_id in tools.TOOLS or registry.added(tool_id) is not None
    agent_hooks.about(_tool(tool_id, None) if known else "other")


@_quiet
def answered(turn, tool, outcome, again=False):
    """One call of an assistant's turn. `again`: it had met this same refusal in the turn before."""
    from plexora.agent import registry

    name = agent_hooks.names(registry.get(tool))[0]
    result = outcome.get("result") if isinstance(outcome.get("result"), dict) else {}
    worked = bool(outcome.get("ok")) and result.get("status") != "failed"
    if not worked or name in turn.troubled:
        turn.troubled[name] = worked
    code = (outcome.get("error") or {}).get("code")
    if again:
        telemetry.count("agent.refusal", "repeated", name=name,
                        code=code if code in schema.REFUSAL_CODES else "other")


@_quiet
def limited(tool):
    """An analysis asked for past what one turn may do."""
    from plexora.agent import registry

    agent_hooks.refusal("refused", "limit_reached", call=(agent_hooks.names(registry.get(tool))[0], "other", "web"))


@_quiet
def turn_ended(turn):
    """Whether each tool that turned the assistant away in this turn did what it was asked in the end."""
    troubled, turn.troubled = turn.troubled, {}
    for name, worked in troubled.items():
        telemetry.count("agent.refusal", "ended", name=name, how="recovered" if worked else "stuck")


def _step_tool(notebook_id, cell_id):
    from plexora.plugins.scimap.server import store

    return next((_tool(c["tool"], None) for c in store.load(notebook_id).get("cells") or [] if c["id"] == cell_id), None)


def changed_settings(cell) -> int:
    """How many of a step's settings are not its defaults. One the run filled in itself (`pinned`) is a default."""
    from plexora.plugins.scimap.server import tools

    held = cell.get("params") or {}
    fields = {f["name"]: f.get("default") for f in (tools.TOOLS.get(cell.get("tool")) or {}).get("fields") or ()}
    skip = NOT_SETTINGS | set(cell.get("pinned") or ())
    n = 0
    for name, value in held.items():
        if name in skip or value in (None, "", [], {}):
            continue
        if name not in fields or not tools._same(value, fields[name]):  # noqa: SLF001
            n += 1
    return n


def _sizes(document, cell, run) -> dict:
    from plexora.plugins.scimap.server import notebooks

    data = notebooks.data_object(document, notebooks.data_id_of(document, cell)) or {}
    working = document.get("working") or {}
    kwargs = ((run or {}).get("effective") or {}).get("kwargs") or {}
    images = data.get("n_images") or len(working.get("images") or []) or None
    markers = kwargs.get("subsetMarkers") or working.get("markers") or []
    return {"cells": data.get("n_cells") or working.get("n_cells"), "samples": images,
            "markers": len(markers) if isinstance(markers, (list, tuple)) and markers else None}


@_quiet
def run_of(job, document, cell, *, initiated_by, auto):
    """Tell `job`'s run when it ends. What is known only now is kept: who asked, and whether it had a result."""
    if auto or initiated_by not in ASKED:
        return
    from plexora.plugins.scimap.server import lineage

    who, before = telemetry.driver.get(), bool(lineage.shown_run(cell))
    notebook_id, cell_id = document["id"], cell["id"]
    call = agent_hooks.under_way() if who == "agent" else None
    job.ended = lambda j: _ended(j, notebook_id, cell_id, who, before, call)


@_quiet
def _ended(job, notebook_id, cell_id, who, before, call=None):
    from plexora.plugins.scimap.server import store

    if call and job.status == "failed":  # an agent's own step: where it failed, never what it said
        agent_hooks.refusal("failed", (job.error or {}).get("code"), job.failed_at,
                            call=(call[0], _step_tool(notebook_id, cell_id) or call[1], call[2]))

    document = store.load(notebook_id)
    cell = next((c for c in document.get("cells") or [] if c["id"] == cell_id), None)
    if cell is None:
        return
    run = (cell.get("run") or {}) if job.started_at else {}
    code = (job.error or {}).get("code")
    outcome = {"done": "ok", "cancelled": "cancelled"}.get(job.status) or \
        ("refused" if code in REFUSED else "failed")
    seconds = run.get("seconds") if outcome == "ok" else None
    if seconds is None:
        seconds = (job.finished_at or time.time()) - job.started_at if job.started_at else 0.0
    tool = cell["tool"]
    telemetry.run(RUN_ID.get(tool, "notebook.step.run"), outcome, seconds, driver=who,
                  same=(notebook_id, cell_id), tool=_tool(tool, run), rerun=before,
                  params_changed=changed_settings(cell),
                  out_of_memory=True if code == "not_enough_memory" else None,
                  **_sizes(document, cell, run))
    if outcome == "refused" and code == "license_required":
        telemetry.friction(RUN_ID.get(tool, "notebook.step.run"), "lock_shown")
        telemetry.milestone("first_lock")
    if outcome == "ok" and who is None:
        _moved_by_run(notebook_id, document, cell, run)


@_quiet
def run_refused(notebook_id, cell_id, exc, *, initiated_by, auto):
    """A Run turned away at the button."""
    if auto or initiated_by not in ASKED or exc.code in NOT_A_RUN or getattr(exc, "counted", False) or \
            (exc.detail or {}).get("reason") in QUESTIONS:
        return
    exc.counted = True  # "Keep both" runs a second step inside the first's call: one refusal
    from plexora.plugins.scimap.server import store

    document = store.load(notebook_id)
    cell = next((c for c in document.get("cells") or [] if c["id"] == cell_id), None)
    if cell is None:
        return
    feature = RUN_ID.get(cell["tool"], "notebook.step.run")
    telemetry.run(feature, "refused" if exc.code in REFUSED else "failed", 0.0, same=(notebook_id, cell_id),
                  tool=_tool(cell["tool"], None), params_changed=changed_settings(cell),
                  **_sizes(document, cell, None))
    if exc.code == "license_required":
        telemetry.friction(feature, "lock_shown")
        telemetry.milestone("first_lock")


def _moved_by_run(notebook_id, document, cell, run):
    tool = cell["tool"]
    if tool in ANALYSIS:
        step(notebook_id, "analysis", ANALYSIS[tool])
    if tool == "celltypes":
        step(notebook_id, "phenotype", "run")
        _phenotype_ran(notebook_id, cell, run)
    if tool == "name_groups":
        source = ((run.get("effective") or {}).get("inputs") or {}).get("source")
        named = _phenotype_of(document, source)
        if named:
            step(notebook_id, "phenotype", "name")
            _phenotype_renamed(notebook_id, named, run)
        if run.get("suggested_names"):
            with _lock:
                _visit(notebook_id)["names"][cell["id"]] = dict(run["suggested_names"])
    data = cell.get("data_id")
    if tool == "subset":
        step(notebook_id, "subset_tree", "subset")
    elif data and data != "main" and any(d.get("id") == data and d.get("kind") == "subset"
                                         for d in document.get("data") or []):
        step(notebook_id, "subset_tree", "analyse")


# -- visits and flows -----------------------------------------------------------------------------------------------

_lock = threading.RLock()
_visits: dict = {}
_told: dict = {}
_exit_hook = [False]
_timer: list = [None]


def _visit(notebook_id) -> dict:
    """The visit now under way (`_lock` held): any action in the notebook is somebody being there."""
    visit = _visits.get(notebook_id)
    if visit is None:
        visit = _visits[notebook_id] = {"left": None, "flows": {}, "names": {}, "labels": {}}
        if not _exit_hook[0]:
            _exit_hook[0] = True
            atexit.register(finish_all)
    visit["left"] = None
    return visit


@_quiet
def opened(notebook_id):
    sweep()
    with _lock:
        _visit(notebook_id)


@_quiet
def step(notebook_id, flow, to):
    """The person reached `to` in `flow`; `open` begins it."""
    if not _by_a_person():
        return
    with _lock:
        flows = _visit(notebook_id)["flows"]
        state = flows.setdefault(flow, {"at": "open", "seen": set()})
        move = (state["at"], to)
        if to == "open" or move[0] == to:
            return
        state["at"] = to
        new = move not in state["seen"]
        state["seen"].add(move)
    if new:
        telemetry.flow(flow, *move)


@_quiet
def reviewed(notebook_id, cell_id=None):
    """The cell types were looked at, in the step or on the tissue: a step of phenotyping only after a run of
    it in this visit. `cell_id`: the step shown, when the caller does not know which kind it is."""
    from plexora.plugins.scimap.server import store

    with _lock:
        at = (_visit(notebook_id)["flows"].get("phenotype") or {}).get("at")
    if at not in ("run", "name"):
        return
    if cell_id and not any(c["id"] == cell_id and c.get("tool") == "celltypes"
                           for c in store.load(notebook_id).get("cells") or []):
        return
    step(notebook_id, "phenotype", "review")


@_quiet
def ended(notebook_id, flow):
    """A flow that ends by itself (a review applied), not with the visit."""
    with _lock:
        state = _visit(notebook_id)["flows"].pop(flow, None)
    if state:
        _end(flow, state)


def _end(flow, state):
    telemetry.flow(flow, state["at"], "completed" if state["at"] in FINISHED_AT[flow] else "abandoned")


@_quiet
def left(notebook_id):
    """The page went away. For good only if nobody is back within `GRACE`."""
    with _lock:
        visit = _visits.get(notebook_id)
        if visit is None:
            return
        visit["left"] = time.monotonic()
    _wake_later()


def _wake_later():
    """One sleeping timer, however many pages came and went; it sets itself again while a page is gone."""
    from plexora import _work

    if not _work.threaded():
        return
    with _lock:
        if _timer[0] is not None or not any(v["left"] is not None for v in _visits.values()):
            return
        timer = _timer[0] = threading.Timer(GRACE + 1, _woken)
        timer.name, timer.daemon = "scimap-visit", True
        timer.start()


def _woken():
    with _lock:
        _timer[0] = None
    sweep()
    _wake_later()


@_quiet
def sweep(now=None):
    now = time.monotonic() if now is None else now
    with _lock:
        over = [n for n, v in _visits.items() if v["left"] is not None and now - v["left"] >= GRACE]
    for notebook_id in over:
        finish(notebook_id)


@_quiet
def finish_all():
    with _lock:
        over = list(_visits)
    for notebook_id in over:
        finish(notebook_id)


@_quiet
def finish(notebook_id):
    with _lock:
        visit = _visits.pop(notebook_id, None)
    if visit is None:
        return
    for flow, state in visit["flows"].items():
        _end(flow, state)
    if "analysis" not in visit["flows"] and _never_ran(notebook_id):
        telemetry.flow("analysis", "open", "abandoned")
    _tell(notebook_id, visit)


def _never_ran(notebook_id) -> bool:
    """A notebook opened and left with no analysis step ever finished in it."""
    from plexora.plugins.scimap.server import lineage, store

    if not store.exists(notebook_id):
        return False
    return not any(c.get("tool") != "prepare" and lineage.shown_run(c) for c in store.load(notebook_id)["cells"])


@_quiet
def exported(notebook_id):
    """The notebook, or a result, left the notebook: what it holds is what the person settled on."""
    if not _by_a_person():
        return
    step(notebook_id, "analysis", "export")
    with _lock:
        visit = _visit(notebook_id)
        kept = {"names": visit["names"], "labels": visit["labels"]}
        visit["names"], visit["labels"] = {}, {}
    _tell(notebook_id, kept)


@_quiet
def findings_read(notebook_id):
    """A finding opened in the review: the flow's `findings`, unless deciding has begun (each finding is read,
    then decided, so going back to the next one is no move)."""
    with _lock:
        state = _visit(notebook_id)["flows"].get("qc_review")
        begun = state is not None and state["at"] != "open"
    if not begun:
        step(notebook_id, "qc_review", "findings")


@contextlib.contextmanager
def exporting(notebook_id, fmt):
    """`notebook.result.export` around the making of one file; done, what the notebook holds is settled."""
    known = fmt if fmt in schema.FILE_FORMATS else "other"
    with telemetry.running("notebook.result.export", format=known):
        yield
    exported(notebook_id)


# -- what became of a suggestion ----------------------------------------------------------------------------------------


def names_used(document, cell, effective) -> dict | None:
    """Which of Clustering's suggested names a Name groups run used: `{cluster: {outcome, rank, confidence, type}}`,
    kept on the run's record. None when the column it names has no suggestions. `accepted`: the suggestion itself;
    `replaced`: another of its candidates (`rank` 2 or 3) or a name of the person's own; `rejected`: left unnamed."""
    from plexora.plugins.scimap.server import notebooks

    source = (effective.get("inputs") or {}).get("source")
    data_id = notebooks.data_id_of(document, cell)
    records = (notebooks._cluster_names(document["id"], document, data_id).get(data_id) or {}).get(source)  # noqa: SLF001
    if not records or records[0].get("made"):  # a neighborhood's name is made of the person's own cell types
        return None
    given = {str(old): str(new) for new, olds in ((effective.get("kwargs") or {}).get("rename") or {}).items()
             for old in olds}
    out = {}
    for record in records[:MAX_NAMES]:
        tier = record.get("tier")
        named = tier in ("high", "likely", "low")
        candidates = [c.get("name") for c in record.get("candidates") or []]
        name = given.get(str(record["cluster"]))
        if name is None:
            outcome, rank = "rejected", "none"
        elif named and name == record.get("name"):
            outcome, rank = "accepted", "1"
        elif name in candidates:
            at = candidates.index(name) + 1
            outcome, rank = ("accepted" if named and at == 1 else "replaced"), str(at)
        else:
            outcome, rank = "replaced", "other"
        out[str(record["cluster"])] = {"outcome": outcome, "rank": rank, "type": record.get("type"),
                                       "confidence": {"high": "high", "likely": "medium", "low": "low"}.get(tier, "none")}
    return out


def _phenotype_of(document, column):
    from plexora.plugins.scimap.server import lineage

    if not column:
        return None
    return next((c for c in document.get("cells") or [] if c.get("tool") == "celltypes"
                 and ((lineage.shown_run(c) or {}).get("effective") or {}).get("label") == column), None)


def _labels(notebook_id, cell, fresh=False) -> dict:
    """The pending verdict on one phenotyping step's labels (`_lock` held)."""
    held = _visit(notebook_id)["labels"]
    if cell["id"] not in held:
        held[cell["id"]] = {"runs": 0, "edits": [], "renamed": 0.0}
    if fresh:
        held[cell["id"]].update(runs=held[cell["id"]]["runs"] + 1, edits=[], renamed=0.0)
    return held[cell["id"]]


def _phenotype_ran(notebook_id, cell, run):
    with _lock:
        _labels(notebook_id, cell, fresh=True)


def _phenotype_renamed(notebook_id, cell, run):
    """The share of cells whose cell type was given another name."""
    from plexora.plugins.scimap.server import lineage, store

    body = store.get_result(notebook_id, (lineage.shown_run(cell) or {}).get("run_id")) or {}
    sizes = {str(g.get("id")): int(g.get("count") or 0) for g in body.get("groups") or []}
    rename = ((run.get("effective") or {}).get("kwargs") or {}).get("rename") or {}
    moved = {str(old) for new, olds in rename.items() for old in olds if str(old) != str(new)}
    total = sum(sizes.values())
    with _lock:
        _labels(notebook_id, cell)["renamed"] = sum(sizes.get(g, 0) for g in moved) / total if total else 0.0


@_quiet
def labels_edited(notebook_id, column, cells=0, undo=False):
    """Label cells wrote in `column` (`cells` of them), or its last label was undone."""
    from plexora.plugins.scimap.server import store

    if not _by_a_person():
        return
    cell = _phenotype_of(store.load(notebook_id), column)
    if cell is None:
        return
    with _lock:
        edits = _labels(notebook_id, cell)["edits"]
        if undo:
            if edits:
                edits.pop()
        else:
            edits.append(int(cells))


@_quiet
def deleted(notebook_id, cell_id):
    with _lock:
        held = _visit(notebook_id)
        held["names"].pop(cell_id, None)
        if cell_id in held["labels"]:
            held["labels"][cell_id]["deleted"] = True


def band_pct(fraction) -> str:
    percent = 100.0 * float(fraction or 0)
    if percent <= 0:
        return "none"
    return "<1" if percent < 1 else "1-5" if percent < 5 else "5-20" if percent < 20 else \
        "20-50" if percent <= 50 else ">50"


def _versions() -> dict:
    from plexora.plugins.scimap.server import notebooks

    found = {"algo_version": notebooks._version("scimappro"),  # noqa: SLF001
             "kb_version": notebooks._version("biocognia-markers")}  # noqa: SLF001
    return {k: v for k, v in found.items() if v and schema.CODE_VERSION.check(v)}


def _subject(type_id) -> str:
    """A cell type's id when the shipped knowledge base holds it; a type of somebody's own is never named."""
    if not type_id:
        return "none"
    try:
        from biocognia_markers import shipped

        known = shipped()
        ours = any(type_id in (known.get(part) or {}) for part in ("families", "states"))
    except Exception:  # noqa: BLE001 -- no knowledge base here
        ours = False
    said = f"c:{type_id}"
    return said if ours and schema.SUBJECT.check(said) else "unrecognised"


def _tell(notebook_id, visit):
    if not visit["names"] and not visit["labels"]:
        return
    if telemetry.mode != schema.STANDARD:
        return
    versions = _versions()
    for cell_id, names in visit["names"].items():
        for cluster, was in names.items():
            verdict = (was["outcome"], was["rank"])
            if not _first(("names", notebook_id, cell_id, cluster), verdict):
                continue
            telemetry.decision("notebook.names", was["outcome"], rank=was["rank"], confidence=was["confidence"],
                               subject=_subject(was.get("type")), **versions)
    if visit["labels"]:
        _tell_labels(notebook_id, visit["labels"], versions)


def _tell_labels(notebook_id, labels, versions):
    from plexora.plugins.scimap.server import store

    document = store.load(notebook_id) if store.exists(notebook_id) else {"id": notebook_id, "cells": []}
    for cell_id, was in labels.items():
        cell = next((c for c in document.get("cells") or [] if c["id"] == cell_id), None)
        sizes = _sizes(document, cell, None) if cell else {}
        cells = int(sizes.get("cells") or 0)
        fraction = max(sum(was["edits"]) / cells if cells else 0.0, was["renamed"])
        outcome = "rejected" if was.get("deleted") or cell is None else "adjusted" if fraction > 0 else "accepted"
        if not was["runs"] and outcome == "accepted":
            continue  # nothing ran and nothing was changed in the end
        band = band_pct(min(1.0, fraction))
        if not was["runs"] and not _first(("labels", notebook_id, cell_id), (outcome, band)):
            continue
        telemetry.decision("notebook.phenotype", outcome, fraction_change=band,
                           edits=schema.band_pow2(len(was["edits"]) + max(0, was["runs"] - 1)),
                           cells=schema.band10(cells) if cells else None, **versions)


def _first(key, verdict) -> bool:
    """Whether this verdict on this suggestion has not been told by this process already."""
    with _lock:
        if _told.get(key) == verdict:
            return False
        if len(_told) > 5000:
            _told.clear()
        _told[key] = verdict
        return True


def _reset_for_tests():
    with _lock:
        _visits.clear()
        _told.clear()
        if _timer[0] is not None:
            _timer[0].cancel()
            _timer[0] = None
