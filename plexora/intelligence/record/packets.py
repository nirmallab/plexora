"""The two questions the investigation may put to a model, and how the answers are checked.

`plan.intake` -- what a person's question asks: its intent, its scope in the
dataset's own terms, which of the retrieved candidate claims it is about (by
id, from an enum: the model cannot invent one), and at most three competing
hypotheses, each with a prediction and the observables that would show it.
`acceptIntake` sends back, once, an answer that names a candidate not
offered, an observable the dataset does not measure, or a number the packet
did not contain; a `reuse` that is not an identical claim becomes `attach`.
Without a model, or after a failed repair, the deterministic intake stands.

`plan.narrate` -- the account of one revision in a few plain sentences, each
citing the cards it rests on (an enum again). `acceptNarration` refuses a
sentence that cites nothing, writes a number its cards do not hold, or uses
a status word other than its card's. Without a model, `compile.narrative`
stands.

Neither answer authorises anything: an interpretation is shown to the
person, who confirms; a narration is words beside a change already made.
Task ids are passed in (the harness owns them), so this module imports
nothing from the harness.
"""

from __future__ import annotations

from . import compile as _compile
from . import identity
from ._text import numbers, unheld, words

INTENTS = ("descriptive", "comparison", "association", "prediction", "mechanism", "causal", "clinical_association",
           "method_qc")
DECISIONS = ("attach", "reuse", "refine", "branch", "create", "clarify")
HYPOTHESIS_KINDS = ("mechanism", "alternative", "confounder")
STATUS_WORDS = ("untested", "insufficient", "weak", "mixed", "supported", "contradicted")
MAX_NARRATIVE = 6

INTAKE_INSTRUCTIONS = """\
A scientist asked the question below of their dataset. Say what it asks, in the dataset's terms, and which of the
listed candidate claims (if any) it is about. Do not answer it.

- `intent`: what kind of question it is.
- `scope`: the population (a level of the phenotype column, or a marker), the comparator (a column whose levels are
  compared, or empty), the outcome, the modality, the scale, the direction, the estimand. Use only names from
  `dataset`; leave a field empty rather than guess.
- `contrast`: when the question compares two levels of one column, which level is expected higher and which lower;
  else empty strings.
- `decision`: attach (the question is about a candidate as it stands), reuse (it is word for word the same claim),
  refine (a narrower version of a candidate), branch (a different scope of a candidate), create (none fits), clarify
  (it cannot be made testable without the scientist; say why in `clarification`).
- `candidate`: the candidate's id for attach, reuse, refine or branch; else "none".
- `hypotheses`: at most three competing explanations worth telling apart, only when the question is mechanistic,
  causal or open; each with the prediction a SCIMAP Pro analysis could check and the `observables` (markers, levels,
  regions -- names from `dataset` only) that would show it. A confounder (region, density, technical spillover) is a
  hypothesis too. None for a plainly descriptive question.

A causal question asked of observational data is an association until an experiment says more: keep the intent
`causal` and offer the confounders.
"""

#: The longest narrated sentence kept; a longer one is a problem for the repair.
MAX_NARRATED = 300

NARRATE_INSTRUCTIONS = """\
Tell the scientist what this revision changed, in at most six short sentences (at most 300 characters each):
what was measured, the key result with its unit, which claims changed and why, which other questions moved, what
is still unknown. Every sentence cites the card ids it rests on. Use only numbers and status words the cards
contain. Never say a claim is proven.
"""


def _dataset(facts: dict) -> dict:
    return {"markers": list(facts.get("markers") or ())[:40],
            "levels": {k: list(v)[:20] for k, v in list((facts.get("levels") or {}).items())[:6]},
            "sample_column": facts.get("sample_column"), "phenotype_column": facts.get("phenotype_column"),
            "group_by": facts.get("group_by"), "modality": facts.get("modality")}


