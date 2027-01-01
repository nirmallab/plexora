"""Tissue pieces: one image can hold more than one piece of tissue.

Two biopsies on one slide, the cores of a TMA, a section torn in two: to the
scanner one image, to the biology two specimens or two parts of one. Prepare
data finds the pieces with SCIMAP Pro's `sp.detectSections` (never a detector
of our own), from where the cells sit, and its "Here is your data" card asks,
per image that holds more than one, what they are (owner, 2026-12-11: asked
once, before Check quality, so quality is checked once on the final images):

* **separate** -- separate samples: each piece becomes its own image
  (`LSP11321` -> `LSP11321_s1`, `LSP11321_s2`), each counted as a sample in
  comparisons. The sample details of the image are copied to each piece.
* **same** -- pieces of one sample: the image keeps its name; every cell is
  labelled with its piece (`section`), and the spatial steps that build
  neighbor graphs use the piece as their per-image key, so no edge joins two
  pieces. Statistics still count the image once.
* **one** -- not separate: nothing changes.

Fragments, the scraps under a number of cells (`UNDER`), are a finding of
Check quality's review like any other: excluded, they are removed by the one
Passed quality Subset step, never deleted.

The pieces are found per physical image: the image column, or `parent_image`
once a split has renamed it, so a piece keeps its name (`<image>_s<k>`,
numbered left to right by SCIMAP Pro) however often Prepare runs. What Prepare
found is `work["pieces_found"]`; the draft answers `document["pieces_draft"]`
(auto-saved); the applied answers the working record (`work["pieces"]`, the
renamed pieces in `work["image_pieces"]`), so a new Prepare applies them again
(`working.prepare(previous=...)`, `reapply`).
"""

from __future__ import annotations

import time

import numpy as np

from plexora.plugins.scimap.server.adapter import RunError

#: The three answers, per image.
SEPARATE, SAME, ONE = "separate", "same", "one"
ANSWERS = (SEPARATE, SAME, ONE)
#: The answer an image starts with (owner, 2026-12-11: preselected, not asked): the safe one when nothing else
#: is known -- each image still counts once, and spatial steps never join two pieces.
DEFAULT = SAME
#: The review's draft key for the answers (`decisions["pieces"] = {"answers": {image: answer}}`).
KEY = "pieces"
#: The finding that removes fragments, and its default size.
FRAGMENTS = "fragments"
UNDER = 200
UNDER_LIMITS = (1, 1_000_000)
#: Columns a split writes: the image each cell was imaged in, and each cell's piece.
PARENT = "parent_image"
SECTION = "section"
#: The label of the `tl.addMetadata` call that writes them.
WRITE_LABEL = "plexora_pieces"
#: The label Prepare's two `sp.detectSections` calls are named after (`columns(FOUND)`).
FOUND = "plexora_prepare"
#: The notebook's draft answers, auto-saved until Apply (`{"answers": {image: answer}, "at": time}`).
DRAFT = "pieces_draft"
#: Steps that keep choices per image name. Separate samples renames images, so it is refused while one exists.
KEYED = ("gate", "gating", "celltypes", "regions", "name_groups")
#: Most fragment sizes sent to the page per image (smallest first).
MAX_PARTS = 2000

NO_COORDS = ("Tissue pieces not checked: this data has no cell positions, so separate pieces of tissue cannot "
             "be told apart.")
NO_FUNCTION = "Tissue pieces not checked: the installed SCIMAP Pro cannot find them yet."
#: Finding pieces is a look, never a reason for Prepare to fail.
FAILED = "Tissue pieces not checked: SCIMAP Pro could not find them in this data ({why})."
UNPLACED = ("Tissue pieces not checked: {n:,} cells have no position, and the installed SCIMAP Pro cannot "
            "look for pieces around them.")


# -- what the data and the record say ------------------------------------------------------------------------


def _names(work) -> set:
    return {c.get("name") for c in (work or {}).get("columns") or []}


def has_coords(work) -> bool:
    """Whether the cells have positions (the same test as the guide's `coords`)."""
    x, y = (work or {}).get("x_column") or "X_centroid", (work or {}).get("y_column") or "Y_centroid"
    return {x, y} <= _names(work)


def no_positions(work) -> bool:
    """Whether Prepare made the working file without cell positions (`positions: false` in its record): a
    table prepared for expression-only steps, the spatial steps off (owner, 2026-12-18)."""
    return (work or {}).get("positions") is False


def applied(work) -> dict:
    """`{image: "separate" | "same"}`: the answers the working file carries now (Not separate is not kept)."""
    answers = ((work or {}).get("pieces") or {}).get("answers") or {}
    return {str(k): v for k, v in answers.items() if v in (SEPARATE, SAME)}


