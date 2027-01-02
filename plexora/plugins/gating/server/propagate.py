"""Propagate gates: a dataset's latest gate for a marker, carried to the images not gated yet.

Gating a cohort image by image, the gate set on one image is the best start on the next (owner, 2026-12-14):
gate CD3 on image 1, open image 2 and image 1's gate is there to fine-tune; back on image 1, its own gate
stands; open image 4 and the gate it starts from is image 2's, the latest one set. On by default, one switch
per dataset under the gate's graph (the panel's "Propagate gates").

Two records, both small JSON files:

- The dataset's (`<data root>/.gating/propagate/<dataset id>.json`): the switch, and for each marker the
  latest gate a person set on any of its images -- written when the panel saves a changed gate
  (`note_saved`), with the scale it was set on (the matrix and the log1p switch) and whether each end was
  the column's own edge, so a gate open at the top stays open at the top on an image whose values reach
  higher.
  A gate cleared on any of its images is the latest of none: it is taken out, and noted as `cleared`.
- Each image's (gating's own store, `propagation.json`): the gates propagation put there (`carried`), and
  the markers a person settled here by clearing a gate (`own`).

Clearing reaches as far as carrying did (owner, 2027-01-02: a gate cleared was still on the next image): an
image that holds the cleared gate only because propagation put it there loses it when it is next opened. A gate
set by hand on another image stays.

What propagates onto an image is never a gate it already has of its own: only a marker at its full range,
or one still holding the gate propagation put there, takes the dataset's latest. A gate a person set, an
automatic or an agent's gate (provenance), a file's or the notebook's is the image's and stays. Nothing
crosses scales: an image read on another matrix or the other side of log1p is left as it is.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone

log = logging.getLogger(__name__)

_LOCK = threading.RLock()
_FILE = "propagation.json"


# -- where -----------------------------------------------------------------------------------------------


def dataset_of(name):
    """The dataset holding project `name`, or None."""
    from plexora.server.models import datasets as registry

    try:
        return registry.membership().get(name)
    except Exception:  # noqa: BLE001 -- no registry: no dataset
        return None


def _dataset_path(dataset_id):
    from plexora import paths

    return paths.data_root() / ".gating" / "propagate" / f"{dataset_id}.json"


def _image_path(name):
    from plexora import api
    from plexora.plugins.gating.server.model import PLUGIN_NAME

    return api.store(name, PLUGIN_NAME).directory() / _FILE


def _read(path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        return {}


def _write(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    part.replace(path)


# -- the switch ------------------------------------------------------------------------------------------


def settings(name) -> dict:
    """`{in_dataset, enabled}` for project `name`: the switch is its dataset's, on by default."""
    dataset = dataset_of(name)
    if dataset is None:
        return {"in_dataset": False, "enabled": False}
    record = _read(_dataset_path(dataset.id))
    return {"in_dataset": True, "enabled": bool(record.get("enabled", True))}


def set_enabled(name, enabled) -> dict:
    """Switch propagation on or off for project `name`'s dataset. Returns `settings`."""
    dataset = dataset_of(name)
    if dataset is not None:
        with _LOCK:
            path = _dataset_path(dataset.id)
            record = _read(path)
            record["enabled"] = bool(enabled)
            _write(path, record)
    return settings(name)


# -- scale and edges -------------------------------------------------------------------------------------


def _scale(name) -> str | None:
    """The scale project `name` reads its markers on: its matrix and its log1p switch."""
    from plexora.server.models.project import Project

    project = Project.find(name)
    if project is None:
        return None
    return f"{project.feature_source}|{'log1p' if project.log_transformed else 'as stored'}"


def _edges(ds) -> dict:
    """`{marker: (min, max)}` of project data `ds`."""
    from plexora.plugins.gating.server import model

    description = model._description(ds)
    return {m: ((description.get(m) or {}).get("min"), (description.get(m) or {}).get("max"))
            for m in ds.table.markers}


def _gated(row, edge) -> bool:
    from plexora.plugins.gating.server import model

    low, high = (row or {}).get("gate_start"), (row or {}).get("gate_end")
    if low is None or high is None:
        return False
    return not (model._at_edge(low, edge[0]) and model._at_edge(high, edge[1]))


# -- a person's gates ------------------------------------------------------------------------------------


def note_saved(name, before, after) -> list:
    """After the panel saved project `name`'s list (`before` and `after`: the stored rows), take each gate
    a person changed as this image's own and, when it is a gate, as its dataset's latest. Returns the
    markers taken. Never raises: propagation is an aid, and a save stands without it."""
    try:
        return _note_saved(name, before, after)
    except Exception:  # noqa: BLE001
        log.warning("the gates saved on %s were not noted for propagation", name, exc_info=True)
        return []


def _rows(rows) -> dict:
    return {r.get("channel"): r for r in (rows or []) if isinstance(r, dict) and r.get("channel")}


def _same(a, b) -> bool:
    return (a or {}).get("gate_start") == (b or {}).get("gate_start") \
        and (a or {}).get("gate_end") == (b or {}).get("gate_end")


def _note_saved(name, before, after) -> list:
    from plexora import api

    was, now = _rows(before), _rows(after)
    ds = api.project_data(name)
    edges = _edges(ds)
    touched = []
    for marker, row in now.items():
        if marker not in edges:
            continue
        old = was.get(marker)
        if old is None:
            # A row seeded at full range (the panel's first save of its defaults) is nobody's choice.
            if _gated(row, edges[marker]):
                touched.append(marker)
        elif not _same(old, row):
            touched.append(marker)
    if touched:
        mark_own(name, touched, now=now, edges=edges)
    return touched


