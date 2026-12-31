"""The next analysis worth running for a question, or why there is none.

Candidates come only from the registry -- a search with the claim's own
words, the functions the registry says follow the last one, region-aware
functions when a person raised a confound -- with arguments filled from the
claim's scope and the dataset's design, and each is checked against the
data: its prerequisites, its cost, whether the claim's subject is measured
at all. Nothing that is not a SCIMAP Pro function, or that needs a column or
marker the dataset lacks, is ever proposed.

Each feasible candidate is scored by a transparent sum (constants below, no
learned weights): how many competing explanations it would tell apart, how
much the claims it tests need it, whether it can run now, how many
questions it reaches, how well it matches the claim's words, whether it
works in the claim's own modality, minus its cost, minus a heavy penalty when the same
analysis already ran (it is offered as "already computed" instead), minus a
little when it needs a person's decision first. A person's priority scales
the reach; a person's critique favours analyses that hold the raised
confound fixed.

The planner stops a question rather than proposing for ever: when nothing
measured can test it (`not_identifiable_with_available_data`, naming what is
missing), when the best candidate is not worth its cost, or when the last
`NO_PROGRESS_WINDOW` analyses run from its proposals changed no claim's
status and not the question's state (reasons may accumulate; progress is a
status moving). A rejected proposal is not offered again until the question
changes. A stop ends when evidence from a new independence group arrives.
"""

from __future__ import annotations

import math

from . import identify
from ._text import digest, words
from .store import newId

W_DISCRIMINATION = 3.0
W_BOTTLENECK = 2.0
W_FEASIBILITY = 2.0
W_IMPACT = 1.5
W_COST = 1.0
W_REDUNDANCY = 4.0
W_HUMAN = 0.5
W_ORIGIN = 1.0
W_CRITIQUE = 1.5
W_RELEVANCE = 1.0
MIN_USEFUL_SCORE = 1.0
MAX_PROPOSALS = 5
NO_PROGRESS_WINDOW = 2
COST_THRESHOLD_S = 300.0
SEARCH_LIMIT = 8
#: Drawing, reading and writing files, and the viewer link test no claim: never proposed.
NOT_PROPOSED = ("pl.", "io.", "hl.")
PRIORITY_WEIGHT = {"low": 0.5, "normal": 1.0, "high": 1.5}
REGION_PARAMS = ("strataBy", "roi", "regions", "perImage", "compartment", "regionKey")
#: Parameters through which a function compares groups; a claim about a difference needs one of them set.
COMPARISON_PARAMS = ("groupBy", "response", "groups", "condition")
REGION_FUNCTIONS = ("sp.roiEnrichment", "sp.roiPseudobulkDE", "sp.defineRois")
REGION_COLUMNS = ("roi", "region", "compartment", "domain", "niche", "spatial_domain", "tissue_region")
BOTTLENECK = {"untested": 1.0, "mixed": 1.0, "weak": 0.8, "insufficient": 0.6, "contradicted": 0.3,
              "supported": 0.0}
FRONTIER = ("untested", "insufficient", "weak", "mixed")
TIER_RANK = {"descriptive": 0, "within-image": 1, "cohort": 2}


class Probe:
    """What the planner may ask about the data; the host gives a real one (`journal.Probe`)."""

    def prerequisites(self, function: str, arguments: dict) -> dict:
        return {"ok": True, "missing": [], "requiredParamsMissing": []}

    def cost(self, function: str, arguments: dict) -> dict:
        return {"estimatedSeconds": None}


def _registry(function):
    from .._scimappro import _registry

    try:
        return _registry.get(function)
    except KeyError:
        return None


def _search(text: str, compares: bool = False) -> list:
    """The `SEARCH_LIMIT` best functions a claim could be tested with. What is never proposed is dropped before the
    cut, so a new plot cannot push an analysis out of the list; nor, for a claim that `compares` groups, can a
    function that takes no groups."""
    from .._scimappro import _registry, _search

    try:
        hits = _search.search(text, limit=len(_registry.keys()))
        return [h["key"] for h in hits if not h["key"].startswith(NOT_PROPOSED) and (
            not compares or _params(_registry.get(h["key"]) or {}) & set(COMPARISON_PARAMS))][:SEARCH_LIMIT]
    except Exception:  # noqa: BLE001
        return []


