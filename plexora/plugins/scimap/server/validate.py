"""Prepare's checks: is the prepared data usable, and by which steps.

Two kinds of check, one report:

* **cheap** checks, made on every view from what the notebook already knows
  (the image registry, the working record's columns, the pixel sizes);
* **deep** checks, made once when Prepare finishes (and on "Check again"),
  from one chunked pass SCIMAP Pro makes over the file (`io.checkData`):
  duplicate ids, missing or infinite values, sentinels, negative values, the
  share of cells that land on each image. Their answer is kept in the
  working record (`working["checks"]`), with the file's shape; a file whose
  cells or markers changed since makes the report say it is outdated.

The report is `{issues: [...], tools: {tool: {blocked, issues}}, deep_at,
outdated}`; an issue is `{id, level: error|warning|info, title, detail,
counts, fix, blocks}`. An error blocks only the tools that need the missing
thing (`blocks`), on the page (`tools.availability`) and on the run path
(`check_run`) alike, so an agent cannot go round it.
"""

from __future__ import annotations

import time

from plexora.plugins.scimap.server.adapter import RunError

SPATIAL_TOOLS = ("quality", "distance", "interaction", "neighborhoods", "svg", "regions", "proximity",
                 "aggregates", "hotspots", "gradients", "boundary", "polarization")
IMAGE_TOOLS = ("regions",)
EXPRESSION_TOOLS = ("cluster", "umap", "pca", "markers", "expression", "gate", "celltypes",
                    "region_expression", "svg", "normalize", "batch")
#: Below this share of an image's cells on the image, its positions are wrong.
MIN_ON_IMAGE = 0.9


def _issue(id, level, title, detail="", *, counts=None, fix=None, blocks=()):
    return {"id": id, "level": level, "title": title, "detail": detail, "counts": counts or {},
            "fix": fix, "blocks": list(blocks)}


def cheap(document, work) -> list:
    """The checks made from what the notebook knows, without reading the file."""
    from plexora.plugins.scimap.server import images

    out = []
    if not (work or {}).get("exists"):
        return out
    mapping = images.build(document, work)
    column = mapping["column"]
    if not mapping["entries"] and "images" in work:
        out.append(_issue("images.none", "error", f"The data has no image column {column}",
                          "Every step groups cells by image. Choose the column that names each image.",
                          fix={"kind": "images"}, blocks=SPATIAL_TOOLS + ("gate", "celltypes")))
    for project, info in mapping["projects"].items():
        if info["status"] == "unresolved":
            out.append(_issue(f"images.unresolved.{project}", "error",
                              f"Which image of the table is {project}?",
                              f"The table holds {len(info['values'])} images for {project} ({column}: "
                              f"{', '.join(info['values'][:4])}). Choose the one {project}'s image shows; "
                              "the others are still analysed.",
                              fix={"kind": "images", "project": project}, blocks=IMAGE_TOOLS))
        elif info["status"] == "none":
            out.append(_issue(f"images.missing.{project}", "warning", f"No cells of the table are {project}",
                              f"No value of {column} belongs to {project}.", fix={"kind": "images",
                                                                                 "project": project}))
    for entry in mapping["entries"]:
        if entry["status"] == images.UNMATCHED:
            out.append(_issue(f"images.unmatched.{entry['value']}", "warning",
                              f"{entry['value']} is no project of this notebook",
                              f"Its cells are analysed, but nothing of theirs can be shown on an image.",
                              counts={"cells": entry.get("n_cells")}, fix={"kind": "images",
                                                                           "value": entry["value"]}))
        elif entry["status"] == images.ASSUMED and entry["value"] != entry["project"]:
            out.append(_issue(f"images.assumed.{entry['value']}", "info",
                              f"{column} = {entry['value']} is read as {entry['project']}",
                              "The table names its image differently from the project; the notebook "
                              "keeps the table's value and shows the project's name.",
                              fix={"kind": "images"}))
    numbers = {c["name"] for c in work.get("columns") or [] if c.get("kind") == "number"}
    x, y = work.get("x_column"), work.get("y_column")
    if "columns" in work and not (x in numbers and y in numbers):
        out.append(_issue("coords.missing", "error", "No columns hold the cell positions",
                          f"The data has no number columns {x} and {y}. Choose the columns that hold "
                          "each cell's position.", fix={"kind": "coords"}, blocks=SPATIAL_TOOLS))
    # WP29 (QA-DATA-16, D12): images in different units are converted per image, or the spatial steps are
    # refused until each has its pixel size. An image with no pixel size is asked for on the card's positions
    # row and on the spatial step (D12: once, never blocked), not again here.
    from plexora.plugins.scimap.server import units

    found = units.scale(document, work)
    if found["refuse"]:
        out.append(_issue("coords.units_differ", "error", "The images seem to be in different units",
                          found["refuse"], fix={"kind": "pixel_size"}, blocks=units.SPATIAL))
    n = units.unplaced(document, work)
    if n:
        out.append(_issue("coords.unplaced", "info", f"{n:,} cells have no position",
                          "They are left out of the spatial steps; every other step uses them.",
                          counts={"cells": n}))
    if work.get("coordinates") == "um":
        pixel = work.get("pixel_size") or {}
        missing = [p for p, v in (pixel.items() if isinstance(pixel, dict) else []) if not v]
        if missing:
            out.append(_issue("coords.pixel_size", "warning", "No pixel size for " + ", ".join(missing),
                              "The positions are in micrometres; without the pixel size they cannot be "
                              "placed on the image.", fix={"kind": "pixel_size"}, blocks=IMAGE_TOOLS))
    if "markers" in work and not work.get("markers"):
        out.append(_issue("markers.none", "error", "No markers to analyse",
                          "Choose the markers in Prepare data.", fix={"kind": "markers"},
                          blocks=EXPRESSION_TOOLS))
    return out


