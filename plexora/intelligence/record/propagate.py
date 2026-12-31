"""How one result moves the investigation: register, link, reassess, summarise, stop.

Inside one transaction:

1. `registerEvidence` keeps the record once (a rerun of the same analysis is
   kept as a `duplicate` of the first and links nothing) and links it to the
   claims whose subject its readouts are about, in a scope that fits
   (`linkTo`);
2. `reassess` walks what depends on the changed claims (`graph.closure`),
   premises first, and records a new assessment only where the evidence set
   or the status moved -- per scope, so one cohort never overwrites
   another;
3. every question that asks about a changed claim is summarised once, with
   its stop state (`stopState`), and its open proposals go stale;
4. the change is told as one `inquiry.revision` with a diff of what moved and
   why (`finish`).

A claim a person froze is never relinked or reassessed. A narrower claim's
result reaches the general claim as a reason, never as a status.
"""

from __future__ import annotations

from . import assess as _assess
from . import evidence as _evidence
from . import graph, identity
from ._text import digest
from .store import named

STOP_STATES = ("open", "resolved_with_sufficient_evidence", "competing_explanations_remain",
               "not_identifiable_with_available_data", "further_analysis_not_worth_cost",
               "awaiting_human_judgment_or_data", "paused_by_user_or_budget")
STATE_WORDS = {
    "open": "Open",
    "resolved_with_sufficient_evidence": "Resolved with sufficient evidence",
    "competing_explanations_remain": "Competing explanations remain",
    "not_identifiable_with_available_data": "Not identifiable with the data available",
    "further_analysis_not_worth_cost": "Further analysis not worth its cost",
    "awaiting_human_judgment_or_data": "Waiting for a person's judgement or new data",
    "paused_by_user_or_budget": "Paused",
}
#: States a person sets (the planner's own stops live in the question's props).
PERSON_STOPS = ("paused_by_user_or_budget", "resolved_with_sufficient_evidence", "further_analysis_not_worth_cost",
                "not_identifiable_with_available_data")
AT_LEAST_WEAK = ("weak", "supported", "mixed")
#: A question's props that record the investigation's own bookkeeping, not its state.
BOOKKEEPING = frozenset({"planned_source", "groups_seen", "intake", "dataset", "from", "planner_notes"})


# -- registering and linking ------------------------------------------------------------------------------


def _linkScope(claim: dict, record: dict) -> str:
    scope = dict(claim.get("scope") or {})
    if scope.get("cohort") or scope.get("dataset"):
        return claim["scope_fp"]
    family = (record.get("record") or {}).get("cohort_family") or record.get("dataset") or ""
    return identity.scopeFingerprint({**scope, "cohort": family})


def _fits(claim: dict, record: dict) -> tuple[bool, str]:
    scope = claim.get("scope") or {}
    if claim.get("frozen"):
        return False, "frozen"
    # A result from another dataset is not refused here: `transfer` decides
    # whether it is the same patients (native) or context.
    comparator = scope.get("comparator")
    arguments = (record.get("record") or {}).get("arguments") or {}
    given = arguments.get("groupBy") or arguments.get("group_by")
    if comparator and given and identity._fold(comparator) != identity._fold(given):
        return False, "other_comparison"
    if (scope.get("contrast") or {}).get("higher") and not given and not (record.get("record") or {}).get("groups"):
        # "More in responders" is not shown by a result over every sample, however strong: nothing was compared.
        return False, "not_compared"
    return True, ""


