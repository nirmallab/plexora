"""What the evidence on a claim supports, by a table of rules, with the reasons.

A status is a word, never a number:

    untested       nothing has tested it (or all that did is stale)
    insufficient   something tested it, but not in a way that can settle it:
                   too few replicates, only non-significant results, a group
                   comparison with no test across independent units, a premise
                   that failed
    weak           one independent group of evidence agrees, or only context
                   from another cohort or modality does
    mixed          independent results disagree, or a rerun of the same test
                   moved its q-value across the threshold
    supported      independent groups agree (or a description, described)
    contradicted   significant results go the other way and none agree

The rules, first that applies (R0 .. R11), then the caps:

    R0  a premise of an `all` rule is contradicted   insufficient  premise_undermined:<id>
    R1  no evidence linked                           untested      no_evidence
    R2  every linked result is stale                 untested      all_evidence_stale
    R3  a group comparison with no cohort-ready
        cohort test                                  insufficient  comparison_without_cohort_evidence
    R4  fewer than MINIMUM_REPLICATES per arm        insufficient  underpowered
    R5  only non-significant results                 insufficient  nonsignificant_only
    R6  agreeing and disagreeing groups, or a rerun
        whose q crossed the threshold                mixed         sign_disagreement | q_crossing
    R7  only disagreeing results                     contradicted  opposite_direction
    R10 a description, described                     supported     descriptive_only
    R8  agreeing results from two or more groups     supported     independent_replication
    R9  agreeing results from one group              weak          single_group
    R11 only contextual support (another cohort or
        modality)                                    weak          contextual_only

    caps: a premise untested or insufficient, an open assumption, a unit
    other than the claim's -> at most weak. A rival explanation not yet
    contradicted is named (`rival_standing:<id>`) and never lowers the
    status. A stale result, a contextual challenge and a narrower claim's
    result add reasons, never a status.

Only native links (`supports`, `challenges`, `tests`) enter R3-R10, one per
independence group and role (the best powered one; the rest are named
`duplicate_evidence:<ref>`), and only from a tier at least the claim's
`required_tier`. Contextual links can make an untested claim weak, nothing
more. A claim whose tier is `unknown` (a sentence that states no relation)
takes any tier's results and is judged by R4-R9 on them: not knowing what it
needs neither refuses a result nor counts one as a description.
"""

from __future__ import annotations

from . import RULE_VERSION
from ._text import digest

STATUSES = ("untested", "insufficient", "weak", "mixed", "supported", "contradicted")
TIERS = ("descriptive", "within-image", "cohort")
MINIMUM_REPLICATES = 3
REASONS = {
    "no_evidence": "nothing has tested it yet",
    "all_evidence_stale": "every result that tested it is stale",
    "premise_undermined": "a premise it rests on is contradicted",
    "premise_untested": "a premise it rests on is not established",
    "comparison_without_cohort_evidence": "a comparison between groups needs a test across independent units",
    "underpowered": f"fewer than {MINIMUM_REPLICATES} independent units per arm",
    "nonsignificant_only": "only non-significant results; that is not evidence of no effect",
    "sign_disagreement": "independent results disagree in direction",
    "not_repeated": "other patients, at least as many, did not show it",
    "null_elsewhere": "a result from other patients did not show it",
    "q_crossing": "a rerun of the same test crossed the significance threshold",
    "opposite_direction": "significant results go the other way",
    "descriptive_only": "a description, described",
    "independent_replication": "agreeing results from independent groups",
    "single_group": "one independent group of evidence",
    "contextual_only": "only context from another cohort or modality",
    "unit_mismatch": "a result at a unit other than the claim's",
    "evidence_stale": "a result is stale",
    "duplicate_evidence": "the same samples counted once",
    "below_required_tier": "a result of a lower evidence tier than the claim needs",
    "evidence_quarantined": "a result without its unit, held back",
    "tier_unknown": "the function's evidence tier is not recorded",
    "bounded_null": "the interval excludes the effect a person called meaningful",
    "rna_state_not_assigned": "an RNA-defined state is not shown in these imaged cells",
    "assumption_open": "a confound a person raised is not yet addressed",
    "rival_standing": "a competing explanation has not been ruled out",
}


def _rank(tier) -> int:
    return TIERS.index(tier) if tier in TIERS else 0


def _signature(evidence: dict) -> str:
    record = evidence.get("record") or {}
    return digest({"f": evidence.get("function"), "a": record.get("arguments"), "d": evidence.get("dataset")}, 6)


