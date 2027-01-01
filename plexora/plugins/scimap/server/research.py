"""What the Research view, a hypothesis's own page and the study's home read. Nothing here decides anything: the
notebook's ledger (questions.py) and the study's record (record.py) do, and this puts them side by side.

    changed(notebook_id, asked)      what moved, newest first: words that changed, ideas, decisions, lessons
    why(notebook_id, hypothesis)     for it, against it, what else could explain it, decisions, history
    home(notebook_id)                the study: objective, established, open, opportunities, notebooks
"""

from __future__ import annotations

import datetime
import logging

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.research")

CHANGES = 8
HOME_ROWS = 3


def _at(stamp) -> float | None:
    """A record's time as seconds."""
    if isinstance(stamp, (int, float)):
        return float(stamp)
    try:
        when = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=datetime.timezone.utc)).timestamp()


def _who(by) -> str:
    return "You" if (by or {}).get("kind") == "person" else "Assistant"


def _studied(notebook_id):
    from plexora.plugins.scimap.server import study

    study_id = study.of(notebook_id)
    return (study_id, study.store_of(study_id)) if study_id and study.available() else (study_id, None)


# -- what changed --------------------------------------------------------------------------------


#: What a lesson came from, by its kind (`record.study.LESSON_KINDS`).
LESSON_WORDS = {"failed": "Did not work", "uninformative": "Told nothing", "misleading": "Misled",
                "not_measurable": "Could not be measured", "corrected": "You corrected it"}


def _marked(notebook_id, asked=None) -> dict:
    """`{hypothesis: (shown, mark)}` for this notebook's hypotheses whose word carries a mark ("Worth checking")."""
    from plexora.plugins.scimap.server import questions

    try:
        rows = (asked or questions.ledger(notebook_id))["questions"]
    except Exception:  # noqa: BLE001 -- what changed is told without the marks
        return {}
    return {h["id"]: (h["shown"], h["mark"]) for q in rows for h in q["hypotheses"] if h.get("mark")}


def changed(notebook_id, asked=None, *, everywhere=False) -> list:
    """`[{text, detail, at, hypothesis?, idea?, notebook}]`, newest first. A first word counts from "not tested"."""
    from plexora.plugins.scimap.server import words

    _study, held = _studied(notebook_id)
    if held is None:
        return []
    mine = lambda n: everywhere or (n.get("props") or {}).get("notebook") == notebook_id  # noqa: E731
    out = []
    marked = _marked(notebook_id, asked)
    for n in held.nodes("claim"):
        props = n.get("props") or {}
        if not mine(n) or not props.get("words"):
            continue
        was, last = "untested", None
        for w in props["words"]:
            if w["shown"] != was:
                last = {"kind": "word", "text": n["text"], "was": words.page(was)["page"], "at": w["at"],
                        "now": words.badge(w["shown"]),
                        "detail": f"{words.page(was)['page']}, now {words.page(w['shown'])['page'].lower()}",
                        "hypothesis": n["id"], "notebook": props.get("notebook")}
                out.append(last)
            was = w["shown"]
        mark = marked.get(n["id"])
        if last and mark and mark[0] == last["now"]["shown"]:
            # The word it carries now, as the page shows it: never without what stands beside it there.
            last["now"] = {**last["now"], "word": f"{last['now']['word']} \u00b7 {mark[1]['word']}", "tone": mark[1]["tone"],
                           "page": f"{words.page(last['now']['shown'], True)['page']} \u00b7 {mark[1]['word']}",
                           "page_tone": mark[1]["tone"]}
            last["detail"] = f"{last['was']}, now {words.page(last['now']['shown'], True)['page'].lower()}. {mark[1]['text']}"
    for n in held.nodes("opportunity"):
        if mine(n) and n["state"] == "open":
            out.append({"kind": "idea", "text": n["text"], "detail": "Added to ideas", "at": _at(n["created_at"]),
                        "idea": (n["props"] or {}).get("idea"), "notebook": (n["props"] or {}).get("notebook")})
    for n in held.nodes("decision"):
        back = n["state"] == "reversed"
        out.append({"kind": "decision", "text": n["text"], "at": _at(n["updated_at"] if back else n["created_at"]),
                    "detail": ("Decision taken back: " + ((n["props"] or {}).get("reversed_why") or "")) if back
                    else f"Decided by {'you' if _who(n['by']) == 'You' else 'the assistant'}"})
    for n in held.nodes("lesson"):
        out.append({"kind": "lesson", "text": n["text"], "detail": LESSON_WORDS.get(n.get("kind"), "Lesson"),
                    "at": _at(n["created_at"])})
    return sorted((c for c in out if c["at"]), key=lambda c: -c["at"])


