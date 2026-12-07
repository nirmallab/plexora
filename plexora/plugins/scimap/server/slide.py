"""The slide effect check (owner, 2026-12-06): is a multi-image dataset dominated by slide-specific effects, so that
clustering would sort cells by slide before cell type?

SCIMAP Pro's `pp.detectBatchEffect` runs as a call after Check quality (`tools.slide_call`), and again after
Clustering on the clusters it made, next to the suggested names, while the clusters read the marker values. Its
verdict is kept on the run (`digest_of`, `notebooks._slide_onto`), so everything here reads the notebook only:

* `quality_finding`: Check quality's verdict, the one the guided rail (`guide`'s `slide_effect` predicate) and the
  offers read.
* `notes`: per step, what the page says. On Check quality: the verdict, one short reason, and, when the verdict asks
  for a correction and clustering is coming, the offer to insert Batch correction before Clustering (a step added,
  nothing run). Per-image gates are said as a note. A condition on its own images cannot survive a correction by
  image (it is a combination of the image indicators): when a slide, batch or run column holds several conditions
  per level (`by_column`), the offer corrects by that column instead; with none, a one-line warning, with the
  correction by image only as a quiet second choice. On a Clustering step not run yet: the same offer. On a finished Clustering step whose own
  check escalated the verdict (clusters of one name split by image): a short warning with the offer.

The verdict is computed; a suggested cluster name is an interpretation, and the page labels each so.
"""

from __future__ import annotations

import re

from plexora.plugins.scimap.server import lineage, tools

RANK = {"not assessed": 0, "none": 0, "some": 1, "strong": 2}
OFFER_LABEL = "Run batch correction before clustering"
OFFER_TEXT = "Adds the step before Clustering; nothing runs yet."
GATES_NOTE = "Per-image gates handle this on a gating path."
CONDITION_NOTE = "Each image holds one condition, so correcting per image would erase the condition difference too."
#: Correcting by a slide, batch or run column whose levels each hold several conditions (`by_column`).
BY_LABEL = "Run batch correction by {by}"
BY_TEXT = "Each {by} spans conditions, so their difference stays."
ANYWAY_LABEL = "Add Batch correction anyway"
#: What a digest keeps of the record (`results.slide_record`): no per-image or per-marker tables.
DIGEST_KEYS = ("verdict", "recommendation", "n_images", "n_judged", "flagged", "markers", "mixing", "background",
               "splits", "specific", "nested", "group_by", "condition", "headline", "why", "by_column")


def call_of(effective) -> dict | None:
    """The slide effect call a step's run made after itself, or None."""
    return next((c for c in (effective or {}).get("after") or () if c.get("role") == "slide" and c.get("label")),
                None)


def digest_of(found) -> dict:
    """What the run keeps of the check: the verdict and what the page names, never the tables."""
    out = {k: found.get(k) for k in DIGEST_KEYS}
    out["flagged"] = list(out.get("flagged") or [])[:50]
    out["markers"] = list(out.get("markers") or [])[:20]
    out["splits"] = list(out.get("splits") or [])[:10]
    return out


#: A column that names a slide, batch or run (not a patient or a site, whose differences may be biology).
SLIDE_NAME = re.compile(r"batch|slide|^run|_run|run_|tma|chip|scanner|cassette", re.I)


def by_column(path, work, roles, condition, read=None) -> str | None:
    """A column to correct by that keeps the condition: named like a slide, batch or run, not the image column,
    one Batch correction accepts (`tools.columns_for("batches")`), with two levels or more, each holding cells of
    more than one condition. With batch = image and one condition per image the condition is a combination of
    the batch indicators and no correction keeps it; by such a column it can. None when there is none.
    `read(column)`: the column per cell (`results.obs_column` on `path` by default)."""
    if not condition:
        return None
    if read is None:
        from plexora.plugins.scimap.server import results

        def read(column):
            return results.obs_column(path, column)
    image = (work or {}).get("image_column") or "imageid"
    candidates = [c for c in tools.columns_for("batches", roles, work)
                  if c not in (image, condition) and SLIDE_NAME.search(str(c))]
    if not candidates:
        return None
    try:
        conditions = [str(v) for v in read(condition)]
    except (KeyError, OSError):
        return None
    for column in candidates:
        try:
            levels = [str(v) for v in read(column)]
        except (KeyError, OSError):
            continue
        if len(levels) != len(conditions):
            continue
        held = {}
        for level, cond in zip(levels, conditions):
            if level in ("", "nan", "None") or cond in ("", "nan", "None"):
                continue
            held.setdefault(level, set()).add(cond)
        if len(held) >= 2 and all(len(c) >= 2 for c in held.values()):
            return column
    return None