def _perArm(evidence: dict):
    record = evidence.get("record") or {}
    arms = record.get("per_arm")
    if isinstance(arms, (list, tuple)) and arms:
        try:
            return min(int(a) for a in arms)
        except (TypeError, ValueError):
            pass
    return evidence.get("n_replicates")


def evidenceSetHash(links, premises=()) -> str:
    rows = sorted((l["evidence"]["id"], l["evidence"]["validity"], l["role"], l.get("transfer") or "native",
                   digest(l.get("readout") or {}, 4)) for l in links)
    return digest({"links": rows, "premises": sorted(premises), "rule": RULE_VERSION}, 12)


def admissible(claim: dict, links: list) -> tuple[list, list]:
    """`(kept, reasons)`: the valid native links that may move a status."""
    reasons, kept = [], []
    required = claim.get("required_tier") or "descriptive"
    best: dict = {}
    for link in links:
        evidence = link["evidence"]
        ref = evidence["execution_ref"]
        if link["role"] not in ("supports", "challenges", "tests"):
            continue
        if evidence["validity"] == "quarantined":
            reasons.append(f"evidence_quarantined:{ref}")
            continue
        if evidence["validity"] != "valid":
            continue
        if _rank(evidence["tier"]) < _rank(required):
            reasons.append(f"below_required_tier:{ref}")
            continue
        key = (evidence["independence_group"], link["role"])
        held = best.get(key)
        if held is None:
            best[key] = link
            continue
        power = lambda l: (_perArm(l["evidence"]) or 0, l["evidence"].get("n_replicates") or 0)  # noqa: E731
        winner, loser = (link, held) if power(link) > power(held) else (held, link)
        best[key] = winner
        reasons.append(f"duplicate_evidence:{loser['evidence']['execution_ref']}")
    kept = sorted(best.values(), key=lambda l: l["evidence"]["execution_ref"])
    return kept, reasons


