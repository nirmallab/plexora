"""Guided or Custom analysis: the guided workflow's state machine.

`document["workflow"]` holds only what a person decided:

    {mode: null | "guided" | "custom", guide, status: "active" | "completed" | "exited",
     choices: {stage: option}, skipped: [stage], reached: int,
     started_at, completed_at, exited_at}

Everything else is derived on every view from the guide's own definition
(`guide.resolve` / `guide.state`: `requires`, `when`, `optional`, `choose`,
`done_when`) and the notebook as it is, so two tabs and a reopen agree and
there is no second definition of the sequence.

A stage's status, first match wins (`p` is the first unresolved required
stage, `reached` the furthest `p` has been):

    running / failed   its step is queued or running / failed, nothing done before
    outdated           done, and marked stale (input or data changed)
    done               its done_when holds
    skipped            the person skipped it
    blocked            it cannot run on this data (the reason, and the stage that
                       would provide what it lacks)
    current            index == p
    available          index <= reached (or optional, once reached), unresolved
    locked             index > reached

"Resolved" is done, outdated, skipped or blocked. Optional stages never hold
the pointer back and are not needed for completion. Completion is sticky:
nothing after it locks a tool again. A notebook made before this module, or
by an agent, is Custom.

The lock is enforced here (`may_add`), from `notebooks.apply_ops` and the
agent capability alike: while guided and active, a tool is added only when
its stage is at or before `reached`; Regions and Subset (the top bar's data
helpers) always. Existing steps stay editable and runnable at all times.
"""

from __future__ import annotations

import time

from plexora.plugins.scimap.server.adapter import RunError

GUIDED, CUSTOM = "guided", "custom"
ACTIVE, COMPLETED, EXITED = "active", "completed", "exited"
#: The top bar's data helpers: always open.
HELPERS = frozenset({"regions", "subset", "prepare"})
RESOLVED = frozenset({"done", "outdated", "skipped", "blocked"})


def stored(document) -> dict:
    wf = document.get("workflow")
    if not isinstance(wf, dict):
        # Before Guided/Custom existed: every tool open.
        return {"mode": CUSTOM, "status": None, "legacy": True}
    return {"mode": wf.get("mode"), "guide": wf.get("guide"), "status": wf.get("status"),
            "choices": dict(wf.get("choices") or {}), "skipped": list(wf.get("skipped") or []),
            "reached": int(wf.get("reached") or 0), "started_at": wf.get("started_at"),
            "completed_at": wf.get("completed_at"), "exited_at": wf.get("exited_at")}


def new_notebook() -> dict:
    """What a notebook made from the page starts with: no mode yet, so the page asks."""
    return {"mode": None, "status": None, "choices": {}, "skipped": [], "reached": 0}


def _progress(wf):
    """The guide engine's progress shape for this workflow's guide."""
    from plexora.plugins.scimap.server import guide

    entry = {"choices": wf.get("choices") or {}}
    if wf.get("started_at"):
        entry["started"] = wf["started_at"] * 1000.0
    return guide.normal({"guides": {wf["guide"]: entry}})


def pick_guide(document, work, bits) -> str | None:
    """The guide written for this kind of data (the one the guide list recommends)."""
    from plexora.plugins.scimap.server import guide

    listed = guide.catalog(document, work, bits, {})["guides"]
    best = next((g for g in listed if g["recommended"]), None) or (listed[0] if listed else None)
    return best["id"] if best else None


def _tools_of(stage) -> list:
    if stage.get("choose"):
        return [o.get("tool") for o in stage["choose"]["options"] if o.get("tool")]
    return [stage["tool"]] if stage.get("tool") else []