# -- why a hypothesis reads as it does -------------------------------------------------------------


def _number(value) -> str:
    return f"{value:.2g}"


def _size(row, readout) -> str | None:
    effect = readout.get("effect")
    if effect is None:
        return None
    groups = (row.get("groups") or ()) if isinstance(row, dict) else ()
    log = "ratio" in str(readout.get("effect_metric") or "").lower() or "null" in str(readout.get("effect_metric") or "") \
        or str(row.get("arguments", {}).get("values") or "").startswith("interaction")
    if log and not groups:
        return f"{_number(2 ** effect)} times chance"
    if log:
        return f"{_number(2 ** effect)} times, {groups[-1]} against {groups[0]}"
    return f"Difference {_number(effect)}" + (f", {groups[-1]} against {groups[0]}" if len(groups) == 2 else "")


def _evidence_row(notebook_id, evidence, link, cells, titles) -> dict:
    """One result about a claim in one line, with the step it is from."""
    record, readout = evidence.get("record") or {}, link.get("readout") or {}
    where, _, run = str(evidence["execution_ref"]).partition(":")
    run = run.partition(".")[0]
    at = cells.get(run) if where == notebook_id else None
    arms = (record.get("evidence") or {}).get("nPerGroup") or []
    n, unit = evidence.get("n_replicates"), str(evidence.get("unit") or "sample")
    unit = "image" if unit in ("imageid", "image_id") else unit.replace("_", " ")
    said = [_size(record, readout)]
    if evidence["tier"] == "cohort":
        said.append(f"{' against '.join(str(a) for a in arms)} {unit}s" if len(arms) == 2 else f"{n} {unit}s" if n else None)
        q, p = readout.get("q"), readout.get("p")
        if q is not None or p is not None:
            value = q if q is not None else p
            said.append(("adjusted p " if q is not None else "p ") + ("below 0.001" if value < .001 else _number(value)))
    return {"text": ", ".join(s for s in said if s) or "Looked at", "kind": "tested" if evidence["tier"] == "cohort" else
            "observed", "cell_id": (at or {}).get("cell_id"), "number": (at or {}).get("number"),
            "notebook": None if where == notebook_id else where, "title": titles.get(where), "role": link["role"],
            "not_significant": "not_significant" in (readout.get("reasons") or ())}


