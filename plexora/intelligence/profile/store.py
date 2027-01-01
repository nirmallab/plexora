"""The profile in the study's record: one `profile` node, each field with where it came from.

The node keeps two layers and never mixes them:

    read   what `infer` read last; replaced whole each time
    said   what a person corrected; only a person writes or clears it

`current` lays the second over the first, so a correction wins from then on
while the rest of the profile follows the data. Of `design` and `panel` a
person corrects the parts they name; the other parts are still read.
"""

from __future__ import annotations

import time

from ..record.actions import ActionError
from ..record.store import actorOf, newId
from . import infer as _infer

#: The record's name for the node and for the event that makes it (`record.graph.NODE_TYPES`, `record.store._APPLY`).
NODE_TYPE = "profile"
CREATED = "profile.created"
#: The parts of a field a person may correct one by one.
#: The fields an answer leans on without naming a step: a change of one is kept with when it was made (`earlier`).
WHAT_IT_IS, MOST_EARLIER = ("tissue", "disease", "species"), 30
PARTS = {"design": ("unit", "units", "samples", "groups", "patients_per_group", "batches"),
         "panel": ("n", "markers", "covered", "missing", "unclear")}


def node(reader) -> dict | None:
    """The study's profile node, or None before there is one."""
    held = reader.nodes(NODE_TYPE)
    return held[0] if held else None


def _layer(held, name) -> dict:
    return dict(((held or {}).get("props") or {}).get(name) or {})


def current(reader) -> dict | None:
    """The profile in force, what a person said over what was read; None before anything was kept."""
    held = node(reader)
    if held is None:
        return None
    read, said = _layer(held, "read"), _layer(held, "said")
    out = {}
    for name in _infer.FIELDS:
        below, above = read.get(name), said.get(name)
        if above is None:
            out[name] = below or _infer.field(None, "inferred", "not read yet")
        elif name in PARTS:
            out[name] = {**above, "value": {**((below or {}).get("value") or {}), **(above["value"] or {})}}
        else:
            out[name] = dict(above)
    return out


def earlier(reader) -> list:
    """What the study was taken to be before: `[{field, value, until}]`, oldest first. What was said while it was is
    read with it (`questions.ledger`)."""
    return [dict(w) for w in ((node(reader) or {}).get("props") or {}).get("was") or ()]


def _was(props, read, said) -> list:
    """The values in force that `read` and `said` replace, added to those replaced before."""
    out = list((props or {}).get("was") or ())
    for name in WHAT_IT_IS:
        before = ((props or {}).get("said") or {}).get(name) or ((props or {}).get("read") or {}).get(name) or {}
        now = said.get(name) or read.get(name) or {}
        if before.get("value") and before["value"] != now.get("value"):
            out.append({"field": name, "value": before["value"], "until": time.time()})
    return out[-MOST_EARLIER:]


def _write(store, change, actor) -> dict:
    """One revision that changes the layers `change(read, said)` returns; none when they stay as they are."""
    def work(tx):
        held = node(tx)
        before = (_layer(held, "read"), _layer(held, "said"))
        read, said = change(dict(before[0]), dict(before[1]))
        if held is not None and (read, said) == before:
            return {"id": held["id"], "changed": False}
        was = _was((held or {}).get("props"), read, said)
        props = {"read": read, "said": said, **({"was": was} if was else {})}
        if held is None:
            made = newId("pf")
            tx.emit(CREATED, {"id": made, "type": NODE_TYPE, "title": "What the study is", "text": "", "state": "kept",
                              "by": actor, "props": props})
            return {"id": made, "changed": True}
        tx.emit("node.updated", {"id": held["id"], "fields": {"props": props}})
        return {"id": held["id"], "changed": True}

    result, revision = store.transact(f"profile:{newId('k')}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def keep(store, profile, *, by="system") -> dict:
    """Keep what was read now. What a person said stays as it is, and stays on top."""
    read = {name: profile[name] for name in _infer.FIELDS if profile.get(name)}
    return _write(store, lambda _, said: (read, said), actorOf(by))


def refresh(store, facts, samples, objective: str = "", markers=None) -> dict:
    """Read the profile again and keep it; the profile in force. The patients are counted by the unit a
    person named, and the panel read as the kind of data they said it is."""
    said = _layer(node(store), "said")
    unit, kind = ((said.get("design") or {}).get("value") or {}).get("unit"), (said.get("modality") or {}).get("value")
    given = {**(facts or {}), **({"unit": unit, "patient_column": unit, "patients": {}} if unit else {}),
             **({"modality": kind} if kind else {})}
    found = _infer.infer(given, samples, objective, markers)
    if kind:
        found["modality"] = _infer.modality(facts or {})     # what the data says, under what the person said
    keep(store, found)
    return current(store)


def set_field(store, name: str, value, by="person", *, why: str = "") -> dict:
    """A person's correction of one field: it wins over what is read from then on.

    `value` None says there is none (no disease: healthy tissue), which is not the same as not known. For `design` and
    `panel`, a dict of the parts that are wrong."""
    actor = actorOf(by)
    if actor["kind"] != "person":
        raise ActionError("needs_person", "only a person corrects what the study is")
    value = _checked(name, value)
    kept = {**_infer.field(value, "person", " ".join(str(why or "").split())[:300] or "said by a person"),
            "at": time.time()}

    def change(read, said):
        if name in PARTS and said.get(name):
            return read, {**said, name: {**kept, "value": {**(said[name]["value"] or {}), **value}}}
        return read, {**said, name: kept}

    return _write(store, change, actor)


def clear_field(store, name: str, by="person") -> dict:
    """A correction taken back: the field is what the data says again."""
    actor = actorOf(by)
    if actor["kind"] != "person":
        raise ActionError("needs_person", "only a person takes back what a person said")
    if name not in _infer.FIELDS:
        raise ActionError("invalid_input", f"a profile's field is one of {list(_infer.FIELDS)}, not {name!r}")
    return _write(store, lambda read, said: (read, {k: v for k, v in said.items() if k != name}), actor)


def _checked(name, value):
    if name not in _infer.FIELDS:
        raise ActionError("invalid_input", f"a profile's field is one of {list(_infer.FIELDS)}, not {name!r}")
    if name in PARTS:
        if not isinstance(value, dict) or not value or set(value) - set(PARTS[name]):
            raise ActionError("invalid_input", f"correct {name} by its parts: {list(PARTS[name])}")
        return dict(value)
    if name == "modality" and value not in _infer.MODALITIES:
        raise ActionError("invalid_input", f"the kind of data is one of {list(_infer.MODALITIES)}, not {value!r}")
    if value is None:
        return None
    if not isinstance(value, (str, list, tuple)):
        raise ActionError("invalid_input", f"{name} is a name, or several")
    several = [value] if isinstance(value, str) else value
    said = [text for v in several if (text := " ".join(str(v).split())[:120])]
    if not said:
        raise ActionError("invalid_input", f"{name} needs a name, or None when there is none")
    return said[0] if len(said) == 1 else said


__all__ = ["CREATED", "NODE_TYPE", "clear_field", "current", "keep", "node", "refresh", "set_field"]
