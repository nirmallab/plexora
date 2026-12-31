"""What the critic may answer, how code checks it, and what an objection does to the claim.

    schema(tools)              the reply's JSON schema
    packet(brief, tools)       the call: task, system text, material, schema
    accept(answer, ...)        (objections, refused): the ones code lets through, and why the others are not
    problems(answer, ...)      what to send back for the one repair: only when nothing came through
    record(store, claim, ...)  keep each as a node of the record
    settle(store)              after a result is kept: which objections it answers
    limits(reader, claim)      what a claim may not be taken to mean, and why

An objection is an `assumption` node of kind `objection`, `confounded_by` from the claim. What it does depends on what
can be done about it:

    a listed tool can rule it out, technical    it holds the claim itself at weak (`assumption_open`)
    a listed tool can rule it out, biological   it holds the readings that rest on the claim, not the claim
    nothing here can                            it holds nothing; it limits what the claim may be taken to mean

So a rival nobody can test never keeps an association at weak forever, and a testable one is never waved through.

`settle` is code reading runs. The tool the objection named has run with those settings when a valid result says so:

    the result supports the claim               `ruled_out`: the claim held up; the objection lets go
    the result does not show it, or opposes it  the objection stands, with that run named
    the result is about something else          `run` (a batch check, say): it lets go, and the run is named so the
                                                analyst reads it. Code does not say what it means for the claim.

When that result goes stale, the objection is open again. A person can settle one either way
(`actions.addressAssumption`), and that is left alone here.
"""

from __future__ import annotations

import json

from .. import roles
from ..record import propagate
from ..record._text import STOP, canonical, digest, overlap, tokens, words
from ..record.actions import ActionError, _edge
from ..record.store import actorOf

LENSES = ("technical", "biological")
MAX_OBJECTIONS = 3
MAX_SAYS, MAX_PREDICTS = 300, 400
MAX_TOOLS, MAX_TOKENS = 40, 3000
#: Two sentences with this share of their content words in common say the same.
ALIKE = 0.8
KIND = "objection"
#: The states `settle` moves an objection between. Any other is a person's.
OPEN, RULED_OUT, RAN, UNTESTABLE = "open", "ruled_out", "run", "untestable"
MOVES = (OPEN, RULED_OUT, RAN)
_NEGATIONS = frozenset({"not", "no", "never", "without", "false", "wrong", "untrue"})
#: Stop words that carry a comparison's meaning.
_COMPARES = frozenset({"more", "less", "same", "other"})


# -- the tools it may name ------------------------------------------------------------------------------------


def _tools(tools) -> dict:
    """`{name: {name, function, does, settings}}` from names, or from the host's own records of its tools. `function`
    is the name its results are recorded under, when that is another."""
    out = {}
    for tool in tools or ():
        tool = tool if isinstance(tool, dict) else {"name": tool}
        name = str(tool.get("name") or "").strip()
        if name:
            settings = tool.get("settings")
            out[name] = {"name": name, "function": str(tool.get("function") or name),
                         "does": " ".join(str(tool.get("does") or "").split())[:140],
                         "settings": [str(s) for s in settings] if settings is not None else None}
    return out


def schema(tools=()) -> dict:
    """The reply: at most three objections. `tools`: when given, the only names `rule_out` may hold."""
    text = {"type": "string"}
    name = {"type": "string", "enum": sorted(_tools(tools))} if tools else text
    rule = {"type": "object", "additionalProperties": False, "required": ["tool", "settings"],
            "properties": {"tool": name, "settings": {"type": "object", "additionalProperties": text}}}
    return {"type": "object", "additionalProperties": False, "required": ["objections"], "properties": {
        "objections": {"type": "array", "maxItems": MAX_OBJECTIONS, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["lens", "says", "predicts", "rule_out", "untestable_here"], "properties": {
                "lens": {"type": "string", "enum": list(LENSES)}, "says": text, "predicts": text,
                "rule_out": {"anyOf": [rule, {"type": "null"}]}, "untestable_here": {"type": "boolean"}}}}}}


def packet(brief: dict, tools) -> dict:
    """The critic's call. `tools`: the ones that can run on this data now, `{name, does, settings, function}`."""
    known = list(_tools(tools).values())[:MAX_TOOLS]
    offered = [{k: v for k, v in (("name", t["name"]), ("does", t["does"]), ("settings", t["settings"])) if v}
               for t in known]
    material = {"brief": brief, "tools": offered}
    return {"task": roles.TASKS["critic"], "system": roles.instructions("critic"), "input": material,
            "user": json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
            + "\n\nReply with one JSON object matching the schema, and nothing else.",
            "schema": schema(known), "max_tokens": MAX_TOKENS}


# -- checking the answer --------------------------------------------------------------------------------------


