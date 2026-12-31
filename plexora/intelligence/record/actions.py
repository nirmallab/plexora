"""What people and the assistant do to the investigation, each as one transaction.

    ask        a question in a person's words -> an intake: what it seems to
               ask, the claims already there it might be about, and what the
               deterministic path would do. Nothing is added yet.
    confirm    the person's choice (attach, reuse, refine, branch, create)
               -> the question, its claims and hypotheses, their predictions;
               results already in the journal are linked at once
    feedback   one of eight kinds of contribution; it may change what is
               tested next (a critique becomes an open assumption that caps
               the claim at weak until it is addressed) but never makes a
               claim stronger
    decide     approve, edit, pin, reject, freeze, merge, split -- a person's,
               with the revision they saw, refused when it moved on
    question   stop, reopen, review

A hypothesis from a person, the assistant or a coding agent takes the same
path and keeps who proposed it (`by`); none is weighted by its author.
"""

from __future__ import annotations

from contextlib import contextmanager

from . import graph, identity, propagate, reconcile
from ._text import digest
from .store import ALL, StoreError, actorOf, named, newId, now

FEEDBACK_KINDS = ("observation", "interpretation", "hypothesis", "critique", "correction", "priority", "preference",
                  "approval")
DECISIONS = ("approve", "edit", "pin", "unpin", "reject", "freeze", "unfreeze", "merge", "split")
CHOICES = ("attach", "reuse", "refine", "branch", "create")
HYPOTHESIS_KINDS = ("mechanism", "alternative", "confounder")
MAX_HYPOTHESES = 3
MAX_TEXT = 4000


class ActionError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _text(value, what="text") -> str:
    text = str(value or "").strip()
    if not text:
        raise ActionError("invalid_input", f"the {what} is empty")
    if len(text) > MAX_TEXT:
        raise ActionError("invalid_input", f"the {what} is longer than {MAX_TEXT} characters")
    return text


# -- asking ----------------------------------------------------------------------------------------------


def ask(store, text, *, by="user", vocabulary=None, context=None, modality="", dataset=None) -> dict:
    """The deterministic intake for a question; kept (outside the log) until confirmed."""
    text = _text(text, "question")
    actor = actorOf(by)
    claim = identity.normalise(text, {"scope": {"dataset": dataset}} if dataset else None, vocabulary=vocabulary,
                               context=context, modality=modality)
    found = reconcile.candidates(store, claim)
    decided = reconcile.decide(claim, found)
    intake = {"intake_id": newId("in"), "text": text, "by": actor, "decision": decided["decision"],
              "target": decided.get("target"), "relation": decided.get("relation"), "candidates": found,
              "claim": {k: claim[k] for k in ("relation", "subject", "object", "direction", "scope", "required_tier",
                                              "normalized")},
              "hypotheses": [], "interpretation": None, "clarification": None, "dataset": dataset,
              "revision": store.revision()}
    store.keepIntake(intake["intake_id"], text, actor, intake)
    return intake


def interpret(store, intake_id: str, interpretation: dict) -> dict:
    """Keep a checked interpretation on its intake (the packet's answer)."""
    intake = _intake(store, intake_id)
    intake["interpretation"] = interpretation
    intake["hypotheses"] = list(interpretation.get("hypotheses") or ())[:MAX_HYPOTHESES]
    if interpretation.get("decision") in CHOICES:
        intake["decision"] = interpretation["decision"]
        intake["target"] = interpretation.get("candidate")
    if interpretation.get("clarification"):
        intake["clarification"] = interpretation["clarification"]
    store.keepIntake(intake_id, intake["text"], intake["by"], intake)
    return intake


def _intake(store, intake_id: str) -> dict:
    row = store.intake(intake_id)
    if row is None:
        raise ActionError("not_found", f"no intake {intake_id!r}; ask the question again")
    return dict(row["payload"])