def _params(record: dict) -> set:
    return {p.get("name") for p in record.get("params") or () if isinstance(p, dict)}


def _measured(facts: dict, term: str) -> bool:
    if not term:
        return True
    from .evidence import matches

    pool = list(facts.get("markers") or ()) + list(facts.get("populations") or ())
    for levels in (facts.get("levels") or {}).values():
        pool += list(levels)
    pool += list(facts.get("columns") or ())
    return any(matches(name, term) for name in pool)


def _regionColumn(facts: dict) -> str | None:
    for column in list(facts.get("levels") or {}) + list(facts.get("columns") or ()):
        if any(w in REGION_COLUMNS for w in words(column)) or str(column).lower() in REGION_COLUMNS:
            return column
    return None


def _arguments(function: str, record: dict, claim: dict, facts: dict, *, region: str | None) -> dict:
    names = _params(record)
    scope = claim.get("scope") or {}
    out = {}
    group = scope.get("comparator") or facts.get("group_by")
    unitParam = ((record.get("experimental_unit") or {}).get("replicateParam"))
    if "groupBy" in names and group:
        out["groupBy"] = group
    elif "response" in names and group:
        out["response"] = group
    if unitParam and unitParam in names and facts.get("unit"):
        out[unitParam] = facts["unit"]
    unit = record.get("experimental_unit") or {}
    if unit.get("pairRequired") and "groupBy" in out:
        # Arms compared only within pairs: a matched design (the grouping changes within each patient) pairs
        # the samples by the patient; anything else is no comparison this function makes.
        if facts.get("group_constant") is False and facts.get("patient_column") and facts.get("sample_column") \
                and unit.get("pairParam") in names:
            out[unit["pairParam"]] = facts["patient_column"]
            if unitParam in names:
                out[unitParam] = facts["sample_column"]
        else:
            del out["groupBy"]
    required = set((record.get("requires") or {}).get("requiredParams") or ())
    for name in ("phenotype", "values"):
        if name in names and name in required and facts.get("phenotype_column"):
            out[name] = facts["phenotype_column"]
    if region:
        for name in REGION_PARAMS:
            if name in names:
                out[name] = region
                break
    return out


def _compares(claim: dict) -> bool:
    """Whether a claim is about a difference between groups (and so needs a function that compares them)."""
    return claim.get("relation") in ("difference", "prediction") or bool((claim.get("scope") or {}).get("comparator"))


def _signature(function: str, arguments: dict, dataset) -> str:
    return digest({"f": function, "a": sorted(arguments.items()), "d": dataset}, 8)


def _defaults(record: dict) -> dict:
    out = {}
    for param in record.get("params") or ():
        if isinstance(param, dict) and "default" in param and param.get("name"):
            value = param["default"]
            if isinstance(value, str) and len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            out[param["name"]] = value
    return out


def _redundant(reader, function: str, arguments: dict, dataset) -> str | None:
    """A valid result of the same function with the same effective arguments (defaults filled in)."""
    defaults = _defaults(_registry(function) or {})
    wanted = {**defaults, **arguments}
    for record in reader.evidenceList(dataset=dataset, validity="valid"):
        if record["function"] != function:
            continue
        given = {**defaults, **((record.get("record") or {}).get("arguments") or {})}
        if all(str(given.get(k)) == str(v) for k, v in wanted.items() if k not in ("label",)):
            return record["execution_ref"]
    return None


