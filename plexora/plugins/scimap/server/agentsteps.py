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

import copy
import logging
import re

from plexora.plugins.scimap.server import lexicon
from plexora.plugins.scimap.server.adapter import RunError

_log = logging.getLogger(__name__)

#: Rows of a table a model is sent; `rows` pages through the rest.
TABLE_ROWS = 12
#: How long one call waits for its step before it says it is still running.
WAIT_SECONDS = 600
#: Fewer images (or patients) than this and a result is a trend: no test across them can settle it, the floor SCIMAP
#: Pro's own tests across images keep.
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
    rows = found["rows"]
    offset, limit = max(0, int(offset or 0)), max(1, min(int(limit or TABLE_ROWS), 200))
    return {"columns": [c["label"] for c in found["columns"]], "rows": rows[offset:offset + limit],
            "of": found.get("total") or len(rows), **({"from": offset} if offset else {})}


def main_table(body, rows=TABLE_ROWS) -> dict | None:
    """What a step found, as rows: its own table, or the one its groups, pairs or shares make."""
    return table(body, limit=rows) or _group_rows(body) or _pair_rows(body, rows) or _share_rows(body)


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
    return {"columns": ["group", "cells", "% of cells"] + (["suggested name"] if names else []),
            "rows": rows[:TABLE_ROWS * 2], "of": len(rows)}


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


#: How many of a cell type's clusters are named, and the share of its cells below which one is not worth naming.
_MOST, _WORTH = 3, 0.1
#: When clusters support a type named by gates: `_set_against`.
_MOSTLY, _ENRICHED = 0.5, 2.0


def _set_against(notebook_id, clustered, made) -> dict | None:
    """The clusters set against the cell types named from gates, from the composition step `made`: which clusters
    each type's cells fall in, and what the cells no rule named are. The numbers are the step's own counts."""
    from plexora.plugins.scimap.server import notebooks

    body, groups = notebooks.summary(notebook_id, made), notebooks.summary(notebook_id, clustered)
    kinds, clusters, counts = body.get("categories") or [], body.get("rows") or [], body.get("counts") or []
    if not kinds or not counts:
        return None
    names = {str(r.get("cluster")): r.get("name") for r in groups.get("names") or []
             if isinstance(r, dict) and r.get("name")}

    def called(cluster):
        return f"{cluster} ({names[str(cluster)]})" if str(cluster) in names else str(cluster)

    everyone = sum(sum(row) for row in counts) or 1
    types, unnamed, astray = [], [], []
    for k, kind in enumerate(kinds):
        total = sum(row[k] for row in counts)
        if not total:
            continue
        top = sorted(((row[k] / total, row[k] / (sum(row) or 1), c) for row, c in zip(counts, clusters)), reverse=True)
        held = [f"{100 * share:.0f}% in cluster {called(c)}, where {100 * inside:.0f}% of the cells are called this"
                for share, inside, c in top[:_MOST] if share >= _WORTH]
        if str(kind) == "Unknown":
            unnamed = [f"cluster {called(c)}: {int(sum(row))} cells, {100 * row[k] / (sum(row) or 1):.0f}% of them unnamed"
                       for row, c in sorted(zip(counts, clusters), key=lambda x: -x[0][k])
                       if row[k] > 0.5 * (sum(row) or 1)][:TABLE_ROWS]
        else:
            types.append({"type": kind, "cells": int(total), "found_in": held or "scattered over many clusters"})
            # Statistics, not biology: a type stands when a cluster is mostly it, or most of it is in one cluster
            # that holds it well above its share of all cells.
            if not any(inside >= _MOSTLY or (share >= _MOSTLY and inside >= _ENRICHED * total / everyone)
                       for share, inside, _c in top):
                astray.append(str(kind))
    return {**({"not_supported": astray} if astray else {}), "types": types, "clusters_outside_these_types": unnamed,
            "how_to_read": "A type in `not_supported` is spread over clusters of other cells. A "
                           "cluster outside these types with no name of its own is a candidate population, less so "
                           "when it comes mostly from one image."}


def _second_look(notebook_id, clustered, *, by, wait, on_step) -> dict | None:
    """After the assistant clustered cells that already have types from gates: the two set side by side, as a
    supporting step of the notebook (Cell composition, split by the clusters)."""
    from plexora.plugins.scimap.server import notebooks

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

    try:
        ran = analyze(notebook_id, "composition", {"source": label(typed["id"]), "split_by": label(clustered)},
                      after=clustered, confirm=True, by={**by, "role": "check"}, wait=wait, on_step=on_step)
        found = _set_against(notebook_id, clustered, ran["cell_id"]) if ran["status"] == "done" else None
    except RunError:
        return None    # the clustering stands without it
    return found and {"step": ran.get("step"), **found}


