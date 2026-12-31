"""A hypothesis's test, declared before it runs: the contract a verdict is held to.

A hypothesis claim `predicts` a prediction node; a declared one carries the
contract in its props (`props.contract`), written before the run that tests it
exists:

    kind            confirmatory (several replicates, a cohort route) or
                    exploratory (one sample, or a scale chosen after looking)
    relation, direction, subject, object
    test            {contract, function, analysis, arguments}: the test contract
                    (`catalogue/tests.yaml`) and the call that runs it
    scale           {kind, value, unit, basis}: the one radius the verdict is
                    judged at; other radii are exploratory readouts
    unit            the unit of replication the verdict counts
    decision        {alpha, sidedness, correction}
    family          {id, k}: the hypotheses corrected together
    generated_from  the runs whose results the hypothesis was read from: they
                    cannot also be its test
    version, written_rev

A revision is a new prediction that `supersedes` the old one; the verdict names
the version it judged. The prediction is `tested_by` the evidence of its run
once the run is kept. Nothing here moves a status: the assessment does that
from the links.
"""

from __future__ import annotations

from ._text import digest
from .actions import _edge
from .store import actorOf, newId

KINDS = ("confirmatory", "exploratory")
ALPHA = 0.05


def _contracts(reader, claim_id) -> list:
    """The claim's contract predictions, oldest first."""
    found = []
    for edge in reader.edgesFrom(claim_id, "predicts"):
        node = reader.node(edge["dst"])
        if node and isinstance((node.get("props") or {}).get("contract"), dict):
            found.append(node)
    return sorted(found, key=lambda n: int((n["props"]["contract"]).get("version") or 0))


def current(reader, claim_id) -> dict | None:
    """The contract in force: the latest version nothing supersedes, with its node id."""
    nodes = _contracts(reader, claim_id)
    superseded = {e["dst"] for n in nodes for e in reader.edgesFrom(n["id"], "supersedes")}
    live = [n for n in nodes if n["id"] not in superseded]
    if not live:
        return None
    node = live[-1]
    return {**node["props"]["contract"], "prediction_id": node["id"]}


def history(reader, claim_id) -> list:
    return [{**n["props"]["contract"], "prediction_id": n["id"]} for n in _contracts(reader, claim_id)]


def _text(contract) -> str:
    scale = contract.get("scale") or {}
    at = f" at {scale.get('value')} {scale.get('unit') or ''}".rstrip() if scale.get("value") is not None else ""
    test = (contract.get("test") or {}).get("function") or "a test"
    return (f"{contract.get('kind', 'exploratory')} test of {contract.get('subject')} and "
            f"{contract.get('object')} ({contract.get('direction') or 'any direction'}) by {test}{at}, "
            f"the {contract.get('unit') or 'sample'} as the unit")


def declare(store, claim_id, contract: dict, *, by=None, key=None) -> dict:
    """Write `contract` for `claim_id` as a new version (superseding the one in
    force); `{prediction_id, version, revision}`. Written before the run."""
    actor = actorOf(by or {"kind": "scimappro", "name": "investigation"})
    if contract.get("kind") not in KINDS:
        raise ValueError(f"a hypothesis test is one of {KINDS}, not {contract.get('kind')!r}")

    def work(tx):
        if tx.claim(claim_id) is None:
            return None
        before = current(tx, claim_id)
        version = int((before or {}).get("version") or 0) + 1
        body = {**{k: v for k, v in contract.items() if k != "prediction_id"}, "version": version,
                "hypothesis_id": claim_id, "written_rev": tx.revision(),
                "decision": {"alpha": ALPHA, "sidedness": "two-sided", **(contract.get("decision") or {})},
                "supersedes": (before or {}).get("prediction_id")}
        pid = newId("p")
        tx.emit("prediction.created", {"id": pid, "type": "prediction", "title": _text(body)[:200],
                                       "text": _text(body), "props": {"contract": body}, "by": actor})
        _edge(tx, claim_id, pid, "predicts")
        if before:
            _edge(tx, pid, before["prediction_id"], "supersedes")
        return {"prediction_id": pid, "version": version}

    result, revision = store.transact(key or f"contract:{claim_id}:{digest(contract, 6)}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def revise(store, claim_id, changes: dict, *, reason: str, by=None) -> dict:
    """A new version of the contract in force with `changes`, and why: never an edit in place."""
    before = current(store, claim_id)
    if before is None:
        raise ValueError(f"{claim_id} has no declared test to revise")
    contract = {**before, **changes, "revision_reason": str(reason)[:300]}
    return declare(store, claim_id, contract, by=by)


def testedBy(store, prediction_id, evidence_id, *, by=None) -> None:
    """The prediction is tested by the evidence of its run."""
    actor = actorOf(by or {"kind": "scimappro", "name": "investigation"})

    def work(tx):
        if tx.node(prediction_id) is None or tx.evidence(evidence_id) is None:
            return None
        if tx.edge(prediction_id, evidence_id, "tested_by") is None:
            _edge(tx, prediction_id, evidence_id, "tested_by")
        return True

    store.transact(f"tested:{prediction_id}:{evidence_id}", work, actor=actor)


def generatedFrom(reader, claim_id) -> set:
    """The execution refs a hypothesis was read from (its contract's, else its own props')."""
    claim = reader.claim(claim_id) or {}
    refs = set((claim.get("props") or {}).get("generated_from") or ())
    found = current(reader, claim_id) if claim else None
    return refs | set((found or {}).get("generated_from") or ())