def physical(work) -> str:
    """The column that names the image each cell was imaged in: `parent_image` after a split, else the image
    column."""
    image = (work or {}).get("image_column") or "imageid"
    if PARENT in _names(work) and SEPARATE in applied(work).values():
        return PARENT
    return image


def spatial_key(work) -> str:
    """The per-image key of the spatial steps that build neighbor graphs: the piece (`section`) when some image
    holds pieces of one sample, else the image column."""
    image = (work or {}).get("image_column") or "imageid"
    if SECTION in _names(work) and SAME in applied(work).values():
        return SECTION
    return image


def images_of(work) -> dict:
    """`{piece: image}` where the spatial steps keep one row per piece (`spatial_key`), else {}."""
    from plexora.plugins.scimap.server import working

    image, key = (work or {}).get("image_column") or "imageid", spatial_key(work)
    if key == image:
        return {}
    held = working.obs_columns(work["path"], [key, image]).drop_duplicates()
    return {str(p): str(i) for p, i in zip(held[key], held[image])}


def columns(label) -> tuple[str, str]:
    """`(pieces, parts)`: Check quality's columns of each cell's piece, and of its connected part (a fragment is
    a part under `UNDER` cells)."""
    return f"{label}_piece", f"{label}_part"


# -- Prepare's look, and Check quality's ---------------------------------------------------------------------


def _call(column, common, extra):
    return {"key": "sp.detectSections", "label": column,
            "writes": [f"obs:{column}", f"uns:{column}", f"uns:{column}_params"],
            "kwargs": {**common, **extra, "label": column}}


def plan(work, label, xy) -> tuple[list, dict]:
    """`(calls, checks)`: the `sp.detectSections` call Check quality makes first, and what its `checks` record
    keeps (`pieces`, or `pieces_skipped` with the plain reason). Every connected part on its own (minCells 1,
    minFraction 0), whose sizes say which are fragments; the pieces themselves are Prepare's (`detect`).
    Positions only: one Delaunay pass."""
    if not has_coords(work):
        return [], {"pieces_skipped": NO_COORDS}
    from plexora.plugins.scimap.server import install

    if not install.has_function("sp.detectSections"):
        return [], {"pieces_skipped": NO_FUNCTION}
    _piece, part = columns(label)
    image = physical(work)
    return ([_call(part, {"imageId": image, **xy}, {"minCells": 1, "minFraction": 0.0})],
            {"pieces": {"part": part, "image": image}})


def detect(path, image_column, x, y, *, say=None, joined=False) -> dict:
    """Prepare's look for tissue pieces in the file it made: the pieces as SCIMAP Pro calls them (small ones
    attached to the nearest) and every connected part, per physical image. Returns the record's
    `pieces_found` (`{piece, part, image, params}`, or `{skipped: reason}`). The caller holds the file.

    `joined`: each image is a project of its own. A `parent_image` its table came with is then a fact about the
    slide, not the image: pieces found on it took the images' names away from their projects, and no step could
    tell which project's gates or regions a cell had (2026-12-26)."""
    from plexora.plugins.scimap.server import adapter, install

    if not install.has_function("sp.detectSections"):
        return {"pieces_found": {"skipped": NO_FUNCTION}}
    import h5py

    with h5py.File(str(path), "r") as f:
        obs = set(f["obs"].keys())
    if x not in obs or y not in obs:
        return {"pieces_found": {"skipped": NO_COORDS}}
    (say or (lambda m: None))("Looking for separate pieces of tissue")
    source = PARENT if PARENT in obs and not joined else image_column
    piece, part = columns(FOUND)
    common = {"imageId": source, "xCoordinate": x, "yCoordinate": y}
    try:
        for call in (_call(piece, common, {}), _call(part, common, {"minCells": 1, "minFraction": 0.0})):
            adapter.execute(str(path), call["key"], call["kwargs"], label=call["label"], writes=call["writes"])
    except Exception as exc:  # noqa: BLE001 -- the pieces are a look; the data is made without them
        import logging

        logging.getLogger(__name__).warning("tissue pieces not found: %s", exc)
        unplaced = _unplaced(path, x, y)
        if unplaced:
            return {"pieces_found": {"skipped": UNPLACED.format(n=unplaced)}}
        from plexora.plugins.scimap.server import errors

        return {"pieces_found": {"skipped": FAILED.format(why=errors.first_sentence(str(exc)).rstrip("."))}}
    return {"pieces_found": {"piece": piece, "part": part, "image": source, "params": {"x": x, "y": y},
                             "at": time.time()}}


def _unplaced(path, x, y) -> int:
    """The cells whose `x` or `y` is missing or infinite."""
    import h5py

    try:
        with h5py.File(str(path), "r") as f:
            xy = np.column_stack([np.asarray(f["obs"][x][()], dtype=float), np.asarray(f["obs"][y][()], dtype=float)])
    except Exception:  # noqa: BLE001 -- a column stored another way is simply not counted
        return 0
    return int((~np.isfinite(xy).all(axis=1)).sum())