def intakeSchema(candidates) -> dict:
    ids = sorted({c["id"] for c in candidates or ()} | {"none"})
    text = {"type": "string"}
    return {"type": "object", "additionalProperties": False, "properties": {
        "intent": {"type": "string", "enum": list(INTENTS)},
        "scope": {"type": "object", "additionalProperties": False, "properties": {
            "population": text, "comparator": text, "outcome": text, "modality": text,
            "scale": {"type": "string", "enum": ["", *identity.SCALES]},
            "direction": {"type": "string", "enum": list(identity.DIRECTIONS)},
            "estimand": {"type": "string", "enum": ["", *identity.ESTIMANDS]}},
            "required": ["population", "comparator", "outcome", "modality", "scale", "direction", "estimand"]},
        "contrast": {"type": "object", "additionalProperties": False,
                     "properties": {"higher": text, "lower": text}, "required": ["higher", "lower"]},
        "decision": {"type": "string", "enum": list(DECISIONS)},
        "candidate": {"type": "string", "enum": ids},
        "hypotheses": {"type": "array", "maxItems": 3, "items": {
            "type": "object", "additionalProperties": False, "properties": {
                "text": text, "prediction": text, "kind": {"type": "string", "enum": list(HYPOTHESIS_KINDS)},
                "observables": {"type": "array", "items": text}},
            "required": ["text", "prediction", "kind", "observables"]}},
        "clarification": text},
        "required": ["intent", "scope", "contrast", "decision", "candidate", "hypotheses", "clarification"]}


def intakePacket(intake: dict, facts: dict, *, task: str, context: dict | None = None, lessons=None) -> dict:
    candidates = [{k: c.get(k) for k in ("id", "title", "status", "score", "kind", "scope_short")}
                  for c in (intake.get("candidates") or ())[:6]]
    packet = {"question": intake["text"], "by": (intake.get("by") or {}).get("kind"), "candidates": candidates,
              "parsed": intake.get("claim"), "dataset": _dataset(facts), "context": context or {},
              "instructions": INTAKE_INSTRUCTIONS}
    if lessons:
        packet["lessons"] = list(lessons)[:5]
    return {"task": task, "input": packet, "schema": intakeSchema(candidates), "max_tokens": 3000}


def _vocabulary(facts: dict) -> set:
    names = set()
    for name in list(facts.get("markers") or ()) + list(facts.get("populations") or ()) + list(
            facts.get("columns") or ()):
        names.add(" ".join(words(name)))
    for column, levels in (facts.get("levels") or {}).items():
        names.add(" ".join(words(column)))
        names |= {" ".join(words(level)) for level in levels}
    return {n for n in names if n}


def _known(name: str, vocabulary: set, aliases=None) -> bool:
    folded = " ".join(words(name))
    if not folded:
        return True
    if folded in vocabulary or folded.replace(" ", "") in {v.replace(" ", "") for v in vocabulary}:
        return True
    return bool(aliases and aliases(name) & vocabulary)


def acceptIntake(intake: dict, answer: dict, facts: dict, *, aliases=None, reader=None) -> tuple[dict | None, list]:
    """`(interpretation, problems)`; problems go back to the model once."""
    problems = []
    answer = dict(answer or {})
    candidates = {c["id"]: c for c in intake.get("candidates") or ()}
    decision = answer.get("decision")
    target = answer.get("candidate") if answer.get("candidate") not in (None, "", "none") else None
    if decision in ("attach", "reuse", "refine", "branch"):
        if target not in candidates:
            problems.append(f"`candidate` must be one of {sorted(candidates)} for {decision}")
    if decision == "reuse" and target in candidates and candidates[target].get("kind") != "identical":
        decision = "attach"
    vocabulary = _vocabulary(facts)
    scope = dict(answer.get("scope") or {})
    for field in ("population",):
        if scope.get(field) and not _known(scope[field], vocabulary, aliases):
            problems.append(f"scope.{field} {scope[field]!r} is not a name in the dataset")
    if scope.get("comparator") and not _known(scope["comparator"], vocabulary):
        problems.append(f"scope.comparator {scope['comparator']!r} is not a column of the dataset")
    contrast = dict(answer.get("contrast") or {})
    for side in ("higher", "lower"):
        if contrast.get(side) and not _known(contrast[side], vocabulary):
            problems.append(f"contrast.{side} {contrast[side]!r} is not a level in the dataset")
    allowed = set(numbers(intake.get("text"))) | {n for c in candidates.values() for n in numbers(c.get("title"))}
    hypotheses = []
    for n, item in enumerate(answer.get("hypotheses") or ()):
        unmeasured = [o for o in item.get("observables") or () if not _known(o, vocabulary, aliases)]
        invented = unheld(f"{item.get('text')} {item.get('prediction')}", allowed)
        if invented:
            problems.append(f"hypothesis {n} writes numbers the question did not give: {invented}")
        hypotheses.append({"text": str(item.get("text") or "")[:400], "prediction": str(item.get("prediction") or "")
                           [:400], "kind": item.get("kind") if item.get("kind") in HYPOTHESIS_KINDS else "mechanism",
                           "observables": [str(o) for o in item.get("observables") or ()][:12],
                           "unmeasured": unmeasured})
    if problems:
        return None, problems
    interpretation = {"intent": answer.get("intent"), "decision": decision, "candidate": target,
                      "scope": {k: v for k, v in scope.items() if v not in (None, "")},
                      "contrast": contrast if contrast.get("higher") and contrast.get("lower") else None,
                      "hypotheses": hypotheses, "clarification": answer.get("clarification") or None}
    if scope.get("population"):
        interpretation["subject"] = scope["population"]
    if scope.get("comparator"):
        interpretation["object"] = scope["comparator"]
    if answer.get("intent") == "causal" and not any(h["kind"] == "confounder" for h in hypotheses):
        interpretation["requires_causal_design"] = True
    if any(h["unmeasured"] for h in hypotheses):
        interpretation["unmeasured_observable"] = sorted({o for h in hypotheses for o in h["unmeasured"]})
    return interpretation, []


