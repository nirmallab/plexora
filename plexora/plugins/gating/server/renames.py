"""Gates follow a rename of the table's markers.

Gating keeps everything by marker name: the gate list (`model.gate_rows`, one
row per `channel`), how each gate was made (`provenance`, one row per
`marker`) and the kept versions (`model.VERSIONS_TABLE`, a `marker` column).
When the markers of the cell table are renamed in the file
(`plexora.server.models.marker_names`), a gate left under the old name
belongs to a marker that no longer exists, and the renamed marker reads as
never gated. So all three move in one write, under the same locks the log1p
conversion takes (`rescale.convert`).

The gates written into the file itself (`uns["gates"]` and its versions) are
moved by the rename of the file, which renames every marker-keyed `uns` table.
"""

from __future__ import annotations

import pickle

import polars as pl


def _moved_rows(rows, renames):
    out, moved = [], 0
    for row in rows:
        if isinstance(row, dict) and row.get("channel") in renames:
            row = {**row, "channel": renames[row["channel"]]}
            moved += 1
        out.append(row)
    return out, moved


def _moved_provenance(prov, renames):
    out = {}
    for marker, row in prov.items():
        new = renames.get(marker, marker)
        out[new] = {**row, "marker": new}
    return out


def _moved_versions(frame, renames):
    if frame is None or frame.height == 0 or "marker" not in frame.columns:
        return None
    if not frame["marker"].is_in(list(renames)).any():
        return None
    return frame.with_columns(pl.col("marker").replace(renames))


def rename(name, renames) -> dict:
    """Move every gate project `name` keeps from the old marker names to the
    new ones. Returns `{moved: n gate rows, revision}`, or `{moved: 0}` when
    nothing is stored under an old name."""
    from plexora.plugins.gating.server import model, provenance

    renames = {str(k): str(v) for k, v in (renames or {}).items() if str(k) != str(v)}
    if not renames:
        return {"moved": 0}
    store = model._store(name)
    with model._lock_for(name), provenance._lock(name):
        blob = store.get_state()
        from plexora.server.utils import safe_pickle

        rows = (safe_pickle.loads(blob) or []) if blob else []
        prov = provenance.read(name)
        versions = store.get_table(model.VERSIONS_TABLE)
        new_rows, moved = _moved_rows(rows, renames)
        touched_prov = any(marker in renames for marker in prov)
        new_versions = _moved_versions(versions, renames)
        if not moved and not touched_prov and new_versions is None:
            return {"moved": 0}
        if moved:
            store.put_state(pickle.dumps(new_rows, protocol=4))
        if touched_prov:
            provenance._write(name, _moved_provenance(prov, renames))
        if new_versions is not None:
            store.put_table(model.VERSIONS_TABLE, new_versions)
        revision = model.remember(name, store.get_state()) if store.get_state() else None
    from plexora import decisions

    decisions.rename(name, renames, ("gate", "classifier"))
    return {"moved": moved, "revision": revision}


def on_markers_renamed(project, renames):
    """`Plugin.markers_renamed_factory`'s hook: move the gates, and tell the
    open tabs to read the list again."""
    from plexora import api
    from plexora.plugins.gating.server.model import PLUGIN_NAME

    done = rename(project, renames)
    if done.get("revision"):
        api.notify_viewers(project, PLUGIN_NAME, "gating.saved", {"revision": done["revision"]})
    return done if done.get("moved") or done.get("revision") else None
