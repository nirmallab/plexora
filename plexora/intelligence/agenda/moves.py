"""The moves open now, in tiers, and the one a run makes next.

A situation is what a host knows, as plain data:

    questions   [{id, text, state: open|closed, answer?, hypotheses: [row]}], in the order they were chosen
                row: {id, text, role: main|rival, status, shown, test?: {tool, params, row, expect, ...},
                      objections: [{id, text, state, by?, rule_out?: {tool, settings}, limits?}],
                      from_idea?, trend?, held?}
                `status` is what the steps say (supported, against, unsettled, too_few, seen_first, outdated,
                untested, running, failed, gone); `shown` is the word on the page (supported, one_cohort, weak, ...,
                rejected).
    held        question ids waiting on a task for the person
    tasks       [{id, title, blocks?: [question ids]}], open ones
    steps       [{tool, params, state}] the steps the data has; `first_look` reads them
    facts       what the data is (`first_look.recipe` says which keys it reads)
    holdout     whether patients were set aside for confirmation
    gaps        [{key, text}] what the study does not know that a lookup could answer
    ideas       [{id, text}] directions that can be tested here
    pinned, dismissed   move ids a person pinned or dismissed

A move: `{id, kind, tier, question, hypothesis, title, why, by, do?, message?}`. `by` is who makes it: `code` (a step
runs, no model and no credits), `model` (the assistant, with `message` telling it what to do), `person` (only they
can). `id` is a digest of what the move is, so a pin or a dismissal holds while the move stays the same.
"""

from __future__ import annotations

from ..record._text import digest
from . import first_look

TIERS = {0: "First look", 1: "Fix", 2: "Tell apart", 3: "Firm up", 4: "Fill in"}
#: Words of the page a question's hypotheses can rest at.
SETTLED = ("supported", "one_cohort", "against", "mixed", "too_little")
#: What the steps say when a declared test has not given a result yet.
NOT_RUN = ("untested", "gone")
#: Most rivals a question is framed with.
RIVALS = 3
#: Ways a declared row can go, by sign.
UP, DOWN = ("more", "higher", "closer_together"), ("less", "lower", "farther_apart")
WHO = ("code", "model", "person")


def _id(kind, question=None, hypothesis=None, extra=None) -> str:
    return "mv_" + digest({"k": kind, "q": question, "h": hypothesis, "x": extra}, 6)


def _move(kind, tier, title, why, by, *, question=None, hypothesis=None, do=None, message=None, extra=None) -> dict:
    return {"id": _id(kind, question, hypothesis, extra if extra is not None else do), "kind": kind, "tier": tier,
            "question": question, "hypothesis": hypothesis, "title": title, "why": why, "by": by, "do": do,
            "message": message}


def _live(q) -> list:
    return [h for h in q.get("hypotheses") or () if h.get("shown") != "rejected"]


def _sign(test) -> int:
    way = (test or {}).get("expect")
    return 1 if way in UP else -1 if way in DOWN else 0


def _same_test(a, b) -> bool:
    return a.get("tool") == b.get("tool") and list(a.get("row") or ()) == list(b.get("row") or ()) and \
        (a.get("between") or None) == (b.get("between") or None) and (a.get("than") or None) == (b.get("than") or None)


def discriminating(q) -> list:
    """The hypotheses of `q` whose declared test another live hypothesis also declared, expecting the other way: one
    run tells them apart. In the order of the question."""
    rows = [h for h in _live(q) if h.get("test")]
    return [h["id"] for h in rows if any(o is not h and _same_test(h["test"], o["test"])
                                         and _sign(h["test"]) * _sign(o["test"]) < 0 for o in rows)]


def settled(q) -> bool:
    """Nothing left to work on: closed by a person, every main hypothesis set aside, each with a word to rest at, or
    a question with no hypothesis answered by a description its steps hold (it asked what is there, not whether)."""
    if q.get("state") == "closed":
        return True
    answer = q.get("answer") or {}
    if not q.get("hypotheses") and answer.get("steps") and not answer.get("untested"):
        return True
    main = [h for h in q.get("hypotheses") or () if h.get("role", "main") == "main"] or list(q.get("hypotheses") or ())
    live = [h for h in main if h.get("shown") != "rejected"]
    if main and not live:
        return True
    return bool(live) and all(h.get("shown") in SETTLED for h in live)


# -- per question ---------------------------------------------------------------------------------------------