def confirm(store, intake_id: str, choice: str, *, target=None, hypotheses=None, by="user", vocabulary=None,
            context=None, modality="", aliasesFor=None) -> dict:
    """The person's choice for an intake, as one revision."""
    if choice not in CHOICES:
        raise ActionError("invalid_input", f"the choice is one of {list(CHOICES)}, not {choice!r}")
    intake = _intake(store, intake_id)
    if intake.get("confirmed"):
        return intake["confirmed"]
    target = target or intake.get("target")
    candidateIds = {c["id"] for c in intake.get("candidates") or ()}
    if choice in ("attach", "reuse", "refine", "branch"):
        if not target or (target not in candidateIds and store.claim(target) is None):
            raise ActionError("invalid_input", f"{choice} needs one of the candidate claims")
    if choice == "reuse":
        held = store.claim(target)
        mine = identity.normalise(intake["text"], _fieldsOf(intake), vocabulary=vocabulary, context=context,
                                  modality=modality)
        if held is None or held["identity_fp"] != mine["identity_fp"]:
            choice = "attach"
    actor = actorOf(by)
    given = hypotheses if hypotheses is not None else intake.get("hypotheses") or []

    def work(tx):
        question = addQuestion(tx, intake["text"], by=intake["by"], props={"intake": intake_id,
                                                                            "dataset": intake.get("dataset")})
        made = []
        if choice in ("attach", "reuse"):
            _edge(tx, question, target, "motivates")
            primary = target
        else:
            claim = addClaim(tx, intake["text"], by=intake["by"], fields=_fieldsOf(intake), vocabulary=vocabulary,
                             context=context, modality=modality, dataset=intake.get("dataset"))
            made.append(claim["id"])
            _edge(tx, question, claim["id"], "motivates")
            primary = claim["id"]
            if choice in ("refine", "branch") and target:
                relation = intake.get("relation") if choice == "branch" else "specializes"
                if relation == "generalizes":
                    _edge(tx, target, claim["id"], "specializes")
                elif relation == "specializes":
                    _edge(tx, claim["id"], target, "specializes")
                else:
                    _edge(tx, claim["id"], target, "relevant_to")
            elif choice == "create":
                for candidate in intake.get("candidates") or ():
                    if candidate["id"] != claim["id"] and tx.claim(candidate["id"]) is not None:
                        _edge(tx, claim["id"], candidate["id"], "relevant_to")
        hypothesisIds = []
        for item in list(given)[:MAX_HYPOTHESES]:
            made_ = addHypothesis(tx, item, question=question, primary=primary, by=actorOf(item.get("by") or (
                {"kind": "model", "name": "assistant"} if intake.get("interpretation") else by)),
                vocabulary=vocabulary, context=context, modality=modality, dataset=intake.get("dataset"))
            if made_:
                hypothesisIds.append(made_)
                made.append(made_)
        _alternatives(tx, [primary, *hypothesisIds])
        for claim_id in made:
            linkExisting(tx, tx.claim(claim_id), aliasesFor=aliasesFor)
        diff = propagate.reassess(tx, made or [primary], because={"kind": "question", "question_id": question,
                                                                   "by": actor})
        diff.setdefault("nodes", []).extend([question, *made])
        if not diff["questions"]:
            diff["questions"] = propagate.summariseQuestions(tx, [question]) or [
                {"id": question, "text": intake["text"], "before": "open", "after": "open"}]
        propagate.finish(tx, diff, {"kind": "question", "question_id": question})
        return {"question_id": question, "claim_ids": [primary, *[m for m in made if m != primary]],
                "choice": choice}

    result, revision = store.transact(f"confirm:{intake_id}", work, actor=actor)
    out = {**(result or {}), "revision": revision}
    intake["confirmed"] = out
    store.keepIntake(intake_id, intake["text"], intake["by"], intake, state="confirmed")
    return out


def _fieldsOf(intake: dict) -> dict:
    interpretation = intake.get("interpretation") or {}
    scope = dict(interpretation.get("scope") or {})
    fields = {"scope": {k: v for k, v in scope.items() if k in identity.SCOPE_FIELDS and v}}
    for name in ("direction", "estimand", "subject", "object", "relation"):
        if scope.get(name):
            fields[name] = scope[name]
        if interpretation.get(name):
            fields[name] = interpretation[name]
    if interpretation.get("contrast"):
        fields["scope"]["contrast"] = interpretation["contrast"]
    if intake.get("dataset"):
        fields["scope"]["dataset"] = intake["dataset"]
    return fields


def _edge(tx, src: str, dst: str, relation: str, *, scope=None, validation="asserted") -> dict:
    a, b = tx.node(src), tx.node(dst)
    if a is None or b is None:
        raise ActionError("not_found", f"no node {src if a is None else dst!r}")
    if a.get("lens") != b.get("lens"):
        raise ActionError("invalid_input", "an edge never joins two lenses: promote the chat's node first")
    graph.validateEdge(relation, a["node_type"], b["node_type"])
    payload = {"id": f"ed_{digest([a['id'], b['id'], relation], 5)}", "src": a["id"], "dst": b["id"],
               "relation": relation, "scope": scope or {}, "validation": validation}
    tx.emit("edge.added", payload)
    return payload


def addQuestion(tx, text: str, *, by, props=None) -> str:
    node_id = newId("q")
    tx.emit("question.created", {"id": node_id, "type": "question", "title": text[:200], "text": text,
                                 "state": None, "props": props or {}, "by": actorOf(by)})
    return node_id


def addClaim(tx, text: str, *, by, fields=None, kind="claim", vocabulary=None, context=None, modality="",
             dataset=None, props=None) -> dict:
    """A claim (or `kind: hypothesis`); an identical one already there is returned instead."""
    fields = dict(fields or {})
    if dataset:
        fields["scope"] = {"dataset": dataset, **(fields.get("scope") or {})}
    claim = identity.normalise(text, fields, vocabulary=vocabulary, context=context, modality=modality)
    for held in tx.claimsByIdentity(claim["identity_fp"]):
        return tx.claim(held["id"])
    node_id = newId("c" if kind == "claim" else "h")
    tx.emit("claim.created", {"id": node_id, "type": "claim", "title": text[:200], "text": text, "kind": kind,
                              "state": None, "props": props or {}, "by": actorOf(by), "claim": claim})
    return tx.claim(node_id)


