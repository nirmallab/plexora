"""Patients set aside for confirmation, in a notebook: offered on the "Research this" sheet, off unless chosen.

    offer(notebook_id)                 what the sheet shows: whether it can be done, by which groups, how many patients
    choose(notebook_id, on, ...)       set them aside (a person's decision in the study's record) or bring them back
    held(notebook_id)                  the set-aside in force, or None
    confirming(notebook_id, only, expected)
                                       around one analysis: a test written down first that asks for the set-aside
                                       patients alone may read them; anything else asking for them is refused

The engine decides which patients and keeps the decision (`plexora.intelligence.record.holdout`). Here they become a
standing exclusion (`document["left_out"]`, marked `holdout`), so every exploratory step leaves them out the way it
leaves out what the person left out from now on (`agentsteps._kept_out`), and a confirming test starts from all the
data (`agentsteps._cut`). A Python step can still read every cell (known limit, as for any standing exclusion).
"""

from __future__ import annotations

import contextlib
import threading

from plexora.plugins.scimap.server.adapter import RunError

WHY = "set aside for confirmation"
_local = threading.local()


def _record(notebook_id, make=False):
    from plexora.plugins.scimap.server import notes

    return notes._held(notebook_id, make=make)  # noqa: SLF001


def _facts(notebook_id) -> dict:
    from plexora.plugins.scimap.server import door

    return door.vocabulary(notebook_id)


def _groups(facts, column) -> dict | None:
    """`{group: [patients]}` by a sample column, or None where a patient sits in two groups or a group is blank."""
    patients = facts.get("patients") or {}
    rows = facts.get("_rows") or {}
    out: dict = {}
    seen: dict = {}
    for image, patient in patients.items():
        value = str((rows.get(image) or {}).get(column) or "").strip()
        if not value:
            return None
        if seen.setdefault(patient, value) != value:
            return None
        out.setdefault(value, set()).add(patient)
    return {g: sorted(p) for g, p in out.items()} if len(out) >= 2 else None


def _candidates(notebook_id) -> tuple:
    """`(facts, {column: groups})`: the sample columns that split the patients into two to eight groups."""
    from plexora.plugins.scimap.server import designcheck, store, tools

    facts = dict(_facts(notebook_id))
    if not facts.get("patient_column"):
        return facts, {}
    rows = {str(k): v or {} for k, v in tools._sample_rows(store.load(notebook_id)).items()}  # noqa: SLF001
    facts["_rows"] = rows
    columns = sorted({c for r in rows.values() for c in r} - {facts["patient_column"], facts.get("sample_column")})
    out = {}
    for column in columns:
        if designcheck.TECHNICAL.search(str(column)):
            continue
        groups = _groups(facts, column)
        if groups and len(groups) <= designcheck.MOST_GROUPS:
            out[column] = groups
    return facts, out


def held(notebook_id) -> dict | None:
    from plexora.intelligence.record import holdout
    from plexora.plugins.scimap.server import door

    record = _record(notebook_id)
    return holdout.current(record, door.dataset_of(notebook_id)) if record is not None else None


def offer(notebook_id, group_by=None) -> dict:
    """`{can, why, on, column, group_by, per_group, held_per_group, patients, choices}` for the sheet."""
    from plexora.intelligence.record import holdout

    now = held(notebook_id)
    if now:
        return {"can": True, "why": None, "on": True, "column": now["column"], "group_by": now["group_by"],
                "per_group": {g: None for g in now["groups"]}, "held_per_group": {g: len(p) for g, p in now["groups"].items()},
                "patients": now["patients"], "choices": [now["group_by"]]}
    facts, candidates = _candidates(notebook_id)
    if not facts.get("patient_column"):
        return {"can": False, "why": "The samples do not say which patient each is from.", "on": False, "column": None,
                "group_by": None, "per_group": {}, "held_per_group": {}, "patients": [], "choices": []}
    said = {c: holdout.offer(g) for c, g in candidates.items()}
    choices = [c for c, s in said.items() if s["can"]]
    column = group_by if group_by in said else (choices[0] if choices else next(iter(said), None))
    if column is None:
        return {"can": False, "why": "No sample column splits the patients into groups.", "on": False,
                "column": facts["patient_column"], "group_by": None, "per_group": {}, "held_per_group": {},
                "patients": [], "choices": []}
    one = said[column]
    return {"can": one["can"], "why": one["why"], "on": False, "column": facts["patient_column"], "group_by": column,
            "per_group": one["per_group"], "held_per_group": one["held_per_group"], "patients": [], "choices": choices}


def choose(notebook_id, on, *, group_by=None, why=None, by=None) -> dict:
    """Set patients aside (`on`) or bring them back, a person's choice. Returns the sheet's `offer` after it."""
    from plexora.intelligence.record import holdout
    from plexora.intelligence.record.actions import ActionError
    from plexora.plugins.scimap.server import door

    if (by or {}).get("kind", "person") != "person":
        raise RunError("needs_person", "Setting patients aside is the person's to choose, on the sheet.")
    record = _record(notebook_id, make=True)
    dataset = door.dataset_of(notebook_id)
    try:
        if on:
            facts, candidates = _candidates(notebook_id)
            column = group_by or offer(notebook_id)["group_by"]
            if column not in candidates:
                raise RunError("invalid_input", "Choose the groups to set patients aside by.")
            made = holdout.choose(record, dataset=dataset, column=facts["patient_column"], group_by=column,
                                  groups=candidates[column], by={"kind": "person", "name": "user"})
            _standing(notebook_id, made["column"], made["patients"])
        else:
            holdout.release(record, dataset=dataset, why=why or "Brought back on the sheet",
                            by={"kind": "person", "name": "user"})
            _standing(notebook_id, None, [])
    except ActionError as exc:
        raise RunError("invalid_input", str(exc)) from None
    return offer(notebook_id)


def _standing(notebook_id, column, patients) -> None:
    """The set-aside as a standing exclusion: new steps start without those patients."""
    from plexora.plugins.scimap.server import agentsteps, notebooks, store

    def change(doc):
        kept = [e for e in doc.get("left_out") or [] if not e.get("holdout")]
        doc["left_out"] = kept + ([{"column": column, "values": list(patients), "why": WHY, "by": "person",
                                    "holdout": True}] if column and patients else [])
        doc["data_current"] = notebooks.MAIN

    store.mutate(notebook_id, change)
    standing = agentsteps.left_out(store.load(notebook_id))
    if standing:
        first = standing[0]
        agentsteps.analyze(notebook_id, "subset", only={first["column"]: {"not": first["values"]}},
                           by={"kind": "person"})


def is_confirming() -> bool:
    return bool(getattr(_local, "confirming", False))


@contextlib.contextmanager
def confirming(notebook_id, only, expected):
    """Around one analysis. A call that asks for set-aside patients alone runs on them only when it carries a test
    written down before it runs (`expected` with hypotheses); without one it is refused, with how."""
    from plexora.intelligence.record import holdout

    now = held(notebook_id) if isinstance(only, dict) else None
    if not holdout.confirms(now, only):
        yield False
        return
    if not (expected is not None and getattr(expected, "ids", None)):
        raise RunError("invalid_input", f"{', '.join(now['patients'][:5])} and the other patients were {WHY}: only a "
                                        "test written down first reads them. Give the question and what is expected, "
                                        f'with only={{"{now["column"]}": [those patients]}}.')
    before = is_confirming()
    _local.confirming = True
    try:
        yield True
    finally:
        _local.confirming = before


__all__ = ["WHY", "choose", "confirming", "held", "is_confirming", "offer"]
