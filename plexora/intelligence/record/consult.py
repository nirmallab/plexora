"""When the investigation should ask a person, and how often.

A consultation is a concrete question at a moment that matters: results now
disagree, a result went against what a person expected, evidence crossed
from another cohort or modality, two cohorts' relation is unknown, the panel
cannot tell explanations apart, a question reached a stop, a conclusion
needs review, a long run finished against data that moved; and, raised by
the investigation runner (`_harness/design.py`), what the person must say
before a cohort is compared (`design_confirmation`) or before credits are
spent (`gating_quote`). Never for a routine run that changed nothing.

Each is raised once per subject and situation (`fingerprint`), again only
after the subject changed and `CONSULT_COOLDOWN_REVISIONS` passed; at most
`MAX_OPEN_PER_QUESTION` are open per question (the rest wait, unshown); an
unanswered one expires after `CONSULT_EXPIRES_REVISIONS`.
"""

from __future__ import annotations

from ._text import digest
from .store import newId

TRIGGERS = ("new_mixed", "unexpected_direction", "cross_cohort_transfer", "cohort_relationship", "not_identifiable",
            "stop_state", "decision_needed", "review_required", "stale_result", "design_confirmation", "gating_quote")
CONSULT_COOLDOWN_REVISIONS = 3
MAX_OPEN_PER_QUESTION = 2
CONSULT_EXPIRES_REVISIONS = 20
WORDING = {
    "new_mixed": ("Results disagree about {title}",
                  "Independent results now point different ways. Is there a pattern, or a confound, that explains "
                  "it?", ["A confound explains it", "The populations differ", "Keep both; test further"]),
    "unexpected_direction": ("{title} went the other way",
                             "A significant result runs against the direction proposed. Is the comparison set up "
                             "the way you meant?", ["The comparison is right", "The arms are reversed",
                                                    "Something else"]),
    "cross_cohort_transfer": ("Evidence from another cohort bears on {title}",
                              "It is kept as context, not as proof about these cells. Are the two cohorts "
                              "comparable?", ["Same patients", "Comparable patients", "Not comparable"]),
    # A proposal's card (`cohorts.consultCard`) says why one option is suggested, and names it.
    "cohort_relationship": ("How do {title} relate?",
                            "No shared sample ids say whether these are the same patients. Which is it?",
                            ["Same patients", "Serial sections", "Similar cohort", "Independent cohort"]),
    "not_identifiable": ("The panel cannot separate the explanations for {title}",
                         "No measured marker tells them apart. Is another measurement possible?",
                         ["A new stain is possible", "Stop here", "Use a proxy once"]),
    "stop_state": ("{title}: {state}", "The investigation reached a stopping point. Does that match your reading?",
                   ["Agree", "Reopen", "Something is missing"]),
    "decision_needed": ("A decision is waiting on {title}", "The next step needs a choice only you can make.",
                        ["Decide now", "Later"]),
    "review_required": ("{title} is ready for review",
                        "A conclusion about groups of patients needs a person's review before it is final.",
                        ["Review now", "Not yet"]),
    "stale_result": ("A result finished against data that has moved on",
                     "The data changed while it ran. Rebase it on the current data, or discard it?",
                     ["Rebase", "Discard"]),
    # The runner's own: the card's `why`, `options` and `choices` (option -> what it sets) are built by code from
    # the facts and the quote, and replace these.
    "design_confirmation": ("How should the samples of {title} be compared?",
                            "A cohort statement rests on the unit of replication and the grouping; only you name "
                            "them.", ["Not now"]),
    "gating_quote": ("Gate {title} with Plexora's AI gating?",
                     "It judges each gate on the staining, and spends credits.",
                     ["Use Plexora's AI gating", "Fit the gates (no credits)"]),
}


def fingerprint(trigger: str, subject: str | None, salient) -> str:
    return digest({"t": trigger, "s": subject, "x": salient}, 8)


def raiseOne(tx, trigger: str, *, subject_id: str | None, question_id: str | None, salient, title: str,
             state: str | None = None, extra: dict | None = None) -> dict | None:
    """Raise a consultation unless it is a repeat, cooling down, or one too many."""
    fp = fingerprint(trigger, subject_id, salient)
    held = tx.consultByFingerprint(fp)
    if held is not None and (held["state"] in ("open", "pending") or tx.number < int(held["cooldown_until"] or 0)):
        return None
    if held is not None and held["state"] in ("answered", "dismissed") and tx.number < int(
            held["cooldown_until"] or 0) + CONSULT_COOLDOWN_REVISIONS:
        return None
    heading, why, options = WORDING[trigger]
    card = {"title": heading.format(title=title[:80], state=(state or "").replace("_", " ")), "why": why,
            "options": options, **(extra or {})}
    open_ = [c for c in tx.consults(state="open", question_id=question_id)] if question_id else []
    status = "pending" if len(open_) >= MAX_OPEN_PER_QUESTION else "open"
    consult = {"id": newId("cs"), "question_id": question_id, "trigger": trigger, "subject_id": subject_id,
               "fingerprint": fp, "state": status, "card": card,
               "cooldown_until": tx.number + CONSULT_COOLDOWN_REVISIONS}
    tx.emit("consult.raised", consult)
    if status == "open":
        tx.publish("inquiry.consult", {"consult": view(consult)})
    return consult


