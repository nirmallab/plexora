"""A conclusion read by somebody else before it is final.

    packet(material)              the reviewer's call: task, system text, material, schema
    accept(answer, steps, tools)  the points that can be followed: each names what it is about and rests on steps there are
    note(points, can_run)         what the one who wrote the draft is told
    checking(found)               what is being looked into, in the reader's words, for the page
    after(points, ran)            what became of each: `checked` when the analysis it asked for ran since, else `open`

The reviewer sees what the analyst sees (the study, the steps and their results, what was tried, what is in doubt) and the
draft, never the conversation: a reader of the reasoning agrees with it. There is no list of things to look for here, and
none may be added: what could be wrong depends on the data, and finding it is the reviewer's work.

Nothing a reviewer says changes a claim, an answer or a word of the page. The analyst reads it, runs what would settle it
or says why it does not matter, and answers. What was asked for and not run stays visible as open. What a reviewer says of
the data is its claim: the analyst is told to verify in the record what the record does not show before repeating it.
"""

from __future__ import annotations

import json
import re

from . import roles

MOST_POINTS = 3
MAX_TOKENS = 2_500
#: The longest a point's parts may be, in characters, and the page's line of what is being checked.
SAYS, WOULD, SHOWN = 400, 300, 160


def schema(tools=()) -> dict:
    text = {"type": "string"}
    name = {"type": "string", "enum": sorted(tools)} if tools else text
    check = {"type": "object", "additionalProperties": False, "required": ["tool", "how"],
             "properties": {"tool": name, "how": text}}
    point = {"type": "object", "additionalProperties": False,
             "required": ["about", "problem", "would_change", "steps", "check"], "properties": {
                 "about": text, "problem": text, "would_change": text,
                 "steps": {"type": "array", "items": {"type": "integer"}},
                 "check": {"anyOf": [check, {"type": "null"}]}}}
    return {"type": "object", "additionalProperties": False, "required": ["points", "left_out"], "properties": {
        "points": {"type": "array", "maxItems": MOST_POINTS, "items": point},
        "left_out": {"type": "array", "maxItems": MOST_POINTS, "items": {
            "type": "object", "additionalProperties": False, "required": ["says", "steps"],
            "properties": {"says": text, "steps": {"type": "array", "items": {"type": "integer"}}}}}}}


def packet(material: dict, tools=()) -> dict:
    """`material`: `{asked, draft, record, results, audit}`. `tools`: the analyses that can run on this data now."""
    said = json.dumps(material, ensure_ascii=False, separators=(",", ":"), default=str)
    return {"task": roles.TASKS["reviewer"], "system": roles.instructions("reviewer"),
            "user": said + "\n\nReply with one JSON object matching the schema, and nothing else.",
            "schema": schema(tools), "max_tokens": MAX_TOKENS}


#: Where a sentence ends, and the full stops that end none.
_ENDS = re.compile(r"[.!?](?=\s+[^a-z\s])")
_SHORTENED = re.compile(r"(?:\b(?:e\.g|i\.e|vs|etc|cf|approx|Fig|al)|\b[A-Z])\.$")


def _said(value, most) -> str:
    """`value` on one line, at most `most` characters: what does not fit ends at its last whole sentence, or word."""
    said = " ".join(str(value or "").split())
    if len(said) <= most:
        return said
    ends = [m.end() for m in _ENDS.finditer(said[:most + 2]) if not _SHORTENED.search(said[:m.end()])]
    if ends and ends[-1] >= 20:
        return said[:ends[-1]]
    return said[:most + 1].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"


def accept(answer, *, steps, tools=()) -> dict:
    """`{points, left_out}` as they may be passed on. A point about nothing, with no consequence, or resting on a step that
    is not there is dropped; a check this data cannot run is dropped from its point, which stays."""
    known, can = {int(s) for s in steps}, set(tools or ())

    def there(given):
        return [int(s) for s in given or () if isinstance(s, (int, float)) and int(s) in known]

    points, left = [], []
    for one in (answer or {}).get("points") or ():
        one = one if isinstance(one, dict) else {}
        problem, would, rests = _said(one.get("problem"), SAYS), _said(one.get("would_change"), WOULD), there(one.get("steps"))
        if not problem or not would or one.get("steps") and not rests:
            continue
        check = one.get("check") if isinstance(one.get("check"), dict) else None
        if check and (check.get("tool") not in can or not _said(check.get("how"), WOULD)):
            check = None
        points.append({"about": _said(one.get("about"), WOULD), "problem": problem, "would_change": would, "steps": rests,
                       "check": {"tool": check["tool"], "how": _said(check["how"], WOULD)} if check else None})
    for one in (answer or {}).get("left_out") or ():
        says = _said((one or {}).get("says"), WOULD) if isinstance(one, dict) else ""
        if says and there(one.get("steps")):
            left.append({"says": says, "steps": there(one.get("steps"))})
    return {"points": points[:MOST_POINTS], "left_out": left[:MOST_POINTS]}


def _cites(steps) -> str:
    return f" [step {', '.join(map(str, steps))}]" if steps else ""


def note(found: dict, *, can_run=True) -> str | None:
    """What the analyst is told, or None when the reviewer had nothing to say. A check that is named is run; points
    that name none ask for no analysis."""
    points, left = found.get("points") or [], found.get("left_out") or []
    if not points and not left:
        return None
    lines = ["[Before this is final, a second scientist read your draft beside the same record. Nobody else has seen the "
             "draft. These are the reader's claims, and they can be wrong: judge each on the evidence, and verify in the "
             "record any fact in them that it does not show before you repeat it."]
    for n, p in enumerate(points, 1):
        lines.append(f"{n}. " + (f"On \"{p['about']}\": " if p["about"] else "") + p["problem"] + _cites(p["steps"])
                     + f" If so: {p['would_change']}"
                     + (f" To settle it: {p['check']['tool']}, {p['check']['how']}" if p["check"] else ""))
    if left:
        lines.append("In the record and not in the draft: " + " ".join(f"{x['says']}{_cites(x['steps'])}" for x in left))
    lines.append(("No more analyses can run in this turn: say what stays open. " if not can_run
                  else "Where a check is named, run it, or another that settles the point better, before you answer. "
                  if any(p["check"] for p in points) else "No new analysis is asked for. ")
                 + "Then give the whole answer. Change what you now think is wrong, and how sure you are where that has changed. "
                 "Keep every number that is right and everything you saw in the data that matters. Where a point does not hold, "
                 "keep what you wrote. Do not speak of the draft or of this reading.]")
    return "\n".join(lines)


def checking(found: dict) -> str:
    """What is being looked into, for the page's line under the answer: the reader's own words, whole sentences, with no
    full stop. The first point that names a check, else the first point, else what the draft left out."""
    points, left = (found or {}).get("points") or [], (found or {}).get("left_out") or []
    first = next((p for p in points if p.get("check")), points[0] if points else None)
    said = first["problem"] if first else left[0]["says"] if left else ""
    return _said(said, SHOWN).rstrip(".!? ")


def after(points, ran) -> list:
    """Each point with what became of it. `ran`: the tools of the analyses made since the reading."""
    ran = set(ran or ())
    return [{**p, "state": "checked" if p.get("check") and p["check"]["tool"] in ran else "open"} for p in points or ()]


__all__ = ["MOST_POINTS", "SHOWN", "accept", "after", "checking", "note", "packet", "schema"]
