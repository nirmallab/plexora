"""What the other notebooks on this data hold already, and taking a result of theirs over instead of computing it again.

Two notebooks on one data share its working file, so a step one of them ran is in the file for the other. The
assistant looks here before it runs a step: a step of another notebook that made the same call, on inputs that are
still what the file holds, with the same SCIMAP Pro, is the answer. The step is added as any other and takes that
result over (`outcome`, from `notebooks._reuse`): it is shown, reviewed, compared and exported like one that ran here,
and its run says which notebook it came from (`run["adopted"]`, as an adopted Prepare does).

On cells left out of the data (a subset has its own file in each notebook) the result is copied across, and only when
every input reads the same in both files. Anything that cannot be shown to be the same is computed.
"""

from __future__ import annotations

import copy
import json
import logging
import tempfile
from pathlib import Path

log = logging.getLogger("plexora.scimap.elsewhere")

#: Steps with nothing to take over: Prepare has its own way (`notebooks.adopt_prepare`), a gate lives in the viewer and
#: is shared already, a region is the viewer's, a subset is a file of its own.
NEVER = frozenset({"prepare", "gate", "regions", "subset"})
#: How many other notebooks, and steps of each, the outline tells the assistant about.
NOTEBOOKS, STEPS = 3, 8


def _call(effective) -> str:
    """The whole call of a run, as `lineage.identity` spells it, without the inputs (their contents are compared)."""
    e = effective or {}
    body = {"key": e.get("key"), "kwargs": e.get("kwargs"), "advanced": e.get("advanced"),
            "before": e.get("before") or None,
            "after": [c for c in e.get("after") or () if c.get("role") != "markers"] or None,
            "gates": e.get("gates"), "regions": (e.get("regions") or {}).get("fingerprint"),
            "qc": (e.get("checks") or {}).get("qc_revision")}
    return json.dumps(body, sort_keys=True, default=str)


def _version(run) -> str | None:
    return ((run or {}).get("software") or {}).get("scimappro")


def _steps(document, tool):
    """`(notebook, cell, run)` of every finished `tool` step the other notebooks on this data have, newest first."""
    from plexora.plugins.scimap.server import lineage, sharing

    found = [(other, cell, run) for other in sharing.others(document) for cell in other["document"].get("cells") or []
             if cell.get("tool") == tool and (run := lineage.shown_run(cell)) and (run.get("lineage") or {}).get("recorded")]
    return sorted(found, key=lambda f: float(f[2].get("finished_at") or 0), reverse=True)


def _current(other, cell, run) -> bool:
    """Whether the step is up to date in its own notebook, and its result still in the file."""
    from plexora.plugins.scimap.server import commit, lineage, notebooks

    work = notebooks.work_for(other["document"], cell)
    return bool(work.get("exists")) and not lineage.stale(cell) \
        and notebooks._shown_state(cell, other["document"], work)[0] == "done" \
        and not commit.changed(work["path"], run)  # noqa: SLF001


def _same_inputs(run, theirs, mine) -> bool:
    """Whether everything the run read is, byte for byte, what my file holds."""
    from plexora.plugins.scimap.server import commit, lineage

    read = {lineage._sec(t): t.get("stamp") for t in run["lineage"].get("reads") or []}  # noqa: SLF001
    if not read or not all(read.values()):
        return False
    held = commit._stamps(mine, sorted(read))  # noqa: SLF001
    return all(held.get(sec) == stamp for sec, stamp in read.items())


def twin(document, cell, effective, facets=None):
    """`(notebook, cell, run)` of the step that already made exactly this call on what is in the file now, or None."""
    from plexora.plugins.scimap.server import facets as _facets
    from plexora.plugins.scimap.server import notebooks

    tool = cell.get("tool")
    if tool in NEVER or not effective.get("key") or not effective.get("label"):
        return None
    work = notebooks.work_for(document, cell)
    wanted, version = _call(effective), notebooks.software()["scimappro"]
    for other, there, run in _steps(document, tool):
        if _call(run.get("effective")) != wanted or _version(run) != version:
            continue
        now = facets if facets is not None else _facets.for_run(document, work, tool)
        if (run.get("facets") or {}) != now or not _current(other, there, run):
            continue
        theirs = notebooks.work_for(other["document"], there)["path"]
        if _same_inputs(run, theirs, work["path"]):
            return other, there, run
    return None


def _trial(document, op, label) -> tuple:
    """`(cell, effective)` of `op` (an add_cell) as it would run under the result name `label`, on a copy."""
    from plexora.plugins.scimap.server import notebooks, tools

    document, op = copy.deepcopy(document), copy.deepcopy(op)
    op["params"] = {**(op.get("params") or {}), "label": label}
    notebooks._apply(document, op)  # noqa: SLF001
    cell = notebooks._find(document, op["_created"])  # noqa: SLF001
    return document, cell, tools.effective(op["tool"], cell["params"], notebooks.work_for(document, cell), document,
                                           cell["id"])


def find(notebook_id, op) -> dict | None:
    """For an add_cell `op`: `{params, taken, review}` when another notebook has its answer already. `params` are the
    settings that make the step that one, its result name included."""
    from plexora.plugins.scimap.server import store

    if op.get("tool") in NEVER:
        return None
    try:
        document = store.load(notebook_id)
        tried = set()
        for given, (other, there, run) in _candidates(document, op):
            label = (run.get("effective") or {}).get("label")
            if not label or (label, json.dumps(given, sort_keys=True, default=str)) in tried:
                continue
            tried.add((label, json.dumps(given, sort_keys=True, default=str)))
            try:
                trial, cell, effective = _trial(document, {**op, "params": given}, label)
            except Exception:  # noqa: BLE001 -- settings that make no call here have no twin
                continue
            if _call(effective) != _call(run.get("effective")):
                continue
            hit = twin(trial, cell, effective)
            if hit:
                return {"params": {**given, "label": label}, "review": _reviewed(hit[1]),
                        "taken": {"notebook": hit[0]["title"], "notebook_id": hit[0]["id"], "cell_id": hit[1]["id"]}}
    except Exception:  # noqa: BLE001 -- the step runs here
        log.debug("could not look in the other notebooks", exc_info=True)
    return None


