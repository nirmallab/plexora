"""Guided or Custom analysis: the guided workflow's state machine.

`document["workflow"]` holds only what a person decided:

    {mode: null | "guided" | "custom", guide, status: "active" | "completed" | "exited",
     choices: {stage: option}, skipped: [stage], reached: int, reached_stage: id,
     started_at, completed_at, exited_at}

`reached_stage` is the stage `reached` points at, so a guide whose stages move
(UMAP before Name the clusters) keeps each notebook's progress; a notebook from
before it is read through the guide's earlier order (`LEGACY_ORDER`).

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

"Resolved" is done, outdated, skipped or blocked: it moves the pointer.
Progress counts less (UX-R5-01): done, outdated (done but stale) and
skipped; never blocked or locked, which are still to do, so the ring never
falls as work is done. A choose stage (Name the cell types) is done only once
the person chose a route or one of its steps ran: data that already holds
gates or clusters is said ("Gates set · 13 of 13 markers"), with its route
card suggested, and is never Done before a run (UX-R5-02, BEGINNER-R5-03,
POWER-USER-R5-07). Check quality's leave-out Subset belongs to Check
quality's stage, so the Next block follows it (UX-R5-12).

Optional stages never hold
the pointer back and are not needed for completion, but the Next after a
stage is the next one in the guide's order, optional or not, so UMAP, Name
the neighborhoods and Neighborhoods by image are reached and can be skipped.
Two stages may share a tool (Name the clusters, Name the neighborhoods): a
step belongs to the stage whose module's done_when names the role of the
column it reads (`source_role`, `source_role_not`), else to the first.

Completion is explicit: once every required stage is resolved the view is
`ready`, and the person finishes with Finish analysis (the `finish` op),
which stores `completed`. Completion is sticky: nothing after it locks a tool
again. A notebook made before this module, or by an agent, is Custom.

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
#: What the progress ring counts (UX-R5-01): the pointer's set without blocked.
COUNTED = frozenset({"done", "outdated", "skipped"})
#: A step whose result exists.
RAN = frozenset({"done", "outdated"})

#: The Cell types route cards (C3, mock-up M4, OWNER-REQ-01, BEGINNER-R4-11):
#: for each option of the identity stage, a plain line of what you do, what
#: follows, and whether it needs the tissue image (D6). Order is the cards'.
ROUTES = {
    # Why gate (owner, 2026-12-06): the threshold between background and signal, then cell types from it.
    "viewer": {"order": 0, "title": "Gate in the image viewer", "tag": "Most precise · takes longer", "tone": "slow",
               "what": "Set each marker's threshold between background and signal, looking at the tissue. "
                       "Cell types are then assigned from these gates.",
               "next": "Next: match markers, then Automatic or your own cell types", "image": True},
    "gating": {"order": 1, "title": "Gate on the data", "tag": "Quick", "tone": "ok",
               "what": "Set each marker's threshold between background and signal on its histogram, with a "
                       "suggested cut. Cell types are then assigned from these gates.",
               # Histograms of the table's own values: no image needed (owner, 2026-12-05).
               "next": "Next: match markers, then Automatic or your own cell types", "image": False},
    "clustering": {"order": 2, "title": "Cluster", "tag": "No gates needed", "tone": "plain",
                   "what": "Group cells with similar markers, then name the groups.",
                   "next": "Next: find markers, then name the groups", "image": False},
}
#: Tools a route opens in the viewer rather than as a step of the notebook: nothing runs here to finish them, so
#: the person's Done does (the `done` op).
VIEWER_TOOLS = frozenset({"gating"})
#: Why a gating route is locked on a table-only project (D6, QA-DATA-21).
NEEDS_IMAGE = "Needs an image"
NEEDS_IMAGE_WHY = ("Gating in the viewer looks at the stained cells, and this project has only a cell table. "
                   "Link an image, gate on the data, or cluster.")

#: A group this small is worth a look before it is named (BEGINNER-R2-05).
TINY_PCT = 0.1
#: One group this large leaves little to name.
DOMINANT_PCT = 90.0
#: More cells flagged than this and the filter may be removing tissue.
FLAGGED_PCT = 25.0
#: Why a stage that reads one role of column cannot run when the data holds none.
NEEDS_ROLE = {"neighborhoods": "Needs neighborhoods: run Recurring neighborhoods first.",
              "clusters": "Needs clusters: run Clustering first."}
#: Each guide's stage order before UMAP moved ahead of Name the clusters and Neighborhoods by image came in
#: (2026-12-10): a stored `reached` index with no `reached_stage` counted stages in this order.
LEGACY_ORDER = {
    "imaging-first-analysis": ("prepare", "quality", "batch", "identity", "celltypes", "markers", "name_groups",
                               "expression", "umap", "composition", "distance", "interaction", "neighborhoods",
                               "name_neighborhoods", "compare"),
    "st-cell-first-analysis": ("prepare", "quality", "normalize", "pca", "cluster", "markers", "name_groups", "umap",
                               "composition", "expression", "distance", "interaction", "neighborhoods",
                               "name_neighborhoods", "svg", "compare"),
    "st-spot-first-analysis": ("prepare", "quality", "normalize", "pca", "cluster", "markers", "name_groups", "umap",
                               "composition", "expression", "neighborhoods", "name_neighborhoods", "svg", "compare"),
}

GROUP_NOUN = {"cluster": ("cluster", "clusters"), "celltypes": ("cell type", "cell types"),
              "name_groups": ("group", "groups"), "neighborhoods": ("neighborhood", "neighborhoods")}


def _names(items) -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return "".join(items)
    shown = items[:3]
    tail = f" and {len(items) - 3} more" if len(items) > 3 else ""
    return (", ".join(shown[:-1]) + " and " + shown[-1]) if not tail else ", ".join(shown) + tail


def check_line(tool, body, document=None, cell=None) -> dict | None:
    """The guided post-run check line (BEGINNER-R2-05): `{tone: ok|warn, text}`
    worked out from a step's result summary, or None when there is nothing
    to check on this kind of result. Only computed values are used. With
    the `document`, Check quality's line says which cells the next step uses."""
    body = body or {}
    if document and cell and (doubt := _caution(document, {**cell, "tool": tool})):
        return {"tone": "warn", "text": doubt}
    if tool in GROUP_NOUN:
        groups = [g for g in body.get("groups") or [] if isinstance(g, dict)]
        if not groups:
            return None
        one, many = GROUP_NOUN[tool]
        bare = body.get("unnamed") if isinstance(body.get("unnamed"), dict) else None
        if bare:
            from plexora.plugins.scimap.server import labelbasis

            if (bare.get("share") or 0) >= labelbasis.MANY_UNNAMED:
                return {"tone": "warn", "text": f"Check this first: {labelbasis.unnamed_line(bare)}"}
            groups = [g for g in groups if str(g["id"]) != str(body.get("unnamed_as", "Unknown"))] or groups
        if len(groups) == 1:
            return {"tone": "warn", "text": f"Check this first: there is only one {one}, so nothing was split."}
        tiny = [g["id"] for g in groups if (g.get("pct") or 0) < TINY_PCT]
        if tiny:
            each = "each hold" if len(tiny) > 1 else "holds"
            lead = f"{many} {_names(tiny)} {each}" if len(tiny) > 1 else f"{one} {tiny[0]} {each}"
            return {"tone": "warn", "text": f"Check this first: {lead} under {TINY_PCT:g}% of cells. "
                                            "Look at them on the tissue before naming."}
        big = max(groups, key=lambda g: g.get("pct") or 0)
        if (big.get("pct") or 0) >= DOMINANT_PCT:
            return {"tone": "warn", "text": f"Check this first: {one} {big['id']} holds {big['pct']:.0f}% of cells, "
                                            f"so the other {many} are small."}
        # "Looks fine" sat under a headline saying two clusters are one cell type, or that a reseed regroups them:
        # the result's own warnings and stability verdict come first.
        warned = [str(w) for w in body.get("warnings") or [] if str(w).strip()]
        if warned:
            said = warned[0]
            first = said.split(" ", 1)[0]
            if first.isalpha() and first[:1].isupper() and first[1:].islower():
                said = said[:1].lower() + said[1:]
            return {"tone": "warn", "text": f"Check this first: {said}"}
        verdict = (body.get("stability") or {}).get("verdict") if isinstance(body.get("stability"), dict) else None
        if verdict in ("unstable", "continuum"):
            return {"tone": "warn", "text": f"Check this first: these {many} may not hold up when the cells are "
                                            "regrouped; see the stability check."}
        return {"tone": "ok", "text": f"Looks fine: {len(groups)} {many}, each with at least {TINY_PCT:g}% of cells."}
    if tool == "quality" and body.get("n_cells"):
        pct = 100.0 * (body.get("flagged") or 0) / max(int(body["n_cells"]), 1)
        uses = next_uses(document, cell) if document is not None else ""
        if document is not None and cell is not None:
            from plexora.plugins.scimap.server import notebooks

            status = notebooks.review_status(document, cell) or {}
            if status.get("state") == "applied" and status.get("n"):
                out_pct = 100.0 * (status.get("excluded") or 0) / max(int(status["n"]), 1)
                kept = status.get("kept")
                if not status.get("excluded"):
                    return {"tone": "ok", "text": "Reviewed: every finding kept." + uses}
                return {"tone": "ok", "text": f"Reviewed: {status['excluded']:,} cells left out ({out_pct:.1f}%), "
                                              f"{kept:,} stay in Passed quality." + uses}
            if notebooks.flags_ignored(document, cell):
                return {"tone": "ok", "text": "Flags ignored." + uses}
        slide = body.get("slide_effect") or {}
        if slide.get("verdict") in ("strong", "some"):
            # The slide effect check (pp.detectBatchEffect): never "Looks fine" beside a technical shift.
            flagged, judged = len(slide.get("flagged") or []), int(slide.get("n_judged") or 0)
            where = f" in {flagged} of {judged} images" if flagged and judged else ""
            return {"tone": "warn", "text": f"Check this first: slide effect {slide['verdict']}{where}. "
                                            f"{pct:.1f}% of cells flagged." + uses}
        if pct > FLAGGED_PCT:
            return {"tone": "warn", "text": f"Check this first: {pct:.1f}% of cells are flagged. "
                                            "Review the findings before leaving them out." + uses}
        return {"tone": "ok", "text": f"Looks fine: {pct:.1f}% of cells flagged." + uses}
    return None


