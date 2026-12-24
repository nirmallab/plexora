"""Check quality's findings, one per kind of problem, for the QC review.

A finding is what a scientist decides on: "Too small", "Isolated", "Tissue
fold". Each is built from what the run actually did (`eff["checks"]`), so an
older run opens with the findings it has. Every finding carries:

- `test`: the cells it flags, as an expression in SCIMAP Pro's `tl.subset`
  grammar (`scimappro/tl/_where.py`). The review's counts and the applied
  subset are made from the same expressions by the same evaluator, so they
  agree by construction.
- `measure`: the number it was judged on, when there is one (a column, a
  marker, its cut-offs per image), for the distribution.
- texts: what it is, the rule with this data's numbers, the usual cause and
  what else it could be.
- `suggest`: what the review proposes, with its reason. Never applied without
  the scientist.

The obs column `<label>` (one reason per cell) stays as it was for Color by and
the viewer overlay; the review never reads it except for runs made before the
crowded column existed.
"""

from __future__ import annotations

import re

#: The rail's groups, in order: where the problem comes from.
GROUPS = (
    {"key": "image", "title": "From the image"},
    {"key": "images", "title": "Whole images"},
    {"key": "cells", "title": "Cells"},
    {"key": "position", "title": "Position"},
)

#: The review's steps, in order: one per check Check quality runs; a check's findings are the dots of its step.
#: `findings`: the finding ids (or id prefixes ending in ":") that belong to it.
CHECKS = (
    {"key": "image_qc", "title": "Image QC", "findings": ("image_qc", "image_qc:"),
     "text": "Regions the viewer's image QC marked unusable."},
    {"key": "cycles", "title": "Lost across cycles", "findings": ("cycles",),
     "text": "Cells whose nucleus is gone by a later imaging cycle."},
    {"key": "images", "title": "Images unlike the rest", "findings": ("images",),
     "text": "Whole images far bigger, smaller or fainter than the others."},
    {"key": "size", "title": "Cell size", "findings": ("small", "large", "size"),
     "text": "Cells far smaller or larger than their image's usual."},
    {"key": "dna", "title": "Nuclear stain", "findings": ("dna",),
     "text": "Cells with almost no nuclear signal."},
    {"key": "transcripts", "title": "Transcripts", "findings": ("transcripts", "controls"),
     "text": "Cells with too few or too many transcripts, or mostly control probes."},
    {"key": "artifacts", "title": "Folds and artifacts", "findings": ("fold", "bright", "saturated"),
     "text": "Cells bright in unrelated markers at once, or with a saturated marker."},
    {"key": "position", "title": "Position", "findings": ("isolated", "crowded", "edge"),
     "text": "Isolated, crowded and tissue-edge cells."},
    {"key": "fragments", "title": "Tissue fragments", "findings": ("fragments",),
     "text": "Small pieces of tissue apart from the main section."},
)

#: A run's image-QC reasons beyond this many are one finding together.
MAX_IMAGE_REASONS = 12

#: The id of the cycles finding: decided by a cycle, not by a bit.
CYCLES = "cycles"


def _cap(text) -> str:
    text = str(text or "").strip()
    return text[:1].upper() + text[1:]


def _slug(text) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")[:40] or "x"


def _fail(column):
    return {"obs": column, "in": ["fail"]}


