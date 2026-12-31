"""Whether a decision or a lesson still rests on what it was made from: "Needs another look", with the reason.

A decision or a lesson is prose. It is never reassessed, rerun or deleted; when a result it rests on stops counting (its
data, a gate, a label or the step before it changed, so the evidence went `stale` or was `superseded`), it says so:

    of(reader, node)      -> {"look_again": "Step result tl.compareGroups is out of date: Gates changed."} or {}
    marks(reader, nodes)  -> {node_id: reason}, for the nodes that need one

What a node rests on, by code:

    edges `about` / `learned_from` to an evidence row       that evidence
    edges `about` / `learned_from` to a claim               the evidence linked to the claim when the node was written
    `props.refs` (a lesson's runs)                          the evidence of each run

Nothing is stored. Putting the old version back makes the evidence count again (`journal.settle` revalidates it), and
the mark goes by itself.
"""

from __future__ import annotations

#: Evidence in these states no longer stands as it was read.
GONE = ("stale", "superseded")
RELATIONS = ("about", "learned_from")


def _rests_on(reader, node: dict) -> list:
    """The evidence rows `node` rests on, oldest first, each once."""
    made = int(node.get("created_rev") or 0)
    found: dict = {}
    for relation in RELATIONS:
        for edge in reader.edgesFrom(node["id"], relation):
            target = edge["dst"]
            held = reader.evidence(target)
            if held is not None:
                found[held["id"]] = held
                continue
            if reader.claim(target) is None:
                continue
            for link in reader.links(claim=target, retired=True):
                if int(link.get("created_rev") or 0) > made:
                    continue    # linked after the node was written: not what it was made from
                if link.get("retired_rev") is not None and int(link["retired_rev"]) <= made:
                    continue
                held = reader.evidence(link["evidence_id"])
                if held is not None:
                    found[held["id"]] = held
    for ref in (node.get("props") or {}).get("refs") or ():
        held = reader.evidenceByRef(str(ref))
        if held is not None:
            found[held["id"]] = held
    return sorted(found.values(), key=lambda e: (int(e.get("created_rev") or 0), e["id"]))


def _name(evidence: dict) -> str:
    return evidence.get("label") or evidence.get("function") or "a result"


def of(reader, node: dict | None) -> dict:
    """`{"look_again": reason}` when a result `node` rests on no longer stands as it was read, else `{}`."""
    if not node:
        return {}
    gone = [e for e in _rests_on(reader, node) if e.get("validity") in GONE]
    if not gone:
        return {}
    why = next((str(r) for e in gone for r in (e.get("validity_detail") or {}).get("reasons") or () if r), "")
    names = list(dict.fromkeys(_name(e) for e in gone))
    said = (f"The result of {names[0]} it rests on is out of date" if len(names) == 1
            else f"The results of {', '.join(names)} it rests on are out of date")
    return {"look_again": f"{said}: {why.rstrip('.')}." if why else f"{said}."}


def marks(reader, nodes) -> dict:
    """`{node_id: reason}` for the nodes that need another look."""
    out = {}
    for node in nodes or ():
        said = of(reader, node).get("look_again")
        if said:
            out[node["id"]] = said
    return out


__all__ = ["GONE", "marks", "of"]
