"""Gates set for the assistant: by looking at the images where that is possible, else fitted to the values.

Both ways are Plexora's own, and both end in the viewer's gate store and one Gate step on the page:

* **images**: Auto Gating in the viewer (`ai.run_session`, kind gating): a model judges each gate on the staining.
  The more accurate way. It needs the images in Plexora, a channel for each marker, and credits.
* **values**: the page's Auto gate, SCIMAP Pro's `tl.gmmGate`, one fit per image. Free, and about a second.

`route` says which way a request would go and why, before anything runs, so the person can be asked with the price
in hand. What the images cannot settle (no channel, no credits, a question left open) is fitted to the values, so
every marker asked for ends with a gate.

A gate that is there is used as it is, however it was set (owner, 2026-12-28): gates are shared by every notebook on
the data, and a person may have built on one that was only fitted. What such a gate has going against it is said with
the result: that it can be checked on the images and for how many credits (`check_on_images`), or why it cannot
(`cell["not_on_images"]`, for the step's card and for the answer). Only `again`, which the person asks for, sets the
fitted ones again. Gating on the images is asked about in every mode, with its price and the free way beside it.
"""

from __future__ import annotations

import collections
import json
import logging
import re
import threading
import time
from types import SimpleNamespace

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.autogates")

IMAGES, VALUES = "images", "values"
#: How long a price and a route are good for: it is asked a few times around one call.
FRESH_S = 60
#: What a run says while it waits for someone in the viewer. The assistant's run does not wait: it takes what is
#: decided and fits the rest.
_WAITING = "waiting for an answer in the viewer"
#: How a gate is said to have been set.
ON_IMAGE, FITTED, BY_HAND = "set on the image", "fitted to the values", "set by the person"
#: Why the images are not used when a project holds only its table: the page offers to add them.
NOT_HERE = "the images are not in Plexora"
#: Gate the markers with a channel; where the project does not settle what is needed, stop rather than ask.
START = {"start_options": {"force": True}, "on_setup": "fail"}
#: The one column a table can lack that its header answers.
CELL_ID = "role:cell_id"
_ROUTES: dict = {}
_LOCK = threading.Lock()


def _session():
    from plexora.agent.session import AgentSession

    return AgentSession()


