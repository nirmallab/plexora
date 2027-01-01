"""The notebook, worked by the assistant: the same steps a person makes.

One call, `analyze`, does what a person does with a step: choose the tool,
set it, run it, open the plots that answer the question and, when asked,
compare the result between groups of samples. Every one of those is the
notebook's own operation (`notebooks.apply_ops`, `run_cell`, `summary`), so
the step that results is an ordinary step: its form opens on the settings
used, it can be changed and run again by hand, and it is exported and
versioned like any other. What the model is sent back is `digest`: the
result as the page words it, cut to what fits in a prompt.

Nothing here knows a tool by name. What a tool is, takes, draws and tests is
`registry.record`; a function without a card is the `function` step.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import json
import logging
import re

from plexora.plugins.scimap.server import lexicon
from plexora.plugins.scimap.server.adapter import RunError

_log = logging.getLogger(__name__)

#: Rows of a table a model is sent; `rows` pages through the rest.
TABLE_ROWS = 12
#: How long one call waits for its step before it says it is still running.
WAIT_SECONDS = 600
#: Fewer images (or patients) than this and the page calls a result a trend (the floor SCIMAP Pro's own tests across
#: images keep), and a step's reply gives their number to weigh it by.
FEW_SAMPLES = 6
#: Statistical steps a `between` can ask for, by what it is given.
_AUTO = "compare"


def _document(notebook_id):
    from plexora.plugins.scimap.server import store

    return store.load(notebook_id)


def _number(notebook, cell_id) -> int | None:
    return next((i + 1 for i, c in enumerate(notebook["cells"]) if c["id"] == cell_id), None)


def step_name(cell) -> str:
    from plexora.plugins.scimap.server import functionstep, plotstep, pystep, tools

    if cell.get("tool") == functionstep.TOOL:
        return functionstep.title((cell.get("params") or {}).get("function"))
    if cell.get("tool") == plotstep.TOOL:
        return plotstep.title(cell.get("params"))
    if cell.get("tool") == pystep.TOOL:
        return pystep.title(cell.get("params"))
    return (tools.TOOLS.get(cell.get("tool")) or {}).get("name") or str(cell.get("tool"))


def _made(cell):
    """What a Python step put into the data, and the packages installed for it."""
    from plexora.plugins.scimap.server import notebooks, pystep

    if cell.get("tool") != pystep.TOOL:
        return None
    eff = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
    return {k: v for k, v in (("in_the_data", pystep.made_words(eff)), ("installed", eff.get("installed"))) if v} or None


# -- what the model reads --------------------------------------------------------------------


def _text(value) -> str:
    if isinstance(value, dict):
        return f"{value.get('strong') or ''}{value.get('rest') or value.get('text') or ''}".strip()
    return str(value or "").strip()


def table(body, name=None, offset=0, limit=TABLE_ROWS) -> dict | None:
    """One of a result's tables as rows of plain values: its main one, or a function step's other ones by name."""
    found = body.get("table") if not name else \
        next((t for t in [body.get("table"), *(body.get("tables") or [])] if t and t.get("name") == name), None)
    if not found or not found.get("rows"):
        return None
    rows = _passed_first(found)
    offset, limit = max(0, int(offset or 0)), max(1, min(int(limit or TABLE_ROWS), 200))
    return {"columns": [c["label"] for c in found["columns"]], "rows": rows[offset:offset + limit],
            "of": found.get("total") or len(rows), **({"from": offset} if offset else {})}


def _passed_first(found) -> list:
    """A tested table's rows with those that pass on top: ordered by effect, the one gene of 980 that differs stood below
    twenty that do not (2026-12-30)."""
    at = next((i for i, c in enumerate(found["columns"]) if str(c.get("label")).casefold() in ("adjusted p", "corrected p", "fdr")), None)
    if at is None:
        return found["rows"]

    def passes(row):
        return isinstance(row[at], (int, float)) and row[at] < 0.05
    return sorted(found["rows"], key=lambda r: not passes(r))


def saved_as(notebook_id, cell_id) -> str | None:
    """The name a step's result has in the data."""
    from plexora.plugins.scimap.server import notebooks

    return ((notebooks._shown_run(notebooks._find(_document(notebook_id), cell_id)) or {}).get("effective") or {}).get("label")  # noqa: SLF001


def typical_rows(body) -> dict | None:
    """A table with a row for each group in each image, longer than what is sent, as one row a group: the median over
    the images of each share, and in how many images it is above 0. Else the first image's rows stand for the result."""
    from statistics import median

    whole = body.get("table") or {}
    columns, rows = whole.get("columns") or [], whole.get("rows") or []
    at = next((i for i, c in enumerate(columns) if str(c.get("label")).casefold() in ("image", "sample")), None)
    if at != 1 or len(rows) <= TABLE_ROWS or columns[0].get("num") or whole.get("total", len(rows)) > len(rows):
        return None
    groups: dict = {}
    for row in rows:
        groups.setdefault(row[0], []).append(row)
    if len(groups) < 2 or max(map(len, groups.values())) < 2:
        return None
    shares = [i for i, c in enumerate(columns) if c.get("num") and "%" in str(c["label"])]
    if not shares:
        return None
    out = []
    for name, held in groups.items():
        line = [name, len(held)]
        for i in shares:
            values = [float(r[i]) for r in held if isinstance(r[i], (int, float))]
            line += [round(median(values), 2), sum(v > 0 for v in values)] if values else [None, None]
        out.append(line)
    return {"columns": [columns[0]["label"], "images", *(x for i in shares for x in (
        f"{columns[i]['label']}, median image", f"images with {columns[i]['label'].replace('% ', 'any ', 1)}"))],
        "rows": out[:2 * TABLE_ROWS], "of": len(out), "each_image": "Rows for one group or image: scimap_read_notebook with `find`."}


def main_table(body, rows=TABLE_ROWS, about=None) -> dict | None:
    """What a step found, as rows: its own table, or the one its groups, pairs or shares make. `about`: the names the
    question is about, `[[name, ...], ...]`; their rows come first, more of them than `rows` when there are."""
    held = (body.get("enrichment") or {}).get("table") or {}
    if held.get("rows") and (body.get("contract") or {}).get("reference") and not body.get("table"):
        body = {**body, "table": held}    # one place against another in the same images: the ratios and their p, not the shares
    if not about:
        return (typical_rows(body) if rows == TABLE_ROWS else None) or table(body, limit=rows) or _group_rows(body) or _pair_rows(body, rows) or _nearest_rows(body, rows) or _share_rows(body)
    whole = body.get("table") or {}
    found = {"columns": [c["label"] for c in whole["columns"]], "rows": whole["rows"], "of": whole.get("total") or len(whole["rows"])} \
        if whole.get("rows") else _group_rows(body) or _pair_rows(body, 100_000) or _nearest_rows(body, 100_000) or _share_rows(body)
    if not found:
        return None
    asked = [r for r in found["rows"] if any(names_all(r, names) for names in about)]
    rest = [r for r in found["rows"] if r not in asked] if len(found["rows"]) <= 5000 else found["rows"]
    held = asked[:max(rows, 2 * TABLE_ROWS)]
    return {**found, "rows": [*held, *rest[:max(0, rows - len(held))]]}


def found_rows(body, names) -> dict:
    """The rows of a result about all of `names`; words of one phrase ("T cell Macrophage") are looked for singly."""
    whole = main_table(body, 100_000, about=[names]) or {"columns": [], "rows": []}
    rows = [r for r in whole["rows"] if names_all(r, names)]
    if not rows:
        words = {w.casefold() for n in names for w in re.findall(r"\w+", str(n))}
        rows = [r for r in whole["rows"]
                if words <= set(re.findall(r"\w+", " ".join(v for v in r if isinstance(v, str)).casefold()))]
    return {"columns": whole["columns"], "rows": rows[:60], "of": len(rows), "found_by": " + ".join(names)}


def names_all(row, names) -> bool:
    """Whether a row of a table is about all of `names`: each is in one of its words, the longest name matched first
    ("CD8 T cell" is not "T cell")."""
    left = "\0".join(str(v) for v in row if isinstance(v, str)).casefold()
    for name in sorted((str(n).casefold() for n in names), key=len, reverse=True):
        at = left.find(name)
        if at < 0:
            return False
        left = left[:at] + "\1" + left[at + len(name):]
    return bool(names)


def _group_rows(body) -> dict | None:
    """The groups a labelling step made, as a small table."""
    groups = body.get("groups")
    if body.get("table") or not isinstance(groups, list) or not groups or not isinstance(groups[0], dict):
        return None
    total = body.get("n_cells") or sum(int(g.get("count") or 0) for g in groups) or 1
    names = {str(r.get("cluster")): (r.get("suggested") or r.get("name")) for r in body.get("names") or []
             if isinstance(r, dict)}
    rows = [[g.get("name") or g.get("id"), g.get("count"), round(100.0 * float(g.get("count") or 0) / total, 1)]
            + ([names.get(str(g.get("id")))] if names else []) for g in groups]
    columns = ["group", "cells", "% of cells"] + (["suggested name"] if names else [])
    if names:
        # Why a cluster has that name, or none: "Cannot separate T cell from B cell" was on the page and never told.
        high, why = body.get("top_markers") or [], {str(r.get("cluster")): r.get("notes") or [] for r in body["names"] if isinstance(r, dict)}
        columns += ["highest in it", "what its markers say"]
        rows = [[*r, ", ".join(map(str, high[i])) if len(high) == len(groups) else None,
                 "; ".join(why.get(str(g.get("id"))) or [])[:220] or None] for i, (r, g) in enumerate(zip(rows, groups))]
    return {"columns": columns, "rows": rows[:TABLE_ROWS * (3 if names else 2)], "of": len(rows)}


#: How many of a group's markers one line names.
_LEADERS = 8


def _leaders(body) -> dict | None:
    """Find markers over several groups: each group's leading markers in one line, which its long table (every gene of
    every group) shows of the first group only."""
    tops, whole = body.get("tops"), body.get("table") or {}
    if not isinstance(tops, dict) or len(tops) < 3:
        return None
    at = {c.get("key"): i for i, c in enumerate(whole.get("columns") or [])}
    held: dict = {}
    if {"group", "marker", "pct", "pctdiff"} <= set(at) and (whole.get("total") or 0) <= len(whole.get("rows") or []):
        for row in whole["rows"]:
            mine = held.setdefault(str(row[at["group"]]), [])
            if len(mine) < _LEADERS and isinstance(row[at["pct"]], (int, float)) and isinstance(row[at["pctdiff"]], (int, float)):
                mine.append(f"{row[at['marker']]} {row[at['pct']]:.0f}% ({row[at['pct']] - row[at['pctdiff']]:.0f}%)")
    return {"reads": "The leading markers of each group" + (", and in how many of its cells (of the rest)" if held else "")
                     + ". All of one group or gene: scimap_read_notebook with `find`.",
            **{g: ", ".join(held.get(g) or map(str, names)) for g, names in list(tops.items())[:60]}}


#: SCIMAP Pro's words for a cluster whose markers name two kinds of cell.
def _to_split(body) -> str | None:
    """The clusters that hold more than one kind of cell, by their markers: a broad name for them loses both kinds."""
    from plexora.plugins.scimap.server import headlines

    found = {k: f"{k} ({kinds})" for k, kinds in headlines.two_kinds(body).items()}
    return (f"Cluster{'s' if len(found) > 1 else ''} {', '.join(found.values())}: more than one kind of cell, by the markers. Split "
            f"{'them' if len(found) > 1 else 'it'} before naming: `cluster` with settings within: \"{body.get('column')}\", parts: "
            f"{json.dumps(list(found))}. The new column holds the parts and every other cluster as it was, so name that one, each part by "
            "its own markers.") if found else None


def _share_rows(body) -> dict | None:
    """The share of each cell type: per sample group (the median image) when the data have groups, per value it was
    split by, or over all images. The largest types first."""
    kinds, shares = body.get("categories"), body.get("pcts")
    if body.get("table") or not kinds or not shares or "pooled_pcts" not in body:
        return None
    from statistics import median

    order = sorted(range(len(kinds)), key=lambda k: -body["pooled_pcts"][k])
    groups = body.get("image_groups") or {}
    split = [str(r) for r in body.get("rows") or []] if body.get("split") else []
    if groups:
        names = sorted(set(groups.values()))
        rows_of = {g: [i for i, image in enumerate(body["images"]) if groups.get(image) == g] for g in names}
        columns = [f"% of cells, {g} (median of {len(rows_of[g])} images)" for g in names]
        cells = [[round(float(median(shares[i][k] for i in rows_of[g])), 2) for g in names] for k in order]
    elif split and len(split) <= 8:
        columns, cells = [f"% of cells, {s}" for s in split], \
            [[round(float(shares[i][k]), 2) for i in range(len(split))] for k in order]
    else:
        columns, cells = ["% of all cells"], [[round(float(body["pooled_pcts"][k]), 2)] for k in order]
    return {"columns": ["cell type", *columns], "of": len(order),
            "rows": [[kinds[k], *held] for k, held in zip(order, cells)][:TABLE_ROWS * 2]}


#: How many of a cell type's clusters are listed, and the share of its cells below which one is left out of the list.
_MOST, _WORTH = 3, 0.1


def _set_against(names, kinds, clusters, counts) -> dict | None:
    """Where the cells of each label fall among the clusters, from `counts` (a row a cluster, a column a label): counts
    and shares only, for every label alike, the one of the cells no rule named among them. What they mean is not said."""
    if not kinds or not counts:
        return None

    def called(cluster):
        return f"{cluster} ({names[str(cluster)]})" if str(cluster) in names else str(cluster)

    types = []
    for k, kind in enumerate(kinds):
        total = sum(row[k] for row in counts)
        if not total:
            continue
        top = sorted(((row[k] / total, row[k] / (sum(row) or 1), c) for row, c in zip(counts, clusters)), reverse=True)
        held = [f"{100 * share:.0f}% in cluster {called(c)}, where {100 * inside:.0f}% of the cells are called this"
                for share, inside, c in top[:_MOST] if share >= _WORTH]
        types.append({"type": kind, "cells": int(total), "found_in": held or f"under {100 * _WORTH:.0f}% in every cluster"})
    return {"types": types}


def _second_look(notebook_id, clustered, *, by) -> dict | None:
    """After the assistant clustered cells that already have types from gates: the two columns counted side by side.
    A count of what is there, so no step is made for it."""
    import numpy as np

    from plexora.plugins.scimap.server import notebooks, secondlook, working

    if (by or {}).get("kind") != "assistant":
        return None
    document = _document(notebook_id)
    data_id = notebooks.data_id_of(document, clustered)
    typed = next((c for c in reversed(document["cells"]) if c.get("tool") == "celltypes"
                  and notebooks.data_id_of(document, c) == data_id and _state(notebook_id, c["id"]) == "done"), None)
    if typed is None:
        return None

    def label(cell_id):
        run = notebooks._shown_run(notebooks._find(document, cell_id)) or {}  # noqa: SLF001
        return (run.get("effective") or {}).get("label")

    work = notebooks.work_for(document, clustered)
    if not work.get("path") or not label(typed["id"]) or not label(clustered):
        return None
    with working.read_turn(work["path"]), secondlook._Cells(work["path"]) as cells:  # noqa: SLF001
        types, groups = cells.codes(str(label(typed["id"]))), cells.codes(str(label(clustered)))
    if types is None or groups is None:
        return None
    both = (types[0] >= 0) & (groups[0] >= 0)
    counts = np.zeros((len(groups[1]), len(types[1])), dtype=np.int64)
    np.add.at(counts, (groups[0][both], types[0][both]), 1)
    named = {str(r.get("cluster")): r.get("name") for r in notebooks.summary(notebook_id, clustered).get("names") or []
             if isinstance(r, dict) and r.get("name")}
    return _set_against(named, types[1], groups[1], counts.tolist())


def between(body) -> bool:
    """Whether a result is a test between samples, each counted once: what a sentence about groups of them rests on."""
    unit, contract = (body.get(k) if isinstance(body.get(k), dict) else {} for k in ("unit", "contract"))
    return bool(contract.get("tested")) or unit.get("describes") is False


#: Said with a test that counted images where nothing says which patient an image is from.
IMAGES_AS_SAMPLES = "Each image counted as one sample. No column says which images are one patient."


def images_as_samples(document, body) -> str | None:
    """`IMAGES_AS_SAMPLES` for a test between samples that counted each image once where no column a person named,
    and none named for the patient, says which images are one patient: a guess nobody confirmed. Else None."""
    from plexora.plugins.scimap.server import headlines, notebooks, tools

    unit = body.get("unit") if isinstance(body.get("unit"), dict) else {}
    if not between(body) or (unit.get("n_images") or 0) <= 1:
        return None
    try:
        work = notebooks.work_of(document, document.get("data_current"))
        if unit.get("unit") == headlines._words(work).get("sample") \
                and not tools.unit_said(document, work, tools.column_roles(document, work)):  # noqa: SLF001
            return IMAGES_AS_SAMPLES
    except Exception:  # noqa: BLE001 -- the result is told without it
        pass
    return None


def _few(body) -> str | None:
    """How many images or patients stand behind a result between cell types, when they are few: the count, and nothing
    about what a test on them can show. That depends on the design and the effect, and is the reader's to weigh."""
    unit = body.get("unit") if isinstance(body.get("unit"), dict) else {}
    n = unit.get("n") or unit.get("n_images")
    if not isinstance(body.get("pairs"), list) or not n or n >= FEW_SAMPLES:
        return None
    what = str(unit.get("unit") or "image").replace("_", " ")
    return f"{n} {what}{'' if n == 1 else 's'} behind this."


#: The column of a pair's p against chance inside images, named so that it is not read as evidence for the pair.
PAIR_P = "p against chance inside images (nearly any pair passes: not evidence)"


def _pair_rows(body, limit=TABLE_ROWS) -> dict | None:
    """The pairs of cell types a spatial step set against chance, furthest from it first: its matrix as rows. The p is
    of the pair against chance inside images, which nearly any pair of real tissue passes: its column says so, and the
    rows are not ranked by it."""
    pairs = body.get("pairs")
    if body.get("table") or not isinstance(pairs, list) or not pairs or "log_ratio" not in (pairs[0] or {}):
        return None
    ranked = sorted((r for r in pairs if r.get("log_ratio") is not None), key=lambda r: -abs(r["log_ratio"]))
    rows = [[f"{r['from']} next to {r['to']}", round(2 ** r["log_ratio"], 2),
             f"{r.get('above')} of {r.get('n_images')} {'pieces of tissue' if body.get('pieces') else 'images'}", r.get("p_adjusted")] for r in ranked[:limit]]
    columns = ["pair", "times chance", "above chance in", PAIR_P]
    return {"columns": columns, "of": len(pairs), "rows": rows}


def _nearest_rows(body, limit=TABLE_ROWS) -> dict | None:
    """The distances of Spatial distance as rows, each pair against chance, the clearest first. Only the two ends of them
    were told, so a question about any other pair was answered from those (2026-12-30)."""
    pairs = body.get("null")
    if body.get("table") or not isinstance(pairs, list) or not pairs or not {"from", "to", "observed", "log_ratio"} <= set(pairs[0]):
        return None
    unit = str(body.get("distance_unit") or "px").replace("um", "µm")
    per = body.get("pixel_size") if unit == "px" and isinstance(body.get("pixel_size"), (int, float)) else None
    unit, per = ("µm", per) if per else (unit, 1)
    ranked = sorted((r for r in pairs if r.get("log_ratio") is not None and not r.get("left_out")), key=lambda r: -abs(r["log_ratio"]))
    if not ranked:
        return None
    rows = [[f"{r['from']} to the nearest {'other ' if r['from'] == r['to'] else ''}{r['to']}", round(r["observed"] * per, 1), round(r["expected"] * per, 1),
             round(2 ** r["log_ratio"], 2), f"{r.get('below')} of {r.get('n_images')} images", r.get("p_adjusted")] for r in ranked[:limit]]
    columns = ["pair", f"median {unit}", f"by chance, {unit}", "times chance (below 1: closer)", "closer in", PAIR_P]
    return {"columns": columns, "of": len(ranked), "rows": rows}


#: Said with a comparison of shares: its ratio and the two medians are two measures, and may not divide into each other.
_RATIO = "The ratio is the typical one over all pairs of samples, not one median divided by the other."