def findings(eff, work, table=None) -> list[dict]:
    """The run's findings, in rail order. `table` (anything with `hasObs` and
    `obsValues`) is read for what only the data says: which image-QC reasons
    occur, and whether an older run's columns are there."""
    eff = eff or {}
    label = eff.get("label")
    checks = eff.get("checks") or {}
    kwargs = eff.get("kwargs") or {}
    image = (work or {}).get("image_column") or kwargs.get("imageId") or "imageid"
    has = (lambda c: table.hasObs(c)) if table is not None else (lambda c: True)
    out = []
    if not label:
        return out
    out += _image_qc(label, checks, image, table, has)
    cycles = checks.get("cycles") or {}
    if cycles.get("column") and has(cycles["column"]):
        out.append({
            "id": CYCLES, "group": "image", "title": "Lost across cycles", "unit": "cycles",
            "short": "Cells whose nucleus is gone by a later imaging cycle.",
            "what": "Every cycle images the nucleus again. A cell whose nucleus is gone was lost from the slide "
                    "(lifted, folded, washed off); its later markers read glass.",
            "rule": f"Each cell's last cycle with its nucleus still there ({cycles.get('said') or 'the channel names'}"
                    " say which stain belongs to which cycle).",
            "cause": "Tissue loss during cycling, usually at the edges and in loose tissue.",
            "other": "A nuclear stain that failed in one cycle loses every cell at once: check the stain first.",
            "column": cycles["column"], "test": None, "measure": None,
            "suggest": "exclude",
            "suggest_why": "Balances cells kept against markers kept."})
    images_column = checks.get("images")
    if images_column and has(images_column):
        out.append({
            "id": "images", "group": "images", "title": "Images unlike the rest", "unit": "images",
            "short": "Whole images whose typical cell is far bigger, smaller or fainter than the rest.",
            "what": "Compares images, not cells: each image's median cell size, nuclear stain and (on RNA data) "
                    "transcript count. An image far from the others is flagged whole, with all its cells.",
            "rule": f"An image's median cell size more than {checks.get('image_mads') or 3.5:g} MADs above or below "
                    "the other images' medians, or its median nuclear stain (or transcript count) more than "
                    f"{checks.get('image_mads') or 3.5:g} MADs below them.",
            "cause": "Staining, focus or acquisition of that slide, or a different tissue.",
            "other": "A different tissue or condition can differ for real: look at the image first.",
            "test": _fail(images_column),
            "measure": {"kind": "images", "groups": f"{images_column}_groups"},
            "suggest": "exclude", "suggest_why": "An image this different usually reflects how it was made."})
    out += _cell_findings(label, checks, has)
    out += _artifacts(checks, has)
    out += _position(label, checks, kwargs, has)
    return out


def _image_qc(label, checks, image, table, has) -> list[dict]:
    """One finding per reason Plexora's image QC gave (tissue fold, out of focus, ...)."""
    images = list(checks.get("image") or [])
    column = f"{label}_image"
    if not images or not has(column):
        return []
    base = [{"obs": column, "in": ["False"]}, {"obs": image, "in": images}]
    reasons = []
    if table is not None and table.hasObs(f"{column}_reason"):
        import numpy as np

        from scimappro.tl import _where

        failed = _where.mask(table, {"all": base})
        values = np.asarray(table.obsValues(f"{column}_reason")).astype(str)[failed]
        names, counts = np.unique(values, return_counts=True)
        reasons = [str(n) for n, _ in sorted(zip(names, counts), key=lambda t: (-t[1], t[0]))]
    if not reasons:
        reasons = [None]
    out = []
    shown, rest = reasons[:MAX_IMAGE_REASONS], reasons[MAX_IMAGE_REASONS:]
    taken = set()
    for reason in shown:
        word = _cap(reason) if reason and reason not in ("excluded", "nan", "") else "Excluded by image QC"
        fid = "image_qc" if reason is None else f"image_qc:{_slug(reason)}"
        while fid in taken:
            fid += "_"
        taken.add(fid)
        test = {"all": base + ([{"obs": f"{column}_reason", "in": [reason]}] if reason is not None else [])}
        out.append(_image_finding(fid, word, test, reason))
    if rest:
        test = {"all": base + [{"obs": f"{column}_reason", "in": rest}]}
        out.append(_image_finding("image_qc:other", f"{len(rest)} other image QC reasons", test, None))
    return out


def _image_finding(fid, title, test, reason) -> dict:
    return {"id": fid, "group": "image", "title": title, "unit": "cells", "reason": reason,
            "short": "Cells in regions the viewer's image QC excluded.",
            "what": "Plexora's image QC marked these regions of the image as unusable"
                    + (f" ({reason})" if reason else "") + ", and every cell inside them is flagged.",
            "rule": "Read from the viewer's image QC for each image that has one.",
            "cause": "Artifacts of the slide or its imaging: folds, bubbles, blur, debris, lost tissue.",
            "other": "A region drawn too wide takes good cells with it: check its edges.",
            "test": test, "measure": None,
            "suggest": "exclude", "suggest_why": "Image QC saw the image itself, which the cell table cannot."}