def _deep_issues(checks, work) -> list:
    out = []
    ids = checks.get("ids") or {}
    if ids.get("duplicates"):
        out.append(_issue("ids.duplicates", "warning", f"{ids['duplicates']:,} cell ids are not unique",
                          "Results drawn on the image may land on the wrong cells.",
                          counts={"cells": ids["duplicates"]}))
    policy = (work or {}).get("invalid_policy") or "leave_out"
    left_out = (work or {}).get("left_out") or {}
    for name, m in (checks.get("matrices") or {}).items():
        shown = "X" if name in (None, "X", "None") else name
        sentinel = m.get("sentinel") or {}
        if sentinel.get("cells"):
            level = "info" if (policy == "leave_out" and left_out.get("cells")) else "warning"
            out.append(_issue(f"matrix.sentinel.{shown}", level,
                              f"{sentinel['cells']:,} cells have unmeasured values ({sentinel.get('value')}) in "
                              f"{shown}",
                              (f"They are left out of the analyses ({left_out.get('cells'):,} cells); "
                               "nothing is deleted." if level == "info" else
                               "Expression steps would read them as real values. Leave them out, or keep "
                               "them as missing values, in Edit data settings."),
                              counts={"cells": sentinel["cells"], "entries": sentinel.get("entries")},
                              fix={"kind": "policy"},
                              blocks=() if level == "info" else ()))
        bad = int(m.get("nan") or 0) + int(m.get("posinf") or 0) + int(m.get("neginf") or 0)
        if sentinel.get("value") == "NaN":
            bad -= int(m.get("nan") or 0)
        if bad > 0:
            out.append(_issue(f"matrix.nonfinite.{shown}", "warning",
                              f"{shown} holds {bad:,} missing or infinite values",
                              "Their cells are flagged and left out of expression steps.",
                              counts={"entries": bad, "cells": m.get("nonfinite_cells")}, fix={"kind": "policy"}))
        negative = int(m.get("negative") or 0) - int(sentinel.get("entries") or 0)
        if negative > 0:
            out.append(_issue(f"matrix.negative.{shown}", "warning",
                              f"{shown} holds {negative:,} negative values",
                              "Logging them is undefined; the values may be scaled or background-subtracted "
                              "already.", counts={"entries": negative}))
    for name, share in (checks.get("on_image") or {}).items():
        if share is not None and share < MIN_ON_IMAGE:
            out.append(_issue(f"coords.off_image.{name}", "warning",
                              f"Only {share:.0%} of {name}'s cells land on its image",
                              "The positions may be in another unit or frame. Choose other position "
                              "columns in Edit data settings.", fix={"kind": "coords"}, blocks=IMAGE_TOOLS))
    return out


