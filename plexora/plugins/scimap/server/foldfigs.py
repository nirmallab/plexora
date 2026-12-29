"""Fold change's plot: a sample against its reference reads as bars, several as a heatmap with each ratio written.

SCIMAP Pro draws the ratios as a heatmap (`pl.foldChange`). With one sample against one reference that is a single
strip of color with no number on it: the page draws the same ratios as bars instead, the largest first, each with the two
shares it comes from. Nothing here is a test, so nothing is marked as passing. No number is changed.
"""
from __future__ import annotations

import math

from plexora.plugins.scimap.server.comparefigs import NOT, _put, _side_column, short

MORE, LESS = "#b2453c", "#3b74ad"
#: Up to this many samples and cell types each square has its ratio written in it.
WRITTEN = (14, 16)
#: The bars' own rows, px.
ROW, MOST_ROWS = 26, 60


def describe(c) -> dict | None:
    """`{rows: [{sample, feature, ratio, share, reference}], reference, shares}` of a Fold change step."""
    from plexora.plugins.scimap.server import headlines, results

    if not c.path:
        return None
    try:
        rows, normalize = results.fold_records(c.path, c.label)
    except (KeyError, OSError):
        return None
    words = c.fold_words or {}
    rows = [{**r, "sample": words.get(str(r["sample"]), r["sample"])} for r in rows]
    return {"rows": rows, "reference": c.reference or "the reference", "shares": normalize,
            "floor": headlines.KIND_FLOOR["share"] / 100.0}


def times(ratio) -> str:
    """A ratio in few digits: 2.6x, 0.46x, 12x, 0.031x."""
    return f"{ratio:.0f}x" if ratio >= 9.95 else f"{ratio:.1f}x" if ratio >= 0.995 else f"{ratio:.2f}x" if ratio >= 0.1 else \
        f"{ratio:.2g}x"


def _percent(v) -> str:
    return "<0.1%" if 0 < v < 0.0005 else f"{100 * v:.1f}%"


def bars(fold) -> list | None:
    """The rows drawn as bars, the largest ratio first, a type with no ratio last; None with several samples, or
    more types than bars can name."""
    rows = fold["rows"]
    if len({r["sample"] for r in rows}) != 1 or not 0 < len(rows) <= MOST_ROWS:
        return None

    def log(r):
        v = r["ratio"]
        return math.log2(v) if v and v not in (math.inf,) else None
    out = [{**r, "log2": log(r)} for r in rows]
    return sorted(out, key=lambda r: (r["log2"] is None, -(r["log2"] or 0.0), r["feature"]))


def rare(row, fold) -> bool:
    """Too few cells for its ratio to say much, on either side."""
    return fold["shares"] and any(row[k] is not None and row[k] < fold["floor"] for k in ("share", "reference"))


def beside(row, fold) -> str:
    """The two shares a ratio comes from."""
    if not fold["shares"] or row["share"] is None:
        return ""
    if row["ratio"] == math.inf:
        return f"{_percent(row['share'])} vs none"
    return f"{_percent(row['share'])} vs {_percent(row['reference'])}" if row["reference"] is not None else \
        "none here" if row["share"] == 0 else ""


def ticks(rows) -> tuple:
    """Whole doublings and halvings around 1x, and the axis' two ends: `(places, words, (low, high))`. Each side is
    as long as its bars need, and never under half a doubling."""
    held = [r["log2"] for r in rows if r["log2"] is not None]
    low, high = min([-0.5, *held]), max([0.5, *held])
    room = 0.11 * (high - low)
    step = max(1, math.ceil((high - low) / 9))
    at = [i for i in range(math.floor(low - room), math.ceil(high + room) + 1)
          if i % step == 0 and low - room <= i <= high + room]
    return at, [f"{2 ** i}x" if i >= 0 else f"{2.0 ** i:.2g}x" for i in at], (low - room, high + room)


def _axis(fold, sample) -> str:
    ref = short(fold["reference"], 20)
    return f"← less than in {ref}    {'Share' if fold['shares'] else 'Count'} ratio    more than in {ref} →"


def restyle(data, layout, spec) -> None:
    """The page's figure, after `figures.restyle` gave it the page's look."""
    fold = spec["fold"]
    drawn = bars(fold)
    if drawn is None:
        return _squares(data, layout, fold)
    held = [r for r in drawn if r["log2"] is not None]
    at, said, ends = ticks(drawn)
    place = {r["feature"]: i for i, r in enumerate(drawn)}
    data[:] = [{
        "type": "bar", "orientation": "h", "x": [r["log2"] for r in held], "y": [place[r["feature"]] for r in held],
        "text": [times(r["ratio"]) for r in held], "textposition": "outside", "cliponaxis": False,
        "textfont": {"size": 11, "color": "#344054"}, "showlegend": False, "name": "",
        "customdata": [[r["feature"], times(r["ratio"]), beside(r, fold)] for r in held],
        "hovertemplate": "<b>%{customdata[0]}</b><br>%{customdata[1]}<br>%{customdata[2]}<extra></extra>",
        "marker": {"color": [MORE if r["log2"] > 0 else LESS for r in held],
                   "opacity": [0.4 if rare(r, fold) else 0.9 for r in held]}, "width": 0.62}]
    layout["xaxis"] = {**{k: v for k, v in (layout.get("xaxis") or {}).items() if k not in ("categoryorder", "categoryarray")},
                       "type": "linear", "side": "bottom", "tickmode": "array", "tickvals": at, "ticktext": said,
                       "tickangle": 0, "range": list(ends), "autorange": False,
                       "showgrid": True, "zeroline": True, "zerolinecolor": "#8a93a1"}
    _put(layout, "xaxis", _axis(fold, drawn[0]["sample"]))
    layout["yaxis"] = {**{k: v for k, v in (layout.get("yaxis") or {}).items() if k not in ("categoryorder", "categoryarray")},
                       "type": "linear", "tickmode": "array", "tickvals": list(range(len(drawn))),
                       "ticktext": [short(r["feature"], 40) for r in drawn], "tickangle": 0,
                       "range": [len(drawn) - 0.5, -0.5], "autorange": False, "showgrid": False, "zeroline": False}
    _put(layout, "yaxis", " ")
    layout["height"] = ROW * len(drawn) + 70
    if fold["shares"]:
        _side_column(layout, _heading(drawn[0]["sample"], fold["reference"]),
                     [(i, beside(r, fold), NOT) for i, r in enumerate(drawn)], room=132)