def not_supported(notebook_id, made) -> list | None:
    """The cell types the clusters do not support, from the composition step `made` that set them side by side."""
    from plexora.plugins.scimap.server import notebooks

    document = _document(notebook_id)

    def ran(cell):
        return (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001

    split = (ran(notebooks._find(document, made)).get("inputs") or {}).get("split")  # noqa: SLF001
    clustered = next((c["id"] for c in document["cells"] if c.get("tool") == "cluster" and ran(c).get("label") == split),
                     None)
    found = _set_against(notebook_id, clustered, made) if clustered else None
    return None if found is None else found.get("not_supported") or []


def _astray(notebook_id, cell_id) -> str | None:
    """Said with a result about cell types that clusters did not support, whichever later step reads them."""
    from plexora.plugins.scimap.server import notebooks

    document = _document(notebook_id)

    def ran(cell):
        return (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001

    source = (ran(notebooks._find(document, cell_id)).get("inputs") or {}).get("source")  # noqa: SLF001
    clusters = {ran(c).get("label"): c["id"] for c in document["cells"] if c.get("tool") == "cluster"}
    typed = {ran(c).get("label") for c in document["cells"] if c.get("tool") == "celltypes"}
    if source not in typed:
        return None
    for cell in reversed(document["cells"]):
        inputs = ran(cell).get("inputs") or {}
        if cell.get("tool") == "composition" and (cell.get("by") or {}).get("role") == "check" \
                and cell["id"] != cell_id and inputs.get("source") == source and inputs.get("split") in clusters \
                and _state(notebook_id, cell["id"]) == "done":
            astray = (_set_against(notebook_id, clusters[inputs["split"]], cell["id"]) or {}).get("not_supported")
            return astray and _unsupported(astray)
    return None


def _unsupported(astray) -> str:
    names = ", ".join(astray)
    return (f"The cells called {names} are spread over clusters of other cells: the marker probably failed. Nothing "
            f"can be concluded about {names} from them. Open the answer with that, not with a result about {names}.")


def _doubted(notebook_id, typed, *, by, wait, on_step) -> dict | None:
    """After the assistant named cells by gates it fitted, one of which looks wrong: clusters set against the types,
    folded away as supporting steps. None where nothing is in doubt or the panel is too small for clusters."""
    from plexora.plugins.scimap.server import autogates

    if (by or {}).get("kind") != "assistant":
        return None
    doubts = autogates.doubted(notebook_id, typed)
    if not doubts:
        return None
    try:
        ran = analyze(notebook_id, "cluster", after=typed, confirm=True, by={**by, "role": "check"}, wait=wait,
                      on_step=on_step)
    except RunError:
        ran = {}
    against = ran.get("against_cell_types")
    astray = (against or {}).get("not_supported")
    return {**({"say": _unsupported(astray)} if astray else {}), "gates": doubts, **({"clusters_saved_as": ran.get("saved_as"), "against_clusters": against} if against else
                                {"note": "Clusters could not settle it: say which marker is in doubt."})}


def _few(body) -> str | None:
    """That a result between cell types is a trend, when too few images or patients stand behind it."""
    unit = body.get("unit") if isinstance(body.get("unit"), dict) else {}
    n = unit.get("n") or unit.get("n_images")
    if not isinstance(body.get("pairs"), list) or not n or n >= FEW_SAMPLES:
        return None
    what = str(unit.get("unit") or "image").replace("_", " ")
    return (f"A trend: only {n} {what}{'' if n == 1 else 's'}, too few to test. Say which way it goes, how strongly "
            f"and in how many of the {n}; not that it is significant or shown.")


def _pair_rows(body, limit=TABLE_ROWS) -> dict | None:
    """The pairs of cell types a spatial step tested, strongest evidence first: its matrix as rows. With few samples
    the adjusted p is left out: it would be read as proof."""
    pairs = body.get("pairs")
    if body.get("table") or not isinstance(pairs, list) or not pairs or "log_ratio" not in (pairs[0] or {}):
        return None
    few = bool(_few(body))
    ranked = sorted((r for r in pairs if r.get("log_ratio") is not None),
                    key=lambda r: (r["p_adjusted"] if r.get("p_adjusted") is not None and not few else 2,
                                   -abs(r["log_ratio"])))
    rows = [[f"{r['from']} next to {r['to']}", round(2 ** r["log_ratio"], 2),
             f"{r.get('above')} of {r.get('n_images')} images", r.get("p_adjusted")] for r in ranked[:limit]]
    columns = ["pair", "times chance", "above chance in", "adjusted p"]
    return {"columns": columns[:3] if few else columns, "of": len(pairs), "rows": [r[:3] for r in rows] if few else rows}


#: Said with a comparison of shares: its ratio and the two medians are two measures, and may not divide into each other.
_RATIO = ("The ratio is the typical one over all pairs of samples, not one median divided by the other. Give the ratio or "
          "the two shares, never one as the other.")


def digest(notebook_id, cell_id, *, rows=TABLE_ROWS) -> dict:
    """A finished step in the page's own words: what it found, over how many samples, what it cannot say, its
    first rows, and the plots it can open."""
    from plexora.plugins.scimap.server import notebooks, views

    document = _document(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    body = notebooks.summary(notebook_id, cell_id)
    contract = body.get("contract") if isinstance(body.get("contract"), dict) else {}
    said = [n.get("text") for n in body.get("notes") or [] if isinstance(n, dict) and n.get("text")
            and n.get("kind") != "design"]  # `check` says it
    said += [_text(w) for w in body.get("warnings") or []]
    if "the share in" in str(_text(body.get("headline"))):
        said.insert(0, _RATIO)
    out = {
        "step": _number(document, cell_id), "cell_id": cell_id, "tool": cell["tool"], "name": step_name(cell),
        "result": _text(body.get("headline")), "over": (body.get("unit") or {}).get("text"),
        "strength": _few(body), "tested_between_samples": bool(contract.get("tested")) or None,
        "reading": _text((body.get("interpretation") or {})) or None,
        "check": _text(body.get("check")) or None,
        "notes": said[:6], "table": main_table(body, rows),
        "printed": body.get("printed"), "made": _made(cell),
        "other_tables": [t["name"] for t in body.get("tables") or [] if t.get("name")],
        "saved_as": (((notebooks._shown_run(cell) or {}).get("effective") or {}).get("label")),  # noqa: SLF001
    }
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
    out["plots"] = [{"view": v.id, "name": lexicon.fill(v.name, (document.get("working") or {}).get("data_mode")), **({"open": True} if v.id in shown else {}),
                     **({"colored_by": colored} if v.kind == "embedding" and family == "embedding"
                        and (colored := (cell.get("params") or {}).get("color") or display.get("color")) else {}),
                     **({"settings": drawn[v.id]} if drawn.get(v.id) else {})}
                    for v in offered if v.id not in ("overlay", "table")]
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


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
        if kind == "heatmap":
            z = listed(trace.get("z"))
            if any(trace is t for t in marks):
                marked.update({(_round(y[i] if i < len(y) else i), _round(x[j] if j < len(x) else j)): name
                               for i, line in enumerate(z) for j, v in enumerate(line) if v is not None and v == v})
                continue
            bar = ((trace.get("colorbar") or {}).get("title") or {})
            said = _round((bar.get("text") if isinstance(bar, dict) else bar) or name or "value")
            columns = columns or [_axis_said(layout, trace, "y") or "row", _axis_said(layout, trace, "x") or "column", said]
            rows += [[_round(y[i] if i < len(y) else i), _round(x[j] if j < len(x) else j), _round(v)]
                     for i, line in enumerate(z) for j, v in enumerate(line) if v is not None and v == v]
        elif kind in ("bar", "scatter", "scattergl", "box", "violin") and not maps:
            columns = columns or ["series", _axis_said(layout, trace, "x") or "x", _axis_said(layout, trace, "y") or "y"]
            if kind in ("box", "violin") and len(y) != len(x):
                x = x or [trace.get("x0") or trace.get("name")] * len(y)
                y = y or [trace.get("y0") or trace.get("name")] * len(x)
            rows += [[name, _round(a), _round(b)] for a, b in zip(x, y) if a is not None and b is not None]
    if marked and columns:
        valued = {(r[0], r[1]) for r in rows}
        rows = [[*r, marked.get((r[0], r[1]))] for r in rows] + [[*pair, None, said] for pair, said in marked.items() if pair not in valued]
        columns = [*columns, "marked"]
    return {"columns": columns, "rows": rows, "of": len(rows)} if rows else None


def plot_numbers(notebook_id, cell_id, view, opts=None, *, offset=0, rows=PLOT_ROWS) -> dict:
    """What a plot shows, as numbers and in the page's words. The plot is drawn (or read where it was drawn before)."""
    from plexora.plugins.scimap.server import notebooks

    entry = notebooks.view_for(notebook_id, cell_id, view, opts or {})
    if entry.get("error") or entry.get("unavailable"):
        return {"view": view, "not_drawn": entry.get("error") or entry["unavailable"]}
    found = drawn_table(entry)
    out = {"view": view, "title": entry.get("title"), "note": entry.get("note"),
           "says": [s.get("text") for s in entry.get("in_result") or [] if isinstance(s, dict)][:5]}
    if found:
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
    return run, work, run.get("effective") or {}, display


def outline(notebook_id) -> dict:
    """The whole notebook in a page of text: the data, each step in one line with what it found, and what could
    come next -- what the page's own sidebar shows."""
    from plexora.plugins.scimap.server import notebooks, tools

    shown = notebooks.view(notebook_id)
    nb, work = shown["notebook"], shown["working"]
    groupings, numbers, roles = [], [], shown.get("roles") or {}
    images = {str(i) for i in work.get("images") or []}
    for c in work.get("columns") or []:
        if c.get("kind") == "category":
            values = [str(v) for v in c.get("categories") or []]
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
    lines = []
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
                     + (f". {found}" if found else ""))
    ready = [i for i, v in shown["availability"].items()
             if v.get("enabled") and i in tools.TOOLS and not tools.TOOLS[i].get("viewer")]
    blocked = {i: v.get("reason") for i, v in shown["availability"].items()
               if i in tools.TOOLS and not tools.TOOLS[i].get("retired") and not v.get("enabled") and not v.get("hidden") and v.get("reason")}
    return {"title": nb["title"],
            "data": {"cells": work.get("n_cells"), "images": len(work.get("images") or []),
                     "image_column": work.get("image_column"),
                     **({"image_names": names[:IMAGES_NAMED] + (["…"] if len(names) > IMAGES_NAMED else [])}
                        if len(names := [str(i) for i in work.get("images") or []]) > 1 else {}),
                     **({"new_steps_on": on} if (on := _new_steps_on(notebook_id)) else {}),
                     "markers": markers[:60] + (["…"] if len(markers) > 60 else []), "n_markers": len(markers),
                     "groupings": groupings[:40],
                     **({"samples": held} if (held := _design(notebook_id)) else {}),
                     **({"design": wrong} if (wrong := _design_warnings(notebook_id)) else {}), "number_columns": numbers[:30], "prepared": bool(work.get("exists"))},
            "steps": lines, "ready": ready, "blocked": blocked,
            **({"other_notebooks": theirs} if (theirs := _theirs(notebook_id)) else {}),
            **({"study": kept} if (kept := _study(notebook_id)) else {}),
            **({"questions": asked} if (asked := _questions(notebook_id, shown)) else {}),
            **({"ideas": offered} if (offered := _ideas(notebook_id)) else {})}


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


def design(rows) -> list:
    """How many images, and how many patients, stand behind each group of a sample column: what a comparison
    between its groups can rest on. `rows`: `{image: {column: value}}`. With one patient a stage, a difference
    between stages cannot be told from one between patients, and only this says so."""
    from plexora.plugins.scimap.server import tools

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
            parts.append(f"{group} {len(images)} images" + (f" from {len(who)} {unit}" if unit else ""))
        out.append(f"{column}: {', '.join(parts)}")
    return out[:DESIGN_COLUMNS]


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


def _checked(tool, params):
    from plexora.plugins.scimap.server import functionstep, registry

    if tool in registry.OWN_CALL:
        _refuse(f"{registry.record(tool)['name']} runs with {registry.OWN_CALL[tool]}: name the markers there.",
                tool=tool)
    if tool in registry.BY_HAND:
        _refuse(f"{registry.record(tool)['name']} is set by hand: ask the person to do it on the page.", tool=tool)
    wrong = registry.check(tool, params)
    if tool == functionstep.TOOL and not wrong:
        refused = functionstep.refusal(str((params or {}).get("function") or ""))
        if refused:
            wrong = [refused]
    if wrong:
        _refuse(" ".join(w if w.endswith((".", "?")) else w + "." for w in wrong[:5]), tool=tool)


_RULES_TAKE = '`rules` is a list: [{"name": "T cells", "rule": "CD3+, CD20-"}], with "parent" for a kind of a type above it.'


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
        rows.append({**r, "rule": text(r["rule"])} if r.get("rule") else dict(r))
    return rows


def _filled(tool, params, by) -> dict:
    """The settings an assistant's step runs with, beyond the ones it named. Cell types: rules on the gates (the
    form's own way of storing them). Quality: the lenient strictness, which flags only what stands far outside, and
    the cells on the tissue's edge kept, which are real cells."""
    params = dict(params or {})
    if tool == "celltypes" and params.get("rules"):
        rows = [{"parent": "all", "kb": False, **r} for r in _rules(params["rules"])]
        params.update(rules=rows, engine="strict", route="custom", matches_ok=True)
    if tool == "quality" and (by or {}).get("kind") == "assistant":
        params = {"strict": "lenient", "edge": False, **params}
    return params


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
            **({"taken_over_from": ran["taken_over_from"]} if ran.get("taken_over_from") else {}), **{k: passed[k] for k in ("left_out", "of", "markers_left_out", "whole_images")
                                        if k in passed}}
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
    out = {"left_out": impact["excluded"], "of": impact["n"], "kept": impact["kept"]}
    if impact["markers"]["dropped"]:
        out["markers_left_out"] = impact["markers"]["dropped"]
    odd = ((impact.get("findings") or {}).get("images") or {}).get("flagged")
    if odd:
        out["whole_images"] = "Some images look unlike the rest as a whole. They are kept: say so in the answer."
    if made is None:
        return {**out, "note": "Every cell is kept."}
    if on_step:
        on_step(made, "started")
    ran = _run(notebook_id, made, confirm=True, wait=wait, by="assistant")
    if on_step:
        on_step(made, ran["status"])
    return {**out, "cell_id": made, "step": _number(_document(notebook_id), made), **ran,
            "note": "Steps added from now on use the cells that passed. The person can change which are left out."}


def _run(notebook_id, cell_id, *, confirm=False, on_clash=None, wait=WAIT_SECONDS, by="assistant") -> dict:
    """Run a step and wait: `{status, ...}`; what it asks a person to settle comes back as `needs`."""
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
        if reason in ("confirm", "clash", "shared"):
            return {"status": "needs_answer", "needs": reason, "question": str(exc),
                    "how": {"confirm": "Say these choices to the person, then call again with agreed: true.",
                            "clash": "Keep both (on_clash: keep_both), unless they asked to replace it (overwrite).",
                            "shared": "Ask first, then call again with agreed: true."}[reason]}
        raise
    job = runner.wait(queued["job_id"], wait) or {}
    if job.get("status") in ("queued", "running"):
        return {"status": "running", "job_id": queued["job_id"],
                "how": "It is still running. Read the step again later; do not start it twice."}
    if job.get("status") != "done":
        return {"status": job.get("status") or "unknown", "error": (job.get("error") or {}).get("message")}
    return {"status": "done"}


def _display_of(tool, wanted) -> tuple:
    """`(views, display)`: the plots asked for, without the settings the step holds for them (a UMAP's `color`)."""
    from plexora.plugins.scimap.server import tools

    own = {f["name"] for f in (tools.TOOLS.get(tool) or {}).get("fields") or [] if f.get("display")}
    if not own:
        return wanted, {}
    kept, display = [], {}
    for v in wanted or []:
        for key in ("settings", "opts"):
            if isinstance(v, dict) and isinstance(v.get(key), dict):
                display.update({k: x for k, x in v[key].items() if k in own})
                v = {**v, key: {k: x for k, x in v[key].items() if k not in own}}
        kept.append(v)
    return kept, display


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


def _panels(tool, wanted):
    """`views` as the step's plot panels: ids, or `{view, settings, arguments}`, checked against the tool's own views
    and, for `arguments`, against what the plot's function takes."""
    import json

    from plexora.plugins.scimap.server import views

    offered = {v.id: v for v in views.CATALOGUE.get(views.FAMILY.get(tool), ())}
    known = set(offered)
    panels = []
    for v in wanted or []:
        panel = {"view": v} if isinstance(v, str) else dict(v)
        if panel.get("view") not in known:
            _refuse(f"{tool} has no view {panel.get('view')!r}; it has {', '.join(sorted(known - {'overlay'})) or 'none'}.")
        more = panel.pop("arguments", None)
        settings = panel.pop("settings", None) or panel.pop("opts", None) or {}
        if isinstance(settings, str):
            try:
                settings = json.loads(settings)
            except ValueError:
                settings = {settings: None}
        takes = offered[panel["view"]].controls
        wrong = [k for k in settings if k not in takes]
        if wrong:
            _refuse(f"The plot {panel['view']} has no setting {wrong[0]!r}; it has {', '.join(takes) or 'none'}. What its "
                    "function takes besides goes in `arguments`.")
        panels.append({**panel, "opts": {**{k: [v] if k in _MANY and isinstance(v, str) else v
                                            for k, v in settings.items()},
                                         **({"extra": _extra(tool, offered[panel["view"]], more)} if more else {})}})
    return panels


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


def _between(notebook_id, tool, params, between) -> tuple:
    """`(params, between)`, held against the tool and the data before anything runs: a mistake found after the analysis
    made a finished step read as a failed call. On a test itself, `between` is its own settings."""
    from plexora.plugins.scimap.server import designcheck, notebooks, registry, tools

    if not between:
        return params, None
    document = _document(notebook_id)
    by, known = between.get("by"), {c["name"] for c in notebooks.work_of(document, document.get("data_current")).get("columns") or []}
    rows = designcheck._columns(tools._sample_rows(document))  # noqa: SLF001
    for column in (by, between.get("replicate")):
        if column and str(column) not in known and str(column) not in rows:
            _refuse(f"The data has no column {column!r}. Its sample columns: {', '.join(rows) or 'none yet'}.")
    if tool in _GROUPS_IN:
        if between.get("test") not in (None, _AUTO, tool):
            _refuse(f"{registry.record(tool)['name']} is the test itself, so `test` {between['test']!r} is not one of its "
                    "settings: leave it out, or name another analysis as `tool`.")
        fields = {f["name"] for f in tools.TOOLS[tool]["fields"]}
        own = {(_GROUPS_IN[tool] if k == "by" else k): v for k, v in between.items()
               if k != "test" and (k != "replicate" or k in fields)}
        _checked(tool, own)
        return {**own, **(params or {})}, None
    test, settings = _test_of(tool, between)
    _checked(test, settings)
    return params, between


def _test_of(tool, between) -> tuple:
    """`(test, settings)`: the statistical step `between` asks for on this tool's result, its groups in its own setting."""
    from plexora.plugins.scimap.server import registry

    said = (registry.record(tool).get("statistics") or {}).get("between_groups")
    if not said:
        _refuse(f"The result of {registry.record(tool)['name']} is not compared between samples: leave `between` out.")
    given = dict(between)
    test = str(given.pop("test", None) or _AUTO)
    if test != said["tool"] and test not in said.get("also", ()):
        _refuse(f"{test} does not read this result; use {', '.join([said['tool'], *said.get('also', ())])}."
                + (f" {test} is also an analysis of its own: tool {test!r}." if test in _GROUPS_IN else ""))
    if "by" in given:
        given[_GROUPS_IN.get(test, "by")] = given.pop("by")
    return test, given


def _comparison(notebook_id, cell_id, tool, between) -> tuple:
    """`(tool, params)` of the statistical step that reads this step's result: the pairing the registry states."""
    from plexora.plugins.scimap.server import notebooks, registry, tools

    test, given = _test_of(tool, between)
    said = registry.record(tool)["statistics"]["between_groups"]
    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    eff = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
    known = {"@label": eff.get("label"), "@source": (eff.get("inputs") or {}).get("source")}
    params = {k: known.get(v, v) if isinstance(v, str) else v for k, v in said["params"].items()}
    fields = {f["name"] for f in tools.TOOLS[test]["fields"]}
    params = {k: v for k, v in params.items() if k in fields}
    return test, {**params, **given}


def _never_ran(notebook_id, cell_id) -> bool:
    from plexora.plugins.scimap.server import notebooks

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    return not cell.get("run") and not cell.get("job_id")


def _state(notebook_id, cell_id) -> str | None:
    from plexora.plugins.scimap.server import notebooks

    return next((c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]
                 if c["id"] == cell_id), None)