def report(document, work) -> dict:
    """The whole report: cheap checks now, deep checks as last made."""
    issues = cheap(document, work)
    checks = ((document.get("working") or {}).get("checks")) or {}
    outdated = False
    if checks:
        issues += _deep_issues(checks, work)
        # Steps write the file all the time; a file whose cells or markers
        # are no longer those checked was changed from outside.
        shape = (checks.get("n_obs"), checks.get("n_vars"))
        if all(v is not None for v in shape):
            outdated = shape != (work.get("n_cells"), len(work.get("markers") or []))
    per = {}
    for issue in issues:
        for tool in issue["blocks"]:
            if issue["level"] == "error":
                entry = per.setdefault(tool, {"blocked": True, "issues": []})
                entry["issues"].append(issue["id"])
    order = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order[i["level"]])
    return {"issues": issues, "tools": per, "deep_at": checks.get("at"), "outdated": outdated,
            "deep": bool(checks), "partial": bool(checks.get("partial"))}


def blocked(document, work, tool_id) -> str:
    """The reason `tool_id` cannot run on this data, or ""."""
    for issue in cheap(document, work):
        if issue["level"] == "error" and tool_id in issue["blocks"]:
            return issue["title"]
    return left_out_block(document, work, tool_id)


def check_run(document, work, tool_id) -> None:
    why = blocked(document, work, tool_id)
    if why:
        if why.endswith(f"on {VALID_NAME} instead"):
            raise RunError("validation_blocked", why + ".", {"tool": tool_id, "data": VALID_ID},
                           action={"label": f"Use {VALID_NAME}", "kind": "data", "target": VALID_ID})
        raise RunError("validation_blocked", f"{why}. Fix it in Edit data settings, then run this step.",
                       {"tool": tool_id},
                       action={"label": "Edit data settings", "kind": "data_settings"})


def deep(document, work, say=None) -> dict:
    """The deep checks, through SCIMAP Pro: `{ids, matrices, on_image, at,
    mtime}`, or `{}` when the installed release cannot make them."""
    from plexora.plugins.scimap.server import install, settings

    say = say or (lambda m: None)
    if not install.has_function("io.checkData"):
        return {}
    from plexora.plugins.scimap.server.adapter import scimappro

    say("Checking the data")
    sm = scimappro()
    from plexora.plugins.scimap.server.adapter import stream_mode

    found = sm.io.checkData(str(work["path"]), imageId=work.get("image_column") or "imageid",
                            verbose=False, streamData=stream_mode()) or {}
    out = {"ids": found.get("ids") or {}, "matrices": {}, "partial": bool(found.get("partial")),
           "n_obs": found.get("n_obs"), "n_vars": found.get("n_vars"),
           "declared": found.get("declared") or {}, "coordinates": found.get("coordinates") or []}
    for name, m in (found.get("matrices") or {}).items():
        if m.get("boolean"):
            continue  # a measured/unmeasured mask, not values a step reads
        sentinel = m.get("sentinel") or None
        if sentinel and isinstance(sentinel.get("value"), float) and sentinel["value"] != sentinel["value"]:
            sentinel = {**sentinel, "value": "NaN"}
        out["matrices"][str(name)] = {"nan": m.get("nan"), "posinf": m.get("posinf"), "neginf": m.get("neginf"),
                                      "negative": m.get("negative"), "min": m.get("min"), "max": m.get("max"),
                                      "nonfinite_cells": m.get("cellsWithAny"), "integer": m.get("integerValued"),
                                      "looks_logged": m.get("looksLogged"), "sentinel": sentinel,
                                      "dtype": m.get("dtype"), "sparse": m.get("sparse")}
    pair = {"x_column": work.get("x_column"), "y_column": work.get("y_column"),
            "unit": work.get("coordinates")}
    try:
        settings._measure(document, work, [pair])
        out["on_image"] = pair.get("on_image") or {}
    except Exception:  # noqa: BLE001 -- a share that cannot be measured is not reported
        out["on_image"] = {}
    out["at"] = time.time()
    return out


# -- unmeasured and invalid values: flag and leave out ------------------------------------------

#: The data object Prepare makes of the cells with every value measured.
VALID_ID = "d_valid"
VALID_NAME = "Measured cells"
FLAG_COLUMN = "prepare_check"
POLICIES = ("leave_out", "keep")


def policy(document) -> str:
    value = (document.get("working") or {}).get("invalid_policy") or "leave_out"
    return value if value in POLICIES else "leave_out"