def _intros(guide_id, ctx):
    """`intro_of(module_id) -> {what, why, how} | None`: each module's `intro:`
    block, its words filled for this notebook's data (cells, spots or bins)."""
    from plexora.plugins.scimap.server import guide

    try:
        _raw, cat = guide._definition(guide_id)
        table = guide._slots(ctx)
    except Exception:  # noqa: BLE001 -- a step without its intro still opens
        return lambda _module: None

    def intro_of(module_id):
        block = (cat.modules.get(module_id) or {}).get("intro") if module_id else None
        if not isinstance(block, dict):
            return None
        out = {key: guide._fill(" ".join(str(block[key]).split()), table)
               for key in guide.INTRO_KEYS if block.get(key)}
        return out or None
    return intro_of


def stages(document, work, bits, wf=None) -> list:
    """The workflow's stages in order with their derived status (see module doc)."""
    from plexora.plugins.scimap.server import guide

    wf = wf or stored(document)
    if not wf.get("guide"):
        return []
    progress = _progress(wf)
    resolved = guide.resolve(wf["guide"], document, work, bits, progress)
    standing = guide.state(wf["guide"], document, work, bits, progress)
    cells = list((bits or {}).get("cells") or document.get("cells") or [])
    # The tool of each stage (and of each option), from the guide's own plan.
    ctx = guide._ctx(document, work, bits, progress, wf["guide"])
    _raw, _expanded, planned = guide._plan(wf["guide"], ctx)
    tool_of, module_of = {}, {}
    for stage in planned:
        if stage["options"] is None:
            tool_of[stage["id"]] = stage["tool"]
            module_of[stage["id"]] = stage.get("module")
        else:
            for option in stage["options"]:
                tool_of[(stage["id"], option["id"])] = option["tool"]
                module_of[(stage["id"], option["id"])] = option.get("module")
    intro_of = _intros(wf["guide"], ctx)
    out = []
    for item in resolved["stages"]:
        sid = item["id"]
        st = standing["stages"].get(sid) or {}
        if item.get("choose"):
            options = [{"id": o["id"], "title": o["title"], "summary": o["summary"],
                        "tool": tool_of.get((sid, o["id"])),
                        "intro": intro_of(module_of.get((sid, o["id"]))),
                        "recommended": bool((st.get("options") or {}).get(o["id"], {}).get("recommended")),
                        "done": bool((st.get("options") or {}).get(o["id"], {}).get("done"))}
                       for o in item["choose"]["options"]]
            chosen = wf["choices"].get(sid)
            if chosen not in {o["id"] for o in options}:
                chosen = next((o["id"] for o in options if o["done"]), None)
            tool = next((o["tool"] for o in options if o["id"] == chosen), None)
            stage = {"id": sid, "title": item["title"], "summary": item["summary"], "optional": item["optional"],
                     "requires": item["requires"], "choose": {"prompt": item["choose"]["prompt"],
                                                              "options": options, "chosen": chosen},
                     "tool": tool,
                     "intro": next((o["intro"] for o in options if o["id"] == chosen), None)}
        else:
            stage = {"id": sid, "title": item["title"], "summary": item["summary"], "optional": item["optional"],
                     "requires": item["requires"], "choose": None, "tool": tool_of.get(sid),
                     "intro": intro_of(module_of.get(sid))}
        if not _tools_of(stage) and not stage["tool"]:
            continue  # a teaching stage with no step (welcome, export notes): not part of the workflow
        mine = [c for c in cells if c.get("tool") in (_tools_of(stage) or [stage["tool"]])]
        states = [ctx.state_of(c) for c in mine]
        stage["cells"] = [c["id"] for c in mine]
        if any(s in ("queued", "running") for s in states):
            status = "running"
        elif st.get("outdated"):
            status, stage["reason"] = "outdated", st.get("outdated_reason") or ""
        elif st.get("done"):
            status = "done"
        elif "failed" in states:
            status = "failed"
        elif sid in wf["skipped"]:
            status = "skipped"
        elif stage["tool"] and not st.get("available", True):
            status = "blocked"
            stage["reason"] = st.get("reason") or ""
            stage["provided_by"] = st.get("link_stage")
        else:
            status = None
        stage["status"] = status
        out.append(stage)
    # Blocked means the data lacks what a stage reads although the stages it
    # requires are resolved; while one of those is still to do, the stage is
    # simply not open yet (it would otherwise count as resolved and move the
    # pointer past steps nobody has done).
    status_of = {s["id"]: s["status"] for s in out}
    for stage in out:
        if stage["status"] == "blocked" and any(status_of.get(r) not in RESOLVED for r in stage["requires"]):
            stage["status"] = None
            status_of[stage["id"]] = None
    # The pointer: the first required stage not resolved.
    pointer = next((i for i, s in enumerate(out) if not s["optional"] and s["status"] not in RESOLVED), len(out))
    reached = max(wf.get("reached") or 0, pointer)
    for i, stage in enumerate(out):
        stage["index"] = i + 1
        if stage["status"] is None:
            if i == pointer:
                stage["status"] = "current"
            elif i <= reached or (stage["optional"] and i <= pointer):
                stage["status"] = "available"
            else:
                stage["status"] = "locked"
    return out