def view(row: dict) -> dict:
    card = row.get("card") or row.get("payload") or {}
    return {"id": row["id"], "question_id": row.get("question_id"), "trigger": row["trigger"],
            "title": card.get("title"), "why": card.get("why"), "options": card.get("options") or [],
            "subject_id": row.get("subject_id"), "state": row.get("state"),
            **{k: v for k, v in card.items() if k not in ("title", "why", "options")}}


def _expire(tx) -> None:
    for row in tx.consults(state="open") + tx.consults(state="pending"):
        if tx.number - int(row["created_rev"]) >= CONSULT_EXPIRES_REVISIONS:
            tx.emit("consult.expired", {"id": row["id"], "state": "expired"})


def _promote(tx, question_id) -> None:
    if not question_id:
        return
    if len(tx.consults(state="open", question_id=question_id)) >= MAX_OPEN_PER_QUESTION:
        return
    waiting = tx.consults(state="pending", question_id=question_id)
    if waiting:
        tx.emit("consult.pending", {"id": waiting[0]["id"], "state": "open"})
        tx.publish("inquiry.consult", {"consult": view({**waiting[0], "state": "open"})})


def fromDiff(tx, diff: dict) -> list:
    """The consultations a revision's diff warrants."""
    _expire(tx)
    raised = []
    because = diff.get("because") or {}
    for item in diff.get("claims") or ():
        if not item.get("headline"):
            continue
        questions = tx.questionsOf(item["id"])
        question = questions[0] if questions else None
        claim = tx.claim(item["id"]) or {}
        if item["after"] == "mixed" and item["before"] != "mixed":
            raised.append(raiseOne(tx, "new_mixed", subject_id=item["id"], question_id=question,
                                   salient=item["reasons"][:3], title=item["title"]))
        if item["after"] == "contradicted" and item["before"] != "contradicted" and (claim.get("by") or {}).get(
                "kind") == "person" and claim.get("direction") in ("up", "down"):
            raised.append(raiseOne(tx, "unexpected_direction", subject_id=item["id"], question_id=question,
                                   salient=claim.get("direction"), title=item["title"]))
    evidence = tx.evidence(because["evidence_id"]) if because.get("evidence_id") else None
    if evidence is not None:
        for link in tx.links(evidence=evidence["id"]):
            transfer = (link.get("readout") or {}).get("transfer") or "native"
            if transfer == "native":
                continue
            claim = tx.claim(link["claim_id"]) or {}
            questions = tx.questionsOf(link["claim_id"])
            home = (claim.get("scope") or {}).get("dataset")
            if home and evidence.get("dataset") and tx.relationship(home, evidence["dataset"]) is not None and \
                    tx.relationship(home, evidence["dataset"])["matchedness"] == "unknown":
                a, b = sorted((home, evidence["dataset"]))
                # What the two profiles suggest travels with the question (the same consultation as the
                # proposal's own when that one is still open).
                from . import cohorts

                proposal = cohorts.openProposal(tx, a, b)
                extra = {"datasets": [a, b]} if proposal is None else cohorts.consultCard(cohorts.proposalOf(proposal))
                raised.append(raiseOne(tx, "cohort_relationship", subject_id=f"{a}|{b}",
                                       question_id=questions[0] if questions else None,
                                       salient=[a, b] if proposal is None else [a, b, proposal["id"]],
                                       title=f"{a} and {b}", extra=extra))
            raised.append(raiseOne(tx, "cross_cohort_transfer", subject_id=link["claim_id"],
                                   question_id=questions[0] if questions else None, salient=evidence["dataset"],
                                   title=claim.get("title") or link["claim_id"]))
        if evidence["validity"] == "quarantined" and "basis_moved" in str(evidence.get("validity_detail")):
            raised.append(raiseOne(tx, "stale_result", subject_id=evidence["id"], question_id=None,
                                   salient=evidence["execution_ref"], title=evidence["function"],
                                   extra={"evidence_id": evidence["id"]}))
    for item in diff.get("questions") or ():
        if item["after"] == item["before"]:
            continue
        node = tx.node(item["id"]) or {}
        title = (node.get("text") or "")[:80]
        if item["after"] == "not_identifiable_with_available_data":
            raised.append(raiseOne(tx, "not_identifiable", subject_id=item["id"], question_id=item["id"],
                                   salient=item["after"], title=title))
        elif item["after"] == "awaiting_human_judgment_or_data":
            raised.append(raiseOne(tx, "decision_needed", subject_id=item["id"], question_id=item["id"],
                                   salient=item["after"], title=title))
        elif item["after"] == "resolved_with_sufficient_evidence" and reviewRequired(tx, item["id"]):
            tx.emit("question.review_required", {"question_id": item["id"]})
            raised.append(raiseOne(tx, "review_required", subject_id=item["id"], question_id=item["id"],
                                   salient=item["after"], title=title))
        elif item["after"] != "open":
            raised.append(raiseOne(tx, "stop_state", subject_id=item["id"], question_id=item["id"],
                                   salient=item["after"], title=title, state=item["after"]))
        _promote(tx, item["id"])
    return [view(c) for c in raised if c]


def reviewRequired(reader, question_id: str) -> bool:
    """A resolved question needs review when it rests on a cohort-tier,
    mechanistic, causal or clinical claim."""
    for claim_id in reader.claimsOf(question_id):
        claim = reader.claim(claim_id) or {}
        if claim.get("required_tier") == "cohort" or claim.get("relation") in ("mechanism", "causal", "prediction"):
            return True
    return False