def digest(notebook_id, cell_id, *, rows=TABLE_ROWS, about=None) -> dict:
    """A finished step in the page's own words: what it found, over how many samples, what it cannot say, its
    first rows, and the plots it can open."""
    from plexora.plugins.scimap.server import cellsets, everyimage, notebooks, views

    document = _document(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    body = notebooks.summary(notebook_id, cell_id)
    contract = body.get("contract") if isinstance(body.get("contract"), dict) else {}
    said = [n.get("text") for n in body.get("notes") or [] if isinstance(n, dict) and n.get("text")
            and n.get("kind") != "design"]  # `check` says it
    said += [_text(w) for w in body.get("warnings") or []]
    if contract.get("effect") == "log2ShareRatio":
        said.insert(0, _RATIO)
    out = {
        "step": _number(document, cell_id), "cell_id": cell_id, "tool": cell["tool"], "name": step_name(cell),
        "result": (_planned(notebook_id).get(cell_id, "") + (_text(body.get("headline")) or "")).strip() or None, "over": (body.get("unit") or {}).get("text"),
        "strength": _few(body), "tested_between_samples": between(body),
        "reading": _text((body.get("interpretation") or {})) or None,
        "check": _text(body.get("check")) or None,
        "to_split": _to_split(body), "top_markers": (leaders := _leaders(body)),
        "notes": said[:6], "table": None if leaders and not about and rows == TABLE_ROWS else main_table(body, rows, about),
        "printed": body.get("printed"), "made": _made(cell),
        "other_tables": [t["name"] for t in body.get("tables") or [] if t.get("name")]
        + ([everyimage.NAME] if everyimage.table(notebook_id, body) else []),
        "saved_as": (((notebooks._shown_run(cell) or {}).get("effective") or {}).get("label")),  # noqa: SLF001
    }
    gap = contract.get("not_tested") if isinstance(contract.get("not_tested"), dict) else {}
    if gap.get("testable") and not out["tested_between_samples"]:
        # A fact, as it stands: the groups were set side by side, a test across them could run, and none did.
        names = [str(g) for g in gap["groups"]]
        out["not_tested"] = f"A comparison between {', '.join(names[:-1])} and {names[-1]} can be tested; none was run."
    guessed = images_as_samples(document, body)
    if guessed:
        out["sample"] = guessed
    if cell["tool"] == "regions":
        out.update(_labeled(notebook_id, cell_id))
    if cell["tool"] in ("regions", "outline", "aggregates") and out["saved_as"]:
        out["in_words"] = cellsets.places(notebooks.work_of(document, document.get("data_current")), out["saved_as"])
    shown = {p.get("view"): p.get("opts") or {} for p in cell.get("views") or []}
    family = views.FAMILY.get(cell["tool"])
    try:
        run, work, effective, display = _drawing(notebook_id, document, cell)
        offered = views.offered(cell["tool"], views.context(cell["tool"], effective, work, display))
        context = views.context(cell["tool"], effective, work, display)
        shown = shown or {p["view"]: p["opts"] for p in views.default_panels(cell["tool"], context)}
        drawn = {v.id: {k: s for k, s in {**views.defaults(v, context), **shown[v.id]}.items() if k in _TOLD and s}
                 for v in offered if v.id in shown}
        for held in drawn.values():
            if "image_group" in held and held["image_group"] not in context.image_groups:
                out["notes"] = [*out["notes"], f"The plot is not grouped by {held.pop('image_group')}: this SCIMAP "
                                               "Pro draws the images in name order."]
    except Exception:  # noqa: BLE001 -- the numbers are the answer; the plots are listed when they can be
        offered, drawn = views.CATALOGUE.get(family, ()), {}
        display = {}
    mode = (document.get("working") or {}).get("data_mode")
    out["plots"] = [{"view": v.id, "name": lexicon.fill(v.name, mode), **({"shows": lexicon.fill(v.hint, mode)} if v.hint else {}), **({"open": True} if v.id in shown else {}),
                     **({"colored_by": colored} if v.kind == "embedding" and family == "embedding"
                        and (colored := _colors_shown(cell, v, display)) else {}),
                     **({"settings": drawn[v.id]} if drawn.get(v.id) else {})}
                    for v in offered if v.id not in ("overlay", "table")]
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


def read(notebook_id, cell_id, **how) -> dict:
    """`digest`, and first what does not fit in the data the step rests on (`secondlook`)."""
    from plexora.plugins.scimap.server import secondlook

    noticed = _also("What the result rests on was not looked over", lambda: secondlook.of(notebook_id, cell_id))
    unsplit = _also("The named clusters were not looked over", lambda: _unsplit(notebook_id, cell_id))
    return {**({"noticed": noticed} if isinstance(noticed, list) and noticed else {}),
            **({"not_finished": unsplit} if isinstance(unsplit, str) else {}), **digest(notebook_id, cell_id, **how)}


def _unsplit(notebook_id, cell_id) -> str | None:
    """After clusters were named: those that hold two kinds of cell and that nobody clustered again."""
    from plexora.plugins.scimap.server import notebooks, store

    document = _document(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    if cell.get("tool") != "name_groups":
        return None

    def ran(c):
        return (notebooks._shown_run(c) or {}).get("effective") or {}  # noqa: SLF001

    source = (ran(cell).get("inputs") or {}).get("source") or (cell.get("params") or {}).get("source")
    made = next((c for c in document["cells"] if c.get("tool") == "cluster" and ran(c).get("label") == source), None)
    if made is None or any(source in str(c.get("params") or {}) if c.get("tool") == "subset" else
                           c.get("tool") == "cluster" and (c.get("params") or {}).get("within") == source for c in document["cells"]):
        return None
    # As it was found: once named, the step's own summary is of the named groups.
    said = _to_split(store.get_result(notebook_id, notebooks._shown_run(made)["run_id"]) or {})  # noqa: SLF001
    return said and said.replace(" before naming", " now, it needs nobody's yes")


def _colors_shown(cell, view, display):
    """What a UMAP on the page is colored by: a list when it is there more than once."""
    main = (cell.get("params") or {}).get("color") or display.get("color")
    each = [(p.get("opts") or {}).get("color") or main for p in cell.get("views") or [] if p.get("view") == view.id]
    each = [c for c in dict.fromkeys(each) if c]
    return each if len(each) > 1 else (each or [main])[0]


def _labeled(notebook_id, cell_id) -> dict:
    """What the ROIs step wrote: the cells in each category of each column."""
    from plexora.plugins.scimap.server import regionstep

    made = regionstep.outcome(notebook_id, cell_id)
    if not made:
        return {}
    rows = [[c["name"], g["label"], g["cells"]] for c in made["columns"] for g in c["groups"]]
    return {"result": f"{sum(r[2] for r in rows if r[0] == rows[0][0]):,} of {made['cells']:,} cells are in an ROI." if rows
            else "No cell is in an ROI.", "table": {"columns": ["column", "ROIs", "cells"], "rows": rows[:40], "of": len(rows)}}


#: Rows of a plot's numbers a model is sent with a result; `plot` of scimap_read_notebook pages through the rest.
PLOT_ROWS = 40


def _round(value):
    if isinstance(value, bool) or value is None:
        return None if value is None else value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return re.sub(r"<[^>]+>", " ", str(value)).strip()[:120]
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return int(number) if number == int(number) and abs(number) < 1e15 else float(f"{number:.4g}")


def _axis_said(layout, trace, which) -> str:
    name = str(trace.get(f"{which}axis") or which)
    title = (layout.get(f"{which}axis{name[1:]}") or {}).get("title")
    text = title.get("text") if isinstance(title, dict) else title
    return re.sub(r"<[^>]+>", " ", str(text or "")).strip()


def _ticks(layout, trace, which) -> dict:
    """`{position: name}` of an axis whose groups are drawn at whole numbers (0, 1, 2) with their names as ticks."""
    from plexora.plugins.scimap.server.figures import _decode

    name = str(trace.get(f"{which}axis") or which)
    axis = layout.get(f"{which}axis{name[1:]}") or {}
    at, text = _decode(axis.get("tickvals")), _decode(axis.get("ticktext"))
    if at is None or text is None or len(at) != len(text):
        return {}
    named = {_round(a): _round(t) for a, t in zip(at, text)}
    # Ticks that write the number itself (10 as "10", 1000 as "1k") name nothing.
    return named if all(isinstance(t, str) and not re.fullmatch(r"[-+\d.,eEkKM%\s−]*", t) for t in named.values()) else {}


def _in_percent(axis) -> bool:
    """An axis or a color bar that writes the fraction 0.04 as "4%"."""
    return str((axis or {}).get("tickformat") or "").endswith("%")


def _said_as(title, axis):
    return f"{title} (%)" if _in_percent(axis) and "%" not in str(title) else title


def _shown_as(value, axis):
    """A number as the plot writes it: a share kept as 0.0388 under "% of cells" was read as 0.04%."""
    return value * 100 if _in_percent(axis) and isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _wide(found) -> dict:
    """A long table of one value per pair (each cell type in each image) as a grid: the same numbers in a third of the
    room, so that none is cut off."""
    rows, columns = found["rows"], found["columns"]
    if len(columns) != 3 or len(rows) < 9:
        return found
    down, across = list(dict.fromkeys(r[0] for r in rows)), list(dict.fromkeys(r[1] for r in rows))
    held = {(r[0], r[1]): r[2] for r in rows}
    if len(held) < len(rows) or min(len(down), len(across)) < 2 or len(down) * len(across) > 1.6 * len(rows) \
            or not all(isinstance(v, str) for v in (*down, *across)):
        return found
    names = columns[:2]
    if len(across) > len(down):
        down, across, names, held = across, down, names[::-1], {(b, a): v for (a, b), v in held.items()}
    if len(across) > 40:
        return found
    return {"value": columns[2], "columns": [names[0], *across], "across": names[1],
            "rows": [[d, *(held.get((d, a)) for a in across)] for d in down], "of": len(down)}


def drawn_table(entry) -> dict | None:
    """The numbers a plot draws, as rows: its own table, else what its marks stand for (`{columns, rows, of}`)."""
    from plexora.plugins.scimap.server.figures import _decode

    held = entry.get("table")
    if isinstance(held, dict) and held.get("rows"):
        return {"columns": [c.get("label") if isinstance(c, dict) else str(c) for c in held.get("columns") or []],
                "rows": [[_round(v) for v in row] for row in held["rows"]], "of": len(held["rows"])}
    figure = entry.get("figure") or {}
    layout, rows, columns = figure.get("layout") or {}, [], None
    maps = [t for t in figure.get("data") or [] if t.get("type") == "heatmap"]
    # Gray squares ("p ≥ 0.05") are a map of their own over the one with the scale: a mark on a pair, not its value.
    marks = [t for t in maps if t.get("showscale") is False] if any(t.get("showscale") is not False for t in maps) else []
    marked = {}

    def listed(value):
        value = _decode(value)
        return [] if value is None else value.tolist() if hasattr(value, "tolist") else list(value) \
            if isinstance(value, (list, tuple)) else [value]

    for trace in figure.get("data") or []:
        kind, name = trace.get("type"), _round(trace.get("name") or "")
        x, y = listed(trace.get("x")), listed(trace.get("y"))
        if trace.get("showlegend") and x == [None]:
            continue
        for which, held in (("x", x), ("y", y)):
            names = _ticks(layout, trace, which)
            if names and kind != "heatmap":
                # A point drawn beside its group's place (spread out so that it can be seen) is the group's.
                held[:] = [names.get(_round(v), names.get(round(v), v) if isinstance(v, (int, float)) and v == v else v) for v in held]
        if kind == "heatmap":
            z = listed(trace.get("z"))
            if any(trace is t for t in marks):
                marked.update({(_round(y[i] if i < len(y) else i), _round(x[j] if j < len(x) else j)): name
                               for i, line in enumerate(z) for j, v in enumerate(line) if v is not None and v == v})
                continue
            bar = ((trace.get("colorbar") or {}).get("title") or {})
            scale = trace.get("colorbar")
            said = _said_as(_round((bar.get("text") if isinstance(bar, dict) else bar) or name or "value"), scale)
            columns = columns or [_axis_said(layout, trace, "y") or "row", _axis_said(layout, trace, "x") or "column", said]
            rows += [[_round(y[i] if i < len(y) else i), _round(x[j] if j < len(x) else j), _round(_shown_as(v, scale))]
                     for i, line in enumerate(z) for j, v in enumerate(line) if v is not None and v == v]
        elif kind in ("bar", "scatter", "scattergl", "box", "violin") and not maps:
            wide, tall = (layout.get(f"{w}axis{str(trace.get(f'{w}axis') or w)[1:]}") for w in "xy")
            columns = columns or ["series", _said_as(_axis_said(layout, trace, "x") or "x", wide),
                                  _said_as(_axis_said(layout, trace, "y") or "y", tall)]
            if kind in ("box", "violin") and len(y) != len(x):
                x = x or [trace.get("x0") or trace.get("name")] * len(y)
                y = y or [trace.get("y0") or trace.get("name")] * len(x)
            rows += [[name, _round(_shown_as(a, wide)), _round(_shown_as(b, tall))] for a, b in zip(x, y)
                     if a is not None and b is not None]
    if marked and columns:
        valued = {(r[0], r[1]) for r in rows}
        rows = [[*r, marked.get((r[0], r[1]))] for r in rows] + [[*pair, None, said] for pair, said in marked.items() if pair not in valued]
        columns = [*columns, "marked"]
    return {"columns": columns, "rows": rows, "of": len(rows)} if rows else None


def plot_numbers(notebook_id, cell_id, view, opts=None, *, offset=0, rows=PLOT_ROWS, find=None) -> dict:
    """What a plot shows, as numbers and in the page's words. The plot is drawn (or read where it was drawn before).
    `find`: only the rows, or the columns, about these names."""
    from plexora.plugins.scimap.server import notebooks

    entry = notebooks.view_for(notebook_id, cell_id, view, opts or {})
    if entry.get("error") or entry.get("unavailable"):
        return {"view": view, "not_drawn": entry.get("error") or entry["unavailable"]}
    found = drawn_table(entry)
    out = {"view": view, "title": entry.get("title"), "note": entry.get("note"),
           "says": [s.get("text") for s in entry.get("in_result") or [] if isinstance(s, dict)][:5]}
    if found:
        found = _wide(found)
        if find:
            kept = found_rows({"table": {"columns": [{"label": c} for c in found["columns"]], "rows": found["rows"]}}, find)
            asked = {str(f).casefold() for f in find}
            at = [i for i, c in enumerate(found["columns"]) if str(c).casefold() in asked]
            if not kept["rows"] and at:    # asked for by a column's name: that column, beside what names the rows
                names = [i for i in range(len(found["columns"])) if any(isinstance(r[i], str) for r in found["rows"][:5])]
                keep = [*names, *(i for i in at if i not in names)]
                kept = {"columns": [found["columns"][i] for i in keep], "rows": [[r[i] for i in keep] for r in found["rows"]]}
            found = {**found, **{k: kept[k] for k in ("columns", "rows")}}
        offset, rows = max(0, int(offset or 0)), max(1, min(int(rows or PLOT_ROWS), 200))
        out["table"] = {**found, "rows": found["rows"][offset:offset + rows], **({"from": offset} if offset else {})}
    elif entry.get("scatter") or entry.get("image"):
        out["look"] = "Drawn from every cell or as a picture: scimap_look_at_plot shows it."
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


def _drawn_now(notebook_id, cell_id, panels) -> list:
    """The numbers behind the plots just asked for: the answer is often in one of them, and not in the table."""
    out = []
    for panel in panels[:2]:
        try:
            out.append(plot_numbers(notebook_id, cell_id, panel["view"], panel["opts"]))
        except Exception:  # noqa: BLE001 -- the step's own table stands without it
            continue
    return out


#: The settings of an open plot worth telling: what it is grouped by and what it is about.
_TOLD = ("image_group", "from", "to", "split", "groupby", "extra")


def _drawing(notebook_id, document, cell):
    from plexora.plugins.scimap.server import notebooks, tools, views

    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    work = notebooks.work_for(document, cell)
    display = dict((run.get("effective") or {}).get("display") or {})
    if cell["tool"] in views.BY_IMAGE_GROUPS and len(work.get("images") or ()) > 1:
        # As the page has it (notebooks._figure_inputs): without them a plot grouped by arm was said not to be.
        display["image_groups"] = tools.image_groups(document, work)
        display["images_by"] = tools.images_stood_by(document, work)
    return run, work, run.get("effective") or {}, display


def outline(notebook_id) -> dict:
    """The whole notebook in a page of text: the data, each step in one line with what it found, and what could
    come next -- what the page's own sidebar shows."""
    from plexora.plugins.scimap.server import notebooks, tools

    shown = notebooks.view(notebook_id)
    nb, work = shown["notebook"], shown["working"]
    groupings, numbers, roles = [], [], shown.get("roles") or {}
    images = {str(i) for i in work.get("images") or []}
    own = _workings(notebook_id, nb)
    for c in work.get("columns") or []:
        if c["name"] in own:
            continue
        if c.get("kind") == "category":
            values = [str(v) for v in c.get("categories") or []]
            if len(values) < 2 and c["name"] not in _SAYS_IMAGE:
                continue  # one value everywhere tells nothing apart
            if len(images) > 1 and set(values) == images:
                continue  # the image's own name again: `image_names` lists them
            if _PIECES.match(c["name"]):
                continue  # named like the images (image_s1), and not them
            # Cell types are named to the last one: a type the outline leaves out is one the model gates again.
            most = TYPES_NAMED if roles.get(c["name"]) in LABELLED else GROUPS_NAMED
            groupings.append(f"{c['name']} ({c.get('n') or len(values)}: {', '.join(values[:most])}"
                             + (", …" if len(values) > most else "") + ")")
        else:
            numbers.append(c["name"])
    markers = work.get("markers") or []
    lines, planned = [], _planned(notebook_id, shown)
    for i, c in enumerate(nb["cells"], 1):
        if c["tool"] == "prepare":
            lines.append(f"{i}. Prepare data [{c['id']}]: {c['state']}")
            continue
        found = _said(notebook_id, c)
        who = "assistant" if (c.get("by") or {}).get("kind") == "assistant" else "person"
        why = (c.get("stale") or {}).get("reason") if c["state"] == "outdated" else None
        lines.append(f"{i}. {step_name(c)} [{c['id']}, {c['tool']}, {who}]: {c['state']}"
                     + (f" ({why})" if why else "")
                     + (f"; {', '.join(map(str, c['chips'][:4]))}" if c.get("chips") else "")
                     + (f". {planned.get(c['id'], '')}{found}" if found else ""))
    ready = [i for i, v in shown["availability"].items()
             if v.get("enabled") and i in tools.TOOLS and not tools.TOOLS[i].get("viewer")]
    blocked = {i: v.get("reason") for i, v in shown["availability"].items()
               if i in tools.TOOLS and not tools.TOOLS[i].get("retired") and not v.get("enabled") and not v.get("hidden") and v.get("reason")}
    noticed, looked_at = _noticed(notebook_id)
    return {"title": nb["title"], **({"noticed": noticed} if noticed else {}), **({"looked_at": looked_at} if looked_at else {}),
            "data": {"cells": work.get("n_cells"), "images": len(work.get("images") or []),
                     "image_column": work.get("image_column"),
                     **({"image_names": names[:IMAGES_NAMED] + (["…"] if len(names) > IMAGES_NAMED else [])}
                        if len(names := [str(i) for i in work.get("images") or []]) > 1 else {}),
                     **({"new_steps_on": on} if (on := _new_steps_on(notebook_id)) else {}),
                     **({"left_out_from_now_on": [f"{e['column']}: {', '.join(map(str, e['values']))}"
                                                  + (f" ({e['why']})" if e.get("why") else "") for e in gone]}
                        if (gone := left_out(_document(notebook_id))) else {}),
                     "markers": markers[:60] + (["…"] if len(markers) > 60 else []), "n_markers": len(markers),
                     "groupings": groupings[:40], **_facts(notebook_id, work, shown),
                     **({"samples": held} if (held := _design(notebook_id)) else {}),
                     **({"design": wrong} if (wrong := _design_warnings(notebook_id)) else {}), "number_columns": numbers[:30], "prepared": bool(work.get("exists"))},
            "steps": lines, "ready": ready, "blocked": blocked,
            **({"other_notebooks": theirs} if (theirs := _theirs(notebook_id)) else {}),
            **({"study": kept} if (kept := _study(notebook_id)) else {}),
            **({"questions": asked} if (asked := _questions(notebook_id, shown)) else {}),
            **({"not_settled": left} if (left := _not_settled(notebook_id)) else {}),
            **({"ideas": offered} if (offered := _ideas(notebook_id)) else {})}


def _not_settled(notebook_id) -> list:
    """What a second reading of a conclusion asked and nobody settled (review.py)."""
    from plexora.plugins.scimap.server import review

    return review.open_points(notebook_id)


def _noticed(notebook_id) -> tuple:
    """What does not fit in the gates and cell types in use, and what somebody already looked at."""
    from plexora.plugins.scimap.server import secondlook

    held = secondlook.settled(_document(notebook_id))
    found = _also("The gates and cell types were not looked over", lambda: secondlook.of(notebook_id))
    return (found if isinstance(found, list) else [],
            [f"{d.get('seen') or i} Settled: {d['text']}" for i, d in list(held.items())[-5:]])


#: Columns kept in the outline with one value: they name the image.
_SAYS_IMAGE = ("imageid",)
#: The endings of the columns a step writes beside its answer, for its own checks and plots.
_BESIDE_ANSWER = ("_reason", "_faces", "_competing", "_lineage", "_outcome", "_rationale", "_confidence", "_evidence", "_provenance")


def _workings(notebook_id, nb) -> set:
    """Columns a step wrote beside its answer (what else a cell might be, why it was called so): a script can read them,
    and the outline is about the answers."""
    from plexora.plugins.scimap.server import notebooks

    labels = {((notebooks._shown_run(c) or {}).get("effective") or {}).get("label") for c in nb["cells"]}  # noqa: SLF001
    return {f"{label}{end}" for label in labels if label for end in _BESIDE_ANSWER} | _workings_of(
        [c["name"] for c in notebooks.work_of(_document(notebook_id)).get("columns") or ()])


def _workings_of(names) -> set:
    """The same among columns that came with the data: a column with two or more of these beside it is an answer SCIMAP
    Pro wrote elsewhere, and they are its workings. One alone (`arm_outcome` beside `arm`) may be the study's own."""
    held, out = set(names), set()
    for name in names:
        beside = {f"{name}{end}" for end in _BESIDE_ANSWER} & held
        if len(beside) > 1:
            out |= beside | ({f"{name}_state"} & held)
    return out


def _facts(notebook_id, work, shown=None) -> dict:
    """What the page shows around the steps and a question can turn on: what was measured, whether there is a picture of
    the tissue under the cells, how large a pixel is, the ROIs that are drawn, the markers with gates and the templates of
    cell types saved."""
    from plexora.plugins.scimap.server import gates, handson, phenostep, units

    out = {}
    kind = (shown or {}).get("data_type") or {}
    if kind.get("chip"):
        out["measured"] = kind["chip"]
    without, images = len((shown or {}).get("images_missing") or ()), len(work.get("images") or ())
    if shown is not None and without:
        # A table of cells with no picture under them: nothing can be looked at, gated or checked on an image.
        out["pictures"] = "none: a table of cells and their positions, with no image of the tissue" if without >= images \
            else f"{images - without} of {images} images have one"
    per = units.per_px(work)
    sizes = {v for v in (work.get("pixel_size") or {}).values() if v} if isinstance(work.get("pixel_size"), dict) else set()
    out["lengths"] = f"µm (a pixel is {per:g} µm)" if per else "µm, each image by its own pixel size" if len(sizes) > 1 \
        else "µm" if work.get("coordinates") == "um" or work.get("coordinate_unit") == "µm" else \
        "pixels: the pixel size is not known, so no result can be in µm or per mm²"

    def rois():
        kinds: dict = {}
        for r in handson.rois_of(notebook_id):
            kinds.setdefault(r["category"] or "(no category)", set()).add((r["image"], r["id"]))
        return [f"{kind}: {len(held)} in {len({i for i, _r in held})} images" for kind, held in kinds.items()][:12]

    def gated():
        held = gates.sources(_document(notebook_id), work)["gated"]
        have = {m: sum(1 for of in held.values() if m in of) for m in work.get("markers") or ()}
        return [m if n == len(held) else f"{m} (in {n} of {len(held)} images)" for m, n in have.items() if n]

    def finer():
        from plexora.plugins.scimap.server import panelcheck

        return panelcheck.finer(_document(notebook_id), work, labelled(notebook_id), out.get("gated") or ())

    for name, read in (("rois", rois), ("gated", gated), ("gates_could_also_name", finer), ("cell_type_templates", lambda: [t["name"] for t in phenostep.library()][:20])):
        try:
            held = read()
        except Exception:  # noqa: BLE001 -- the outline stands without it
            continue
        if held:
            out[name] = held
    if shown is not None and kind.get("mode") == "imaging" and not out.get("gated"):
        out["gated"] = "no marker"
    return out


def _new_steps_on(notebook_id) -> str | None:
    """The subset a new step starts on, when it is not all cells."""
    from plexora.plugins.scimap.server import notebooks

    document = _document(notebook_id)
    current = document.get("data_current") or notebooks.MAIN
    held = notebooks.data_object(document, current) if current != notebooks.MAIN else None
    return f"{held.get('name')} ({held.get('n_cells') or 0:,} cells)" if held else None


#: How many values of a column the outline names: of one that says what the cells are, and of any other; and images.
TYPES_NAMED, GROUPS_NAMED, IMAGES_NAMED = 60, 8, 24
#: Check quality's columns of tissue pieces. Its pieces are numbered as `image_s1`, the name a split image has too.
_PIECES = re.compile(r"^quality_.+_(piece|part)$")
#: The roles of a column that says what the cells are.
LABELLED = ("labels", "clusters", "neighborhoods")
#: The most sample columns, and groups of one, the outline spells out.
DESIGN_COLUMNS, DESIGN_GROUPS = 6, 8
#: How columns cross: the pairs said, and the most groups a column of a pair may have.
CROSSED, CROSS_GROUPS = 3, 3


def design(rows) -> list:
    """How many images, and how many patients, stand behind each group of a sample column: what a comparison
    between its groups can rest on. `rows`: `{image: {column: value}}`. With one patient a stage, a difference
    between stages cannot be told from one between patients, and only this says so.

    Then how the columns cross (`CROSSED` pairs of columns with few groups): two columns with the same counts a group
    (7 and 6 images each) were read as one split, and an answer said the genotype could not be told from the staining
    run when each run held both (2027-01-01)."""
    from plexora.plugins.scimap.server import headlines, tools

    values: dict = {}
    for image, row in (rows or {}).items():
        for column, value in (row or {}).items():
            if str(value if value is not None else "").strip():
                values.setdefault(str(column), {})[image] = str(value)
    unit = next((c for c, held in values.items() if tools._UNIT_NAME.search(c)  # noqa: SLF001
                 and 1 < len(set(held.values()))), None)
    out = []
    for column, held in values.items():
        groups = sorted(set(held.values()))
        if column == unit or not 1 < len(groups) <= DESIGN_GROUPS or len(groups) == len(rows):
            continue
        parts = []
        for group in groups:
            images = [i for i, v in held.items() if v == group]
            who = {values[unit].get(i) for i in images} - {None} if unit else set()
            parts.append(f"{group} {headlines.count(len(images), 'image')}" + (
                f" from {headlines.count(len(who), str(unit).replace('_', ' '))}" if unit else ""))
        out.append(f"{column}: {', '.join(parts)}")
    out = out[:DESIGN_COLUMNS]
    few = [c for c in (line.split(":")[0] for line in out) if len(set(values[c].values())) <= CROSS_GROUPS]
    for n, (a, b) in enumerate((a, b) for i, a in enumerate(few) for b in few[i + 1:]):
        if n >= CROSSED:
            break
        met: dict = {}
        for image, group in values[a].items():
            if image in values[b]:
                met[group, values[b][image]] = met.get((group, values[b][image]), 0) + 1
        out.append(f"{a} with {b}, images: " + ", ".join(f"{x} and {y} {k}" for (x, y), k in sorted(met.items())))
    return out


def _design(notebook_id) -> list:
    from plexora.plugins.scimap.server import tools

    try:
        return design(tools._sample_rows(_document(notebook_id)))  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- the outline stands without it
        return []


def _design_warnings(notebook_id) -> list:
    """What is wrong with the samples' design, worst first: read before a comparison, not after."""
    from plexora.plugins.scimap.server import designcheck

    try:
        return [w["text"] for w in designcheck.of(notebook_id)]
    except Exception:  # noqa: BLE001 -- the outline stands without it
        return []


def _study(notebook_id) -> dict | None:
    from plexora.plugins.scimap.server import notes

    try:
        return notes.told(notebook_id)
    except Exception:  # noqa: BLE001 -- the outline stands without it
        return None


def _theirs(notebook_id) -> list:
    from plexora.plugins.scimap.server import elsewhere

    try:
        return elsewhere.outline(notebook_id)
    except Exception:  # noqa: BLE001 -- the outline of this notebook stands without the others
        return []


def _ideas(notebook_id) -> list:
    from plexora.plugins.scimap.server import ideas

    try:
        return ideas.outline(notebook_id)
    except Exception:  # noqa: BLE001 -- as the questions: listed when they can be
        return []


def _planned(notebook_id, shown=None) -> dict:
    from plexora.plugins.scimap.server import questions

    try:
        return questions.planned(notebook_id, shown)
    except Exception:  # noqa: BLE001 -- the step's own words stand
        return {}


def _questions(notebook_id, shown) -> list:
    from plexora.plugins.scimap.server import questions

    try:
        return questions.brief(notebook_id, shown)
    except Exception:  # noqa: BLE001 -- the steps are the outline; the questions are listed when they can be
        return []


def _said(notebook_id, cell) -> str:
    """A step's headline from the cached summary, never a recomputation: an outline must be instant."""
    from plexora.plugins.scimap.server import notebooks, store

    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    if not run.get("run_id"):
        return ""
    try:
        body = store.get_result(notebook_id, run["run_id"])
        return _text((body or {}).get("headline"))
    except Exception:  # noqa: BLE001 -- an outline without a finding is still an outline
        return ""


# -- what it does -------------------------------------------------------------------------------


def _refuse(message, **detail):
    raise RunError("invalid_input", message, detail or None)


def _one_value(tool, params):
    from plexora.plugins.scimap.server import registry

    return registry.one_value(tool, params)


def _checked(tool, params):
    from plexora.plugins.scimap.server import functionstep, registry

    if tool in registry.OWN_CALL:
        _refuse(f"{registry.record(tool)['name']} runs with {registry.OWN_CALL[tool]}: name the markers there.",
                tool=tool)
    if tool in registry.BY_HAND:
        _refuse(f"{registry.record(tool)['name']} is set by hand: ask the person to do it on the page.", tool=tool)
    wrong = registry.check_told(tool, params)
    if tool == functionstep.TOOL and not wrong:
        refused = functionstep.refusal(str((params or {}).get("function") or ""))
        if refused:
            wrong = [(refused, None)]
    if wrong:
        def sentences(said):
            return " ".join(w if w.endswith((".", "?")) else w + "." for w in said)

        # `person`: the same refusal in the form's words, for the page (assistant.Turn.refusing takes it out of the reply).
        shown = [p for _m, p in wrong[:2] if p]
        _refuse(sentences(m for m, _p in wrong[:5]), tool=tool, **({"person": sentences(shown)} if shown else {}))


_RULES_TAKE = '`rules` is a list: [{"name": "T cells", "rule": "CD3+"}, {"name": "Macrophages", "rule": "(CD68+ or CD163+)"}], with "parent" for a kind of a type above it.'


def _rules(given) -> list:
    """Cell type rules as the form's rows, however they were written: the list, or `{type: rule}` with the rule as text
    or as `{marker: "+"}`. What cannot be read is refused here, before a step is added: a rule left out in silence
    made a step with none (2026-12-28)."""
    def text(rule):
        if isinstance(rule, dict):
            signs = {"+": "+", "-": "-", "pos": "+", "neg": "-", "positive": "+", "negative": "-", "true": "+", "false": "-",
                     "high": "+", "low": "-", "1": "+", "0": "-"}
            wrong = [m for m, s in rule.items() if str(s).strip().lower() not in signs]
            if wrong:
                _refuse(f"The rule for {wrong[0]} is + or -, not {rule[wrong[0]]!r}. {_RULES_TAKE}")
            return ", ".join(f"{m}{signs[str(s).strip().lower()]}" for m, s in rule.items())
        if isinstance(rule, (list, tuple)):
            return ", ".join(map(str, rule))
        return str(rule or "")

    if isinstance(given, dict):
        given = [{"name": given["name"], **{k: v for k, v in given.items() if k != "name"}}] if "name" in given \
            else [{"name": name, "rule": rule} for name, rule in given.items()]
    if not isinstance(given, (list, tuple)):
        _refuse(_RULES_TAKE)
    rows = []
    for r in given:
        if not isinstance(r, dict) or not str(r.get("name") or "").strip():
            _refuse(_RULES_TAKE)
        if not any(r.get(k) for k in ("rule", "pos", "neg", "any", "may", "ifm")) and not r.get("kb"):
            _refuse(f"{r['name']} has no rule. {_RULES_TAKE}")
        rows.append({**r, "rule": _grouped(text(r["rule"]))} if r.get("rule") else dict(r))
    return rows


def _grouped(rule) -> str:
    """"A+ or B+, C-" as "(A+ or B+), C-": between commas, `or` can only join its neighbors. "A+ B-" is A+ and B-."""
    rule = re.sub(r"([+\-)])\s+(?!(?:and|or|not)\b|[,;)&|+\-])(?=\S)", r"\1 and ", rule, flags=re.I)
    if re.search(r"[()]", rule) or not re.search(r"\sor\s", rule, re.I) or not re.search(r"[,;]|\sand\s", rule, re.I):
        return rule
    parts = [p.strip() for p in re.split(r"[,;]|\s+and\s+", rule, flags=re.I) if p.strip()]
    return ", ".join(f"({p})" if re.search(r"\sor\s", p, re.I) else p for p in parts)


#: The one setting of `celltypes` its form does not list: there it is a picker above the table.
TEMPLATE_TAKES = "`template`: the name of cell types saved from another notebook, instead of `rules`."


def _templated(notebook_id, tool, params):
    """`params` with `template` (cell types the person saved, by name) as the rules and states it holds on this panel."""
    if tool != "celltypes" or not (params or {}).get("template"):
        return params
    from plexora.plugins.scimap.server import naming, notebooks, phenostep

    name, held = params["template"], [t["name"] for t in phenostep.library()]
    found = naming.one_of(name, held)
    if found is None:
        _refuse(f"There is no template {str(name)!r}. " + (f"The templates: {', '.join(held)}." if held else "None is saved yet."))
    document = _document(notebook_id)
    try:
        read = phenostep.load(notebooks.work_of(document, document.get("data_current") or notebooks.MAIN), found)
    except (KeyError, ValueError) as exc:
        _refuse(f"The template {found} cannot be used here: {exc}")
    return {**{k: read[k] for k in ("rules", "states") if read.get(k)}, **{k: v for k, v in params.items() if k != "template"}}


def _filled(tool, params, by, notebook_id=None) -> dict:
    """The settings an assistant's step runs with, beyond the ones it named. Cell types: rules on the gates (the
    form's own way of storing them). Quality: the lenient strictness, which flags only what stands far outside, and
    the cells on the tissue's edge kept, which are real cells."""
    params = dict(params or {})
    if tool == "celltypes" and params.get("rules"):
        rows = [{"parent": "all", "kb": False, **r} for r in _rules(params["rules"])]
        params.update(rules=rows, engine="strict", route="custom", matches_ok=True)
    if tool == "quality" and (by or {}).get("kind") == "assistant":
        params = {"strict": "lenient", "edge": False, **params}
    if tool == "normalize" and (by or {}).get("kind") == "assistant" and params.get("target") is None and notebook_id:
        target = _also_known(lambda: _fitting_total(notebook_id, params.get("counts")))
        params = {**params, **({"target": target} if target else {})}
    return params


def _also_known(work):
    """`work()`, or None where it cannot be told: a default that fits is a help, never a reason to fail."""
    try:
        return work()
    except Exception:  # noqa: BLE001
        _log.debug("no fitting default", exc_info=True)
        return None


def _fitting_total(notebook_id, layer=None) -> int | None:
    """A total to scale counts to that is near what the cells hold, where the usual 10,000 is far above it (a targeted
    panel); None where 10,000 fits. The middle cell of the data new steps run on."""
    from plexora.plugins.scimap.server import countfigs, notebooks

    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current") or notebooks.MAIN)
    middle = countfigs.middle(work["path"], layer or ("raw" if "raw" in (work.get("layers") or []) else "X"))
    return countfigs.near(middle) if middle and 10_000 >= countfigs.FAR * middle else None


#: The steps that say what the cells are: quality is checked before the assistant's first one.
NAMES_CELLS = ("gate", "cluster", "celltypes")


def quality_due(notebook_id, by) -> bool:
    """Whether the assistant checks quality before it says what the cells are: nothing in the notebook did either yet.
    Where cells were gated or named without it, or a person clustered them, that choice stands; a clustering of its
    own names no cell, and settles nothing."""
    if (by or {}).get("kind") != "assistant":
        return False
    return not any(c.get("tool") in ("quality", "gate", "celltypes")
                   or (c.get("tool") == "cluster" and (c.get("by") or {}).get("kind") != "assistant")
                   for c in _document(notebook_id)["cells"])


def clean_first(notebook_id, *, by, after=None, wait=WAIT_SECONDS, on_step=None) -> dict | None:
    """Quality checked and its clearest failures left out, before the first step that says what the cells are:
    `{said, after}`, None where that is not due. A check that fails is said and does not stop the work."""
    if not quality_due(notebook_id, by):
        return None
    ran = analyze(notebook_id, "quality", after=after, confirm=True, by={**by, "role": "result"}, wait=wait,
                  on_step=on_step)
    if ran["status"] == "failed":
        return {"said": {"step": _number(_document(notebook_id), ran["cell_id"]), "status": "failed",
                         "error": ran.get("error")}, "after": ran["cell_id"]}
    if ran["status"] != "done":
        _refuse("The quality check did not finish, so nothing was run after it.", cell_id=ran["cell_id"],
                status=ran["status"])
    passed = ran.get("passed_quality") or {}
    said = {"step": ran.get("step"),
            **({"taken_over_from": ran["taken_over_from"]} if ran.get("taken_over_from") else {}),
            **{k: passed[k] for k in ("left_out", "of", *_LEFT_OUT_SAID, "markers_left_out", "whole_images") if k in passed}}
    return {"said": said, "after": passed.get("cell_id") or ran["cell_id"]}


def _passed(notebook_id, cell_id, *, by, wait, on_step, review=None) -> dict | None:
    """After the assistant checked quality: the suggested decisions applied as the review sheet's "use the
    suggestions" does, so the steps after read the cells that passed. A whole image is never left out this way: that
    is the person's to decide. None where a person reviewed it. `review`: the decisions the check was reviewed with in
    the notebook it was taken over from; they stand."""
    from plexora.plugins.scimap.server import notebooks, qcfindings, qcreview

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    review = cell.get("review") or {}
    if (cell.get("by") or {}).get("kind") != "assistant" or review.get("decisions"):
        return None
    kept_whole = {"images": {"choice": "keep", "by": "suggestion"}, qcfindings.CYCLES: {"out": []}}
    done = qcreview.apply(notebook_id, cell_id, review or kept_whole, use_suggestions=True, run=False, by=by)
    impact, made = done["impact"], done["subset"]
    applied = (notebooks._find(_document(notebook_id), cell_id).get("review") or {}).get("applied") or {}  # noqa: SLF001
    out = {"left_out": impact["excluded"], "of": impact["n"], **_left_out_said(applied)}
    if impact["markers"]["dropped"]:
        out["markers_left_out"] = impact["markers"]["dropped"]
    odd = ((impact.get("findings") or {}).get("images") or {}).get("flagged")
    if odd:
        out["whole_images"] = "Some images look unlike the rest as a whole. They are kept."
    if made is None:
        return {**out, "note": "Every cell is kept."}
    if on_step:
        on_step(made, "started")
    ran = _run(notebook_id, made, confirm=True, wait=wait, by="assistant")
    if on_step:
        on_step(made, ran["status"])
    return {**out, "cell_id": made, "step": _number(_document(notebook_id), made), **ran}


#: What a quality check's reply says of the cells it left out, beside their count.
_LEFT_OUT_SAID = ("by_reason", "rules", "go_on", "images_left_out_whole", "to_keep_them")


def _left_out_said(applied) -> dict:
    """The cells an applied review leaves out of later steps, as counts: each reason with its cells and its rule, what
    goes on, the images that went whole with the size of an image here, and the call that keeps them."""
    if not applied.get("excluded"):
        return {}
    reasons = applied.get("reasons") or []
    whole = (applied.get("images") or 0) - (applied.get("images_kept") or 0)
    sizes = applied.get("per_image")
    return {"by_reason": {title: n for title, n, _rule in reasons},
            "rules": {title: rule for title, _n, rule in reasons if rule},
            "go_on": f"{applied['kept']:,} cells in {applied.get('images_kept') or 0:,} of {applied.get('images') or 0:,} images",
            **({"images_left_out_whole": f"{whole:,} of {applied['images']:,}"
                + (f"; an image here holds {sizes[0]:,} to {sizes[1]:,} cells" if sizes else "")} if whole else {}),
            "to_keep_them": "skip_quality: true on a step runs it, and the steps after, on all cells."}


def past_quality(notebook_id) -> str | None:
    """New steps start on all the cells a quality check read again, where they started on the cells its automatic
    review kept (or on cells cut from those): a call's `skip_quality`. A review a person made stands. Where new steps
    start now, None where nothing moved."""
    from plexora.plugins.scimap.server import notebooks, store

    moved = []

    def change(doc):
        made = {notebooks.subsetstep_data_id(c["id"]): c for c in doc["cells"] if c.get("tool") == "subset"
                and (c.get("params") or {}).get("review") and (c.get("by") or {}).get("kind") == "assistant"}
        at = doc.get("data_current") or notebooks.MAIN
        while at != notebooks.MAIN and at not in made:
            at = (notebooks.data_object(doc, at) or {}).get("source") or notebooks.MAIN
        if at in made:
            doc["data_current"] = (notebooks.data_object(doc, at) or {}).get("source") or notebooks.MAIN
            moved.append(at)

    store.mutate(notebook_id, change)
    return (_new_steps_on(notebook_id) or "all cells") if moved else None


def _made_ready(notebook_id, cell_id, tool, params=None, *, wait, by, ran_first) -> dict:
    """The routine step a step reads from (Normalize, PCA & neighbors), added right before it with its defaults and run."""
    from plexora.plugins.scimap.server import notebooks

    cells = _document(notebook_id)["cells"]
    at = next(i for i, c in enumerate(cells) if c["id"] == cell_id)
    op = {"op": "add_cell", "tool": tool, "params": dict(params or {}), "offer": True, "by": {"kind": "assistant", "role": "result"},
          **({"after": cells[at - 1]["id"]} if at else {}),
          **({"data_id": cells[at]["data_id"]} if cells[at].get("data_id") else {})}
    notebooks.apply_ops(notebook_id, [op])
    ran = _run(notebook_id, op["_created"], confirm=True, on_clash="keep_both", wait=wait, by=by, ran_first=ran_first)
    made = _ran_as(notebook_id, op["_created"], ran, new=True)
    document = _document(notebook_id)
    return {"step": _number(document, made), "cell_id": made, "name": step_name(notebooks._find(document, made)),  # noqa: SLF001
            **ran}


def _run(notebook_id, cell_id, *, confirm=False, on_clash=None, wait=WAIT_SECONDS, by="assistant", ran_first=()) -> dict:
    """Run a step and wait: `{status, ...}`; what it asks a person to settle comes back as `needs`. A routine step it
    reads from that has not run runs first (`ran_first`)."""
    from plexora.plugins.scimap.server import notebooks, runner

    if confirm:
        document = _document(notebook_id)
        cell = notebooks._find(document, cell_id)  # noqa: SLF001
        asked = notebooks.compare_confirm(document, cell, notebooks.work_for(document, cell)) \
            if cell["tool"] == "compare" else None
        if asked:
            notebooks.apply_ops(notebook_id, [{"op": "set_params", "id": cell_id, "agent": True, "params": {
                "by": (cell.get("params") or {}).get("by") or asked["by"],
                "replicate": (cell.get("params") or {}).get("replicate") or asked["replicate"], "confirmed": True}}])
    try:
        queued = notebooks.run_cell(notebook_id, cell_id, initiated_by=by, on_clash=on_clash, confirm=confirm)
    except RunError as exc:
        reason = (exc.detail or {}).get("reason") if isinstance(exc.detail, dict) else None
        needed = (exc.detail["first"], str(exc.detail.get("params") or "")) if reason == "first" else None
        if needed and needed not in ran_first:
            made = _made_ready(notebook_id, cell_id, exc.detail["first"], exc.detail.get("params"), wait=wait, by=by,
                               ran_first=(*ran_first, needed))
            if made["status"] != "done":
                raise
            again = _run(notebook_id, cell_id, confirm=confirm, on_clash=on_clash, wait=wait, by=by,
                         ran_first=(*ran_first, needed))
            return {**again, "ran_first": [*made.pop("ran_first", []), made, *again.get("ran_first", [])]}
        if reason in ("confirm", "clash", "shared"):
            return {"status": "needs_answer", "needs": reason, "question": str(exc),
                    "how": {"confirm": "Say these choices to the person, then call again with agreed: true.",
                            "clash": "Keep both (on_clash: keep_both), unless they asked to replace it (overwrite).",
                            "shared": "Ask first, then call again with agreed: true."}[reason]}
        raise
    beside = {"ran_as": queued["cell_id"]} if queued.get("kept_both") else {}
    job = runner.wait(queued["job_id"], wait) or {}
    if job.get("status") in ("queued", "running"):
        return {"status": "running", "job_id": queued["job_id"],
                "how": "It is still running. Read the step again later; do not start it twice.", **beside}
    if job.get("status") != "done":
        return {"status": job.get("status") or "unknown", "error": (job.get("error") or {}).get("message"), **beside}
    return {"status": "done", **beside}


def _ran_as(notebook_id, cell_id, ran, new) -> str:
    """The step whose result `ran` (`_run`) is. Keeping both runs a copy beside the step: a `new` one, which never ran,
    then says nothing and is taken out."""
    copy = ran.pop("ran_as", None)
    if not copy:
        return cell_id
    if new and _never_ran(notebook_id, cell_id):
        from plexora.plugins.scimap.server import notebooks

        notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": cell_id}])
    return copy


def _display_of(tool, wanted) -> tuple:
    """`(views, display)`: the plots asked for, without the settings the step holds for them (a UMAP's `color`). One a
    plot has a control for is that plot's, and so is a second value: two UMAPs side by side, each in its own color."""
    from plexora.plugins.scimap.server import views

    own = _held_by_step(tool)
    if not own:
        return wanted, {}
    takes = {v.id: v.controls for v in views.CATALOGUE.get(views.FAMILY.get(tool), ())}
    kept, display = [], {}
    for v in wanted or []:
        for key in ("settings", "opts"):
            if isinstance(v, dict) and isinstance(v.get(key), dict):
                up = {k: x for k, x in v[key].items() if k in own and k not in takes.get(v.get("view"), ())
                      and display.get(k, x) == x}
                display.update(up)
                v = {**v, key: {k: x for k, x in v[key].items() if k not in up}}
        kept.append(v)
    return kept, display


def _held_by_step(tool) -> set:
    """The plot settings a step keeps for all its plots (`display`)."""
    from plexora.plugins.scimap.server import tools

    return {f["name"] for f in (tools.TOOLS.get(tool) or {}).get("fields") or [] if f.get("display")}


def _beside(notebook_id, cell_id, tool, params, panels, display) -> tuple:
    """`(panels, display)` for a step that is there and used again: a UMAP asked for in another color is a second plot of
    it, in that color, and the one on the page stays as it is."""
    from plexora.plugins.scimap.server import notebooks, views

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    asked = {**{k: v for k, v in (params or {}).items() if k in _held_by_step(tool) and v}, **display}
    if not asked:
        return panels, display
    held = {**notebooks.display_of(notebook_id, cell_id), **{k: v for k, v in (cell.get("params") or {}).items() if v}}
    if all(held.get(k) == v for k, v in asked.items()):
        return panels, {}
    main = views.CATALOGUE[views.FAMILY[tool]][0].id
    _display_held(notebook_id, cell_id, asked)
    return [*[p for p in panels if p["view"] != main or p["opts"]], {"view": main, "opts": asked}], {}


def _display_held(notebook_id, cell_id, display) -> None:
    """Refuse a display setting naming a column or marker the step's data does not have."""
    from plexora.plugins.scimap.server import notebooks

    document = _document(notebook_id)
    work = notebooks.work_for(document, cell_id) if cell_id else notebooks.work_of(document, document.get("data_current"))
    known = {c["name"] for c in work.get("columns") or []} | set(work.get("markers") or [])
    wrong = [v for v in display.values() if v and str(v) not in known]
    if wrong:
        _refuse(f"The data has no column or marker {wrong[0]!r}. The cells are named in: "
                f"{', '.join(labelled(notebook_id)) or 'no column yet'}.")


def _lines(arguments) -> str:
    """`{name: value}` as the lines a panel keeps (`opts["extra"]`)."""
    return arguments if isinstance(arguments, str) else "\n".join(f"{k} = {v!r}" for k, v in dict(arguments).items())


def _extra(tool, view, arguments) -> str:
    """Other arguments of a plot's SCIMAP Pro function, checked against what it takes."""
    from plexora.plugins.scimap.server import figures

    text = _lines(arguments)
    try:
        figures.extra_of(tool, view, text)
    except ValueError as exc:
        _refuse(f"{view.id}: {exc}")
    return text


def _panels(tool, wanted, left_out=None):
    """`views` as the step's plot panels: ids, or `{view, settings, arguments}`, checked against the tool's own views
    and, for `arguments`, against what the plot's function takes. With `left_out` (a list) a plot or a setting the tool
    does not have is said there and the rest is drawn: a plot's name is no reason not to run the analysis."""
    import json

    from plexora.plugins.scimap.server import views

    offered = {v.id: v for v in views.CATALOGUE.get(views.FAMILY.get(tool), ())}
    known = set(offered)
    panels = []
    for v in wanted or []:
        panel = {"view": v} if isinstance(v, str) else dict(v)
        if panel.get("view") not in known:
            why = f"{tool} has no view {panel.get('view')!r}; it has {', '.join(sorted(known - {'overlay'})) or 'none'}."
            if left_out is None:
                _refuse(why)
            left_out.append(why)
            continue
        more = panel.pop("arguments", None)
        settings = panel.pop("settings", None) or panel.pop("opts", None) or {}
        if isinstance(settings, str):
            try:
                settings = json.loads(settings)
            except ValueError:
                settings = {settings: None}
        takes = (*offered[panel["view"]].controls, *(sorted(_held_by_step(tool)) if offered[panel["view"]].kind == "embedding" else ()))
        settings, more = _placed(offered[panel["view"]], _as_called(settings, takes), more, takes)
        several = next((k for k in _ONE_EACH if k in takes and isinstance(settings.get(k), (list, tuple))), None)
        if several and settings[several]:
            panels += _panels(tool, [{**panel, "settings": {**settings, several: one}, **({"arguments": more} if more else {})}
                                     for one in settings[several][:4]], left_out)
            continue
        wrong = [k for k in settings if k not in takes]
        if wrong:
            why = (f"The plot {panel['view']} has no setting {wrong[0]!r}; it has {', '.join(takes) or 'none'}. What its "
                   "function takes besides goes in `arguments`.")
            if left_out is None:
                _refuse(why)
            left_out.append(why)
            settings = {k: v for k, v in settings.items() if k not in wrong}
        panels.append({**panel, "opts": {**{k: [v] if k in _MANY and isinstance(v, str) else v
                                            for k, v in settings.items()},
                                         **({"extra": _extra(tool, offered[panel["view"]], more)} if more else {})}})
    return panels


def _placed(view, settings, more, takes) -> tuple:
    """`(settings, arguments)`: what the plot's function takes among `arguments` and the plot's own settings among
    `settings`, wherever each was given. Other capitals (`fontsize`) are no other name."""
    from plexora.plugins.scimap.server import figures

    if not view.fn or more and not isinstance(more, dict):
        return settings, more
    called = {a["name"].casefold(): a["name"] for a in figures.arguments(f"pl.{view.fn}")}
    kept, extra = {}, {}
    for given, first in ((settings, True), (more or {}, False)):
        for key, value in given.items():
            other = called.get(str(key).casefold().replace("_", ""))
            if key in takes and (first or not other):
                kept.setdefault(key, value)
            elif other:
                extra[other] = value
            else:
                (kept if first else extra)[key] = value
    return kept, extra


#: A plot's settings by what they choose: one plot calls its cell types `groups`, another `feature`.
_ALIKE = (("marker", "markers", "markerA", "gene", "genes", "polar_marker", "feature", "features", "color"),
          ("cell_types", "cell_type", "types", "type", "kinds", "kind", "groups", "group", "feature", "row", "rows", "only", "highlight", "subset"),
          ("image", "images", "sample", "samples", "polar_image"),
          ("from", "pair_from", "source"), ("to", "pair_to", "target"),
          ("one_marker", "marker", "feature", "gene", "color"), ("markerA", "x", "x_marker", "marker_x"), ("markerB", "y", "y_marker", "marker_y"),
          ("image_group", "groupby", "group_by", "by", "images_by"))
#: Plot settings that hold one of a pair, or one image: several given are a plot each, side by side.
_ONE_EACH = ("pair_from", "pair_to", "image", "polar_image")


def _as_called(settings, takes) -> dict:
    """A plot's settings under the names it has: another plot's name for the same choice, or other capitals, is the one
    setting of this plot that chooses it. One that fits none, or two, keeps its name and is refused with those there are."""
    lower, out = {t.casefold().replace("_", ""): t for t in takes}, {}
    for key, value in settings.items():
        name = key if key in takes else lower.get(str(key).casefold().replace("_", ""))
        if name is None:
            for alike in _ALIKE:
                fits = [t for t in alike if t in takes and t not in settings] if key in alike else []
                if fits:
                    name = fits[0]
                    break
        if name and name != key and isinstance(value, (list, tuple)) and len(value) == 1 and name not in _MANY:
            value = value[0]
        out[name or key] = value
    return out


#: Plot settings that hold several values: one given alone is a list of one.
_MANY = frozenset({"from", "to", "images", "groups", "markers"})


def _shown_too(notebook_id, cell_id, panels) -> list | None:
    """The plots of a step that is used as it is, with those asked for added; None when all are open already."""
    from plexora.plugins.scimap.server import notebooks, views

    document = _document(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    held = list(cell.get("views") or [])
    if not held:
        _run_, work, effective, display = _drawing(notebook_id, document, cell)
        held = views.default_panels(cell["tool"], views.context(cell["tool"], effective, work, display))
    more = [p for p in panels if not any(h.get("view") == p["view"] and (not p["opts"] or views.clean_opts(p["opts"])
                                         == {k: (h.get("opts") or {}).get(k) for k in p["opts"]}) for h in held)]
    return [*held, *more] if more else None


#: The setting of each test between samples that takes the column `between.by` names.
_GROUPS_IN = {"compare": "by", "association": "outcome", "survival": "group"}
#: What a run's stored call holds that no setting makes: its own name, whether somebody named it, what it counted, the
#: file a subset writes, and the calls around it (compared by themselves, `_already`).
_NOT_THE_CALL = frozenset({"label", "named", "experimental_unit", "data", "before", "after"})


#: `replicate` when the person said samples are not independent and the data does not say which belong together.
UNIT_UNKNOWN = ("unknown", "not known", "?")


def unit_known(*given) -> None:
    """Refuses a comparison whose sample is said not to be known (`replicate: "unknown"` in `between` or in a
    test's own settings), before any column is looked up: images of one patient counted as separate samples make
    a p-value that looks stronger than it is, and naming the image column instead is that mistake."""
    for one in given:
        if isinstance(one, dict) and str(one.get("replicate") or "").strip().casefold() in UNIT_UNKNOWN:
            _refuse("The person said a patient gave several images, and no column says which images belong together, "
                    "so the groups cannot be compared yet: an image is not a sample here. Only the person knows which "
                    "images are one patient (scimap_ask_person). Without `between` each image is described, with no "
                    "test between the groups.")


def _between(notebook_id, tool, params, between) -> tuple:
    """`(params, between)`, held against the tool and the data before anything runs: a mistake found after the analysis
    made a finished step read as a failed call. On a test itself, `between` is its own settings."""
    from plexora.plugins.scimap.server import bynumber, designcheck, notebooks, registry, tools

    if not between:
        return params, None
    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current"))
    by, known = between.get("by"), {c["name"] for c in work.get("columns") or []}
    rows = designcheck._columns(tools._sample_rows(document))  # noqa: SLF001
    unit_known(between)
    for column in (by, between.get("replicate")):
        if column and str(column) not in known and str(column) not in rows:
            _refuse(f"The data has no column {column!r}. Its sample columns: {', '.join(rows) or 'none yet'}.")
    if by and str(by) not in rows and any(c["name"] == by and c.get("kind") == "number" for c in work.get("columns") or []) \
            and not bynumber.follows(notebook_id, by):
        _refuse(f"{by} is a number of each cell, not of each sample, so samples are not grouped by it. "
                f"The sample columns: {', '.join(rows) or 'none yet'}.")
    if tool in _GROUPS_IN:
        if between.get("test") not in (None, _AUTO, tool):
            _refuse(f"{registry.record(tool)['name']} is the test itself, so `test` {between['test']!r} is not one of its "
                    "settings: leave it out, or name another analysis as `tool`.")
        fields = {f["name"] for f in tools.TOOLS[tool]["fields"] if tools._taken(f)}  # noqa: SLF001
        own = _one_value(tool, {(_GROUPS_IN[tool] if k == "by" else k): v for k, v in between.items()
                                if k != "test" and (k != "replicate" or k in fields)})
        _checked(tool, own)
        return {**own, **(params or {})}, None
    test, settings = _test_of(tool, between)
    _checked(test, settings)
    return params, between


#: The steps that stand their images by a sample column when none is named: the one a comparison is asked by.
_IMAGES_BY = ("composition",)


def _grouped_as_compared(notebook_id, tool, params, between):
    """`params` with the comparison's column as what the step stands its images by, where the step would pick another:
    a composition made for a comparison by treatment was drawn and described by run day (2027-01-01)."""
    by = (between or {}).get("by")
    if tool not in _IMAGES_BY or not isinstance(by, str) or (params or {}).get("by") or (params or {}).get("split_by"):
        return params
    from plexora.plugins.scimap.server import notebooks, tools

    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current"))
    if tools.compare_prefill(document, work, tools.column_roles(document, work))["by"] == by:
        return params
    return {**(params or {}), "by": by}


def _test_of(tool, between) -> tuple:
    """`(test, settings)`: the statistical step `between` asks for on this tool's result, its groups in its own setting."""
    from plexora.plugins.scimap.server import registry, tools

    said = (registry.record(tool).get("statistics") or {}).get("between_groups")
    if not said:
        _refuse(f"The result of {registry.record(tool)['name']} is not compared between samples: leave `between` out.")
    given = {k: v for k, v in between.items() if k != "each"}
    test = str(given.pop("test", None) or _AUTO)
    if test == "association" and test not in said.get("also", ()) and said["tool"] == "compare":
        test = "compare"    # the same question between the same groups, asked by the test that reads this result
        _read_otherwise("test association", f"compare: the test that reads {registry.record(tool)['name']}")
    if test != said["tool"] and test not in said.get("also", ()):
        _refuse(f"{test} does not read this result; use {', '.join([said['tool'], *said.get('also', ())])}."
                + (f" {test} is also an analysis of its own: tool {test!r}." if test in _GROUPS_IN else ""))
    if "by" in given:
        given[_GROUPS_IN.get(test, "by")] = given.pop("by")
    return test, _one_value(test, _settings_named(given, [f["name"] for f in tools.TOOLS[test]["fields"]]))


def _by_number(notebook_id, tool, params, between) -> tuple:
    """A comparison asked for by itself between the values of a number (`bynumber`): the step that answers it."""
    from plexora.plugins.scimap.server import bynumber

    column = (params or {}).get(_GROUPS_IN.get(tool)) or (between or {}).get("by") if tool in ("compare", "association") else None
    if not column or not bynumber.follows(notebook_id, column):
        return tool, params, between
    settings = {**{k: v for k, v in (between or {}).items() if k not in ("by", "test")}, **(params or {})}
    made = bynumber.step(notebook_id, tool, settings, column)
    _read_otherwise(tool, f"{made[1]['arguments']['method']} correlation with {column}: a number of each sample, not groups")
    return (*made, None)


def _comparison(notebook_id, cell_id, tool, between) -> tuple:
    """`(tool, params)` of the statistical step that reads this step's result: the pairing the registry states."""
    from plexora.plugins.scimap.server import acrosstypes, bynumber, functionstep, notebooks, registry, tools

    test, given = _test_of(tool, between)
    said = registry.record(tool)["statistics"]["between_groups"]
    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    eff = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
    known = {"@label": eff.get("label"), "@source": (eff.get("inputs") or {}).get("source")}
    params = {k: known.get(v, v) if isinstance(v, str) else v for k, v in said["params"].items()}
    if tool == functionstep.TOOL and test == "compare":
        params = _of_function(notebook_id, cell, eff)
    fields = {f["name"] for f in tools.TOOLS[test]["fields"] if tools._taken(f)}  # noqa: SLF001
    params = {**{k: v for k, v in params.items() if k in fields}, **given}
    column = params.get(_GROUPS_IN.get(test))
    if tool == "expression" and between.get("each") and test == "compare":
        across = acrosstypes.step(notebook_id, {**given, "replicate": params.get("replicate")}, between["each"])
        if across:
            return across
    if test != "survival" and bynumber.follows(notebook_id, column):
        return bynumber.step(notebook_id, test, params, column)
    return test, params


def _of_function(notebook_id, cell, eff) -> dict:
    """How the samples are compared by what a function without its own card made: its values, its number on the cells or
    its groups of cells."""
    from plexora.plugins.scimap.server import functionstep, notebooks

    work = notebooks.work_for(_document(notebook_id), cell)
    if functionstep.per_sample(eff, work):
        return {"what": "result", "result": eff["label"]}
    made = {f"obs:{c['name']}": c for c in work.get("columns") or ()}
    found = next((made[f"{slot}:{name}"] for slot, name in functionstep._outputs(eff) if f"{slot}:{name}" in made), None)  # noqa: SLF001
    if found is None:
        _refuse(f"{functionstep.title(eff.get('key'))} leaves no value per sample to compare: leave `between` out.")
    return {"what": "composition", "source": found["name"]} if found.get("kind") == "category" else \
        {"what": "measure", "measure": found["name"]}


def _never_ran(notebook_id, cell_id) -> bool:
    from plexora.plugins.scimap.server import notebooks

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    return not cell.get("run") and not cell.get("job_id")


def _state(notebook_id, cell_id) -> str | None:
    from plexora.plugins.scimap.server import notebooks

    return next((c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]
                 if c["id"] == cell_id), None)


def _already(notebook_id, op, state="done") -> str | None:
    """The step that is there and says what `op` (an add_cell) would: the same call on the same data, done and
    current (or in another `state`). Running it again would only repeat it. The calls are compared as they run, with
    every default in them, so a setting left empty and the value it stands for are one. Everything a step's settings
    make is compared (`_SAME_CALL`): a setting that changes what it reads or shows and not its call is one too. Where a
    step writes its file is its own."""
    from plexora.plugins.scimap.server import notebooks, tools

    def plain(value, own):
        """As stored, with a name made from the result's own (a UMAP's graph, a comparison's leave-one-out) as `*`: it
        is no more a setting than the result's name is."""
        if isinstance(value, str):
            # The name by itself or with more joined on (`compare_loo`), never inside another word (`tl.compareGroups`).
            return re.sub(rf"(?<![A-Za-z0-9]){re.escape(own)}(?![A-Za-z0-9])", "*", value) if own else value
        if isinstance(value, dict):
            return {plain(str(k), own): plain(v, own) for k, v in value.items()}
        if isinstance(value, (list, tuple, set, frozenset)):
            return [plain(v, own) for v in (sorted(value, key=str) if isinstance(value, (set, frozenset)) else value)]
        return value if isinstance(value, (int, float, bool, type(None))) else str(value)

    def own(effective):
        return str((effective.get("kwargs") or {}).get("label") or effective.get("label") or "")

    def call(effective):
        held = {k: v for k, v in effective.items() if k not in _NOT_THE_CALL and k not in ("key", "code")}
        held["kwargs"] = {k: v for k, v in (effective.get("kwargs") or {}).items() if k not in ("label", "outputDir")}
        return effective.get("key"), effective.get("code"), plain(held, own(effective))

    def around(effective):
        """The calls before and after the step's own, where a setting of the step may be (a UMAP's number of components,
        the column an across-samples summary counts by)."""
        out = {}
        for c in [*(effective.get("before") or ()), *(effective.get("after") or ())]:
            out.setdefault(c.get("key"), []).append(plain({k: v for k, v in (c.get("kwargs") or {}).items()
                                                           if k not in ("label", "outputDir", "recompute")}, own(effective)))
        return out

    document = copy.deepcopy(_document(notebook_id))
    like = [c["id"] for c in document["cells"] if c["tool"] == op["tool"]]
    if not like:
        return None
    trial = copy.deepcopy(op)
    notebooks._apply(document, trial)  # noqa: SLF001 -- on the copy: the step as it would be made
    made = notebooks._find(document, trial["_created"])  # noqa: SLF001
    try:
        planned = tools.effective(op["tool"], made["params"], notebooks.work_for(document, made), document, made["id"])
        wanted, beside = call(planned), around(planned)
    except Exception:  # noqa: BLE001 -- settings that make no call are refused where they run, with the reason
        return None
    states = {c["id"]: c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]}
    for cell in reversed([c for c in document["cells"] if c["id"] in like]):
        if states.get(cell["id"]) != state or (cell.get("data_id") or notebooks.MAIN) != (made.get("data_id") or notebooks.MAIN):
            continue
        ran = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
        held = around(ran)
        if call(ran) == wanted and all(held[k] == beside[k] for k in held.keys() & beside.keys()):
            return cell["id"]
    return None


def _taken(notebook_id, op, given, by) -> dict | None:
    """`elsewhere.find` for a new step, its settings and where they come from put on `op`. The assistant's own quality
    check, asked for without settings, takes any that was made on this data."""
    from plexora.plugins.scimap.server import elsewhere

    free = op["tool"] == "quality" and (by or {}).get("kind") == "assistant" and not given
    found = elsewhere.find(notebook_id, {**op, "any_settings": free})
    if found:
        op.update(params=found["params"], taken=found["taken"])
    return found


def _adopted(notebook_id, cell_id) -> dict | None:
    """`{notebook, ...}` when a step's result came from another notebook."""
    from plexora.plugins.scimap.server import notebooks

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    return (notebooks._shown_run(cell) or {}).get("adopted")  # noqa: SLF001


def labelled(notebook_id) -> dict:
    """`{column: [values]}` of the columns that say what the cells are, cell types first."""
    from plexora.plugins.scimap.server import notebooks

    shown = notebooks.view(notebook_id, guide=False)
    roles = shown.get("roles") or {}
    beside = _workings_of([c["name"] for c in shown["working"].get("columns") or []])
    held = {c["name"]: [str(v) for v in c.get("categories") or []] for c in shown["working"].get("columns") or []
            if c.get("kind") == "category" and roles.get(c["name"]) in LABELLED and c["name"] not in beside}
    # A quality check's flags say what is wrong with a cell, not what it is.
    return dict(sorted(held.items(), key=lambda kv: (kv[0].startswith("quality_"), LABELLED.index(roles[kv[0]]))))


#: Sample columns whose name says they are what a study compares.
_ASKED_ABOUT = re.compile(r"arm|treat|condition|respon|outcome|group|disease|diagnosis|stage|status|genotype", re.I)


def starters(notebook_id) -> list:
    """Up to three questions to open with, in this data's own words, for a person who does not know what to ask."""
    from plexora.plugins.scimap.server import designcheck, notebooks, tools

    document = _document(notebook_id)
    work = notebooks.work_of(document)
    if not work.get("exists"):
        return []
    named = next((v for v in labelled(notebook_id).values() if len(v) > 2), None)
    if not named:
        return ["What cell types are in this data?"]
    rows = designcheck._columns(tools._sample_rows(document))  # noqa: SLF001
    groups = [(c, sorted(set(held.values()))) for c, held in rows.items()
              if not designcheck.TECHNICAL.search(c) and not tools._UNIT_NAME.search(c)  # noqa: SLF001
              and 1 < len(set(held.values())) <= 4 and len(set(held.values())) < len(held)]
    groups.sort(key=lambda g: not _ASKED_ABOUT.search(g[0]))
    out = []
    if groups:
        column, held = groups[0]
        words = all(re.search("[A-Za-z]{2}", g) for g in held)
        out.append(f"Which cell types differ between {held[0]} and {held[1]}?" if len(held) == 2 and words
                   else f"Which cell types differ between the {column.replace('_', ' ')} groups?")
    out.append("Which cells sit next to each other?")
    out.append("What can this data answer?")
    return out


def _cells_named(only) -> dict:
    """`only` as `{column: [values]}`."""
    if not isinstance(only, dict) or not only:
        _refuse('`only` is a column and the values to keep: {"cell_type": ["Macrophage"]}.')
    only = {k: v.get("in") or [] if isinstance(v, dict) else v for k, v in only.items()}    # a range names no cells
    return {str(k): [str(x) for x in (v if isinstance(v, (list, tuple)) else [v])] for k, v in only.items()}


#: Settings of a plot that name groups of cells.
_VIEW_GROUPS = ("from", "to", "focus", "types", "groups")


def named(notebook_id, tool, given) -> tuple:
    """`(given, read_as)`: a call with every marker, cell type, column and image written as this data writes it
    (naming.py), in its settings, the cells it is for, the groups it compares, what it supposes and its plots."""
    from plexora.plugins.scimap.server import naming, notebooks

    document = _document(notebook_id)
    cell = next((c for c in document["cells"] if c["id"] == given.get("cell_id")), None)
    data_id = notebooks.data_id_of(document, cell) if cell else None
    if not notebooks.work_of(document, data_id or document.get("data_current") or notebooks.MAIN).get("exists"):
        return given, {}
    out = dict(given)
    held = notebooks.data_object(document, data_id) if cell and data_id != notebooks.MAIN and tool != "subset" and not out.get("only") else None
    if held and held.get("where") and notebooks.data_object(document, held.get("source")):
        # A step on cells set apart, changed to read a column that was made after them: they are set apart again, with it.
        needs = _mentioned(notebooks.work_of(document, held["source"]), out.get("params"), out.get("between"), out.get("views"))
        if not _has(document, data_id, needs):
            out["only"], data_id = held["where"], held["source"]
    reader = naming.Reader(notebook_id, data_id)
    if out.get("only"):
        out["only"] = reader.only(out["only"])
    if tool != "subset" and (out.get("params") or out.get("only")) and (not cell or data_id == (document.get("data_current") or notebooks.MAIN)):
        apart = _set_apart(document, reader, tool, out)
        if apart:    # cells set apart before: what was made on them (their clusters) is a column there and nowhere else
            out["only"], read = apart["where"], reader.read
            reader = naming.Reader(notebook_id, apart["id"])
            reader.read.update(read)
    if isinstance(out.get("params"), dict):
        out["params"] = reader.settings(tool, out["params"], (cell or {}).get("params"))
    if isinstance(out.get("between"), dict):
        out["between"] = reader.between(_settings_named(out["between"], ("adjust",)))
    if out.get("hypotheses"):
        out["hypotheses"] = [{**h, "row": reader.row(h.get("row")), **(
            {"than": reader.row(h["than"])} if h.get("than") else {})} if isinstance(h, dict) else h for h in out["hypotheses"]]
    if out.get("views"):
        out["views"] = [_view_named(reader, v) for v in out["views"]]
    return out, reader.read


def _set_apart(document, reader, tool, given) -> dict | None:
    """The cells set apart before (a Subset step's data) a call is about: the ones `only` names, or, without it, the only
    ones that hold a column its settings name and the notebook's own data does not."""
    from plexora.plugins.scimap.server import notebooks, subsetstep, tools

    current, only = document.get("data_current") or notebooks.MAIN, given.get("only")
    subsets = [(subsetstep.data_id(c["id"]), (c.get("params") or {}).get("where"), c.get("data_id") or notebooks.MAIN)
               for c in document["cells"] if c["tool"] == "subset"]
    subsets = [(i, where, base) for i, where, base in subsets if where and notebooks.data_object(document, i)]
    made = [(i, where) for i, where, base in subsets if base == current]
    if only:
        needs = _mentioned(notebooks.work_of(document, current), given.get("params"), given.get("between"), given.get("views"))
        return next(({"id": i, "where": where} for i, where in reversed(made) if where == only and _has(document, i, needs)), None)
    fields = [f["name"] for f in (tools.TOOLS.get(tool) or {}).get("fields") or () if f["kind"] in ("column", "columns")]
    asked = [v for n in fields for v in _listed((given.get("params") or {}).get(n)) if isinstance(v, str)]
    lost = [v for v in asked if reader.lacks(v)]
    if not lost:
        return None
    above, step_up = set(), current
    while step_up != notebooks.MAIN:    # new steps start on a subset, and the column is on another one beside it
        step_up = (notebooks.data_object(document, step_up) or {}).get("source") or notebooks.MAIN
        above.add(step_up)
    beside = [(i, where) for i, where, base in subsets if base in above and i != current]
    held = [(i, where) for i, where in [*beside, *made]
            if set(lost) <= {str(c["name"]) for c in notebooks.work_of(document, i).get("columns") or ()}]
    return {"id": held[-1][0], "where": held[-1][1]} if held else None


def _mentioned(work, *given) -> set:
    """The columns of the data that the settings of a call name."""
    held, found = {str(c["name"]) for c in work.get("columns") or ()}, set()

    def walk(value):
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v)
        elif isinstance(value, str) and value in held:
            found.add(value)

    walk(given)
    return found


