"""Whether the groups of a comparison are alike in what else is known of their patients (age, sex, site): a study's first
table, from SCIMAP Pro's `tl.cohortDesign`.

    details(document, work, taken)   the sample details worth comparing: the function's `candidateColumns`
    read(body, eff)                                 one row a detail, one column a group, and the line above it

The function keeps this in four tables of its own; asked "do age or site differ between the groups", the assistant had
printed the sample sheet with a script and compared it by eye (2026-12-30).
"""

from __future__ import annotations

FUNCTION = "tl.cohortDesign"
#: A detail that splits the samples with the groups this far (Cramer's V, `cohortDesign`'s own bar) is named.
TIED = 0.5


def details(document, work, taken=()) -> list:
    from plexora.plugins.scimap.server import everyimage, tools

    known, rows = everyimage.known(document)
    held = {c["name"] for c in work.get("columns") or []}
    images = len(rows)
    out = []
    for column in known:
        values = [str(r.get(column)) for r in rows.values() if r.get(column) not in (None, "", "nan")]
        # One name a sample says who it is, not what it is like; a number does (age).
        named = len(set(values)) == len(values) == images and not all(tools._is_number(v) for v in values)  # noqa: SLF001
        if column in held and column not in taken and len(set(values)) > 1 and not named:
            out.append(column)
    return out


def _rows(table) -> list:
    keys = [c["key"] for c in table["columns"]]
    return [dict(zip(keys, r)) for r in table["rows"]]


def _level(name) -> str:
    return "not known" if str(name) in ("NA", "nan", "") else str(name)


def _said(p) -> str:
    return f"p {p:.2g}"


def read(body, eff) -> None:
    from plexora.plugins.scimap.server import headlines, tools

    held = {t.get("name"): _rows(t) for t in [body.get("table"), *(body.get("tables") or ())] if t}
    label = eff.get("label")
    arms = [r for r in held.get(label) or [] if not r.get("stratum")]
    if len(arms) < 2:
        return
    names = [str(r["group"]) for r in arms]
    n = {str(r["group"]): int(r["nReplicates"]) for r in arms}
    counts, rows, tied = held.get(f"{label}_crosstab") or [], [], []
    measured = {}
    for r in held.get(f"{label}_measures") or []:
        if not r.get("stratum"):
            measured.setdefault(str(r["factor"]), {})[str(r["group"])] = r
    for factor, per in measured.items():
        first = next(iter(per.values()))
        rows.append([factor, *[f"median {per[g]['median']:g} ({per[g]['q25']:g} to {per[g]['q75']:g})"
                               + (f", {per[g]['nReplicates']:g} known" if per[g]["nReplicates"] < n[g] else "") if g in per else ""
                               for g in names], first.get("pval")])
    for r in held.get(f"{label}_confounds") or []:
        factor = str(r["factor"])
        here = [c for c in counts if c["factor"] == factor and not c.get("stratum")]
        levels = list(dict.fromkeys(str(c["level"]) for c in here))
        if r.get("stratum") or not levels or len(levels) > 5 and all(tools._is_number(v) for v in levels):  # noqa: SLF001
            continue    # a SCIMAP Pro that reads an age as names calls it a confounder of every cohort
        rows.append([factor, *[", ".join(f"{_level(c['level'])} {int(c['n'])}" for c in here if str(c["group"]) == g and c["n"])
                               for g in names],
                     r.get("pval")])
        if float(r.get("cramersV") or 0) >= TIED:
            tied.append(factor)
    if not rows:
        return
    rows.sort(key=lambda r: r[-1] if isinstance(r[-1], (int, float)) else 2)
    by = (eff.get("kwargs") or {}).get("groupBy")
    unit = str((eff.get("kwargs") or {}).get("replicateBy") or "image")
    unit = "image" if unit in ("imageid", "image") else unit.replace("_", " ")
    others = [t for t in [body.get("table"), *(body.get("tables") or ())] if t]
    columns = [{"key": "detail", "label": "Detail"}, *[{"key": f"g{i}", "label": f"{g} ({n[g]} {unit}s)"} for i, g in enumerate(names)],
               {"key": "pval", "label": "p"}]
    body["table"] = {**body["table"], "name": "details", "columns": columns, "rows": rows, "total": len(rows)}
    body["tables"] = [t for t in others if t.get("name") in (f"{label}_replicates", f"{label}_power")]
    apart = [r for r in rows if isinstance(r[-1], (int, float)) and r[-1] < headlines.ALPHA]
    few = f" With {' and '.join(str(n[g]) for g in names)} {unit}s, only a large difference would show."
    clearest = f"{rows[0][0]}, {_said(rows[0][-1])}" if isinstance(rows[0][-1], (int, float)) else rows[0][0]
    if apart:
        body["headline"] = {"strong": f"The {by} groups differ in {headlines._and([r[0] for r in apart])}",
                            "rest": f" ({', '.join(_said(r[-1]) for r in apart)}). What differs between them may come from that."}
    else:
        body["headline"] = {"strong": f"No detail differs clearly between the {by} groups",
                            "rest": f" ({clearest} the closest of {len(rows)})." + few}
    notes = ["One test a detail, not corrected for how many there are."]
    if set(tied) - {r[0] for r in apart}:
        loose = headlines._and([t for t in tied if t not in {r[0] for r in apart}])
        notes.append(f"{loose} is spread unevenly over the groups, though the test is not below {headlines.ALPHA:g}: too few to tell.")
    body["notes"] = [{"kind": "caveat", "text": t} for t in notes]


__all__ = ["FUNCTION", "details", "read"]
