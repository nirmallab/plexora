"""What the page and the tools read: the ledger, a node, a neighbourhood, what changed.

Every view is computed from the projections at the store's current revision
and is small: a ledger row per question, a node card with its evidence rows
(never a table), a subgraph capped at `SUBGRAPH_MAX` nodes with large
families collapsed into groups, a diff between two revisions. None is kept;
none is a second source of truth.
"""

from __future__ import annotations

from . import assess as _assess
from . import graph, identity, propagate
from ._text import words

SUBGRAPH_MAX = 300
GROUP_AT = 4
COLUMNS = {"question": 0, "claim": 1, "prediction": 1, "assumption": 1, "evidence": 2, "contribution": 2,
           "unknown": 3, "decision": 3, "proposal": 3}


def _status(reader, claim: dict) -> str:
    found = reader.assessment(claim["id"], claim["scope_fp"])
    return found["status"] if found else "untested"


def _word(reader, claim_id: str) -> str:
    """The word every reader shows for the claim (`belief.shown.word`)."""
    from ..belief import shown

    return shown.word(reader, claim_id)


def summary(reader) -> dict:
    questions = reader.nodes("question")
    statuses: dict = {}
    for claim in reader.claims():
        status = _status(reader, claim)
        statuses[status] = statuses.get(status, 0) + 1
    states = {q["id"]: ((reader.summary(q["id"]) or {}).get("state") or "open") for q in questions}
    open_ = [q for q in questions if states[q["id"]] == "open"]
    active = (open_ or questions or [None])[-1]
    return {"revision": reader.revision(), "questions": len(questions), "open": len(open_), "statuses": statuses,
            "active": active["id"] if active else None, "line": line(reader, questions, states, statuses)}


def line(reader, questions=None, states=None, statuses=None) -> str:
    questions = reader.nodes("question") if questions is None else questions
    if not questions:
        return ""
    states = states or {q["id"]: ((reader.summary(q["id"]) or {}).get("state") or "open") for q in questions}
    statuses = statuses if statuses is not None else summary(reader)["statuses"]
    open_ = sum(1 for s in states.values() if s == "open")
    claims = sum(statuses.values())
    shown = ", ".join(f"{n} {s}" for s, n in sorted(statuses.items(), key=lambda kv: -kv[1])[:3])
    nxt = ""
    for question in reversed(questions):
        found = reader.proposals(question["id"], state="open")
        if found:
            nxt = f"; next: {(found[0].get('proposal') or {}).get('function')}"
            break
    return f"{len(questions)} question{'s' * (len(questions) != 1)} ({open_} open), {claims} claim" \
           f"{'s' * (claims != 1)}" + (f" ({shown})" if shown else "") + nxt


def ledgerRow(reader, question_id: str) -> dict:
    node = reader.node(question_id)
    kept = reader.summary(question_id)
    made = kept["summary"] if kept else propagate.questionSummary(reader, question_id)["summary"]
    proposals = reader.proposals(question_id, state="open")
    nxt = (proposals[0].get("proposal") if proposals else None)
    props = node.get("props") or {}
    review = props.get("review")
    required = bool(props.get("review_required")) or (made["state"] == "resolved_with_sufficient_evidence" and
                                                      _reviewRequired(reader, question_id))
    moved = max([int((kept or {}).get("revision") or 0)] + [int(link["created_rev"]) for claim in reader.claimsOf(
        question_id) for link in reader.links(claim=claim)])
    stale = bool(review) and int(review.get("revision") or 0) < moved
    cohort = None
    claims = made.get("claims") or []
    for claim in claims:
        held = reader.claim(claim["id"]) or {}
        cohort = cohort or (held.get("scope") or {}).get("modality")
    stop = None
    if made["state"] != "open":
        stop = {"state": made["state"], "reason": made.get("reason") or ""}
    return {"id": question_id, "text": node["text"], "by": node.get("by"), "state": made["state"],
            "state_words": made.get("state_words") or propagate.STATE_WORDS.get(made["state"], made["state"]),
            "conclusion": made.get("conclusion") or "", "missing": made.get("missing") or [],
            "claims": [{"id": c["id"], "title": c["title"], "status": c["status"], "word": _word(reader, c["id"]),
                        "kind": c.get("kind")}
                       for c in claims],
            "next": nxt, "stop": stop, "revision": (kept or {}).get("revision"), "modality": cohort,
            "notes": list(props.get("planner_notes") or []),
            "contextual": made.get("contextual") or 0,
            "review": {"required": required, "reviewed_at": (review or {}).get("reviewed_at"),
                       "reviewed_by": (review or {}).get("reviewed_by"), "stale": stale} if (required or review)
            else None}