def _names(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _data(notebook_id):
    """`(document, work)` on the data a new step would read."""
    from plexora.plugins.scimap.server import notebooks, store

    document = store.load(notebook_id)
    return document, notebooks.work_of(document, document.get("data_current"))


def channels(work, markers) -> list:
    """`markers` as the panel spells them; refused with what the panel has when one is not there."""
    from plexora.plugins.scimap.server import phenostep

    names = phenostep.Names(work)
    out, unknown = [], []
    for m in markers or []:
        found = names.resolve(str(m))[0]
        (out if found in names.panel else unknown).append(found if found in names.panel else str(m))
    if unknown or not out:
        raise RunError("invalid_input", (f"{_names(unknown)} is not a marker of this data. " if unknown
                                         else "Name the markers to gate. ") + f"It has {', '.join(names.panel[:60])}.")
    return list(dict.fromkeys(out))


def _set_by(document, listed, have) -> dict:
    """`gatestep.set_by`, with a gate that a session in the viewer left (a mixture's it checked on the staining and
    kept, a stain it found failed) said as the session's ("ai"): its record names the session."""
    from plexora.plugins.scimap.server import gatestep, markernames

    how = gatestep.set_by(document, listed, have)
    for project, names in gatestep.viewer_groups(listed).items():
        for marker, row in markernames.provenance(document, project).items():
            if row.get("session_id"):
                for name in names:
                    if (how.get(marker) or {}).get(name) == "auto":
                        how[marker][name] = "ai"
                    elif row.get("method") in ("failed_marker", "no_positive_population") and name in (have.get(marker) or {}):
                        how.setdefault(marker, {})[name] = "ai"
    return how


def _to_review(document, listed, markers) -> dict:
    """`{marker: [image]}`: the gates a look at the images set without being sure, which a person should check."""
    from plexora.plugins.gating.server import provenance
    from plexora.plugins.scimap.server import gatestep, markernames

    out: dict = {}
    for project, names in gatestep.viewer_groups(listed).items():
        rows = markernames.provenance(document, project)
        for marker in markers:
            row = rows.get(marker) or {}
            if row.get("status") not in provenance.PROTECTED and (
                    row.get("method") == "needs_review" or row.get("confidence") == "manual_review"):
                out.setdefault(marker, []).extend(names)
    return out


def _fitted(document, work, markers, held) -> dict:
    """`{marker: [image]}`: the gates that are there and were only fitted to the values."""
    from plexora.plugins.scimap.server import gatestep

    listed = gatestep._images(document, work)  # noqa: SLF001
    have = {m: {i: True for i, there in held.items() if m in there} for m in markers}
    return {m: found for m, per in _set_by(document, listed, have).items()
            if (found := sorted(i for i, how in per.items() if how == "auto"))}


def _gated_here(document, markers) -> bool:
    """Whether a finished Gate step of this notebook already counts these markers: how they were set is settled."""
    from plexora.plugins.scimap.server import lineage

    return any(c.get("tool") == "gate" and lineage.is_done(c) and _counted(document["id"], c["id"], markers)
               for c in document["cells"])


def _open(document, work, markers, again) -> dict:
    """`{marker: [image]}`: where a gate is still to be set. `again`: also where one was fitted, not set by hand."""
    from plexora.plugins.scimap.server import gates, tools

    source_of = gates.sources(document, work)
    if not source_of["gated"]:
        raise RunError("precondition_missing", "No image of this data is tied to a project in Plexora, so there is "
                                               "nowhere to keep its gates. Match the images in Edit data settings.")
    need = gates.ungated(source_of, markers)
    if again:
        for marker, images in _fitted(document, work, markers, source_of["gated"]).items():
            need[marker] = sorted(set(need.get(marker) or []) | set(images))
    need = {m: need[m] for m in markers if need.get(m)}
    if need and tools._rna(work):  # noqa: SLF001
        # Two minutes of fitting, then "the viewer's image has no such marker" of each of nine images (2026-12-30).
        raise RunError("invalid_input", "This data counts genes; a gate is for a stain. A cell expresses a gene when it holds a "
                                        f"count of it: in a script, positive(\"{next(iter(need))}\") says which cells do. Cell "
                                        "types come from Clustering, Find markers and Name groups.")
    return need


def route(notebook_id, markers, method=None, *, again=False, credits_left=None, session=None) -> dict:
    """`{method: "images"|"values"|None, markers, open, why, credits, by_value, runs, replaces}`: how a request would
    be carried out. `method` None: every gate is there. `why`: what keeps it from the images. `by_value`: markers the
    images cannot show, fitted to the values beside it. `replaces`: markers whose fitted gates it would set again."""
    document, work = _data(notebook_id)
    markers = channels(work, markers)
    need = _open(document, work, markers, again)
    out = {"markers": markers, "open": need, "method": VALUES if need else None, "by_value": []}
    if method == VALUES or not need:
        return out
    said = _priced(notebook_id, document, work, need, session)
    if not said.get("why") and credits_left is not None and said["credits"] > credits_left:
        said = {"why": f"gating on the images may take {said['credits']} credits, more than this message may use"}
    if said.get("why"):
        return {**out, **said}
    kept = _open(document, work, markers, False) if again else need
    return {**out, **said, "method": IMAGES, "replaces": [m for m in need if set(need[m]) - set(kept.get(m) or ())
                                                          and m not in said["by_value"]]}


def _priced(notebook_id, document, work, want, session=None) -> dict:
    """`_on_images` for the gates of `want` (`{marker: [image]}`), asked again only after a while."""
    from plexora.plugins.scimap.server import gates, markernames

    of = gates.sources(document, work)["projects"]
    # Each project with the markers open in it: a marker gated there already is not gated again.
    per: dict = {}
    for marker, images in want.items():
        for image in images:
            held = per.setdefault(of[image], [])
            if marker not in held:
                held.append(marker)
    key = (notebook_id, json.dumps(per, sort_keys=True))
    with _LOCK:
        held = _ROUTES.get(key)
    if held is None or time.monotonic() - held[0] > FRESH_S:
        held = (time.monotonic(), _on_images(session or _session(), per, markernames.names(document)))
        with _LOCK:
            _ROUTES.clear()
            _ROUTES[key] = held
    return held[1]


def _unchecked(notebook_id, markers, session) -> dict:
    """What to say of the gates that are there and were only fitted to the values: `{check_on_images: {markers,
    credits}}` where the images could settle them, `{why}` where they cannot, `{}` when there are none."""
    from plexora.plugins.scimap.server import gates

    try:
        document, work = _data(notebook_id)
        fitted = _fitted(document, work, markers, gates.sources(document, work)["gated"])
        if not fitted:
            return {}
        said = _priced(notebook_id, document, work, fitted, session)
    except Exception:  # noqa: BLE001 -- a word beside the gates; they stand without it
        log.debug("the fitted gates could not be priced", exc_info=True)
        return {}
    if said.get("why"):
        return {"why": said["why"]}
    return {"check_on_images": {"markers": [m for m in fitted if m not in said["by_value"]], "credits": said["credits"]}}


def _cell_ids(projects) -> dict:
    """`{project: column}`: the cell id of each project whose record names none, as Plexora's own import reads it
    from the column names. Without one, no gate can be kept for the project."""
    from plexora import api
    from plexora.server.models.adapters.classify import guess_roles

    out = {}
    for project in projects:
        info = api.project_info(project)
        if not (info.get("roles") or {}).get("cell_id"):
            column = guess_roles(info.get("metadata_columns") or ()).get("cell_id")
            if column:
                out[project] = column
    return out


def keepable(notebook_id) -> None:
    """The images' tables name their cells, so the viewer can keep a gate for them."""
    from plexora import api
    from plexora.plugins.scimap.server import gates

    document, work = _data(notebook_id)
    for project, column in _cell_ids(dict.fromkeys(gates.sources(document, work)["projects"].values())).items():
        api.update_project(project, roles={"cell_id": column})


def _on_images(session, per, names=None) -> dict:
    """`{credits, by_value, runs}` when Auto Gating can run on `per` (`{project: [marker]}`), else `{why}`. `runs`:
    the arguments of each session it takes."""
    from plexora.agent import registry
    from plexora.plugins.gating import capabilities_session as gating
    from plexora.plugins.scimap.server.context import images_missing

    projects = list(per)
    markers = list(dict.fromkeys(m for held in per.values() for m in held))
    if images_missing(projects):
        return {"why": NOT_HERE}

    def own(project) -> dict:
        return {shown: name for name, shown in ((names or {}).get(project) or {}).items()}

    try:
        gaps = gating.setup_needs(session, projects, confirmations=False)
        if gaps and (set(gaps["keys"]) != {CELL_ID} or len(_cell_ids(projects)) < len(gaps["projects"])):
            return {"why": f"the images' tables do not say their {_names(gaps['labels']).lower()}"}
        # Each project is asked by its own table's names (markernames.py), and answers in the notebook's.
        lacks = {p: _unseen(gating, session, p, held, own(p)) for p, held in per.items()}
    except Exception:  # noqa: BLE001 -- an image that cannot be read: the values still can
        log.debug("the images could not be read for gating", exc_info=True)
        return {"why": "the images could not be read"}
    # One gate a marker and image, so a marker missing from any image is fitted rather than gated two ways.
    lacking = sorted({m for held in lacks.values() for m in held})
    seen = [m for m in markers if m not in lacking]
    if not seen:
        return {"why": "the images have no channel named after these markers"}
    alike = all(set(held) == set(markers) for held in per.values()) and not any(own(p) for p in projects)
    group = _dataset_of(projects) if alike else None
    runs = [{"dataset": group, "project": projects[0], "markers": seen}] if group else \
        [{"project": p, "markers": [own(p).get(m, m) for m in per[p] if m in seen]} for p in projects if set(per[p]) & set(seen)]
    total = 0
    for run in runs:
        said = registry.invoke(session, "ai.balance", {"kind": "gating", **run})
        if not said.get("ok"):
            return {"why": _because(said)}
        priced = ((said.get("result") or {}).get("estimates") or {}).get("gating") or {}
        if priced.get("unavailable") or priced.get("blocked"):
            return {"why": str(priced.get("unavailable") or priced["blocked"]).rstrip(".")}
        total += int(priced.get("credits") or 0)
        if total > float(said["result"].get("available_credits") or 0):
            return {"why": f"gating on the images may take {total} credits, more than are left"}
    return {"credits": total, "by_value": lacking, "runs": runs}


def _unseen(gating, session, project, markers, own) -> list:
    """The markers of `markers` no channel of the project's image shows."""
    asked = {own.get(m, m): m for m in markers}
    match = gating.channel_match(SimpleNamespace(session=session), [project], list(asked))
    return [asked.get(n, n) for held in match["unmatched"].values() for n in held]


def _because(outcome) -> str:
    code = (outcome.get("error") or {}).get("code")
    return "this licence does not include gating on the images" if code == "license_required" \
        else "gating on the images could not be started"


def _dataset_of(projects) -> str | None:
    """The library's dataset made of exactly these projects: its images are then gated as one session."""
    from plexora import api

    if len(projects) < 2:
        return None
    try:
        return next((d["id"] for d in api.list_datasets() if set(d.get("projects") or ()) == set(projects)), None)
    except Exception:  # noqa: BLE001 -- one session an image does the same work
        return None


def request(notebook_id, arguments, *, credits_left=None) -> dict | None:
    """`{markers, credits}` when a call would gate on the images, which spends credits; None when it would not.
    `replaces`: the markers whose gates it would set in place of the ones that are there."""
    try:
        said = route(notebook_id, arguments.get("markers"), arguments.get("method"),
                     again=bool(arguments.get("again")), credits_left=credits_left)
    except Exception:  # noqa: BLE001 -- the call itself says what is wrong
        log.debug("no route for a gating call", exc_info=True)
        return None
    if said["method"] != IMAGES:
        return None
    return {"markers": [m for m in said["open"] if m not in said["by_value"]], "credits": said["credits"],
            **({"replaces": said["replaces"]} if said["replaces"] else {})}


# -- setting them -------------------------------------------------------------------------------


def gate(notebook_id, markers, method=None, *, again=False, after=None, by=None, on_step=None, on_look=None, call=None,
         credits_left=None, clean=True) -> dict:
    """Every marker of `markers` gated in every image, as one Gate step. Returns what was set, how, and how many
    cells are positive (`{cell_id, step, set_on, why_not_images, check_on_images, gates, both, credits}`).
    `on_look(cell_id, stage, projects)` hears the images being gated in the viewer start and end, so the page can
    show it live."""
    from plexora.plugins.scimap.server import agentsteps, notebooks

    session = getattr(call, "session", None)
    session = getattr(session, "_session", session) or _session()
    way = route(notebook_id, markers, method, again=again, credits_left=credits_left, session=session)
    first = agentsteps.clean_first(notebook_id, by=by, after=after, on_step=on_step) if clean else None
    if first:
        after = first["after"]
        way = route(notebook_id, markers, method, again=again, credits_left=credits_left, session=session)
    names = way["markers"]
    # Gates that were there and only fitted: used, and said once in a notebook. Not after a no to the images.
    told = again or method == VALUES or way.get("why") or _gated_here(_data(notebook_id)[0], names)
    fitted = {} if told else _unchecked(notebook_id, names, session)
    offer = {k: v for k, v in fitted.items() if k == "check_on_images"}
    cell_id, state = _step(notebook_id, after, by)
    if way["method"] is None and state in ("done", "theirs") and _counted(notebook_id, cell_id, names):
        if on_step:
            on_step(cell_id, "reused")
        if fitted:
            _keep_why(notebook_id, cell_id, fitted.get("why"))
        return {"cell_id": cell_id, "status": "done", "reused": True, "set_on": "already set",
                **({"why_not_images": fitted["why"]} if fitted.get("why") else {}), **offer,
                **_said(notebook_id, cell_id, names)}
    if state == "theirs":
        cell_id = _add(notebook_id, after, by)
    if on_step:
        on_step(cell_id, "started")

    def run(drafts):
        notebooks.apply_ops(notebook_id, [{"op": "set_params", "id": cell_id, "agent": True, "params": {
            "marker": names[0], "markerB": names[1] if len(names) > 1 else None, "drafts": drafts, "refresh": True}}])
        return agentsteps._run(notebook_id, cell_id, confirm=True,  # noqa: SLF001
                               by=(by or {}).get("kind") or "agent")

    spent, why = 0.0, way.get("why") or fitted.get("why")
    try:
        keepable(notebook_id)
        if way["method"] == IMAGES:
            looked = _look(call, session, way, (lambda *a: on_look(cell_id, *a)) if on_look else None)
            spent, why = looked["credits"], looked["why"] or why
        document, work = _data(notebook_id)
        left = _open(document, work, names, again and way["method"] == VALUES)
        ran = run(_fits(notebook_id, cell_id, left))
        if ran["status"] == "done" and left and any(set(left.get(m) or ()) != set(work_images(document, work))
                                                    for m in names):
            ran = run({})  # a save counts the gates it wrote: the ones that were there are counted with them
    except Exception:
        if on_step:
            on_step(cell_id, "failed")
        raise
    if ran["status"] == "done":
        _keep_why(notebook_id, cell_id, why)
    if on_step:
        on_step(cell_id, ran["status"])
    out = {"cell_id": cell_id, **ran, **({"quality_first": first["said"]} if first else {})}
    if spent:
        out["credits"] = spent
    if ran["status"] != "done":
        return out
    if why:
        out["why_not_images"] = why
    out.update(offer)
    out.update(_said(notebook_id, cell_id, names))
    looked_at = any(ON_IMAGE in str(g.get("gate")) for g in out["gates"])
    fitted = any(FITTED in str(g.get("gate")) for g in out["gates"])
    out["set_on"] = "already set" if way["method"] is None else "the images, the rest on the values" \
        if looked_at and fitted else "the images" if looked_at else "the values"
    return out


def _keep_why(notebook_id, cell_id, why) -> None:
    """The step keeps why its gates were not set on the images, as long as that is so."""
    from plexora.plugins.scimap.server import notebooks, store

    if (notebooks._find(store.load(notebook_id), cell_id).get("not_on_images") or None) == (why or None):  # noqa: SLF001
        return

    def change(document):
        cell = notebooks._find(document, cell_id)  # noqa: SLF001
        cell.pop("not_on_images", None)
        if why:
            cell["not_on_images"] = {"why": why, "add": why == NOT_HERE}
    store.mutate(notebook_id, change)


def work_images(document, work) -> list:
    from plexora.plugins.scimap.server import gatestep

    return [i["name"] for i in gatestep._images(document, work)]  # noqa: SLF001


def _step(notebook_id, after, by) -> tuple:
    """`(cell_id, state)`: the Gate step to use on the current data. The assistant's own is used again; one a person
    made is read where it is finished, never run over: a new one is added instead."""
    from plexora.plugins.scimap.server import notebooks, store

    document = store.load(notebook_id)
    data_id = document.get("data_current") or notebooks.MAIN
    states = {c["id"]: c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]}
    for cell in reversed(document["cells"]):
        if cell.get("tool") != "gate" or notebooks.data_id_of(document, cell) != data_id:
            continue
        own = by and (cell.get("by") or {}).get("kind") == by.get("kind")
        if own and not (cell.get("params") or {}).get("drafts"):
            return cell["id"], states.get(cell["id"])
        if states.get(cell["id"]) == "done":
            return cell["id"], "theirs"
    return _add(notebook_id, after, by), "new"


