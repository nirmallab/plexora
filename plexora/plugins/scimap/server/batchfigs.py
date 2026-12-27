"""Batch correction's By cell type and By batch: a row each, before and after the correction.

Two questions, one at a time. Did the images mix: how close each row's cells come to having neighbors from every image,
where 100% is what shuffled images would give. Did the cell types stay apart: how many of a type's neighbors are of its
own type, and which other type stands beside it instead.

Every number is SCIMAP Pro's (`pp.batchMetrics`' `uns[<label>_groups]`, read before and after). Nothing here is a test.
"""
from __future__ import annotations

import math

INK, MUTED, BEFORE, AFTER, LOST = "#344054", "#6b7689", "#98a2b3", "#3b74ad", "#b2453c"
#: Rows drawn. Past it, the ones that matter most: the least mixed, or the types that lost the most.
MOST_ROWS = 40
ROW = 26
#: A type that lost this much of its own neighborhood (a share) is pointed at.
LOSS = 0.05
#: Fewer cells than this and a row's numbers jump from run to run.
FEW = 200


def _number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def pairs(path, metrics, kind) -> list:
    """`[{name, cells, mixing: (before, after), own: (before, after), beside, beside_share: (before, after)}]` of the
    batches ("batch") or the cell types ("label"), as stored; [] on a run without them."""
    from plexora.plugins.scimap.server import results

    held = []
    for when in ("before", "after"):
        try:
            frame = results._uns_frame(path, f"{(metrics or {}).get(when)}_groups")  # noqa: SLF001
        except (KeyError, OSError):
            return []
        held.append({str(r["name"]): r for _, r in frame[frame["kind"].astype(str) == kind].iterrows()})
    before, after = held
    out = []
    for name, now in after.items():
        was = before.get(name)
        if was is None:
            continue
        beside = str(now.get("otherLabel") or "")
        same = beside and beside == str(was.get("otherLabel") or "")
        out.append({"name": name, "cells": int(now["nCells"]),
                    "mixing": (_number(was["batchMixing"]), _number(now["batchMixing"])),
                    "own": (_number(was["ownLabel"]), _number(now["ownLabel"])), "beside": beside,
                    "beside_share": (_number(was["otherShare"]) if same else None, _number(now["otherShare"]))})
    return out


def lost(rows) -> dict | None:
    """The cell type that lost the most of its own neighborhood, `LOSS` or more, or None."""
    fell = [r for r in rows if None not in r["own"] and r["cells"] >= FEW and r["own"][0] - r["own"][1] >= LOSS]
    return max(fell, key=lambda r: r["own"][0] - r["own"][1]) if fell else None


def _fell(row) -> bool:
    was, now = row["own"]
    return was is not None and now is not None and was - now >= LOSS


def ordered(rows, measure) -> list:
    """The least mixed first, or the type that lost the most first; a row with no value last."""
    from plexora.plugins.scimap.server.results import natural

    at = {n: i for i, n in enumerate(natural([r["name"] for r in rows]))}

    def key(r):
        was, now = r[measure]
        if now is None or was is None:
            return (1, 0.0, at[r["name"]])
        return (0, now if measure == "mixing" else now - was, at[r["name"]])
    return sorted(rows, key=key)


def _pct(v) -> str:
    return "-" if v is None else "<1%" if 0 < v < 0.005 else f"{100 * v:.0f}%"


def _beside(row, measure) -> str:
    """The text at a row's right: its cells, or the other type most often beside it."""
    from plexora.plugins.scimap.server.comparefigs import short

    if measure == "mixing":
        return f"{row['cells']:,}"
    if not row["beside"]:
        return ""
    was, now = row["beside_share"]
    return f"{short(row['beside'], 26)} " + (f"{_pct(was)} → {_pct(now)}" if was is not None else _pct(now))