def assess(claim: dict, links: list, *, premises: dict | None = None, assumptions: list | None = None,
           specific: list | None = None, rivals: dict | None = None) -> dict:
    """`{status, ceiling, reasons, detail, evidence_set_hash}` for one claim
    in one scope. `links`: `{role, transfer, readout, evidence: {...}}`;
    `premises`: `{premise_id: status}` of `all` rules; `assumptions`: open
    assumption ids; `specific`: `[(claim_id, status)]` of narrower claims;
    `rivals`: `{claim_id: status}` of the explanations competing with it."""
    premises = dict(premises or {})
    standing = [r for r, s in (rivals or {}).items() if s != "contradicted"]
    reasons: list = []
    detail: dict = {"links": len(links)}
    stale = [l for l in links if l["evidence"]["validity"] in ("stale", "superseded")]
    for link in stale:
        reasons.append(f"evidence_stale:{link['evidence']['execution_ref']}")
    for link in links:
        for reason in (link["evidence"].get("record") or {}).get("tier_reasons") or ():
            reasons.append(f"{reason}:{link['evidence']['execution_ref']}")
        for reason in link.get("reasons") or ():
            if reason in ("bounded_null", "rna_state_not_assigned", "cross_modal_proxy", "independent_cohort_context",
                          "mapping_below_floor"):
                reasons.append(f"{reason}:{link['evidence']['execution_ref']}")
    kept, why = admissible(claim, links)
    reasons += why
    native = [l for l in links if l["role"] in ("supports", "challenges", "tests")]
    contextual = [l for l in links if l["role"].startswith("contextual_") and l["evidence"]["validity"] == "valid"]
    hashed = evidenceSetHash(links, [f"{k}:{v}" for k, v in premises.items()] + list(assumptions or ())
                             + [f"rival:{r}" for r in standing])
    ceiling = max((l["evidence"]["tier"] for l in kept), key=_rank, default=None)

    def done(status, *codes):
        out = list(dict.fromkeys([*codes, *reasons]))
        if status == "supported":
            # Another explanation nobody tested is for whoever reads the claim to weigh: every result has some, and
            # naming one is good practice, never a penalty.
            out += [f"rival_standing:{r}" for r in standing]
            capped = [f"premise_untested:{p}" for p, s in premises.items() if s in ("untested", "insufficient")]
            capped += [f"assumption_open:{a}" for a in assumptions or ()]
            unit = (claim.get("scope") or {}).get("unit")
            capped += [f"unit_mismatch:{l['evidence']['execution_ref']}" for l in kept
                       if unit and l["evidence"].get("unit") and l["evidence"]["unit"] != unit]
            if capped:
                status = "weak"
                out = list(dict.fromkeys([*out, *capped]))
        elif status in ("weak", "mixed", "insufficient", "untested"):
            out += [f"premise_untested:{p}" for p, s in premises.items() if s in ("untested", "insufficient")]
            out += [f"assumption_open:{a}" for a in assumptions or ()]
            out += [f"rival_standing:{r}" for r in standing]
        for other, status_ in specific or ():
            if status_ == "supported" or status_ == "weak":
                out.append(f"specific_support:{other}")
            elif status_ == "contradicted":
                out.append(f"specific_contradicted:{other}")
        for link in contextual:
            if link["role"] == "contextual_challenge":
                out.append(f"contextual_challenge:{link['evidence']['execution_ref']}")
        detail.update({"admissible": [l["evidence"]["execution_ref"] for l in kept],
                       "groups": sorted({l["evidence"]["independence_group"] for l in kept}),
                       "contextual": [l["evidence"]["execution_ref"] for l in contextual]})
        return {"status": status, "ceiling": ceiling, "reasons": list(dict.fromkeys(out)), "detail": detail,
                "evidence_set_hash": hashed, "rule_version": RULE_VERSION}

    undermined = [p for p, s in premises.items() if s == "contradicted"]
    if undermined:
        return done("insufficient", *[f"premise_undermined:{p}" for p in undermined])
    if not links:
        return done("untested", "no_evidence")
    live = [l for l in links if l["evidence"]["validity"] not in ("stale", "superseded")]
    if not live:
        return done("untested", "all_evidence_stale")
    if not kept:
        if contextual:
            supporting = [l for l in contextual if l["role"] == "contextual_support"]
            if supporting:
                extra = [f"contextual_support:{l['evidence']['execution_ref']}" for l in supporting]
                return done("weak", "contextual_only", *extra)
        if claim.get("required_tier") == "cohort" and native:
            return done("insufficient", "comparison_without_cohort_evidence")
        if native:
            return done("insufficient")
        return done("untested", "no_evidence")
    required = claim.get("required_tier") or "descriptive"
    if required == "cohort" and not any(l["evidence"]["cohort_ready"] for l in kept):
        return done("insufficient", "comparison_without_cohort_evidence")
    supports = [l for l in kept if l["role"] == "supports"]
    challenges = [l for l in kept if l["role"] == "challenges"]
    tests = [l for l in kept if l["role"] == "tests"]
    if required == "cohort":
        sizes = [_perArm(l["evidence"]) for l in kept]
        if sizes and all(s is not None and s < MINIMUM_REPLICATES for s in sizes):
            if ceiling == "cohort":
                ceiling = "within-image"
            return done("insufficient", "underpowered")
    if tests and not supports and not challenges:
        return done("insufficient", "nonsignificant_only")
    groups = lambda items: {l["evidence"]["independence_group"] for l in items}  # noqa: E731
    if supports and challenges:
        return done("mixed", "sign_disagreement")
    if supports and tests:
        # A result that did not show it, from other patients and at least as many of them as the smallest result
        # that did: the finding was not repeated. Smaller nulls are named and move nothing, since too few patients
        # can miss a real effect.
        backed = groups(supports)
        floor = min((_perArm(l["evidence"]) or 0) for l in supports)
        failed = [l for l in tests if l["evidence"]["independence_group"] not in backed
                  and l["evidence"].get("cohort_ready") and (_perArm(l["evidence"]) or 0) >= max(floor, MINIMUM_REPLICATES)]
        if failed:
            return done("mixed", "not_repeated", *[f"null_elsewhere:{l['evidence']['execution_ref']}" for l in failed])
        reasons.extend(f"null_elsewhere:{l['evidence']['execution_ref']}" for l in tests
                       if l["evidence"]["independence_group"] not in backed)
    bySignature: dict = {}
    for link in kept:
        bySignature.setdefault(_signature(link["evidence"]), set()).add(link["role"])
    if any({"supports", "tests"} <= roles or {"challenges", "tests"} <= roles for roles in bySignature.values()):
        return done("mixed", "q_crossing")
    if challenges and not supports:
        return done("contradicted", "opposite_direction")
    if required == "descriptive" and claim.get("relation") == "descriptive":
        return done("supported", "descriptive_only")
    if len(groups(supports)) >= 2:
        return done("supported", "independent_replication")
    return done("weak", "single_group")


def words(reasons) -> list:
    """Each reason code with its sentence."""
    out = []
    for code in reasons or ():
        name, _, ref = str(code).partition(":")
        text = REASONS.get(name, name.replace("_", " "))
        out.append({"code": code, "text": f"{text} ({ref})" if ref else text})
    return out