# -- reading what was found ----------------------------------------------------------------------------------


def _table(path, key):
    from plexora.plugins.scimap.server import results

    try:
        frame = results._uns_frame(path, key)  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- not found (an older run): no pieces
        return None
    import pandas as pd

    if not isinstance(frame, pd.DataFrame) or not len(frame) or "section" not in frame.columns:
        return None
    return frame


def tables(path, checks):
    """`(pieces, parts)`: the section tables `sp.detectSections` wrote (image, section, nCells, ...), or None."""
    found = (checks or {}).get("pieces") or {}
    if not found.get("piece"):
        return None, None
    return _table(path, found["piece"]), _table(path, found.get("part"))


def found(path, checks) -> dict | None:
    """What the review shows: `{images: [{image, pieces: [{name, n}], parts: [sizes, smallest first]}],
    multi: [images with more than one piece], piece, part, physical}`. None when Check quality did not look."""
    from plexora.plugins.scimap.server.results import natural

    pieces, parts = tables(path, checks)
    if pieces is None:
        return None
    by_image = {}
    for _, row in pieces.iterrows():
        image = str(row["image"])
        by_image.setdefault(image, {"image": image, "pieces": [], "parts": []})
        by_image[image]["pieces"].append({"name": str(row["section"]), "n": int(row["nCells"])})
    if parts is not None:
        for image, rows in parts.groupby(parts["image"].astype(str), sort=False):
            if image in by_image:
                sizes = sorted(int(v) for v in rows["nCells"])
                by_image[image]["parts"] = sizes[:MAX_PARTS]
    images = [by_image[i] for i in natural(list(by_image))]
    info = (checks or {}).get("pieces") or {}
    return {"images": images, "multi": [i["image"] for i in images if len(i["pieces"]) > 1],
            "piece": info.get("piece"), "part": info.get("part"), "physical": info.get("image")}


def under_of(review) -> int:
    """The fragment size the review is on (`review["fragments_under"]`), else `UNDER`."""
    try:
        value = int((review or {}).get("fragments_under") or UNDER)
    except (TypeError, ValueError):
        return UNDER
    lo, hi = UNDER_LIMITS
    return min(max(value, lo), hi)


def fragment_finding(path, checks, under) -> dict | None:
    """The fragments finding: the cells of every connected part under `under` cells, apart from the largest
    part of its image: that part is the tissue itself, cut off from nothing, and leaving it out left whole images
    of 170 to 220 cells out of a cohort (2027-01-01). None when Check quality did not look for pieces."""
    info = (checks or {}).get("pieces") or {}
    parts = _table(path, info["part"]) if info.get("part") else None
    if parts is None:
        return None
    column = info.get("part")
    main = set()
    if "image" in parts.columns:
        main = {str(held.loc[held["nCells"].astype(int).idxmax(), "section"]) for _image, held in parts.groupby("image", observed=True)}
    small = sorted({str(s) for s, k in zip(parts["section"], parts["nCells"]) if int(k) < under} - main)
    return {
        "id": FRAGMENTS, "group": "position", "title": "Tissue fragments", "unit": "cells",
        "short": f"Scraps of tissue under {under:,} cells, apart from the main pieces.",
        "what": "Cells in a part of the image cut off from the rest of the tissue by a gap, and too small to be "
                "a piece of tissue of its own.",
        "rule": f"A part of the image holding fewer than {under:,} cells that is not its largest part, found from the gaps between cells "
                "(SCIMAP Pro sp.detectSections).",
        "cause": "Debris, a lifted corner, cells smeared off the section.",
        "other": "A small biopsy fragment or a core with few cells is real tissue: look at it first.",
        "column": column, "test": {"obs": column, "in": small}, "measure": None, "under": int(under),
        "suggest": "exclude", "suggest_why": "Scraps this small are rarely tissue to analyse."}


# -- the draft and its state ---------------------------------------------------------------------------------


def clean_answers(answers, multi) -> dict:
    """The answers kept: one of the three, for an image with more than one piece."""
    known = {str(i) for i in multi or []}
    return {str(k): v for k, v in (answers or {}).items() if str(k) in known and v in ANSWERS}


def pending(work, answers, multi) -> bool:
    """Whether the answers differ from what the working file carries (Not separate is no change)."""
    now = applied(work)
    wanted = {k: v for k, v in clean_answers(answers, multi).items() if v != ONE}
    # An image no longer listed keeps what it has.
    for image, value in now.items():
        if image not in set(multi or []):
            wanted.setdefault(image, value)
    return wanted != now


