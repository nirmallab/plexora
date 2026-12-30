"""What the notebook needs to know about the gates set in Plexora's gating.

The gates themselves reach the working file through SCIMAP Pro: Cell types
from gates calls `hl.syncFromViewer(what="gates")`, which reads them out of
this Plexora and writes `uns["gates"]` for `pp.rescale`. Nothing here reads
or converts cell values. This module only answers, from the gating plugin's
store, the questions the page asks before a run:

* whether any gates are set (the sidebar's availability);
* which markers have a stored gate in which project (the rules editor, and a
  refusal naming the marker before anything runs);
* which project each image of the working file is, and the one scale its
  gates are put on: Plexora stores a gate on the scale it read the table on
  (its matrix, log1p'd when the log switch is on), and each project may be on
  a different one, so `hl.syncFromViewer(layer=, log=)` converts each
  project's gates to that scale and `pp.rescale` is told the same `log=`;
* one revision of every project's gates, so a result can say it is outdated.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading


def _context_projects(document) -> list:
    return [str(p) for p in ((document.get("context") or {}).get("projects") or [])]


def _projects(document, work=None) -> list:
    """The viewer projects the notebook's gates live on: the ones its table's images are on
    (`images.table_scope` over the working record), so a piece with a project of its own is read there and an
    image split into pieces is no longer read on its own project (2026-12-11: the Cell types step said "33
    markers without a gate" with every piece gated). The notebook's own projects before Prepare.

    `work`, a step's own data (a subset such as Passed quality): only the projects of the images it holds, so
    a piece with no cell left in it is not asked for gates it never needed (2026-12-11: Cell types said a
    marker had no gate in LSP11329_s2, which had no cell passing quality, after the Gate step gated the rest)."""
    context = _context_projects(document)
    work = work or (document or {}).get("working") or {}
    if not work.get("images"):
        return context
    # The document's copy of the record may list an image by the name it had before Separate samples split
    # it: its pieces stand in for it.
    pieces = {}
    for piece, parent in (work.get("image_pieces") or {}).items():
        pieces.setdefault(str(parent), []).append(str(piece))
    listed = []
    for value in (str(v) for v in work["images"]):
        listed.extend(sorted(pieces[value]) if value in pieces else [value])
    try:
        from plexora.plugins.scimap.server import images as _images

        scope = _images.table_scope(document, {**work, "images": list(dict.fromkeys(listed))})
        mapped = list(dict.fromkeys(str(p) for p in scope.values()))
    except Exception:  # noqa: BLE001 -- a mapping that cannot be read: the notebook's own projects
        return context
    return mapped or context


#: The last reading of each project's gates (`_gates_of`), answered while a step writes its table.
_seen: dict = {}
_seen_lock = threading.Lock()
#: `(project, path) -> (signature, reading)`: a reading reused while nothing it came from changed on disk.
_kept: dict = {}


def _signature(project, path):
    """What a reading of `project`'s gates depends on, as file stamps: its table, its state database (where
    the gating store keeps the rows) and the project registry (the `log_transformed` flag). None when one
    cannot be stamped, and the reading is then not kept.

    One notebook view asks `_gates_of` for each project dozens of times (every guide check, the Cell types
    and Gate steps, the stage marks), and each fresh reading loads the whole table to know the markers'
    ranges: 2026-12-16, a 4-image notebook took 11 s to open and every edit waited as long."""
    if not path:
        return None
    from plexora import paths
    from plexora.server.models import database_model

    try:
        stamps = []
        for file in (path, database_model._db_path_for_datasource(project), paths.config_path()):
            try:
                st = os.stat(file)
            except FileNotFoundError:
                stamps.append(None)
                continue
            stamps.append((st.st_mtime_ns, st.st_size))
        return tuple(stamps)
    except Exception:  # noqa: BLE001 -- no stamp, no reuse
        return None


def _table_of(project) -> str | None:
    """The project's cell table on disk, from its record alone (nothing is opened)."""
    try:
        from plexora.api import records

        info = records.project_info(project) or {}
    except Exception:  # noqa: BLE001 -- no record, no file to guard
        return None
    table = info.get("table") or info.get("src")
    return str(table) if table else None