def linkTo(tx, record: dict, claim: dict, *, aliases=(), force: bool = False) -> dict | None:
    """Link one evidence record to one claim when a readout is about it; the
    link, or None (with why in the record's notes)."""
    from . import transfer

    ok, why = _fits(claim, record)
    if not ok and not force:
        return None
    if record.get("execution_ref") and record["execution_ref"] in set(
            (claim.get("props") or {}).get("generated_from") or ()):
        # The observation that suggested a hypothesis cannot also test it (`generating_observation`).
        return None
    # The radius a hypothesis declared before its run, when it declared one: the readout it is judged at.
    declared = (((claim.get("props") or {}).get("test") or {}).get("scale") or {})
    scale = declared.get("radius") if isinstance(declared, dict) else None
    readout = _evidence.pick(record.get("readouts") or [], claim, aliases=aliases, scale=scale)
    if readout is None:
        return None
    role, reasons = _evidence.role(readout, claim)
    kind, role, extra = transfer.classify(tx, claim, record, role)
    if kind is None:
        return None
    reasons = list(reasons) + list(extra)
    if role == "tests":
        from . import bounds

        # The result's own revision when it is already kept: a link made again later must not let a bound that was
        # set after the result count as one set before it.
        role, more = bounds.boundedNull(claim, readout, record, record.get("created_rev") or tx.revision())
        reasons += more
    link = {"id": f"ln_{digest([record['id'], claim['id']], 5)}", "evidence_id": record["id"],
            "claim_id": claim["id"], "role": role, "scope_fp": _linkScope(claim, record),
            "feature": readout.get("feature"),
            "readout": {**{k: readout.get(k) for k in ("feature", "group", "effect", "q", "p", "ci_low", "ci_high",
                                                         "means", "effect_metric") if readout.get(k) is not None},
                        "transfer": kind, "reasons": reasons}}
    tx.emit("evidence.linked", link)
    return link


def registerEvidence(tx, record: dict, *, force=(), aliasesFor=None) -> dict:
    """Keep `record` (once) and link it to every claim a readout is about --
    and to `force` (the targets of the proposal that ran it) even outside the
    claim's comparison; `{evidence, links, duplicate_of}`."""
    existing = tx.evidenceByRef(record["execution_ref"])
    if existing is not None:
        return {"evidence": existing, "links": [], "duplicate_of": None, "existing": True}
    first = next((e for e in tx.evidenceByFingerprint(record["analysis_fp"]) if e["id"] != record["id"]), None)
    if first is not None and record.get("validity") == "valid":
        record = {**record, "validity": "duplicate",
                  "validity_detail": {**(record.get("validity_detail") or {}),
                                      "reasons": ["same_analysis"], "duplicate_of": first["execution_ref"]}}
        tx.emit("evidence.registered", record)
        tx.store.count("dedup_hits")
        tx.store.count("compute_saved_s", float((first.get("record") or {}).get("seconds") or 0.0))
        return {"evidence": record, "links": [], "duplicate_of": first["execution_ref"]}
    tx.emit("evidence.registered", record)
    made = []
    if record.get("validity") in ("valid", "quarantined"):
        forced = set(force or ())
        for claim in tx.claims():
            aliases = aliasesFor(claim) if aliasesFor else ()
            link = linkTo(tx, record, claim, aliases=aliases, force=claim["id"] in forced)
            if link is not None:
                made.append(link)
    return {"evidence": record, "links": made, "duplicate_of": None}


# -- assessing -------------------------------------------------------------------------------------------


def linksFor(reader, claim_id: str) -> list:
    out = []
    for link in reader.links(claim=claim_id):
        evidence = reader.evidence(link["evidence_id"])
        if evidence is None:
            continue
        readout = link.get("readout") or {}
        out.append({"role": link["role"], "scope_fp": link["scope_fp"], "readout": readout,
                    "transfer": readout.get("transfer") or "native", "reasons": readout.get("reasons") or [],
                    "evidence": evidence})
    from . import cohorts

    same = cohorts.together(reader, {o["evidence"].get("dataset") for o in out})
    for one in out:
        if one["evidence"].get("dataset") in same:
            one["evidence"] = {**one["evidence"], "independence_group": same[one["evidence"]["dataset"]]}
    # Results that share a patient are one group, however the lists differ: a cohort with one sample left out is
    # the same cohort, not a second one.
    shared = _evidence.overlapping([o["evidence"] for o in out])
    for one in out:
        group = shared.get(one["evidence"]["id"])
        if group is not None and group != one["evidence"]["independence_group"]:
            one["evidence"] = {**one["evidence"], "independence_group": group}
    return out