def _fix(q) -> list:
    out = []
    for h in _live(q):
        if h.get("status") == "outdated":
            out.append(_move("rerun", 1, f"Test again: {h['text']}", "Something its result was made from has changed.",
                             "code", question=q["id"], hypothesis=h["id"], do={"test": h["id"]}))
        for o in h.get("objections") or ():
            if o.get("state") != "open" or o.get("limits") == "interpretation":
                continue
            rule = o.get("rule_out") or {}
            if rule.get("tool"):
                out.append(_move("check", 1, f"Rule out: {o['text']}", "It could explain the result away, and a step "
                                 "here can test it.", "code", question=q["id"], hypothesis=h["id"],
                                 do={"tool": rule["tool"], "params": dict(rule.get("settings") or {})},
                                 extra={"objection": o["id"]}) | {"objection": o["id"]})
            elif h.get("status") in ("supported", "unsettled") or h.get("held"):
                out.append(_move("check", 1, f"Find a check for: {o['text']}", "It could explain the result away, and "
                                 "nothing has tested it yet.", "model", question=q["id"], hypothesis=h["id"],
                                 extra={"objection": o["id"]},
                                 message=f"An objection to \"{h['text']}\" is open: {o['text']}. Find the analysis "
                                         "that could rule it out, say what it would show if the objection held, and "
                                         "run it. If nothing here can test it, say so in one sentence.") | {"objection": o["id"]})
    return out


def _tell_apart(q) -> list:
    rows, out = _live(q), []
    if not rows:
        if not (q.get("answer") and not q["answer"].get("untested")):
            out.append(_move("frame", 2, f"Choose a test: {q['text']}", "What each explanation expects decides which analysis "
                             "can answer it.", "model", question=q["id"],
                             message=f"Before running anything, record up to {RIVALS} hypotheses that could answer "
                                     "this question, one of them technical (staining, segmentation, gating, batch or "
                                     "the tissue edge could give the same result). For each, declare the test that "
                                     "would show it and which way its row should go, so that the rivals expect "
                                     "different results on the same test where they can."))
        return out
    rivals = [h for h in rows if h.get("role") == "rival"]
    if not rivals and len(rows) < RIVALS:
        main = rows[0]
        out.append(_move("rival", 2, f"Add a rival to: {main['text']}", "A result counts for more once something else "
                         "that would give it is ruled out.", "model", question=q["id"], hypothesis=main["id"],
                         message=f"\"{main['text']}\" has no rival. Record one other explanation of the same result, a "
                                 "technical one if the data could produce it (staining, segmentation, gating, batch), "
                                 "as a rival hypothesis, and declare what it expects on the same test before that "
                                 "test runs. Run nothing else."))
    for h in rows:
        if h.get("status") in NOT_RUN and not h.get("test"):
            out.append(_move("predict", 2, f"Choose a test for: {h['text']}", "A test chosen before its result is seen "
                             "can count for or against it.", "model", question=q["id"], hypothesis=h["id"],
                             message=f"Declare the test of \"{h['text']}\": the analysis, the row of its result and "
                                     "which way that row should go. Do not run it yet."))
    apart = discriminating(q)
    for h in sorted((h for h in rows if h.get("status") in NOT_RUN and h.get("test")),
                    key=lambda h: (h["id"] not in apart, h.get("role") != "main")):
        why = "Its rivals expect opposite results on it." if h["id"] in apart else "Its test was chosen and has not run."
        out.append(_move("test", 2, f"Test: {h['text']}", why, "code", question=q["id"], hypothesis=h["id"],
                         do={"test": h["id"]}))
    return out


def _firm_up(q, holdout) -> tuple[list, list]:
    out, limits = [], []
    for h in _live(q):
        unasked = h.get("status") == "seen_first" or h.get("from_idea") or h.get("trend")
        if unasked and h.get("shown") not in ("against", "too_little"):
            if holdout:
                out.append(_move("confirm", 3, f"Confirm in the patients set aside: {h['text']}", "It was read off the "
                                 "same patients that would test it; only others can confirm it.", "model",
                                 question=q["id"], hypothesis=h["id"],
                                 message=f"\"{h['text']}\" was read off the patients it was seen in. Declare its test "
                                         "first, then run it on the patients set aside for confirmation only."))
            else:
                limits.append({"question": q["id"], "hypothesis": h["id"],
                               "why": "It was read off these patients: only new patients would confirm it."})
        elif h.get("shown") == "one_cohort":
            out.append(_move("robust", 3, f"Check how robust: {h['text']}", "It holds across these patients; it "
                             "should not rest on one of them, or on one radius.", "model", question=q["id"],
                             hypothesis=h["id"],
                             message=f"\"{h['text']}\" holds in one cohort. Check whether it rests on one patient or one "
                                     "setting: leave each patient out, or try another radius. Run at most two "
                                     "analyses."))
    return out, limits