def projects_missing(work) -> list:
    """The pieces with no viewer project of their own: a split made before they had one, or one whose project
    is gone from the library since (deleted there). Apply makes them again."""
    have = (work or {}).get("piece_projects") or {}
    pieces = sorted((work or {}).get("image_pieces") or {})
    if not pieces:
        return []
    try:
        from plexora import api

        there = set(api.list_projects())
    except Exception:  # noqa: BLE001 -- the library unreadable: judge by the record alone
        there = None
    return [p for p in pieces if p not in have or (there is not None and have[p] not in there)]


def keyed_steps(document) -> list:
    """The names of this notebook's steps that keep choices per image name (gates, ROIs, names)."""
    from plexora.plugins.scimap.server import tools

    out = []
    for cell in (document or {}).get("cells") or []:
        if cell.get("tool") in KEYED:
            name = (tools.TOOLS.get(cell["tool"]) or {}).get("name") or cell["tool"]
            if name not in out:
                out.append(name)
    return out


def refusal(document, work, answers, multi) -> str | None:
    """Why the answers cannot be applied now, or None: Separate samples renames images, and steps that keep
    choices per image name would lose them."""
    now = applied(work)
    wanted = {k: v for k, v in clean_answers(answers, multi).items() if v != ONE}
    renamed = {i for i in set(now) | set(wanted) if (now.get(i) == SEPARATE) != (wanted.get(i) == SEPARATE)}
    return rename_refusal(document) if renamed else None


def rename_refusal(document) -> str | None:
    """Why no image can be renamed (made separate samples, or back) in this notebook now, or None."""
    steps = keyed_steps(document)
    if not steps:
        return None
    return (f"Separate samples gives each piece its own image name, and this notebook already has steps that "
            f"keep choices per image ({', '.join(steps)}). Choose it before those steps, or delete them first; "
            f"Pieces of one sample keeps the image names.")


#: What Prepare found, read once per file version (`at_prepare`).
_FOUND: dict = {}


def at_prepare(work) -> dict | None:
    """What Prepare found (`found`, from `work["pieces_found"]`), or None when it did not look."""
    info = (work or {}).get("pieces_found") or {}
    path = (work or {}).get("path")
    if not info.get("piece") or not path:
        return None
    key = (str(path), str(work.get("mtime")), info["piece"])
    if key not in _FOUND:
        from plexora.plugins.scimap.server import notebooks

        with notebooks._reading(path):  # noqa: SLF001
            got = found(path, {"pieces": info})
        if len(_FOUND) > 32:
            _FOUND.clear()
        _FOUND[key] = got
    return _FOUND[key]


def with_default(answers, multi) -> dict:
    """`answers` with every image of several pieces that has none given the preselected one (`DEFAULT`)."""
    return {**{str(i): DEFAULT for i in multi or []}, **(answers or {})}


def answers_of(document, work, multi) -> dict:
    """The answers as they stand: the auto-saved draft, else what the file carries (a new Prepare applied them
    again); an image with neither starts on `DEFAULT`."""
    said = ((document or {}).get(DRAFT) or {}).get("answers")
    if said is None:
        said = applied(work)
    return with_default(clean_answers(said, multi), multi)


def prepared(document, work) -> dict | None:
    """The Tissue pieces row of Prepare's card and its panel: `{images, multi, answers, missing, applied,
    pending, answers_pending, projects_missing, refused, rename_refused, colors, ...}`, `{skipped: reason}` when
    Prepare could not look, None when it did not."""
    info = at_prepare(work)
    if info is None:
        skipped = ((work or {}).get("pieces_found") or {}).get("skipped")
        return {"skipped": skipped} if skipped else None
    from plexora.plugins.scimap.server import palette

    multi = info.get("multi") or []
    answers = answers_of(document, work, multi)
    answers_pending = pending(work, answers, multi)
    lost = projects_missing(work)
    return {"images": info.get("images") or [], "multi": multi, "answers": answers,
            "missing": [i for i in multi if i not in answers], "applied": applied(work),
            "pending": answers_pending or bool(lost), "answers_pending": answers_pending,
            # Pieces split before they had viewer projects (pieceprojects.py): Apply makes them.
            "projects_missing": lost,
            # Why the draft cannot be applied (a rename while steps keep choices per image), and why any rename
            # would be refused (the page says it beside Separate samples).
            "refused": refusal(document, work, answers, multi), "rename_refused": rename_refusal(document),
            # The map's colours, piece by piece in its order (s1, s2, ...), for the page's key.
            "colors": palette.pool()[:24], "under": UNDER,
            "image_column": (work or {}).get("image_column") or "imageid", "physical": info.get("physical")}