def _already(notebook_id, op) -> str | None:
    """The step that is there and says what `op` (an add_cell) would: the same call on the same data, done and
    current. Running it again would only repeat it. The calls are compared as they run, with every default in
    them, so a setting left empty and the value it stands for are one. Where a step writes its file is its own."""
    from plexora.plugins.scimap.server import notebooks, tools

    def call(effective):
        return (effective.get("key"), {k: v for k, v in (effective.get("kwargs") or {}).items() if k not in ("label", "outputDir")})

    document = copy.deepcopy(_document(notebook_id))
    like = [c["id"] for c in document["cells"] if c["tool"] == op["tool"]]
    if not like:
        return None
    trial = copy.deepcopy(op)
    notebooks._apply(document, trial)  # noqa: SLF001 -- on the copy: the step as it would be made
    made = notebooks._find(document, trial["_created"])  # noqa: SLF001
    try:
        wanted = call(tools.effective(op["tool"], made["params"], notebooks.work_for(document, made), document,
                                      made["id"]))
    except Exception:  # noqa: BLE001 -- settings that make no call are refused where they run, with the reason
        return None
    states = {c["id"]: c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]}
    for cell in reversed([c for c in document["cells"] if c["id"] in like]):
        if states.get(cell["id"]) == "done" \
                and (cell.get("data_id") or notebooks.MAIN) == (made.get("data_id") or notebooks.MAIN) \
                and call((notebooks._shown_run(cell) or {}).get("effective") or {}) == wanted:  # noqa: SLF001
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
    held = {c["name"]: [str(v) for v in c.get("categories") or []] for c in shown["working"].get("columns") or []
            if c.get("kind") == "category" and roles.get(c["name"]) in LABELLED}
    return dict(sorted(held.items(), key=lambda kv: LABELLED.index(roles[kv[0]])))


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