def _digest(cell) -> dict | None:
    run = lineage.shown_run(cell) or {}
    found = run.get("slide_effect")
    return found if isinstance(found, dict) and found.get("verdict") else None


def quality_finding(document) -> tuple:
    """`(cell, digest)`: the last Check quality step whose shown result made the check, else `(None, None)`."""
    for cell in reversed((document or {}).get("cells") or []):
        if cell.get("tool") == "quality":
            found = _digest(cell)
            if found:
                return cell, found
    return None, None


def needs_correction(found) -> bool:
    """A verdict that asks for Batch correction before clustering: strong or some, recommended `integrate`."""
    return bool(found) and found.get("verdict") in ("strong", "some") and found.get("recommendation") == "integrate"


def _data(cell) -> str:
    return (cell or {}).get("data_id") or "main"


def _batch_on(document, data_id) -> bool:
    """A Batch correction step on that data, run or not."""
    return any(c.get("tool") == "batch" and _data(c) == data_id for c in (document or {}).get("cells") or [])


def _uncorrected(cell, document, work) -> bool:
    """A Clustering step that reads the marker values: Use is the marker values, or Automatic with no
    correction of its data. A Use that is refused (a correction gone) is the page's own error, not this."""
    try:
        return tools.representation(cell.get("params") or {}, document, work) is None
    except ValueError:
        return False


def _guided_clustering(flow) -> bool:
    """A guided analysis about to suggest Clustering: on Name the cell types with no route chosen yet or
    Clustering chosen. On its own Batch correction stage (a strong verdict) the rail's Next already says it."""
    flow = flow or {}
    if flow.get("mode") != "guided" or flow.get("complete") or not flow.get("stages"):
        return False
    stage = next((s for s in flow["stages"] if s.get("id") == flow.get("current")), None)
    if stage is None or stage.get("tool") == "batch":
        return False
    choose = stage.get("choose") or {}
    if not choose:
        return stage.get("tool") == "cluster"
    tools_of = {o.get("id"): o.get("tool") for o in choose.get("options") or []}
    if "cluster" not in tools_of.values():
        return False
    chosen = choose.get("chosen")
    return chosen is None or tools_of.get(chosen) == "cluster"


def offer(before=None, after=None, data_id=None, by=None) -> dict:
    """Insert the existing Batch correction step: before the Clustering step `before`, else after `after`. `by`: the
    column it corrects by (a slide column that keeps the condition, `by_column`); None is the images."""
    if by:
        return {"label": BY_LABEL.format(by=by), "tool": "batch", "params": {"by": by}, "before": before,
                "after": after, "data_id": data_id, "text": BY_TEXT.format(by=by)}
    return {"label": OFFER_LABEL, "tool": "batch", "params": {}, "before": before, "after": after,
            "data_id": data_id, "text": OFFER_TEXT}


def correct_by(found):
    """The column a correction should use, when one keeps a condition that sits on its own images (`by_column`
    on the run); None otherwise (the images, Batch correction's default)."""
    if (found or {}).get("recommendation") == "keep_image_factor":
        return found.get("by_column") or None
    return None


def correctable(found) -> bool:
    """A verdict a correction answers: one recommended `integrate` (`needs_correction`), or a condition on its own
    images with a slide column that keeps it (`correct_by`)."""
    return needs_correction(found) or (bool(found) and found.get("verdict") in ("strong", "some")
                                       and correct_by(found) is not None)