def flagged_cells(checks) -> int:
    """How many cells the deep checks found with an unmeasured or invalid value."""
    matrices = (checks or {}).get("matrices") or {}
    m = matrices.get("X") or matrices.get("None") or {}
    sentinel = int((m.get("sentinel") or {}).get("cells") or 0)
    bad = int(m.get("nan") or 0) + int(m.get("posinf") or 0) + int(m.get("neginf") or 0)
    return max(sentinel, int(m.get("nonfinite_cells") or 0) if bad else 0)


def leave_out(notebook_id, document, made, say=None) -> dict | None:
    """Prepare's last calls under the default policy, all through SCIMAP Pro:
    flag each cell (`pp.flagInvalid`, one obs column, no value changed), then
    keep the measured ones as data of their own (`tl.subset`), which new
    steps start on. All cells stays as it is. Returns `{data, left_out}` or
    None when nothing needs leaving out, the policy keeps them, or the
    installed release cannot."""
    from plexora.plugins.scimap.server import adapter, install, store

    say = say or (lambda m: None)
    checks = made.get("checks") or {}
    if policy(document) != "leave_out" or not flagged_cells(checks):
        return None
    if not (install.has_function("pp.flagInvalid") and install.supports("subset")):
        return None
    path = made["path"]
    say("Flagging cells with unmeasured values")
    adapter.execute(path, "pp.flagInvalid", {"label": FLAG_COLUMN}, label=None, writes=(f"obs:{FLAG_COLUMN}",))
    # Plexora's own cache, not the results folder: made again from this rule when gone.
    folder = store.cache_dir(notebook_id) / "data"
    folder.mkdir(parents=True, exist_ok=True)
    target = str(folder / "measured-cells.h5ad")
    where = {FLAG_COLUMN: ["keep"]}
    say("Keeping the measured cells as data of their own")
    adapter.execute(path, "tl.subset", {"where": where, "label": "measured_cells", "outputDir": target,
                                        "layers": True}, derives=True)
    from plexora.plugins.scimap.server import sharing, working

    sharing.fresh_identity(target)  # it carries the id of the file it was made from
    info = working.describe(target, image_column=made.get("image_column"))
    kept = int(info.get("n_cells") or 0)
    total = int(made.get("n_cells") or 0)
    return {"data": {"id": VALID_ID, "name": VALID_NAME, "kind": "subset", "system": True, "path": target,
                     "saved": False, "source": "main", "where": where, "n_cells": kept,
                     "n_images": len(info["images"]) if isinstance(info.get("images"), list) else None,
                     "made_at": time.time()},
            "left_out": {"cells": max(0, total - kept), "column": FLAG_COLUMN, "policy": "leave_out",
                         "reason": "unmeasured or invalid values", "calls": ["pp.flagInvalid", "tl.subset"]}}


def is_clean(document, data_id) -> bool:
    """Whether a data object holds no flagged cell: Measured cells, or a
    subset made from it (or one keeping only `keep`)."""
    from plexora.plugins.scimap.server import notebooks

    seen = set()
    current = data_id or notebooks.MAIN
    while current and current not in seen:
        seen.add(current)
        if current == VALID_ID:
            return True
        obj = notebooks.data_object(document, current)
        if obj is None or current == notebooks.MAIN:
            return False
        if list((obj.get("where") or {}).get(FLAG_COLUMN) or []) == ["keep"]:
            return True
        current = obj.get("source")
    return False


def left_out_block(document, work, tool_id) -> str:
    """Expression steps on data that still holds flagged cells are refused
    with the fix (switch to Measured cells), never fixed silently."""
    from plexora.plugins.scimap.server import notebooks

    record = document.get("working") or {}
    left = record.get("left_out") or {}
    if tool_id not in EXPRESSION_TOOLS or policy(document) != "leave_out" or not left.get("cells"):
        return ""
    if notebooks.data_object(document, VALID_ID) is None:
        return ""
    if is_clean(document, work.get("data_id")):
        return ""
    return (f"{left['cells']:,} cells of this data have unmeasured values; run this step on "
            f"{VALID_NAME} instead")


def left_out_for(document, data_id) -> list:
    """What a run on `data_id` leaves out, for its record and its result."""
    left = (document.get("working") or {}).get("left_out") or {}
    if left.get("cells") and is_clean(document, data_id):
        return [left]
    return []