def on_one_type(notebook_id, tool, params, between, only, hypotheses) -> tuple:
    """`(params, only, hypotheses)` of a marker compared between groups of samples. A hypothesis that names a cell type
    beside the marker ("PD-L1 on macrophages") is about those cells alone, so the comparison runs on them: over every
    cell, it would answer another question. The table's rows are then markers, and the hypothesis is about its marker."""
    params, rows = dict(params or {}), [h for h in hypotheses or () if isinstance(h, dict)]
    if tool != "expression" or not between:
        return params, only, hypotheses
    params = {k: v for k, v in params.items() if k not in ("target", "reference", "replicate", "by_type", "labels")}
    if not only:
        types = {v.casefold(): (column, v) for column, values in reversed(labelled(notebook_id).items()) for v in values}
        named = {types[str(r).casefold()] for h in rows for r in h.get("row") or () if str(r).casefold() in types
                 and len(h.get("row") or ()) > 1}
        if len(named) > 1:
            _refuse("These hypotheses are about different cell types. Compare one cell type at a time: one call for each, "
                    'with `only`, such as {"' + next(iter(named))[0] + '": ["' + next(iter(named))[1] + '"]}.')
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
        if not known and columns[column].get("kind") != "category":
            _refuse(f'{column} holds numbers: give a range, {{"{column}": {{"min": 1, "max": 5}}}}.')
        values = [str(v) for v in (rule if isinstance(rule, (list, tuple)) else [rule])]
        same = {v.casefold(): v for v in known}
        wrong = [v for v in values if v.casefold() not in same]
        if wrong:
            _refuse(f"{column} has no {wrong[0]!r}; it has {', '.join(known[:TYPES_NAMED])}.")
        where[column] = [same[v.casefold()] for v in values]
    return where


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