def _has(document, data_id, names) -> bool:
    """Whether cells set apart before hold these columns: one made after them is not in their file."""
    from plexora.plugins.scimap.server import notebooks

    return not names or names <= {str(c["name"]) for c in notebooks.work_of(document, data_id).get("columns") or ()}


def _listed(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else [] if value is None else [value]


def _view_named(reader, view):
    """One plot asked for, the names in its settings read (`naming.Reader`)."""
    if not isinstance(view, dict):
        return view
    out = dict(view)
    for key in ("settings", "opts"):
        if isinstance(out.get(key), dict):
            held = reader.view(out[key])
            by = next((k for k in ("group", "groups") if isinstance(held.get(k), str)), None)
            if by and reader.lacks_group(held[by]) and "groupby" not in held:
                # `group`: "Response" is the sample column to group by, not one group of that name to show alone.
                held["groupby"] = reader.column(held.pop(by))
            for name in _VIEW_GROUPS:
                value = held.get(name)
                if isinstance(value, str) and value:
                    held[name] = reader.row([value])[0]
                elif isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
                    held[name] = reader.row(value)
            out[key] = held
    return out


def on_one_type(notebook_id, tool, params, between, only, hypotheses) -> tuple:
    """`(params, only, hypotheses)` of a marker compared between groups of samples. A hypothesis that names a cell type
    beside the marker ("PD-L1 on macrophages") is about those cells alone, so the comparison runs on them: over every
    cell, it would answer another question. The table's rows are then markers, and the hypothesis is about its marker."""
    from plexora.plugins.scimap.server import acrosstypes

    params, rows = dict(params or {}), [h for h in hypotheses or () if isinstance(h, dict)]
    if tool != "expression" or not between:
        return params, only, hypotheses
    asked = params.get("labels") or params.get("source")
    # Grouped by the cell types, as asked for: each type compared, not all the cells of a sample together.
    each = acrosstypes.column(notebook_id, asked) if not only and (params.get("by_type") or asked in labelled(notebook_id)) else None
    params = {k: v for k, v in params.items() if k not in ("target", "reference", "replicate", "by_type", "labels")}
    if not only:
        types = {v.casefold(): (column, v) for column, values in reversed(labelled(notebook_id).items()) for v in values}
        named = {types[str(r).casefold()] for h in rows for r in h.get("row") or () if str(r).casefold() in types
                 and len(h.get("row") or ()) > 1}
        if each or len({value for _column, value in named}) > 1:
            # Several cell types: one test across all of them, corrected together (`acrosstypes`).
            between["each"] = each or next(iter(named))[0]
            return params, only, hypotheses
        only = {column: [value] for column, value in named} or None
    if only:
        held = {v.casefold() for values in _cells_named(only).values() for v in values}
        hypotheses = [{**h, "row": [r for r in h.get("row") or () if str(r).casefold() not in held] or h.get("row")}
                      for h in rows] if hypotheses else hypotheses
        # One cell type alone has nothing to be set beside: its plots show the groups.
        params["source"] = between.get("by")
    return params, only, hypotheses


def _where(notebook_id, work, only) -> dict:
    """`only` as a Subset step's conditions: the values as the data writes them, or a range of a number column."""
    if not isinstance(only, dict) or not only:
        _cells_named(only)    # refuses, with how it is written
    columns = {c["name"]: c for c in work.get("columns") or []}
    where = {}
    for column, rule in only.items():
        column = str(column)
        if column not in columns:
            _refuse(f"The data has no column {column!r}. The images are named in {work.get('image_column')}; the cells in: "
                    f"{', '.join(labelled(notebook_id)) or 'no column yet'}.")
        if isinstance(rule, dict):
            where[column] = rule    # {"min": 1, "max": 5} or {"not": [...]}: `subsetstep.clean_where` checks it
            continue
        known = [str(v) for v in columns[column].get("categories") or []]
        # What was left out from now on is no longer in these cells, and is still a name the data has.
        known += [str(v) for e in left_out(_document(notebook_id)) if e["column"] == column for v in e["values"]
                  if str(v) not in known]
        if not known and columns[column].get("kind") != "category":
            _refuse(f'{column} holds numbers: give a range, {{"{column}": {{"min": 1, "max": 5}}}}.')
        values = [str(v) for v in (rule if isinstance(rule, (list, tuple)) else [rule])]
        same = {v.casefold(): v for v in known}
        wrong = [v for v in values if v.casefold() not in same]
        if wrong:
            _refuse(f"{column} has no {wrong[0]!r}; it has {', '.join(known[:TYPES_NAMED])}.")
        where[column] = [same[v.casefold()] for v in values]
    return _kept_out(_document(notebook_id), where, columns)


def left_out(document) -> list:
    """What the person said to leave out of everything from now on: `[{column, values, why}]`."""
    return [e for e in document.get("left_out") or [] if e.get("column") and e.get("values")]


def _kept_out(document, where, columns) -> dict:
    """`where` with what was left out from now on still out: a step's own conditions narrow it, never undo it."""
    from plexora.plugins.scimap.server import holdout

    out = dict(where)
    for entry in left_out(document):
        column, gone = entry["column"], [str(v) for v in entry["values"]]
        if column not in columns:
            continue
        if entry.get("holdout") and holdout.is_confirming():
            continue    # a test written down first reads the patients set aside for it
        rule = out.get(column)
        if rule is None:
            out[column] = {"not": gone}
        elif isinstance(rule, list):
            kept = [v for v in rule if v not in gone]
            if not kept and entry.get("holdout"):
                _refuse(f"{', '.join(rule)} {'was' if len(rule) == 1 else 'were'} {holdout.WHY}: only a test written "
                        "down first reads them. Give the question and what is expected.")
            if not kept:
                _refuse(f"{', '.join(rule)} was left out of this notebook from now on"
                        f"{': ' + entry['why'] if entry.get('why') else ''}. To bring it back: only "
                        f'{{"{column}": {{"not": [], "from_now_on": true}}}}.')
            out[column] = kept
        elif isinstance(rule, dict):
            said = rule.get("not") if isinstance(rule.get("not"), (list, tuple)) else []
            out[column] = {**rule, "not": list(dict.fromkeys([*(str(v) for v in said), *gone]))}
    return out


def from_now_on(data) -> tuple:
    """`(standing, data)`: the conditions of `only` marked `from_now_on` (with the reason), taken out of the call:
    `{"patient": {"not": ["P02"], "from_now_on": "folded"}}` leaves P02 out of every later step, and
    `{"patient": {"not": [], "from_now_on": ...}}` brings the patients back."""
    only = data.get("only")
    if not isinstance(only, dict):
        return None, data
    cells, why, rest = {}, "", {}
    for column, rule in only.items():
        if isinstance(rule, dict) and "from_now_on" in rule:
            cells[str(column)] = [str(v) for v in rule.get("not") or []]
            why = why or ("" if rule["from_now_on"] in (True, False, None) else str(rule["from_now_on"]))
        else:
            rest[column] = rule
    if not cells:
        return None, data
    return {"cells": cells, "why": why}, {**data, "only": rest or None}


def leave_out(notebook_id, cells, why=None, *, by=None, wait=WAIT_SECONDS, on_step=None) -> dict:
    """Leave these cells out of every analysis from now on (`{column: [values]}`; an empty list brings a column's
    back). Kept with the notebook, so the next conversation leaves them out too, and new steps start without them."""
    from plexora.plugins.scimap.server import notebooks, store

    if not isinstance(cells, dict) or not cells:
        _refuse('Name a column and the values to leave out from now on, such as {"patient": ["P02"]}.')
    work = notebooks.work_of(_document(notebook_id), notebooks.MAIN)
    back = [str(c) for c, v in cells.items() if not v]
    named = {c: v for c, v in cells.items() if v}
    checked = {}
    if named:
        columns = {c["name"]: c for c in work.get("columns") or []}
        for column, values in named.items():
            if isinstance(values, dict):
                values = values.get("not") or []
            if str(column) not in columns:
                _refuse(f"The data has no column {column!r}. The images are named in {work.get('image_column')}.")
            known = {str(v).casefold(): str(v) for v in columns[str(column)].get("categories") or []}
            values = [str(v) for v in (values if isinstance(values, (list, tuple)) else [values])]
            wrong = [v for v in values if v.casefold() not in known]
            if wrong:
                _refuse(f"{column} has no {wrong[0]!r}; it has {', '.join(list(known.values())[:TYPES_NAMED])}.")
            checked[str(column)] = [known[v.casefold()] for v in values]
    why = " ".join(str(why or "").split())[:200]

    def change(doc):
        # Patients set aside for confirmation stay aside: only the sheet brings them back (`holdout.choose`).
        held = [e for e in doc.get("left_out") or [] if e.get("holdout")
                or (e.get("column") not in back and e.get("column") not in checked)]
        doc["left_out"] = held + [{"column": c, "values": v, "why": why, "by": (by or {}).get("kind") or "agent"}
                                  for c, v in checked.items()]
        doc["data_current"] = notebooks.MAIN

    store.mutate(notebook_id, change)
    standing = left_out(_document(notebook_id))
    out = {"left_out": [{k: e[k] for k in ("column", "values", "why") if e.get(k)} for e in standing]}
    if standing:
        first = standing[0]
        made = analyze(notebook_id, "subset", only={first["column"]: {"not": first["values"]}}, by=by, wait=wait,
                       on_step=on_step)
        out.update({k: made[k] for k in ("cell_id", "status", "new_steps_on") if made.get(k)})
    else:
        out["new_steps_on"] = "all cells"
    return out


def _cells_called(work, where) -> str:
    """A name for the cells `where` keeps: the values, or how many of them when they are too long to read."""
    values = [v for rule in where.values() if isinstance(rule, list) for v in rule]
    name = ", ".join(values)
    if name and len(name) <= 60 and all(isinstance(rule, list) for rule in where.values()):
        return name
    from plexora.plugins.scimap.server import subsetstep

    if len(where) == 1 and len(values) > 1:
        column = next(iter(where))
        if column == work.get("image_column"):
            return f"{len(values)} of {len(work.get('images') or values)} images"
        return f"{column}: {len(values)} values"[:60]
    return "; ".join(subsetstep.describe(where))[:60]


#: How a subset is asked for: it has no form of its own, so its settings are said here.
SUBSET_TAKES = ('A subset takes `only`: {"column": ["value", ...]} or {"number column": {"min": 1, "max": 5}}, and '
                '`params` {"name": "..."} for what to call it.')


def _chosen_from(document, base, where) -> str:
    """The data to choose `where` from: where `base` was itself chosen by those same columns, what it was cut from."""
    from plexora.plugins.scimap.server import notebooks

    held = notebooks.data_object(document, base) or {}
    before, source = held.get("where"), held.get("source")
    same = isinstance(where, dict) and isinstance(before, dict) and set(map(str, where)) == set(before)
    return source if same and notebooks.data_object(document, source) else base


def _subset_asked(notebook_id, params, only, cell_id=None) -> tuple:
    """`(settings, data)` of a Subset step asked for by itself: its conditions come as `only`, as for every analysis, or
    as `where`. Setting the cells apart and then running Subset on them asked for the same thing twice, and the second,
    without conditions, was refused (2026-12-29). `data`: what it is cut from. After "the S1 samples", "the S2 samples"
    chooses again among all of them, not within S1."""
    from plexora.plugins.scimap.server import notebooks

    params = dict(params or {})
    where, name = only or params.pop("where", None), params.pop("name", None)
    params.pop("where", None)
    if params or not (where or (cell_id and name)):
        _refuse(SUBSET_TAKES)
    document = _document(notebook_id)
    base = notebooks.data_id_of(document, cell_id) if cell_id else document.get("data_current") or notebooks.MAIN
    base = base if cell_id else _chosen_from(document, base, where)
    work = notebooks.work_of(document, base)
    out = {}
    if where:
        out["where"] = _where(notebook_id, work, where)
        out["name"] = _cells_called(work, out["where"])
    if name:
        out["name"] = str(name).strip()[:60]
    return out, base


def _start_on(notebook_id, data_id) -> None:
    """New steps start on this data from now on."""
    from plexora.plugins.scimap.server import notebooks, store

    def change(doc):
        if notebooks.data_object(doc, data_id) is not None:
            doc["data_current"] = data_id

    store.mutate(notebook_id, change)


def _cut(notebook_id, only, *, after, by, wait, on_step, step=None, named=()) -> dict:
    """The cells `only` keeps, as a Subset step: the one that is there, else a new one. The data new steps start on
    stays what it was: the next question is about all cells again. `step`: the step that will use them, which stands
    after it; cells chosen for it before by the same columns are chosen again, not within those. `named`: the settings it
    is for; the same cells set apart before a column of theirs was made are set apart again."""
    from plexora.plugins.scimap.server import notebooks, subsetstep

    from plexora.plugins.scimap.server import holdout

    document = _document(notebook_id)
    current = document.get("data_current") or notebooks.MAIN
    # A confirming test reads the patients set aside, which the data new steps start on leaves out: from all of it.
    base = notebooks.data_id_of(document, step) if step else notebooks.MAIN if holdout.is_confirming() else current
    if step:
        base = _chosen_from(document, base, only)
        order = [c["id"] for c in document["cells"]]
        after = order[max(0, order.index(step) - 1)]
    work = notebooks.work_of(document, base)
    where, needs = _where(notebook_id, work, only), _mentioned(work, *named)
    states = {c["id"]: c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]}
    held = next((c["id"] for c in document["cells"] if c["tool"] == "subset" and states.get(c["id"]) == "done"
                 and (c.get("params") or {}).get("where") == where and (c.get("data_id") or notebooks.MAIN) == base
                 and _has(document, subsetstep.data_id(c["id"]), needs)), None)
    new = held is None
    name = _cells_called(work, where)
    if new:
        op = {"op": "add_cell", "tool": "subset", "params": {"where": where, "name": name}, "offer": True,
              "data_id": base, **({"after": after} if after else {}), **({"by": by} if by else {})}
        notebooks.apply_ops(notebook_id, [op])
        held = op["_created"]
        if on_step:
            on_step(held, "started")
        ran = _run(notebook_id, held, confirm=True, wait=wait, by=(by or {}).get("kind") or "agent")
        if on_step:
            on_step(held, ran["status"])
        _start_on(notebook_id, current)
        if ran["status"] != "done":
            _refuse(f"The cells could not be set apart: {ran.get('error') or ran['status']}.", cell_id=held)
    return {"cell_id": held, "data_id": subsetstep.data_id(held), "name": name, "new": new,
            "words": "; ".join(subsetstep.describe(where))}


