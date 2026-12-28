"""Gates follow the log1p switch.

A gate is stored as two numbers on the scale the project reads its table on
(`model.gate_rows`), and nothing beside them says which scale that was. The
switch beside the matrix picker applies plain log1p to the matrix as it is
read (the adapters' `_finish_features`), so turning it on or off moves every
cell's value by a known, monotone function -- and a gate moved by the same
function cuts exactly the cells it cut before. Left alone, a gate set on raw
counts (say 999) is read as a log value after the switch, and every cell
reads positive.

So when the switch changes and the matrix does not, every number gating keeps
on a marker's scale is converted in one write: the gate list, the
provenance thresholds (what an agent wrote, the locked value, a proposal),
and the kept versions. Only the markers': log1p is applied to the marker
columns alone, so a gate on Area or another measured column stays in its own
units (2026-12-14: Area's 0-65536 range read 0-11 after the switch). A new
matrix is a different set of numbers with no known relation to the old one;
those gates are left as they are.

Each endpoint is rounded up, never down, between the float64 and the float32
answers: the adapters log1p in float32 (AnnData) or float64 (CSV), and a
gate at the column's maximum must stay at or above the maximum after the
move, or the brightest cell would drop out of `low < v <= high`. A marker
left at its full range still reads as ungated: `model._at_edge` allows for
that rounding.
"""

from __future__ import annotations

import math
import pickle

import numpy as np
import polars as pl

#: The provenance fields that hold a threshold on the table's scale.
PROVENANCE_VALUES = ("value_low", "value_high", "written_low", "written_high",
                     "gmm_proposal", "proposed_low")


class NotConvertible(ValueError):
    """A stored number the switch's transform cannot take (log1p at or below -1)."""


def move(value, to_log):
    """`value` on the other side of log1p: log1p when `to_log`, expm1 when not.
    None stays None; raises `NotConvertible` for a value with no image."""
    if value is None:
        return None
    x = float(value)
    if math.isnan(x):
        return x
    if math.isinf(x):
        if to_log and x < 0:
            raise NotConvertible(f"{x} has no log1p")
        return x
    with np.errstate(all="ignore"):
        if to_log:
            if x <= -1.0:
                raise NotConvertible(f"{x:g} is at or below -1, where log1p is not defined")
            wide, narrow = math.log1p(x), float(np.log1p(np.float32(x)))
        else:
            try:
                wide = math.expm1(x)
            except OverflowError:
                raise NotConvertible(f"expm1({x:g}) overflows") from None
            narrow = float(np.expm1(np.float32(x)))
    finite = [v for v in (wide, narrow) if math.isfinite(v)]
    if not finite:
        raise NotConvertible(f"{x:g} has no finite image")
    return max(finite)


def _moved_rows(rows, to_log, logged):
    out = []
    for row in rows:
        if not isinstance(row, dict) or not logged(row.get("channel")):
            out.append(row)
            continue
        row = dict(row)
        for key in ("gate_start", "gate_end"):
            if row.get(key) is not None:
                row[key] = move(row[key], to_log)
        out.append(row)
    return out


def _moved_provenance(prov, to_log, logged):
    out = {}
    for marker, row in prov.items():
        row = dict(row)
        if not logged(marker):
            out[marker] = row
            continue
        for key in PROVENANCE_VALUES:
            if row.get(key) is not None:
                row[key] = move(row[key], to_log)
        original = (row.get("detail") or {}).get("original")
        if isinstance(original, dict):
            row["detail"] = {**row["detail"], "original": {
                **original, "low": move(original.get("low"), to_log),
                "high": move(original.get("high"), to_log)}}
        out[marker] = row
    return out


def _moved_versions(frame, to_log, logged):
    if frame is None or frame.height == 0:
        return None
    markers = frame["marker"].to_list() if "marker" in frame.columns else [None] * frame.height
    lows = [move(v, to_log) if logged(m) else v for m, v in zip(markers, frame["low"].to_list())]
    highs = [move(v, to_log) if logged(m) else v for m, v in zip(markers, frame["high"].to_list())]
    return frame.with_columns(pl.Series("low", lows, dtype=pl.Float64),
                              pl.Series("high", highs, dtype=pl.Float64))


def convert(name, to_log) -> dict:
    """Move every threshold gating keeps for project `name` across log1p.

    All or nothing: every number is converted before anything is written, and
    one that cannot be (`NotConvertible`) leaves the project as it was.
    Returns `{converted: n markers, revision}`, `{converted: 0}` when nothing
    is stored, or `{converted: 0, reason}`."""
    from plexora.plugins.gating.server import model, provenance
    from plexora.server.utils import safe_pickle

    store = model._store(name)
    with model._lock_for(name), provenance._lock(name):
        blob = store.get_state()
        rows = (safe_pickle.loads(blob) or []) if blob else []
        prov = provenance.read(name)
        versions = store.get_table(model.VERSIONS_TABLE)
        if not rows and not prov and (versions is None or versions.height == 0):
            return {"converted": 0}
        logged = _logged(name)
        try:
            new_rows = _moved_rows(rows, to_log, logged)
            new_prov = _moved_provenance(prov, to_log, logged)
            new_versions = _moved_versions(versions, to_log, logged)
        except NotConvertible as exc:
            return {"converted": 0, "reason": str(exc)}
        if rows:
            store.put_state(pickle.dumps(new_rows, protocol=4))
        if prov:
            provenance._write(name, new_prov)
        if new_versions is not None:
            store.put_table(model.VERSIONS_TABLE, new_versions)
        revision = model.remember(name, store.get_state())
    from plexora import decisions

    decisions.convert(name, "gate", lambda value: move(value, to_log), logged)
    return {"converted": sum(1 for r in new_rows if isinstance(r, dict) and logged(r.get("channel"))
                             and r.get("gate_start") is not None),
            "revision": revision}


#: Measured columns the viewer gates beside the markers, never log1p'd: used
#: when the project's marker list cannot be read.
_NOT_MARKERS = frozenset({"Area"})


def _logged(name):
    """Whether the log1p switch moves a column of project `name`: its markers
    (the feature columns the adapters log1p), never a measured column."""
    from plexora.server.models.project import Project

    project = Project.find(name)
    markers = frozenset(project.columns.markers) if project is not None and project.columns else frozenset()
    if markers:
        return lambda column: column in markers
    return lambda column: column not in _NOT_MARKERS


def on_expression_change(project, before, after):
    """`Plugin.expression_change_factory`'s hook: convert when only the
    switch changed; say so, and leave the gates, when the matrix did."""
    from plexora import api
    from plexora.plugins.gating.server.model import PLUGIN_NAME

    if before.get("features_layer") != after.get("features_layer"):
        return {"converted": 0,
                "reason": f"the matrix changed ({before.get('features_layer')} to "
                          f"{after.get('features_layer')}); its gates were left as set"}
    to_log = bool(after.get("features_log"))
    if bool(before.get("features_log")) == to_log:
        return None
    done = convert(project, to_log)
    if done.get("revision"):
        # Open tabs read the list again: what they hold is on the old scale.
        api.notify_viewers(project, PLUGIN_NAME, "gating.saved", {"revision": done["revision"]})
    return done
