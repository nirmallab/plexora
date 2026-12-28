"""What a project remembers about contributing: whether it is on, whether the
project is clinical, and what was sent.

Kept in the project's own database (`api.store(name, "contribution")`), except
the clinical mark. That one is in the project's record, so an exported or copied
project keeps it; the switch is tied to the device and the terms it was turned
on under, so a copy does not carry it.
"""

from __future__ import annotations

import json
import time

from plexora import _process_lock
from plexora.contribution import permission

STORE = "contribution"
#: The project record's key (server/models/project.py keeps unknown keys).
CLINICAL_KEY = "clinicalData"


def _store(name):
    from plexora import api

    return api.store(name, STORE)


def _load(name) -> dict:
    blob = _store(name).get_state()
    held = json.loads(bytes(blob).decode("utf-8")) if blob else {}
    return {"enabled": held.get("enabled"), "sent": list(held.get("sent") or [])}


class _Edit:
    def __init__(self, name):
        self.name = name
        self.lock = _process_lock.lock_for(
            (STORE, name), lambda: _store(name).directory() / "contribution.lock")

    def __enter__(self):
        self.lock.__enter__()
        try:
            self.held = _load(self.name)
        except BaseException:
            self.lock.__exit__(None, None, None)
            raise
        return self.held

    def __exit__(self, kind, value, trace):
        try:
            if kind is None:
                _store(self.name).put_state(json.dumps(self.held).encode("utf-8"))
        finally:
            self.lock.__exit__(None, None, None)
        return False


# -- the clinical mark ---------------------------------------------------------


def clinical(project) -> bool:
    return bool(project.extra.get(CLINICAL_KEY))


def set_clinical(name, marked: bool):
    """Mark the project, or take the mark off. Marking also turns contribution off."""
    from plexora.server.models.project import Project

    def change(project):
        extra = {k: v for k, v in project.extra.items() if k != CLINICAL_KEY}
        if marked:
            extra[CLINICAL_KEY] = True
        return project.patch(extra=extra)

    if marked:
        set_enabled(name, None)
    return Project.mutate(name, change)


# -- the switch ------------------------------------------------------------------


def enabled(name, terms) -> bool:
    held = _load(name)["enabled"]
    return bool(terms and isinstance(held, dict) and held.get("terms") == terms
                and held.get("device") == permission.device())


def set_enabled(name, terms: str | None) -> None:
    """On under these terms for this device, or off (None)."""
    if terms is None and not _load(name)["enabled"]:
        return
    with _Edit(name) as held:
        held["enabled"] = ({"terms": terms, "device": permission.device(), "at": int(time.time())}
                           if terms else None)


# -- what was sent -----------------------------------------------------------------


def sent(name) -> list:
    """Every contribution made from this project, newest first."""
    return sorted(_load(name)["sent"], key=lambda e: e.get("at") or 0, reverse=True)


def withdrawable(name) -> list:
    """The contributions the service may still hold."""
    return [e for e in sent(name) if e.get("status") != "withdrawn"]


def places(name) -> list:
    """Where the crops already given were cut, `[x, y, side]`; kept here only,
    so a later contribution cannot fill in the gaps between them."""
    return [p for entry in _load(name)["sent"] if entry.get("status") != "withdrawn"
            for p in entry.get("places") or []]


def note(name, entry: dict) -> None:
    """Add one contribution, or update the one with its id."""
    with _Edit(name) as held:
        for item in held["sent"]:
            if item.get("id") == entry["id"]:
                item.update(entry)
                return
        held["sent"].append(dict(entry))


def forget(name, contribution_id) -> None:
    with _Edit(name) as held:
        held["sent"] = [e for e in held["sent"] if e.get("id") != contribution_id]