def _reviewRequired(reader, question_id: str) -> bool:
    from . import consult

    return consult.reviewRequired(reader, question_id)


def ledger(reader) -> dict:
    return {"revision": reader.revision(),
            "questions": [ledgerRow(reader, q["id"]) for q in reversed(reader.nodes("question"))]}


# -- nodes ---------------------------------------------------------------------------------------------------


def evidenceRow(reader, link: dict, evidence: dict | None = None) -> dict:
    evidence = evidence or reader.evidence(link["evidence_id"]) or {}
    readout = link.get("readout") or {}
    record = evidence.get("record") or {}
    artifacts = record.get("artifacts") or []
    return {"id": evidence.get("id"), "execution_ref": evidence.get("execution_ref"),
            "function": evidence.get("function"), "label": evidence.get("label"), "role": link["role"],
            "transfer": readout.get("transfer") or "native", "unit": evidence.get("unit"),
            "n_replicates": evidence.get("n_replicates"), "validity": evidence.get("validity"),
            "tier": evidence.get("tier"), "dataset": evidence.get("dataset"),
            "readout": {k: readout.get(k) for k in ("feature", "group", "effect", "q", "ci_low", "ci_high")
                        if readout.get(k) is not None} or None,
            "reasons": readout.get("reasons") or [],
            "figure": next((a["path"] for a in artifacts if a.get("kind") == "figure"), None),
            "artifact": next((a["path"] for a in artifacts if a.get("kind") == "table"), None)}