def _gates_of(project) -> dict:
    """`{active, markers, logged, revision}` of one project's gates.

    The gates are in the gating store, but `model.active_gates` reads the
    marker ranges from the project's table, which the core loads by opening
    the file. When that table is the notebook's working file (an AnnData used
    in place), a step may be writing it, and an h5py handle the page's poll
    holds then makes the step's own write fail with "Another program has the
    data file open" (QA-STATE-05; the guided route's Prepare failed so). So the
    read takes the file's lock like every other poll read, and while a step
    writes the file the last reading answers; with none yet it raises, and the
    callers treat the project as unreadable for this one poll."""
    from plexora import api
    from plexora.plugins.gating.server import model
    from plexora.plugins.scimap.server import working

    path = _table_of(project)
    signature = _signature(project, path)
    if signature is not None:
        with _seen_lock:
            kept = _kept.get((project, path))
        if kept is not None and kept[0] == signature:
            return kept[1]
    held = working.read_lock(path) if path else None
    if path and held is None:
        with _seen_lock:
            seen = _seen.get((project, path))
        if seen is None:
            raise BlockingIOError(f"{project}'s table is being written")
        return seen
    try:
        ds = api.project_data(project)
        # Only gates narrowed from the marker's full range: a row the panel seeded
        # by visiting a marker is not a gate (`model.active_gates`). Telling them
        # apart needs each marker's range, which loads the whole table (and its
        # spatial index); a project with no stored rows has no gates, and the
        # store alone says so -- a new notebook of four large tables waited
        # seconds on every view for that.
        found = {"active": dict(model.active_gates(ds)) if model.gate_rows(ds) else {},
                 "logged": bool(getattr(getattr(ds, "project", None), "log_transformed", False))}
        # Each caller needs only some of these: one that cannot be read fails
        # only the callers that ask for it (`_rows_of`, `marker_status`).
        for key, read in (("markers", lambda: list(ds.table.markers)), ("revision", lambda: model.revision(ds))):
            try:
                found[key] = read()
            except Exception as exc:  # noqa: BLE001
                found[key + "_error"] = exc
    finally:
        if held is not None:
            held.release()
    with _seen_lock:
        if len(_seen) > 64:
            _seen.clear()
        _seen[(project, path)] = found
        # A reading with a part that failed is asked again next time. The stamp is the one taken before the
        # read, so a file changed while it was read makes the next call read it again.
        if signature is not None and not any(key.endswith("_error") for key in found):
            if len(_kept) > 256:
                _kept.clear()
            _kept[(project, path)] = (signature, found)
    return found


def _named(document, project) -> dict:
    """`_gates_of`, its markers named as the notebook has them (markernames.py)."""
    from plexora.plugins.scimap.server import markernames

    found, here = _gates_of(project), markernames.shown(document, project)
    if not here:
        return found
    return {**found, "active": {here.get(m, m): gate for m, gate in found["active"].items()},
            **({"markers": [here.get(m, m) for m in found["markers"]]} if "markers" in found else {})}


def _rows_of(project):
    """`(rows, logged, revision)` for one project, read from the store only."""
    found = _gates_of(project)
    if "revision_error" in found:
        raise found["revision_error"]
    return [{"channel": marker} for marker in found["active"]], found["logged"], found["revision"]


#: How a gate was set (gating's provenance `method`), in the words the Cell types step shows.
SET_BY = {"manual": "set by hand", "gmm": "automatic", "ai_accepted": "automatic, checked by AI",
          "ai_refined": "refined by AI", "ai_conditional": "refined by AI", "ai_panel": "set by AI",
          "needs_review": "set by AI, to be reviewed", "agent_set": "set by an agent",
          "transfer_aligned": "copied from another image", "group_aligned": "copied from another image",
          "imported": "imported", "rolled_back": "restored", "failed_marker": "failed stain",
          "no_positive_population": "no positive cells"}


def gmm_drafted(document) -> set:
    """Markers the Gate step's automatic gating filled: written through the agent tool before 2026-12-22, so
    their provenance says `agent_set`; the step's own drafts still say `gmm`."""
    return {str(m) for c in (document or {}).get("cells") or [] if c.get("tool") == "gate"
            for m, per in ((c.get("params") or {}).get("drafts") or {}).items() if isinstance(per, dict)
            and any(isinstance(e, dict) and e.get("gmm") for e in per.values())}


def _rows_here(project, document):
    """`_rows_of`, its markers named as the notebook has them (markernames.py)."""
    from plexora.plugins.scimap.server import markernames

    rows, logged, revision = _rows_of(project)
    here = markernames.shown(document, project)
    return [{**r, "channel": here.get(r["channel"], r["channel"])} for r in rows] if here else rows, logged, revision