def _cut(notebook_id, only, *, after, by, wait, on_step, step=None) -> dict:
    """The cells `only` keeps, as a Subset step: the one that is there, else a new one. The data new steps start on
    stays what it was: the next question is about all cells again. `step`: the step that will use them, which stands
    after it; cells chosen for it before by the same columns are chosen again, not within those."""
    from plexora.plugins.scimap.server import notebooks, subsetstep

    document = _document(notebook_id)
    current = document.get("data_current") or notebooks.MAIN
    base = notebooks.data_id_of(document, step) if step else current
    if step:
        base = _chosen_from(document, base, only)
        order = [c["id"] for c in document["cells"]]
        after = order[max(0, order.index(step) - 1)]
    work = notebooks.work_of(document, base)
    where = _where(notebook_id, work, only)
    states = {c["id"]: c.get("state") for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"]}
    held = next((c["id"] for c in document["cells"] if c["tool"] == "subset" and states.get(c["id"]) == "done"
                 and (c.get("params") or {}).get("where") == where and (c.get("data_id") or notebooks.MAIN) == base), None)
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
            clean=True) -> dict:
    """Make one analysis: the step, its run, its plots and, with `between`, the comparison across samples.

    `cell_id` changes and reruns a step that is there (the old result stays as a version) instead of adding one.
    Without it, a step that already says the same is used as it is (`reused`), as is a finished one asked only for
    more plots.
    `between`: `{by, replicate, ...}`, the settings of the comparison; `test` picks association or survival.
    `only`: `{column: [values]}`, the cells to run it on (`_cut`): one cell type, one cluster.
    `on_step(cell_id, stage)` hears a step start and how it ended, as it happens.
    `clean=False`: the person said to leave the quality check out (`clean_first`)."""
    from plexora.plugins.scimap.server import notebooks, subsetstep

    first = cut = None
    if cell_id:
        cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
        if tool and tool != cell["tool"]:
            _refuse(f"That step is {step_name(cell)}, not {tool}. Leave cell_id out to add a new step.")
        tool = cell["tool"]
        views, display = _display_of(tool, views)
        if tool == "subset" and (params or only):
            params, only = _subset_asked(notebook_id, params, only, cell_id)[0], None
        else:
            _checked(tool, params)
        params, between = _between(notebook_id, tool, params, between)
        was = copy.deepcopy(cell)
        params = _filled(tool, params, None) if params else params
        ops = [{"op": "set_params", "id": cell_id, "params": params, "agent": True}] if params else []
        if only:
            _panels(tool, views)
            current = _document(notebook_id).get("data_current") or notebooks.MAIN
            cut = _cut(notebook_id, only, after=after, by=by, wait=wait, on_step=on_step, step=cell_id)
            notebooks.apply_ops(notebook_id, [{"op": "set_data", "id": cell_id, "data_id": cut["data_id"]}])
            _start_on(notebook_id, current)
    else:
        if not tool:
            _refuse("Name the tool to use.")
        views, display = _display_of(tool, views)
        if display:
            _display_held(notebook_id, None, display)
            params = {**display, **(params or {})}
        if tool == "subset":
            (params, data_id), only = _subset_asked(notebook_id, params, only), None
        else:
            _checked(tool, params)
        params, between = _between(notebook_id, tool, params, between)
        _filled(tool, params, by)    # read before anything runs: what cannot be read adds no step
        _panels(tool, views)
        _compares_samples(notebook_id, tool, params)
        if only:
            cut = _cut(notebook_id, only, after=after, by=by, wait=wait, on_step=on_step)
            after, data_id = cut["cell_id"], cut["data_id"]
        first = clean_first(notebook_id, by=by, after=after, wait=wait, on_step=on_step) \
            if clean and not data_id and tool in NAMES_CELLS else None
        after = first["after"] if first else after
        ops = [{"op": "add_cell", "tool": tool, "params": _filled(tool, params, by), "offer": True,
                **({"after": after} if after else {}), **({"data_id": data_id} if data_id else {}),
                **({"by": by} if by else {})}]
    panels = _panels(tool, views)
    taken = None
    there = (cell_id if (panels or display) and not params and not cut and _state(notebook_id, cell_id) == "done" else None) if cell_id \
        else _already(notebook_id, ops[0])
    if there:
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
        notebooks.apply_ops(notebook_id, ops)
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
            if not cell_id and who == "assistant" and _never_ran(notebook_id, made):
                notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": made}])
                _uncut(notebook_id, cut, on_step)
            elif cell_id:
                # A change refused before it ran leaves the step, its settings and its result as they were.
                _as_it_was(notebook_id, was)
                _uncut(notebook_id, cut, on_step)
            if on_step:
                on_step(made, "failed")
            raise
        if on_step:
            on_step(made, ran["status"])
    out = {"cell_id": made, **ran, **({"quality_first": first["said"]} if first else {}),
           **({"only": cut["words"]} if cut else {})}
    if ran["status"] != "done":
        return out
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
    out.update(digest(notebook_id, made))
    if panels:
        numbers = _also("The plots' numbers could not be read", lambda: _drawn_now(notebook_id, made, panels))
        if numbers:
            out["plot_numbers"] = numbers
    if tool == "cluster":
        against = _also("The clusters were not set against the cell types", lambda: _second_look(
            notebook_id, made, by=by, wait=wait, on_step=on_step))
        if against:
            out["against_cell_types"] = against
    if (by or {}).get("kind") == "assistant" and tool not in (*NAMES_CELLS, "quality"):
        astray = _astray(notebook_id, made)
        if astray:
            out = {"not_supported": astray, **out}
    if tool == "celltypes":
        doubted = _also("The cell types were not checked against clusters", lambda: _doubted(
            notebook_id, made, by=by, wait=wait, on_step=on_step))
        if doubted:
            out["in_doubt"] = doubted
    if between:
        settings = {}

        def compare():
            test, given = _comparison(notebook_id, made, tool, between)
            settings.update(given)
            _checked(test, given)
            return _compared(notebook_id, test, given, after=made, by=by, wait=wait, on_step=on_step)

        out["comparison"] = _also("The groups were not compared", compare)
        caution = _caution(notebook_id, settings) if out["comparison"].get("status") != "failed" else None
        if caution:
            out = {"say_first": caution, **out}
    return out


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