def view(document, work, bits) -> dict:
    """What the page draws: `{mode, status, guide, stages, current, next, reached, completed}`."""
    wf = stored(document)
    out = {"mode": wf.get("mode"), "status": wf.get("status"), "guide": wf.get("guide"),
           "legacy": bool(wf.get("legacy"))}
    if wf.get("mode") != GUIDED or not wf.get("guide"):
        return out
    listed = stages(document, work, bits, wf)
    pointer = next((i for i, s in enumerate(listed) if not s["optional"] and s["status"] not in RESOLVED),
                   len(listed))
    required = [s for s in listed if not s["optional"]]
    done = sum(1 for s in required if s["status"] in RESOLVED)
    current = listed[pointer] if pointer < len(listed) else None
    following = next((s for s in listed[pointer + 1:] if not s["optional"]), None) if current else None
    out.update(stages=listed, reached=max(wf.get("reached") or 0, pointer),
               pointer=pointer, progress={"done": done, "total": len(required)},
               current=current["id"] if current else None,
               next={"id": following["id"], "index": following["index"], "title": following["title"]}
               if following else None,
               complete=current is None)
    return out


#: Which guided steps' intros were read: one person's interface state, kept
#: in the notebook's `meta` table beside the document (no revision, never
#: exported), so a reopen, a second tab or another browser agree.
INTROS_KEY = "intros_seen"


def intros_seen(notebook_id) -> list:
    from plexora.plugins.scimap.server import store

    try:
        value = store.get_meta(notebook_id, INTROS_KEY, [])
    except Exception:  # noqa: BLE001 -- shown again, never an error
        return []
    return [str(v) for v in value] if isinstance(value, list) else []


def mark_intro_seen(notebook_id, stage) -> list:
    """Remember that `stage`'s intro (or several, a list) was read; the list."""
    from plexora.plugins.scimap.server import store

    asked = stage if isinstance(stage, list) else [stage]
    asked = [str(s) for s in asked if isinstance(s, str) and s and len(s) <= 80][:64]
    if not asked:
        raise RunError("invalid_input", "Name the step whose intro was read.")

    def add(value):
        listed = [str(v) for v in value] if isinstance(value, list) else []
        return listed + [s for s in asked if s not in listed]
    return store.update_meta(notebook_id, INTROS_KEY, add, [])


def sync(document, work, bits) -> dict | None:
    """The stored changes the derived state calls for (a pointer that moved
    on, completion), or None. Applied by the caller in one write."""
    wf = stored(document)
    if wf.get("mode") != GUIDED or wf.get("status") != ACTIVE or not wf.get("guide"):
        return None
    shown = view(document, work, bits)
    change = {}
    if shown.get("reached", 0) > (wf.get("reached") or 0):
        change["reached"] = shown["reached"]
    if shown.get("complete"):
        change.update(status=COMPLETED, completed_at=time.time())
    return change or None