def _cell_findings(label, checks, has) -> list[dict]:
    out = []
    mads = checks.get("mads")
    cut = checks.get("cut_mads") or {}

    def per_of(fid):
        k = cut.get(fid, mads)
        return (f"more than {k:g} MADs from its image's median" if k else
                f"in the extreme {checks.get('tail', 1.0):g}% of all cells")

    def move(fid, measure):
        # A cut-off in MADs per image can be moved in the review (Check quality's `cutoffs`, then a rerun).
        if mads and checks.get("per_image"):
            measure["move"] = {"kind": "mads", "value": cut.get(fid, mads), "default": mads}
        return measure

    per = per_of(None)
    area = checks.get("size")
    if area and checks.get("size_split"):
        for fid, title, side, word, cause, other in (
                ("small", "Too small", "low", "smaller",
                 "Debris, a fragment of a cell, or a nucleus cut at the edge of the section.",
                 "Small cell types (lymphocytes, platelets) sit low for real: check no type loses far more than the rest."),
                ("large", "Too large", "high", "larger",
                 "Two or more cells segmented as one, or a segment that spilled over background.",
                 "Large cell types (macrophages, tumor giant cells, adipocytes) sit high on this scale for real.")):
            column = f"{label}_{fid}"
            if not has(column):
                continue
            out.append({"id": fid, "group": "cells", "title": title, "unit": "cells",
                        "short": f"Cells far {word} than their image's usual.",
                        "what": f"The segmented area ({area}) of each cell, judged against its own image.",
                        "rule": f"Area {per_of(fid)}, on the {side} side.", "cause": cause, "other": other,
                        "test": _fail(column),
                        "measure": move(fid, {"column": area, "source": "obs", "side": side,
                                              "groups": f"{column}_groups"}),
                        "suggest": "exclude", "suggest_why": "A segment this far off is rarely one whole cell."})
    elif area and has(f"{label}_size"):
        column = f"{label}_size"
        out.append({"id": "size", "group": "cells", "title": "Odd size", "unit": "cells",
                    "short": "Cells far from their image's usual size, small or large.",
                    "what": f"The segmented area ({area}) of each cell, judged against its own image.",
                    "rule": f"Area {per}, either side.",
                    "cause": "Debris and fragments at the small end; merged cells at the large end.",
                    "other": "Small and large cell types sit at the ends for real; a rerun splits the two ends.",
                    "test": _fail(column),
                    "measure": {"column": area, "source": "obs", "side": "both", "groups": f"{column}_groups"},
                    "suggest": "exclude", "suggest_why": "A segment this far off is rarely one whole cell."})
    dna = checks.get("dna")
    if dna and has(f"{label}_dna"):
        column = f"{label}_dna"
        out.append({"id": "dna", "group": "cells", "title": "Faint nucleus", "unit": "cells",
                    "short": f"Cells with almost no {dna} signal.",
                    "what": f"The nuclear stain ({dna}) of each cell, judged against its own image.",
                    "rule": f"{dna} {per_of('dna')}, on the low side.",
                    "cause": "A segment with no nucleus in it: background, debris, or a cell out of the focal plane.",
                    "other": "Cells with a small or pale nucleus (some neutrophils, cells cut through their edge) "
                             "read faint too.",
                    "test": _fail(column),
                    "measure": move("dna", {"column": dna,
                                            "source": "marker" if checks.get("dna_source") != "obs" else "obs",
                                            "side": "low", "groups": f"{column}_groups"}),
                    "suggest": "exclude", "suggest_why": "Without a nucleus it is rarely a cell."})
    if checks.get("transcripts") and has(f"{label}_transcripts"):
        column = f"{label}_transcripts"
        out.append({"id": "transcripts", "group": "cells", "title": "Transcript count", "unit": "cells",
                    "short": "Cells with far fewer or far more transcripts than their image's usual.",
                    "what": "The total transcripts counted in each cell, judged against its own image.",
                    "rule": f"Total counts {per_of('transcripts')}, either side.",
                    "cause": "Empty or partial segments at the low end; merged cells at the high end.",
                    "other": "Quiet cell types (some lymphocytes) and very active ones sit at the ends for real.",
                    "test": _fail(column),
                    "measure": move("transcripts", {"column": "total_counts", "source": "obs", "side": "both",
                                                    "groups": f"{column}_groups"}),
                    "suggest": "exclude", "suggest_why": "Too few transcripts cannot place a cell."})
    if checks.get("controls") and has(f"{label}_controls"):
        column = f"{label}_controls"
        out.append({"id": "controls", "group": "cells", "title": "Control probes", "unit": "cells",
                    "short": "Cells where control probes make up an unusual share of the counts.",
                    "what": "The share of each cell's counts that come from negative-control probes.",
                    "rule": f"Control share {per_of('controls')}, on the high side.",
                    "cause": "Background binding: the cell's real signal is too low to read over it.",
                    "other": "Rarely biology.",
                    "test": _fail(column),
                    "measure": move("controls", {"column": "pct_counts_control", "source": "obs", "side": "high",
                                                 "groups": f"{column}_groups"}),
                    "suggest": "exclude", "suggest_why": "The counts are mostly noise."})
    return out


