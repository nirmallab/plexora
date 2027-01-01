"""A conclusion read by a second scientist before the person sees it (`plexora.intelligence.review`), and answered by going on.

    due(notebook_id, text, made, reach)     the steps the draft concludes from, when there is a conclusion to read; else []
                                            (`again`: a second time in a turn, only after a new step that tested something)
    look(notebook_id, asked, text, ...)     one call: `{points, left_out, steps, credits}`; None when it could not be made
    keep(notebook_id, found, made)          what became of each point once the final answer is there
    open_points(notebook_id)                the ones nobody has settled, for the outline: later turns know of them
    on() / switch(notebook_id, on)          the switch

What is read: an answer that rests on a step this turn made and that tested something (a hypothesis written down first, a
comparison across samples, a script's own number), or that says more than a test behind it (`reach`, from the answer check:
samples compared with no test between them, a cause). A description, a changed plot or a chat about the data is not.

Nothing here touches a claim, its word or the answer. The one who wrote the draft runs the checks that are named, or says why
they do not matter. A point nobody settled stays visible, beside the answer and in the outline.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger("plexora.scimap.review")

KEY, SWITCH = "reviews", "review_answers"
#: The steps whose results go along, and how many points the notebook keeps.
STEPS, KEPT = 5, 12
#: Parts of the outline a reader of the science has no use for.
NOT_FOR_IT = ("ready", "blocked", "ideas", "other_notebooks")


def on(notebook_id) -> bool:
    from plexora.plugins.scimap.server import store

    return store.get_meta(notebook_id, SWITCH, None) is not False


def switch(notebook_id, to) -> None:
    from plexora.plugins.scimap.server import store

    store.put_meta(notebook_id, SWITCH, bool(to))


def _numbers(notebook_id) -> dict:
    from plexora.plugins.scimap.server import store

    return {c["id"]: i for i, c in enumerate(store.load(notebook_id)["cells"], 1)}


def _tested(notebook_id) -> set:
    """The steps that test a hypothesis written down in this notebook."""
    from plexora.plugins.scimap.server import questions

    return {s["cell_id"] for q in questions.ledger(notebook_id)["questions"] for h in q["hypotheses"] for s in h["steps"]}


#: The page words of a hypothesis whose test found nothing.
NOTHING = ("not_shown", "too_little", "untested")


def _found_nothing(notebook_id, cell_id) -> bool:
    """Whether a tested step showed nothing: no row of its table passes, and every hypothesis resting on it reads as not
    shown. Such a draft has no finding to overstate (calling the groups alike is the answer check's), and reading it
    cost 4 to 9 more steps for the same answer in three test rounds (2027-01-01). Unknown counts as something."""
    from plexora.plugins.scimap.server import notebooks, questions

    try:
        passing = (notebooks.summary(notebook_id, cell_id).get("contract") or {}).get("passing")
        words = [h.get("shown") for q in questions.ledger(notebook_id)["questions"] for h in q["hypotheses"]
                 if any(s["cell_id"] == cell_id for s in h["steps"])]
        # The step a hypothesis's test was made from (the shares it compared) has no count of its own: its word says it.
        return not passing and all(w in NOTHING for w in words) and (passing == 0 or bool(words))
    except Exception:  # noqa: BLE001 -- not known: read it
        return False


def due(notebook_id, text, made, reach=(), again=False) -> list:
    """The step numbers behind a conclusion the draft draws from new evidence. `made`: the steps of this turn, or with
    `again` the ones made since this turn's answer was last read: it is read a second time only when one of them
    tested something."""
    from plexora.plugins.scimap.server import agentsteps, answercheck, store

    cells = store.load(notebook_id)["cells"]
    cited = [n for part in answercheck.sentences(text) for n in answercheck.cited(part) if 1 <= n <= len(cells)]
    behind, tested = list(dict.fromkeys(cited)), _tested(notebook_id)
    for n, c in enumerate(cells, 1):
        # An answer that cites nothing still rests on what its turn tested.
        if c["id"] in (made or ()) and c["id"] in tested and n not in behind:
            behind.append(n)
    for n in behind:
        cell = cells[n - 1]
        if cell["id"] not in (made or ()) or _found_nothing(notebook_id, cell["id"]):
            continue
        if cell["id"] in tested or not again and (n in reach or cell.get("tool") == "python"):
            return behind
        try:
            if agentsteps.digest(notebook_id, cell["id"]).get("tested_between_samples"):
                return behind
        except Exception:  # noqa: BLE001 -- a step with no result concludes nothing
            continue
    return []


def material(notebook_id, asked, text, steps, audit=()) -> tuple:
    """`(what the reviewer reads, the analyses it may ask for)`: the record as the analyst has it."""
    from plexora.plugins.scimap.server import agentsteps, store

    outline = agentsteps.outline(notebook_id)
    cells, results = store.load(notebook_id)["cells"], []
    for n in steps[:STEPS]:
        try:
            held = agentsteps.digest(notebook_id, cells[n - 1]["id"])
        except Exception:  # noqa: BLE001 -- not run, or gone
            continue
        results.append({k: v for k, v in held.items() if k not in ("cell_id", "views", "plots", "made", "saved_as") and v})
    return ({"asked": str(asked or "")[:1_500], "draft": str(text), "record": {k: v for k, v in outline.items() if k not in NOT_FOR_IT},
             "results": results, **({"not_found_by_code": list(audit)} if audit else {})}, list(outline.get("ready") or ()))


def _ask(notebook_id, packet, conversation=None) -> tuple:
    """The reading's one call, written to the notebook's ledger under the conversation it reads for."""
    from plexora.plugins.scimap.server import assistant, ideas

    # In a turn: what it costs is the turn's too.
    calls = ideas._Calls(notebook_id, int(time.time() * 1000), conversation,  # noqa: SLF001
                         assistant._SERVICES.get(notebook_id) if conversation else None)  # noqa: SLF001
    said = calls.ask(packet["task"], packet["system"], packet["user"], packet["schema"], packet["max_tokens"],
                     capability="text_reasoning")
    return said, calls.charged


def look(notebook_id, asked, text, steps, audit=(), ask=None, conversation=None) -> dict | None:
    """The draft read once. A reading that cannot be made never holds an answer back."""
    from plexora.intelligence import review

    try:
        seen, tools = material(notebook_id, asked, text, steps, audit)
        answer, charged = (ask or _ask)(notebook_id, review.packet(seen, tools), conversation)
        found = review.accept(answer, steps=_numbers(notebook_id).values(), tools=tools)
    except Exception:  # noqa: BLE001
        log.warning("a conclusion was not read before it was final", exc_info=True)
        return None
    return {**found, "steps": steps, "charged": charged}


def keep(notebook_id, found, made) -> list:
    """The points with what became of them, kept with the notebook: `made`, the steps run since the reading."""
    from plexora.intelligence import review

    from plexora.plugins.scimap.server import store

    cells = store.load(notebook_id)["cells"]
    ran = {c["tool"] for c in cells if c["id"] in (made or ())}
    points = review.after(found.get("points"), ran)
    if points:
        ids = {i: c["id"] for i, c in enumerate(cells, 1)}
        rows = [{"problem": p["problem"], "would_change": p["would_change"], "check": p["check"], "state": p["state"],
                 "cells": [ids[n] for n in p["steps"] if n in ids], "at": time.time()} for p in points]
        store.put_meta(notebook_id, KEY, [*(store.get_meta(notebook_id, KEY, None) or []), *rows][-KEPT:])
    return points


def open_points(notebook_id) -> list:
    """What a reviewer asked and nobody settled, while the steps it is about are there."""
    from plexora.plugins.scimap.server import store

    at = _numbers(notebook_id)
    out = []
    for p in store.get_meta(notebook_id, KEY, None) or []:
        steps = [at[c] for c in p["cells"] if c in at]
        if p["state"] == "open" and (steps or not p["cells"]):
            out.append(p["problem"] + (f" [step {', '.join(map(str, steps))}]" if steps else ""))
    return out[-4:]