def nodeCard(reader, node_id: str) -> dict:
    node = reader.node(node_id)
    if node is None:
        evidence = reader.evidence(node_id) or reader.evidenceByRef(node_id)
        if evidence is None:
            raise KeyError(node_id)
        return evidenceCard(reader, evidence)
    card = {"id": node["id"], "type": node["node_type"], "title": node["title"], "text": node["text"],
            "kind": node.get("kind"), "state": node.get("state"), "by": node.get("by"),
            "created_at": node["created_at"], "version": node["version"], "pinned": bool(node["pinned"]),
            "frozen": bool(node["frozen"]), "props": _publicProps(node.get("props")), "revision": reader.revision()}
    if node["node_type"] == "claim":
        claim = reader.claim(node["id"])
        found = reader.assessment(claim["id"], claim["scope_fp"])
        card.update({"status": found["status"] if found else "untested", "word": _word(reader, claim["id"]),
                     "reasons": _assess.words((found or {}).get("reasons") or ["no_evidence"]),
                     "scope": claim.get("scope") or {}, "relation": claim.get("relation"),
                     "subject": claim.get("subject"), "object": claim.get("object"),
                     "direction": claim.get("direction"), "required_tier": claim.get("required_tier"),
                     "ceiling": (found or {}).get("ceiling"),
                     "evidence": [evidenceRow(reader, l) for l in reader.links(claim=claim["id"])],
                     "competing": [{"id": a, "title": (reader.node(a) or {}).get("title"),
                                    "status": _status(reader, reader.claim(a)) if reader.claim(a) else None}
                                   for a in reader.alternativesOf(claim["id"])],
                     "questions": [{"id": q, "text": (reader.node(q) or {}).get("text"),
                                    "state": ((reader.summary(q) or {}).get("state") or "open")}
                                   for q in reader.questionsOf(claim["id"])],
                     "scopes": [{"scope_fp": a["scope_fp"], "status": a["status"], "reasons": a["reasons"]}
                                for a in reader.assessments(claim["id"]) if a["scope_fp"] != claim["scope_fp"]],
                     "history": [{"revision": a["revision"], "status": a["status"], "reasons": a["reasons"][:4]}
                                 for a in reader.assessments(claim["id"], history=True)
                                 if a["scope_fp"] == claim["scope_fp"]][-12:],
                     "assumptions": [{"id": e["dst"], "title": (reader.node(e["dst"]) or {}).get("title"),
                                      "state": (reader.node(e["dst"]) or {}).get("state")}
                                     for e in reader.edgesFrom(claim["id"], "confounded_by")],
                     "premises": [{"rule": r["id"], "kind": r["kind"], "premises": [p["premise"] for p in
                                                                                    r["premises"]]}
                                  for r in reader.rulesFor(claim["id"])],
                     "predictions": [{"id": e["dst"], "text": (reader.node(e["dst"]) or {}).get("text")}
                                     for e in reader.edgesFrom(claim["id"], "predicts")]})
        next_ = []
        for question in reader.questionsOf(claim["id"]):
            next_ += [p.get("proposal") for p in reader.proposals(question, state="open")
                      if claim["id"] in ((p.get("proposal") or {}).get("targets") or [])]
        card["next"] = next_[:3]
    elif node["node_type"] == "question":
        card.update(ledgerRow(reader, node["id"]))
        card["type"] = "question"
        card["proposals"] = [p.get("proposal") for p in reader.proposals(node["id"], state="open")]
        card["identifiability"] = reader.identifiability(node["id"])
    else:
        card["about"] = [{"id": e["dst"], "title": (reader.node(e["dst"]) or {}).get("title")}
                         for e in reader.edgesFrom(node["id"])]
        card["from"] = [{"id": e["src"], "relation": e["relation"], "title": (reader.node(e["src"]) or {}).get(
            "title")} for e in reader.edgesTo(node["id"])]
    return card


def _publicProps(props) -> dict:
    return {k: v for k, v in (props or {}).items() if k not in ("planned_source", "groups_seen")}


def evidenceCard(reader, evidence: dict) -> dict:
    return {"id": evidence["id"], "type": "evidence", "title": f"{evidence['function']} ({evidence['execution_ref']})",
            "text": "", "execution_ref": evidence["execution_ref"], "function": evidence["function"],
            "label": evidence.get("label"), "tier": evidence["tier"], "unit": evidence.get("unit"),
            "n_replicates": evidence.get("n_replicates"), "cohort_ready": bool(evidence.get("cohort_ready")),
            "validity": evidence["validity"], "validity_detail": evidence.get("validity_detail"),
            "dataset": evidence.get("dataset"), "readouts": (evidence.get("readouts") or [])[:20],
            "claims": [{"id": l["claim_id"], "role": l["role"], "title": (reader.node(l["claim_id"]) or {}).get(
                "title")} for l in reader.links(evidence=evidence["id"])],
            "record": {k: (evidence.get("record") or {}).get(k) for k in ("arguments", "plan", "figure", "artifacts",
                                                                          "modality", "per_arm", "groups")},
            "revision": reader.revision()}


# -- neighbourhoods -------------------------------------------------------------------------------------------


def _gnode(reader, node: dict) -> dict:
    out = {"id": node["id"], "type": node["node_type"], "title": node["title"][:140], "kind": node.get("kind"),
           "state": node.get("state"), "by": node.get("by"), "pinned": bool(node["pinned"]),
           "frozen": bool(node["frozen"])}
    if node["node_type"] == "claim":
        claim = reader.claim(node["id"])
        out["status"] = _status(reader, claim)
        out["word"] = _word(reader, claim["id"])
        out["modality"] = (claim.get("scope") or {}).get("modality")
    elif node["node_type"] == "question":
        out["state"] = (reader.summary(node["id"]) or {}).get("state") or "open"
    return out