def _artifacts(checks, has) -> list[dict]:
    """The calls of SCIMAP Pro's `pp.imageQcMetrics(artifacts=True)`: folds, other bright cells, clipped markers."""
    made = checks.get("artifacts") or {}
    column = made.get("column")
    if not column or not has(f"{column}_artifact"):
        return []
    share = float(made.get("share") or 0.4)
    measure = {"column": f"{column}_brightShare", "title": "Share of the panel bright", "source": "obs",
               "side": "high", "fixed": {"high": share}, "same_scale": True}
    rule = (f"Bright in more than {share:.0%} of the panel, and in a background channel when there is one. Markers "
            "that go together count once.")
    out = [{"id": "fold", "group": "cells", "title": "Tissue fold", "unit": "cells",
            "short": "Patches of cells bright in nearly every marker, nuclear stain included.",
            "what": "How much of the panel each cell lights up. A real cell is bright in its own type's markers only.",
            "rule": rule + " Five cells or more together, with bright nuclei.",
            "cause": "Tissue folded over or lifted off the slide, so two layers or a blur are read as one cell.",
            "other": "Rarely biology: check the image where many cells are flagged.",
            "test": {"obs": f"{column}_artifact", "in": ["fold"]}, "measure": dict(measure),
            "suggest": "exclude", "suggest_why": "Their markers cannot be trusted, whatever the cell."},
           {"id": "bright", "group": "cells", "title": "Bright in every marker", "unit": "cells",
            "short": "Single cells and small groups bright across the panel.",
            "what": "How much of the panel each cell lights up. A real cell is bright in its own type's markers only.",
            "rule": rule,
            "cause": "Antibody clumps or debris stuck to the tissue: they hold on to every antibody.",
            "other": "Tissue that glows by itself: sweat glands, pigment, red blood cells.",
            "test": {"obs": f"{column}_artifact", "in": ["bright"]}, "measure": dict(measure),
            "suggest": "keep", "suggest_why": "Some are healthy cells that glow by themselves: look first."}]
    if has(f"{column}_saturated"):
        out.append({"id": "saturated", "group": "cells", "title": "Saturated", "unit": "cells",
                    "short": "Cells with a marker at the detector's limit.",
                    "what": "Whether any of a cell's markers reads the highest value the detector can give.",
                    "rule": "One marker or more at the limit, where at least 10 cells share that value.",
                    "cause": "An exposure too long for the brightest cells, or a bright speck.",
                    "other": "A real, very strong stain: the cell is positive, only how strongly is lost.",
                    "test": {"obs": f"{column}_saturated", "min": 1}, "measure": None,
                    "suggest": "keep", "suggest_why": "Still positive cells: leave them out only if a speck."})
    return out