def frontier(reader, question_id: str) -> list:
    from ..belief import shown

    out, seen = [], set()
    for claim_id in reader.claimsOf(question_id):
        for cid in [claim_id, *reader.alternativesOf(claim_id)]:
            if cid in seen:
                continue
            seen.add(cid)
            claim = reader.claim(cid)
            if claim is None or claim.get("retired_rev") or claim.get("state") == "rejected":
                continue
            found = reader.assessment(cid, claim["scope_fp"])
            status = found["status"] if found else "untested"
            if status in FRONTIER:
                out.append({**claim, "status": status, "word": shown.word(reader, cid), "assumptions": [
                    e["dst"] for e in reader.edgesFrom(cid, "confounded_by")
                    if (reader.node(e["dst"]) or {}).get("state", "open") == "open"]})
    return out


def candidates(reader, question_id: str, facts: dict, probe: Probe | None = None) -> dict:
    """`{proposals, missing, considered}` for a question, best first (not committed)."""
    probe = probe or Probe()
    claims = frontier(reader, question_id)
    question = reader.node(question_id) or {}
    priority = PRIORITY_WEIGHT.get((question.get("props") or {}).get("priority") or "normal", 1.0)
    dataset = facts.get("dataset")
    verdict = reader.identifiability(question_id)
    indistinguishable = {tuple(sorted(p)) for p in ((verdict or {}).get("detail") or {}).get("indistinguishable")
                         or ()}
    missing, pool = set(), {}
    region = _regionColumn(facts)
    for claim in claims:
        if not _measured(facts, claim.get("subject") or ""):
            missing.add(claim.get("subject"))
            continue
        observables = (claim.get("props") or {}).get("observables") or []
        unmeasured = [o for o in observables if not _measured(facts, o)]
        names = list(dict.fromkeys(_search(f"{claim['text']} {claim.get('normalized') or ''}", _compares(claim))))
        relevance = {n: 1.0 - i / max(1, len(names)) for i, n in enumerate(names)}
        critique = bool(claim.get("assumptions"))
        if critique:
            names = [n for n in REGION_FUNCTIONS if _registry(n)] + names
        last = [e["function"] for e in reader.evidenceList(dataset=dataset, validity="valid")][-1:]
        for name in last:
            names += [n.get("key") if isinstance(n, dict) else n for n in (_registry(name) or {}).get("next") or ()]
        for function in dict.fromkeys(n for n in names if n):
            record = _registry(function)
            if record is None or function.startswith(NOT_PROPOSED):
                continue
            tier = record.get("evidence") if record.get("evidence") in TIER_RANK else "descriptive"
            if TIER_RANK[tier] < TIER_RANK.get(claim.get("required_tier") or "descriptive", 0):
                continue
            arguments = _arguments(function, record, claim, facts, region=region if critique else None)
            if _compares(claim) and not any(p in arguments for p in COMPARISON_PARAMS):
                continue
            key = _signature(function, arguments, dataset)
            entry = pool.setdefault(key, {"function": function, "arguments": arguments, "targets": [],
                                          "record": record, "tier": tier, "critique": False, "unmeasured": [],
                                          "relevance": 0.0})
            entry["relevance"] = max(entry["relevance"], relevance.get(function, 0.5))
            if claim["id"] not in entry["targets"]:
                entry["targets"].append(claim["id"])
            entry["critique"] = entry["critique"] or (critique and any(p in arguments for p in REGION_PARAMS)
                                                      or function in REGION_FUNCTIONS)
            entry["unmeasured"] += unmeasured
    byId = {c["id"]: c for c in claims}
    rejected = {(p.get("proposal") or {}).get("key") for p in reader.proposals(question_id, state="rejected")
                if (p.get("proposal") or {}).get("source_hash") == _sourceHash(reader, question_id)}
    out = []
    for key, entry in pool.items():
        if key in rejected:
            continue
        targets = entry["targets"]
        if any(tuple(sorted([a, b])) in indistinguishable for a in targets for b in targets if a != b):
            continue
        prerequisites = probe.prerequisites(entry["function"], entry["arguments"]) or {}
        blocked = [m for m in prerequisites.get("missing") or () if not (isinstance(m, dict) and m.get("producible"))]
        if blocked and not prerequisites.get("ok", True):
            continue
        feasibility = 1.0 if prerequisites.get("ok", True) else 0.5
        needsDecision = bool(prerequisites.get("requiredParamsMissing"))
        seconds = (probe.cost(entry["function"], entry["arguments"]) or {}).get("estimatedSeconds")
        cost = min(1.0, math.log10(1 + float(seconds or 1)) / math.log10(1 + COST_THRESHOLD_S))
        competing = {t for t in targets if reader.alternativesOf(t)}
        discrimination = min(1.0, len(competing) / 2) if len(targets) > 1 or competing else 0.0
        bottleneck = max(BOTTLENECK.get(byId[t]["status"], 0) for t in targets)
        reached = {q for t in targets for q in reader.questionsOf(t)}
        impact = min(1.0, len(reached) / 3) * priority
        redundant = _redundant(reader, entry["function"], entry["arguments"], dataset)
        origin = 1.0 if not facts.get("modality") or not entry["record"].get("modalities") or any(
            m.lower().startswith(str(facts["modality"]).lower()[:5]) for m in entry["record"]["modalities"]) else 0.0
        parts = {"discrimination": W_DISCRIMINATION * discrimination, "bottleneck": W_BOTTLENECK * bottleneck,
                 "feasibility": W_FEASIBILITY * feasibility, "impact": W_IMPACT * impact, "cost": -W_COST * cost,
                 "redundancy": -W_REDUNDANCY * (1.0 if redundant else 0.0),
                 "human": -W_HUMAN * (1.0 if needsDecision or (seconds or 0) > COST_THRESHOLD_S else 0.0),
                 "origin": W_ORIGIN * origin, "critique": W_CRITIQUE * (1.0 if entry["critique"] else 0.0),
                 "relevance": W_RELEVANCE * entry["relevance"]}
        score = round(sum(parts.values()), 3)
        rationale = []
        if discrimination:
            rationale.append(f"tells apart {len(competing)} competing explanation(s)")
        rationale.append(f"the claims it tests are {', '.join(sorted({byId[t]['status'] for t in targets}))}")
        if len(reached) > 1:
            rationale.append(f"reaches {len(reached)} questions")
        if entry["critique"]:
            rationale.append(f"holds {entry['arguments'].get('strataBy') or region or 'the region'} fixed, as a "
                             "person's critique asked")
        if redundant:
            rationale.append(f"already computed: reuse {redundant}")
        claim = byId[targets[0]]
        unit = facts.get("unit") if (entry["record"].get("experimental_unit") or {}).get("kind") == "cohort" else \
            (entry["record"].get("experimental_unit") or {}).get("defaultUnit") or "cell"
        out.append({"key": key, "function": entry["function"], "arguments": entry["arguments"], "targets": targets,
                    "discriminates": sorted(competing), "tier": entry["tier"],
                    "prediction": _prediction(claim), "unit": unit, "score": score, "parts": parts,
                    "prerequisites": ([{"name": str(m.get("key") if isinstance(m, dict) else m), "ok": False}
                                       for m in prerequisites.get("missing") or ()]
                                      + [{"name": f"{p} (to choose)", "ok": False}
                                         for p in prerequisites.get("requiredParamsMissing") or ()])
                    or [{"name": "inputs", "ok": True}],
                    "cost": {"seconds": seconds, "label": _costLabel(seconds)}, "rationale": rationale,
                    "redundant_of": redundant, "needs_decision": needsDecision,
                    "goal": _goal(entry["function"], entry["arguments"], claim),
                    "startable": not redundant and feasibility >= 1.0 and not needsDecision, "dataset": dataset,
                    "unmeasured": sorted(set(entry["unmeasured"]))})
    out.sort(key=lambda p: (-p["score"], p["function"], p["key"]))
    notes = []
    if any(c.get("assumptions") for c in claims) and not any(p["parts"].get("critique") for p in out):
        notes.append("no region-aware function can hold the raised confound fixed with this data")
    return {"proposals": out, "missing": sorted(m for m in missing if m), "considered": len(pool), "notes": notes}