def marker_status(document, work=None) -> dict:
    """Each marker's gates across the notebook's projects: `{marker: {gated: [project], missing: [project],
    low, by, status}}` -- the threshold, how it was set and its review status from the first project that has
    one. A marker with a gate in no project has `gated: []`. Only the store is read (BEGINNER-22)."""
    from plexora.plugins.scimap.server import markernames

    out = {}
    gate_step = any(c.get("tool") == "gate" and (c.get("run") or {}).get("status") == "done" for c in (document or {}).get("cells") or [])
    fitted = gmm_drafted(document)
    for project in _projects(document, work):
        try:
            found = _named(document, project)
            if "markers_error" in found:
                raise found["markers_error"]
            active, markers = found["active"], found["markers"]
        except Exception:
            continue
        try:
            made = markernames.provenance(document, project)
        except Exception:                               # a gating plugin without provenance
            made = {}
        for marker in markers:
            row = out.setdefault(marker, {"gated": [], "missing": [], "low": None, "by": None, "status": None,
                                          "auto": []})
            if marker not in active:
                row["missing"].append(project)
                continue
            row["gated"].append(project)
            method = (made.get(marker) or {}).get("method")
            if method == "gmm" or (method == "agent_set" and marker in fitted):
                row["auto"].append(project)
            if row["low"] is None:
                how = made.get(marker) or {}
                by = SET_BY.get(how.get("method"), "set by hand")
                if how.get("method") == "agent_set" and gate_step:   # the Gate step's Apply wrote as the agent
                    by = "set in the Gate step"
                row.update(low=float(active[marker][0]), by=by,
                           status=how.get("status") if how.get("status") in ("approved", "locked") else None)
    return out


def sample_context(document) -> dict:
    """`{tissue, disease}` a gating session of the notebook's projects was given, the latest first: what the
    person said, or what the project's metadata named. A context gating only guessed from the panel's markers
    is left out, and so is a session that names neither. `{}` when there is none (or no gating plugin).

    The Cell types step starts from it, so the knowledge base reads the tissue the gates were set for."""
    # The images' projects and the notebook's own: a piece's project is a copy that holds no gating session.
    projects = set(_projects(document)) | set(_context_projects(document))
    if not projects:
        return {}
    try:
        from plexora.plugins.gating.server.autogate import biology
        from plexora.plugins.gating.server.autogate import engine

        st = engine.store()
        listed = [r for r in st.list() if projects & {str(p) for p in (r.get("images") or [])}]
    except Exception:
        return {}
    listed.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    for row in listed[:20]:
        try:
            record = (st.load(row["session_id"]) or {}).get("biology") or {}
        except Exception:
            continue
        if record.get("source") not in ("user", "metadata"):
            continue
        said = record.get("said") or {}
        out = {k: said[k].strip() for k in ("tissue", "disease") if isinstance(said.get(k), str) and said[k].strip()}
        try:
            for known in biology.contexts_of(record):   # metadata names contexts, not fields
                if known.get("kind") in ("tissue", "disease") and known.get("name"):
                    out.setdefault(known["kind"], str(known["name"]))
        except Exception:
            pass
        if out:
            return {k: v[:1].upper() + v[1:] for k, v in out.items()}
    return {}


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
    """`{projects: {image: project}, gated: {image: set(markers)}, logged, mixed}`.

    An image of the working file is a project (Prepare names it so). `logged`
    is the scale one `pp.rescale` call reads every gate on, log1p of the raw
    intensities or the raw intensities: the projects' own when their log
    switches agree, so a run of one scale is unchanged, and log1p when they do
    not (`mixed`). Each project's gates are converted to it as SCIMAP Pro reads
    them (`hl.syncFromViewer(layer="raw", log=logged)`), from the matrix and
    switch that project gated on. A SCIMAP Pro without that conversion refuses
    a mixed dataset, as Plexora did before it."""
    from plexora.plugins.scimap.server import images as _images
    from plexora.plugins.scimap.server import install

    mapping = _images.table_scope(document, work)
    out = {"projects": {}, "gated": {}, "logged": None, "mixed": False}
    flags = set()
    for image, project in mapping.items():
        try:
            rows, logged, _rev = _rows_here(project, document)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Could not read the gates of {project}: {exc}") from exc
        out["projects"][image] = project
        out["gated"][image] = {str(r.get("channel")) for r in rows if r.get("channel")}
        flags.add(logged)
    if len(flags) > 1:
        if not install.supports("gate_scale"):
            raise ValueError("The projects of this dataset were gated on different scales "
                             "(some with the log switch on); gate them on one scale first, "
                             "or update SCIMAP Pro to convert them.")
        out["mixed"] = True
        out["logged"] = True
        return out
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
        if info.get("status") == "pieces":
            # An image split into separate samples: its QC regions sit on the one image all its pieces are on.
            for piece in info.get("shows") or []:
                out[piece] = project
            prints.append(f"{project}:{json.dumps(active, sort_keys=True, default=str)}")
            continue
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


def ungated(source_of, markers) -> dict:
    """`{marker: [image]}`: the images where each marker has no stored gate.
    `pp.rescale` fits a GMM gate for every one of them (`fitted`)."""
    out = {}
    for marker, image in missing(source_of, markers):
        out.setdefault(marker, []).append(image)
    return out