def _content(text) -> list:
    return [w for w in words(text) if w not in STOP or w in _COMPARES]


def _restates(says: str, claim: str) -> bool:
    """Whether an objection only says the claim again, or only denies it."""
    mine, theirs = set(_content(says)) - _NEGATIONS, set(_content(claim))
    return bool(theirs) and (not mine - theirs or overlap(mine, theirs) >= ALIKE)


def _value(value) -> str:
    """A setting's value as one word however it is written: `30`, `30.0` and `"30"` are the same."""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, dict):
        return canonical(value).lower()
    if isinstance(value, (list, tuple, set, frozenset)):
        return ",".join(sorted(_value(v) for v in value))
    text = " ".join(str("" if value is None else value).split()).strip("[]").lower()
    if "," in text:
        return ",".join(sorted(_value(part.strip(" '\"")) for part in text.split(",") if part.strip()))
    try:
        return f"{float(text):g}"
    except ValueError:
        return text


def _name(name) -> str:
    return str(name).replace("_", "").lower()


def _within(settings: dict, arguments: dict) -> bool:
    """Whether a run was made with every one of `settings`."""
    held = {_name(k): _value(v) for k, v in (arguments or {}).items()}
    return all(held.get(_name(k)) == _value(v) for k, v in (settings or {}).items())


def _behind(rule: dict, rows) -> bool:
    """Whether the run an objection asks for is one the claim already rests on."""
    return any(row.get("tool") in (rule["tool"], rule["function"]) and _within(rule["settings"], row.get("settings"))
               for row in rows)


def _ruleOut(given, known: dict, rows) -> tuple[dict | None, str | None]:
    """`(rule_out, why it cannot stand)`."""
    if not given:
        return None, None
    name = str(given.get("tool") or "").strip() if isinstance(given, dict) else str(given).strip()
    tool = known.get(name)
    if tool is None:
        return None, f"{name!r} is not a tool on the list; name one that is, or none"
    settings = given.get("settings") if isinstance(given, dict) else None
    settings = {str(k): v for k, v in settings.items() if v not in (None, "")} if isinstance(settings, dict) else {}
    if tool["settings"] is not None:
        strange = sorted(set(map(_name, settings)) - set(map(_name, tool["settings"])))
        if strange:
            return None, f"{name} has no setting called {', '.join(strange)}"
    rule = {"tool": name, "function": tool["function"], "settings": settings}
    if _behind(rule, rows):
        return None, f"that run of {name} is already behind the claim; name settings that make it a new test"
    return rule, None


def accept(answer, *, tools, claim) -> tuple[list, list]:
    """`(objections, refused)`: `claim` is the claim's text, or the brief the critic was given (which also says what
    was already objected and what already ran). `refused` is `[{index, message}]`."""
    known = _tools(tools)
    seen = claim if isinstance(claim, dict) else {"claim": {"text": str(claim or "")}}
    text = seen.get("claim")
    text = str(text.get("text") or "") if isinstance(text, dict) else str(text or "")
    rows = seen.get("evidence") or ()
    said = [tokens(o.get("says")) for o in seen.get("objections") or ()]
    given = answer.get("objections") if isinstance(answer, dict) else None
    if not isinstance(given, list):
        return [], [{"index": None, "message": "the reply is one object with a list called `objections`"}]
    kept, refused = [], []

    def refuse(index, why):
        refused.append({"index": index, "message": why if index is None else f"objection {index + 1}: {why}"})

    for index, item in enumerate(given):
        item = item if isinstance(item, dict) else {}
        says, predicts = (" ".join(str(item.get(k) or "").split()) for k in ("says", "predicts"))
        if item.get("lens") not in LENSES:
            refuse(index, f"`lens` is one of {list(LENSES)}")
        elif not says:
            refuse(index, "it says nothing")
        elif not predicts:
            refuse(index, "it predicts nothing the claim does not, so nothing could rule it out")
        elif len(says) > MAX_SAYS or len(predicts) > MAX_PREDICTS:
            refuse(index, "it is too long: one plain sentence each")
        elif _restates(says, text):
            refuse(index, "it says the claim again; say what else could give the same result")
        elif _content(predicts) == _content(text):
            refuse(index, "it predicts what the claim predicts")
        elif any(overlap(tokens(says), other) >= ALIKE for other in said):
            refuse(index, "it was already said")
        else:
            untestable = bool(item.get("untestable_here"))
            rule, why = (None, None) if untestable else _ruleOut(item.get("rule_out"), known, rows)
            if why:
                refuse(index, why)
                continue
            said.append(tokens(says))
            # What no listed tool can rule out cannot be tested here, whatever the critic called it.
            kept.append((index, {"lens": item["lens"], "says": says, "predicts": predicts, "rule_out": rule,
                                 "untestable_here": rule is None}))
    technical = [k for k in kept if k[1]["lens"] == "technical"]
    if len(technical) > 1:
        # One technical doubt at a time, the first that can be tested.
        first = next((k for k in technical if k[1]["rule_out"]), technical[0])
        for other in technical:
            if other is not first:
                kept.remove(other)
                refuse(other[0], "one technical objection at a time")
    for index, _item in kept[MAX_OBJECTIONS:]:
        refuse(index, f"at most {MAX_OBJECTIONS} objections")
    kept = [item for _index, item in kept[:MAX_OBJECTIONS]]
    if kept and not technical:
        refuse(None, "no objection asks whether the pattern is real")
    return kept, refused