def blocked(document, work) -> str | None:
    """Why Check quality cannot run yet because of the tissue pieces, or None: what counts as an image decides
    what it measures per image."""
    state_ = prepared(document, work)
    if not state_ or not state_.get("multi"):
        return None
    k = len(state_["missing"])
    if k:
        return (f"Say what the tissue pieces are in {k} image{'' if k == 1 else 's'} first: Prepare data, "
                "Tissue pieces.")
    if state_["answers_pending"]:
        return "The tissue pieces are not applied yet: apply them first, in Prepare data (Tissue pieces)."
    return None


# -- applying the answers ------------------------------------------------------------------------------------


def _rows(sections, answers) -> tuple[list, dict]:
    """The `tl.addMetadata` rows that write the answers (one per piece) and `{piece: parent}` of the pieces
    that became images."""
    rows, renamed = [], {}
    for _, row in sections.iterrows():
        parent, piece = str(row["image"]), str(row["section"])
        answer = answers.get(parent)
        rows.append([piece, piece if answer == SEPARATE else parent, parent,
                     piece if answer in (SEPARATE, SAME) else parent])
        if answer == SEPARATE:
            renamed[piece] = parent
    return rows, renamed


def write(path, image_column, piece_column, sections, answers, *, run_id=None, say=None) -> dict:
    """Write the answers into the working file through SCIMAP Pro's `tl.addMetadata`, joined on each cell's
    piece: the image column (a separate piece's own name), `parent_image` and `section`. Returns
    `{piece: parent}` of the pieces that are images now. The caller holds `working.writing(path)`."""
    from plexora.plugins.scimap.server import adapter, tools

    rows, renamed = _rows(sections, answers)
    if not rows:
        return {}
    (say or (lambda m: None))("Writing the tissue pieces")
    targets = [image_column, PARENT, SECTION]
    adapter.execute(str(path), "tl.addMetadata",
                    {"metadata": tools.frame([piece_column, *targets], rows), "on": piece_column,
                     "columns": targets, "overwrite": True, "minMatched": 0.0, "label": WRITE_LABEL,
                     "recompute": True},
                    label=WRITE_LABEL, run_id=run_id,
                    writes=[f"obs:{c}" for c in targets] + [f"uns:{WRITE_LABEL}_params"])
    return renamed


def record_of(answers, piece_column, params=None) -> dict:
    """What the working record keeps: the answers that change something, the column and the settings."""
    kept = {str(k): v for k, v in (answers or {}).items() if v in (SEPARATE, SAME)}
    return {"answers": kept, "column": piece_column, "params": dict(params or {}), "at": time.time()} if kept else {}


def carry(decisions, renamed) -> dict:
    """The review's decisions with each renamed image's `except` / `out` given to its pieces (and back)."""
    if not renamed:
        return decisions
    by_parent = {}
    for piece, parent in renamed.items():
        by_parent.setdefault(parent, []).append(piece)
    out = {}
    for fid, made in (decisions or {}).items():
        made = dict(made) if isinstance(made, dict) else made
        if isinstance(made, dict):
            for key in ("except", "out"):
                if isinstance(made.get(key), list):
                    names = []
                    for name in made[key]:
                        names += by_parent.get(str(name), [str(name)])
                    made[key] = sorted(set(names))
        out[fid] = made
    return out


def copy_samples(table, renamed) -> dict | None:
    """The sample details with each piece given its parent image's row (a row of its own is kept). None when
    nothing changes."""
    rows = dict((table or {}).get("rows") or {})
    added = False
    for piece, parent in renamed.items():
        if piece not in rows and parent in rows:
            rows[piece] = dict(rows[parent])
            added = True
    if not added:
        return None
    return {**(table or {}), "rows": rows}