def _prediction(claim: dict) -> str:
    direction = {"up": "higher", "down": "lower"}.get(claim.get("direction"), "different")
    scope = claim.get("scope") or {}
    contrast = scope.get("contrast") or {}
    if contrast.get("higher") and contrast.get("lower"):
        return f"{claim.get('subject') or 'it'} {direction} in {contrast['higher']} than {contrast['lower']}"
    if scope.get("comparator"):
        return f"{claim.get('subject') or 'it'} {direction} across {scope['comparator']}"
    return claim.get("text") or ""


def _costLabel(seconds) -> str:
    if seconds is None:
        return "cost unknown"
    if seconds < 60:
        return "under a minute"
    if seconds < COST_THRESHOLD_S:
        return f"about {round(seconds / 60)} minutes"
    return f"about {round(seconds / 60)} minutes; needs agreement"


def _goal(function: str, arguments: dict, claim: dict) -> str:
    given = ", ".join(f"{k}={v}" for k, v in arguments.items())
    return f"Test the claim \"{claim['text'][:200]}\" with {function}" + (f" ({given})" if given else "")


def _sourceHash(reader, question_id: str) -> str:
    found = reader.summary(question_id)
    return found["source_hash"] if found else ""


def _plannedKey(reader, question_id: str, facts: dict) -> str:
    """What a question's proposals were made from: the question as it stands
    and what the data measures (new data can make a stopped question testable)."""
    return digest({"q": _sourceHash(reader, question_id), "d": facts.get("dataset"),
                   "m": sorted(facts.get("measured") or ())[:400]}, 10)


