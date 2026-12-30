"""A result set against a number of each patient (CRP, age, a score), where the notebook's own comparisons need groups.

    follows(notebook_id, column)                 whether `column` holds a number, one for each sample
    step(notebook_id, test, settings, column)    `(tool, params)` of the step that answers: SCIMAP Pro's
                                                 `tl.featureAssociation` (a rank correlation, each patient counted once)

`between: {"by": "CRP"}` asks whether what was measured rises or falls with it. Cutting the number into high and low to
get two groups loses most of what few patients can say, so that is done only when it is asked for.
"""

from __future__ import annotations

FUNCTION = "tl.featureAssociation"
#: Different values below which a number stands for groups (0 and 1, a stage), not for an amount.
AN_AMOUNT = 5


def _held(notebook_id):
    from plexora.plugins.scimap.server import agentsteps, notebooks

    document = agentsteps._document(notebook_id)  # noqa: SLF001
    return document, notebooks.work_of(document, document.get("data_current"))


def follows(notebook_id, column) -> bool:
    import pandas as pd

    from plexora.plugins.scimap.server import designcheck, results, tools

    document, work = _held(notebook_id)
    if not column:
        return False
    # A sample sheet's numbers are text in the data: a number too, unless its name says it numbers the samples or is a
    # batch, a stage, a site.
    said = {str(v) for r in tools._sample_rows(document).values() if (v := (r or {}).get(column)) not in (None, "", "nan")}  # noqa: SLF001
    if len(said) >= AN_AMOUNT and all(tools._is_number(v) for v in said):  # noqa: SLF001
        name = str(column)
        return not (tools._UNIT_NAME.search(name) or tools._TRAIT_NAME.search(name) or designcheck.TECHNICAL.search(name))  # noqa: SLF001
    if not any(c["name"] == column and c.get("kind") == "number" for c in work.get("columns") or []):
        return False
    try:
        frame = pd.DataFrame({"value": results.obs_column(work["path"], column),
                              "image": results.obs_column(work["path"], work.get("image_column") or "imageid")}).dropna()
    except (KeyError, OSError):
        return False
    # One value an image, or it is a measure of the cells.
    return frame["value"].nunique() >= AN_AMOUNT and int(frame.groupby("image")["value"].nunique().max()) == 1


def step(notebook_id, test, settings, column) -> tuple:
    from plexora.plugins.scimap.server import agentsteps, functionstep, tools

    document, work = _held(notebook_id)
    settings = settings or {}
    what = settings.get("what") or ("composition" if settings.get("source") else "")
    features = {"composition": settings.get("source"), "measure": settings.get("measure"),
                "result": settings.get("result")}.get(what)
    if what == "expression":
        features = [str(m) for m in settings.get("markers") or work.get("markers") or []]
    if not features:
        agentsteps._refuse(  # noqa: SLF001
            f"{column} is a number for each sample, not groups. The shares of the cell types (composition), a marker, a "
            "column of numbers or a spatial result can be set against it: run that analysis with "
            f'"between": {{"by": "{column}"}}.')
    return functionstep.TOOL, {"function": FUNCTION, "arguments": {
        "variable": column, "features": features if isinstance(features, list) else [features], "method": "spearman",
        "replicateBy": settings.get("replicate") or tools.replicate_for(document, work, tools.column_roles(document, work))}}


def read(body, eff) -> None:
    """The line and the table of `body` when a number was followed: which features rise or fall with it."""
    from plexora.plugins.scimap.server import headlines

    column, table = str((eff.get("kwargs") or {}).get("variable") or ""), body["table"]
    at = {c["key"]: i for i, c in enumerate(table["columns"])}
    rows = table["rows"]
    if not rows or not {"test", "statistic", "pval", "pval_adj", "nSamples"} <= set(at) \
            or any(r[at["test"]] != "spearman" for r in rows):
        return
    body["follows"] = column
    for name, said in (("statistic", "Rank correlation"), ("pval", "p"), ("pval_adj", "Adjusted p"), ("nSamples", "Samples")):
        table["columns"][at[name]]["label"] = said
    table["rows"] = [[str(r[0]).replace("::", " to "), *r[1:]] for r in rows]
    n = max(int(r[at["nSamples"]] or 0) for r in rows)
    # The share of a type rises with itself: said nowhere as a finding.
    itself = {str(r[0]) for r in table["rows"] if column.startswith((f"{r[0]}, % of all cells", f"{r[0]} per mm²"))}
    if itself and len(table["rows"]) > 1:
        table["rows"] = [r for r in table["rows"] if str(r[0]) not in itself]
        if "% of all cells" in column:
            body.setdefault("notes", []).append({"kind": "caveat", "text": "Shares add to 100%: where one type takes more, the others "
                                                 "together take less. Cells per mm² do not trade off so."})
        rows, table["total"] = table["rows"], max(len(table["rows"]), int(table.get("total") or 0) - len(itself))
    passed = [r for r in table["rows"] if r[at["pval_adj"]] is not None and r[at["pval_adj"]] < headlines.ALPHA]

    def said(r):
        return f"{r[0]} ({r[at['statistic']]:+.2f})"

    up, down = [r for r in passed if r[at["statistic"]] > 0], [r for r in passed if r[at["statistic"]] < 0]
    if passed:
        ways = [f"{way} with {column}: {headlines._and([said(r) for r in some[:3]])}"  # noqa: SLF001
                + (f" and {len(some) - 3} more" if len(some) > 3 else "") for way, some in (("Rises", up), ("Falls", down)) if some]
        body["headline"] = {"strong": ways[0], "rest": "".join(f"; {w[0].lower()}{w[1:]}" for w in ways[1:])
                            + f" (rank correlation, {n} samples, adjusted p below {headlines.ALPHA:g})."}
        return
    first = next((r for r in table["rows"] if r[at["statistic"]] is not None), None)
    body["headline"] = {"strong": f"Nothing clearly follows {column}",
                        "rest": f": none of {len(rows)} has an adjusted p below {headlines.ALPHA:g}, across {n} samples. That does "
                                "not show there is no link." + (f" The strongest: {said(first)}, p {first[at['pval']]:.2g}."
                                                                if first else "")}