def plot(spec, path, c) -> dict:
    """`{figure, note, shows, moved}`: the rows, and what reading.py says of them."""
    from plexora.plugins.scimap.server import figures, headlines, lexicon
    from plexora.plugins.scimap.server.comparefigs import NOT, _side_column, short

    kw = spec["kwargs"]
    kinds = kw["draw"] == "batch_types"
    measure = "own" if kw.get("measure") == "own" else "mixing"
    every = pairs(path, c.mixed["metrics"], "label" if kinds else "batch")
    if not every:
        raise ValueError("This result holds no numbers per row. Run the step again.")
    rows = ordered(every, measure)
    drawn = rows[:MOST_ROWS]
    words = lexicon.words(getattr(c, "mode", None))
    one, many = headlines._replicate_word(c.group, words["sample"])  # noqa: SLF001
    held = [(i, r) for i, r in enumerate(drawn) if None not in r[measure]]
    line_x, line_y = [], []
    for i, r in held:
        line_x += [100 * r[measure][0], 100 * r[measure][1], None]
        line_y += [i, i, None]
    data = [{"type": "scatter", "mode": "lines", "x": line_x, "y": line_y, "hoverinfo": "skip", "showlegend": False,
             "line": {"color": "#cbd2dc", "width": 3}}]
    gone = [(i, r) for i, r in held if measure == "own" and kinds and _fell(r)]
    for name, at, of, color in (("Before", 0, held, BEFORE), ("After", 1, [p for p in held if p not in gone], AFTER),
                                (f"Down {100 * LOSS:.0f} points or more", 1, gone, LOST)):
        if not of:
            continue
        data.append({
            "type": "scatter", "mode": "markers", "name": name, "x": [100 * r[measure][at] for _i, r in of],
            "y": [i for i, _r in of], "cliponaxis": False,
            "marker": {"size": 10 if at == 0 else 12, "color": "#ffffff" if at == 0 else color,
                       "line": {"color": color, "width": 2}},
            "customdata": [[r["name"], _pct(r[measure][0]), _pct(r[measure][1]), f"{r['cells']:,} {words['units']}"]
                           for _i, r in of],
            "hovertemplate": "<b>%{customdata[0]}</b><br>Before %{customdata[1]}, after %{customdata[2]}<br>"
                             "%{customdata[3]}<extra></extra>"})
    top = max([100 * v for _i, r in held for v in r[measure]], default=100)
    title = f"Mixing (100% = as if the {many} were shuffled)" if measure == "mixing" else \
        "Neighbors of its own cell type" if kinds else "Neighbors of a cell's own type"
    raw = {"data": data, "layout": {
        "height": ROW * len(drawn) + 110, "showlegend": True, "hovermode": "closest",
        # One line over the whole figure: beside a narrow plot, three names stacked over the right column's title.
        "legend": {"orientation": "h", "xref": "container", "x": 0.01, "xanchor": "left", "yref": "container",
                   "y": 0.995, "yanchor": "top", "traceorder": "normal"},
        "xaxis": {"title": {"text": title}, "range": [0, max(102, top * 1.03)], "autorange": False,
                  "tickvals": [0, 25, 50, 75, 100], "ticktext": ["0%", "25%", "50%", "75%", "100%"], "tickmode": "array",
                  "showgrid": True, "zeroline": False},
        "yaxis": {"type": "linear", "tickmode": "array", "tickvals": list(range(len(drawn))),
                  "ticktext": [short(r["name"], 32) for r in drawn], "range": [len(drawn) - 0.4, -0.6],
                  "autorange": False, "showgrid": False, "zeroline": False}}}
    fig, _ = figures.restyle(raw, {**spec, "own": True})
    fig["layout"]["margin"] = {**(fig["layout"].get("margin") or {}), "t": 56}
    for trace, size in zip(fig["data"][1:], (10, 12, 12)):
        trace["marker"]["size"] = size
    beside = [(i, _beside(r, measure), LOST if measure == "own" and _fell(r) and
               (r["beside_share"][1] or 0) >= (r["beside_share"][0] or 0) + 0.01 else NOT) for i, r in enumerate(drawn)]
    if any(t for _i, t, _c in beside) and not (measure == "own" and not kinds):
        _side_column(fig["layout"], words["units"].capitalize() if measure == "mixing" else "Beside it instead", beside,
                     room=70 if measure == "mixing" else 30 + int(6.3 * max(len(t) for _i, t, _c in beside)))
    notes = []
    if len(rows) > len(drawn):
        what = "cell types" if kinds else many
        notes.append(f"The {len(drawn)} {'least mixed' if measure == 'mixing' else 'that lost the most'} of "
                     f"{len(rows)} {what}")
    alone = [r["name"] for r in rows if r["mixing"][1] is None]
    if measure == "mixing" and kinds and alone:
        notes.append(f"Found in one {one} only, so there is nothing to mix: {', '.join(alone[:3])}"
                     + (f" and {len(alone) - 3} more" if len(alone) > 3 else ""))
    if any(r["cells"] < FEW for r in drawn):
        notes.append(f"Under {FEW} {words['units']}, read a row lightly")
    return {"figure": fig, "shows": {}, "note": " · ".join(notes) or None,
            "moved": {"measure": measure, "kinds": kinds, "rows": every}}


def _call(c) -> str:
    keys = c.mixed["metrics"]
    return "\n".join(f"adata.uns[{keys[k] + '_groups'!r}]  # {k}, from sm.pp.batchMetrics; drawn by the page"
                     for k in ("before", "after"))


DRAWN = ("batch_types", "batch_batches")


def entry(spec, path, c) -> dict:
    return {**plot(spec, path, c), "call": _call(c)}


def export(spec, path, c, fmt, hidden=()) -> bytes:
    """The plot as a file, through matplotlib."""
    import io

    from matplotlib.figure import Figure

    fig = plot(spec, path, c)["figure"]
    layout, gone = fig["layout"], {str(v) for v in hidden or ()}
    names = layout["yaxis"]["ticktext"]
    page = Figure(figsize=(6.4, 0.24 * len(names) + 1.1))
    ax = page.subplots()
    lines, dots = fig["data"][0], [t for t in fig["data"][1:] if t["name"] not in gone]
    for at in range(0, len(lines["x"]), 3):
        ax.plot(lines["x"][at:at + 2], lines["y"][at:at + 2], color="#cbd2dc", linewidth=2, zorder=1)
    for t in dots:
        mark = t["marker"]
        ax.scatter(t["x"], t["y"], s=26, c=mark["color"], edgecolors=mark["line"]["color"], linewidths=1.2, zorder=3,
                   label=t["name"], clip_on=False)
    for note in layout.get("annotations") or ():
        heading = note.get("yref") == "paper"
        ax.annotate(note["text"], (1, 1 if heading else note["y"]), xycoords=("axes fraction",
                    "axes fraction" if heading else "data"), xytext=(8, 3 if heading else 0), textcoords="offset points",
                    va="bottom" if heading else "center", fontsize=7, color=note["font"]["color"])
    ax.set_xlim(*layout["xaxis"]["range"])
    ax.set_ylim(*layout["yaxis"]["range"])
    ax.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"], fontsize=7)
    ax.set_yticks(range(len(names)), names, fontsize=7)
    ax.set_xlabel(layout["xaxis"]["title"]["text"], fontsize=8)
    ax.grid(axis="x", color="#e8ebf0", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    if dots:
        ax.legend(frameon=False, fontsize=7, loc="lower left", bbox_to_anchor=(0, 1), ncols=2, borderaxespad=0.2)
    out = io.BytesIO()
    page.savefig(out, format=fmt, dpi=300, bbox_inches="tight")
    return out.getvalue()