def may_add(document, work, bits, tool_id) -> tuple[bool, str, dict]:
    """`(allowed, why, detail)` for adding a step of `tool_id` now."""
    wf = stored(document)
    if wf.get("mode") != GUIDED or wf.get("status") != ACTIVE or tool_id in HELPERS:
        return True, "", {}
    listed = stages(document, work, bits, wf)
    reached = max([wf.get("reached") or 0] + [i for i, s in enumerate(listed) if s["status"] == "current"])
    for i, stage in enumerate(listed):
        tools_here = _tools_of(stage) if stage.get("choose") else [stage["tool"]]
        if tool_id not in tools_here:
            continue
        if i <= reached or stage["status"] not in ("locked",):
            return True, "", {}
        return False, f"Opens at step {stage['index']}: {stage['title']}.", {"stage": stage["id"],
                                                                            "index": stage["index"]}
    return False, "Opens when the guided analysis is finished, or switch to Custom analysis.", {}


def check_add(document, tool_id) -> None:
    """Refuse an add the guided workflow does not allow yet (`workflow_locked`)."""
    wf = stored(document)
    if wf.get("mode") != GUIDED or wf.get("status") != ACTIVE or tool_id in HELPERS:
        return
    from plexora.plugins.scimap.server import notebooks

    work = notebooks.work_of(document)
    ok, why, detail = may_add(document, work, notebooks.workflow_bits(document), tool_id)
    if not ok:
        raise RunError("workflow_locked", why, detail,
                       action={"label": "Switch to Custom analysis", "kind": "workflow", "target": "custom"})


# -- events --------------------------------------------------------------------------------------------------


def apply(document, op, work=None, bits=None) -> None:
    """One workflow event, applied to `document` in place."""
    kind = op.get("op")
    wf = document.get("workflow") if isinstance(document.get("workflow"), dict) else new_notebook()
    now = time.time()
    if kind == "choose_mode":
        mode = op.get("mode")
        if mode not in (GUIDED, CUSTOM):
            raise RunError("invalid_input", "Choose Guided or Custom analysis.")
        if mode == GUIDED:
            if not wf.get("guide"):
                from plexora.plugins.scimap.server import notebooks

                work = work if work is not None else notebooks.work_of(document)
                wf["guide"] = op.get("guide") or pick_guide(document, work, bits)
            if not wf.get("guide"):
                raise RunError("not_available", "There is no guided analysis for this kind of data yet.")
            wf.update(mode=GUIDED, status=COMPLETED if wf.get("completed_at") else ACTIVE,
                      started_at=wf.get("started_at") or now)
        else:
            wf.update(mode=CUSTOM, status=EXITED if wf.get("mode") == GUIDED else None,
                      exited_at=now if wf.get("mode") == GUIDED else wf.get("exited_at"))
    elif kind in ("skip", "unskip"):
        stage = str(op.get("stage") or "")
        if not stage:
            raise RunError("invalid_input", "Name the step to skip.")
        if stage == "prepare":
            raise RunError("invalid_input", "Prepare the data cannot be skipped: every step reads it.")
        skipped = [s for s in wf.get("skipped") or [] if s != stage]
        if kind == "skip":
            skipped.append(stage)
        wf["skipped"] = skipped
    elif kind == "choose":
        stage, option = str(op.get("stage") or ""), op.get("option")
        choices = dict(wf.get("choices") or {})
        if option:
            choices[stage] = str(option)
        else:
            choices.pop(stage, None)
        wf["choices"] = choices
    else:
        raise RunError("invalid_input", f"unknown workflow op {kind!r}")
    document["workflow"] = wf


def skip_effects(document, work, bits, stage_id) -> list:
    """`[{id, index, title}]`: the later stages that are unavailable for want
    of what `stage_id` provides, so the page can name them before skipping."""
    listed = stages(document, work, bits)
    return [{"id": s["id"], "index": s["index"], "title": s["title"]} for s in listed
            if s.get("provided_by") == stage_id or (s["status"] == "locked" and stage_id in s["requires"]
                                                   and s.get("reason"))]
