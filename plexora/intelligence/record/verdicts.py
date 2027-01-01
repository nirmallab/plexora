"""What a declared test earned, judged in one place for the notebook, the record and the exported script.

The host finds the row each declared test named in its step's result (what a tool's table looks like is the host's
business); everything after that is here:

    settle(items, short=..., turned=...)   each hypothesis's status: SCIMAP Pro's `judge` after `familyAdjust` over
                                           the question's family, then a design hold, seen first, out of date
    leans(verdict)                         1 or -1 when too few images to test all go one way
    kept(verdict)                          what the record keeps of a verdict on its claim (`props.verdict`)

`JUDGED` and `HELD` are the maps the exported script carries (`reproduce.py`): the script and the notebook read the
same words because they read them from here.
"""

from __future__ import annotations

import json

#: SCIMAP Pro's judgement, in the host's words.
JUDGED = {"supported": "supported", "contradicted": "against", "insufficient replicates": "too_few",
          "not tested": "unsettled"}
#: A design reason a supported or against verdict is held back for, and the status it then reads.
HELD = {"groups": "unsettled", "images": "unsettled", "design": "unsettled", "same_split": "unsettled",
        "patients": "too_few",
        # Measured against a chance model that cannot tell a relation between two cell types from where each sits:
        # together (`chance`) leans, apart (`chance_alone`) shows nothing.
        "chance": "unsettled", "chance_alone": "unsettled"}
#: Fewer images than this cannot be tested; when all go one way, the result leans that way.
FEW_SAMPLES = 6
#: Statuses of the work, not of what the data says.
WORK = ("running", "outdated", "failed", "gone")
#: The row's numbers a verdict keeps.
ROW = ("effect", "p", "q", "lo", "hi", "n", "smallest", "unit", "test", "scale", "of", "against", "agree", "rows",
       "place", "label")


def judge(row, populations, sign, *, family, q_family) -> str:
    """One tested row's status from SCIMAP Pro's `judge`, before any hold."""
    from plexora.intelligence._scimappro import verdict as rules

    judged = rules.judge({"unit": row.get("unit"), "mode": "test"}, populations,
                         "enriched" if sign > 0 else "depleted", family_size=family, q_family=q_family,
                         cohort={"n": row.get("smallest") or row.get("n") or 0, "effect": row.get("effect"),
                                 "p": row.get("p"), "q_table": row.get("q"), "ci_low": row.get("lo"),
                                 "ci_high": row.get("hi"), "test": row.get("test") or ""})
    return JUDGED.get(judged["status"], "unsettled")


def settle(items, *, short=None, turned=None) -> dict:
    """`{id: verdict}` for every item whose row was found.

    `items`: `{id: {question, populations, sign, row, supposed, seen, state, same, ...}}`, the rest of each item kept
    as it is. `same`: the hypothesis supposes no difference, so a difference that passes, either way, is against it, and
    one that does not pass leaves it unsettled (never supported: a test that finds nothing shows nothing).
    `short(id, verdict)` -> `(reason, sentence)` or None: a design reason the host checked itself (groups that
    line up with batches, too few patients), asked only of a supported or against verdict. `turned(id, verdict)` ->
    `{text, ...}` or None: the difference going the other way in part of the samples, asked of a verdict that stands.
    """
    from plexora.intelligence._scimappro import verdict as rules

    out, families = {}, {}
    for hid, item in items.items():
        out[hid] = dict(item)
        families.setdefault(item["question"], {})[hid] = item["row"].get("p")
    for held in families.values():
        adjusted = rules.familyAdjust(held)
        for hid in held:
            said, row = out[hid], out[hid]["row"]
            # Read from the person's question once the whole table was made, not declared before it: the careful
            # count is every row of that table.
            if said.get("supposed") and row.get("q") is not None:
                adjusted[hid], said["whole"] = row["q"], row.get("rows")
            status = judge(row, said["populations"], said["sign"], family=len(held), q_family=adjusted.get(hid))
            if said.get("same") and status == "supported":
                status = "against"
            if status in ("supported", "against"):
                said["short"] = short(hid, said) if short else None
                status = HELD.get((said["short"] or [None])[0], status)
            if said.get("seen"):
                status = "seen_first"
            if said.get("state") == "outdated":
                status = "outdated"
            said.update(status=status, q=adjusted.get(hid), family=len(held))
            if status in ("supported", "against", "unsettled") and not said.get("short") and turned and not said.get("same"):
                found = turned(hid, said)
                if found:
                    said["turns"] = found
    return out


def leans(verdict, few: int = FEW_SAMPLES) -> int:
    """1 or -1 when too few images to test all go one way, for the hypothesis or against it; else 0."""
    row = verdict.get("row") or {}
    above, of = row.get("agree") or (None, None)
    if verdict.get("status") != "unsettled" or verdict.get("same") or not of or not 3 <= of < few or above not in (0, of):
        return 0
    return 1 if (row.get("effect") or 0) * (verdict.get("sign") or 0) > 0 else -1


def kept(verdict) -> dict:
    """What the record keeps of a verdict: enough to say its word and why, never the steps' tables."""
    row = verdict.get("row") or {}
    out = {"status": verdict["status"], "sign": verdict.get("sign"), "q": verdict.get("q"),
           "family": verdict.get("family"), "whole": verdict.get("whole"), "short": verdict.get("short"),
           "turns": verdict.get("turns"), "why": verdict.get("why"), "cells": list(verdict.get("cells") or ()),
           "same": bool(verdict.get("same")) or None,
           "row": {k: row[k] for k in ROW if row.get(k) is not None} or None}
    out["trend"] = leans(verdict)
    out = {k: v for k, v in out.items() if v not in (None, [], {})} | {"status": verdict["status"]}
    return json.loads(json.dumps(out, default=str))  # as the record gives it back, so a kept one compares equal


__all__ = ["FEW_SAMPLES", "HELD", "JUDGED", "WORK", "judge", "kept", "leans", "settle"]
