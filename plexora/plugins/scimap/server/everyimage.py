"""Cell composition with every image in it: how many cells of each type each image holds, and what share, with what is
known of the image (its patient, its group) beside it.

The answer's own table has one number a cell type. This one is what a person opens in Excel and what the assistant reads
before it says anything about one patient; without it the numbers were typed again from a plot, and matched to their
patients by guessing.

`table(notebook_id, body)`       `{"columns", "rows"}`, or None for a result that has none
`samples(notebook_id, find)`     every image and what is known of it, before any step ran
`with_details(notebook_id, columns, rows)`   any table with an image in each row, with those details added
`values(notebook_id, cell_id, number, plot)` `{image: number}`: one number of each image from a step's result
"""

from __future__ import annotations

NAME, SAMPLES = "each image", "samples"

#: A file typed by hand is refused when this many of its numbers, and this share of them, stand in a step's own table.
TYPED, TYPED_SHARE = 8, 0.6


def known(document) -> tuple:
    """`(columns, {image: {column: value}})`: the sample details, as columns of a file."""
    from plexora.plugins.scimap.server import notebooks, tools

    rows = {str(i): r or {} for i, r in tools._sample_rows(document).items()}  # noqa: SLF001
    made = {str(((notebooks._shown_run(c) or {}).get("effective") or {}).get("label") or "")  # noqa: SLF001
            for c in document.get("cells") or ()} - {""}
    columns = list(dict.fromkeys(c for r in rows.values() for c, v in r.items() if v not in (None, "")))
    # What a step wrote about its own pieces of tissue is not a detail of the sample.
    return [c for c in columns if not any(str(c).startswith(f"{m}_") for m in made)], rows


def with_details(notebook_id, columns, rows) -> tuple:
    """`(columns, rows)` with what is known of each row's image, or of each value of a sample column the rows are named
    by (a patient: only what all of their images share)."""
    from plexora.plugins.scimap.server import store

    details, held = known(store.load(notebook_id))
    lower = {str(c).casefold() for c in columns}
    for at, column in enumerate(columns):
        if str(column).casefold() in ("image", "sample"):
            about = held
        elif column in details:
            about = {}
            for r in held.values():
                value = str(r.get(column))
                kept = about.get(value)
                about[value] = dict(r) if kept is None else {k: v for k, v in kept.items() if r.get(k) == v}
        else:
            continue
        if not any(str(r[at]) in about for r in rows):
            continue
        extra = [c for c in details if str(c).casefold() not in lower
                 and any((about.get(str(r[at])) or {}).get(c) not in (None, "") for r in rows)]
        return [*columns, *extra], [[*r, *((about.get(str(r[at])) or {}).get(c) for c in extra)] for r in rows]
    return columns, rows


def samples(notebook_id, find=None) -> dict:
    """Every image with its details, or those that name all of `find`."""
    from plexora.plugins.scimap.server import store

    details, held = known(store.load(notebook_id))
    rows = [[image, *(r.get(c) for c in details)] for image, r in held.items()]
    asked = [str(f).strip().casefold() for f in find or ()]
    return {"columns": ["Image", *details],
            "rows": [r for r in rows if all(any(a == str(v).casefold() for v in r) for a in asked)]}


def table(notebook_id, body) -> dict | None:
    kinds, counts, shares = body.get("categories"), body.get("counts"), body.get("pcts")
    if body.get("table") or not kinds or not counts or not shares or "pooled_pcts" not in body:
        return None
    split = body.get("split") if body.get("rows") else None
    names = [str(r) for r in (body["rows"] if split else body.get("images") or [])]
    if len(names) != len(counts):
        return None
    dense = body.get("density") if isinstance(body.get("density"), dict) and not split else None
    at = {str(i): k for k, i in enumerate((dense or {}).get("images") or ())}
    held = [k for k in (dense or {}).get("kinds") or () if k in kinds] if at and set(names) <= set(at) else []

    def tissue(name) -> list:
        return [dense["area_mm2"][at[name]], *(dense["per_mm2"][at[name]][dense["kinds"].index(k)] for k in held)] if held else []
    columns, rows = with_details(
        notebook_id, [str(split) if split else "Image", "Cells", *[f"{k}, cells" for k in kinds], *[f"{k}, % of cells" for k in kinds],
                      *(["Tissue, mm²", *[f"{k}, cells per mm²" for k in held]] if held else [])],
        [[name, sum(n), *n, *[round(float(p), 2) for p in share], *tissue(name)] for name, n, share in zip(names, counts, shares)])
    return {"columns": columns, "rows": rows}


def values(notebook_id, cell_id, number, plot=None) -> dict:
    """`{image: value}` of the column `number` in a step's table with an image a row, or in the numbers of its `plot`."""
    from plexora.plugins.scimap.server import agentsteps, notebooks, store
    from plexora.plugins.scimap.server.adapter import RunError

    images = {str(i) for i in known(store.load(notebook_id))[1]}
    found = []
    if plot:
        read = agentsteps.plot_numbers(notebook_id, cell_id, plot, agentsteps.settings_of(notebook_id, cell_id, plot, None), rows=200)
        found.append(read.get("table"))
    else:
        body = notebooks.summary(notebook_id, cell_id)
        found += [table(notebook_id, body), agentsteps.main_table(body, 200)]
        found += [agentsteps.table(body, t["name"], 0, 200) for t in body.get("tables") or [] if t.get("name")]
    offered = []
    for held in found:
        if not held or not held.get("rows"):
            continue
        columns, rows = [str(c) for c in held["columns"]], held["rows"]
        at = next((k for k in range(len(columns)) if sum(str(r[k]) in images for r in rows) >= 0.8 * len(rows)), None)
        if at is None or len({str(r[at]) for r in rows}) < len(rows):
            continue
        numeric = [k for k in range(len(columns)) if k != at and any(isinstance(r[k], (int, float)) for r in rows)]
        asked = str(number).strip().casefold()
        same = [k for k in numeric if columns[k].casefold() == asked] or [k for k in numeric if asked in columns[k].casefold()]
        if len(same) == 1:
            return {str(r[at]): float(r[same[0]]) for r in rows if isinstance(r[same[0]], (int, float)) and r[same[0]] == r[same[0]]}
        offered += [columns[k] for k in numeric if columns[k] not in offered]
    raise RunError("invalid_input", f"{number!r} is not one number of each image there. " + (
        f"It has: {', '.join(offered[:20])}." if offered else "That result has no table with an image in each row: name a `plot` that has."))


def _numbers(rows) -> list:
    return [round(float(v), 1) for r in rows for v in r
            if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) >= 1 and v == v]


def typed_again(notebook_id, rows) -> dict | None:
    """The step whose own table a file typed by hand repeats, or None."""
    from plexora.plugins.scimap.server import notebooks, store

    typed = _numbers(rows[1:])
    if len(typed) < TYPED:
        return None
    for cell in reversed(store.load(notebook_id).get("cells") or []):
        if cell.get("tool") != "composition":
            continue
        try:
            whole = table(notebook_id, notebooks.summary(notebook_id, cell["id"]))
        except Exception:  # noqa: BLE001 -- a step without a result repeats nothing
            continue
        held = set(_numbers(whole["rows"])) if whole else set()
        if held and sum(n in held for n in typed) >= TYPED_SHARE * len(typed):
            return cell
    return None