def why(notebook_id, hypothesis_id) -> dict:
    from plexora.plugins.scimap.server import lineage, notebooks, questions, store, words

    shown = notebooks.view(notebook_id)
    asked = questions.ledger(notebook_id, shown)
    q, h = next(((q, h) for q in asked["questions"] for h in q["hypotheses"] if h["id"] == hypothesis_id), (None, None))
    if h is None:
        raise RunError("invalid_input", "That hypothesis is no longer in the notebook.")
    document = store.load(notebook_id)
    cells = {}
    for i, c in enumerate(document["cells"], 1):
        run = lineage.shown_run(c)
        if run:
            cells[run["run_id"]] = {"cell_id": c["id"], "number": i, "tool": c["tool"]}
    study_id, held = _studied(notebook_id)
    out = {"question": {"id": q["id"], "text": q["text"]}, "hypothesis": h, "for": [], "against": [], "neither": [],
           "rivals": [], "decisions": [], "history": [], "stale": 0}
    own = h["steps"][-1]["cell_id"] if h["steps"] else None
    if h["effect"] and own and h["status"] not in ("outdated", "failed", "gone", "running"):
        side = "against" if h["status"] == "against" else "for" if h["shown"] not in ("not_shown", "too_little", "untested") \
            else "neither"
        out[side].append({"text": h["said"].rstrip("."), "kind": "observed" if h["status"] == "seen_first" else "tested",
                          "cell_id": own, "number": h["steps"][-1]["number"], "own": True})
    if held is not None:
        from plexora.plugins.scimap.server import study

        titles = {n["id"]: n["title"] for n in study.get(study_id)["notebooks"]}
        seen = {own}
        # The best-tested half of a step first: its per-image half says nothing the other does not.
        links = [(l, held.evidence(l["evidence_id"])) for l in held.links(claim=hypothesis_id)]
        for link, evidence in sorted(links, key=lambda le: (le[1]["tier"] != "cohort", le[1]["execution_ref"])):
            if evidence["validity"] != "valid":
                out["stale"] += evidence["validity"] == "stale"
                continue
            row = _evidence_row(notebook_id, evidence, link, cells, titles)
            key = row["cell_id"] or evidence["execution_ref"].partition(".")[0]
            if key in seen or (row["notebook"] is None and row["cell_id"] is None):
                continue
            seen.add(key)
            side = {"supports": "for", "challenges": "against", "contextual_support": "for",
                    "contextual_challenge": "against"}.get(link["role"], "neither")
            out[side].append(row)
        from plexora.intelligence.record import lookagain

        wanted = {hypothesis_id, q["id"]}
        about = [n for n in held.nodes("decision") if wanted & {e["dst"] for e in held.edgesFrom(n["id"], "about")}]
        try:
            looks = lookagain.marks(held, about)
        except Exception:  # noqa: BLE001 -- the decisions stand without the mark
            log.warning("the decisions of %s were not checked again", hypothesis_id, exc_info=True)
            looks = {}
        for n in about:
            out["decisions"].append({"id": n["id"], "text": n["text"], "why": (n["props"] or {}).get("why"),
                                     "by": _who(n["by"]), "at": _at(n["created_at"]), "reversed": n["state"] == "reversed",
                                     "look_again": looks.get(n["id"])})
        node = held.nodeRow(hypothesis_id) or {}
        kept = [w for w in (node.get("props") or {}).get("words") or []]
        out["history"] = [{**words.badge("untested"), "at": _at(node.get("created_at")), "said": None},
                          *({**words.badge(w["shown"]), "at": w["at"], "said": w.get("said")} for w in kept
                            if w["shown"] != "untested")] if kept else []
    test = h.get("test")
    if test:
        between = test.get("between") or {}
        chosen = [{"text": "Test: " + (h["expects"] or "declared"), "at": test.get("declared_at"), "by": _who(test.get("by")),
                   "why": "The question supposes it" if test.get("supposed") else
                   "Chosen after its result was on the page" if test.get("seen_in") or h["status"] == "seen_first"
                   else "Set before the test"}]
        if between.get("replicate"):
            chosen.append({"text": f"Each {str(between['replicate']).replace('_', ' ')} counted once", "at": test.get("declared_at"),
                           "by": _who(test.get("by")), "why": f"Compared between {between.get('by')} groups"})
        out["decisions"] = chosen + out["decisions"]
    for other in q["hypotheses"]:
        if other["id"] != h["id"]:
            out["rivals"].append({"id": other["id"], "text": other["text"], "detail": other["said"], "hypothesis": True,
                                  **{k: other[k] for k in words.SAID}})
    out["objections"] = _objections(notebook_id, asked, h, held)
    return out


#: What became of an objection, by its state; an open one says nothing until something ran.
SETTLED_AS = {"ruled_out": "Ruled out", "run": "Ran: read what it shows", "addressed": "Dealt with",
              "untestable": "Cannot be tested here"}


def _rule(rule) -> str | None:
    """What would rule an objection out, in words: the step and the settings it names."""
    from plexora.plugins.scimap.server import tools

    if not (rule or {}).get("tool"):
        return None
    name = (tools.TOOLS.get(rule["tool"]) or {}).get("name") or str(rule["tool"])
    settings = "; ".join(f"{k}: {v}" for k, v in (rule.get("settings") or {}).items())
    return f"a {name} step" + (f", {settings}" if settings else "")


def _objections(notebook_id, asked, h, held) -> list:
    """The objections to a hypothesis, each with what would rule it out, who raised it and when, what became of it,
    and the agenda's move for it: run by code when a step can test it, else asked of the assistant."""
    from plexora.intelligence.agenda import moves

    from plexora.plugins.scimap.server import agenda

    found = {}
    try:
        situation = {"questions": agenda.questions_of(asked["questions"]), **agenda._marks(notebook_id)}  # noqa: SLF001
        found = {m["objection"]: m for m in moves.compute(situation)["moves"] if m.get("objection")}
    except Exception:  # noqa: BLE001 -- the objections stand without their moves
        log.warning("the moves of %s's objections were not worked out", h["id"], exc_info=True)
    out = []
    for o in h["objections"]:
        answer = o.get("answer") or {}
        word = SETTLED_AS.get(o["state"]) or (f"Still open: {answer['says']}" if answer.get("says") else None)
        move = found.get(o["id"])
        out.append({"id": o["id"], "text": o["text"], "note": o.get("note"), "rule": _rule(o.get("rule_out")),
                    "by": _who(o.get("by")), "at": o.get("at"),
                    "state": o["state"], "word": word, "tone": "plain" if o["state"] != "open" else "warn",
                    "mine": o["state"] == "open",
                    "move": {k: move.get(k) for k in ("id", "by", "kind", "message")} if move else None})
    return out