def problems(answer, *, tools, claim) -> list:
    """What to send back once. Nothing when an objection came through, or when the critic found none to make: a second
    call only to fill a list is paid for and invites an invented one."""
    kept, refused = accept(answer, tools=tools, claim=claim)
    return [] if kept else refused


# -- keeping them ---------------------------------------------------------------------------------------------


def _isReading(claim: dict) -> bool:
    return bool((claim.get("props") or {}).get("interpretation") or claim.get("relation") in ("mechanism", "causal"))


def _readings(reader, claim_id: str) -> list:
    """The interpretations that rest on a claim."""
    found = {e["dst"] for e in reader.edgesFrom(claim_id, "premise_of")} | set(reader.conclusionsOf(claim_id))
    claims = [reader.claim(i) for i in sorted(found)]
    return [c["id"] for c in claims if c and not c.get("retired_rev") and _isReading(c)]


def _hold(tx, claim_id: str, node_id: str) -> None:
    """`claim_id` stays at most weak while the objection is open."""
    rule = f"ru_{digest([claim_id, node_id], 5)}"
    if not any(r["id"] == rule for r in tx.rulesFor(claim_id)):
        tx.emit("rule.added", {"id": rule, "conclusion": claim_id, "kind": "depends_on_assumption", "operator": "all",
                               "review": "critic", "premises": [{"premise": node_id, "role": "assumption"}]})


def _groups(reader, claim: dict) -> list:
    found = reader.assessment(claim["id"], claim["scope_fp"]) or {}
    return list((found.get("detail") or {}).get("groups") or ())


def record(store, claim_id: str, objections: list, *, by) -> dict:
    """Keep what `accept` let through, and that the critic ran, as one revision: `{objections: [{id, says, state,
    holds}], revision}`. Call it with an empty list too: the claim is then not argued against again on the same
    patients (`gates.heard`). `by`: the model that answered."""
    claim = store.claim(claim_id)
    if claim is None:
        raise ActionError("not_found", f"no claim {claim_id!r}")
    claim_id, actor = claim["id"], actorOf(by)
    objections = [dict(o) for o in list(objections or ())[:MAX_OBJECTIONS]]

    def work(tx):
        mine = tx.claim(claim_id)
        readings = [] if _isReading(mine) else _readings(tx, claim_id)
        # The runs the claim already rests on cannot also be what rules an objection to it out.
        before = sorted({(tx.evidence(l["evidence_id"]) or {}).get("execution_ref") or ""
                         for l in tx.links(claim=claim_id)} - {""})
        made, seeds = [], [claim_id]
        for item in objections:
            node_id = f"a_{digest([claim_id, tx.lens, _content(item['says'])], 5)}"
            if tx.nodeRow(node_id) is not None:
                continue
            rule = item.get("rule_out") if not item.get("untestable_here") else None
            if rule is None:
                held = []
            elif item["lens"] == "technical" or _isReading(mine):
                held = [claim_id]
            else:
                held = readings
            tx.emit("assumption.created", {
                "id": node_id, "type": "assumption", "title": item["says"][:200], "text": item["says"], "kind": KIND,
                "state": OPEN if rule else UNTESTABLE, "by": actor,
                "props": {"claim": claim_id, "lens": item["lens"], "predicts": item["predicts"], "rule_out": rule,
                          "limits": "association" if claim_id in held and not _isReading(mine) else "interpretation",
                          "before": before}})
            for target in [claim_id, *readings]:
                _edge(tx, target, node_id, "confounded_by")
            for target in held:
                _hold(tx, target, node_id)
            seeds += held
            made.append(node_id)
        answered(tx)        # a tool it asks for may have run before it asked
        tx.emit("node.updated", {"id": claim_id, "fields": {"props": {"critic": {
            "groups": sorted(set(_groups(tx, mine)) | set(((mine.get("props") or {}).get("critic") or {}).get(
                "groups") or ())), "objections": len(made), "revision": tx.number}}}})
        because = {"kind": "critic", "claim_id": claim_id}
        diff = propagate.reassess(tx, seeds, because=because)
        diff.setdefault("nodes", []).extend([claim_id, *made])
        propagate.finish(tx, diff, because, raiseConsults=False)
        return made

    key = f"critic:{claim_id}:{digest([objections, _groups(store, claim)], 8)}"
    made, revision = store.transact(key, work, actor=actor)
    return {"objections": [view(store.node(i)) for i in made or ()], "revision": revision or store.revision()}