def _candidates(document, op):
    """`(settings, step)` worth comparing. A quality check nobody gave settings for takes any that was made, one a
    person reviewed first: how strict to be was settled there."""
    steps = _steps(document, op["tool"])
    given = dict(op.get("params") or {})
    if op["tool"] == "quality" and op.get("any_settings"):
        steps.sort(key=lambda s: not _by_person(s[1]))
        return [({k: v for k, v in (s[2].get("params") or s[1].get("params") or {}).items() if k != "label"}, s)
                for s in steps]
    return [(given, s) for s in steps]


def _reviewed(cell) -> dict | None:
    """The decisions a quality step's review was applied with."""
    return copy.deepcopy(((cell.get("review") or {}).get("applied") or {}).get("decisions")) or None


def _by_person(cell) -> bool:
    return any((d or {}).get("by") == "you" for d in (_reviewed(cell) or {}).values() if isinstance(d, dict))


def outcome(notebook_id, cell, record, job) -> dict | None:
    """On the runner thread: the outcome of the step `cell["taken"]` names, if it still is this step's twin; else None
    and the step is computed. Its result is copied into this step's file when that is another one."""
    from plexora.plugins.scimap.server import commit, lineage, notebooks, store, versions, working

    if not cell.get("taken"):
        return None
    document = store.load(notebook_id)
    work = notebooks.work_for(document, cell)
    if not work.get("exists"):
        return None
    with notebooks._reading(work["path"]):  # noqa: SLF001
        commit.observe(work["path"])
        found = twin(document, cell, record["effective"], record.get("facets") or {})
    if not found:
        return None
    other, there, run = found
    job.say(f"Taking it over from {other['title']}")
    theirs, moved = notebooks.work_for(other["document"], there)["path"], False
    if Path(theirs).resolve() != Path(work["path"]).resolve():
        moved = True
        with tempfile.TemporaryDirectory(prefix="plexora-") as held:
            with working.reading(theirs):
                saved = versions.save(theirs, versions.specs_of(run), record["effective"]["label"], Path(held))
            if saved.get("refused"):
                return None
            with working.writing(work["path"]):
                try:
                    with commit.committed(work["path"], versions.sections_of(Path(held)), run_id=record["run_id"],
                                          what="reuse"):
                        versions.restore(work["path"], Path(held))
                except versions.Mismatch:
                    return None
    checked = store.get_result(other["id"], notebooks.STABILITY_KEY.format(run_id=run["run_id"]))
    source = record["run_id"] if moved else run.get("result_of") or run["run_id"]
    if checked:
        store.put_result(notebook_id, notebooks.STABILITY_KEY.format(run_id=source), checked)
    record["adopted"] = {"notebook": other["title"], "notebook_id": other["id"], "run_id": run["run_id"]}
    return {"outputs": run.get("outputs"), "warnings": run.get("warnings") or [], "mode": run.get("mode"),
            "experimental_unit": run.get("experimental_unit"), "result_of": source,
            "cache": {"kind": "reused", "notebook": other["title"]},
            "lineage": _mine(run["lineage"], document, cell, work, moved, lineage, commit)}


def _mine(lin, document, cell, work, moved, lineage, commit) -> dict:
    """The run's record of what it read and wrote, with this notebook's steps as the makers of what it read."""
    from plexora.plugins.scimap.server import notebooks, sharing

    data_id = cell.get("data_id") or lineage.MAIN
    lin = copy.deepcopy(lin)
    lin["data"] = data_id
    if moved:
        lin["file"] = notebooks._workspace_of(document, data_id) or sharing.workspace_id(work["path"])  # noqa: SLF001
    for token in lin.get("reads") or []:
        token.pop("producer", None)
        token.pop("result_of", None)
        maker = lineage._producer_of(document, lineage._sec(token), data_id, cell["id"])  # noqa: SLF001
        if maker is not None:
            made = maker.get("run") or {}
            token.update(producer=maker["id"], result_of=made.get("result_of") or made.get("run_id"))
    return lin


# -- what the assistant is told ------------------------------------------------------------------


def outline(notebook_id) -> list:
    """The finished analyses of the other notebooks on this data, a line each: what was run and what it found."""
    from plexora.plugins.scimap.server import agentsteps, lineage, sharing, store

    said = []
    others = sharing.others(store.load(notebook_id))
    others.sort(key=lambda o: float(o["document"].get("updated_at") or 0), reverse=True)
    for other in others:
        steps = []
        for cell in other["document"].get("cells") or []:
            if cell.get("tool") in ("prepare", "subset") or not lineage.shown_run(cell) or lineage.stale(cell) \
                    or (cell.get("by") or {}).get("role") == "check":
                continue
            rules = [f"{r.get('name')}: {r.get('rule')}" for r in (cell.get("params") or {}).get("rules") or []
                     if isinstance(r, dict) and r.get("name")]
            found = agentsteps._said(other["id"], cell)  # noqa: SLF001
            steps.append(" ".join(x for x in (cell["tool"], f"({'; '.join(rules[:6])})" if rules else "",
                                              f"- {found[:160]}" if found else "") if x))
        if steps:
            said.append({"notebook": other["title"], "steps": steps[:STEPS]})
    return said[:NOTEBOOKS]