def addHypothesis(tx, item: dict, *, question: str, primary: str | None, by, vocabulary=None, context=None,
                  modality="", dataset=None) -> str | None:
    text = str(item.get("text") or "").strip()
    if not text:
        return None
    kind = item.get("kind") if item.get("kind") in HYPOTHESIS_KINDS else "mechanism"
    claim = addClaim(tx, text, by=by, kind="hypothesis", vocabulary=vocabulary, context=context, modality=modality,
                     dataset=dataset, fields=item.get("fields"),
                     props={**(item.get("props") or {}), "role": kind,
                            "observables": list(item.get("observables") or ())[:20]})
    _edge(tx, question, claim["id"], "motivates")
    if item.get("prediction"):
        pid = newId("p")
        tx.emit("prediction.created", {"id": pid, "type": "prediction", "title": str(item["prediction"])[:200],
                                       "text": str(item["prediction"]), "props": {
                                           "observables": list(item.get("observables") or ())[:20]},
                                       "by": actorOf(by)})
        _edge(tx, claim["id"], pid, "predicts")
    return claim["id"]


def _alternatives(tx, ids) -> None:
    """Hypotheses offered together for one question compete with each other
    (and with the question's own claim when they are mechanisms or alternatives)."""
    claims = [tx.claim(i) for i in ids if i]
    # A proposed name for a cluster and a description of a run explain nothing: neither competes.
    hypotheses = [c for c in claims if c and c.get("kind") == "hypothesis"
                  and (c.get("props") or {}).get("role") != "label" and not (c.get("props") or {}).get("descriptive")]
    for i, a in enumerate(hypotheses):
        for b in hypotheses[i + 1:]:
            if tx.edge(a["id"], b["id"], "alternative_to") is None and tx.edge(b["id"], a["id"],
                                                                                 "alternative_to") is None:
                _edge(tx, a["id"], b["id"], "alternative_to")


