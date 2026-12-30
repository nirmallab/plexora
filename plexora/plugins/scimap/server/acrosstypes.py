"""One comparison of the markers or genes between two groups of samples inside every cell type at once.

    column(notebook_id, asked)               the cell type column to read, or None
    step(notebook_id, between, column)       `(tool, params)`: SCIMAP Pro's `sc.differentialExpression` with `cellType`,
                                             each patient counted once and every type and marker corrected together
    read(body, eff)                          its line and its columns' names

"Which cell type changes most in disease" was made one cell type at a time: a subset, a step and a comparison for each
of thirteen types (2026-12-30), each corrected as if it were the only one.
"""

from __future__ import annotations

import re

FUNCTION = "sc.differentialExpression"
#: Names that say a group is the one the others are read against.
_BASE = re.compile(r"\b(baseline|pre|before|ctrl|controls?|untreated|vehicle|naive|healthy|normal|screening|placebo|"
                   r"wild.?type|wt|none|no|non.*)\b", re.I)


def column(notebook_id, asked=None) -> str | None:
    from plexora.plugins.scimap.server import agentsteps

    held = agentsteps.labelled(notebook_id)
    return str(asked) if asked in held else next(iter(held), None)


def levels(document, by) -> list:
    from plexora.plugins.scimap.server import tools

    return sorted({str(v) for r in tools._sample_rows(document).values()  # noqa: SLF001
                   if (v := (r or {}).get(by)) not in (None, "", "nan")})


def step(notebook_id, between, cell_type) -> tuple | None:
    """None when the groups are not two: which of three differs is what Compare groups answers."""
    from plexora.plugins.scimap.server import agentsteps, functionstep, notebooks, tools

    document = agentsteps._document(notebook_id)  # noqa: SLF001
    work = notebooks.work_of(document, document.get("data_current"))
    by = between.get("by")
    groups = [str(g) for g in between.get("groups") or levels(document, by)]
    if len(groups) != 2:
        return None
    reference = str(between.get("reference") or next((g for g in groups if _BASE.search(g.replace("_", " "))), groups[0]))
    if reference not in groups:
        return None
    return functionstep.TOOL, {"function": FUNCTION, "arguments": {
        "groupBy": by, "reference": reference, "target": next(g for g in groups if g != reference), "cellType": cell_type,
        "replicateBy": between.get("replicate") or tools.replicate_for(document, work, tools.column_roles(document, work))}}


def read(body, eff) -> None:
    from plexora.plugins.scimap.server import headlines

    said, table = eff.get("kwargs") or {}, body["table"]
    kinds = said.get("cellType")
    at = {c["key"]: i for i, c in enumerate(table["columns"])}
    target, reference = said.get("target"), said.get("reference")
    if not kinds or kinds not in at or not isinstance(target, str) or not isinstance(reference, str) \
            or not {"logFC", "pval", "pval_adj", "nReference", "nTarget"} <= set(at) or not table["rows"]:
        return
    # Counts are compared as log2 counts per million; intensities as the mean of their logged values.
    fold = said.get("aggregate") != "mean"
    body["within"] = {"column": kinds, "target": target, "reference": reference, "scale": "log2" if fold else "difference"}
    for key, label in {"logFC": f"{'log2 difference' if fold else 'Difference (logged)'}, {target} against {reference}", "meanReference": f"Mean {reference}",
                       "meanTarget": f"Mean {target}", "pval": "p", "pval_adj": "Adjusted p", kinds: "Cell type",
                       "gene": "Gene" if fold else "Marker",
                       "nReference": f"n {reference}", "nTarget": f"n {target}"}.items():
        if key in at:
            table["columns"][at[key]]["label"] = label
    rows, total = table["rows"], table.get("total") or len(table["rows"])
    # Sorted by p: what passes is at the top, and a full page of it is said as at least that many.
    passed = [r for r in rows if r[at["pval_adj"]] is not None and r[at["pval_adj"]] < headlines.ALPHA]
    first = rows[0]

    def one(r):
        return f"{r[0]} in {r[at[kinds]]} ({r[at['logFC']]:+.2g} {'log2' if fold else 'logged'})"

    if not passed:
        body["headline"] = {"strong": "Nothing passes in any cell type", "rest": (
            f": of {total:,} tests ({target} against {reference}), none has an adjusted p below {headlines.ALPHA:g}. That does not "
            f"show they are alike. The clearest: {one(first)}, p {first[at['pval']]:.2g}.")}
        return
    tally: dict = {}
    for r in passed:
        tally[r[at[kinds]]] = tally.get(r[at[kinds]], 0) + 1
    order = sorted(tally, key=tally.get, reverse=True)
    more = "at least " if len(passed) == len(rows) < total else ""
    body["headline"] = {"strong": f"{order[0]} changes in the most: {more}{tally[order[0]]} of its markers or genes pass"
                                  if len(order) > 1 else f"Only {order[0]} changes: {more}{len(passed)} pass",
                        "rest": (f" ({target} against {reference}, adjusted p below {headlines.ALPHA:g})"
                                 + ("; then " + ", ".join(f"{k} ({tally[k]})" for k in order[1:4]) if len(order) > 1 else "")
                                 + f". The clearest: {one(passed[0])}.")}