def _as_it_was(notebook_id, was) -> None:
    from plexora.plugins.scimap.server import store

    def back(doc):
        for i, c in enumerate(doc["cells"]):
            if c["id"] == was["id"] and (c.get("run") or {}).get("run_id") == (was.get("run") or {}).get("run_id") \
                    and not c.get("job_id"):
                doc["cells"][i] = was

    store.mutate(notebook_id, back)


def _uncut(notebook_id, cut, on_step=None) -> None:
    """Take back a subset made for an analysis that was then refused: the answer says nothing was added."""
    from plexora.plugins.scimap.server import notebooks

    if cut and cut["new"]:
        notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": cut["cell_id"]}])
        notebooks.remove_data(notebook_id, cut["data_id"])
        if on_step:
            on_step(cut["cell_id"], "failed")


def analyze(notebook_id, tool=None, params=None, *, cell_id=None, after=None, views=None, between=None,
            only=None, data_id=None, confirm=False, on_clash=None, by=None, wait=WAIT_SECONDS, on_step=None,
            clean=True, keep_refused=False, about=None) -> dict:
    """Make one analysis: the step, its run, its plots and, with `between`, the comparison across samples.

    `cell_id` changes and reruns a step that is there (the old result stays as a version) instead of adding one.
    Without it, a step that already says the same is used as it is (`reused`), as is a finished one asked only for
    more plots.
    `between`: `{by, replicate, ...}`, the settings of the comparison; `test` picks association or survival.
    `only`: `{column: [values]}`, the cells to run it on (`_cut`): one cell type, one cluster.
    `on_step(cell_id, stage)` hears a step start and how it ended, as it happens.
    `clean=False`: the person said to leave the quality check out (`clean_first`).
    `about`: `[[name, ...], ...]`, what the question is about: those rows of the result are told first.
    `keep_refused`: a step refused before it ran is left for the caller (`_compared`, which may describe instead)."""
    from plexora.plugins.scimap.server import functionstep, notebooks, regionstep, subsetstep

    first = cut = based = None
    if tool == functionstep.TOOL and isinstance((params or {}).get("function"), str):
        params = {**params, "function": functionstep.named(params["function"])}
    if tool == "regions" and not cell_id:   # a notebook has one: its ROIs are read again
        cell_id = (regionstep.step_of(_document(notebook_id)) or {}).get("id")
    if cell_id:
        cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
        if tool and tool != cell["tool"]:
            _refuse(f"That step is {step_name(cell)}, not {tool}. Leave cell_id out to add a new step.")
        tool = cell["tool"]
        params = _one_value(tool, _templated(notebook_id, tool, params))
        views, display = _display_of(tool, views)
        if tool == "subset" and (params or only):
            params, only = _subset_asked(notebook_id, params, only, cell_id)[0], None
        else:    # a function step's own function stands where only its plots or its settings are changed
            _checked(tool, {**({"function": (cell.get("params") or {}).get("function")} if tool == functionstep.TOOL else {}), **(params or {})}
                     if params or tool != functionstep.TOOL else cell.get("params"))
        params, between = _between(notebook_id, tool, params, between)
        was = copy.deepcopy(cell)
        params = _filled(tool, params, None) if params else params
        ops = [{"op": "set_params", "id": cell_id, "params": params, "agent": True}] if params else []
        if only:
            _panels(tool, views, [])
            current = _document(notebook_id).get("data_current") or notebooks.MAIN
            cut = _cut(notebook_id, only, after=after, by=by, wait=wait, on_step=on_step, step=cell_id, named=(params, between, views))
            notebooks.apply_ops(notebook_id, [{"op": "set_data", "id": cell_id, "data_id": cut["data_id"]}])
            _start_on(notebook_id, current)
    else:
        if not tool:
            _refuse("A call needs `tool` (an id under ANALYSES) to add a step, or `cell_id` to change one.")
        params = _templated(notebook_id, tool, params)
        params, only, views = _within_plot(notebook_id, tool, params, only, views, between)
        params, between = _compares_samples(notebook_id, tool, params, between)
        tool, params, between, based = _parts_compared(notebook_id, tool, params, between)
        numbered, params, between = _by_number(notebook_id, tool, params, between)
        if numbered != tool:
            tool, views = numbered, None    # the plots named are those of the comparison between groups
        views, display = _display_of(tool, views)
        if display:
            _display_held(notebook_id, None, display)
            params = {**display, **(params or {})}
        params = _one_value(tool, params)
        if tool == "subset":
            (params, data_id), only = _subset_asked(notebook_id, params, only), None
        else:
            _checked(tool, params)
        params, between = _between(notebook_id, tool, params, between)
        params = _grouped_as_compared(notebook_id, tool, params, between)
        params = _filled(tool, params, by, notebook_id)    # read before anything runs: what cannot be read adds no step
        _panels(tool, views, [])
        # The groups were named: what `between` runs without asking is not asked here either.
        confirm = confirm or bool((params or {}).get(_GROUPS_IN.get(tool)))
        if only:
            cut = _cut(notebook_id, only, after=after, by=by, wait=wait, on_step=on_step, named=(params, between, views))
            data_id = cut["data_id"]
            # After what was made on these cells before: a later step reads an earlier one, and stands below it.
            after = [c["id"] for c in _document(notebook_id)["cells"]
                     if c["id"] == cut["cell_id"] or c.get("data_id") == data_id][-1]
        first = clean_first(notebook_id, by=by, after=after, wait=wait, on_step=on_step) \
            if clean and not data_id and tool in NAMES_CELLS else None
        after = first["after"] if first else after
        ops = [{"op": "add_cell", "tool": tool, "params": params, "offer": True,
                **({"after": after} if after else {}), **({"data_id": data_id} if data_id else {}),
                **({"by": by} if by else {})}]
    no_plot = []
    panels = _panels(tool, views, no_plot)
    taken = None
    there = (cell_id if (panels or display) and not params and not cut and _state(notebook_id, cell_id) == "done" else None) if cell_id \
        else _already(notebook_id, ops[0])
    if no_plot and (there or cell_id and not params and not only):
        _refuse(no_plot[0])    # nothing would run: the plot was all that was asked for
    if there:
        if not cell_id:
            panels, display = _beside(notebook_id, there, tool, params, panels, display)
        ops, cell_id = [], there
    elif not cell_id:
        taken = _taken(notebook_id, ops[0], params, by)
    if panels and cell_id and not there:
        ops.append({"op": "set_views", "id": cell_id, "views": panels})
    elif panels and not there:
        ops[0]["views"] = panels
    elif panels:
        both = _shown_too(notebook_id, there, panels)
        ops = [{"op": "set_views", "id": there, "views": both}] if both else []
    if display and cell_id:
        _display_held(notebook_id, cell_id, display)
        ops.append({"op": "set_display", "id": cell_id, "display": display})
    if ops:
        try:
            notebooks.apply_ops(notebook_id, ops)
        except Exception:
            # Stored, and then something could not read it: the step it added goes, a changed one is as it was.
            draft = None if cell_id else ops[0].get("_created")
            if draft and any(c["id"] == draft for c in _document(notebook_id)["cells"]) and _never_ran(notebook_id, draft):
                _drop_drafts(notebook_id, [draft])
                _uncut(notebook_id, cut, on_step)
            elif cell_id and params:
                _as_it_was(notebook_id, was)
            raise
    made = cell_id or ops[0]["_created"]
    who = (by or {}).get("kind") or "agent"
    if there:
        ran = {"status": "done", "reused": True}
        if on_step:
            on_step(made, "reused")
    else:
        if on_step:
            on_step(made, "started")
        try:
            ran = _run(notebook_id, made, confirm=confirm, on_clash=on_clash, wait=wait, by=who)
        except Exception:
            # Refused before it ran: an assistant's own new step says nothing on the page, and it tries again.
            if keep_refused:
                pass
            elif not cell_id and who == "assistant" and _never_ran(notebook_id, made):
                notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": made}])
                _uncut(notebook_id, cut, on_step)
            elif cell_id:
                # A change refused before it ran leaves the step, its settings and its result as they were.
                _as_it_was(notebook_id, was)
                _uncut(notebook_id, cut, on_step)
            if on_step:
                on_step(made, "failed")
            raise
        made = _ran_as(notebook_id, made, ran, new=not cell_id)
        if on_step:
            on_step(made, ran["status"])
    out = {"cell_id": made, **ran, **({"quality_first": first["said"]} if first else {}),
           **({"only": cut["words"]} if cut else {}), **(_on(notebook_id, made) if not cut and tool != "subset" else {})}
    if ran["status"] == "failed" and tool == "python":
        from plexora.plugins.scimap.server import pystep

        held = (notebooks._find(_document(notebook_id), made).get("run") or {}).get("error") or {}  # noqa: SLF001
        out.update(pystep.failed(ran.get("error"), held.get("detail")))
    if ran["status"] != "done":
        return out
    if no_plot:
        out["plots_left_out"] = no_plot
    if tool == "subset":
        # Asked for by itself, the cells kept are what the next analyses are about, a subset that was there too.
        _start_on(notebook_id, subsetstep.data_id(made))
        out["new_steps_on"] = _new_steps_on(notebook_id)
    if tool == "quality":
        passed = _also("The cells that passed were not set apart", lambda: _passed(
            notebook_id, made, by=by, wait=wait, on_step=on_step, review=(taken or {}).get("review")))
        if passed:
            out["passed_quality"] = passed
    if taken and _adopted(notebook_id, made):
        out["taken_over_from"] = taken["taken"]["notebook"]
    out.update(read(notebook_id, made, about=about))
    if tool == "expression" and (between or {}).get("each") and between.get("test") in (None, "compare", _AUTO):
        from plexora.plugins.scimap.server import acrosstypes

        based = acrosstypes.taken(notebook_id, between)    # the one test across the cell types: `_comparison`
    if based:
        out["reference"] = based
    if panels:
        numbers = _also("The plots' numbers could not be read", lambda: _drawn_now(notebook_id, made, panels))
        if numbers:
            out["plot_numbers"] = numbers
    elif tool not in _SIZES_ANSWER and (out.get("table") or {}).get("columns", [])[:3] == ["group", "cells", "% of cells"]:
        # Its own table is only how many cells a group has: what was asked is in the plot it opens with.
        numbers = _also("The plot's numbers could not be read", lambda: _drawn_now(notebook_id, made, [
            {"view": p["view"], "opts": p.get("settings") or {}} for p in out.get("plots") or [] if p.get("open")][:1]))
        if numbers:
            out["plot_numbers"] = numbers
    if tool == "cluster":
        against = _also("The clusters were not set against the cell types", lambda: _second_look(notebook_id, made, by=by))
        if against:
            out["against_cell_types"] = against
    if between:
        settings = {}

        def compare():
            test, given = _comparison(notebook_id, made, tool, between)
            settings.update(given)
            _checked(test, given)
            # Below the step it compares, and below one made for it (`after`: "share of Treg in T cell") when that step was there.
            order = [c["id"] for c in _document(notebook_id)["cells"]]
            below = after if after in order and order.index(after) > order.index(made) else made
            return _compared(notebook_id, test, given, after=below, by=by, wait=wait, on_step=on_step, about=about)

        out["comparison"] = _also("The groups were not compared", compare)
        if out["comparison"].get("status") == "done" and not (out["comparison"].get("notes") or [""])[0].startswith("Describes"):
            # The step's own words say it made no test; the test is the comparison's.
            out["result"] = re.sub(r"\s*No test: [^.]*\(describes only\)\.", "", out.get("result") or "") or None
            out.pop("not_tested", None)
        caution = _caution(notebook_id, settings) if out["comparison"].get("status") != "failed" else None
        if caution:
            out = {"design": caution, **out}
    return _noticed_first(out)