def _premises(reader, claim_id: str) -> tuple[dict, list]:
    statuses, assumptions = {}, []
    for rule in reader.rulesFor(claim_id):
        for premise in rule["premises"]:
            node = reader.node(premise["premise"])
            if node is None or node.get("retired_rev"):
                continue
            if node["node_type"] == "assumption":
                if (node.get("state") or "open") == "open":
                    assumptions.append(node["id"])
            elif rule["kind"] in ("requires", "premise"):
                statuses[node["id"]] = _headline(reader, node["id"])
    return statuses, assumptions


def _headline(reader, claim_id: str) -> str:
    claim = reader.claim(claim_id)
    if claim is None:
        return "untested"
    found = reader.assessment(claim["id"], claim["scope_fp"])
    return found["status"] if found else "untested"


def assessClaim(reader, claim: dict, *, inComponent=()) -> list:
    """`[(scope_fp, assessment)]`: the claim's own scope over all its
    evidence, then each other scope its evidence came from."""
    links = linksFor(reader, claim["id"])
    premises, assumptions = _premises(reader, claim["id"])
    for member in inComponent:
        if member in premises:
            premises[member] = "untested"
    specific = [(e["src"], _headline(reader, e["src"])) for e in reader.edgesTo(claim["id"], "specializes")]
    rivals = {other: _headline(reader, other) for other in reader.alternativesOf(claim["id"])}
    out = [(claim["scope_fp"], _assess.assess(claim, links, premises=premises, assumptions=assumptions,
                                              specific=specific, rivals=rivals))]
    scopes = sorted({l["scope_fp"] for l in links} - {claim["scope_fp"]})
    if len(scopes) > 1:
        for scope in scopes:
            mine = [l for l in links if l["scope_fp"] == scope]
            out.append((scope, _assess.assess(claim, mine, premises=premises, assumptions=assumptions,
                                              rivals=rivals)))
    return out


def reassess(tx, seeds, *, because: dict | None = None) -> dict:
    """Reassess `seeds` and what depends on them; returns the diff."""
    seeds = sorted({s for s in seeds if tx.claim(s) is not None})
    walked = graph.closure(tx, seeds)
    changed = []
    tx.store.count("reassess_runs")
    tx.store.maxCounter("closure_max", sum(len(c) for c in walked["order"]))
    for component in walked["order"]:
        rounds = graph.MAX_SCC_ITERATIONS if len(component) > 1 else 1
        for _ in range(rounds):
            moved = False
            for claim_id in component:
                claim = tx.claim(claim_id)
                if claim is None or claim.get("retired_rev") or claim.get("frozen"):
                    continue
                tx.store.count("reassess_claims")
                for scope_fp, result in assessClaim(tx, claim, inComponent=component if len(component) > 1 else ()):
                    before = tx.assessment(claim_id, scope_fp)
                    if before and before["evidence_set_hash"] == result["evidence_set_hash"] \
                            and before["status"] == result["status"] and before["reasons"] == result["reasons"]:
                        continue
                    tx.emit("assessment.computed", {"claim_id": claim_id, "scope_fp": scope_fp, **result})
                    moved = True
                    changed.append({"id": claim_id, "title": claim["title"], "scope_fp": scope_fp,
                                    "headline": scope_fp == claim["scope_fp"],
                                    # What a run computed, said by the system: never narrated by a model.
                                    "descriptive": bool((claim.get("props") or {}).get("descriptive")),
                                    "before": before["status"] if before else "untested",
                                    "after": result["status"], "reasons": result["reasons"]})
            if not moved:
                break
    if walked["truncated"]:
        tx.emit("rules.reassessed", {"why": "closure_truncated", "seeds": seeds})
    touched = sorted({c["id"] for c in changed} | set(seeds))
    questions = summariseFor(tx, touched, because=because)
    return {"claims": _collapse(changed), "questions": questions, "seeds": seeds,
            "truncated": walked["truncated"]}


