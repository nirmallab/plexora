"""View data: the AnnData of a notebook's data object, as a structure to browse.

Read-only, through SCIMAP Pro (`io.describeData` for the structure, which
reads no data arrays; `io.readWindow` for a bounded window of one block),
with a handle per request. While a step writes the file the answer is
"busy", never a half-written read.

Plexora adds what only it knows: which step made each column, layer or
embedding, and which columns play a role (the image, the positions, the
cell id).
"""

from __future__ import annotations

from plexora.plugins.scimap.server.adapter import RunError, stream_mode

#: The most rows or columns one window returns.
MAX_ROWS = 500
MAX_COLS = 200


def _work(document, data_id):
    from plexora.plugins.scimap.server import notebooks

    work = notebooks.work_of(document, data_id)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first." if not data_id or data_id == "main"
                       else "This data's file is missing.")
    return work


def _sm():
    from plexora.plugins.scimap.server import install
    from plexora.plugins.scimap.server.adapter import scimappro

    if not (install.has_function("io.describeData") and install.has_function("io.readWindow")):
        raise RunError("not_available", "View data needs SCIMAP Pro 0.1.31 or newer (io.describeData).")
    return scimappro()


class _read:
    """A short wait for a run's write, then "busy"."""

    def __init__(self, path):
        from plexora.plugins.scimap.server import working

        self._inner = working.reading(path, timeout=2.0)

    def __enter__(self):
        try:
            self._inner.__enter__()
        except TimeoutError as exc:
            raise RunError("busy", "A step is writing this data; it opens again when the step finishes.") from exc
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)


def _made_by(document) -> dict:
    """`{"obs:col" | "layers:x" | "obsm:x" | ...: step name}` from the steps' runs."""
    from plexora.plugins.scimap.server import tools

    out = {}
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        if run.get("status") != "done":
            continue
        name = tools.TOOLS.get(cell.get("tool"), {}).get("name", cell.get("tool"))
        eff = run.get("effective") or {}
        for spec in list(run.get("outputs") or []) + list(eff.get("writes_columns") or []):
            out.setdefault(str(spec), name)
        if eff.get("label"):
            out.setdefault(f"obs:{eff['label']}", name)
        for step in (eff.get("before") or []) + (eff.get("after") or []):
            for spec in step.get("writes") or []:
                out.setdefault(str(spec), name)
    return out


def structure(document, data_id=None) -> dict:
    work = _work(document, data_id)
    sm = _sm()
    with _read(work["path"]):
        found = sm.io.describeData(str(work["path"]), verbose=False, streamData=stream_mode())
    made = _made_by(document)
    roles = {work.get("image_column"): "image", work.get("x_column"): "x", work.get("y_column"): "y",
             work.get("cell_column"): "cell id"}
    for block in ("obs", "var"):
        for column in (found.get(block) or {}).get("columns") or []:
            name = column.get("name")
            if block == "obs" and name in roles:
                column["role"] = roles[name]
            if f"{block}:{name}" in made:
                column["made_by"] = made[f"{block}:{name}"]
    for block in ("layers", "obsm", "obsp", "varm"):
        entries = found.get(block)
        items = entries.items() if isinstance(entries, dict) else ((e.get("name"), e) for e in entries or [])
        for name, entry in items:
            if isinstance(entry, dict) and f"{block}:{name}" in made:
                entry["made_by"] = made[f"{block}:{name}"]
    for entry in found.get("uns") or []:
        if isinstance(entry, dict) and f"uns:{entry.get('key')}" in made:
            entry["made_by"] = made[f"uns:{entry.get('key')}"]
    # uns as a tree keyed by name, the way the sheet walks it.
    if isinstance(found.get("uns"), list):
        found["uns"] = {"children": {str(e.get("key")): e for e in found["uns"] if isinstance(e, dict)}}
    return {"data_id": data_id or "main", "name": work.get("data_name") or "All cells", "structure": found}


def window(document, data_id, block, *, start=0, stop=100, columns=None, search=None, sort=None,
           descending=False, path=None) -> dict:
    work = _work(document, data_id)
    sm = _sm()
    start = max(0, int(start or 0))
    stop = max(start, min(int(stop or start + 100), start + MAX_ROWS))
    if isinstance(columns, list):
        columns = [str(c) for c in columns][:MAX_COLS]
    elif isinstance(columns, dict):
        lo = max(0, int(columns.get("start") or 0))
        columns = (lo, min(int(columns.get("stop") or lo + 50), lo + MAX_COLS))
    with _read(work["path"]):
        out = sm.io.readWindow(str(work["path"]), str(block), rows=(start, stop), columns=columns,
                               search=(str(search) if search else None), sort=(str(sort) if sort else None),
                               descending=bool(descending), path=path, verbose=False,
                               streamData=stream_mode())
    if isinstance(out, dict) and "values" in out and "rows" not in out and block != "uns":
        out["rows"] = out["values"]  # rows x columns, as the table reads it
    return {"data_id": data_id or "main", "block": block, "window": out}


def column(document, data_id, name) -> dict:
    """Exact statistics of one obs column, on demand."""
    import numpy as np
    from scimappro._store import openTable

    work = _work(document, data_id)
    with _read(work["path"]):
        table = openTable(str(work["path"]), path="")
        try:
            if not table.hasObs(name):
                raise RunError("invalid_input", f"The data has no column {name}.")
            values = np.asarray(table.obsValues(name))
        finally:
            table.close()
    if values.dtype.kind in "fiu":
        finite = values[np.isfinite(values)] if values.dtype.kind == "f" else values
        if not finite.size:
            return {"name": name, "kind": "number", "n": int(values.size), "missing": int(values.size)}
        counts, edges = np.histogram(finite, bins=30)
        return {"name": name, "kind": "number", "n": int(values.size), "missing": int(values.size - finite.size),
                "min": float(finite.min()), "max": float(finite.max()), "mean": float(finite.mean()),
                "median": float(np.median(finite)), "histogram": {"counts": counts.tolist(), "edges": edges.tolist()}}
    labels, counts = np.unique(values.astype(str), return_counts=True)
    order = np.argsort(-counts)[:50]
    return {"name": name, "kind": "category", "n": int(values.size), "groups": int(labels.size),
            "top": [{"value": str(labels[i]), "count": int(counts[i])} for i in order]}
