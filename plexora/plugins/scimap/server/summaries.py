"""Summary cells: what the assistant concluded, kept in the notebook between its steps.

An answer that closes a stretch of work (it added steps, used ones that were there, or cites them) is a cell of the
notebook, one per answer, as many as the analysis comes to. It stands after the last step it is about, folds to one
line when the work moves on, and stays when its conversation is over. What it says on the way from one step to the
next is no summary: that is the conversation's own text (static/scimapTalk.js).

    after_turn(notebook_id, cid, events)   a turn ended: its closing answer becomes a cell
    catch_up(notebook_id, store)           once: the answers given before there were summary cells
    apply(document, op) -> bool            fold_summary, remove_summary, restore_summary
    moved_on(document)                     a step was added: the summaries before it fold
    public(document)                       what the page draws

They are kept apart from `document["cells"]`: a summary has no number, no run and nothing that reads it, so the steps
an answer cites by number keep them.
"""

from __future__ import annotations

import hashlib
import html
import logging
import re

log = logging.getLogger("plexora.scimap.summaries")

KEY = "summaries"
#: What a summary holds that its words are drawn with (scimapAssistant.js `prose`).
_WORDS = ("text", "cites", "tested", "sources", "unfounded", "checks")
MAX_TEXT = 20000
_ENDED_OTHERWISE = frozenset({"stopped", "paused", "error"})
_ORDERED = re.compile(r"^\s*\d+[.)]\s+", re.M)
_CITED = re.compile(r"\[steps?\s+([\d,\s\u2013and-]+)\]", re.I)
_SOURCE = re.compile(r"\s*\[(?:src_[0-9a-f]+[,;\s]*(?:and\s+)?)+\]", re.I)


# -- which answers are summaries -------------------------------------------------------------------


def read(events) -> list:
    """The summaries in a conversation's events, in order: `{turn, at, text, cites, ..., made, used, home}`."""
    out, now = [], None
    for e in events:
        kind = e.get("event")
        if kind == "anchor":
            now = {"turn": e.get("turn"), "made": [], "used": [], "said": None, "home": e.get("after"), "held": False, "over": False}
        elif now is None:
            continue
        elif kind == "text" and not e.get("agent") and str(e.get("text") or "").strip():
            now["said"] = {"text": str(e["text"]).strip()[:MAX_TEXT], "after": now["made"][-1:]}
        elif kind == "cites" and now["said"]:
            now["said"]["cites"] = {str(k): v for k, v in (e.get("steps") or {}).items()}
        elif kind == "tested" and now["said"]:
            # How each tested step behind the answer was tested (howtested.py), as under the answer itself.
            now["said"]["tested"] = dict(e.get("steps") or {})
        elif kind == "sources" and now["said"]:
            now["said"].update(sources=e.get("sources") or {}, unfounded=list(e.get("unfounded") or ()))
        elif kind == "checks" and now["said"]:
            now["said"]["checks"] = {"sentences": e.get("sentences") or [], "doubts": e.get("doubts") or []}
        elif kind == "step":
            cell = e.get("cell_id")
            if e.get("stage") == "reused":
                now["used"].append(cell)
            elif e.get("stage") == "refused":
                now["made"] = [c for c in now["made"] if c != cell]
            elif cell not in now["made"]:
                now["made"].append(cell)
        elif kind == "show":
            now["home"] = e.get("cell_id") or now["home"]
        elif kind == "tool_result" and e.get("ok") is False:
            now["held"] |= str(e.get("message") or e.get("summary") or "").startswith("Plan mode:")
        elif kind in _ENDED_OTHERWISE:
            now["over"] = True
        elif kind == "turn_finished":
            if _closes(now):
                said = now["said"]
                out.append({"turn": now["turn"], "at": e.get("at"), "made": now["made"], "used": now["used"], "home": now["home"],
                            **{k: said[k] for k in _WORDS if said.get(k)}})
            now = None
    return out


def _closes(turn) -> bool:
    """Whether a turn's last words sum up work: it ended by itself, on them, about steps, and they are neither a plan to
    agree to nor only a question back."""
    said = turn["said"]
    if not said or turn["over"] or said["after"] != turn["made"][-1:]:
        return False
    if not (turn["made"] or turn["used"] or said.get("cites")):
        return False
    if not turn["made"] and (turn["held"] or len(_ORDERED.findall(said["text"])) > 1):
        return False
    return not re.fullmatch(r"[^.!?\n]*\?", said["text"])


def _record(cid, found, document) -> dict:
    order = [c["id"] for c in document["cells"]]
    made = [c for c in order if c in found["made"]]
    after = made[-1] if made else found["home"] if found["home"] in order else order[-1] if order else None
    return {"id": "s_" + hashlib.sha1(f"{cid}:{found['turn']}".encode()).hexdigest()[:10], "conversation": cid, "turn": found["turn"],
            "at": found["at"], "after": after, "collapsed": False, **{k: found[k] for k in _WORDS if found.get(k)}}