def _add(notebook_id, after, by) -> str:
    from plexora.plugins.scimap.server import notebooks

    op = {"op": "add_cell", "tool": "gate", "params": {}, "offer": True, **({"after": after} if after else {}),
          **({"by": by} if by else {})}
    notebooks.apply_ops(notebook_id, [op])
    return op["_created"]


def _fits(notebook_id, cell_id, need) -> dict:
    """The page's Auto gate for what is open: `{marker: {image: {value, gmm}}}`."""
    from plexora.plugins.scimap.server import gatestep

    if not need:
        return {}
    try:
        found = gatestep.gmm(notebook_id, list(need), cell_id=cell_id)
    except ValueError as exc:
        raise RunError("not_available", str(exc)) from exc
    lacking = [m for m in need if not any(i in (found.get(m) or {}) for i in need[m])]
    if lacking:
        raise RunError("invalid_input", f"No gate could be fitted for {_names(lacking)}: set it by hand on the page.")
    return {m: {i: {"value": found[m][i], "gmm": True} for i in need[m] if i in found[m]} for m in need}


def _look(call, session, way, on_look=None) -> dict:
    """Auto Gating in the viewer, waited for: `{credits, why}`. It is stopped where it would wait for someone, and
    with the conversation; what it decided by then stands."""
    from plexora.agent import jobs, registry
    from plexora.ai.harness.capabilities import run_id_for

    if on_look:
        try:
            return _look(call, session, {**way, "tell": on_look})
        finally:
            on_look("done", [])
    done = {"credits": 0.0, "why": None}
    for run in way["runs"]:
        sent = registry.invoke(session, "ai.run_session",
                               {"kind": "gating", **START, **run},
                               policy=getattr(call, "policy", None), audit=getattr(call, "audit", None),
                               link=getattr(call, "link", None), notify=getattr(call, "notify", None))
        if not sent.get("ok"):
            done["why"] = _because(sent)
            break
        if way.get("tell"):
            way["tell"]("started", _shown(run))
        job_id, asked_to_stop = sent["result"]["job_id"], None
        store = jobs.store()
        while True:
            record = store.wait(job_id, 0.5) or {}
            if record.get("status") in jobs.TERMINAL:
                break
            message = str((record.get("progress") or {}).get("message") or "")
            stopped = call is not None and call.cancelled()
            if call is not None and message and not stopped:
                call.progress(None, None, message)
            if asked_to_stop is None and (stopped or message == _WAITING):
                asked_to_stop = "stopped" if stopped else "a question was left open in the viewer"
                registry.invoke(session, "ai.run_control", {"run_id": run_id_for(job_id), "action": "stop"})
                if stopped:
                    store.cancel(job_id)
        summary = record.get("result") or {}
        done["credits"] += float(summary.get("charged_credits") or 0)
        if asked_to_stop == "stopped":
            raise RunError("conflict", "Gating was stopped. The gates set so far are kept.")
        if asked_to_stop or summary.get("status") != "done":
            done["why"] = asked_to_stop or str(summary.get("reason") or (record.get("error") or {}).get("message")
                                               or "it did not finish").rstrip(".")
            break
    return done