def answer(notebook_id, answers=None, *, apply=False) -> dict:
    """Keep the answers as the draft (auto-saved) and, with `apply`, write them into the working file, keep them
    in the working record, carry Check quality's per-image choices and the sample details over to renamed
    pieces, and make each separate piece its own viewer project. A step that read the images is out of date
    after. Returns `{changed, view}`."""
    from plexora.plugins.scimap.server import notebooks, runner, store, working

    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    if not work.get("exists"):
        return _answer_early(notebook_id, document, answers, apply)
    info = at_prepare(work)
    if info is None:
        raise RunError("precondition_missing", "Prepare the data again: it has not looked for tissue pieces yet.")
    multi = info.get("multi") or []
    if answers is not None:
        answers = clean_answers(answers, multi)
        kept = answers
        store.mutate(notebook_id, lambda doc: doc.__setitem__(DRAFT, {"answers": kept, "at": time.time()}))
    else:
        answers = answers_of(document, work, multi)
    if not apply:
        return {"changed": False, "view": notebooks.view(notebook_id)}
    if not multi and not applied(work):
        raise RunError("invalid_input", "No image holds more than one piece of tissue.")
    missing = [i for i in multi if i not in answers]
    if missing:
        raise RunError("invalid_input", f"Say what the pieces are in {', '.join(missing[:4])}"
                                        f"{' and more' if len(missing) > 4 else ''} first.")
    reason = refusal(document, work, answers, multi)
    if reason:
        raise RunError("invalid_input", reason)
    if not pending(work, answers, multi):
        pieces_now = dict(work.get("image_pieces") or {})
        if pieces_now and projects_missing(work):
            # Split before pieces had viewer projects (2026-12-11), or one deleted since: applying again makes them.
            job = runner.submit(runner.Job("pieces", lambda job: _projects_for(notebook_id, document, work, pieces_now,
                                                                              say=job.say),
                                           notebook_id=notebook_id, label="Making a viewer project for each piece"))
            notebooks._await_write(job, 600)  # noqa: SLF001
            return {"changed": True, "view": notebooks.view(notebook_id)}
        return {"changed": False, "view": notebooks.view(notebook_id)}
    found_ = work.get("pieces_found") or {}
    sections = _table(work["path"], found_["piece"])
    if sections is None:
        raise RunError("precondition_missing", "Prepare the data again: its tissue pieces are not in the file.")
    # Images no longer listed keep what they carry.
    wanted = {**{k: v for k, v in applied(work).items() if k not in multi},
              **{k: v for k, v in answers.items() if v != ONE}}
    path = work["path"]
    image_column = work.get("image_column") or "imageid"
    record = record_of(wanted, found_["piece"], found_.get("params") or {
        "x": work.get("x_column") or "X_centroid", "y": work.get("y_column") or "Y_centroid"})
    made = {}

    def job_work(job):
        with working.writing(path):
            made["renamed"] = write(path, image_column, found_["piece"], sections, wanted, say=job.say)
            working.update_record(path, pieces=record, image_pieces=made["renamed"])
        before = applied(work)
        # Check quality's per-image choices move with the names: onto the pieces, or back onto their image.
        moved = dict(made["renamed"])
        back = {}
        for piece, parent in (work.get("image_pieces") or {}).items():
            if piece not in moved:
                back.setdefault(piece, parent)

        def change(doc):
            doc["working"] = {**(doc.get("working") or {}), "pieces": record, "image_pieces": made["renamed"]}
            for target in doc.get("cells") or []:
                review = target.get("review")
                if target.get("tool") != "quality" or not isinstance(review, dict) or not review.get("decisions"):
                    continue
                decisions = carry(review["decisions"], moved)
                if back:
                    decisions = _carry_back(decisions, back)
                target["review"] = {**review, "decisions": decisions}
        store.mutate(notebook_id, change)
        if made["renamed"] and before != wanted:
            _copy_sample_details(document, made["renamed"])
        # Each piece gated on its own in the viewer: a project of its own; ones no longer pieces go.
        made["projects"] = _projects_for(notebook_id, document, work, made["renamed"], say=job.say)
        return made

    job = runner.submit(runner.Job("pieces", job_work, notebook_id=notebook_id,
                                   label="Applying the tissue pieces"))
    notebooks._await_write(job, 300)  # noqa: SLF001
    return {"changed": True, "view": notebooks.view(notebook_id)}


def _answer_early(notebook_id, document, answers, apply) -> dict:
    """Before the first Prepare: the answers are kept as the draft, which Prepare writes into the data it makes
    (working._pieces). Returns `{changed, view, pieces}`, `pieces` the step's panel as it stands now."""
    from plexora.plugins.scimap.server import notebooks, piecesearly, store

    found_, sig = piecesearly.found_of(notebook_id, document)
    if found_ is None:
        raise RunError("precondition_missing", "The tissue pieces are still being looked for.")
    if apply:
        raise RunError("invalid_input", "Prepare data writes the tissue pieces into the data it makes.")
    if answers is not None:
        kept = clean_answers(answers, found_.get("multi") or [])
        store.mutate(notebook_id, lambda doc: doc.__setitem__(DRAFT, {"answers": kept, "at": time.time()}))
        document = store.load(notebook_id)
    return {"changed": False, "view": notebooks.view(notebook_id),
            "pieces": piecesearly.state(document, found_, sig)}