def telling(notebook_id, work, tool=None):
    """`work()`, where a refusal also names the steps it left in the notebook: a call that adds steps and then fails
    is never reported as one that did nothing. A setting `tool` misses is named as the page's form names it: `detail`
    brings the names a call uses."""
    before = {c["id"] for c in _document(notebook_id)["cells"]}
    try:
        return work()
    except RunError as exc:
        from plexora.plugins.scimap.server import notebooks, tools

        stay = [c for c in notebooks.view(notebook_id, guide=False)["notebook"]["cells"] if c["id"] not in before]
        takes = [f["name"] for f in (tools.TOOLS.get(tool) or {}).get("fields") or [] if tools._taken(f)]  # noqa: SLF001
        if takes and exc.code == "invalid_input" and isinstance(exc.detail, dict):
            exc.detail = {**exc.detail, "settings": takes}
        if tool == "celltypes" and "no gate" in exc.message:
            exc.message += " scimap_gate sets them."
        if stay:
            exc.message = (exc.message.rstrip() + " Added before that, and still in the notebook: "
                           + ", ".join(f"step {_number(_document(notebook_id), c['id'])} {step_name(c)} [{c['id']}], {c['state']}"
                                       for c in stay) + ". Do not make them again.")
            exc.args = (exc.message,)
        raise