def _shown(run) -> list:
    """The projects one session gates, the one it starts on first."""
    from plexora import api

    group = next((d.get("projects") or [] for d in api.list_datasets() if d["id"] == run["dataset"]), []) \
        if run.get("dataset") else []
    return list(dict.fromkeys([run["project"], *group]))


def _table(notebook_id, cell_id, name):
    from plexora.plugins.scimap.server import agentsteps, notebooks, results

    work = notebooks.work_for(agentsteps._document(notebook_id), cell_id)  # noqa: SLF001
    try:
        with notebooks._reading(work["path"]):  # noqa: SLF001
            return results._uns_frame(work["path"], name).to_dict("records")  # noqa: SLF001
    except (KeyError, OSError):
        return []


def _counted(notebook_id, cell_id, markers) -> bool:
    """Whether the step's table already counts every one of `markers`."""
    return set(markers) <= {str(r.get("marker")) for r in _table(notebook_id, cell_id, "gateSummary")}


def _share(rows, field) -> str:
    """A share of all the cells, as a cell type step counts them, then the middle image and the range when there are several."""
    from statistics import median

    part, cells = [100.0 * float(r[field]) for r in rows], [float(r.get("cells") or 1) for r in rows]
    said = f"{sum(p * n for p, n in zip(part, cells)) / sum(cells):.1f}% of cells"
    return said if len(part) == 1 else f"{said} (median image {median(part):.1f}%, from {min(part):.1f} to {max(part):.1f}%)"