def _evidenceNode(evidence: dict) -> dict:
    return {"id": evidence["id"], "type": "evidence", "title": f"{evidence['function']} · {evidence['execution_ref']}",
            "status": evidence["validity"], "kind": evidence["tier"], "by": {"kind": "system", "name": "scimappro"},
            "modality": (evidence.get("record") or {}).get("modality"), "pinned": False, "frozen": False}


def _passes(node: dict, filters: dict) -> bool:
    if node["type"] == "question":
        return True
    status = filters.get("status")
    if status and node["type"] == "claim" and node.get("status") not in _list(status):
        return False
    modality = filters.get("modality")
    if modality and node.get("modality") and node["modality"] not in _list(modality):
        return False
    author = filters.get("author")
    if author and (node.get("by") or {}).get("kind") not in _list(author) and node["type"] != "evidence":
        return False
    if filters.get("unresolved") and node["type"] == "claim" and node.get("status") in ("supported",
                                                                                         "contradicted"):
        return False
    return True


def _list(value) -> list:
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    return [v for v in str(value).split(",") if v]


def subgraph(reader, *, focus=None, depth: int = 1, filters=None, limit: int = SUBGRAPH_MAX) -> dict:
    """The neighbourhood of `focus` (a node or a question), or the whole
    investigation's questions and claims when no focus is given."""
    filters = dict(filters or {})
    limit = max(1, min(int(limit or SUBGRAPH_MAX), SUBGRAPH_MAX))
    depth = max(1, min(int(depth or 1), 3))
    nodes: dict = {}
    edges: dict = {}
    if filters.get("question"):
        focus = focus or _list(filters["question"])[0]
    if focus:
        frontier = [focus]
        seen = {focus}
        for _ in range(depth + (1 if (reader.node(focus) or {}).get("node_type") == "question" else 0)):
            nxt = []
            for node_id in frontier:
                for edge in reader.edgesFrom(node_id) + reader.edgesTo(node_id):
                    other = edge["dst"] if edge["src"] == node_id else edge["src"]
                    edges[edge["id"]] = edge
                    if other not in seen:
                        seen.add(other)
                        nxt.append(other)
            frontier = nxt
        ids = seen
    else:
        ids = {n["id"] for n in reader.nodes("question")} | {c["id"] for c in reader.claims()}
        for node_id in list(ids):
            for edge in reader.edgesFrom(node_id):
                if edge["dst"] in ids or edge["relation"] in ("confounded_by", "predicts", "motivates"):
                    edges[edge["id"]] = edge
                    ids.add(edge["dst"])
    for node_id in sorted(ids):
        node = reader.node(node_id)
        if node is not None and not node.get("retired_rev"):
            nodes[node_id] = _gnode(reader, node)
    claimIds = [n for n, v in nodes.items() if v["type"] == "claim"]
    for claim_id in claimIds:
        for link in reader.links(claim=claim_id):
            evidence = reader.evidence(link["evidence_id"])
            if evidence is None:
                continue
            nodes.setdefault(evidence["id"], _evidenceNode(evidence))
            transfer = (link.get("readout") or {}).get("transfer") or "native"
            edges[link["id"]] = {"id": link["id"], "src": evidence["id"], "dst": claim_id,
                                 "relation": link["role"] if link["role"] in ("supports", "challenges")
                                 else ("tests" if link["role"] == "tests" else "supports"),
                                 "contextual": transfer != "native" or link["role"].startswith("contextual"),
                                 "propagates": transfer == "native" and not link["role"].startswith("contextual")}
    for question in [n for n, v in nodes.items() if v["type"] == "question"]:
        for proposal in reader.proposals(question, state="open")[:3]:
            item = proposal.get("proposal") or {}
            pid = proposal["id"]
            nodes[pid] = {"id": pid, "type": "proposal", "title": item.get("function") or "measure",
                          "status": "proposed", "kind": "proposal", "by": {"kind": "system", "name": "planner"},
                          "pinned": False, "frozen": False}
            edges[f"rec_{pid}"] = {"id": f"rec_{pid}", "src": question, "dst": pid, "relation": "recommends"}
    kept = {k: v for k, v in nodes.items() if _passes(v, filters)}
    if filters.get("search"):
        wanted = set(words(filters["search"]))
        kept = {k: v for k, v in kept.items() if v["type"] == "question" or wanted & set(words(v["title"]))}
    degree: dict = {}
    for edge in edges.values():
        degree[edge["src"]] = degree.get(edge["src"], 0) + 1
        degree[edge["dst"]] = degree.get(edge["dst"], 0) + 1
    for node in kept.values():
        node["degree"] = degree.get(node["id"], 0)
    groups = []
    byParent: dict = {}
    for edge in edges.values():
        child = kept.get(edge["src"])
        if child is not None and child["type"] == "evidence" and edge["dst"] in kept:
            byParent.setdefault(edge["dst"], []).append(child["id"])
    for parent, members in sorted(byParent.items()):
        if len(members) >= GROUP_AT:
            groups.append({"id": f"grp_{parent}", "parent": parent, "type": "evidence", "count": len(members),
                           "members": sorted(members)})
    truncated = len(kept) > limit
    if truncated:
        order = sorted(kept.values(), key=lambda n: (COLUMNS.get(n["type"], 3), -n["degree"], n["id"]))
        kept = {n["id"]: n for n in order[:limit]}
    shown = [_gedge(e) for e in edges.values() if e["src"] in kept and e["dst"] in kept]
    return {"revision": reader.revision(), "nodes": sorted(kept.values(), key=lambda n: (COLUMNS.get(n["type"], 3),
                                                                                         n["id"])),
            "edges": sorted(shown, key=lambda e: e["id"]), "truncated": truncated, "groups": groups}