def _collapse(changed: list) -> list:
    """One entry per claim and scope: the first `before`, the last `after`."""
    out: dict = {}
    for item in changed:
        key = (item["id"], item["scope_fp"])
        if key in out:
            out[key]["after"] = item["after"]
            out[key]["reasons"] = item["reasons"]
        else:
            out[key] = dict(item)
    return [v for v in out.values() if v["before"] != v["after"] or v["headline"]]


# -- questions ---------------------------------------------------------------------------------------------


def questionSummary(reader, question_id: str) -> dict:
    question = reader.node(question_id)
    claims = []
    for claim_id in reader.claimsOf(question_id):
        claim = reader.claim(claim_id)
        if claim is None or claim.get("retired_rev"):
            continue
        found = reader.assessment(claim_id, claim["scope_fp"])
        claims.append({"id": claim_id, "title": claim["title"], "kind": claim.get("kind") or "claim",
                       "descriptive": bool((claim.get("props") or {}).get("descriptive")),
                       "status": found["status"] if found else "untested",
                       "reasons": (found or {}).get("reasons") or ["no_evidence"],
                       "alternatives": reader.alternativesOf(claim_id)})
    state, reason, missing = stopState(reader, question_id, claims)
    contextual = sum(1 for c in claims if any(str(r).startswith("contextual_") for r in c["reasons"]))
    summary = {"state": state, "state_words": STATE_WORDS[state], "reason": reason, "missing": missing,
               "claims": claims, "conclusion": conclusion(claims, state), "contextual": contextual,
               "text": (question or {}).get("text")}
    props = {k: v for k, v in ((question or {}).get("props") or {}).items() if k not in BOOKKEEPING}
    source = digest({"claims": [(c["id"], c["status"], c["reasons"]) for c in claims], "state": state,
                     "missing": missing, "props": props, "q": (question or {}).get("state")}, 10)
    return {"state": state, "summary": summary, "source_hash": source}


def conclusion(claims: list, state: str) -> str:
    if not claims:
        return "No claim yet: the question has not been made testable."
    parts = []
    for status in ("supported", "contradicted", "mixed", "weak", "insufficient", "untested"):
        names = [c["title"] for c in claims if c["status"] == status]
        if names:
            parts.append(f"{status}: " + "; ".join(n[:80] for n in names[:3]) + (" …" if len(names) > 3 else ""))
    return ". ".join(parts)[:600]


def stopState(reader, question_id: str, claims: list | None = None) -> tuple[str, str, list]:
    """`(state, reason, missing)`: where a question stands."""
    question = reader.node(question_id) or {}
    props = question.get("props") or {}
    if question.get("state") in PERSON_STOPS:
        return question["state"], props.get("stop_reason") or "set by a person", list(props.get("missing") or ())
    if claims is None:
        claims = questionSummary(reader, question_id)["summary"]["claims"]
    waiting = [n for n in reader.nodes("decision")
               if (n.get("state") or "open") == "open" and any(e["dst"] == question_id for e in reader.edgesFrom(
                   n["id"], "about"))]
    if waiting:
        return "awaiting_human_judgment_or_data", waiting[0]["title"], []
    verdict = reader.identifiability(question_id)
    if verdict and verdict["verdict"] == "not_identifiable":
        return ("not_identifiable_with_available_data", "the panel cannot tell the explanations apart",
                list((verdict.get("detail") or {}).get("missing") or ()))
    planned = props.get("planner_stop")
    if planned in STOP_STATES:
        return planned, props.get("planner_reason") or "", list(props.get("missing") or ())
    # What a run computed describes the data; it answers no question, so it never settles one.
    claims = [c for c in claims if not c.get("descriptive")]
    if not claims:
        return "open", "no claim yet", []
    statuses = [c["status"] for c in claims]
    competing = [c for c in claims if c["alternatives"] and c["status"] in AT_LEAST_WEAK]
    if "mixed" in statuses:
        return "competing_explanations_remain", "independent results disagree", []
    if len(competing) >= 2:
        return "competing_explanations_remain", "two or more explanations hold up", []
    if all(s in ("supported", "contradicted") for s in statuses):
        return "resolved_with_sufficient_evidence", "every claim is settled by its evidence", []
    return "open", "", []


