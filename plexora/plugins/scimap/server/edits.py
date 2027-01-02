"""A step's edited version: "v1-edit" (owner 2026-12-16).

Merging groups in Related clusters, Related neighborhoods or Related cell types is naming: the merged groups share one name in the
Name groups step on that column, which writes a new column (`tl.rename`, scimapRelated.js). Once that step has
run with at least one merge, the Clustering or Neighborhoods step it named shows that column in place of its own:
every table, map and plot of the step reads the merged groups, and its version chip says "v1-edit". The Related
view keeps reading the step's own column, since it is where the merges are made and undone.

Nothing is recomputed in the step: its run, its column and every step reading that column stay as they are. The
History panel switches the step back to its own column (`show_edit` op, the cell's `edit_off`), and undoing
every merge does too.
"""

from __future__ import annotations

#: The steps whose groups Related merges.
EDITABLE = ("cluster", "neighborhoods", "celltypes")
#: The Name groups step as Related names it (scimapRelated.js WORDS.step).
STEP_WORDS = {"cluster": "Name the clusters", "neighborhoods": "Name the neighborhoods",
              "celltypes": "Name the cell types"}
#: The views that read the step's own column even in its edited version: where merges are made.
OWN_VIEWS = frozenset({"related"})


def _done(cell):
    from plexora.plugins.scimap.server import notebooks

    return notebooks._shown_run(cell)  # noqa: SLF001


def merges(run) -> list:
    """`[{name, members}]`: the names a Name groups run gave to two or more groups (its `rename`), or to a
    "<type> (likely)" that took its type's."""
    rename = ((run or {}).get("effective") or {}).get("kwargs", {}).get("rename") or {}
    return [{"name": str(name), "members": [str(m) for m in olds]}
            for name, olds in rename.items() if isinstance(olds, (list, tuple))
            and (len(olds) >= 2 or [str(m) for m in olds] == [f"{name} (likely)"])]


def namer(document, cell, run=None):
    """`(name step, its run)`: the Name groups step that ran on this step's column (same data), or (None, None)."""
    run = run or _done(cell)
    column = ((run or {}).get("effective") or {}).get("label")
    if not column:
        return None, None
    data = cell.get("data_id") or "main"
    for other in document.get("cells") or ():
        if other.get("tool") != "name_groups" or (other.get("data_id") or "main") != data:
            continue
        done = _done(other)
        eff = (done or {}).get("effective") or {}
        if done and (eff.get("inputs") or {}).get("source") == column:
            return other, done
    return None, None


def edit_of(document, cell, work=None) -> dict | None:
    """The step's edit: `{column, from, by, by_name, run_id, merged, off}`, or None (not a Clustering, Cell
    types or Neighborhoods step, no Name groups run on its column, no merge in it, or that run no longer stands on this
    step's groups). `off`: the person chose the step's own version in History."""
    if not cell or cell.get("tool") not in EDITABLE:
        return None
    run = _done(cell)
    if not run:
        return None
    step, done = namer(document, cell, run)
    merged = merges(done)
    if not merged:
        return None
    from plexora.plugins.scimap.server import lineage

    if lineage.stale(step):
        return None  # the groups it merged were rewritten since (a rerun): its column no longer stands on them
    column = (done.get("effective") or {}).get("label")
    if not column or column == (run.get("effective") or {}).get("label"):
        return None
    if work is not None:
        known = {c.get("name") for c in work.get("columns") or () if isinstance(c, dict)}
        if known and column not in known:
            return None
    return {"column": column, "from": (run.get("effective") or {}).get("label"), "by": step["id"],
            "by_name": step.get("title") or STEP_WORDS[cell["tool"]], "run_id": done["run_id"],
            "merged": merged, "off": bool(cell.get("edit_off"))}


def shown(edit) -> bool:
    """Whether the step shows its edited version."""
    return bool(edit) and not edit.get("off")


def effective(eff, edit, view=None, work=None) -> dict:
    """The run's effective settings as the step shows them: its column swapped for the merged one, unless the
    view reads the step's own column (Related). Neighborhoods' enrichment views stay only where the merged column
    has its own tables (`<column>_enrichment`, made when Name groups runs): with `work`, a run from before that
    leaves them out, so the step opens on the share views instead of failing."""
    if not shown(edit) or view in OWN_VIEWS:
        return eff
    out = dict(eff or {})
    out["label"] = edit["column"]
    out["edited"] = {"from": edit["from"], "by": edit["by"], "run_id": edit["run_id"]}
    if work is not None and out.get("after"):
        have = f"{edit['column']}_enrichment" in set(map(str, work.get("uns") or ()))
        out["after"] = [step for step in out["after"] if step.get("key") != "sp.domainEnrichment" or have]
    return out


def key(edit) -> str:
    """What the edited version adds to a cache key: empty for the step's own version."""
    return f":edit:{edit['run_id']}" if shown(edit) else ""


def chip(edit, version) -> str | None:
    """"v1-edit" while the edited version shows."""
    return f"v{version}-edit" if shown(edit) and version else None


def public(edit, version) -> dict | None:
    """What the page reads of a step's edit (the cell's `edit`)."""
    if not edit:
        return None
    k = len(edit["merged"])
    return {"column": edit["column"], "from": edit["from"], "by": edit["by"], "by_name": edit["by_name"],
            "shown": shown(edit), "chip": chip(edit, version),
            "said": (f"v{version}-edit: v{version} with {k} merge{'' if k == 1 else 's'} from {edit['by_name']} "
                     f"({edit['column']}). Nothing was recomputed; v{version} is the groups as found.")
            if version else None}
