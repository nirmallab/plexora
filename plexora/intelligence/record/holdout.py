"""Patients set aside for confirmation: kept out of every look, and used only by a test written down first.

An undeclared find is a trend until a declared test confirms it in patients that did not suggest it. With enough
patients that can be planned: before anything is looked at, a share of each group's patients is set aside.

    offer(groups)                 whether the cohort is large enough, and what would be set aside
    split(groups, share, seed)    which patients, by group, with a fixed seed: the same cohort always gives the same
    choose(store, ...)            a recorded decision (`decision` node, `props.holdout`), a person's only
    current(reader, dataset)      the set-aside in force, or None
    release(store, ...)           taken back, with why; the decision stays in the record

`groups` is `{group: [patient, ...]}`. Off unless a person chooses it. The host keeps the set-aside patients out of
exploratory steps and lets a test written down before it runs read them (and only them).
"""

from __future__ import annotations

import hashlib
import random

from .actions import ActionError, _edge
from .store import actorOf, newId

#: Patients per group before a set-aside is offered: below this, what is left is too few to look at and to confirm.
MIN_PER_GROUP = 12
SHARE = 0.3
SEED = 20261231
KIND = "holdout"


def _patients(groups) -> dict:
    return {str(g): sorted({str(p) for p in members if str(p).strip()}) for g, members in (groups or {}).items()}


def offer(groups, *, share: float = SHARE, minimum: int = MIN_PER_GROUP) -> dict:
    """`{can, why, per_group, held_per_group, share}`: whether a set-aside can be offered for this cohort."""
    groups = _patients(groups)
    per = {g: len(p) for g, p in groups.items()}
    if len(per) < 2:
        return {"can": False, "why": "There are not two groups of patients to compare.", "per_group": per,
                "held_per_group": {}, "share": share}
    small = sorted(g for g, n in per.items() if n < minimum)
    if small:
        return {"can": False, "why": f"Needs at least {minimum} patients in each group; "
                                     + ", ".join(f"{g} has {per[g]}" for g in small) + ".",
                "per_group": per, "held_per_group": {}, "share": share}
    return {"can": True, "why": None, "per_group": per, "share": share,
            "held_per_group": {g: _count(n, share) for g, n in per.items()}}


def _count(n: int, share: float) -> int:
    return max(1, min(n - 1, round(n * share)))


def split(groups, *, share: float = SHARE, seed: int = SEED) -> dict:
    """`{group: [patient, ...]}` set aside: the same share of each group, chosen by a fixed seed from the sorted
    patients, so the same cohort and seed always give the same patients."""
    out = {}
    for group, members in sorted(_patients(groups).items()):
        salt = int(hashlib.sha256(f"{seed}:{group}".encode()).hexdigest()[:12], 16)
        out[group] = sorted(random.Random(salt).sample(members, _count(len(members), share))) if members else []
    return out


def _held(node) -> dict | None:
    props = (node or {}).get("props") or {}
    return props.get(KIND) if isinstance(props.get(KIND), dict) else None


def current(reader, dataset=None) -> dict | None:
    """The set-aside in force for `dataset` (any, when None): `{decision, dataset, column, group_by, groups, patients,
    seed, share}`, or None."""
    for node in reversed(reader.nodes("decision")):
        held = _held(node)
        if held and node.get("state") == "made" and (dataset is None or held.get("dataset") == dataset):
            return {**held, "decision": node["id"]}
    return None


def choose(store, *, dataset, column, group_by, groups, share: float = SHARE, seed: int = SEED, by="user",
           minimum: int = MIN_PER_GROUP) -> dict:
    """Set patients aside, as a decision a person made. `column` names the patients, `group_by` the groups."""
    actor = actorOf(by)
    if actor["kind"] != "person":
        raise ActionError("needs_person", "setting patients aside for confirmation is the scientist's to choose")
    can = offer(groups, share=share, minimum=minimum)
    if not can["can"]:
        raise ActionError("invalid_input", can["why"])
    chosen = split(groups, share=share, seed=seed)
    patients = sorted({p for members in chosen.values() for p in members})
    held = {"dataset": dataset, "column": str(column), "group_by": str(group_by), "groups": chosen,
            "patients": patients, "seed": int(seed), "share": float(share)}
    text = (f"Set aside {len(patients)} patients for confirmation ("
            + ", ".join(f"{len(v)} of {group_by} {g}" for g, v in chosen.items()) + ")")

    def work(tx):
        before = current(tx, dataset)
        if before and before["patients"] == patients and before.get("seed") == seed:
            return {"id": before["decision"], "changed": False, **held}
        did = newId("de")
        tx.emit("decision.created", {"id": did, "type": "decision", "title": text[:200], "text": text, "state": "made",
                                     "by": actor, "props": {
                                         "why": "A find nobody wrote down first is a trend until a test written down "
                                                "first confirms it in patients that did not suggest it.",
                                         "instead": ["Look at every patient"], KIND: held}})
        if before:
            tx.emit("node.updated", {"id": before["decision"], "fields": {"state": "reversed", "props": {
                "reversed_why": "Replaced by a new set-aside", "reversed_by": actor}}})
            _edge(tx, did, before["decision"], "supersedes")
        return {"id": did, "changed": True, **held}

    result, revision = store.transact(f"holdout:{newId('k')}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def release(store, *, dataset=None, why: str, by="user") -> dict:
    """The set-aside taken back: its patients join every look again. The decision stays, reversed, with why."""
    actor = actorOf(by)
    if actor["kind"] != "person":
        raise ActionError("needs_person", "bringing set-aside patients back is the scientist's to choose")
    why = " ".join(str(why or "").split())
    if not why:
        raise ActionError("invalid_input", "say why the patients come back")

    def work(tx):
        before = current(tx, dataset)
        if before is None:
            return {"id": None, "changed": False}
        tx.emit("node.updated", {"id": before["decision"], "fields": {"state": "reversed", "props": {
            "reversed_why": why[:500], "reversed_by": actor}}})
        return {"id": before["decision"], "changed": True}

    result, revision = store.transact(f"holdout-release:{newId('k')}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def confirms(held: dict | None, only) -> bool:
    """Whether a call's `only` asks for the set-aside patients and nobody else: `{column: [patients]}`."""
    if not held or not isinstance(only, dict):
        return False
    rule = only.get(held["column"])
    asked = [str(v) for v in rule] if isinstance(rule, (list, tuple)) else None
    return bool(asked) and set(asked) <= set(held["patients"])


__all__ = ["MIN_PER_GROUP", "SEED", "SHARE", "choose", "confirms", "current", "offer", "release", "split"]