def next_uses(document, quality=None) -> str:
    """UX-R5-04: which cells the next step starts on, after a Check quality
    (`quality`, its step): " Next step uses all 35,000 cells, flagged ones
    included." or " Next step uses the 30,881 cells in Passed quality."."""
    from plexora.plugins.scimap.server import notebooks

    current = document.get("data_current") or notebooks.MAIN
    entry = notebooks.data_object(document, current) or notebooks.data_object(document, notebooks.MAIN) or {}
    n = entry.get("n_cells")
    if not n:
        return ""
    flagged_in = quality is not None and (quality.get("data_id") or notebooks.MAIN) == entry.get("id")
    tail = ", flagged ones included." if flagged_in else "."
    if entry.get("id") == notebooks.MAIN:
        return f" Next step uses all {int(n):,} cells{tail}"
    return f" Next step uses the {int(n):,} cells in {entry.get('name') or 'the filtered data'}{tail}"


def _images_missing(document, bits=None) -> list:
    """The notebook's projects with no tissue image (D6)."""
    if isinstance(bits, dict) and isinstance(bits.get("images_missing"), list):
        return bits["images_missing"]
    from plexora.plugins.scimap.server import context

    try:
        return context.images_missing((document.get("context") or {}).get("projects") or [])
    except Exception:  # noqa: BLE001 -- unknown: nothing locked
        return []


