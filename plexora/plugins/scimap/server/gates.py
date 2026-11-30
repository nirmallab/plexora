"""What the notebook needs to know about the gates set in Plexora's gating.

The gates themselves reach the working file through SCIMAP Pro: Cell types
from gates calls `hl.syncFromViewer(what="gates")`, which reads them out of
this Plexora and writes `uns["gates"]` for `pp.rescale`. Nothing here reads
or converts cell values. This module only answers, from the gating plugin's
store, the questions the page asks before a run:

* whether any gates are set (the sidebar's availability);
* which markers have a stored gate in which project (the rules editor, and a
  refusal naming the marker before anything runs);
* which project each image of the working file is, and the scale its gates
  are on: Plexora stores a gate on the scale it read the table on, log1p when
  the project's log switch is on, so `pp.rescale` is told `log=` to match;
* one revision of every project's gates, so a result can say it is outdated.
"""

from __future__ import annotations

import hashlib
import json


def _projects(document) -> list:
    return [str(p) for p in ((document.get("context") or {}).get("projects") or [])]


def _rows_of(project):
    """`(rows, logged, revision)` for one project, read from the store only."""
    from plexora import api
    from plexora.plugins.gating.server import model

    ds = api.project_data(project)
    # Only gates narrowed from the marker's full range: a row the panel seeded
    # by visiting a marker is not a gate (`model.active_gates`).
    rows = [{"channel": marker} for marker in model.active_gates(ds)]
    logged = bool(getattr(ds.project, "log_transformed", False))
    return rows, logged, model.revision(ds)


def any_set(document) -> bool:
    """Whether any project of the notebook has stored gates."""
    for project in _projects(document):
        try:
            rows, _logged, _rev = _rows_of(project)
        except Exception:  # noqa: BLE001 -- a project that cannot be read has none
            continue
        if rows:
            return True
    return False


def sources(document, work) -> dict:
    """`{projects: {image: project}, gated: {image: set(markers)}, logged}`.

    An image of the working file is a project (Prepare names it so). Refuses
    a dataset whose projects mix log switches: one `pp.rescale` call reads its
    gates on one scale."""
    from plexora.plugins.scimap.server import images as _images

    mapping = _images.table_scope(document, work)
    out = {"projects": {}, "gated": {}, "logged": None}
    flags = set()
    for image, project in mapping.items():
        try:
            rows, logged, _rev = _rows_of(project)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Could not read the gates of {project}: {exc}") from exc
        out["projects"][image] = project
        out["gated"][image] = {str(r.get("channel")) for r in rows if r.get("channel")}
        flags.add(logged)
    if len(flags) > 1:
        raise ValueError("The projects of this dataset were gated on different scales "
                         "(some with the log switch on); gate them on one scale first.")
    out["logged"] = bool(flags.pop()) if flags else False
    return out


def qc_images(document, work, skipped=None) -> tuple:
    """`({image: project}, revision)`: the images of the working file whose
    project has an active QC result in Plexora (the ones
    `hl.syncFromViewer(what="qc")` has something to bring back for), and one
    revision of those results, so a rerun after the QC changed is not answered
    from a kept version. Read from the QC plugin's store only.

    QC regions sit on a project's image, so each project brings them back to
    the one image value that image shows (`images.image_scope`). A project
    with active QC whose image cannot be told is appended to `skipped`
    (`{project, why}`) rather than left out silently."""
    try:
        from plexora.plugins.qc.server import results
    except ImportError:
        return {}, None
    from plexora.plugins.scimap.server import images as _images

    mapping = _images.build(document, work)
    out, prints = {}, []
    for project, info in mapping["projects"].items():
        try:
            active = results.active(results.load(project))
        except Exception:  # noqa: BLE001 -- unreadable QC is no QC to bring back
            continue
        if active is None:
            continue
        image = info.get("primary")
        if image is None:
            if skipped is not None and info.get("values"):
                skipped.append({"project": project,
                                "why": f"{project} holds several images in the table; choose which "
                                       "one its image shows in Edit data settings."})
            continue
        out[image] = project
        prints.append(f"{image}:{json.dumps(active, sort_keys=True, default=str)}")
    revision = hashlib.sha1("\n".join(prints).encode()).hexdigest()[:16] if prints else None
    return out, revision


def missing(source_of, markers) -> list:
    """`[(marker, image)]` with no stored gate."""
    return [(m, image) for m in markers for image, have in source_of["gated"].items() if m not in have]


def revision(document) -> str:
    """One digest of every project's stored gates (store only)."""
    revisions = []
    for project in _projects(document):
        try:
            _rows, _logged, rev = _rows_of(project)
        except Exception:  # noqa: BLE001
            rev = "?"
        revisions.append(f"{project}:{rev}")
    return hashlib.sha1("|".join(revisions).encode()).hexdigest()[:16]


def thresholds(document, markers=None) -> dict:
    """`{project: {marker: [low, high]}}`: the stored gates as they are now
    (store only), kept with a Cell types run so it says which thresholds
    named its cells, after the gates have moved on (proposal A6)."""
    from plexora import api
    from plexora.plugins.gating.server import model

    wanted = set(markers) if markers is not None else None
    out = {}
    for project in _projects(document):
        try:
            active = model.active_gates(api.project_data(project))
        except Exception:  # noqa: BLE001 -- a project that cannot be read has none
            continue
        out[project] = {str(m): [float(lo), float(hi)] for m, (lo, hi) in active.items()
                        if wanted is None or m in wanted}
    return out


def state(document) -> dict:
    """`{marker: [projects with a stored gate]}`, for the rules editor."""
    out = {}
    for project in _projects(document):
        try:
            rows, _logged, _rev = _rows_of(project)
        except Exception:  # noqa: BLE001
            continue
        for row in rows:
            channel = row.get("channel")
            if channel:
                out.setdefault(str(channel), []).append(project)
    return out