def _statusKey(reader, question_id: str) -> str:
    """Where the question stands, in the only terms progress is measured in:
    its state and its claims' statuses."""
    found = reader.summary(question_id) or {}
    claims = (found.get("summary") or {}).get("claims") or []
    return digest({"state": found.get("state"), "claims": sorted((c["id"], c["status"]) for c in claims)}, 8)


def compute(store, question_id: str, facts: dict, probe: Probe | None = None) -> dict:
    """Compute and keep a question's proposals as one revision (idempotent
    per question and graph revision); `{proposals, stop}`."""
    from . import propagate

    node = store.node(question_id)
    props = (node or {}).get("props") or {}
    planned = _plannedKey(store, question_id, facts)
    if node is not None and props.get("planned_source") and props["planned_source"] == planned:
        # Nothing about the question changed since its proposals were made.
        return {"proposals": [p["proposal"] for p in store.proposals(question_id, state="open")],
                "stop": props.get("planner_stop")}

    def work(tx):
        node = tx.node(question_id)
        if node is None or node["node_type"] != "question":
            return {"proposals": [], "stop": None}
        if node.get("state") in propagate.PERSON_STOPS:
            return {"proposals": [], "stop": node["state"]}
        if facts.get("measured") is not None:
            identify.record(tx, question_id, dataset=facts.get("dataset"), measured=facts.get("measured") or [],
                            measurement=facts.get("measurement") or "protein")
        verdict = tx.identifiability(question_id)
        found = candidates(tx, question_id, facts, probe)
        source = _sourceHash(tx, question_id)
        useful = [p for p in found["proposals"] if p["score"] >= MIN_USEFUL_SCORE]
        stop, reason, missing = None, "", list(found["missing"])
        if verdict and verdict["verdict"] == "not_identifiable":
            stop = "not_identifiable_with_available_data"
            missing = list((verdict.get("detail") or {}).get("missing") or ())
            reason = "no measured marker tells the explanations apart"
            useful = [_measure(question_id, missing)]
        elif not frontier(tx, question_id):
            useful = []
        elif not found["proposals"]:
            if missing:
                stop, reason = "not_identifiable_with_available_data", "the claim's subject is not measured here"
                useful = [_measure(question_id, missing)]
            else:
                stop, reason = "further_analysis_not_worth_cost", "no SCIMAP Pro function can test it with this data"
        elif not useful:
            stop, reason = "further_analysis_not_worth_cost", "the best analysis is not worth its cost"
        elif _noProgress(tx, question_id, _statusKey(tx, question_id)):
            unmeasured = useful[0].get("unmeasured") or []
            stop = "not_identifiable_with_available_data" if unmeasured else "further_analysis_not_worth_cost"
            missing = missing or unmeasured
            reason = f"the last {NO_PROGRESS_WINDOW} analyses run from its proposals changed no claim"
        kept = []
        for item in useful[:MAX_PROPOSALS]:
            kept.append({**item, "id": newId("pr"), "question_id": question_id, "analysis_fp": item["key"],
                         "source_hash": source, "status_key": _statusKey(tx, question_id), "state": "open"})
        tx.emit("proposals.computed", {"question_id": question_id, "proposals": kept})
        if found.get("notes") != (node.get("props") or {}).get("planner_notes"):
            tx.emit("node.updated", {"id": question_id, "fields": {"props": {"planner_notes": found.get("notes")}}})
        props = node.get("props") or {}
        if stop and props.get("planner_stop") != stop:
            tx.emit("node.updated", {"id": question_id, "fields": {"props": {
                "planner_stop": stop, "planner_reason": reason, "missing": missing}}})
        elif not stop and props.get("planner_stop"):
            # What stopped it no longer holds (new data, a new hypothesis).
            tx.emit("node.updated", {"id": question_id, "fields": {"drop_props": ["planner_stop", "planner_reason",
                                                                                  "missing"]}})
            tx.emit("question.reopened", {"question_id": question_id, "why": "the planner's stop no longer holds"})
        changed = propagate.summariseQuestions(tx, [question_id])
        tx.emit("node.updated", {"id": question_id, "fields": {"props": {
            "planned_source": _plannedKey(tx, question_id, facts)}}})
        tx.publish("inquiry.proposals", {"question_id": question_id, "proposals": [view(p) for p in kept]})
        if changed:
            propagate.finish(tx, {"claims": [], "questions": changed, "nodes": [question_id]},
                             {"kind": "planner", "question_id": question_id})
        return {"proposals": kept, "stop": stop, "notes": found.get("notes") or []}

    result, _ = store.transact(f"plan:{question_id}:{store.revision()}", work,
                               actor={"kind": "system", "name": "planner"})
    if result is None:
        return {"proposals": [p["proposal"] for p in store.proposals(question_id, state="open")], "stop": None}
    return result