def _route(option_id, images_missing) -> dict | None:
    """A route card's words and lock for one identity option, or None."""
    base = ROUTES.get(option_id)
    if not base:
        return None
    out = {k: base[k] for k in ("order", "tag", "tone", "what", "next")}
    out["card_title"] = base["title"]
    if base["image"] and images_missing:
        out.update(locked=True, tag=NEEDS_IMAGE, tone="lock", reason=NEEDS_IMAGE_WHY,
                   projects=list(images_missing))
    return out


def _cached_check(document, cell) -> dict | None:
    """The check line of a step's shown result, from the cached summary."""
    from plexora.plugins.scimap.server import notebooks, store

    run = notebooks._shown_run(cell)
    if not run or not document.get("id"):
        return None
    try:
        cached = store.get_result(document["id"], run["run_id"])
    except Exception:  # noqa: BLE001
        return None
    return check_line(cell.get("tool"), cached, document, cell) if cached else None


def stored(document) -> dict:
    wf = document.get("workflow")
    if not isinstance(wf, dict):
        # Before Guided/Custom existed: every tool open.
        return {"mode": CUSTOM, "status": None, "legacy": True}
    return {"mode": wf.get("mode"), "guide": wf.get("guide"), "status": wf.get("status"),
            "choices": dict(wf.get("choices") or {}), "skipped": list(wf.get("skipped") or []),
            "done": list(wf.get("done") or []),
            "reached": int(wf.get("reached") or 0), "reached_stage": wf.get("reached_stage"),
            "started_at": wf.get("started_at"),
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


def reached_index(wf, listed) -> int:
    """The index in `listed` (the stages as drawn) of the furthest stage the pointer has been: by its id
    (`reached_stage`), else, for a notebook from before ids were kept, its stored index read through the
    guide's earlier order (`LEGACY_ORDER`), so moving a stage never moves a notebook's progress."""
    ids = [s["id"] for s in listed]
    sid = wf.get("reached_stage")
    if sid in ids:
        return ids.index(sid)
    n = int(wf.get("reached") or 0)
    legacy = LEGACY_ORDER.get(wf.get("guide") or "")
    if sid is None and legacy and n > 0:
        old = sorted((i for i in ids if i in legacy), key=legacy.index)
        if n >= len(old):
            return len(ids)
        return ids.index(old[n])
    return n


def _prefill(tool, role, ctx) -> dict:
    """What a new step of a stage that reads one role opens on: the latest column of that role (the named
    neighborhoods when they are named); for Name groups, the latest no Name groups step wrote."""
    from plexora.plugins.scimap.server import tools

    try:
        choices = tools.columns_for(role, ctx.roles, ctx.work)
        if tool == "name_groups":
            written = {((c.get("run") or {}).get("effective") or {}).get("label")
                       for c in ctx.cells if c.get("tool") == "name_groups"}
            choices = [c for c in choices if c not in written]
        column = tools.default_choice(role, choices, ctx.roles, ctx.document) if choices else None
    except Exception:  # noqa: BLE001 -- a step without its prefill still opens on its form's default
        column = None
    return {"source": column} if column else {}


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


def _found(options, ctx, mode=None) -> dict | None:
    """UX-R5-02: what the data already holds for a choose stage nobody chose
    yet, as `{option, text, note}` ("Gates set · 13 of 13 markers"), or None.
    Gates from the viewer first, then any gate, then clusters."""
    from plexora.plugins.scimap.server import lexicon

    have = (next((o for o in options if o["id"] == "viewer" and o["done"]), None)
            or next((o for o in options if o["done"]), None))
    if have is None:
        return None
    features = lexicon.words(mode).get("features") or "markers"
    if have["id"] in ("viewer", "gating"):
        # Gates set in the viewer are finished there: its card is the one suggested (with an image).
        viewer = next((o for o in options if o["id"] == "viewer"), None)
        if viewer is not None and not (viewer.get("route") or {}).get("locked"):
            have = viewer
        made = {}
        try:
            made = ctx.gate_progress() or {}
        except Exception:  # noqa: BLE001 -- the count is extra
            made = {}
        pairs = made.get("pairs") or {}
        if made.get("total") and not made.get("done") and pairs.get("projects", 0) > 1:
            # Several images or pieces: what is left to set, "4/16 channels need gating across 4 tissue pieces".
            return {"option": have["id"], "text": f"Gates set · {made['text']}",
                    "note": f"You already set gates in the viewer; {made['text']}."}
        if made.get("total"):
            count = f"{made.get('gated', 0)} of {made['total']} {features}"
        else:
            try:
                n = len(ctx.gates() or {})
            except Exception:  # noqa: BLE001
                n = 0
            count = f"{n} {features}" if n else ""
        return {"option": have["id"], "text": f"Gates set · {count}" if count else "Gates set",
                "note": f"You already set gates in the viewer: {count}." if count
                else "You already set gates in the viewer."}
    return {"option": have["id"], "text": "Clusters in the data", "note": "The data already holds clusters."}


def _leave_outs(cells, quality_cells) -> list:
    """UX-R5-12: the Subset steps that leave Check quality's flagged cells out
    (they read a Check quality run's flag column): part of its stage."""
    labels = {((c.get("run") or {}).get("effective") or {}).get("label") for c in quality_cells}
    labels.discard(None)
    owners = {c["id"] for c in quality_cells}
    if not labels and not owners:
        return []
    # The QC review's Passed quality step names its Check quality step; an older leave-out reads its column.
    return [c for c in cells if c.get("tool") == "subset"
            and (((c.get("params") or {}).get("review") or {}).get("cell") in owners
                 or (isinstance((c.get("params") or {}).get("where"), dict)
                     and labels & set((c.get("params") or {}).get("where") or {})))]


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
    tool_of, module_of, roles_of = {}, {}, {}
    for stage in planned:
        if stage["options"] is None:
            tool_of[stage["id"]] = stage["tool"]
            module_of[stage["id"]] = stage.get("module")
            roles_of[stage["id"]] = guide.cell_roles(stage.get("done_when"))
        else:
            for option in stage["options"]:
                tool_of[(stage["id"], option["id"])] = option["tool"]
                module_of[(stage["id"], option["id"])] = option.get("module")
    intro_of = _intros(wf["guide"], ctx)
    missing = _images_missing(document, bits)
    # Stages sharing a tool, in order, with the roles that tell their steps apart (`_belongs`).
    out_tools = {}
    for item in resolved["stages"]:
        if not item.get("choose") and tool_of.get(item["id"]):
            out_tools.setdefault(tool_of[item["id"]], []).append((item["id"], roles_of.get(item["id"]) or (None, None)))
    out = []
    for item in resolved["stages"]:
        sid = item["id"]
        st = standing["stages"].get(sid) or {}
        if item.get("choose"):
            options = [{"id": o["id"], "title": o["title"], "summary": o["summary"],
                        "tool": tool_of.get((sid, o["id"])),
                        "intro": intro_of(module_of.get((sid, o["id"]))),
                        "recommended": bool((st.get("options") or {}).get(o["id"], {}).get("recommended")),
                        "done": bool((st.get("options") or {}).get(o["id"], {}).get("done")),
                        "route": _route(o["id"], missing)}
                       for o in item["choose"]["options"]]
            viewer = next((o for o in options if o["id"] == "viewer" and o["route"]), None)
            if viewer is not None and not missing:
                # "12 of 14 markers gated" on the viewer route's card (WP18a).
                try:
                    from plexora.plugins.scimap.server import gates as _gates

                    made = ctx.gate_progress() if hasattr(ctx, "gate_progress") else _gates.progress(document, work)
                    if made.get("total"):
                        viewer["progress"] = {k: made.get(k) for k in ("gated", "total", "text", "done", "started")}
                except Exception:  # noqa: BLE001 -- a card without its count still opens
                    pass
            if any(o["route"] for o in options):
                # Clustering is the suggestion for a first analysis (owner, 2026-12-06; was D6: the viewer
                # route with an image, else gating on the data). Gates the data already holds still make
                # their route the suggestion below (`found`).
                pick = "clustering" if any(o["id"] == "clustering" and not (o.get("route") or {}).get("locked")
                                           for o in options) else ("gating" if missing else "viewer")
                if any(o["id"] == pick for o in options) and not any(o["done"] for o in options):
                    for o in options:
                        o["recommended"] = o["id"] == pick
            # Never Done before a run (UX-R5-02, BEGINNER-R5-03, POWER-USER-R5-07):
            # the route is the person's choice, or the one whose step ran. Gates
            # or clusters the data already holds are said, not taken as a choice.
            ran = [o["id"] for o in options
                   if o["tool"] and any(c.get("tool") == o["tool"] and ctx.state_of(c) in RAN for c in cells)]
            chosen = wf["choices"].get(sid)
            if chosen not in {o["id"] for o in options}:
                chosen = ran[0] if ran else None
            found = None if chosen else _found(options, ctx, (bits or {}).get("data_type", {}).get("mode")
                                               or (work or {}).get("data_mode"))
            if found:
                # Its card is suggested; with no image the viewer card is locked
                # and gating on the data -- the same gates -- is (D6).
                shut = any(o["id"] == found["option"] and (o.get("route") or {}).get("locked") for o in options)
                target = "gating" if shut else found["option"]
                for o in options:
                    o["recommended"] = o["id"] == target
            choose_done = bool(chosen) and (chosen in ran or any(o["id"] == chosen and o["done"] for o in options))
            tool = next((o["tool"] for o in options if o["id"] == chosen), None)
            if chosen and not choose_done and tool in VIEWER_TOOLS and sid in (wf.get("done") or []):
                # Gating in the viewer has no step here to run: the person says when it is done (the viewer's
                # Done, the Next block's Done gating). Markers left ungated get GMM gates at Cell types.
                choose_done = True
            stage = {"id": sid, "title": item["title"], "summary": item["summary"], "optional": item["optional"],
                     "requires": item["requires"], "choose": {"prompt": item["choose"]["prompt"],
                                                              "options": options, "chosen": chosen},
                     "tool": tool,
                     "intro": next((o["intro"] for o in options if o["id"] == chosen), None)}
            if found:
                stage["found"] = found
        else:
            choose_done = None
            stage = {"id": sid, "title": item["title"], "summary": item["summary"], "optional": item["optional"],
                     "requires": item["requires"], "choose": None, "tool": tool_of.get(sid),
                     "intro": intro_of(module_of.get(sid))}
        if not _tools_of(stage) and not stage["tool"]:
            continue  # a teaching stage with no step (welcome, export notes): not part of the workflow
        if stage["tool"] == "batch":
            # The one-line reason under Next: Check quality's slide effect verdict (slide.stage_reason).
            from plexora.plugins.scimap.server import slide

            stage["summary"] = slide.stage_reason({"cells": cells}) or stage["summary"]
        role, role_not = roles_of.get(sid) or (None, None)
        if role or role_not:
            stage["source_role"], stage["source_role_not"] = role, role_not
        mine = [c for c in cells if c.get("tool") in (_tools_of(stage) or [stage["tool"]])
                and _belongs(c, stage, out_tools, ctx)]
        own = list(mine)
        if "quality" in (_tools_of(stage) or [stage["tool"]]):
            mine += _leave_outs(cells, own)
        states = [ctx.state_of(c) for c in mine]
        stage["cells"] = [c["id"] for c in mine]
        stage["ran"] = any(s in RAN for s in states)
        done_now = st.get("done") if choose_done is None else choose_done
        if any(s in ("queued", "running") for s in states):
            status = "running"
            # A rerun keeps the stage's place in the progress (UX-R5-01: it never falls).
            stage["was_done"] = bool(done_now)
        elif st.get("outdated"):
            status, stage["reason"] = "outdated", st.get("outdated_reason") or ""
        elif done_now:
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
        if status == "done" and own:
            found = _cached_check(document, own[-1])
            if found:
                stage["check"] = found
        if role and not mine and stage["tool"]:
            # Opening it adds its own step on the column it reads (Name the neighborhoods: the neighborhoods).
            stage["prefill"] = _prefill(stage["tool"], role, ctx)
            if not stage["prefill"] and status is None and stage["optional"]:
                # No such column (Recurring neighborhoods skipped): not possible here, so Next passes it by.
                stage["status"] = "blocked"
                stage["reason"] = NEEDS_ROLE.get(role) or f"Needs {role} first."
        out.append(stage)
    # A choose stage nobody chose whose found gates or clusters a later step
    # already used (a notebook that went Custom and back): that route it is.
    for stage in out:
        found = stage.get("found")
        if stage["status"] is None and found and any(
                other.get("ran") and stage["id"] in (other.get("requires") or []) for other in out):
            stage["choose"]["chosen"] = found["option"]
            stage["tool"] = next((o["tool"] for o in stage["choose"]["options"] if o["id"] == found["option"]), None)
            stage["status"] = "done"
    # Blocked means the data lacks what a stage reads although the stages it
    # requires are resolved; while one of those is still to do, the stage is
    # simply not open yet (it would otherwise count as resolved and move the
    # pointer past steps nobody has done).
    # So is one that waits for a result a step gives (`provided_by`: cell labels) while a required step before it
    # is to do: "4 not possible here" stood beside steps that only waited for Cell types (2026-12-29).
    status_of = {s["id"]: s["status"] for s in out}
    to_do = False
    for stage in out:
        waits = to_do and stage.get("provided_by")
        to_do = to_do or (not stage["optional"] and stage["status"] not in RESOLVED)
        if stage["status"] == "blocked" and (waits or any(status_of.get(r) not in RESOLVED for r in stage["requires"])):
            stage["status"] = None
            status_of[stage["id"]] = None
    # The pointer: the first required stage not resolved.
    pointer = next((i for i, s in enumerate(out) if not s["optional"] and s["status"] not in RESOLVED), len(out))
    reached = max(reached_index(wf, out), pointer)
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


def _belongs(cell, stage, out_tools, ctx) -> bool:
    """Whether `cell` is `stage`'s, when several stages share its tool: the first stage whose roles the column
    it reads meets (`guide.role_ok`), else the first with no role, else the first."""
    from plexora.plugins.scimap.server import guide

    sharing = out_tools.get(cell.get("tool")) or []
    if len(sharing) < 2 or stage.get("choose"):
        return True
    owner = next((sid for sid, roles in sharing if any(roles) and guide.role_ok(ctx, cell, *roles)), None)
    if owner is None:
        owner = next((sid for sid, roles in sharing if not any(roles)), sharing[0][0])
    return owner == stage["id"]


def view(document, work, bits) -> dict:
    """What the page draws: `{mode, status, guide, stages, current, next, reached, reached_stage, ready, complete,
    found}`. `ready`: every required stage is resolved, so Finish analysis is offered; `complete`: finished."""
    wf = stored(document)
    out = {"mode": wf.get("mode"), "status": wf.get("status"), "guide": wf.get("guide"),
           "legacy": bool(wf.get("legacy"))}
    if wf.get("mode") is None and any(c.get("tool") != "prepare" and (c.get("run") or {}).get("status") == "done"
                                      for c in document.get("cells") or []):
        # A notebook that already holds results (made by an agent or a script) opens on them, as Custom:
        # never with the Guided or Custom question over its results (PR-7, PRINCIPLES-23).
        out["mode"] = CUSTOM
        out["found"] = found_so_far(document, work, None, bits)
        return out
    if wf.get("mode") != GUIDED or not wf.get("guide"):
        out["found"] = found_so_far(document, work, None, bits)
        return out
    listed = stages(document, work, bits, wf)
    pointer = next((i for i, s in enumerate(listed) if not s["optional"] and s["status"] not in RESOLVED),
                   len(listed))
    out.update(progress=progress_of(listed))
    current = listed[pointer] if pointer < len(listed) else None
    following = next((s for s in listed[pointer + 1:] if not s["optional"]), None) if current else None
    reached = max(reached_index(wf, listed), pointer)
    out.update(stages=listed, reached=reached, pointer=pointer,
               reached_stage=listed[min(reached, len(listed) - 1)]["id"] if listed else None,
               current=current["id"] if current else None,
               next={"id": following["id"], "index": following["index"], "title": following["title"]}
               if following else None,
               ready=current is None, complete=wf.get("status") == COMPLETED,
               images_missing=_images_missing(document, bits))
    if out["complete"]:
        try:
            out["final"] = final_summary(document, work, listed, bits)
        except Exception:  # noqa: BLE001 -- the card is extra; the notebook still opens
            out["final"] = None
    if "final" in out:
        out["found"] = _plainly(document, (out["final"] or {}).get("sentences") or [])
    else:
        out["found"] = found_so_far(document, work, listed, bits)
    return out


#: The last few "found so far" answers, by the runs they read: a result is
#: stored once per run, so the same runs say the same lines.
_FOUND_MEMO: dict = {}
_FOUND_KEEP = 32


def _caution(document, cell) -> str | None:
    """What the design of the samples leaves open about a comparison between groups (designcheck.py)."""
    from plexora.plugins.scimap.server import designcheck, notebooks, story

    if cell.get("tool") not in story.COMPARES:
        return None
    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    return designcheck.could_be(document, ((run.get("effective") or {}).get("inputs") or {}).get("by"))


def _cautions(document, cells) -> tuple:
    return tuple(_caution(document, c) for c in cells)


def _plainly(document, sentences) -> list:
    """The final card's lines as the plot sidebar says them: each step in a biologist's words (`story.line`), with the
    step's own full line as `full`."""
    from plexora.plugins.scimap.server import notebooks, store, story

    cells = {c.get("id"): c for c in document.get("cells") or []}
    out = []
    for s in sentences:
        cell = cells.get(s.get("cell"))
        if s.get("kind") != "computed" or cell is None:
            out.append(s)
            continue
        try:
            run = notebooks._shown_run(cell) or {}  # noqa: SLF001
            body = store.get_result(document["id"], run["run_id"]) or {}
            said = story.line(cell["tool"], body, _caution(document, cell))
        except Exception:  # noqa: BLE001 -- the step's own line stands
            said = None
        out.append({**s, "text": said, "full": s["text"]} if said else s)
    return out


def found_so_far(document, work, listed=None, bits=None) -> list:
    """What the plot sidebar's notebook summary lists under "Found so far":
    the final card's own lines (`final_summary`), read from the steps done
    so far, in guided and Custom notebooks alike. `listed` is the guided
    stages; without them each done step stands as a stage of its own.
    Nothing here is worked out that the final card does not say."""
    from plexora.plugins.scimap.server import lineage

    states = {c.get("id"): c.get("state") for c in (bits or {}).get("cells") or []}

    def done(cell):
        state = states.get(cell.get("id"))
        if state is not None:
            return state == "done"
        return (cell.get("run") or {}).get("status") == "done" and lineage.state(cell) == "done"

    cells = [c for c in document.get("cells") or [] if c.get("tool") != "prepare"]
    if listed is None:
        listed = [{"id": c["id"], "status": "done", "cells": [c["id"]]} for c in cells if done(c)]
    ran = [(cid, ((next((c for c in cells if c["id"] == cid), {}).get("run") or {}).get("run_id")))
           for s in listed if s.get("status") == "done" for cid in s.get("cells") or []]
    if not ran:
        return []
    # A result is cached when the page first reads it, after its run: the memo keys on which are there.
    from plexora.plugins.scimap.server import store

    try:
        cached = tuple(sorted(store.cached_runs(document.get("id"), [r for _, r in ran]))) if document.get("id") else ()
    except Exception:  # noqa: BLE001 -- no store (a test, an export): read as now, unmemoised
        cached = None
    key = (document.get("id"), tuple(ran), cached, _cautions(document, cells), (work or {}).get("data_mode"), len((work or {}).get("images") or []))
    if key in _FOUND_MEMO:
        return _FOUND_MEMO[key]
    try:
        found = _plainly(document, final_summary(document, work, listed, bits).get("sentences") or [])
    except Exception:  # noqa: BLE001 -- the summary is extra; the notebook still opens
        return []
    if cached is None:
        return found
    if len(_FOUND_MEMO) >= _FOUND_KEEP:
        _FOUND_MEMO.pop(next(iter(_FOUND_MEMO)))
    _FOUND_MEMO[key] = found
    return found


def progress_of(listed) -> dict:
    """The ring (UX-R5-01): required stages done, out of date (done but
    stale) or skipped, and a rerun of a done one; never blocked or locked.
    `outdated` and `blocked` are said beside it."""
    required = [s for s in listed if not s["optional"]]
    done = sum(1 for s in required if s["status"] in COUNTED or (s["status"] == "running" and s.get("was_done")))
    return {"done": done, "total": len(required),
            "outdated": sum(1 for s in required if s["status"] == "outdated"),
            "blocked": sum(1 for s in required if s["status"] == "blocked")}


#: The tools whose result says something about the tissue, in the order the
#: final card reads them (BEGINNER-13).
FINAL_ORDER = ("celltypes", "name_groups", "cluster", "composition", "interaction", "distance", "neighborhoods",
               "proximity", "aggregates", "hotspots", "gradients", "boundary", "polarization", "fold_change", "compare", "association",
               "survival", "mixed_model", "quality")


#: Each of the last card's three lists holds at most this many lines.
FINAL_MAX = 6
FINAL_HYPOTHESES = 4


def _plain(text, lead) -> str:
    """`text` without its `lead` ("Could mean: "), first letter capitalised."""
    text = str(text or "").strip()
    if text.lower().startswith(lead.lower()):
        text = text[len(lead):].strip()
    return text[:1].upper() + text[1:]


def _final_line(tool, cached) -> str | None:
    """A step's sentence on the last card: its headline, except Check quality,
    whose headline (column name, image QC) reads as one short count here."""
    cached = cached or {}
    if tool == "quality" and cached.get("n_cells"):
        n, flagged = int(cached["n_cells"]), int(cached.get("flagged") or 0)
        return f"{flagged:,} of {n:,} cells flagged ({100.0 * flagged / max(n, 1):.1f}%)."
    from plexora.plugins.scimap.server import headlines

    if (cached.get("headline") or {}).get("plain"):
        return ""  # it says what is stored, not what was found
    return headlines.text(cached.get("headline"))


def _nested_unit(document, work) -> tuple | None:
    """`(word, n)` when Compare groups would count a sample column that holds several images each ("donors", 3),
    as its confirm proposes (`tools.compare_prefill`); None when it counts the images."""
    from plexora.plugins.scimap.server import headlines, tools

    try:
        roles = tools.column_roles(document, work)
        replicate = tools.compare_prefill(document, work, roles).get("replicate")
        image = (work or {}).get("image_column") or "imageid"
        if not replicate or replicate == image:
            return None
        rows = tools._sample_rows(document)  # noqa: SLF001
        images = [str(i) for i in (work or {}).get("images") or () if str(i) in rows]
        values = {str((rows.get(i) or {}).get(replicate) or "").strip() for i in images} - {""}
    except Exception:  # noqa: BLE001 -- the caveat falls back to images
        return None
    if not values or len(values) >= len(images):
        return None
    many = headlines._replicate_word(replicate, "image")[1]  # noqa: SLF001
    return (many, len(values)) if many.endswith("s") and not many.startswith("values of") else None


def final_summary(document, work, listed, bits=None) -> dict:
    """The guided analysis's last card (BEGINNER-13, BIOLOGIST-12): what the
    steps found, read three ways from each done step's own result and its
    reading guide -- Computed (the headlines, with each step's check line
    when it asks for a look), Could mean (the family's hypothesis line) and
    Look next (the family's next experiment) -- then the replicate caveat
    and the actions. Compare's action carries why it cannot run, when it
    cannot (BEGINNER-R5-05). Nothing is worked out here that a step did not
    compute."""
    from plexora.plugins.scimap.server import headlines, notebooks, reading, store, tools

    mode = (work or {}).get("data_mode")
    cells = {c["id"]: c for c in document.get("cells") or []}
    done = [cells[cid] for s in listed if s["status"] == "done" for cid in s.get("cells") or [] if cid in cells]
    done.sort(key=lambda c: FINAL_ORDER.index(c["tool"]) if c["tool"] in FINAL_ORDER else len(FINAL_ORDER))
    sentences, hypotheses, look, seen, families, told = [], [], [], set(), set(), set()
    here = {str(tools.TOOLS[c["tool"]]["name"]) for c in done if c["tool"] in tools.TOOLS}
    for cell in done:
        if len(sentences) >= FINAL_MAX or cell["tool"] in seen:
            continue
        # Cell types, Name groups and Clustering say the same groups: the most named one speaks (FINAL_ORDER).
        if reading.family_of(cell["tool"]) == "groups" and "groups" in told:
            continue
        run = notebooks._shown_run(cell)
        cached = (store.get_result(document["id"], run["run_id"])
                  if run and run.get("run_id") and document.get("id") else None)
        line = _final_line(cell["tool"], cached)
        if not line or line.startswith("Too few "):
            continue  # nothing was found out there: a later step of the same tool may say something
        seen.add(cell["tool"])
        told.add(reading.family_of(cell["tool"]))
        sentences.append({"kind": "computed", "text": line, "cell": cell["id"]})
        found = {"tone": "warn", "text": doubt} if (doubt := _caution(document, cell)) else check_line(cell["tool"], cached)
        if found and found["tone"] == "warn" and notebooks.flags_ignored(document, cell):
            found = None  # Check quality's flags the person chose to keep: not said again here
        if found and found["tone"] == "warn" and len(sentences) < FINAL_MAX:
            said = found["text"].split(": ", 1)[-1]
            if said.lower().rstrip(".") not in line.lower():  # a warning the headline already says is not said twice
                sentences.append({"kind": "check", "text": said[:1].upper() + said[1:], "cell": cell["id"]})
        family = reading.family_of(cell["tool"])
        if family in families:
            continue  # Cluster, Name groups and Cell types read alike: once
        families.add(family)
        try:
            could = reading.line(cell["tool"], cached, mode)
        except Exception:  # noqa: BLE001 -- a step without its reading still reports
            could = None
        if could and (cached or {}).get("warnings") and cell["tool"] == "cluster":
            could = {"text": headlines.doubt_sentence((cached or {}).get("stability"))}
        if could and (cached or {}).get("niches") and cell["tool"] == "neighborhoods":
            # The neighborhoods that hold up and those to check, as the step's own result says them.
            from plexora.plugins.scimap.server import results

            kept = store.get_result(document["id"], notebooks.STABILITY_KEY.format(run_id=run["run_id"]))
            niche = headlines.niche_hypothesis(results.niche_calls(cached["niches"], kept))
            if niche:
                could = {"text": niche}
        if could and len(hypotheses) < FINAL_HYPOTHESES:
            hypotheses.append({"kind": "hypothesis", "text": _plain(could["text"], "Could mean:"), "cell": cell["id"]})
        then = reading.look_next(cell["tool"], mode)
        # A step named as the next one ("Cell–cell interaction, to see ...") that is already here is not next.
        if then and any(then.startswith(name) for name in here):
            then = None
        if then and len(look) < FINAL_HYPOTHESES:
            look.append({"kind": "next", "text": then, "cell": cell["id"]})
    n_images = len((work or {}).get("images") or []) or 1
    if n_images < 3:
        caveat = (f"From {headlines.count(n_images, 'image')}: these results describe this tissue. "
                  "Comparing conditions needs at least 3 samples in each group.")
    else:
        caveat = (f"From {n_images} images. Each image counts once when groups are compared; "
                  "cells are not replicates.")
        nested = _nested_unit(document, work)
        if nested:
            # Several images per patient (donor): the patient is what Compare groups counts, not the image.
            many, k = nested
            caveat = (f"From {n_images} images of {k} {many}. Each {many[:-1]} counts once when groups are "
                      "compared; cells are not replicates.")
    compare = next((c for c in document.get("cells") or [] if c.get("tool") == "compare"), None)
    action = {"id": "compare", "label": "Compare groups", "cell": compare["id"] if compare else None}
    if compare is None:
        # BEGINNER-R5-05: the button says why it cannot run, as the tool list does.
        av = ((bits or {}).get("availability") or {}).get("compare")
        if n_images < 3 or (isinstance(av, dict) and not av.get("enabled", True)):
            action["reason"] = ((av or {}).get("reason") if isinstance(av, dict) else "") or \
                "Comparing groups needs at least 3 samples in each group."
            if n_images >= 2:
                action["instead"] = "You can still look: Cell composition shows the images side by side."
    # A step rerun since: the card says so instead of reading as finished.
    outdated = [{"id": s["id"], "title": s.get("title"), "cells": s.get("cells") or []}
                for s in listed if s.get("status") == "outdated"]
    return {"title": "What this analysis found", "sentences": sentences, "caveat": caveat,
            "n_images": n_images, "outdated": outdated,
            "sections": [{"id": "computed", "title": "Computed", "items": sentences},
                         {"id": "could_mean", "title": "Could mean", "items": hypotheses},
                         {"id": "look_next", "title": "Look next", "items": look}],
            # No "Make a figure" (owner 2026-12-07: every plot downloads from its own menu).
            "actions": [{"id": "export", "label": "Export report"}, action]}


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
    on, kept by stage id), or None. Applied by the caller in one write.
    Completion is never stored here: Finish analysis (`finish`) does that."""
    wf = stored(document)
    if wf.get("mode") != GUIDED or wf.get("status") != ACTIVE or not wf.get("guide"):
        return None
    shown = view(document, work, bits)
    listed = shown.get("stages") or []
    sid = shown.get("reached_stage")
    if not sid or sid == wf.get("reached_stage"):
        return None
    if wf.get("reached_stage") is not None and shown.get("reached", 0) <= reached_index(wf, listed):
        return None
    return {"reached": shown["reached"], "reached_stage": sid}


def may_add(document, work, bits, tool_id) -> tuple[bool, str, dict]:
    """`(allowed, why, detail)` for adding a step of `tool_id` now."""
    wf = stored(document)
    if wf.get("mode") != GUIDED or wf.get("status") != ACTIVE or tool_id in HELPERS:
        return True, "", {}
    listed = stages(document, work, bits, wf)
    reached = max([reached_index(wf, listed)] + [i for i, s in enumerate(listed) if s["status"] == "current"])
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
    elif kind in ("done", "undone"):
        # Done gating in the viewer (VIEWER_TOOLS): the stage counts as done from now on.
        stage = str(op.get("stage") or "")
        if not stage:
            raise RunError("invalid_input", "Name the step that is done.")
        done = [s for s in wf.get("done") or [] if s != stage]
        if kind == "done":
            done.append(stage)
        wf["done"] = done
    elif kind == "finish":
        # Finish analysis: the person ends the guided analysis (`notebooks.workflow_ops` checks it is ready).
        if wf.get("mode") != GUIDED or not wf.get("guide"):
            raise RunError("invalid_input", "Finish analysis is for a guided analysis.")
        if wf.get("status") != COMPLETED:
            wf.update(status=COMPLETED, completed_at=wf.get("completed_at") or now)
    elif kind == "choose":
        stage, option = str(op.get("stage") or ""), op.get("option")
        route = ROUTES.get(str(option or ""))
        if route and route["image"]:
            missing = _images_missing(document, bits)
            if missing:
                raise RunError("precondition_missing", f"{NEEDS_IMAGE}: {NEEDS_IMAGE_WHY}",
                               {"projects": missing, "option": option},
                               action={"label": "Link an image", "kind": "link_image", "target": missing[0]})
        choices = dict(wf.get("choices") or {})
        if choices.get(stage) != (str(option) if option else None):
            # Another route is another piece of work: a Done said on the last one does not carry.
            wf["done"] = [s for s in wf.get("done") or [] if s != stage]
        if option:
            choices[stage] = str(option)
        else:
            choices.pop(stage, None)
        wf["choices"] = choices
        if option and _gates_already_set(document, stage, str(option)):
            # Gating chosen with gates already in Plexora's store (set in the viewer, or before): the gating
            # is done, so the stage is, as if Done gating had been pressed; the page goes on to Cell types
            # instead of sending the person back to gate (owner, 2026-12-17). Markers left ungated get GMM
            # gates at Cell types; the viewer is still a click away to gate more.
            done = [s for s in wf.get("done") or [] if s != stage]
            done.append(stage)
            wf["done"] = done
    else:
        raise RunError("invalid_input", f"unknown workflow op {kind!r}")
    document["workflow"] = wf


#: The choose options that are gating: in the viewer (`ROUTES["viewer"]`, module gating) and on the data
#: (`ROUTES["gating"]`, module gate). Option ids are the routes' ids in every guide.
GATING_OPTIONS = frozenset({"viewer", "gating"})


def _gates_already_set(document, stage_id, option_id) -> bool:
    """Whether `option_id` is a gating route and the notebook's projects already hold gates in Plexora's
    store (the one record of a gate, `gates.py`)."""
    if option_id not in GATING_OPTIONS:
        return False
    from plexora.plugins.scimap.server import gates

    try:
        return gates.any_set(document)
    except Exception:  # noqa: BLE001 -- no gating store, no gates
        return False


def skip_effects(document, work, bits, stage_id) -> list:
    """`[{id, index, title}]`: the later stages that are unavailable for want
    of what `stage_id` provides, so the page can name them before skipping."""
    listed = stages(document, work, bits)
    return [{"id": s["id"], "index": s["index"], "title": s["title"]} for s in listed
            if s.get("provided_by") == stage_id or (s["status"] == "locked" and stage_id in s["requires"]
                                                   and s.get("reason"))]