def view(node: dict) -> dict:
    props = node.get("props") or {}
    return {"id": node["id"], "says": node["text"], "lens": props.get("lens"), "predicts": props.get("predicts"),
            "rule_out": props.get("rule_out"), "state": node.get("state"), "limits": props.get("limits"),
            "answer": props.get("answer")}


def of(reader, claim_id: str) -> list:
    """The critic's objections to a claim, oldest first."""
    nodes = [reader.node(e["dst"]) for e in reader.edgesFrom(claim_id, "confounded_by")]
    return [view(n) for n in nodes if n and n.get("kind") == KIND and not n.get("retired_rev")]


def limits(reader, claim_id: str) -> list:
    """What `claim_id` may not be taken to mean, one sentence each. A reading also has the limits of what it rests
    on, those recorded before the reading was written included."""
    under = {e["src"] for e in reader.edgesTo(claim_id, "premise_of")}
    under |= {p["premise"] for r in reader.rulesFor(claim_id) for p in r["premises"]}
    out = []
    for held in [claim_id, *sorted(u for u in under if reader.claim(u) is not None)]:
        out += [o["says"] for o in of(reader, held)
                if o["limits"] == "interpretation" and o["state"] in (OPEN, UNTESTABLE)]
    return list(dict.fromkeys(out))


# -- what the runs say about them -----------------------------------------------------------------------------


def _answer(reader, node: dict) -> tuple[str, dict | None]:
    """`(state, {ref, says})`: where an objection stands by the runs there are."""
    props = node["props"]
    rule, before = props["rule_out"], set(props.get("before") or ())
    claim = reader.claim(props.get("claim") or "")
    if claim is None:
        return OPEN, None
    linked, behind, home = {}, set(), {(claim.get("scope") or {}).get("dataset")} - {None}
    for link in reader.links(claim=claim["id"]):
        linked[link["evidence_id"]] = link["role"]
        evidence = reader.evidence(link["evidence_id"]) or {}
        home.add(evidence.get("dataset"))
        if evidence.get("execution_ref") in before:
            behind.add(evidence.get("function"))
    supported = ran = None
    for evidence in reader.evidenceList(validity="valid"):
        ref = evidence["execution_ref"]
        if ref in before or evidence["function"] not in (rule["function"], rule["tool"]) \
                or (home and evidence.get("dataset") not in home) \
                or not _within(rule["settings"], (evidence.get("record") or {}).get("arguments")):
            continue
        role = linked.get(evidence["id"])
        if role in ("tests", "challenges"):
            return OPEN, {"ref": ref, "says": "the claim did not hold in it"}
        if role == "supports":
            supported = ref
        elif evidence["function"] not in behind:
            # The claim's own analysis on something else answers nothing; another tool's run is what was asked for.
            ran = ref
    if supported:
        return RULED_OUT, {"ref": supported, "says": "the claim held in it"}
    if ran:
        return RAN, {"ref": ran, "says": "it was run; read what it shows"}
    return OPEN, None


def answered(tx) -> list:
    """Inside a transaction: move every objection to where the runs put it. The claims to reassess."""
    seeds = []
    for node in tx.nodes("assumption"):
        props = node.get("props") or {}
        if node.get("kind") != KIND or not props.get("rule_out") or node.get("state") not in MOVES:
            continue
        state, answer = _answer(tx, node)
        if state == node["state"] and answer == props.get("answer"):
            continue
        tx.emit("node.updated", {"id": node["id"], "fields": {"state": state, "props": {"answer": answer}}})
        seeds += tx.conclusionsOf(node["id"])
        if props.get("claim"):
            seeds.append(props["claim"])
    return list(dict.fromkeys(seeds))


def settle(store) -> dict:
    """Call after results are kept or go stale: `{claims: the ones whose status or reasons moved, revision}`. Nothing
    is written when no objection moved."""
    def work(tx):
        seeds = answered(tx)
        if not seeds:
            return []
        because = {"kind": "critic", "settled": True}
        diff = propagate.reassess(tx, seeds, because=because)
        propagate.finish(tx, diff, because, raiseConsults=False)
        return [{"id": c["id"], "before": c["before"], "after": c["after"]} for c in diff["claims"]]

    moved, revision = store.transact(f"critic.settle:{store.revision()}", work, actor=actorOf("system"))
    return {"claims": moved or [], "revision": revision}