def _measure(question_id: str, missing) -> dict:
    names = ", ".join(missing[:6]) or "a discriminating marker"
    return {"key": digest({"measure": sorted(missing)}, 8), "function": "measure", "arguments": {}, "targets": [],
            "discriminates": [], "tier": None, "prediction": "", "unit": None, "score": 0.0, "parts": {},
            "prerequisites": [{"name": m, "ok": False} for m in missing[:6]],
            "cost": {"seconds": None, "label": "new measurement"},
            "rationale": [f"nothing measured here can answer it; measure {names}"], "redundant_of": None,
            "needs_decision": True, "goal": f"Measure {names}", "startable": False, "dataset": None,
            "unmeasured": list(missing), "measure": True}


def _noProgress(reader, question_id: str, statusKey: str) -> bool:
    """Whether the last `NO_PROGRESS_WINDOW` proposals that were run left every
    claim's status and the question's state as they were."""
    started = sorted(reader.proposals(question_id, state="started"), key=lambda r: -r["updated_rev"])
    recent = started[:NO_PROGRESS_WINDOW]
    return len(recent) >= NO_PROGRESS_WINDOW and all(
        (r.get("proposal") or {}).get("status_key") == statusKey for r in recent)


def view(item: dict) -> dict:
    return {k: item.get(k) for k in ("id", "question_id", "function", "arguments", "goal", "targets", "prediction",
                                     "discriminates", "prerequisites", "cost", "unit", "rationale", "score",
                                     "redundant_of", "startable", "state", "dataset", "measure")}