def _gedge(edge: dict) -> dict:
    relation = edge["relation"]
    return {"id": edge["id"], "src": edge["src"], "dst": edge["dst"], "relation": relation,
            "propagates": edge.get("propagates", relation in graph.PROPAGATES),
            "contextual": edge.get("contextual", relation in graph.CONTEXTUAL)}


# -- what changed ----------------------------------------------------------------------------------------------


def diff(reader, *, since: int, until: int | None = None, node_id: str | None = None) -> dict:
    """What moved between two revisions: claims (per scope), questions, and why."""
    until = reader.revision() if until is None else int(until)
    since = max(0, int(since))
    claims, questions, because = [], [], {}
    for claim in reader.claims(retired=True):
        if node_id and claim["id"] != node_id and node_id not in reader.questionsOf(claim["id"]):
            continue
        rows = [a for a in reader.assessments(claim["id"], history=True) if since < a["revision"] <= until]
        for scope in sorted({a["scope_fp"] for a in rows}):
            before = reader.assessmentAt(claim["id"], scope, since)
            after = reader.assessmentAt(claim["id"], scope, until)
            if after is None:
                continue
            if before is not None and before["status"] == after["status"] and before["reasons"] == after["reasons"]:
                continue
            claims.append({"id": claim["id"], "title": claim["title"], "scope_fp": scope,
                           "headline": scope == claim["scope_fp"], "before": before["status"] if before else "untested",
                           "after": after["status"], "reasons": after["reasons"],
                           "reasons_words": _assess.words(after["reasons"][:6])})
    for question in reader.nodes("question"):
        if node_id and question["id"] != node_id and not any(c["id"] for c in claims):
            continue
        before = reader.summaryAt(question["id"], since)
        after = reader.summaryAt(question["id"], until)
        if after is None or (before is not None and before["state"] == after["state"]
                             and before["source_hash"] == after["source_hash"]):
            continue
        questions.append({"id": question["id"], "text": question["text"],
                          "before": before["state"] if before else "open", "after": after["state"]})
    revisions = reader.revisions(since, until)
    for row in reversed(revisions):
        published = [e for e in reader.events(row["revision"] - 1, types=("evidence.registered",))
                     if e["revision"] == row["revision"]]
        if published:
            payload = published[0]["payload"]
            because = {"kind": "execution", "execution_ref": payload["execution_ref"], "function": payload["function"]}
            break
    material = any(c["before"] != c["after"] for c in claims) or any(q["before"] != q["after"] for q in questions)
    return {"since": since, "until": until, "claims": claims, "questions": questions, "because": because,
            "material": material, "revisions": [{"revision": r["revision"], "types": r["types"][:8],
                                                 "actor": r["actor"], "at": r["at"]} for r in revisions[-20:]]}