# -- writing them ------------------------------------------------------------------------------------


def after_turn(notebook_id, cid, events) -> None:
    """The turn that just ended leaves its summary; the ones before it fold."""
    from plexora.plugins.scimap.server import store

    events = list(events)
    start = max((i for i, e in enumerate(events) if e.get("event") == "anchor"), default=None)
    if start is None:
        return
    turn = events[start:]
    if turn[-1].get("event") != "turn_finished":
        turn = [e for e in turn if e.get("event") != "turn_finished"] + [{"event": "turn_finished", "at": turn[-1].get("at")}]
    found = read(turn)
    if not found:
        return

    def change(document):
        new = _record(cid, found[0], document)
        held = [s for s in document.get(KEY) or [] if s["id"] != new["id"]]
        for s in held:
            s["collapsed"] = True
        document[KEY] = [*held, new]

    store.mutate(notebook_id, change)


def catch_up(notebook_id, conversations) -> bool:
    """Once a notebook: the closing answers of its conversations so far. The last stays open when nothing came after it."""
    from plexora.plugins.scimap.server import store

    document = store.load(notebook_id)
    if KEY in document:
        return False
    rows = []
    for one in conversations.list(limit=200):
        if int(one.get("turns") or 0):
            cid = one["session_id"]
            rows += [_record(cid, f, document) for f in read(conversations.events(cid))]
    rows.sort(key=lambda s: s["at"] or 0)
    for s in rows:
        s["collapsed"] = True
    if rows and not any((c.get("created_at") or 0) > (rows[-1]["at"] or 0) for c in document["cells"]):
        rows[-1]["collapsed"] = False

    def change(held):
        held.setdefault(KEY, rows)

    store.mutate(notebook_id, change)
    return bool(rows)


# -- on the page ------------------------------------------------------------------------------------


def moved_on(document) -> None:
    for s in document.get(KEY) or ():
        s["collapsed"] = True


def apply(document, op) -> bool:
    """One change to a summary; False for an op that is not about one."""
    from plexora.plugins.scimap.server.adapter import RunError

    kind = op.get("op")
    if kind not in ("fold_summary", "remove_summary", "restore_summary"):
        return False
    held = next((s for s in document.get(KEY) or () if s["id"] == op.get("id")), None)
    if held is None:
        raise RunError("invalid_input", "That summary no longer exists.")
    if kind == "fold_summary":
        held["collapsed"] = bool(op.get("collapsed"))
    elif kind == "remove_summary":
        held["removed"] = True    # kept for Undo, and so its words do not come back as the conversation's
    else:
        held.pop("removed", None)
    return True


def step_removed(document, cell_id, index) -> None:
    """Called after a step left: what stood after it stands after the one before, and goes back when the step does."""
    before = document["cells"][index - 1]["id"] if index and index <= len(document["cells"]) else None
    for s in document.get(KEY) or ():
        if s.get("after") == cell_id:
            s["left"] = [*(s.get("left") or []), cell_id]
            s["after"] = before


def step_restored(document, cell_id) -> None:
    for s in document.get(KEY) or ():
        left = s.get("left") or []
        if cell_id in left:
            s["after"], s["left"] = cell_id, left[:left.index(cell_id)]


def public(document, cells=None) -> list:
    """The summaries as the page reads them. `cells`: the steps as shown (with their state), so a summary
    that rests on a step since gone out of date says so (`look_again`). Nothing is rerun or deleted, and the
    mark goes when the step is current again."""
    ids = [c["id"] for c in document["cells"]]
    last = ids[-1] if ids else None
    return [{**{k: v for k, v in s.items() if k != "left"}, "after": s.get("after") if s.get("after") in (None, *ids) else last,
             **look_again(s, cells)} for s in document.get(KEY) or ()]


def look_again(summary, cells) -> dict:
    """`{"look_again": "Step 3 is out of date: Gates changed."}` when a step the summary cites no longer
    stands as it was read, else `{}`."""
    cites = summary.get("cites") if isinstance(summary.get("cites"), dict) else {}
    if not cells or not cites:
        return {}
    number = {c["id"]: i for i, c in enumerate(cells, 1)}
    state = {c["id"]: c for c in cells}
    stale = [c for c in dict.fromkeys(cites.values()) if c in state and state[c].get("state") == "outdated"]
    if not stale:
        return {}
    why = next((str(w) for c in stale for w in [(state[c].get("stale") or {}).get("reason") or state[c].get("cause")]
                if w), "")
    steps = ", ".join(str(number[c]) for c in stale)
    said = f"Step{'s' if len(stale) > 1 else ''} {steps} {'are' if len(stale) > 1 else 'is'} out of date"
    return {"look_again": f"{said}: {why}" if why else f"{said}."}