# -- the study's home ------------------------------------------------------------------------------


def _patients(notebooks_) -> tuple:
    """`(count, what is counted)` over the study's notebooks: the same data in two of them counts once."""
    from plexora.plugins.scimap.server import door, store

    held, unit = {}, "patients"
    for n in notebooks_:
        try:
            facts = door.vocabulary(n["id"], document=store.load(n["id"]))
        except Exception:  # noqa: BLE001 -- a notebook with no data yet
            continue
        people = set(facts["patients"].values()) or set(facts["sample_ids"])
        if not facts["patients"]:
            unit = "images"
        held.setdefault(facts["identity_fp"], people)
    return sum(len(p) for p in held.values()), unit


def _notebook_rows(notebooks_) -> list:
    from plexora.plugins.scimap.server import assistant, notebooks, store

    out = []
    for n in notebooks_:
        document = store.load(n["id"])
        cells = [c for c in document["cells"]]
        service = assistant._SERVICES.get(n["id"])  # noqa: SLF001 -- asked only when it is open already
        cid = service.current() if service else None
        out.append({**n, "steps": len(cells), "at": document.get("updated_at") or n["created_at"],
                    "running": bool(cid and service.running(cid)) or any(
                        (c.get("run") or {}).get("status") in ("running", "queued") for c in cells),
                    "from": (store.get_meta(n["id"], "started_from", None) or {}).get("text")})
    return sorted(out, key=lambda n: -(n["at"] or 0))


def home(notebook_id) -> dict:
    """Everything the study's home shows, for the study this notebook is in (its own until it joins one)."""
    from plexora.intelligence.belief import kinds

    from plexora.plugins.scimap.server import notes, questions, store, study, words

    card = notes.card(notebook_id)
    mine = card["study"] or {"id": None, "title": store.load(notebook_id).get("title"), "notebooks": [
        {"id": notebook_id, "title": store.load(notebook_id).get("title") or "Untitled notebook", "created_at": 0}]}
    titles = {n["id"]: n["title"] for n in mine["notebooks"]}
    asked = {}
    for one in titles:
        try:
            asked[one] = questions.ledger(one)["questions"]
        except Exception:  # noqa: BLE001 -- one notebook that cannot be read does not hide the others
            asked[one] = []
    established, open_ = [], []
    for one, rows in asked.items():
        for q in rows:
            # Established: a word that holds with nothing noticed beside it. One that carries "Worth checking" is open
            # until somebody judges what was noticed.
            settled = [h for h in q["hypotheses"] if h["role"] == "main" and not h["held"] and not h.get("mark")
                       and h["shown"] in ("supported", "one_cohort", "against")]
            for h in settled:
                established.append({"text": h["text"], "detail": h["said"], "notebook": one, "hypothesis": h["id"],
                                    "pinned": h["pinned"], "badge": {k: h[k] for k in words.SAID},
                                    "mark": h.get("mark"),
                                    "kind": kinds.WORDS.get(h.get("kind"))})
            if q["badge"] is None or q["state"] == "closed" or (settled and q["status"] == "answered"):
                continue
            main = next((h for h in q["hypotheses"] if h["role"] == "main" and h not in settled), None)
            if settled and main is None:
                continue
            # Every turn about it was stopped before an answer: nobody left it open on purpose. It stays on the Research
            # page; here it is listed once something about it holds.
            if q.get("stopped") and not (main and main.get("mark")):
                continue
            open_.append({"text": q["text"], "detail": main["said"] if main and main["status"] != "untested" else None,
                          "notebook": one, "question": q["id"], "hypothesis": (main or {}).get("id"),
                          "mark": (main or {}).get("mark"),
                          "badge": {k: main[k] for k in words.SAID} if main else q["badge"]})
    established.sort(key=lambda r: (not r["pinned"], words.ORDER.index(r["badge"]["shown"])))
    count, unit = _patients(mine["notebooks"])
    from plexora.plugins.scimap.server import opportunities

    return {"study": {"id": mine["id"], "title": mine["title"]}, "objective": card["objective"],
            "counts": {"notebooks": len(titles), "people": count, "unit": unit},
            "established": established, "open": open_, "opportunities": opportunities.listing(notebook_id, titles),
            "notebooks": _notebook_rows(mine["notebooks"]), "available": study.available(),
            "titles": titles, "here": notebook_id, "design": card["design"]}