def proposals(reader, question_id: str | None = None) -> dict:
    from . import planner

    rows = reader.proposals(question_id, state="open") if question_id else [
        p for q in reader.nodes("question") for p in reader.proposals(q["id"], state="open")]
    return {"revision": reader.revision(), "proposals": [planner.view({**(r.get("proposal") or {}), "id": r["id"],
                                                                      "state": r["state"]}) for r in rows]}


#: The statuses at which a shared claim agrees with one an incognito chat reached on its own.
_AGREEING = ("supported", "weak", "mixed")


def compare(mine, shared) -> dict:
    """How an incognito chat's lens (`mine`) stands against the shared graph
    (`shared`), item by item, for the person deciding what to promote:
    `converges` (the same claim, or the same proposition and direction, held
    by the shared graph), `diverges` (the opposite direction, or a shared claim
    since contradicted), `untested` (the chat's own claim has no evidence
    yet), `new` (nothing like it is shared). A question is `converges` when a
    shared question asks much the same, else `new`. Reads only."""
    from . import reconcile
    from ._text import overlap, tokens

    items = []
    for claim in mine.claims():
        own = mine.status(claim["id"])
        found = reconcile.candidates(shared, {**claim, "tokens": (claim.get("tokens") or "").split()})
        twin = next((c for c in found if c["kind"] == "identical"), None)
        rival = next((c for c in found if identity.sameProposition(claim, shared.claim(c["id"]) or {})
                      and {claim.get("direction"), (shared.claim(c["id"]) or {}).get("direction")} == {"up", "down"}),
                     None)
        alike = next((c for c in found if identity.sameProposition(claim, shared.claim(c["id"]) or {})
                      and (shared.claim(c["id"]) or {}).get("direction") == claim.get("direction")), None)
        match = twin or rival or alike
        if twin is not None:
            verdict = "diverges" if twin["status"] == "contradicted" else "converges"
        elif rival is not None:
            verdict = "diverges"
        elif alike is not None and alike["status"] in _AGREEING:
            verdict = "converges"
        elif alike is not None and alike["status"] == "contradicted":
            verdict = "diverges"
        elif own in ("untested", "insufficient"):
            verdict = "untested"
        else:
            verdict = "new"
        items.append({"id": claim["id"], "title": claim["title"], "status": own, "kind": claim.get("kind") or "claim",
                      "verdict": verdict, "shared_id": match["id"] if match else None,
                      "shared_title": match["title"] if match else None,
                      "shared_status": match["status"] if match else None})
    theirs = [(q, tokens(q["text"] or q["title"])) for q in shared.nodes("question")]
    for question in mine.nodes("question"):
        words = tokens(question["text"] or question["title"])
        best = max(theirs, key=lambda pair: overlap(words, pair[1]), default=None)
        close = best is not None and overlap(words, best[1]) >= 0.6
        items.append({"id": question["id"], "title": question["title"], "status": None, "kind": "question",
                      "verdict": "converges" if close else "new", "shared_id": best[0]["id"] if close else None,
                      "shared_title": best[0]["title"] if close else None, "shared_status": None})
    return {"items": items, "revision": shared.revision()}