#: What belongs beside `params`, and is often written inside it.
_BESIDE = ("only", "between", "views", "after", "cell_id")


def placed_right(tool, given) -> dict:
    """The call as it was meant: what stands inside `params` and belongs beside it, moved there."""
    from plexora.plugins.scimap.server import tools

    params = dict(given.get("params") or {})
    fields = {f["name"] for f in (tools.TOOLS.get(tool) or {}).get("fields") or []}
    moved = {k: params.pop(k) for k in _BESIDE if k in params and k not in fields and given.get(k) is None}
    return {**given, "params": params, **moved} if moved else given


def _compares_samples(notebook_id, tool, params) -> None:
    """Marker expression's own two-value test is for places in the tissue. Asked of a sample column it was left out
    without a word, and the step answered nothing."""
    from plexora.plugins.scimap.server import notebooks, tools

    given = params or {}
    if tool != "expression" or not (given.get("target") or given.get("reference")):
        return
    document = _document(notebook_id)
    work = notebooks.work_of(document, document.get("data_current"))
    if given.get("source") not in tools.columns_for("areas", tools.column_roles(document, work), work):
        _refuse("Two groups of samples are compared with `between`, not with target and reference: "
                f'"between": {{"by": "{given.get("source") or "a sample column"}"}}. For one cell type, add `only`.')