def answers_look_again(notebook_id, events) -> list:
    """The conversation's events as the page reads them, each answer's `cites` with `look_again` when a step it
    cites went out of date since: the same mark a summary cell carries. The steps are judged only when there is an
    answer that cites some; nothing is stored, so the mark goes when the step is current again."""
    cited = [e for e in events or () if e.get("event") == "cites" and e.get("steps")]
    if not cited:
        return list(events or ())
    try:
        from plexora.plugins.scimap.server import notebooks

        cells = notebooks.step_states(notebook_id)
    except Exception:  # noqa: BLE001 -- the answers show without the mark
        log.warning("the steps of %s were not judged for its answers", notebook_id, exc_info=True)
        return list(events)
    out = []
    for e in events:
        if e in cited:
            e = {**e, **look_again({"cites": {str(k): v for k, v in e["steps"].items()}}, cells)}
        out.append(e)
    return out


# -- in a file --------------------------------------------------------------------------------------


def carried(document) -> list:
    """The summaries as a shared notebook takes them: without the conversation they were written in."""
    return [{k: s.get(k) for k in ("id", "at", "after", "text", "cites", "sources", "unfounded") if s.get(k)} | {"collapsed": bool(s.get("collapsed"))}
            for s in document.get(KEY) or () if not s.get("removed")]


def taken_in(document) -> None:
    """The summaries of an opened file, held to what a summary is: its words, its steps, and links that are web pages."""
    ids, out = {c.get("id") for c in document.get("cells") or ()}, []
    for k, s in enumerate(document.get(KEY) if isinstance(document.get(KEY), list) else ()):
        if not isinstance(s, dict) or not isinstance(s.get("text"), str) or not s["text"].strip():
            continue
        cites = {str(n): c for n, c in (s.get("cites") if isinstance(s.get("cites"), dict) else {}).items() if str(n).isdigit() and c in ids}
        sources = {}
        for name, one in (s.get("sources") if isinstance(s.get("sources"), dict) else {}).items():
            if isinstance(one, dict) and re.fullmatch(r"src_[0-9a-f]+", str(name)):
                url = str(one.get("url") or "")
                sources[name] = {"label": str(one.get("label") or name)[:200], "title": str(one.get("title") or "")[:500], "web": bool(one.get("web")),
                                 "url": url if re.match(r"https?://", url) else None}
        out.append({"id": f"s_{k:010x}", "at": s["at"] if isinstance(s.get("at"), (int, float)) else None, "after": s.get("after") if s.get("after") in ids else None,
                    "collapsed": bool(s.get("collapsed")), "text": s["text"][:MAX_TEXT], "cites": cites, "sources": sources,
                    "unfounded": [str(u)[:300] for u in s["unfounded"]][:20] if isinstance(s.get("unfounded"), list) else []})
    document[KEY] = out


def between(document) -> dict:
    """`{step id | None: [summary]}` for a report or a script: what stands after each step."""
    out = {}
    for s in document.get(KEY) or ():
        if not s.get("removed"):
            out.setdefault(s.get("after"), []).append(s)
    return out


def markdown(document, summary) -> str:
    """Its words with the steps' numbers as they are now."""
    number = {c["id"]: k for k, c in enumerate(document["cells"], 1)}
    cites = summary.get("cites") or {}

    def steps(found):
        said = [number.get(cites.get(n)) for n in re.findall(r"\d+", found[1])]
        said = [str(n) for n in dict.fromkeys(said) if n]
        return f"[step{'s' if len(said) > 1 else ''} {', '.join(said)}]" if said else ""

    def source(found):
        named = [(summary.get("sources") or {}).get(s) for s in re.findall(r"src_[0-9a-f]+", found[0])]
        named = [f"[{s['label']}]({s['url']})" if s.get("url") else str(s["label"]) for s in named if s and s.get("label")]
        return f" ({', '.join(named)})" if named else ""

    return _SOURCE.sub(source, _CITED.sub(steps, summary["text"])).strip()


def as_html(document, summary) -> str:
    """The same for the report."""
    from plexora.plugins.scimap.server import writeup

    def words(text):
        text = html.escape(str(text))
        text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<a href='\2'>\1</a>", text)
        text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<em>\1</em>", text)
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)

    out = []
    for kind, value in writeup._blocks(markdown(document, summary)):  # noqa: SLF001
        if kind == "heading":
            out.append(f"<p><strong>{words(value[1])}</strong></p>")
        elif kind == "list":
            tag = "ol" if value[0] else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{words(v)}</li>" for v in value[1]) + f"</{tag}>")
        elif kind == "table" and value:
            out.append("<table><thead><tr>" + "".join(f"<th>{words(c)}</th>" for c in value[0]) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{words(c)}</td>" for c in r) + "</tr>" for r in value[1:]) + "</tbody></table>")
        elif kind == "words":
            out.append(f"<p>{words(value)}</p>")
    return "<section class='summary'><h2>Summary</h2>" + "".join(out) + "</section>"