def _advice(found, offered):
    """`(offer, note)` for a verdict: the offer when it asks for a correction; per-image gates as a note; a
    condition on its own images as a warning, the correction only as a quiet second choice."""
    if found.get("verdict") not in ("strong", "some"):
        return None, None
    rec = found.get("recommendation")
    if rec == "integrate":
        return offered, None
    if rec == "per_image_gates":
        return None, {"tone": "info", "text": GATES_NOTE}
    if rec == "keep_image_factor":
        if correct_by(found) and offered:
            return offered, None  # by a slide column that keeps the condition
        if correct_by(found):
            return None, None  # nothing about to cluster: nothing to warn against yet
        note = {"tone": "warn", "text": CONDITION_NOTE}
        if offered:
            note["anyway"] = {**offered, "label": ANYWAY_LABEL}
        return None, note
    return None, None


def before_text(found) -> str:
    """The strip over a Clustering step not run yet: "Check quality found a strong slide effect in 1 of 4 images."."""
    flagged, judged = len(found.get("flagged") or []), int(found.get("n_judged") or 0)
    where = f" in {flagged} of {judged} images" if flagged and judged else ""
    return f"Check quality found a {found.get('verdict')} slide effect{where}."


def stage_reason(document) -> str | None:
    """The guided Batch correction stage's one line: why it comes before clustering here."""
    _cell, found = quality_finding(document)
    if not found:
        return None
    head = found.get("headline") or {}
    return f"{head.get('strong', '')}{head.get('rest', '')}. Correct it before clustering."


def notes(document, work_of, flow=None) -> dict:
    """`{cell_id: note}` for the page (module doc). `work_of(cell)`: the working file of a step's data. `flow`:
    the workflow view (`workflow.view`), for a guided analysis about to suggest Clustering."""
    out = {}
    cells = (document or {}).get("cells") or []
    q_cell, found = quality_finding(document)
    clusters = [c for c in cells if c.get("tool") == "cluster"]

    def pending(cell):
        return _uncorrected(cell, document, work_of(cell)) and not _batch_on(document, _data(cell))

    def attention(digest):
        # "Needs attention" in the notebook summary: a strong verdict nothing has corrected yet.
        if digest.get("verdict") != "strong" or digest.get("recommendation") == "per_image_gates":
            return None
        return "Slide effect: strong"

    if q_cell is not None:
        waiting = [c for c in clusters if pending(c)]
        coming = bool(waiting) or (_guided_clustering(flow) and not _batch_on(document, document.get("data_current")
                                                                               or "main"))
        offered = None
        if coming:
            target = waiting[0] if waiting else None
            offered = offer(before=target["id"] if target else None, after=q_cell["id"],
                            data_id=_data(target) if target else None, by=correct_by(found))
        give, note = _advice(found, offered)
        said = {"kind": "quality", "verdict": found.get("verdict"), "recommendation": found.get("recommendation"),
                "headline": found.get("headline"), "why": found.get("why")}
        if give:
            said["offer"] = give
        if note:
            said["note"] = note
        corrected = any(c.get("tool") == "batch" and (c.get("run") or {}).get("status") == "done" for c in cells)
        if not corrected and attention(found):
            said["attention"] = attention(found)
        out[q_cell["id"]] = said
        if correctable(found):
            for cell in waiting:
                if lineage.shown_run(cell):
                    continue  # a finished one says it under its result, only when its own check escalates
                out[cell["id"]] = {"kind": "before", "verdict": found.get("verdict"),
                                   "headline": found.get("headline"), "text": before_text(found),
                                   "quality": q_cell["id"],
                                   "offer": offer(before=cell["id"], data_id=_data(cell), by=correct_by(found))}
    base = RANK.get((found or {}).get("verdict"), 0)
    for cell in clusters:
        mine = _digest(cell)
        if not mine or RANK.get(mine.get("verdict"), 0) <= base:
            continue
        if not (mine.get("splits") or mine.get("specific")):
            # Escalated only by what the clusters add: a run that skipped the mixing (Check quality measured it)
            # reads a background shift as corroborated, which is not new.
            continue
        offered = offer(before=cell["id"], data_id=_data(cell), by=correct_by(mine)) if pending(cell) else None
        give, note = _advice(mine, offered)
        said = {"kind": "cluster", "verdict": mine.get("verdict"), "recommendation": mine.get("recommendation"),
                "headline": mine.get("headline"), "why": mine.get("why"), "splits": mine.get("splits") or []}
        if give:
            said["offer"] = give
        if note:
            said["note"] = note
        if pending(cell) and attention(mine):
            said["attention"] = attention(mine)
        out[cell["id"]] = said
    return out