def _position(label, checks, kwargs, has) -> list[dict]:
    position = checks.get("position") or {}
    metrics = position.get("metrics") or kwargs.get("metrics") or f"{label}_qc"
    neighbors = f"{metrics}_neighbors"
    out = []
    if has(neighbors):
        least = int(position.get("min_neighbors") or 1)
        out.append({"id": "isolated", "group": "position", "title": "Isolated", "unit": "cells",
                    "short": "Cells with no neighbor within the radius.",
                    "what": "How many cells lie within the radius of each cell.",
                    "rule": f"Fewer than {least} neighbor{'' if least == 1 else 's'} within the radius.",
                    "cause": "Debris or a false segment in empty space.",
                    "other": "Often biology: an infiltrating lymphocyte in stroma or a cell in a sparse region.",
                    "test": {"not": {"obs": neighbors, "min": least}},
                    "measure": {"column": neighbors, "title": "Neighbors within the radius", "source": "obs", "side": "low", "fixed": {"low": least},
                                "move": {"kind": "neighbors", "value": least, "default": 1}},
                    "suggest": "keep",
                    "suggest_why": "As often a real cell as an error: look first."})
    crowded = position.get("crowded")
    if crowded and has(crowded):
        test = {"obs": crowded, "in": ["crowded"]}
    elif has(label) and has(neighbors):
        # A run made before the crowded column: the main column, where an earlier reason may hide a crowded cell.
        test = {"obs": label, "in": ["crowded"]}
    else:
        test = None
    if test is not None:
        mads = position.get("mads") or kwargs.get("nDeviations") or 5.0
        out.append({"id": "crowded", "group": "position", "title": "Crowded", "unit": "cells",
                    "short": "Cells with far more neighbors than their image's usual.",
                    "what": "How many cells lie within the radius of each cell, judged against its own image.",
                    "rule": f"More neighbors than {mads:g} MADs above the image's median.",
                    "cause": "Over-segmentation: one cell cut into several, or cells stacked in a thick section.",
                    "other": "Dense tissue is dense for real: lymphoid follicles, tumor nests.",
                    "test": test, "legacy": crowded is None or not has(crowded),
                    "measure": {"column": neighbors, "title": "Neighbors within the radius", "source": "obs", "side": "high", "mads": mads,
                                **({"move": {"kind": "mads", "value": mads,
                                             "default": position.get("default_mads") or mads}}
                                   if crowded and has(crowded) else {})},
                    "suggest": "keep",
                    "suggest_why": "Dense regions are often real: look first."})
    edge = f"{metrics}_isEdge"
    if has(edge):
        out_by_default = bool(position.get("edge", kwargs.get("dropEdge")))
        # A SCIMAP Pro before `edgeDistance` took the cells nearest the image's convex hull, a fixed 2% of them.
        outline = position.get("edge_rule") == "outline"
        out.append({"id": "edge", "group": "position", "title": "Tissue edge", "unit": "cells",
                    "short": "Cells on the outer edge of the tissue.",
                    "what": "The cells on the outline of each piece of tissue." if outline else
                            "The cells nearest a line drawn around each image's tissue.",
                    "rule": ("Within about two cells of the tissue's outline, or of a large hole or tear in it."
                             if outline else "The outermost 2% of each image's cells."),
                    "cause": "Stain often pools at the edge, so its cells can read unusually bright. Some are cut or "
                             "lifting, and they have neighbors on one side only.",
                    "other": "Real cells when the stain looks normal: check the image, and leave them out if the edge "
                             "is bright.",
                    "test": {"obs": edge, "in": ["edge"]}, "measure": None,
                    "suggest": "exclude" if out_by_default else "keep",
                    "suggest_why": ("The step was set to suggest leaving edge cells out." if out_by_default else
                                    "Edge cells are real cells: leave them out if the image shows a bright edge.")})
    return out


def groups() -> list[dict]:
    return [dict(g) for g in GROUPS]


def check_of(fid) -> str | None:
    """The key of the check a finding belongs to, or None for one no check claims."""
    fid = str(fid)
    for check in CHECKS:
        for name in check["findings"]:
            if fid == name or (name.endswith(":") and fid.startswith(name)):
                return check["key"]
    return None


def checks(findings) -> list[dict]:
    """The review's steps for these findings: each check with at least one finding, in CHECKS order, with its
    findings' ids in their order; a finding no check claims is a step of its own, at the end."""
    out = []
    for check in CHECKS:
        ids = [f["id"] for f in findings if check_of(f["id"]) == check["key"]]
        if ids:
            out.append({"key": check["key"], "title": check["title"], "text": check["text"], "findings": ids})
    for f in findings:
        if check_of(f["id"]) is None:
            out.append({"key": f["id"], "title": f.get("title") or f["id"], "text": f.get("short") or "",
                        "findings": [f["id"]]})
    return out