def _cannot(q, found) -> dict | None:
    """Why a question with no move left and no word to rest at cannot go on here, or None."""
    if found or settled(q):
        return None
    rows = _live(q)
    if any(h.get("status") == "too_few" for h in rows):
        return {"question": q["id"], "why": "Too few patients in a group to test it."}
    if any(h.get("status") == "failed" for h in rows):
        return {"question": q["id"], "why": "Its test did not run here."}
    if any(h.get("status") == "running" for h in rows):
        return None
    return {"question": q["id"], "why": "Nothing here can move it further."}


# -- all of it --------------------------------------------------------------------------------------------------


def compute(situation) -> dict:
    """`{moves, limits, cannot, tasks, hidden}`: every open move best first; what only new data could do; the
    questions nothing here can move; what waits on the person; the dismissed moves that would be open."""
    s = situation or {}
    dismissed, pinned = set(s.get("dismissed") or ()), list(s.get("pinned") or ())
    held = set(s.get("held") or ())
    moves, limits, cannot = [], [], []
    # The first look needs the host to say which steps the data has; without that nothing is known to be missing.
    for spot in first_look.recipe(s.get("facts") or {}, s["steps"]) if s.get("steps") is not None else ():
        moves.append(_move("look", 0, spot["title"], spot["why"], "code", do={"tool": spot["tool"], "params": {}},
                           extra=spot["tool"]))
    for order, q in enumerate(s.get("questions") or ()):
        if q.get("state") == "closed":
            continue
        found = _fix(q) + ([] if settled(q) else _tell_apart(q))
        more, kept = _firm_up(q, bool(s.get("holdout")))
        found += more
        limits += kept
        if q["id"] in held:
            for m in found:
                m["waiting"] = True
        stuck = _cannot(q, found)
        if stuck:
            cannot.append(stuck)
        for m in found:
            m["order"] = order
        moves += found
    for gap in s.get("gaps") or ():
        moves.append(_move("lookup", 4, gap["text"], "The study does not know this yet; a search is free.", "model",
                           extra=gap.get("key") or gap["text"],
                           message=f"Look this up before relying on it, with the free lookups: {gap['text']}"))
    for idea in s.get("ideas") or ():
        moves.append(_move("idea", 4, idea["text"], "It can be tested with this data.", "person", extra=idea["id"]))
    hidden = [m["id"] for m in moves if m["id"] in dismissed]
    moves = [m for m in moves if m["id"] not in dismissed]
    rank = {mid: i for i, mid in enumerate(pinned)}
    for m in moves:
        m["pinned"] = m["id"] in rank
    moves.sort(key=lambda m: (rank.get(m["id"], len(rank)), m["tier"], m.get("order", 1_000)))
    tasks = [{"id": t["id"], "title": t.get("title"), "kind": "ask", "by": "person", "blocks": t.get("blocks") or []}
             for t in s.get("tasks") or ()]
    return {"moves": moves, "limits": limits, "cannot": cannot, "tasks": tasks, "hidden": hidden}


def pick(moves, *, questions=None, tried=None, who=("code", "model"), look=False) -> dict | None:
    """The move a run makes next among `questions` (ids; all when None): the first not waiting on the person, made by
    `who`, and not one this run already made without anything changing. A move made twice is not made a third time.

    The first look is made only with `look`: a quality check changes what every later step reads, so a run on a
    chosen question does not make one unasked; "Next" offers it to the person."""
    tried = tried or {}
    allowed = set(questions) if questions is not None else None
    for m in moves:
        if m["by"] not in who or m.get("waiting"):
            continue
        if m["kind"] in ("lookup", "idea") or (m["kind"] == "look" and not look):
            continue
        if allowed is not None and m["question"] not in allowed and m["kind"] != "look":
            continue
        seen = tried.get(m["id"]) or {}
        if seen.get("times", 0) >= 2 or (seen.get("times") and not seen.get("changed")):
            continue
        return m
    return None


def first(moves, n: int = 3) -> list:
    """What the page's "Next" shows: up to `n` moves anyone can start, each with its line of why."""
    out = []
    for m in moves:
        if m.get("waiting"):
            continue
        out.append({k: m.get(k) for k in ("id", "kind", "tier", "title", "why", "by", "question", "hypothesis",
                                          "pinned", "objection")} | {"tier_name": TIERS[m["tier"]]})
        if len(out) == n:
            break
    return out


__all__ = ["RIVALS", "SETTLED", "TIERS", "compute", "discriminating", "first", "pick", "settled"]