def proposeHypothesis(store, text, *, question: str | None = None, claim: str | None = None, by="user",
                      kind: str = "mechanism", observables=(), prediction=None, vocabulary=None, context=None,
                      modality="", dataset=None, aliasesFor=None, key: str | None = None) -> dict:
    """A hypothesis from anyone, attached to a question (and competing with a claim)."""
    text = _text(text, "hypothesis")
    actor = actorOf(by)

    def work(tx):
        q = question
        if q is None and claim is not None:
            asked = tx.questionsOf(claim)
            q = asked[0] if asked else None
        if q is None:
            q = addQuestion(tx, text, by=actor, props={"from": "hypothesis"})
        made = addHypothesis(tx, {"text": text, "kind": kind, "observables": list(observables),
                                  "prediction": prediction}, question=q, primary=claim, by=actor,
                             vocabulary=vocabulary, context=context, modality=modality, dataset=dataset)
        if claim is not None and made and made != claim:
            _edge(tx, made, claim, "alternative_to")
        _alternatives(tx, [made, *[c for c in tx.claimsOf(q)]])
        linkExisting(tx, tx.claim(made), aliasesFor=aliasesFor)
        diff = propagate.reassess(tx, [made], because={"kind": "hypothesis", "by": actor})
        diff.setdefault("nodes", []).append(made)
        propagate.finish(tx, diff, {"kind": "hypothesis", "claim_id": made})
        return {"question_id": q, "claim_id": made}

    result, revision = store.transact(key or f"hyp:{digest([text, actor, question, claim])}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def linkExisting(tx, claim: dict | None, *, aliasesFor=None) -> list:
    """Link the evidence already kept to a claim just made."""
    if claim is None:
        return []
    made = []
    aliases = aliasesFor(claim) if aliasesFor else ()
    for record in tx.evidenceList(validity="valid") + tx.evidenceList(validity="quarantined"):
        if tx.links(claim=claim["id"], evidence=record["id"]):
            continue
        link = propagate.linkTo(tx, record, claim, aliases=aliases)
        if link is not None:
            made.append(link)
    return made


def relateCohorts(tx, a: str, b: str, matchedness: str, *, by: dict, aliasesFor=None, seeds=()) -> tuple:
    """How two datasets' patients relate, and what follows for the results of one that bear on a claim about the
    other: they are read again as the same people's, or as context. `(relationship, diff)`."""
    from . import cohorts

    row = cohorts.decideProposal(tx, a, b, matchedness, by=by)
    touched = set(seeds)
    for claim in tx.claims():
        home = (claim.get("scope") or {}).get("dataset")
        links = tx.links(claim=claim["id"])
        if any((tx.evidence(link["evidence_id"]) or {}).get("dataset") in (a, b) for link in links):
            touched.add(claim["id"])
        if home not in (a, b):
            continue
        for link in links:
            record = tx.evidence(link["evidence_id"])
            if record["dataset"] == (b if home == a else a):
                tx.emit("evidence.unlinked", {"id": link["id"]})
                propagate.linkTo(tx, record, claim, aliases=aliasesFor(claim) if aliasesFor else (), force=True)
        if linkExisting(tx, claim, aliasesFor=aliasesFor):
            touched.add(claim["id"])
    return row, propagate.reassess(tx, sorted(touched), because={"kind": "cohort", "a": a, "b": b})


# -- what a person says --------------------------------------------------------------------------------------


def feedback(store, kind: str, text: str, *, node_id: str | None = None, consult_id: str | None = None,
             by="user", vocabulary=None, context=None, modality="", key: str | None = None) -> dict:
    """One contribution; `{contribution_id, effects, revision}`."""
    if kind not in FEEDBACK_KINDS:
        raise ActionError("invalid_input", f"the kind is one of {list(FEEDBACK_KINDS)}, not {kind!r}")
    text = _text(text)
    actor = actorOf(by)
    if consult_id and node_id is None:
        held = store.consult(consult_id)
        if held is None:
            raise ActionError("not_found", f"no consultation {consult_id!r}")
        subject = held.get("subject_id")
        node_id = subject if subject and store.node(subject) is not None else held.get("question_id")
    if node_id is not None and store.node(node_id) is None:
        raise ActionError("not_found", f"no node {node_id!r}")

    def work(tx):
        effects = []
        cid = newId("fb")
        tx.emit("contribution.created", {"id": cid, "type": "contribution", "title": text[:200], "text": text,
                                         "kind": kind, "props": {"consult": consult_id}, "by": actor})
        target = tx.node(node_id) if node_id else None
        if target is not None:
            _edge(tx, cid, target["id"], "about")
        seeds = []
        if kind == "hypothesis":
            question = None
            if target is not None:
                question = target["id"] if target["node_type"] == "question" else next(
                    iter(tx.questionsOf(target["id"])), None)
            if question is None:
                question = addQuestion(tx, text, by=actor, props={"from": "feedback"})
            made = addHypothesis(tx, {"text": text, "kind": "alternative"}, question=question,
                                 primary=target["id"] if target and target["node_type"] == "claim" else None,
                                 by=actor, vocabulary=vocabulary, context=context, modality=modality)
            if target is not None and target["node_type"] == "claim" and made != target["id"]:
                _edge(tx, made, target["id"], "alternative_to")
            linkExisting(tx, tx.claim(made))
            seeds.append(made)
            effects.append(f"hypothesis {made} added")
        elif kind == "critique" and target is not None and target["node_type"] == "claim":
            aid = newId("a")
            tx.emit("assumption.created", {"id": aid, "type": "assumption", "title": text[:200], "text": text,
                                           "kind": "confound", "state": "open", "props": {"contribution": cid},
                                           "by": actor})
            _edge(tx, target["id"], aid, "confounded_by")
            rule = {"id": f"ru_{digest([target['id'], aid], 5)}", "conclusion": target["id"],
                    "kind": "depends_on_assumption", "operator": "all", "review": "person",
                    "premises": [{"premise": aid, "role": "assumption"}]}
            tx.emit("rule.added", rule)
            seeds.append(target["id"])
            effects.append(f"assumption {aid} is open; {target['id']} is held at weak until it is addressed")
        elif kind == "correction" and target is not None:
            corrections = list((target.get("props") or {}).get("corrections") or []) + [cid]
            tx.emit("node.updated", {"id": target["id"], "fields": {"props": {"corrections": corrections}}})
            effects.append("recorded as a correction; edit the node to change its wording")
        elif kind == "priority" and target is not None:
            level = "low" if any(w in text.lower() for w in ("low", "later", "less")) else "high"
            tx.emit("node.updated", {"id": target["id"], "fields": {"props": {"priority": level}}})
            effects.append(f"priority {level}: changes what is proposed first, not what is supported")
        elif kind == "preference":
            tx.emit("preference.set", {"key": f"note:{digest(text, 4)}", "value": text, "by": actor})
            effects.append("kept as a preference; it shapes proposals, never evidence")
        elif kind == "approval" and target is not None:
            tx.emit("node.updated", {"id": target["id"], "fields": {"state": "approved"}})
            effects.append("approved")
        else:
            effects.append("kept beside the node; it does not change what is supported")
        if consult_id:
            held = tx.consult(consult_id) or {}
            if held.get("trigger") == "stale_result":
                effects += _staleAnswer(tx, held, text, seeds)
            tx.emit("consult.answered", {"id": consult_id, "state": "answered", "feedback_id": cid})
        tx.emit("feedback.recorded", {"contribution": cid, "kind": kind, "node": node_id})
        diff = propagate.reassess(tx, seeds, because={"kind": "feedback", "feedback": kind}) if seeds else {
            "claims": [], "questions": []}
        diff.setdefault("nodes", []).extend([cid, *([node_id] if node_id else [])])
        propagate.finish(tx, diff, {"kind": "feedback", "feedback": kind, "contribution_id": cid},
                         raiseConsults=False)
        return {"contribution_id": cid, "effects": effects}

    result, revision = store.transact(key or f"fb:{digest([kind, text, node_id, consult_id, actor])}", work,
                                      actor=actor)
    if result is None:
        return {"contribution_id": None, "effects": ["already recorded"], "revision": store.revision()}
    return {**result, "revision": revision}


def _staleAnswer(tx, consult: dict, text: str, seeds: list) -> list:
    """A person's answer about a result whose data moved while it ran: rebase it, or discard it."""
    evidence = tx.evidence((consult.get("payload") or {}).get("evidence_id") or consult.get("subject_id") or "")
    if evidence is None:
        return []
    said = text.lower()
    if "rebase" in said:
        tx.emit("evidence.revalidated", {"id": evidence["id"], "validity": "valid", "detail": {
            "reasons": ["rebased_by_person"]}})
        for claim in tx.claims():
            if not tx.links(claim=claim["id"], evidence=evidence["id"]):
                link = propagate.linkTo(tx, tx.evidence(evidence["id"]), claim)
                if link is not None:
                    seeds.append(claim["id"])
        seeds += [l["claim_id"] for l in tx.links(evidence=evidence["id"])]
        return [f"{evidence['execution_ref']} rebased on the current data"]
    if "discard" in said:
        tx.emit("evidence.invalidated", {"id": evidence["id"], "validity": "stale", "detail": {
            "reasons": ["discarded_by_person"]}})
        seeds += [l["claim_id"] for l in tx.links(evidence=evidence["id"])]
        return [f"{evidence['execution_ref']} discarded"]
    return []


def addressAssumption(store, assumption_id: str, *, by="user", how: str = "addressed") -> dict:
    """A person says a confound was dealt with (or does not apply): the claims it held at weak are free."""
    actor = actorOf(by)

    def work(tx):
        node = tx.node(assumption_id)
        if node is None or node["node_type"] != "assumption":
            raise ActionError("not_found", f"no assumption {assumption_id!r}")
        tx.emit("node.updated", {"id": assumption_id, "fields": {"state": how}})
        seeds = [e["src"] for e in tx.edgesTo(assumption_id, "confounded_by")]
        diff = propagate.reassess(tx, seeds, because={"kind": "assumption", "state": how})
        propagate.finish(tx, diff, {"kind": "assumption", "id": assumption_id})
        return {"assumption_id": assumption_id, "state": how}

    result, revision = store.transact(f"assume:{assumption_id}:{how}:{store.revision()}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def decide(store, node_id: str, action: str, *, fields=None, ifRevision=None, by="user", vocabulary=None,
           context=None, modality="", aliasesFor=None) -> dict:
    """A person's decision on a node."""
    if action not in DECISIONS:
        raise ActionError("invalid_input", f"the action is one of {list(DECISIONS)}, not {action!r}")
    actor = actorOf(by)
    if actor["kind"] != "person":
        raise ActionError("permission_denied", "only a person decides on the investigation's nodes")
    fields = dict(fields or {})

    def work(tx):
        node = tx.node(node_id)
        if node is None:
            raise ActionError("not_found", f"no node {node_id!r}")
        seeds = []
        if action in ("pin", "unpin"):
            tx.emit("node.updated", {"id": node["id"], "fields": {"pinned": action == "pin"}})
        elif action in ("freeze", "unfreeze"):
            tx.emit("node.updated", {"id": node["id"], "fields": {"frozen": action == "freeze"}})
        elif action == "approve":
            tx.emit("node.updated", {"id": node["id"], "fields": {"state": "approved"}})
        elif action == "reject":
            tx.emit("node.updated", {"id": node["id"], "fields": {"state": "rejected"}})
            if node["node_type"] == "proposal":
                tx.emit("proposal.state", {"id": node["id"], "state": "rejected"})
        elif action == "edit":
            seeds += _edit(tx, node, fields, actor, vocabulary=vocabulary, context=context, modality=modality,
                           aliasesFor=aliasesFor)
        elif action == "merge":
            into = fields.get("into")
            other = tx.claim(into) if into else None
            if node["node_type"] != "claim" or other is None or other["id"] == node["id"]:
                raise ActionError("invalid_input", "merge joins a claim into another claim (`into`)")
            tx.emit("claim.aliased", {"alias": node["id"], "canonical": other["id"],
                                      "rationale": {"by": actor, "why": fields.get("why") or ""}})
            seeds.append(other["id"])
        elif action == "split":
            texts = [str(t).strip() for t in fields.get("texts") or () if str(t).strip()]
            if node["node_type"] != "claim" or len(texts) < 2:
                raise ActionError("invalid_input", "split makes two or more claims from one (`texts`)")
            questions = tx.questionsOf(node["id"])
            for text in texts:
                made = addClaim(tx, text, by=actor, vocabulary=vocabulary, context=context, modality=modality,
                                fields={"scope": node.get("scope") or {}})
                _edge(tx, made["id"], node["id"], "supersedes")
                for question in questions:
                    _edge(tx, question, made["id"], "motivates")
                linkExisting(tx, made, aliasesFor=aliasesFor)
                seeds.append(made["id"])
            tx.emit("node.updated", {"id": node["id"], "fields": {"state": "split", "retired": True}})
        diff = propagate.reassess(tx, seeds, because={"kind": "decision", "action": action}) if seeds else {
            "claims": [], "questions": propagate.summariseFor(tx, [node["id"]])}
        diff.setdefault("nodes", []).append(node["id"])
        propagate.finish(tx, diff, {"kind": "decision", "action": action, "node_id": node["id"]},
                         raiseConsults=False)
        return {"node_id": node["id"], "action": action}

    try:
        result, revision = store.transact(f"decide:{node_id}:{action}:{digest(fields)}:{store.revision()}", work,
                                          actor=actor, ifRevision=ifRevision)
    except StoreError as problem:
        raise ActionError(problem.code, str(problem)) from None
    return {**(result or {}), "revision": revision}


def _edit(tx, node, fields, actor, *, vocabulary=None, context=None, modality="", aliasesFor=None) -> list:
    change = {k: fields[k] for k in ("title", "text") if fields.get(k)}
    props = {}
    if "meaningful_effect" in fields and node["node_type"] == "claim":
        bound = dict(fields["meaningful_effect"] or {})
        props["meaningful_effect"] = {"metric": str(bound.get("metric") or ""), "bound": bound.get("bound"),
                                      "set_by": actor, "revision": tx.number}
        tx.emit("claim.bounded", {"claim_id": node["id"], **props["meaningful_effect"]})
    if props:
        change["props"] = props
    payload = {"id": node["id"], "fields": change}
    seeds = []
    if node["node_type"] == "claim" and any(k in fields for k in ("text", "scope", "direction", "subject", "object",
                                                                   "relation", "contrast")):
        held = tx.claim(node["id"])
        scope = {**(held.get("scope") or {}), **(fields.get("scope") or {})}
        if fields.get("contrast"):
            scope["contrast"] = fields["contrast"]
        given = {"scope": scope, **{k: fields.get(k) or held.get(k) for k in ("direction", "subject", "object",
                                                                              "relation")}}
        payload["claim"] = identity.normalise(fields.get("text") or held["text"], given, vocabulary=vocabulary,
                                              context=context, modality=modality)
        seeds.append(node["id"])
    tx.emit("claim.updated" if node["node_type"] == "claim" else "node.updated", payload)
    if seeds:
        for link in tx.links(claim=node["id"]):
            tx.emit("evidence.unlinked", {"id": link["id"]})
        linkExisting(tx, tx.claim(node["id"]), aliasesFor=aliasesFor)
    elif props.get("meaningful_effect"):
        seeds.append(node["id"])
    return seeds


def link(store, relation: str, src: str, dst: str, *, by="user") -> dict:
    """A person's edge between two nodes (`alternative_to`, `relevant_to`, `confounded_by`, `decomposes_into`)."""
    if relation not in ("alternative_to", "relevant_to", "confounded_by", "decomposes_into", "contradicts"):
        raise ActionError("invalid_input", f"{relation!r} is not an edge a person draws here")
    actor = actorOf(by)

    def work(tx):
        try:
            edge = _edge(tx, src, dst, relation)
        except graph.GraphError as problem:
            raise ActionError("invalid_input", str(problem)) from None
        if relation == "alternative_to":
            diff = propagate.reassess(tx, [src, dst], because={"kind": "link", "relation": relation})
            diff["nodes"] = [src, dst]
        else:
            diff = {"claims": [], "questions": propagate.summariseFor(tx, [src, dst]), "nodes": [src, dst]}
        propagate.finish(tx, diff, {"kind": "link", "relation": relation}, raiseConsults=False)
        return edge

    result, revision = store.transact(f"link:{src}:{dst}:{relation}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def requires(store, conclusion: str, premises, *, by="user", kind: str = "requires", acceptCycle: bool = False
             ) -> dict:
    """An inference rule: `conclusion` holds only if every one of `premises` does."""
    actor = actorOf(by)
    premises = list(dict.fromkeys(premises))

    def work(tx):
        if tx.claim(conclusion) is None or any(tx.node(p) is None for p in premises):
            raise ActionError("not_found", "a rule joins nodes that exist")
        if graph.wouldCycle(tx, conclusion, premises) and not acceptCycle:
            raise ActionError("invalid_input", "this rule would make a claim a premise of itself; a person may "
                                               "accept the cycle explicitly")
        rule = {"id": f"ru_{digest([conclusion, sorted(premises), kind], 5)}", "conclusion": conclusion,
                "kind": kind, "operator": "all", "review": actor["kind"], "accepted_cycle": acceptCycle,
                "premises": [{"premise": p, "role": "premise"} for p in premises]}
        tx.emit("rule.added", rule)
        for premise in premises:
            if tx.node(premise)["node_type"] == "claim":
                _edge(tx, premise, conclusion, "premise_of")
        diff = propagate.reassess(tx, [conclusion], because={"kind": "rule"})
        propagate.finish(tx, diff, {"kind": "rule", "rule_id": rule["id"]}, raiseConsults=False)
        return rule

    result, revision = store.transact(f"rule:{conclusion}:{sorted(premises)}:{kind}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def setQuestion(store, question_id: str, action: str, *, reason: str = "", by="user", state: str | None = None
                ) -> dict:
    """Stop, reopen or mark reviewed; the question's summary after."""
    if action not in ("stop", "reopen", "review"):
        raise ActionError("invalid_input", "a question is stopped, reopened or reviewed")
    actor = actorOf(by)

    def work(tx):
        node = tx.node(question_id)
        if node is None or node["node_type"] != "question":
            raise ActionError("not_found", f"no question {question_id!r}")
        if action == "stop":
            chosen = state if state in propagate.PERSON_STOPS else "paused_by_user_or_budget"
            tx.emit("node.updated", {"id": question_id, "fields": {"state": chosen,
                                                                   "props": {"stop_reason": reason or "stopped"}}})
            tx.emit("question.stopped", {"question_id": question_id, "state": chosen, "reason": reason, "by": actor})
        elif action == "reopen":
            tx.emit("node.updated", {"id": question_id, "fields": {"state": None, "drop_props": [
                "planner_stop", "planner_reason", "missing", "stop_reason"]}})
            tx.emit("question.reopened", {"question_id": question_id, "why": reason or "reopened", "by": actor})
        else:
            if actor["kind"] != "person":
                raise ActionError("permission_denied", "only a person reviews a conclusion")
            tx.emit("node.updated", {"id": question_id, "fields": {"props": {"review": {
                "reviewed_at": tx.at, "reviewed_by": actor, "revision": tx.number}}}})
            tx.emit("question.reviewed", {"question_id": question_id, "by": actor})
        changed = propagate.summariseQuestions(tx, [question_id])
        propagate.finish(tx, {"claims": [], "questions": changed, "nodes": [question_id]},
                         {"kind": "question", "action": action}, raiseConsults=False)
        return {"question_id": question_id, "action": action}

    result, revision = store.transact(f"question:{question_id}:{action}:{store.revision()}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def linkFinding(store, finding: dict, *, by="user", vocabulary=None, context=None, modality="",
                aliasesFor=None) -> dict | None:
    """Tie a finding to the claim it states (creating the claim when none
    fits) and link the evidence it cites; `{claim_id, status, reasons}`."""
    finding_id = finding.get("finding_id") or finding.get("id")
    claim = finding.get("claim") or {}
    text = str(claim.get("text") or finding.get("title") or "").strip()
    if not finding_id or not text:
        return None
    held = store.findingLink(finding_id)
    if held is None:
        actor = actorOf(by)

        def work(tx):
            features = [str(f) for f in finding.get("features") or ()]
            fields = {"subject": features[0]} if features else None
            made = addClaim(tx, text, by=actor, fields=fields, vocabulary=vocabulary, context=context,
                            modality=modality, props={"finding": finding_id})
            tx.emit("finding.linked", {"finding_id": finding_id, "claim_id": made["id"]})
            refs = [e.get("execution_ref") for e in finding.get("evidence") or () if e.get("execution_ref")]
            for ref in refs:
                record = tx.evidenceByRef(ref)
                if record is not None and not tx.links(claim=made["id"], evidence=record["id"]):
                    propagate.linkTo(tx, record, made, aliases=aliasesFor(made) if aliasesFor else (), force=True)
            linkExisting(tx, made, aliasesFor=aliasesFor)
            diff = propagate.reassess(tx, [made["id"]], because={"kind": "finding", "finding_id": finding_id})
            diff.setdefault("nodes", []).append(made["id"])
            propagate.finish(tx, diff, {"kind": "finding", "finding_id": finding_id}, raiseConsults=False)
            return made["id"]

        store.transact(f"finding:{finding_id}", work, actor=actor)
        held = store.findingLink(finding_id)
    if held is None:
        return None
    claim = store.claim(held["claim_id"])
    found = store.assessment(claim["id"], claim["scope_fp"]) if claim else None
    return {"id": held["claim_id"], "status": (found or {}).get("status") or "untested",
            "reasons": (found or {}).get("reasons") or ["no_evidence"]}


# -- lenses: an incognito chat's own part of the graph ------------------------------------------------------

#: What promoting a node brings with it: what it asks or implies (outgoing), and what is about it.
_FOLLOW_OUT = ("motivates", "decomposes_into", "predicts", "confounded_by")
_FOLLOW_IN = ("about",)


@contextmanager
def _reading(tx, lens):
    """Read `tx` as `lens` sees the graph for the length of the block."""
    held, tx.lens = tx.lens, lens
    try:
        yield tx
    finally:
        tx.lens = held


def _closure(tx, lens: str, ids) -> list:
    """The chosen nodes of `lens` and what they bring (`_FOLLOW_OUT`, `_FOLLOW_IN`), in a stable order."""
    with _reading(tx, lens):
        seen, queue = [], list(ids)
        while queue:
            node_id = queue.pop(0)
            if node_id in seen:
                continue
            node = tx.node(node_id)
            if node is None:
                raise ActionError("not_found", f"{node_id!r} is not in that chat's part of the investigation")
            seen.append(node["id"])
            queue += [e["dst"] for e in tx.edgesFrom(node["id"]) if e["relation"] in _FOLLOW_OUT]
            queue += [e["src"] for e in tx.edgesTo(node["id"]) if e["relation"] in _FOLLOW_IN]
    return seen


def _opposite(a: dict, b: dict) -> bool:
    return (identity.sameProposition(a, b) and a.get("direction") in ("up", "down")
            and b.get("direction") in ("up", "down") and a.get("direction") != b.get("direction"))


def _asCandidate(claim: dict) -> dict:
    tokens = claim.get("tokens")
    return {**claim, "tokens": tokens.split() if isinstance(tokens, str) else list(tokens or ())}


def promote(store, lens: str, node_ids, *, finding_ids=(), by="user") -> dict:
    """Make what an incognito chat's lens holds shared, as the person chose:
    the chosen nodes, the claims the chosen findings state, and what each
    brings (a question its claims and sub-questions, a claim its predictions
    and confounds). Nothing is copied and nothing is overwritten:

    - a claim the shared graph already holds (the same identity) merges into
      it (`claim.aliased`), which gains `independent_support` -- a second,
      independent line of reasoning reached it;
    - a claim saying the opposite of a shared one moves over beside it, with
      `contradicts` and `alternative_to` (the rival rule keeps both at most
      weak until one is contradicted; a person decides);
    - a narrower or wider scope of a shared claim moves over with `specializes`;
    - everything else moves over as it is (`node.rehomed`).

    An edge that would join what moves to what stays is retired. `{promoted,
    merged: [{from, into}], contradicts, specializes, revision}`."""
    base = store.base
    if not named(lens):
        raise ActionError("invalid_input", "promotion moves an incognito chat's nodes; name its lens")
    actor = actorOf(by)
    wanted = [str(i) for i in node_ids or ()]
    lensView = base.view(lens)
    for finding_id in finding_ids or ():
        held = lensView.findingLink(str(finding_id))
        if held and lensView.node(held["claim_id"]) is not None:
            wanted.append(held["claim_id"])
    if not wanted:
        return {"promoted": [], "merged": [], "contradicts": [], "specializes": [], "revision": None}

    def work(tx):
        moving = _closure(tx, lens, wanted)
        moved = set(moving)
        with _reading(tx, lens):
            crossing = {e["id"] for node_id in moving for e in tx.edgesFrom(node_id) + tx.edgesTo(node_id)
                        if (e["src"] in moved) != (e["dst"] in moved)}
        for edge_id in sorted(crossing):
            tx.emit("edge.retired", {"id": edge_id})
        out = {"promoted": [], "merged": [], "contradicts": [], "specializes": []}
        seeds, rivals, scoped = [], [], []
        when = now()
        for node_id in moving:
            node = tx.nodeRow(node_id)
            if node["node_type"] == "claim":
                with _reading(tx, lens):
                    mine = tx.claim(node_id)
                with _reading(tx, None):
                    found = reconcile.candidates(tx, _asCandidate(mine))
                    twin = next((c for c in found if c["kind"] == "identical"), None)
                    rival = next((c for c in found if _opposite(mine, tx.claim(c["id"]) or {})), None)
                    scope = next((c for c in found if c["kind"] in ("narrower", "broader")), None)
                if twin is not None:
                    tx.emit("claim.aliased", {"alias": node_id, "canonical": twin["id"],
                                              "rationale": {"why": "promoted:identical", "lens": lens, "by": actor}})
                    held = (tx.nodeRow(twin["id"])["props"] or {}).get("independent_support") or []
                    support = [*held, {"lens": lens, "by": actor, "at": when, "from": node_id}]
                    tx.emit("node.updated", {"id": twin["id"], "fields": {"props": {"independent_support": support}}})
                    out["merged"].append({"from": node_id, "into": twin["id"]})
                    seeds.append(twin["id"])
                    continue
                if rival is not None:
                    rivals.append((node_id, rival["id"]))
                elif scope is not None:
                    scoped.append((node_id, scope["id"], scope["kind"]))
                seeds.append(node_id)
            tx.emit("node.rehomed", {"id": node_id, "lens": None, "from": lens})
            out["promoted"].append(node_id)
        with _reading(tx, None):
            for mine, theirs in rivals:
                _edge(tx, mine, theirs, "contradicts")
                _edge(tx, mine, theirs, "alternative_to")
                out["contradicts"].append({"claim": mine, "rival": theirs})
            for mine, theirs, kind in scoped:
                src, dst = (mine, theirs) if kind == "narrower" else (theirs, mine)
                _edge(tx, src, dst, "specializes")
                out["specializes"].append({"specific": src, "general": dst})
            for node_id in out["promoted"]:
                claim = tx.claim(node_id)
                if claim is not None:
                    linkExisting(tx, claim)
            because = {"kind": "promotion", "lens": lens, "by": actor}
            diff = propagate.reassess(tx, seeds, because=because)
            diff.setdefault("nodes", []).extend(out["promoted"] + [m["into"] for m in out["merged"]])
            propagate.finish(tx, diff, because, raiseConsults=False)
        return out

    result, revision = base.transact(f"promote:{lens}:{digest(sorted(wanted))}:{base.revision()}", work, actor=actor,
                                     lens=ALL)
    base.dropCards()
    return {**(result or {"promoted": [], "merged": [], "contradicts": [], "specializes": []}), "revision": revision}


def retireLens(store, lens: str, *, by="system") -> dict:
    """A deleted chat's lens: every node it held is retired, its claims'
    links let go, its open consults dismissed, its pending intakes forgotten.
    The log keeps all of it; the evidence stays (it is the dataset's)."""
    base = store.base
    if not named(lens):
        raise ActionError("invalid_input", "only an incognito chat's lens is retired")

    def work(tx):
        with _reading(tx, lens):
            nodes = tx.nodes()
            links = [link for n in nodes if n["node_type"] == "claim" for link in tx.links(claim=n["id"])]
            consults = [c for c in tx.consults(state="open") if c.get("question_id")]
        for link in links:
            tx.emit("evidence.unlinked", {"id": link["id"]})
        for consult in consults:
            tx.emit("consult.dismissed", {"id": consult["id"], "state": "dismissed"})
        for node in nodes:
            tx.emit("node.updated", {"id": node["id"], "fields": {"retired": True}})
        tx.emit("lens.retired", {"lens": lens, "nodes": len(nodes), "by": actorOf(by)})
        return len(nodes)

    retired, revision = base.transact(f"retire:{lens}", work, actor=actorOf(by), lens=ALL)
    base.dropIntakes(lens)
    base.dropCards()
    return {"retired": retired or 0, "revision": revision}