def summariseFor(tx, claim_ids, *, because=None) -> list:
    """Summarise every question asking about `claim_ids` (each once); the changed ones."""
    questions = []
    for claim_id in claim_ids:
        for question_id in tx.questionsOf(claim_id):
            if question_id not in questions:
                questions.append(question_id)
    return summariseQuestions(tx, questions, because=because)


def summariseQuestions(tx, question_ids, *, because=None) -> list:
    changed = []
    for question_id in question_ids:
        _reopenOnNewGroup(tx, question_id, because)
        made = questionSummary(tx, question_id)
        before = tx.summary(question_id)
        if before and before["source_hash"] == made["source_hash"]:
            continue
        tx.emit("question.summarised", {"question_id": question_id, **made})
        if tx.proposals(question_id, state="open"):
            tx.emit("proposals.stale", {"question_id": question_id})
        node = tx.node(question_id) or {}
        changed.append({"id": question_id, "text": node.get("text"),
                        "before": before["state"] if before else "open", "after": made["state"]})
    return changed


def _samePeople(tx, evidence: dict, seen: set) -> bool:
    """Whether `evidence` rests on patients a result of a group in `seen` already rested on. A leave-one-out rerun
    has a group of its own (one patient fewer) and is no new evidence (`evidence.overlapping`)."""
    if not seen or not (evidence.get("record") or {}).get("individuals"):
        return False
    earlier = [e for e in tx.evidenceList() if e["independence_group"] in seen and e["id"] != evidence["id"]]
    if not earlier:
        return False
    joined = _evidence.overlapping([*earlier, evidence])
    return any(joined.get(e["id"]) == joined.get(evidence["id"]) for e in earlier)


def _reopenOnNewGroup(tx, question_id: str, because) -> None:
    """A planner's stop ends when evidence from an independence group the
    question has not seen arrives."""
    node = tx.node(question_id) or {}
    props = node.get("props") or {}
    if not props.get("planner_stop") or not because or not because.get("evidence_id"):
        return
    evidence = tx.evidence(because["evidence_id"])
    if evidence is None or evidence["validity"] != "valid":
        return
    seen = set(props.get("groups_seen") or ())
    if evidence["independence_group"] in seen or _samePeople(tx, evidence, seen):
        return
    tx.emit("node.updated", {"id": question_id, "fields": {"drop_props": ["planner_stop", "planner_reason",
                                                                          "missing"]}})
    tx.emit("question.reopened", {"question_id": question_id, "why": "new_independent_evidence",
                                  "evidence": evidence["execution_ref"]})


# -- telling ------------------------------------------------------------------------------------------------


def finish(tx, diff: dict, because: dict | None = None, *, raiseConsults: bool = True) -> dict:
    """Publish the revision's diff (and raise what is worth asking a person)."""
    because = dict(because or {})
    claims = diff.get("claims") or []
    questions = diff.get("questions") or []
    material = any(c["before"] != c["after"] for c in claims) or any(q["before"] != q["after"] for q in questions) \
        or bool(because.get("execution_ref"))
    changedNodes = sorted({c["id"] for c in claims} | {q["id"] for q in questions} | set(diff.get("nodes") or ()))
    out = {"revision": tx.number, "changed_nodes": changedNodes, "changed_questions": [q["id"] for q in questions],
           "because": because, "material": material,
           "diff": {"since": tx.number - 1, "until": tx.number, "claims": claims, "questions": questions,
                    "because": because, "material": material, "notes": diff.get("notes") or []}}
    if named(tx.lens):
        out["lens"] = tx.lens                          # only the chat whose lens it is hears it
    if raiseConsults:
        from . import consult

        try:
            out["consults"] = consult.fromDiff(tx, out["diff"])
        except Exception:  # noqa: BLE001 -- asking a person is never why a revision fails
            out["consults"] = []
    tx.publish("inquiry.revision", out)
    return out