def _noticed_first(out) -> dict:
    """What does not fit comes before the result it could change, once: a comparison rests on the same data."""
    beside = out.get("comparison")
    told = {d["id"]: d for held in (out, beside if isinstance(beside, dict) else {}) for d in held.get("noticed") or []}
    if not told:
        return out
    if isinstance(beside, dict):
        out = {**out, "comparison": {k: v for k, v in beside.items() if k != "noticed"}}
    return {"noticed": list(told.values()), **{k: v for k, v in out.items() if k != "noticed"}}


#: Steps whose group sizes are what was asked.
_SIZES_ANSWER = ("cluster", "celltypes", "name_groups", "quality", "subset", "outline", "regions", "python")


def _on(notebook_id, cell_id) -> dict:
    """`{on}`: the subset a step ran on, when it was not all cells and nobody named them in the call."""
    from plexora.plugins.scimap.server import notebooks

    document = _document(notebook_id)
    data_id = notebooks.data_id_of(document, notebooks._find(document, cell_id))  # noqa: SLF001
    held = notebooks.data_object(document, data_id) if data_id != notebooks.MAIN else None
    return {"on": f"{held.get('name')}, {held.get('n_cells') or 0:,} cells: not all cells"} if held else {}


def _also(what, work):
    """What follows a finished analysis. When it cannot be done the analysis still stands, and the call says both:
    raised, it read as an analysis that failed, and was made again."""
    from plexora.telemetry import agent_hooks

    try:
        return work()
    except RunError as exc:
        agent_hooks.partly(exc)
        return {"status": "failed", "error": f"{what}: {exc.message}", "note": "The analysis itself is done and stays."}
    except Exception as exc:  # noqa: BLE001 -- the result is there: what could not be added to it is said, not raised
        agent_hooks.partly(exc)
        _log.warning("%s", what, exc_info=True)
        return {"status": "failed", "error": f"{what}.", "note": "The analysis itself is done and stays."}