def mark_own(name, markers, *, now=None, edges=None) -> None:
    """Markers of project `name` a person settled: no longer carried here, and each one gated becomes the
    dataset's latest for its marker. One cleared is the dataset's latest no more, whichever image it was set on.
    `now`/`edges`: the stored rows and the columns' edges, when known (a gate cleared needs neither)."""
    dataset = dataset_of(name)
    scale = _scale(name)
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _LOCK:
        mine_path = _image_path(name)
        mine = _read(mine_path)
        carried = dict(mine.get("carried") or {})
        own = set(mine.get("own") or [])
        latest, gone = {}, []
        for marker in markers:
            carried.pop(marker, None)
            row = (now or {}).get(marker)
            edge = (edges or {}).get(marker)
            if row is not None and edge is not None and _gated(row, edge):
                own.discard(marker)          # gated here: the gate itself says it is this image's
                low, high = float(row["gate_start"]), float(row["gate_end"])
                latest[marker] = {"low": low, "high": high, "project": name, "scale": scale, "at": at,
                                  "low_at_edge": bool(edge[0] is not None and _at(low, edge[0])),
                                  "high_at_edge": bool(edge[1] is not None and _at(high, edge[1]))}
            else:
                own.add(marker)              # cleared here: stays clear, never filled again
                gone.append(marker)
        _write(mine_path, {"carried": carried, "own": sorted(own)})
        if dataset is not None and (latest or gone):
            path = _dataset_path(dataset.id)
            record = _read(path)
            held, cleared = record.setdefault("markers", {}), record.setdefault("cleared", {})
            held.update(latest)
            for marker in latest:
                cleared.pop(marker, None)
            for marker in gone:
                held.pop(marker, None)
                cleared[marker] = at
            _write(path, record)


def _at(value, edge) -> bool:
    from plexora.plugins.gating.server import model

    return model._at_edge(value, edge)


# -- carrying them -----------------------------------------------------------------------------------------


def propagate(name) -> dict:
    """Put its dataset's latest gates on project `name`, where it has none of its own. Returns `{marker:
    the project the gate was set on}` for each gate put there; `{}` when the switch is off or there is
    nothing to carry. Never raises."""
    try:
        return _propagate(name)
    except Exception:  # noqa: BLE001
        log.warning("gates were not propagated to %s", name, exc_info=True)
        return {}


def _propagate(name) -> dict:
    from plexora import api
    from plexora.plugins.gating.server import model, provenance

    dataset = dataset_of(name)
    if dataset is None:
        return {}
    record = _read(_dataset_path(dataset.id))
    if not record.get("enabled", True) or not (record.get("markers") or record.get("cleared")):
        return {}
    scale = _scale(name)
    ds = api.project_data(name)
    edges = _edges(ds)
    rows = _rows(model.gate_rows(ds))
    by_agent = set(provenance.read(name))
    mine = _read(_image_path(name))
    carried = dict(mine.get("carried") or {})
    own = set(mine.get("own") or [])
    applied, put = {}, {}
    dropped = _drop_cleared(name, ds, record, rows, carried)
    # Not under _LOCK: set_gate takes gating's own lock, and the save route holds that one while it notes.
    for marker, latest in (record.get("markers") or {}).items():
        if latest.get("project") == name or marker in own or marker in by_agent or marker not in edges:
            continue
        if latest.get("scale") != scale:
            continue
        row, edge = rows.get(marker), edges[marker]
        was_carried = carried.get(marker)
        if _gated(row, edge) and not (was_carried and _same(row, {"gate_start": was_carried["low"],
                                                                  "gate_end": was_carried["high"]})):
            continue                         # its own gate, however it got there
        low = edge[0] if latest.get("low_at_edge") and edge[0] is not None else latest["low"]
        high = edge[1] if latest.get("high_at_edge") and edge[1] is not None else latest["high"]
        if low is None or high is None or float(low) >= float(high):
            continue
        if row is not None and _same(row, {"gate_start": float(low), "gate_end": float(high)}):
            continue
        try:
            # A gate saved here since `rows` was read is the person's: looked at again under the gates' own
            # lock, so none lands between the look and the write.
            with model._lock_for(name):
                stands = _rows(model.gate_rows(ds)).get(marker)
                if (_gated(stands, edge) and not _same(stands, row)) \
                        or marker in (_read(_image_path(name)).get("own") or []):
                    continue
                model.set_gate(ds, marker, low, high)
        except (model.GateLocked, KeyError, ValueError):
            continue
        put[marker] = {"low": float(low), "high": float(high), "from": latest.get("project")}
        applied[marker] = latest.get("project")
    if put or dropped:
        with _LOCK:
            path = _image_path(name)
            now = _read(path)
            carried = {**{m: g for m, g in (now.get("carried") or {}).items() if m not in dropped}, **put}
            _write(path, {"carried": carried, "own": list(now.get("own") or [])})
    return applied


def _drop_cleared(name, ds, record, rows, carried) -> set:
    """Take off project `name` the gates propagation put there that were cleared on another image since, as
    long as nobody touched them here. Returns the markers; a locked one is kept (`model.clear_gates`)."""
    from plexora.plugins.gating.server import model

    def untouched(marker, held):
        was = carried[marker]
        return _same(held.get(marker), {"gate_start": was["low"], "gate_end": was["high"]})

    gone = [m for m in (record.get("cleared") or {})
            if m in carried and m in ds.table.markers and untouched(m, rows)]
    if not gone:
        return set()
    with model._lock_for(name):
        now = _rows(model.gate_rows(ds))
        cleared, _kept = model.clear_gates(ds, [m for m in gone if untouched(m, now)])
    return set(cleared)