def _projects_for(notebook_id, document, work, renamed, *, say=None) -> dict:
    """The viewer projects of the pieces in `renamed` (`{piece: parent}`), made where missing; the ones of
    pieces no longer split are deleted. Kept as `piece_projects` in the working record and the notebook."""
    from plexora.plugins.scimap.server import pieceprojects, store, working

    path = work["path"]
    before = dict(work.get("piece_projects") or {})
    # The regions drawn on a piece that goes are put on its image first, so the pieces made now take them.
    going = {piece: p for piece, p in before.items() if piece not in renamed}
    if going:
        old = {str(k): str(v) for k, v in (work.get("image_pieces") or {}).items()}
        image_of = pieceprojects.parents_of(document, work, {old[p] for p in going if p in old})
        for piece, project in going.items():
            if image_of.get(old.get(piece)):
                pieceprojects.carry_regions(project, image_of[old[piece]])
    with working.reading(path):
        projects = pieceprojects.make(document, {**work, "image_pieces": dict(renamed)}, dict(renamed), say=say)
    pieceprojects.remove([p for piece, p in before.items() if piece not in renamed and p not in projects.values()])
    # The pieces' pixel sizes are their own projects' from now on (every later step reads them there).
    held = work.get("pixel_size") if isinstance(work.get("pixel_size"), dict) else {}
    pixel = {k: v for k, v in held.items() if k not in before.values()}
    pixel.update(pieceprojects.sizes(projects.values()))
    with working.writing(path):
        working.update_record(path, piece_projects=projects, pixel_size=pixel)

    def change(doc):
        doc["working"] = {**(doc.get("working") or {}), "piece_projects": projects, "pixel_size": pixel}
    store.mutate(notebook_id, change)
    # The original says it was split, and into which projects (the library's card, the viewer's notice).
    pieceprojects.mark_split({**document, "id": notebook_id}, work, dict(renamed), projects)
    return projects


def _carry_back(decisions, back) -> dict:
    """Per-image choices of pieces that are no longer images, given back to their image."""
    out = {}
    for fid, made in (decisions or {}).items():
        made = dict(made) if isinstance(made, dict) else made
        if isinstance(made, dict):
            for key in ("except", "out"):
                if isinstance(made.get(key), list):
                    made[key] = sorted({back.get(str(n), str(n)) for n in made[key]})
        out[fid] = made
    return out


def _copy_sample_details(document, renamed) -> None:
    """Each renamed piece's sample details, copied from its image (the person edits them after)."""
    from plexora.plugins.scimap.server import samples

    try:
        table = samples.get(document["context"])
        copied = copy_samples(table, renamed)
        if copied is not None:
            samples.put(document["context"], copied)
    except Exception:  # noqa: BLE001 -- the split stands; the sample sheet says which pieces have no row
        import logging

        logging.getLogger(__name__).warning("sample details not copied to the pieces", exc_info=True)


# -- a new Prepare ---------------------------------------------------------------------------------------------


def reapply(path, previous, image_column, *, found=None, say=None, metadata=None) -> dict:
    """Apply the answers a working file carried before a new Prepare to the file it made, so the split is not
    lost: the pieces Prepare found again (`found`, its `pieces_found`: `sp.detectSections` with the same
    settings, so the same names), then written as before. Returns the record fields (`pieces`,
    `image_pieces`, `piece_projects`), or `{}` when there is nothing to apply."""
    answers = {str(k): v for k, v in ((previous or {}).get("answers") or {}).items() if v in (SEPARATE, SAME)}
    column = (found or {}).get("piece")
    if not answers or not column:
        return {}
    from plexora.plugins.scimap.server import install, samples

    say = say or (lambda m: None)
    sections = _table(path, column)
    if sections is None:
        return {}
    here = {str(image) for image in sections["image"]}
    answers = {k: v for k, v in answers.items() if k in here}
    if not answers:  # they were about images this file does not have
        return {}
    renamed = write(path, image_column, column, sections, answers, say=say)
    if renamed and metadata and metadata.get("columns"):
        copied = copy_samples(metadata, renamed) or metadata
        if any(p in (copied.get("rows") or {}) for p in renamed) and install.supports("metadata"):
            # Joined on the parents before the split; a piece's own row (edited after) wins now.
            samples.write_into(str(path), copied, image_column)
    # The pieces' viewer projects stay theirs (pieceprojects.py).
    kept = {k: v for k, v in ((previous or {}).get("piece_projects") or {}).items() if k in (renamed or {})}
    return {"pieces": record_of(answers, column, found.get("params")), "image_pieces": renamed,
            "piece_projects": kept}


# -- the page's map ------------------------------------------------------------------------------------------


def _arrays_path(notebook_id):
    from plexora.plugins.scimap.server import store

    return store.notebook_dir(notebook_id) / "prepare_pieces.npz"