#: What a refusal written for the page asks for, and what does it from here: the page's words name its buttons.
_DOES = ((re.compile(r"no gate", re.I), "scimap_gate sets them."),
         (re.compile(r"pixel size|different sizes|different units", re.I), "scimap_edit_data sets pixel_size, once the person has said it."),
         (re.compile(r"[Ss]ample details|sample column|sample sheet|columns? of the samples", re.I),
          "scimap_edit_data fills in samples, from what the person says or a file they name."),
         (re.compile(r"\bROIs?\b.*\b(draw|add|none|no)\b|\b(draw|add|no)\b.*\bROIs?\b"),
          "ROIs: `outline` finds groups of cells and scimap_draw_rois keeps them, or scimap_edit_data reads an ROI file."))


def _by_which(tool, exc) -> str:
    """The assistant's own way to what a refusal asks for, after the page's words. A tool the notebook would run first
    is named as well (`exc.action`)."""
    if exc.code == "license_required" or "scimap_" in exc.message:
        return ""
    said = [how for wanted, how in _DOES if wanted.search(exc.message)]
    action = exc.action if isinstance(exc.action, dict) else {}
    if action.get("kind") == "add_step" and action.get("target"):
        said.insert(0, f"Run {action['target']} first.")
    return "".join(f" {s}" for s in said[:2])