def _heading(sample, reference) -> str:
    """"yes vs no" over the shares: the column both are values of is on the axis already."""
    a, b = (str(v).rsplit(" = ", 1)[-1] for v in (sample, reference))
    return f"{short(a, 12)} vs {short(b, 12)}"


def _squares(data, layout, fold) -> None:
    """Several samples: each ratio in its square while there is room, and a color bar whose title fits."""
    from plexora.plugins.scimap.server import figures

    # Not the gray under it, where a type is absent from the sample or the reference.
    main = next((t for t in data if t.get("type") == "heatmap" and t.get("showscale") is not False), None)
    if main is None:
        return
    rows, columns = ([str(v) for v in figures._decode(main.get(k))] for k in ("y", "x"))  # noqa: SLF001
    held = {(r["sample"], r["feature"]): r["ratio"] for r in fold["rows"]}
    if len(rows) <= WRITTEN[0] and len(columns) <= WRITTEN[1]:
        main["text"] = [["" if not held.get((y, x)) or held[(y, x)] == math.inf else times(held[(y, x)])
                         for x in columns] for y in rows]
        main["texttemplate"], main["textfont"] = "%{text}", {"size": 11}
    held_in = layout["coloraxis"] if main.get("coloraxis") and isinstance(layout.get("coloraxis"), dict) else main
    bar = held_in.setdefault("colorbar", {})
    title = bar.get("title") if isinstance(bar.get("title"), dict) else {}
    bar["title"] = {**title, "text": "log2 ratio", "side": "right"}
    main["hovertemplate"] = "<b>%{x}</b> in %{y}<br>log2 ratio %{customdata[0]:.2f}<extra></extra>"
    if str(((layout.get("yaxis") or {}).get("title") or {}).get("text")) == "imageid":
        _put(layout, "yaxis", "Image")
    layout["height"] = max(int(layout.get("height") or 0), 230)


def note(fold) -> str | None:
    """Under the bars: what a bar is, and which are pale."""
    drawn = bars(fold)
    if drawn is None:
        return None
    pale = any(rare(r, fold) for r in drawn)
    return "A ratio of two shares, not a test" + (f" · Pale: under {100 * fold['floor']:g}% of the cells" if pale else "")


def download(figure, spec) -> bool:
    """The file's bars, drawn over SCIMAP Pro's own strip."""
    fold, axes = spec["fold"], [a for a in figure.axes if a.get_visible()]
    drawn = bars(fold)
    if drawn is None or not axes:
        return False
    look = {"fontsize": 6, "fontfamily": axes[0].xaxis.label.get_fontfamily()}
    figure.clear()
    figure.set_size_inches((4.6, 0.19 * len(drawn) + 0.7), forward=False)
    axis = figure.add_subplot(111)
    at, said, ends = ticks(drawn)
    for i, r in enumerate(drawn):
        if r["log2"] is not None:
            axis.barh(i, r["log2"], height=0.62, color=MORE if r["log2"] > 0 else LESS, alpha=0.4 if rare(r, fold) else 0.9)
            axis.annotate(times(r["ratio"]), (r["log2"], i), xytext=(3 if r["log2"] >= 0 else -3, 0), va="center",
                          textcoords="offset points", ha="left" if r["log2"] >= 0 else "right", color="#344054", **look)
        axis.annotate(beside(r, fold), (1, i), xycoords=("axes fraction", "data"), xytext=(6, 0), va="center",
                      textcoords="offset points", ha="left", color=NOT, **look)
    if fold["shares"]:
        axis.annotate(_heading(drawn[0]["sample"], fold["reference"]), (1, 1), xycoords="axes fraction",
                      xytext=(6, 3), textcoords="offset points", ha="left", va="bottom", color=NOT, **look)
    axis.axvline(0, color="#8a93a1", linewidth=0.7)
    # The file's words are larger against its width: the longest bar's number keeps clear of the names.
    room = 0.1 * (ends[1] - ends[0])
    axis.set_xlim(ends[0] - room, ends[1] + room)
    axis.set_ylim(len(drawn) - 0.5, -0.5)
    axis.set_xticks(at, said, **look)
    axis.set_yticks(range(len(drawn)), [short(r["feature"], 40) for r in drawn], **look)
    axis.set_xlabel(_axis(fold, drawn[0]["sample"]), **look)
    for side in ("top", "right", "left"):
        axis.spines[side].set_visible(False)
    axis.tick_params(axis="y", length=0)
    return True
