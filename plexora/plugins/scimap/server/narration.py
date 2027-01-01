"""What the assistant is doing, said between its steps: one line, what the last step found and what comes next.

Written here from the steps themselves (their settings, their results), never by the model: it costs no tokens and
cannot say what did not happen. The last step's finding is not said: the answer that follows says it.
"""

from __future__ import annotations

import logging

_log = logging.getLogger(__name__)

#: Longest finding of a step with no words of its own here.
_LONG = 140


#: What a step does, in the words after "Next, I'll".
_DOING = {"composition": "count each cell type", "expression": "measure the markers",
          "distance": "measure how far apart the cell types sit", "neighborhoods": "look for mixtures of cells that recur",
          "markers": "find the markers of each group", "umap": "draw the cells as a map",
          "outline": "outline each structure", "regions": "keep them as ROIs",
          "association": "test it against the outcome", "survival": "test it against survival"}


def _and(names) -> str:
    names = [str(n) for n in names]
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)


def _lower(name) -> str:
    """A step's or a type's name inside a sentence: "Cell types" -> "cell types", "CD8 T cells" as it is."""
    word = str(name or "").split(" ", 1)[0]
    return str(name) if any(c.isupper() or c.isdigit() for c in word[1:]) or len(word) < 2 else name[0].lower() + name[1:]


def _first(text) -> str:
    return text[:1].upper() + text[1:]


def between(notebook_id, cell_id, previous=None) -> str:
    """The line in front of step `cell_id`, which is about to run; `previous`: the turn's step before it."""
    from plexora.plugins.scimap.server import notebooks, store

    document = store.load(notebook_id)
    cell = notebooks._find(document, cell_id)  # noqa: SLF001
    ahead = _next(cell, first=previous is None, document=document)
    if not ahead:
        return ""
    found = ""
    if previous:
        try:
            found = _found(notebook_id, document, notebooks._find(document, previous), cell)  # noqa: SLF001
        except Exception:  # noqa: BLE001 -- what comes next is said without it
            _log.debug("no finding for %s", previous, exc_info=True)
    return " ".join(x for x in (found, ahead) if x)


def _set_apart(where) -> str:
    """The cells a Subset step keeps, in words: "phenotype is Macrophage", "Area at least 50"."""
    from plexora.plugins.scimap.server import subsetstep

    said = [f"{column} is {_and(rule[:4])}" if isinstance(rule, (list, tuple)) and rule else "; ".join(subsetstep.describe({column: rule}))
            for column, rule in (where or {}).items() if column not in ("all", "any", "not")]
    return _and([w for w in said if w][:3])


def _left_out(document, cell) -> str:
    """What the quality review this Subset step came from leaves out and what goes on, as it counted them."""
    from plexora.plugins.scimap.server import notebooks, qcreview

    source = ((cell.get("params") or {}).get("review") or {}).get("cell")
    try:
        applied = (notebooks._find(document, source).get("review") or {}).get("applied") or {}  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- the check is gone: said without its counts
        applied = {}
    return qcreview.said(applied)