def _caution(notebook_id, settings) -> str | None:
    """What this data cannot tell about the groups just compared, where the design settles that already: said with the
    result, because that is where it is needed."""
    from plexora.plugins.scimap.server import designcheck

    column = (settings or {}).get("by") or (settings or {}).get("outcome")
    try:
        found = [w for w in designcheck.of(notebook_id) if w["level"] == "high" and w["id"] == "lined_up"
                 and column in w["columns"]]
    except Exception:  # noqa: BLE001 -- the result stands without it
        return None
    if not found:
        return None
    other = next((c for c in found[0]["columns"] if c != column), "the other column").replace("_", " ")
    return (f"{found[0]['text']} Open the answer with that: this data cannot answer whether {column} caused a difference. "
            f"Say what was measured as a difference between the {column} groups that may be the {other}, never that "
            f"{column} raises or lowers anything. Correcting for the {other} would remove the {column} difference with "
            "it, so do not suggest that; samples of both groups in one "
            f"{other} would settle it.")


def _compared(notebook_id, test, settings, *, after, by, wait, on_step) -> dict:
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

    try:
        return analyze(notebook_id, test, settings, after=after, data_id=data_id, confirm=True, by=by, wait=wait,
                       on_step=heard)
    except RunError as exc:
        if (exc.detail or {}).get("reason") != "too_few_samples" or not made:
            if on_step and made:
                on_step(made[-1], "failed")
            raise
        why, can = exc.message, bool(exc.action)
    if not can:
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
    return {**out, **digest(notebook_id, made[-1])} if ran["status"] == "done" else out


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
CHANGES = ("show", "views", "colors", "version", "open", "close", "remove", "restore", "move", "keep", "stop", "title", "data")


def change(notebook_id, cell_id, action, *, views=None, position=None, colors=None, column=None, version=None,
           title=None, data=None, on_show=None, by=None) -> dict:
    """The edits a person makes on a step's head: go to it (`show`), choose its plots and how they look (`views`), set
    its groups' colors (`colors`), put back an earlier version (`version`), fold and unfold it, remove, restore, move,
    keep and stop it; the notebook's `title`; and the `data` new steps start on. `on_show(cell_id, asked)` brings the page to a step."""
    from plexora.plugins.scimap.server import notebooks

    if action not in CHANGES:
        _refuse(f"unknown change {action!r}; one of {', '.join(CHANGES)}")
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
    if not cell_id:
        _refuse("Name the step by its cell_id.")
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
        notebooks.apply_ops(notebook_id, [{"op": "remove_cell", "id": cell_id}])
        return {"cell_id": cell_id, "done": action, "undo": "restore"}
    op = {"move": {"op": "move_cell", "id": cell_id, "to": max(0, int(position or 1) - 1)},
          "keep": {"op": "keep", "id": cell_id},
          "open": {"op": "set_collapsed", "id": cell_id, "collapsed": False},
          "close": {"op": "set_collapsed", "id": cell_id, "collapsed": True}}[action]
    notebooks.apply_ops(notebook_id, [op])
    return {**out, "step": _number(_document(notebook_id), cell_id)}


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
    return {"column": held, "colors": chosen, "meaning": "On every plot, map and download of this notebook.",
            **({"run_again": drawn, "why": "A custom plot keeps the colors it was drawn with until it runs again."}
               if drawn else {})}


def _put_back(notebook_id, cell, version) -> dict:
    from plexora.plugins.scimap.server import notebooks

    runs = [r for r in notebooks._versions(notebook_id, cell["id"]) if r.get("status") == "done"]  # noqa: SLF001
    now = (cell.get("run") or {}).get("run_id")
    if version is None:
        return {"versions": [{"version": r["version"], **({"current": True} if r["run_id"] == now else {}),
                              "settings": r.get("params") or {}} for r in runs],
                "how": "Call again with the version to put back."}
    notebooks.make_current(notebook_id, cell["id"], int(version))
    return digest(notebook_id, cell["id"])


def settings_of(notebook_id, cell_id, view, given=None) -> dict:
    """The settings to draw a plot with: those given, else the ones the step shows it with."""
    from plexora.plugins.scimap.server import notebooks

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    (wanted,), display = _display_of(cell["tool"], [{"view": view, "settings": given or {}}])
    # A UMAP's color is the step's, a marker's too: the plot is drawn in it.
    color = display.get("color") or ((cell.get("params") or {}).get("color") if cell["tool"] == "umap" else None)
    held = _panels(cell["tool"], [wanted])[0]["opts"] if given else \
        next((p.get("opts") or {} for p in cell.get("views") or [] if p.get("view") == view), {})
    return {**held, **({"color": color} if color else {})}


def picture(notebook_id, cell_id, view, opts=None) -> dict:
    """A step's plot as the page draws it, for the model to look at."""
    from plexora.plugins.scimap.server import notebooks

    cell = notebooks._find(_document(notebook_id), cell_id)  # noqa: SLF001
    entry = notebooks.view_for(notebook_id, cell_id, view, opts or {})
    if entry.get("error") or entry.get("unavailable"):
        _refuse(entry.get("error") or entry["unavailable"])
    data, name = notebooks.figure_file(notebook_id, cell_id, view, "png", view=view, opts=opts or {})
    return {"cell_id": cell_id, "step": step_name(cell), "view": view, "title": entry.get("title"),
            "note": entry.get("note"), "_images": [data]}
