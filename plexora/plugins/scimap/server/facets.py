"""What a data setting changes, and which results it leaves outdated.

A setting made after Prepare (Edit data settings) changes one facet of the
data: which image each table value is (`images`), which columns hold the
positions (`coords`), which markers are analysed (`markers`), or how invalid
values are handled (`policy`). Each run stores the fingerprint of every facet
when it ran (`run["facets"]`). A done step whose tool reads a facet that has
changed since says "Data changed" (`state` outdated, `stale.kind` "data"),
and only that step: nothing is deleted or rerun, and setting the value back
clears the mark, because the comparison is made on every view.

A run made before facets were stored is never marked by them.
"""

from __future__ import annotations

import hashlib
import json

#: Which facets each tool's calls read. A tool absent here reads none.
SPATIAL = {"quality", "distance", "interaction", "neighborhoods", "svg", "regions", "proximity", "aggregates",
           "hotspots", "gradients", "boundary", "polarization"}
EXPRESSION = {"cluster", "umap", "pca", "markers", "expression", "gate", "celltypes",
              "region_expression", "svg", "normalize", "hotspots", "gradients", "batch"}
IMAGE_SCOPE = {"regions", "quality", "gate", "celltypes"}
ALL = ("images", "coords", "markers", "policy", "pieces")

WORDS = {
    "images": "the images were matched to the projects differently",
    "coords": "the cell positions or the pixel size changed",
    "markers": "the markers analysed changed",
    "policy": "the handling of unmeasured values changed",
    "pieces": "the tissue pieces were set differently",
}


def _print(value) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:12]


def current(document, work) -> dict:
    """`{facet: fingerprint}` of the data as it is set now."""
    from plexora.plugins.scimap.server import images

    work = work or {}
    record = document.get("working") or {}
    return {
        "images": images.build(document, work)["fingerprint"],
        "coords": _print([work.get("x_column"), work.get("y_column"), work.get("coordinates"),
                          work.get("pixel_size")]),
        "markers": _print(record.get("markers_selected")),
        "policy": _print(record.get("invalid_policy") or "leave_out"),
        # Which images hold pieces of one sample or separate samples (pieces.py): the spatial steps key on it.
        "pieces": _print(((record.get("pieces") or {}).get("answers")) or {}),
    }


def reads(tool_id) -> tuple:
    from plexora.plugins.scimap.server import registry

    entry = registry.added(tool_id)
    if entry is not None:
        return tuple(entry.reads)
    out = []
    if tool_id in IMAGE_SCOPE:
        out.append("images")
    if tool_id in SPATIAL:
        out += ["coords", "pieces"]
    if tool_id in EXPRESSION:
        out += ["markers", "policy"]
    return tuple(out)


def for_run(document, work, tool_id) -> dict:
    """The fingerprints a run of `tool_id` stores: the facets it reads."""
    now = current(document, work)
    return {k: now[k] for k in reads(tool_id)}


def changed(cell, now) -> str | None:
    """The first facet a done step read that has changed since, or None."""
    run = cell.get("run") or {}
    stored = run.get("facets")
    if run.get("status") != "done" or not isinstance(stored, dict):
        return None
    for facet in reads(cell.get("tool")):
        if facet in stored and stored[facet] != now.get(facet):
            return facet
    return None


def stale_of(facet) -> dict:
    return {"reason": f"Data changed: {WORDS.get(facet, facet)} since this ran.", "kind": "data",
            "facet": facet}


def affected(document, before, after) -> list:
    """`[{id, tool, facet}]`: the done steps a change from `before` to
    `after` (two `current` answers) would mark as Data changed."""
    out = []
    for cell in document.get("cells") or []:
        if changed(cell, before) is None and changed(cell, after) is not None:
            out.append({"id": cell["id"], "tool": cell.get("tool"), "facet": changed(cell, after)})
    return out