#: Statistics, not biology: a share this small or large is a gate with nothing on one side, and an image whose odds
#: of a positive cell are this many times off the middle image's stands apart.
_NONE, _ALL, _APART = 0.001, 0.9, 5.0


def _doubts(marker, rows, image="imageid") -> list:
    """Why a marker's gate may be wrong, from the share of positive cells in each image."""
    from statistics import median

    share = {str(r.get(image)): float(r["fraction"]) for r in rows}
    said = []
    for words, odd in (("almost no positive cells", [i for i, f in share.items() if f < _NONE]),
                       ("almost every cell positive", [i for i, f in share.items() if f > _ALL])):
        if odd:
            said.append(f"{marker}: {words} in {_names(odd[:4])}{' and more' if len(odd) > 4 else ''}")
    inside = {i: f / (1 - f) for i, f in share.items() if _NONE <= f <= _ALL}
    if len(inside) > 2:
        middle = median(inside.values())
        apart = [i for i, odds in inside.items() if max(odds / middle, middle / odds) > _APART]
        if apart:
            said.append(f"{marker}: {_names(apart[:4])}{' and more' if len(apart) > 4 else ''} far from the other images "
                        f"({', '.join(f'{100 * share[i]:.1f}%' for i in apart[:4])})")
    return said


def doubted(notebook_id, typed) -> list:
    """What looks wrong with the gates fitted to the values that the Cell types step `typed` names cells by, on a
    panel large enough for clusters to check them. A gate set on the images or by a person was looked at."""
    from plexora.plugins.scimap.server import agentsteps, gatestep, notebooks, panelcheck

    document = agentsteps._document(notebook_id)  # noqa: SLF001
    work, data_id = notebooks.work_for(document, typed), notebooks.data_id_of(document, typed)
    if len(work.get("markers") or ()) <= panelcheck.FEW:
        return []
    rules = str((notebooks._find(document, typed).get("params") or {}).get("rules") or "")  # noqa: SLF001
    listed = gatestep._images(document, work)  # noqa: SLF001
    for cell in reversed(document["cells"]):
        if cell.get("tool") != "gate" or notebooks.data_id_of(document, cell) != data_id:
            continue
        rows = _table(notebook_id, cell["id"], "gateSummary")
        named = [m for m in dict.fromkeys(str(r.get("marker")) for r in rows)
                 if re.search(rf"(?<![\w-]){re.escape(m)}(?![\w-])", rules)]
        how = _set_by(document, listed, {m: {i["name"]: True for i in listed} for m in named})
        return [d for m in named if "auto" in (how.get(m) or {}).values()
                for d in _doubts(m, [r for r in rows if str(r.get("marker")) == m],
                                 work.get("image_column") or "imageid")]
    return []