def fitted(source_of, markers, read) -> dict:
    """What a Cell types run will gate by GMM rather than with the person's
    gates: `{"read": {marker: [image]}, "unread": {marker: [image]}}` -- the
    ungated markers among `read` (the ones its calls read), and the rest of
    `markers` (the panel), which only shape the rescaled layer. Empty dicts
    when everything is gated."""
    found = ungated(source_of, markers)
    read = set(read or ())
    return {"read": {m: v for m, v in found.items() if m in read},
            "unread": {m: v for m, v in found.items() if m not in read}}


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
    wanted = set(markers) if markers is not None else None
    out = {}
    for project in _projects(document):
        try:
            active = _named(document, project)["active"]
        except Exception:  # noqa: BLE001 -- a project that cannot be read has none
            continue
        out[project] = {str(m): [float(lo), float(hi)] for m, (lo, hi) in active.items()
                        if wanted is None or m in wanted}
    return out


def logged(document) -> dict:
    """`{project: whether its gates are on log1p}`, kept beside `thresholds`: a number says nothing without its scale."""
    out = {}
    for project in _projects(document):
        try:
            out[project] = bool(_gates_of(project)["logged"])
        except Exception:  # noqa: BLE001 -- a project that cannot be read has no thresholds either
            continue
    return out


def set_aside(document) -> set:
    """The channels the Cell types step's marker matches set aside ("" or "not": not a marker)."""
    cells = [c for c in (document or {}).get("cells") or [] if c.get("tool") == "celltypes"]
    matches = ((cells[-1].get("params") or {}).get("matches") or {}) if cells else {}
    return {str(ch) for ch, v in matches.items() if v in (None, "", "not")}


def progress(document, work=None, status=None) -> dict:
    """The viewer route's progress: how many of the markers the analysis uses have a gate in every
    project ("12 of 14 markers gated"). Done only when every one has. A marker Prepare left out, or one the
    Cell types step's matches set aside, is not counted (`marker_status` for the gates)."""
    status = marker_status(document, work) if status is None else status
    markers = [str(m) for m in (work or {}).get("markers") or []] or list(status)
    aside = set_aside(document)
    wanted = [m for m in markers if m not in aside and m in status]
    gated = [m for m in wanted if status[m].get("gated") and not status[m].get("missing")]
    done = bool(wanted) and len(gated) == len(wanted)
    # Counted as gates to set, one per channel on each image or piece, when there are several: gates set on
    # one image of two left every marker "not gated everywhere", and "0 of 4 markers gated" said nothing of
    # what was done (owner 2026-12-16: "4/16 channels need gating across 4 tissue pieces").
    pieces = {str(k): str(v) for k, v in ((work or {}).get("image_pieces")
                                          or ((document or {}).get("working") or {}).get("image_pieces") or {}).items()}
    projects = sorted({str(p) for m in wanted for key in ("gated", "missing") for p in status[m].get(key) or ()})
    total = sum(len(status[m].get("gated") or ()) + len(status[m].get("missing") or ()) for m in wanted)
    need = sum(len(status[m].get("missing") or ()) for m in wanted)
    where = "tissue pieces" if any(p in pieces for p in projects) else "images"
    open_ = sorted({pieces.get(str(p), str(p)) for m in wanted for p in status[m].get("missing") or ()})
    # A marker whose every gate GMM fitted is said apart: "5 of 5 markers gated" when two were set by hand
    # read as all of them checked (owner 2026-12-22).
    auto = [m for m in gated if status[m].get("auto") and set(status[m]["auto"]) >= set(status[m]["gated"])]
    by_gmm = f" · {len(auto)} by GMM" if auto else ""
    if len(projects) > 1 and not done:
        text = f"{need}/{total} channels need gating across {len(projects)} {where}{by_gmm}"
    elif auto:
        text = f"{len(gated) - len(auto)} of {len(wanted)} markers gated{by_gmm}"
    else:
        text = f"{len(gated)} of {len(wanted)} markers gated"
    return {"gated": len(gated), "total": len(wanted), "missing": [m for m in wanted if m not in gated],
            "auto": len(auto),
            "done": done, "text": text, "started": any(status[m].get("gated") for m in wanted),
            "pairs": {"need": need, "total": total, "projects": len(projects), "where": where, "open": open_}}


def state(document) -> dict:
    """`{marker: [projects with a stored gate]}`, for the rules editor."""
    out = {}
    for project in _projects(document):
        try:
            rows, _logged, _rev = _rows_here(project, document)
        except Exception:  # noqa: BLE001
            continue
        for row in rows:
            channel = row.get("channel")
            if channel:
                out.setdefault(str(channel), []).append(project)
    return out
