"""The evidence dossier of one question: what it found, how far it goes, and who reviewed it.

`build` gathers, from the projections and nothing else: the answer in words,
the claims by status with every evidence row (its role, whether it is
native or context, its readout, unit and replicates), the independent groups
of evidence, the alternatives and assumptions, the limitations (reason codes
in words), what could not be told apart and what would have to be measured,
the proposals not run and why, the lineage (runs and datasets), and the
people's decisions. A conclusion about groups of patients, or a mechanism,
is marked `DRAFT -- not reviewed` until a person reviews it, and `stale` when
the investigation moved on after the review.
"""

from __future__ import annotations

from . import assess as _assess
from . import views


def build(reader, question_id: str, *, lineage=None, package: str = "", harness: str | None = None) -> dict:
    row = views.ledgerRow(reader, question_id)
    claims = []
    groups: dict = {}
    contextual = []
    for item in row["claims"]:
        card = views.nodeCard(reader, item["id"])
        for evidence in card.get("evidence") or ():
            if evidence["transfer"] != "native":
                contextual.append({"claim": item["id"], **evidence})
            elif evidence["validity"] == "valid":
                held = reader.evidence(evidence["id"]) or {}
                groups.setdefault(held.get("independence_group"), []).append(evidence["execution_ref"])
        claims.append({"id": item["id"], "title": item["title"], "kind": item.get("kind"), "status": card["status"],
                       "reasons": card["reasons"], "scope": card.get("scope"), "evidence": card.get("evidence"),
                       "competing": card.get("competing"), "assumptions": card.get("assumptions"),
                       "required_tier": card.get("required_tier"),
                       "meaningful_effect": (card.get("props") or {}).get("meaningful_effect")})
    limitations = []
    for claim in claims:
        for reason in claim["reasons"]:
            if reason["code"].split(":")[0] not in ("independent_replication", "single_group", "descriptive_only"):
                limitations.append(f"{claim['title'][:80]}: {reason['text']}")
    unrun = []
    for proposal in reader.proposals(question_id):
        item = proposal.get("proposal") or {}
        if proposal["state"] in ("open", "rejected"):
            unrun.append({"function": item.get("function"), "goal": item.get("goal"),
                          "why_not": "rejected by a person" if proposal["state"] == "rejected" else "not run yet",
                          "rationale": item.get("rationale")})
    refs = sorted({e["execution_ref"] for c in claims for e in c["evidence"] or ()})
    decisions = []
    for revision in reader.revisions():
        actor = revision.get("actor") or {}
        if actor.get("kind") == "person":
            decisions.append({"revision": revision["revision"], "at": revision["at"], "what": revision["types"][:4],
                              "by": actor.get("name")})
    review = row.get("review") or {"required": False}
    out = {"question": {"id": question_id, "text": row["text"], "by": row.get("by")},
           "answer": {"state": row["state"], "state_words": row["state_words"], "conclusion": row["conclusion"],
                      "missing": row["missing"]},
           "claims": claims, "independent_groups": [{"group": g, "runs": sorted(r)} for g, r in sorted(
               groups.items(), key=lambda kv: str(kv[0]))],
           "contextual": contextual, "limitations": limitations[:30],
           "identifiability": reader.identifiability(question_id), "not_run": unrun[:10],
           "lineage": {"runs": lineage(refs) if lineage else refs, "package": package, "harness": harness,
                       "rule_version": _assess.RULE_VERSION},
           "decisions": decisions[-30:], "review": review, "revision": reader.revision(),
           "draft": bool(review.get("required")) and not review.get("reviewed_at")}
    return out


def markdown(dossier: dict) -> str:
    review = dossier.get("review") or {}
    if dossier.get("draft"):
        header = "> DRAFT — not reviewed. A conclusion about groups of patients needs a person's review."
    elif review.get("reviewed_at"):
        header = (f"> Reviewed by {(review.get('reviewed_by') or {}).get('name', 'a person')} at "
                  f"{review['reviewed_at']}" + (" (stale: the investigation moved on since)" if review.get("stale")
                                                else "") + ".")
    else:
        header = "> Exploratory: no review was required."
    lines = [f"# {dossier['question']['text']}", "", header, "",
             f"**Where it stands:** {dossier['answer']['state_words']}.", "",
             dossier["answer"]["conclusion"] or "", ""]
    if dossier["answer"]["missing"]:
        lines += ["**Missing:** " + ", ".join(dossier["answer"]["missing"]), ""]
    lines += ["## Claims", ""]
    for claim in dossier["claims"]:
        lines.append(f"### {claim['title']} — {claim['status']}")
        for reason in claim["reasons"][:6]:
            lines.append(f"- {reason['text']}")
        bound = claim.get("meaningful_effect")
        if bound:
            lines.append(f"- Meaningful effect: {bound.get('metric') or 'effect'} beyond {bound.get('bound')}, "
                         f"set by {(bound.get('set_by') or {}).get('name')} at revision {bound.get('revision')}.")
        if claim["evidence"]:
            lines += ["", "| run | function | role | unit | n | result | validity |", "|---|---|---|---|---|---|---|"]
            for row in claim["evidence"]:
                readout = row.get("readout") or {}
                result = ", ".join(f"{k} {v}" for k, v in readout.items() if k != "feature")
                role = row["role"] + ("" if row["transfer"] == "native" else f" ({row['transfer'].replace('_', ' ')})")
                lines.append(f"| {row['execution_ref']} | {row['function']} | {role} | {row.get('unit') or '—'} | "
                             f"{row.get('n_replicates') if row.get('n_replicates') is not None else '—'} | "
                             f"{readout.get('feature', '')} {result} | {row['validity']} |")
        lines.append("")
    if dossier["contextual"]:
        lines += ["## Context from other cohorts or modalities", "",
                  "Kept as context, not as proof about these cells.", ""]
        for row in dossier["contextual"]:
            lines.append(f"- {row['execution_ref']} ({row['function']}): {row['role'].replace('_', ' ')}")
        lines.append("")
    if dossier["limitations"]:
        lines += ["## Limitations", ""] + [f"- {item}" for item in dossier["limitations"]] + [""]
    identifiability = dossier.get("identifiability") or {}
    if identifiability:
        detail = identifiability.get("detail") or {}
        lines += ["## What the panel can tell apart", "", f"Verdict: {identifiability.get('verdict')}."]
        if detail.get("missing"):
            lines.append("To tell the rest apart, measure: " + ", ".join(detail["missing"]) + ".")
        lines.append("")
    if dossier["not_run"]:
        lines += ["## Not run", ""] + [f"- {p['function']}: {p['why_not']}" for p in dossier["not_run"]] + [""]
    lines += ["## Lineage", "", "Runs: " + ", ".join(dossier["lineage"]["runs"] or ["none"]),
              f"Rules: version {dossier['lineage']['rule_version']}"
              + (f"; package {dossier['lineage']['package']}" if dossier["lineage"].get("package") else "")
              + (f"; harness {dossier['lineage']['harness']}" if dossier["lineage"].get("harness") else ""), ""]
    if dossier["decisions"]:
        lines += ["## Decisions by people", ""] + [f"- revision {d['revision']} ({d['at']}): {', '.join(d['what'])}"
                                                   for d in dossier["decisions"]] + [""]
    lines += ["Status words are rules over the evidence, not probabilities; see the reasons beside each claim."]
    return "\n".join(lines) + "\n"
