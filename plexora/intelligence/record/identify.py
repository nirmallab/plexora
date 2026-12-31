"""Whether the data at hand can tell a question's explanations apart.

Each hypothesis names its observables (the markers, populations or regions
whose measurement would show it). Two hypotheses are distinguishable when
something one predicts and the other does not is measured here -- by name,
or by an alias of the same measurement at the mapping floor (a protein panel
is never credited with a gene it does not stain for). The verdict is

    identifiable        every pair has a measured discriminator
    partially           some pairs do
    not_identifiable    none does

and, for the pairs nothing measured can tell apart, their unmeasured
discriminators are what a new measurement would have to add (`missing`). The planner never
proposes an analysis inside an indistinguishable pair, uses a proxy at most
`PROXY_MAX_ROUNDS` times, and stops with `not_identifiable_with_available_data`
naming `missing` when nothing measured can help.
"""

from __future__ import annotations

from . import mapping
from ._text import digest
from .store import newId

PROXY_MAX_ROUNDS = 1


def hypotheses(reader, question_id: str) -> list:
    out = []
    for claim_id in reader.claimsOf(question_id):
        claim = reader.claim(claim_id)
        if claim is None or claim.get("retired_rev"):
            continue
        observables = list((claim.get("props") or {}).get("observables") or ())
        if claim.get("kind") == "hypothesis" and observables:
            out.append({"id": claim_id, "title": claim["title"], "observables": observables,
                        "version": claim["version"]})
    return out


def verdict(reader, question_id: str, measured, *, measurement: str = "protein") -> dict | None:
    found = hypotheses(reader, question_id)
    if len(found) < 2:
        return None
    pairs, missing, indistinguishable = [], set(), []
    for i, a in enumerate(found):
        for b in found[i + 1:]:
            disc = sorted(set(a["observables"]) ^ set(b["observables"]))
            have, lack = mapping.measurable(reader, disc, measured, measurement=measurement)
            pairs.append({"a": a["id"], "b": b["id"], "discriminators": disc, "measured": have, "missing": lack})
            if not have:
                indistinguishable.append([a["id"], b["id"]])
                missing |= set(lack)
    told = [p for p in pairs if p["measured"]]
    state = "identifiable" if len(told) == len(pairs) else "partially" if told else "not_identifiable"
    return {"verdict": state, "pairs": pairs, "missing": sorted(missing) if state != "identifiable" else [],
            "indistinguishable": indistinguishable,
            "source_hash": digest({"h": [(h["id"], h["version"], h["observables"]) for h in found],
                                   "m": sorted(measured or ())[:400], "k": measurement}, 10)}


def record(tx, question_id: str, *, dataset: str | None, measured, measurement: str = "protein") -> dict | None:
    """Record the verdict when it changed; keep an `unknown` for what cannot be told apart."""
    found = verdict(tx, question_id, measured, measurement=measurement)
    if found is None:
        return None
    held = tx.identifiability(question_id)
    if held is not None and held["source_hash"] == found["source_hash"]:
        return None
    tx.emit("identifiability.computed", {"question_id": question_id, "dataset": dataset, "verdict": found["verdict"],
                                         "detail": {k: found[k] for k in ("pairs", "missing", "indistinguishable")},
                                         "source_hash": found["source_hash"]})
    if found["verdict"] != "identifiable":
        unknown = next((e["dst"] for e in tx.edgesFrom(question_id, "motivates")
                        if (tx.node(e["dst"]) or {}).get("node_type") == "unknown"), None)
        props = {"identifiable": False, "missing_measurements": found["missing"],
                 "indistinguishable": found["indistinguishable"], "verdict": found["verdict"]}
        title = "Not distinguishable with this panel: " + ", ".join(found["missing"][:6])
        if unknown is None:
            unknown = newId("u")
            tx.emit("unknown.created", {"id": unknown, "type": "unknown", "title": title[:200], "text": title,
                                        "kind": "identifiability", "state": "open", "props": props,
                                        "by": {"kind": "system", "name": "scimappro"}})
            tx.emit("edge.added", {"id": f"ed_{digest([question_id, unknown, 'motivates'], 5)}", "src": question_id,
                                   "dst": unknown, "relation": "motivates", "scope": {}, "validation": "computed"})
        else:
            tx.emit("node.updated", {"id": unknown, "fields": {"title": title[:200], "text": title, "props": props,
                                                               "state": "open"}})
    return found