def telling(notebook_id, work, tool=None):
    """`work()`, where a refusal also names the steps it left in the notebook: a call that adds steps and then fails
    is never reported as one that did nothing. A setting `tool` misses is named as the page's form names it: `detail`
    brings the names a call uses."""
    before = {c["id"] for c in _document(notebook_id)["cells"]}
    try:
        try:
            return work()
        except RunError:
            raise
        except Exception as exc:  # noqa: BLE001 -- told as a refusal the caller can read, with nothing half made left behind
            raise _unexpected(notebook_id, before, exc, tool) from exc
    except RunError as exc:
        from plexora.plugins.scimap.server import notebooks, tools

        stay = [c for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"] if c["id"] not in before]
        takes = [f["name"] for f in (tools.TOOLS.get(tool) or {}).get("fields") or [] if tools._taken(f)]  # noqa: SLF001
        if takes and exc.code == "invalid_input" and isinstance(exc.detail, dict):
            exc.detail = {**exc.detail, "settings": takes}
        exc.message = exc.message.rstrip() + _by_which(tool, exc)
        exc.args = (exc.message,)
        if stay:
            exc.message = (exc.message.rstrip() + " Added before that, and still in the notebook: "
                           + ", ".join(f"step {_number(_document(notebook_id), c['id'])} {step_name(c)} [{c['id']}], {c['state']}"
                                       for c in stay) + ". Do not make them again.")
            exc.args = (exc.message,)
        raise


def _drop_drafts(notebook_id, ids) -> None:
    """Take steps that never ran out of the document, and out of what Restore deleted steps offers."""
    from plexora.plugins.scimap.server import notebooks, store

    def gone(document):
        for cell_id in ids:
            if any(c["id"] == cell_id for c in document["cells"]):
                notebooks._apply(document, {"op": "remove_cell", "id": cell_id})  # noqa: SLF001
        document["deleted"] = [d for d in document.get("deleted") or [] if d["cell"]["id"] not in ids]

    store.mutate(notebook_id, gone)


def _unexpected(notebook_id, before, exc, tool) -> RunError:
    """A call that broke in a way nobody wrote a refusal for: the steps it added that never ran are taken out, and it is
    told as a refusal with what was raised. A draft left behind with a setting nothing could read kept the notebook from
    opening (2027-01-01)."""
    drafts = [c["id"] for c in _document(notebook_id)["cells"]
              if c["id"] not in before and not c.get("run") and not c.get("job_id")]
    if drafts:
        _drop_drafts(notebook_id, drafts)
    import uuid

    from plexora.plugins.scimap.server import registry

    reference = uuid.uuid4().hex[:8]
    _log.error("SCIMAP call failed %s", reference, exc_info=exc)
    name = registry.record(tool)["name"] if tool in registry.offered() else "The call"
    return RunError("invalid_input", f"{name} did not run: its settings could not be read as given "
                                     f"({type(exc).__name__}: {exc}; reference {reference}). No step was added.",
                    {"reference": reference, "type": type(exc).__name__})


#: What a call asked for and what ran in its place, while a call is heard (`rerouted`).
_REROUTED = contextvars.ContextVar("scimap_rerouted", default=None)


@contextlib.contextmanager
def rerouted():
    """`{asked: ran}` of every place this call was read as another analysis or another setting than it named, for the
    reply's `read_as`. The call still runs: what ran is a fact the model needs to read its result."""
    held = _REROUTED.get()
    if held is not None:    # a call inside a call (the comparison of a step) tells the one that is listening
        yield held
        return
    token = _REROUTED.set({})
    try:
        yield _REROUTED.get()
    finally:
        _REROUTED.reset(token)


def _read_otherwise(asked, ran) -> None:
    held = _REROUTED.get()
    if held is not None:
        held[str(asked)] = ran


#: What belongs beside `params`, and is often written inside it.
_BESIDE = ("only", "between", "views", "after", "cell_id")


def placed_right(tool, given) -> dict:
    """The call as it was meant: what stands inside `params` and belongs beside it, moved there."""
    from plexora.plugins.scimap.server import tools

    params = dict(given.get("params") or {})
    # Only what the installed SCIMAP Pro takes: a setting it does not have is refused by name, as before it existed.
    fields = {f["name"] for f in (tools.TOOLS.get(tool) or {}).get("fields") or [] if tools._taken(f)}  # noqa: SLF001
    moved = {k: params.pop(k) for k in _BESIDE if k in params and k not in fields and given.get(k) is None}
    column = _GROUPS_IN.get(tool)
    if column and given.get("notebook_id") and not params.get(column):
        # {"group": "MMR"} of a comparison: a sample column is what makes the groups, not the name of one.
        lost = next((k for k in params if (k == "groups" or k not in fields and _GROUP_CALLED.fullmatch(k)) and isinstance(params[k], str)
                     and _sample_column(given["notebook_id"], params[k])), None)
        if lost:
            params[column] = params.pop(lost)
    read = _settings_named(params, fields)
    kinds = {**labelled(given["notebook_id"]), **{k: () for k in _made_columns(given["notebook_id"])}} \
        if given.get("notebook_id") else {}
    for lost in [k for k, v in read.items() if k not in fields and isinstance(v, str)]:
        # `group_by: phenotype`: what the column holds says what was meant. One of the samples (an arm) is not this.
        name = "source" if "source" in fields and "source" not in read and read[lost] in kinds else \
            "split_by" if "split_by" in fields and "split_by" not in read and _GROUP_CALLED.fullmatch(lost) else lost
        read = {(name if k == lost else k): v for k, v in read.items()}
    read = _switched_on(tool, _said_otherwise(tool, _columns_of(tool, read, kinds)))
    if tool in ("composition", "expression") and read.get("source") and _is_image(given.get("notebook_id"), read["source"]):
        # `group_by: imageid`: by image is how these are drawn, not a grouping of the cells.
        read = {k: v for k, v in read.items() if k != "source"}
        if tool == "expression" and not (given.get("views") or moved.get("views")):
            given = {**given, "views": ["by_image"]}
    read, plots = _for_the_plots(tool, read, fields, given.get("views") or moved.get("views"))
    if plots:
        given, moved = {**given, "views": plots}, {k: v for k, v in moved.items() if k != "views"}
    only = given.get("only") or moved.get("only")
    if tool == "outline" and isinstance(only, str):
        only = {only: True}
    if tool == "outline" and isinstance(only, dict) and len(only) == 1 and not (set(read) & {"celltype", "marker"}):
        # "Outline, on the endothelial cells only": they are what the structure is made of, among all the cells.
        column, values = next(iter(only.items()))
        _read_otherwise("only", f"outline of {column} {values} among all cells: no subset was made")
        read, moved, given = {**read, "source": column, "celltype": values}, {k: v for k, v in moved.items() if k != "only"}, {
            k: v for k, v in given.items() if k != "only"}
    if tool == "outline" and not read.get("celltype"):
        lost = next((k for k in ("groups", "group", "types", "type", "cell_types", "cells") if k in read and k not in fields), None)
        if lost:
            read["celltype"] = read.pop(lost)
    between = given.get("between") or moved.get("between")
    if tool in tools.STAT_TOOLS and between:
        # A comparison is asked to compare: the groups are its own settings, and there is no second step to make.
        # Every setting given there is one of the test's: taken, or refused by name where it has none such (2027-01-01:
        # `adjust` was dropped without a word and the unadjusted step answered).
        asked = {"by": between} if isinstance(between, str) else {**(between.get("settings") or {}), **between}
        if asked.get("test") not in (None, _AUTO, tool):
            _refuse(f"{tools.TOOLS[tool]['name']} is the test itself, so `test` {asked['test']!r} is not one of its "
                    "settings: leave it out, or name another analysis as `tool`.")
        column = next((f for f in ("by", "outcome") if f in fields), None)
        asked = {(column if k == "by" and column else k): v for k, v in asked.items()
                 if k not in ("settings", "test") and v not in (None, "", [], {})}
        for name, value in _settings_named(asked, fields).items():
            if read.get(name) in (None, "", [], {}):
                read[name] = value
            elif read[name] != value and _listed(read[name]) != _listed(value):
                _refuse(f"{name} is given twice, as {read[name]!r} in `params` and as {value!r} in `between`: give it once.")
        moved.pop("between", None)
        given = {**given, "between": None}
    if "source" in fields and "source" not in read and read.get("label") and given.get("notebook_id") \
            and not given.get("cell_id") and read["label"] in labelled(given["notebook_id"]):
        # `label` names what the step makes. The name of a column that is there is the one to read.
        read["source"] = read.pop("label")
    return {**given, "params": read, **moved} if moved or read != (given.get("params") or {}) or given.get("between") != between else given


def _is_image(notebook_id, name) -> bool:
    from plexora.plugins.scimap.server import notebooks

    if not notebook_id or not isinstance(name, str):
        return False
    document = _document(notebook_id)
    return name.casefold() in ("image", "images", str(notebooks.work_of(document, document.get("data_current")).get("image_column") or "imageid").casefold())


def _sample_column(notebook_id, name) -> bool:
    from plexora.plugins.scimap.server import designcheck, tools

    return str(name) in designcheck._columns(tools._sample_rows(_document(notebook_id)))  # noqa: SLF001


def _for_the_plots(tool, params, fields, wanted) -> tuple:
    """`(params, views)`: a setting of the plots that were asked for, given beside the step's own (`image_group`), is
    given to those plots. `views` is None when there was none."""
    from plexora.plugins.scimap.server import views

    offered = {v.id: v.controls or () for v in views.CATALOGUE.get(views.FAMILY.get(tool), ())}
    asked = [{"view": v} if isinstance(v, str) else dict(v) for v in wanted or []] if isinstance(wanted, (list, tuple)) else []
    theirs = {k: v for k, v in params.items() if k not in fields and any(k in offered.get(p.get("view"), ()) for p in asked)}
    if not theirs:
        return params, None
    for p in asked:
        takes = {k: v for k, v in theirs.items() if k in offered.get(p.get("view"), ())}
        if takes:
            p["settings"] = {**takes, **(p.get("settings") or {})}
    return {k: v for k, v in params.items() if k not in theirs}, asked


#: Settings as other packages and SCIMAP Pro call them.
_ALSO = {**dict.fromkeys(("k", "neighbors", "nneighbors", "nneighs", "nearestneighbors"), ("knn",)),
         **dict.fromkeys(("nperms", "permutations", "shuffles"), ("shuffles", "permutations")), "fdr": ("alpha",),
         **dict.fromkeys(("within", "radius", "maxdistance", "distance"), ("reach",)), **dict.fromkeys(("purpose", "name", "description"), ("title",))}
#: Words of a setting's name that say only that it is a number of something.
_COUNTING = frozenset({"n", "num", "number", "of", "count", "the"})


def _said_otherwise(tool, params) -> dict:
    """`params` with each setting the tool does not have read by its words: `structure` is the setting the page calls
    Structure, `n_clusters` the one it calls Clusters, `k` the number of neighbors. Only where one unset setting fits and
    takes the value; anything else keeps its name and is refused with those there are."""
    from plexora.plugins.scimap.server import registry, tools

    fields = (tools.TOOLS.get(tool) or {}).get("fields") or []

    def words(text):
        found = re.findall(r"[a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(text)).lower())
        return frozenset(w.rstrip("s") for w in found if w not in _COUNTING)

    out, held = {}, {f["name"] for f in fields}
    for key, value in params.items():
        name = key
        if key not in held:
            free = [f for f in fields if f["name"] not in params and f["name"] not in out]
            also = _ALSO.get(re.sub(r"[^a-z]", "", str(key).lower()), ())
            fits = [f["name"] for f in free if f["name"] in also] or [f["name"] for f in free if words(key) and words(key) == words(f.get("label"))]
            if len(fits) == 1 and not registry.check(tool, {fits[0]: value}):
                name = fits[0]
                _read_otherwise(key, f"setting {name}")
        out[name] = value
    return out


def _columns_of(tool, params, kinds) -> dict:
    """`params` where a setting that takes a column of labels was given some of its values ("labels": ["T cell"]): the
    column that holds them."""
    from plexora.plugins.scimap.server import tools

    out = dict(params)
    for f in (tools.TOOLS.get(tool) or {}).get("fields") or []:
        asked = {str(v).casefold() for v in _listed(out.get(f["name"]))}
        if f["kind"] != "column" or not asked or asked & {str(k).casefold() for k in kinds}:
            continue
        holding = [k for k, values in kinds.items() if asked <= {str(v).casefold() for v in values}]
        if holding:
            out[f["name"]] = params["source"] if params.get("source") in holding else holding[0]
    return out


def _switched_on(tool, params) -> dict:
    """`params` with the choice a given setting belongs to: ten nearest cells are only read when the neighbors are the
    nearest ones, and the step would run on its radius without a word."""
    from plexora.plugins.scimap.server import tools

    fields = {f["name"]: f for f in (tools.TOOLS.get(tool) or {}).get("fields") or []}
    out = dict(params)
    for name, value in params.items():
        for key, wanted in ((fields.get(name) or {}).get("show_if") or {}).items():
            allowed = list(wanted) if isinstance(wanted, (list, tuple)) else [wanted]
            if value not in (None, "", [], {}) and key in fields and key not in params and allowed \
                    and fields[key].get("default") not in allowed:
                out[key] = allowed[0]
                _read_otherwise(key, f"{allowed[0]}, not its default {fields[key].get('default')}: {name} is read only then")
    return out


#: How a call names the column a step's result is split by, where the step has a `split_by`.
_GROUP_CALLED = re.compile(r"(group|split|by|facet)(_?by|_?column)?", re.I)


def _made_columns(notebook_id) -> set:
    """The groupings the notebook's steps made, on any of its data: a subset's clusters are a column there alone."""
    from plexora.plugins.scimap.server import notebooks

    return {str(e["label"]) for c in _document(notebook_id)["cells"] if c.get("tool") in ("cluster", "celltypes", "name_groups", "neighborhoods")
            for e in [(notebooks._shown_run(c) or {}).get("effective") or {}] if e.get("label")}  # noqa: SLF001


#: What SCIMAP Pro calls the column of cell labels a step reads. Not `groupBy`: that is as often what the images are split by.
_LABELS_CALLED = frozenset({"labels", "phenotype", "celltypecolumn", "labelcolumn"})
#: What to hold equal, in a comparison, a mixed model or a survival model.
_HELD_EQUAL = frozenset({"covariate", "covariates", "adjust", "adjustfor", "adjustedfor", "adjustby", "controlfor", "confounder", "confounders",
                         "holdequal"})
#: What a list of marker names is called elsewhere.
_MARKERS_CALLED = frozenset({"feature", "features", "gene", "genes"})


def _settings_named(params, fields) -> dict:
    """`params` under the tool's own names: `cell_type` for `celltype`, `minCells` for `min_cells`; and the column of
    labels as `source` (or `labels`) where the tool reads one and the call named it as SCIMAP Pro does (`phenotype`)."""
    def fold(name):
        return re.sub(r"[^a-z0-9]", "", str(name).lower())

    own, out = {}, {}
    for f in fields:
        own.setdefault(fold(f), f)
        own.setdefault(fold(f).rstrip("s"), f)
    for key, value in params.items():
        name = key if key in fields else own.get(fold(key)) or own.get(fold(key).rstrip("s"))
        if name is None and fold(key) in _LABELS_CALLED and isinstance(value, str):
            name = next((f for f in ("source", "labels") if f in fields), None)
        if name is None and fold(key) in _HELD_EQUAL:
            name = next((f for f in ("adjust", "covariate") if f in fields), None)
        if name is None and fold(key) in _MARKERS_CALLED and "markers" in fields:
            name, value = "markers", [value] if isinstance(value, str) else value
        if name in ("adjust", "covariate") and isinstance(value, str) and value:
            value = [value]
        if name is None or name in params and name != key or name in out:
            name = key
        out[name] = value
    return out


def _within_plot(notebook_id, tool, params, only, views, between) -> tuple:
    """`(params, only, views)`. Marker expression's By image is drawn inside one group of the step's own grouping
    (`within`): asked for that group alone, it is a setting of the plot on one step, not a subset and a step a group."""
    from plexora.plugins.scimap.server import notebooks, tools
    from plexora.plugins.scimap.server import views as catalogue

    if tool != "expression" or not only or not views or between or len(only) != 1:
        return params, only, views
    (column, values), = only.items()
    if not isinstance(values, (list, tuple)) or len(values) != 1:
        return params, only, views
    can = {v.id for v in catalogue.CATALOGUE["expression"] if "within" in (v.controls or ())}
    named = [v if isinstance(v, dict) else {"view": v} for v in views]
    if any(v.get("view") not in can for v in named):
        return params, only, views
    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current"))
    if (params or {}).get("source", column) != column \
            or column not in tools.columns_for("labels", tools.column_roles(document, work), work):
        return params, only, views
    _read_otherwise("only", f"plot setting within {values[0]}: the step ran on all cells, grouped by {column}")
    return {**(params or {}), "source": column}, None, [{**v, "settings": {**(v.get("settings") or {}), "within": str(values[0])}} for v in named]


def _compares_samples(notebook_id, tool, params, between) -> tuple:
    """`(params, between)`. Marker expression's own two-value test (`source`, `target`, `reference`) is for places in the
    tissue. Asked of a sample column it is the comparison of those two groups, which is `between`'s."""
    from plexora.plugins.scimap.server import designcheck, notebooks, tools

    given = params or {}
    if tool != "expression" or not (given.get("target") or given.get("reference")):
        return params, between
    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current"))
    column = given.get("source") or given.get("group_by")
    if column and str(column) in designcheck._columns(tools._sample_rows(document)):  # noqa: SLF001
        groups = [str(g) for g in (given.get("target"), given.get("reference")) if isinstance(g, (str, int, float))]
        asked = {"by": column, **({"groups": groups} if len(groups) == 2 else {}),
                 **({"reference": groups[-1]} if given.get("reference") else {})}
        left = {k: v for k, v in given.items() if k not in ("source", "target", "reference") and v != column}
        _read_otherwise("target, reference", f"between {column}: a sample column, so groups of samples were compared"
                + ("" if len(groups) == 2 else ", all of its groups"))
        return left, {**asked, **(between or {})}
    if given.get("source") not in tools.columns_for("parts", tools.column_roles(document, work), work):
        _refuse("Two groups of samples are compared with `between`, not with target and reference: "
                f'"between": {{"by": "{given.get("source") or "a sample column"}"}}. For one cell type, add `only`; '
                "for every cell type at once, params `by_type`: true.")
    return params, between


#: What Compare groups measures, as the analysis that measures it in two places of the same images.
_IN_PLACES = {None: "composition", "composition": "composition", "density": "composition", "expression": "expression"}


def inside_images(notebook_id, given) -> dict:
    """A call of SCIMAP Pro's differential expression for two kinds of cells of the same images (near a neutrophil and
    farther from one) as Marker expression's test, which holds the two against each other inside every image. The function
    compares groups of samples and refuses it (2026-12-30: five calls, then no answer)."""
    from plexora.plugins.scimap.server import acrosstypes, cellsets, designcheck, functionstep, notebooks, phenostep, tools

    params = given.get("params") or {}
    measure, asked = params.get("measure"), given.get("between")
    held = {**(asked.get("settings") or {}), **asked} if isinstance(asked, dict) else {}
    if not measure and held.get("measure") and isinstance(held.get("by"), str) and not cellsets._of_samples(_document(notebook_id), held["by"]):  # noqa: SLF001
        measure = held["measure"]    # a number, held against itself in two places of every image
    if given.get("tool") in ("composition", "expression") and isinstance(measure, str) and measure not in ("share", "density") and asked:
        # "The CD8 to Treg ratio, tumor against stroma": one number of each sample, and it is the number that is compared.
        rest = {k: v for k, v in params.items() if k in ("replicate", "groups", "reference")}
        asked = {"by": asked} if isinstance(asked, str) else {**(asked.get("settings") or {}), **{k: v for k, v in asked.items() if k not in ("settings", "test")}}
        _read_otherwise(given["tool"], f"compare: {measure} is one number of each sample, compared between {asked.get('by')}; "
                               f"no {given['tool']} step was made")
        return {**given, "tool": "compare", "between": None, "views": None,
                "params": {**rest, **{k: v for k, v in asked.items() if v is not None}, "measure": measure}}
    said = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
    by = said.get("groupBy") or said.get("groupby") or said.get("group_by")
    if given.get("tool") != functionstep.TOOL or not isinstance(by, str) \
            or functionstep.named(str(params.get("function") or "")) != acrosstypes.FUNCTION:
        return given
    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current"))
    if str(by) in designcheck._columns(tools._sample_rows(document)):  # noqa: SLF001
        return given
    if by not in tools.columns_for("parts", tools.column_roles(document, work), work) and not cellsets.says_cells(by, phenostep.Names(work)):
        return given
    kinds = said.get("cellType") or said.get("cell_type")
    only = given.get("only")
    held = labelled(notebook_id)
    if isinstance(kinds, str) and kinds not in held and not only:    # one type, not the column of them
        column = next((c for c, values in held.items() if kinds in values), None)
        only = {column: [kinds]} if column else only
    _read_otherwise(acrosstypes.FUNCTION, f"expression: {by} is inside every image, so its two values were compared inside each image")
    return {**given, "tool": "expression", "only": only, "views": None, "params": {
        "source": by, **{k: said[k] for k in ("target", "reference") if said.get(k)},
        **({"by_type": True, "labels": kinds} if kinds in held else {"by_type": False} if not only else {})}}


def _compares_parts(notebook_id, tool, params, between) -> tuple:
    """`(tool, params, between)` of `_parts_compared`."""
    return _parts_compared(notebook_id, tool, params, between)[:3]


def _parts_compared(notebook_id, tool, params, between) -> tuple:
    """`(tool, params, between, reference)`. Groups that are parts of an image (left and right half, core and margin, an ROI)
    are no groups of samples: every image holds both, so each is its own control. That is Cell composition's and Marker
    expression's own paired test (2026-12-30: asked with `between` it failed, and a script ran a Wilcoxon test instead).
    `reference`: what to say of the part the other is read against, where the call named none and one was taken."""
    from plexora.plugins.scimap.server import acrosstypes, designcheck, notebooks, tools

    given = dict(params or {})
    by = (between or {}).get("by") or (given.get("by") if tool == "compare" else None)
    if not by or tool in ("association", "survival"):
        return tool, params, between, None
    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current"))
    if str(by) in designcheck._columns(tools._sample_rows(document)) \
            or by not in tools.columns_for("parts", tools.column_roles(document, work), work):  # noqa: SLF001
        return tool, params, between, None
    if tool == "compare" and given.get("what") == "measure":
        if (between or {}).get("by"):
            _read_otherwise("between", f"paired inside each image: {by} is part of every image")
        return tool, {**given, "by": by}, None if (between or {}).get("by") else between, None    # a number of each part, paired inside each image
    does = _IN_PLACES.get(given.get("what")) if tool == "compare" else tool if tool in ("composition", "expression") else None
    held = [str(v) for v in tools._category_info(work).get(by) or ()]  # noqa: SLF001
    if does is None:
        _refuse(f"{by} is part of each image ({', '.join(held[:6])}), not a group of samples. Cell composition and Marker "
                f"expression compare such parts, paired inside each image. For another analysis, run it on one part at a time: "
                f'`only` {{"{by}": ["{held[0] if held else "a value"}"]}}.')
    asked = {**(between or {}), **given}
    groups = [str(g) for g in asked.get("groups") or held]
    reference, based = acrosstypes.reference(groups, asked.get("reference") or asked.get("against"), last=True) \
        if len(groups) == 2 or asked.get("reference") or asked.get("against") else (None, None)
    kept = {k: v for k, v in given.items() if k in {f["name"] for f in tools.TOOLS[does]["fields"]}}
    if asked.get("replicate"):
        kept["replicate"] = asked["replicate"]
    if does == "composition":
        kept.update(split_by=by, **({"against": reference} if reference else {}),
                    **({"measure": "density"} if given.get("what") == "density" else {}))
        _in_each_image(tool, does, by)
        return does, kept, None, based
    if len(groups) != 2:
        _refuse(f"{by} has {len(groups)} values ({', '.join(groups[:8])}): name the two to compare, as `groups`.")
    kept.update(source=by, target=next(g for g in groups if g != str(reference)), reference=str(reference))
    _in_each_image(tool, does, by)
    return does, kept, None, based


def _in_each_image(tool, does, by) -> None:
    _read_otherwise(tool if tool != does else "between", f"{does}: {by} is part of every image, so its parts were compared inside each")


def _caution(notebook_id, settings) -> str | None:
    """What this data cannot tell about the groups just compared, where the design settles that already: said with the
    result, because that is where it is needed."""
    from plexora.plugins.scimap.server import designcheck

    column = (settings or {}).get("by") or (settings or {}).get("outcome")
    try:
        found = designcheck.splits_as(designcheck.of(notebook_id), column)
    except Exception:  # noqa: BLE001 -- the result stands without it
        return None
    if not found:
        return None
    if found["id"] == "same_split":
        return found["text"]
    other = next((c for c in found["columns"] if c != column), "the other column").replace("_", " ")
    return (f"{found['text']} Correcting for the {other} takes both away. Samples of both {column} groups in one "
            f"{other} would tell them apart.")


def _compared(notebook_id, test, settings, *, after, by, wait, on_step, about=None) -> dict:
    """The comparison between groups. With too few samples to test, the groups are described side by side where that
    can be done (`not_tested` says why there is no test), and the analysis itself still stands."""
    from plexora.plugins.scimap.server import notebooks

    made = []
    # On the cells the analysis was made on: a comparison of markers names no column that would lead it there.
    data_id = notebooks.data_id_of(_document(notebook_id), notebooks._find(_document(notebook_id), after))  # noqa: SLF001

    def heard(cell_id, stage):
        made.append(cell_id)
        if on_step and stage != "failed":
            on_step(cell_id, stage)

    # The same comparison, left behind by the change just made, is brought up to date where it stands: a second one beside
    # it left the claims it tests out of date.
    old = _already(notebook_id, {"op": "add_cell", "tool": test, "params": settings, "agent": True, "data_id": data_id}, "outdated")
    try:
        if old:
            return analyze(notebook_id, cell_id=old, confirm=True, by=by, wait=wait, on_step=heard, keep_refused=True, about=about)
        return analyze(notebook_id, test, settings, after=after, data_id=data_id, confirm=True, by=by, wait=wait,
                       on_step=heard, keep_refused=True, about=about)
    except RunError as exc:
        if (exc.detail or {}).get("reason") != "too_few_samples" or not made:
            if made and (by or {}).get("kind") == "assistant" and _never_ran(notebook_id, made[-1]):
                notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": made[-1]}])
            if on_step and made:
                on_step(made[-1], "failed")
            raise
        why, can = exc.message, bool(exc.action)
    if not can:
        if made[-1] != old:    # one that was there keeps its earlier result
            notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": made[-1]}])
        return {"status": "not_tested", "not_tested": why}
    notebooks.apply_ops(notebook_id, [{"op": "set_params", "id": made[-1], "agent": True, "params": {"describe": True}}])
    same = _described_already(notebook_id, made[-1])
    if same:
        notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": made[-1]}])
        made.append(same)
        ran = {"status": "done", "reused": True}
    else:
        ran = _run(notebook_id, made[-1], confirm=True, wait=wait, by=(by or {}).get("kind") or "agent")
    if on_step and same:
        on_step(same, "reused")
    elif on_step:
        on_step(made[-1], ran["status"])
    out = {"cell_id": made[-1], **ran, "not_tested": why}
    return {**out, **digest(notebook_id, made[-1], about=about)} if ran["status"] == "done" else out


def _described_already(notebook_id, cell_id) -> str | None:
    """Another step that describes the same groups side by side, done: one of them is enough."""
    from plexora.plugins.scimap.server import notebooks, tools

    document = _document(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    wanted = tools.effective(cell["tool"], cell["params"], notebooks.work_for(document, cell), document, cell_id)
    states = {c["id"]: c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]}
    for other in document["cells"]:
        held = (notebooks._shown_run(other) or {}).get("effective") or {}  # noqa: SLF001
        if other["id"] != cell_id and other["tool"] == cell["tool"] and states.get(other["id"]) == "done" \
                and (held.get("display") or {}).get("described") and held.get("inputs") == wanted.get("inputs") \
                and (other.get("data_id") or notebooks.MAIN) == (cell.get("data_id") or notebooks.MAIN):
            return other["id"]
    return None


#: The edits `change` makes, as the page's buttons do.
def _checks_of(notebook_id, cell_id) -> list:
    """The steps the assistant added by itself to check `cell_id` and that nothing else reads (clusters set against its
    cell types): without it they check nothing. Last first, so that none is removed before the one that reads it."""
    from plexora.plugins.scimap.server import notebooks

    cells = _document(notebook_id)["cells"]

    def ran(cell):
        return (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001

    def reads(cell):
        inputs = ran(cell).get("inputs") or {}
        return {v for v in inputs.values() if isinstance(v, str)}

    def check(cell):
        return (cell.get("by") or {}).get("role") == "check" and (cell.get("by") or {}).get("kind") == "assistant"

    at = next((i for i, c in enumerate(cells) if c["id"] == cell_id), None)
    if at is None:
        return []
    mine = ran(cells[at]).get("label")
    # Made right after the step, in one go: what follows it without a break, and reads it or stands under what does.
    follow = []
    for cell in cells[at + 1:]:
        if not check(cell):
            break
        follow.append(cell)
    if not mine or not any(mine in reads(c) for c in follow):
        return []
    keep = {c["id"] for c in follow}
    outside = {v for c in cells if c["id"] not in keep and c["id"] != cell_id for v in reads(c)}
    return [c["id"] for c in reversed(follow) if ran(c).get("label") not in outside]


CHANGES = ("show", "views", "colors", "version", "open", "close", "remove", "restore", "move", "keep", "stop", "title", "data", "viewer")


def change(notebook_id, cell_id, action, *, views=None, position=None, colors=None, column=None, version=None,
           title=None, data=None, groups=None, image=None, on_show=None, on_viewer=None, by=None, cell_ids=None,
           made_by=None, drop_data=False) -> dict:
    """The edits a person makes on a step's head: go to it (`show`), choose its plots and how they look (`views`), set
    its groups' colors (`colors`), put back an earlier version (`version`), fold and unfold it, remove, restore, move,
    keep and stop it; the notebook's `title`; and the `data` new steps start on. `on_show(cell_id, asked)` brings the page to a step.
    `cell_ids`, `made_by`: several steps removed or restored in one call (`_several`). `drop_data`: a removed step's
    columns go from the data too, unless another step or notebook reads them."""
    from plexora.plugins.scimap.server import notebooks

    if action not in CHANGES:
        _refuse(f"unknown change {action!r}; one of {', '.join(CHANGES)}")
    if action in ("remove", "restore") and (cell_ids or made_by):
        return _several(notebook_id, action, [*([cell_id] if cell_id else []), *(cell_ids or [])], made_by, drop_data)
    if action == "title":
        if not str(title or "").strip():
            _refuse("Give the notebook's new title as `title`.")
        notebooks.apply_ops(notebook_id, [{"op": "set_title", "title": title}])
        return {"done": action, "title": _document(notebook_id)["title"]}
    if action == "data":
        held = notebooks.data_list(_document(notebook_id))
        found = next((d for d in held if str(data or "").casefold() in (d["id"].casefold(), str(d["name"]).casefold())), None)
        if not found:
            _refuse(f"There is no data named {data!r}; there is {', '.join(str(d['name']) for d in held)}.")
        _start_on(notebook_id, found["id"])
        return {"done": action, "new_steps_on": _new_steps_on(notebook_id) or found["name"]}
    if action == "viewer" and (cell_id or column):
        return _in_viewer(notebook_id, cell_id, column, groups, image, on_viewer)
    if action == "colors" and not cell_id:    # a group's color is the notebook's, not one step's
        cells = _document(notebook_id)["cells"]
        return {"done": action, **_colored(notebook_id, next((c for c in reversed(cells) if c.get("run")), cells[0]), colors, column)}
    if not cell_id:
        _refuse("Name the step by its cell_id." if action != "viewer" else "Name the step by its cell_id, or a column.")
    if action == "stop":
        return {"cell_id": cell_id, "stopped": bool(notebooks.cancel_cell(notebook_id, cell_id))}
    if action == "restore":
        notebooks.apply_ops(notebook_id, [{"op": "restore_deleted", "id": cell_id}])
        return {"cell_id": cell_id, "done": action}
    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    out = {"cell_id": cell_id, "step": _number(_document(notebook_id), cell_id), "done": action}

    def shown(asked=False):
        if on_show:
            on_show(cell_id, asked)
        return bool(on_show)

    if action == "show":
        notebooks.apply_ops(notebook_id, [{"op": "set_collapsed", "id": cell_id, "collapsed": False}])
        return {**out, "on_the_page": shown(True)}
    if action == "views":
        return {**out, **_replot(notebook_id, cell, views), "on_the_page": shown()}
    if action == "colors":
        return {**out, **_colored(notebook_id, cell, colors, column)}
    if action == "version":
        return {**out, **_put_back(notebook_id, cell, version)}
    if action == "remove":
        if cell.get("tool") == "prepare":
            _refuse("Prepare data stays: every step reads it.")
        from plexora.plugins.scimap.server import lineage

        checks = _checks_of(notebook_id, cell_id)
        wrote = sorted(lineage.columns_made(lineage.shown_run(cell))) if drop_data else []
        was = _document(notebook_id).get("data_current") or notebooks.MAIN
        notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": c, **({"drop_column": True} if drop_data else {})}
                                          for c in (*checks, cell_id)])
        # Removing a Subset step moves new steps to the cells it was cut from (`notebooks.off_removed`).
        moved = (_document(notebook_id).get("data_current") or notebooks.MAIN) != was
        return {"cell_id": cell_id, "done": action, "undo": "restore", **({"removed_with_it": checks} if checks else {}),
                **({"new_steps_on": _new_steps_on(notebook_id) or "all cells"} if moved else {}),
                **({"columns_it_wrote": wrote, "dropped": "those no other step or notebook reads"} if wrote else {})}
    op = {"move": {"op": "move_cell", "id": cell_id, "to": max(0, int(position or 1) - 1)},
          "keep": {"op": "keep", "id": cell_id},
          "open": {"op": "set_collapsed", "id": cell_id, "collapsed": False},
          "close": {"op": "set_collapsed", "id": cell_id, "collapsed": True}}[action]
    notebooks.apply_ops(notebook_id, [op])
    return {**out, "step": _number(_document(notebook_id), cell_id)}


def _several(notebook_id, action, cell_ids, made_by, drop_data) -> dict:
    """Several steps removed, or put back, in one call: those named and, with `made_by`, every step that author added.
    Each is removed as one alone would be; the reply names what went and what could not."""
    cells = _document(notebook_id)["cells"]
    if made_by and action == "remove":
        cell_ids = [*cell_ids, *(c["id"] for c in cells if (c.get("by") or {}).get("kind") == made_by and c.get("tool") != "prepare")]
    elif made_by:
        cell_ids = [*cell_ids, *(d["cell"]["id"] for d in _document(notebook_id).get("deleted") or ()
                                 if (d["cell"].get("by") or {}).get("kind") == made_by)]
    cell_ids = list(dict.fromkeys(map(str, cell_ids)))
    if not cell_ids:
        _refuse(f"The {made_by} added no step that is {'in the notebook' if action == 'remove' else 'kept to restore'}.")
    names = {c["id"]: f"{i}. {step_name(c)} [{c['id']}]" for i, c in enumerate(cells, 1)}
    done, left, wrote, on = [], [], [], None
    # Last first: a step goes before the one it reads.
    for cell_id in sorted(cell_ids, key=lambda i: -list(names).index(i) if i in names else 0):
        if action == "remove" and cell_id in done:
            continue    # went with the step it checked
        try:
            said = change(notebook_id, cell_id, action, drop_data=drop_data)
        except RunError as exc:
            left.append({"cell_id": cell_id, "why": exc.message})
            continue
        done += [*(said.get("removed_with_it") or ()), cell_id]
        wrote += said.get("columns_it_wrote") or ()
        on = said.get("new_steps_on") or on
    after = _document(notebook_id)
    kept = len(after.get("deleted") or ())
    names = {**{c["id"]: f"{i}. {step_name(c)} [{c['id']}]" for i, c in enumerate(after["cells"], 1)}, **names}
    return {"done": action, ("removed" if action == "remove" else "restored"): [names.get(i, i) for i in reversed(done)],
            **({"not_removed" if action == "remove" else "not_restored": left} if left else {}),
            **({"new_steps_on": on} if on else {}),
            **({"columns_they_wrote": sorted(set(wrote)), "dropped": "those no other step or notebook reads"} if wrote else {}),
            **({"undo": f"restore, with cell_ids; the last {kept} removed steps are kept"} if action == "remove" and done else {})}


def _in_viewer(notebook_id, cell_id, column, groups, image, on_viewer) -> dict:
    """The image viewer's cells colored by a step's result or a column. `on_viewer(title, cell_id, asked)` offers the
    person the way there: a chat never takes them off the notebook."""
    from plexora.plugins.scimap.server import naming, notebooks
    from plexora.plugins.scimap.server.context import has_image

    document = _document(notebook_id)
    data_id = notebooks.data_id_of(document, notebooks._find(document, cell_id)) if cell_id else document.get("data_current")  # noqa: SLF001
    reader = naming.Reader(notebook_id, data_id)
    if column:
        named_ = reader.column(column)
        if named_ is None:
            _refuse(f"There is no column {column!r}. The cells are named in: {', '.join(labelled(notebook_id)) or 'none yet'}.")
        column = named_
    elif groups and cell_id is None:
        column = reader.saying(groups)
    if groups:
        # A step colors by what it made, or by the labels it read.
        run = (notebooks._shown_run(notebooks._find(document, cell_id)) or {}).get("effective") or {} if cell_id else {}  # noqa: SLF001
        own = [c for c in (run.get("label"), *(run.get("inputs") or {}).values()) if isinstance(c, str) and c in reader.columns]
        of = column or next((c for c in own if reader.values(c)), None)
        groups = [reader.value(g, of) for g in groups] if of else groups
    image = naming.one_of(image, reader.work.get("images") or ()) or _refuse(
        f"There is no image {image!r}.") if image else None
    shown = notebooks.show_in_viewer(notebook_id, cell_id, focus=groups, column=column, image=image, data_id=data_id)
    held = shown.get("overlay")
    if not held:
        _refuse("This step's result does not color cells. Name a `column` that does.")
    if on_viewer:
        on_viewer(held.get("title"), cell_id, {k: v for k, v in (("focus", groups), ("column", column), ("image", image),
                                                                ("data_id", None if cell_id else data_id)) if v})
    return {"done": "viewer", "colored_by": held.get("column") or column, **({"only": groups} if groups else {}),
            "opens_on": shown["project"], "note": (
                f"{shown['project']} has no tissue image linked, so there is nothing to show it on yet: the button in the chat "
                "asks the person for the image. Say so; the step's own map shows the cells without one."
                if not has_image(shown["project"]) else "The viewer shows it. The person has a button to it in the chat.")}


def _replot(notebook_id, cell, views) -> dict:
    """The plots a step shows, set and drawn: one that cannot be drawn is refused with the reason and nothing changes."""
    from plexora.plugins.scimap.server import notebooks

    views, display = _display_of(cell["tool"], views)
    panels = _panels(cell["tool"], views)
    if not panels and not display:
        _refuse("Name the plots to show as `views`.")
    numbers = []
    if panels and notebooks._shown_run(cell) and not display:  # noqa: SLF001
        for panel in panels:
            said = plot_numbers(notebook_id, cell["id"], panel["view"], panel["opts"])
            if said.get("not_drawn"):
                _refuse(f"{panel['view']} could not be drawn so: {said['not_drawn']} The step shows what it did before.")
            numbers.append(said)
    ops = [{"op": "set_views", "id": cell["id"], "views": panels}] if panels else []
    if display:
        _display_held(notebook_id, cell["id"], display)
        ops.append({"op": "set_display", "id": cell["id"], "display": display})
    notebooks.apply_ops(notebook_id, ops)
    return {"shows": [p["view"] for p in panels], **({"display": display} if display else {}),
            **({"plot_numbers": numbers[:2]} if numbers else {})}


def _hex(color) -> str:
    """A color as the notebook keeps it, from a name or a code."""
    from matplotlib.colors import to_hex

    try:
        return to_hex(str(color).strip())
    except ValueError:
        _refuse(f"{color!r} is not a color: use a name or #RRGGBB.")


def _colored(notebook_id, cell, colors, column) -> dict:
    """Groups' colors, on every plot, map and download of the notebook."""
    from plexora.plugins.scimap.server import notebooks, palette

    if not isinstance(colors, dict) or not colors:
        _refuse('Give `colors` as {"Neutrophils": "#d62728"}.')
    work = notebooks.work_for(_document(notebook_id), cell)
    known = {c["name"]: [str(v) for v in c.get("categories") or []] for c in work.get("columns") or []
             if c.get("kind") == "category"}
    eff = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
    inputs = eff.get("inputs") or {}
    first = [column] if column else [eff.get("label"), inputs.get("labels"), inputs.get("source"),
                                     (eff.get("display") or {}).get("color"), *known]
    wanted = {str(k).casefold() for k in colors}
    held = next((c for c in first if c in known and wanted <= {v.casefold() for v in known[c]}), None)
    if held is None:
        _refuse(f"No column holds {', '.join(map(str, colors))}." if not column else
                f"{column} has no such groups; it has {', '.join(known.get(column, [])[:TYPES_NAMED]) or 'none'}.")
    same = {v.casefold(): v for v in known[held]}
    chosen = {same[str(k).casefold()]: _hex(v) for k, v in colors.items()}
    for group, color in chosen.items():
        palette.set_color(notebook_id, held, group, color)
    drawn = [c["id"] for c in _document(notebook_id)["cells"] if c.get("tool") == "custom_plot"
             and held in (((notebooks._shown_run(c) or {}).get("effective") or {}).get("columns") or ())]  # noqa: SLF001
    # A custom plot keeps the colors it was drawn with until it runs again.
    again = {c: _also("The plot was not drawn again", lambda c=c: {"status": _run(notebook_id, c, confirm=True, by="assistant")["status"]})
             for c in drawn}
    failed = {c: r.get("error") or r["status"] for c, r in again.items() if r["status"] != "done"}
    return {"column": held, "colors": chosen, "meaning": "On every plot, map and download of this notebook.",
            **({"drawn_again": [c for c in drawn if c not in failed], "note": "A custom plot whose code names its own colors keeps "
                "them: change those in its code (scimap_analyze with its cell_id)."} if drawn else {}),
            **({"not_drawn_again": failed} if failed else {})}


def _put_back(notebook_id, cell, version) -> dict:
    from plexora.plugins.scimap.server import notebooks

    runs = [r for r in notebooks._versions(notebook_id, cell["id"]) if r.get("status") == "done"]  # noqa: SLF001
    now = (cell.get("run") or {}).get("run_id")
    if version is None:
        return {"versions": [{"version": r["version"], **({"current": True} if r["run_id"] == now else {}),
                              "settings": r.get("params") or {}} for r in runs],
                "how": "Call again with the version to put back."}
    notebooks.make_current(notebook_id, cell["id"], int(version))
    return read(notebook_id, cell["id"])


def settings_of(notebook_id, cell_id, view, given=None) -> dict:
    """The settings to draw a plot with: those given, else the ones the step shows it with."""
    from plexora.plugins.scimap.server import naming, notebooks

    document = _document(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    if given:
        given = _view_named(naming.Reader(notebook_id, notebooks.data_id_of(document, cell)), {"settings": given})["settings"]
    (wanted,), display = _display_of(cell["tool"], [{"view": view, "settings": given or {}}])
    # A UMAP's color is the step's, a marker's too: the plot is drawn in it.
    color = display.get("color") or ((cell.get("params") or {}).get("color") if cell["tool"] == "umap" else None)
    held = _panels(cell["tool"], [wanted])[0]["opts"] if given else \
        next((p.get("opts") or {} for p in cell.get("views") or [] if p.get("view") == view), {})
    return {**({"color": color} if color else {}), **held}


def open_plot(notebook_id, cell_id) -> str:
    """The first plot a step shows."""
    from plexora.plugins.scimap.server import notebooks, views

    document = _document(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    _run_, work, effective, display = _drawing(notebook_id, document, cell)
    shown = [p["view"] for p in views.panels_of(cell, views.context(cell["tool"], effective, work, display))
             if p["view"] != "table"]
    if not shown:
        _refuse("This step shows no plot.")
    return shown[0]


def picture(notebook_id, cell_id, view, opts=None) -> dict:
    """A step's plot as the page draws it, for the model to look at."""
    from plexora.plugins.scimap.server import notebooks

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    entry = notebooks.view_for(notebook_id, cell_id, view, opts or {})
    if entry.get("error") or entry.get("unavailable"):
        _refuse(entry.get("error") or entry["unavailable"])
    try:
        data, name = notebooks.figure_file(notebook_id, cell_id, view, "png", view=view, opts=opts or {})
    except (ValueError, RunError) as exc:
        if "table of numbers" not in str(exc):
            raise
        return {"cell_id": cell_id, **plot_numbers(notebook_id, cell_id, view, opts, rows=PLOT_ROWS)}    # there is nothing to look at but the numbers
    return {"cell_id": cell_id, "step": step_name(cell), "view": view, "title": entry.get("title"),
            "note": entry.get("note"), "_images": [data]}