def arrays(notebook_id, work) -> dict:
    """Per cell: its physical image (`image`, codes into `images`), its piece (`piece`, into `pieces`), the size
    of its connected part (`part_n`) and its position. Read once per file version and kept in the notebook's
    folder."""
    from plexora.plugins.scimap.server import notebooks, qcreview, results

    saved = _arrays_path(notebook_id)
    stamp = str(work.get("mtime"))
    try:
        with np.load(saved, allow_pickle=False) as hit:
            if str(hit["stamp"]) == stamp:
                return {k: hit[k] for k in hit.files}
    except (OSError, KeyError, ValueError):
        pass
    info = work.get("pieces_found") or {}
    if not info.get("piece"):
        raise RunError("invalid_input", "Prepare did not look for tissue pieces: prepare the data again.")
    path = work["path"]
    parts = _table(path, info["part"]) if info.get("part") else None
    x_name, y_name = qcreview._xy(work)  # noqa: SLF001
    with notebooks._reading(path):  # noqa: SLF001
        # Each cell's physical image: a separate piece's own name is in the image column now.
        image = results.obs_column(path, physical(work)).astype(str)
        piece = results.obs_column(path, info["piece"]).astype(str)
        part = results.obs_column(path, info["part"]).astype(str) if parts is not None else None
        xs = np.asarray(results.obs_column(path, x_name), dtype=np.float32)
        ys = np.asarray(results.obs_column(path, y_name), dtype=np.float32)
    images, image_codes = np.unique(image, return_inverse=True)
    pieces, piece_codes = np.unique(piece, return_inverse=True)
    if part is not None:
        size = dict(zip(parts["section"].astype(str), parts["nCells"].astype(np.int64)))
        names, part_codes = np.unique(part, return_inverse=True)
        part_n = np.asarray([size.get(str(n), 0) for n in names], dtype=np.int64)[part_codes]
    else:
        part_n = np.full(len(image), np.iinfo(np.int32).max, dtype=np.int64)
    out = {"stamp": np.asarray(stamp), "images": images.astype(str), "image": image_codes.astype(np.int32),
           "pieces": pieces.astype(str), "piece": piece_codes.astype(np.int32),
           "part_n": part_n.astype(np.int64), "x": xs, "y": ys}
    try:
        np.savez(saved, **out)
    except OSError:
        pass
    return out


def map_png(notebook_id, image, under=UNDER, size=360) -> bytes:
    """One image's cells as Prepare found them, a colour per piece; the parts under `under` cells grey (the
    fragments Check quality asks about). PNG, `size` px on its long side, y down as in the image."""
    import io

    from PIL import Image

    from plexora.plugins.scimap.server import notebooks, palette, store

    work = notebooks.work_of(store.load(notebook_id))
    if work.get("exists"):
        found_ = arrays(notebook_id, work)
    else:
        # Before the first Prepare: the look made in the background (piecesearly.py).
        from plexora.plugins.scimap.server import piecesearly

        found_ = piecesearly.arrays(notebook_id)
    names = [str(n) for n in found_["images"]]
    if str(image) not in names:
        raise RunError("invalid_input", "That image is not in this data.")
    mine = found_["image"] == names.index(str(image))
    xs, ys = found_["x"][mine].astype(np.float64), found_["y"][mine].astype(np.float64)
    piece = found_["piece"][mine]
    small = found_["part_n"][mine] < int(under)
    ok = np.isfinite(xs) & np.isfinite(ys)
    size = int(max(64, min(int(size), 1200)))
    if not ok.any():
        canvas = np.zeros((size // 2, size, 4), dtype=np.uint8)
    else:
        x0, x1 = float(np.nanmin(xs[ok])), float(np.nanmax(xs[ok]))
        y0, y1 = float(np.nanmin(ys[ok])), float(np.nanmax(ys[ok]))
        span = max(x1 - x0, y1 - y0) or 1.0
        w = max(1, int(round(size * (x1 - x0) / span)))
        h = max(1, int(round(size * (y1 - y0) / span)))
        canvas = np.zeros((h, w, 4), dtype=np.uint8)
        px = np.clip(((xs - x0) / span * (size - 1)).astype(np.int64), 0, w - 1)
        py = np.clip(((ys - y0) / span * (size - 1)).astype(np.int64), 0, h - 1)
        # The image's pieces in their own order (s1, s2, ...), each the colour the page's key gives it.
        here = sorted(set(piece[ok].tolist()), key=lambda c: _piece_number(found_["pieces"][c]))
        colours = palette.pool()
        dot = 2 if size >= 200 else 1
        for rank, code in enumerate(here):
            rgb = _rgb(colours[rank % len(colours)])
            sel = ok & (piece == code) & ~small
            _paint(canvas, px[sel], py[sel], (*rgb, 235), dot, w, h)
        sel = ok & small
        _paint(canvas, px[sel], py[sel], (156, 163, 175, 235), dot, w, h)
    buf = io.BytesIO()
    Image.fromarray(canvas, "RGBA").save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def _piece_number(name) -> int:
    tail = str(name).rsplit("_s", 1)
    try:
        return int(tail[1])
    except (IndexError, ValueError):
        return 10 ** 6


def _rgb(colour) -> tuple:
    colour = str(colour).lstrip("#")
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def _paint(canvas, px, py, rgba, dot, w, h):
    for dx in range(-dot + 1, dot + 1):
        for dy in range(-dot + 1, dot + 1):
            canvas[np.clip(py + dy, 0, h - 1), np.clip(px + dx, 0, w - 1)] = rgba