def fallbackIntake(intake: dict) -> dict:
    """The deterministic path, when no model is asked or its answer failed."""
    decision = intake.get("decision")
    if decision == "needs_packet":
        decision = "create"
    return {"decision": decision, "candidate": intake.get("target"), "hypotheses": [], "by": "rules"}


# -- narration ----------------------------------------------------------------------------------------------


def narratePacket(reader, diff: dict, *, task: str) -> dict | None:
    claims = [c for c in diff.get("claims") or () if c.get("headline", True) and not c.get("descriptive")]
    if not any(c["before"] != c["after"] for c in claims):
        return None
    cards = [_compile.claimCard(reader, c["id"]) for c in claims[:6]]
    key = _compile.keyResult(reader, diff.get("because") or {})
    ids = sorted({c["claim_id"] for c in cards} | ({key["evidence_id"]} if key else set()) |
                 {q["id"] for q in diff.get("questions") or ()})
    packet = {"diff": {k: diff.get(k) for k in ("claims", "questions", "because")}, "cards": cards,
              "key_result": key, "draft": _compile.narrative(reader, diff), "instructions": NARRATE_INSTRUCTIONS}
    schema = {"type": "object", "additionalProperties": False, "properties": {"narrative": {
        "type": "array", "maxItems": MAX_NARRATIVE, "items": {"type": "object", "additionalProperties": False,
                                                             "properties": {"text": {"type": "string"},
                                                                            "cites": {"type": "array", "items": {
                                                                                "type": "string", "enum": ids}}},
                                                             "required": ["text", "cites"]}}},
        "required": ["narrative"]}
    return {"task": task, "input": packet, "schema": schema, "max_tokens": 2000}


def acceptNarration(reader, diff: dict, answer: dict) -> tuple[list | None, list]:
    problems, out = [], []
    cards = {c["id"]: c for c in diff.get("claims") or ()}
    key = _compile.keyResult(reader, diff.get("because") or {})
    allowed = set()
    for item in diff.get("claims") or ():
        card = _compile.claimCard(reader, item["id"])
        # The card shows its claim's proposition: its numbers are the card's too.
        allowed |= set(numbers(str(card.get("proposition") or "")))
        for row in card.get("evidence") or ():
            for value in (row.get("result") or {}).values():
                allowed |= set(numbers(str(value)))
            allowed |= set(numbers(str(row.get("n")))) | set(numbers(str(row.get("run"))))
    if key:
        allowed |= set(numbers(str(key.get("text")))) | set(numbers(str(key.get("n_replicates"))))
        allowed |= set(numbers(key.get("execution_ref") or ""))
    allowed |= {str(i) for i in range(0, 11)}
    for n, item in enumerate((answer or {}).get("narrative") or ()):
        text = str(item.get("text") or "").strip()
        cites = [str(c) for c in item.get("cites") or ()]
        if not cites:
            problems.append(f"sentence {n} cites nothing")
            continue
        if len(text) > MAX_NARRATED:
            # Refused with its length, never cut where it stands.
            problems.append(f"sentence {n} is {len(text)} characters; at most {MAX_NARRATED}")
            continue
        invented = unheld(text, allowed)
        if invented:
            problems.append(f"sentence {n} writes numbers its cards do not hold: {invented}")
        said = set(words(text)) & set(STATUS_WORDS)
        for cite in cites:
            card = cards.get(cite)
            if card is not None and said - {card["before"], card["after"]}:
                problems.append(f"sentence {n} calls {cite} {sorted(said)}, but its card says {card['after']}")
        out.append({"text": text, "cites": cites})
    if not out and not problems:
        problems.append("no sentence was given")
    return (None, problems) if problems else (out[:MAX_NARRATIVE], [])