def _next(cell, *, first, document=None) -> str:
    from plexora.plugins.scimap.server import agentsteps

    tool, params = cell.get("tool"), cell.get("params") or {}
    check = (cell.get("by") or {}).get("role") == "check"
    lead = "First, I'll" if first else "Next, I'll"
    taken = (cell.get("taken") or {}).get("notebook")
    if taken:
        what = "The quality check" if tool == "quality" else _first(_lower(agentsteps.step_name(cell)))
        return f"{what} was already done in {taken}, so I'll use that."
    if tool == "quality":
        return f"{lead} check the quality of the cells."
    if tool == "subset" and not params.get("review"):
        kept = _set_apart(params.get("where"))
        return f"I'll set apart the cells where {kept}." if kept else ""
    if tool == "subset":
        counted = _left_out(document, cell) if document else ""
        return f"{counted}." if counted else "The cells that did not pass are left out of the next steps."
    if tool == "gate":
        return f"{lead} set the gates that tell the cell types apart."
    if tool == "celltypes":
        names = [_lower(r.get("name")) for r in params.get("rules") or [] if isinstance(r, dict) and r.get("name")]
        return f"{lead} name the cells by those gates: {_and(names)}." if names and len(names) < 5 \
            else f"{lead} name the cells by those gates."
    if tool == "composition" and check:
        return ""
    if tool == "cluster":
        return "I'll cluster the cells to check the types against the clusters." if check \
            else f"{lead} group the cells by all their markers."
    if tool == "interaction":
        return f"{lead} measure which cells sit next to each other more often than by chance." if not check \
            else "I'll repeat that with other settings, to see whether it holds."
    if tool in _DOING:
        return f"I'll {_DOING[tool]} as a check." if check else f"{lead} {_DOING[tool]}."
    if tool == "compare":
        by = str(params.get("by") or "").replace("_", " ")
        return f"{lead} compare the {by} groups, each patient or image counted once." if by \
            else f"{lead} compare the groups."
    if tool == "custom_plot":
        return f"{lead} draw this plot: {agentsteps.step_name(cell)}."
    if tool == "python":
        title = str(params.get("title") or "").strip()
        if title and (cell.get("by") or {}).get("measure"):  # a number of each sample the next step reads, not a script of the person's
            return f"{lead} measure this in each sample: {title.rstrip('.')}."
        return f"{lead} run a script: {title.rstrip('.')}." if title else f"{lead} run a script."
    name = _lower(agentsteps.step_name(cell))
    return f"I'll run {name} as a check." if check else f"{lead} run {name}."


def _found(notebook_id, document, cell, ahead) -> str:
    from plexora.plugins.scimap.server import agentsteps, autogates, notebooks

    if (cell.get("run") or {}).get("status") not in (None, "done"):
        return "That step did not run."
    tool, cell_id = cell.get("tool"), cell["id"]
    if tool == "gate":
        said = autogates._said(notebook_id, cell_id, _markers(notebook_id, cell_id))  # noqa: SLF001
        shares = [(g["marker"], float(str(g["positive"]).split("%")[0])) for g in said["gates"] if g.get("positive")]
        parts = [f"{f'{share:.0f}%' if share >= 1 else 'under 1%'}{' of cells are positive' if not k else ''} for {marker}"
                 for k, (marker, share) in enumerate(shares)]
        why = (cell.get("not_on_images") or {}).get("why")
        return (f"{_first(_and(parts[:3]))}." if parts else "") + (f" These gates come from the values, not the staining: {why}."
                                                             if why else "")
    if tool == "subset":
        return ""
    body = notebooks.summary(notebook_id, cell_id)
    if tool == "quality":
        flagged, of = body.get("flagged"), body.get("n_cells") or body.get("total")
        if isinstance(flagged, int) and of:
            # Counts only: what is left out of the next steps is said by the Subset step that follows (`_left_out`).
            stay = "" if (ahead or {}).get("tool") == "subset" else " Every cell stays."
            return (f"{flagged:,} of {of:,} cells are flagged." if flagged else "No cell is flagged.") + stay
    if tool == "celltypes":
        rows = (agentsteps.main_table(body) or {}).get("rows") or []
        named = [f"{r[2]:.0f}% are {_lower(r[0])}" if r[2] >= 1 else f"under 1% are {_lower(r[0])}"
                 for r in rows if r[0] != "Unknown"]
        rest = next((r[2] for r in rows if r[0] == "Unknown"), None)
        if named:
            return _first(_and(named[:4])) + (f"; {rest:.0f}% stay unnamed." if rest else ".")
    text = agentsteps._text(body.get("headline")).split(". ")[0].rstrip(".")  # noqa: SLF001
    return f"{text}." if text and len(text) <= _LONG else ""


def _markers(notebook_id, cell_id) -> list:
    from plexora.plugins.scimap.server import autogates, notebooks, store

    given = (notebooks._find(store.load(notebook_id), cell_id).get("params") or {})  # noqa: SLF001
    first = [given.get("marker"), given.get("markerB")]
    every = [str(r.get("marker")) for r in autogates._table(notebook_id, cell_id, "gateSummary")]  # noqa: SLF001
    return [m for m in dict.fromkeys([*first, *every]) if m and m in every][:3]