def _said(notebook_id, cell_id, markers) -> dict:
    """What the step found: the share of cells above each gate, who set it, and for the first two markers how many
    cells are above both, which a naming rule has to settle."""
    from plexora.plugins.scimap.server import agentsteps, gatestep, notebooks

    document = agentsteps._document(notebook_id)  # noqa: SLF001
    listed = gatestep._images(document, notebooks.work_for(document, cell_id))  # noqa: SLF001
    how = _set_by(document, listed, {m: {i["name"]: True for i in listed} for m in markers})
    words = {"auto": FITTED, "ai": ON_IMAGE}
    rows = _table(notebook_id, cell_id, "gateSummary")
    out = {"step": agentsteps._number(document, cell_id), "images": len(listed), "gates": []}  # noqa: SLF001
    for m in markers:
        mine = [r for r in rows if str(r.get("marker")) == m]
        by = collections.Counter(words.get((how.get(m) or {}).get(i["name"]), BY_HAND) for i in listed)
        said = next(iter(by)) if len(by) == 1 else ", ".join(
            f"{way} in {n} image{'s' if n != 1 else ''}" for way, n in sorted(by.items()))
        out["gates"].append({"marker": m, "positive": _share(mine, "fraction"), "gate": said} if mine
                            else {"marker": m, "positive": None})
    pair = [r for r in _table(notebook_id, cell_id, "gateSummary_pairs")
            if [str(r.get("xMarker")), str(r.get("yMarker"))] == markers[:2]] if len(markers) > 1 else []
    work = notebooks.work_for(document, cell_id)
    doubts = [d for m in markers for d in _doubts(m, [r for r in rows if str(r.get("marker")) == m],
                                                  work.get("image_column") or "imageid")]
    if doubts:
        from plexora.plugins.scimap.server import panelcheck

        many = len(work.get("markers") or ()) > panelcheck.FEW
        out["doubt"] = {"gates": doubts[:6], "meaning": "The tissue differs, or the staining or the gate failed. " + (
            "Naming the cells sets clusters against the types where this could matter: read its `in_doubt`." if many else
            "This panel is too small for clusters to settle it: say it in the answer when it could change it.")}
    unsure = _to_review(document, listed, markers)
    if unsure:
        out["to_review"] = {"gates": unsure, "of": len(listed) * len(markers),
                            "meaning": "The staining did not settle these gates. The answer says how many a person "
                                       "should check in the viewer."}
    if pair:
        out["both"] = f"{markers[0]} and {markers[1]}: {_share(pair, 'bothPositiveFraction')} are above both gates"
    return out
