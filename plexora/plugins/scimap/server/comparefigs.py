"""Compare groups' and Mixed model's plots in the page's words and at a readable size, on the page and in the file.

SCIMAP Pro draws both (`pl.compareGroups`): a forest, and the samples behind one feature. What changes here is how
they read: which way is which on the axis, dots large enough to see, a line at each group's median, percent for a
share. No number is changed. `spec["compare"]` (`describe`) carries the words; `resultpairs` has a pair's own.
"""
from __future__ import annotations

import re

from plexora.plugins.scimap.server import resultpairs

#: SCIMAP Pro's grey of a row that did not pass, too pale to see on its interval, and what is drawn instead.
PALE = "#d9d9d9"
QUIET = "#5b6470"
INTERVAL = "#aab2bf"
MEDIAN = "#1f2733"
FOREST_DOT, SAMPLE_DOT = 10, 11
#: Longest row name drawn whole: "Smooth muscle cell to Smooth muscle cell" and a little more.
ROW_CHARS = 44
#: A longer row name than this leaves the plot too narrow for the axis' words on one line.
ONE_LINE = 26
#: Half the width of a median's line, of a group's width.
HALF = 0.22


def describe(c, kind) -> dict:
    """`{kind, ends, baseline, value, share, zero, order}`: the two ends of the effect axis (`(less, more)`, None with three or more
    groups, where a row's group varies), and the samples axis: its title, whether it is a share, its zero line; and the
    features in the headline's order."""
    group = c.versus
    ends = None
    if group:
        low, high = resultpairs.ends(c.pairs) if c.what == "result" else \
            (("less", "more") if c.what == "composition" else ("lower", "higher"))
        ends = (f"← {low} in {short(group)}", f"{high} in {short(group)} →")
    out = {"kind": kind, "ends": ends, "baseline": short(c.baseline) if c.baseline else None, "share": c.what == "composition", "zero": None, "value": None,
           "order": [str(f) for f in c.features]}
    if c.what == "composition":
        out["value"] = "Share of cells"
    elif c.what == "expression":
        out["value"] = "Mean per sample"
    elif c.what == "result":
        out["value"], out["zero"] = resultpairs.value_axis(c.pairs, c.unit)
    return out


def short(name, most=24) -> str:
    name = str(name)
    return name if len(name) <= most else name[:most - 1].rstrip() + "…"


def effect_axis(title, compare, pairs=None, line=None) -> str | None:
    """The effect axis' title: SCIMAP Pro's, plain, between the two directions; with three or more groups, with the
    baseline every row is read against, on a line of its own when `line` (a break) is given."""
    ends, base = compare.get("ends"), compare.get("baseline")
    said = pairs["axis"] if pairs and pairs.get("axis") else str(title or "").replace("Shift, Hodges-Lehmann",
                                                                                     "Difference")
    if not said or (pairs and pairs.get("axis") and ends):
        return said or None
    if ends:
        return f"{ends[0]}    {said}    {ends[1]}"
    if not base:
        return said
    if line:
        return f"{said}{line}{'from' if 'ifference' in said else 'against'} {base}"
    return said.replace("ifference", f"ifference from {base}", 1) if "ifference" in said else \
        said.replace(" (95% CI)", f", against {base} (95% CI)") if " (95% CI)" in said else f"{said}, against {base}"


def _two_lines(title, ends) -> str:
    """The two directions on one line and what is measured under them."""
    return f"{ends[0]}        {ends[1]}<br>{title[len(ends[0]):-len(ends[1])].strip()}" \
        if title.startswith(ends[0]) and title.endswith(ends[1]) else title


def _volcano_axis(compare, pairs):
    ends = compare.get("ends")
    if not ends:
        return None
    if pairs and pairs.get("axis"):
        return pairs["axis"].replace(" (95% CI)", "")
    return f"{ends[0]}    {'Log2 share ratio' if compare['share'] else 'Difference'}    {ends[1]}"


def _text(axis):
    title = (axis or {}).get("title")
    return title.get("text") if isinstance(title, dict) else title


# -- the page ----------------------------------------------------------------


def restyle(data, layout, spec) -> None:
    """The page's figure, after `figures.restyle` gave it the page's look."""
    compare = spec["compare"]
    if compare["kind"] == "forest":
        _forest(data, layout, compare, spec.get("pairs"))
    elif compare["kind"] == "samples":
        _samples(data, layout, compare)
    elif compare["kind"] == "groups":
        _groups(data, layout, compare, spec.get("pairs"))
    elif compare["kind"] == "volcano":
        _put(layout, "xaxis", _volcano_axis(compare, spec.get("pairs")))
        if "pval_adj" in str(_text(layout.get("yaxis"))):
            _put(layout, "yaxis", "−log10 adjusted p")


def _put(layout, name, text) -> None:
    axis = layout.setdefault(name, {})
    if text:
        axis["title"] = {**(axis["title"] if isinstance(axis.get("title"), dict) else {}), "text": text}


def _forest(data, layout, compare, pairs) -> None:
    from plexora.plugins.scimap.server import figures

    given, rows, said = _text(layout.get("xaxis")), [], {}
    for trace in data:
        marker = trace.get("marker") or {}
        if trace.get("type") != "scatter" or not trace.get("error_x"):
            continue
        color = marker.get("color")
        if isinstance(color, list):
            color = [QUIET if str(v).lower() == PALE else v for v in color]
        trace["marker"] = {**marker, "size": FOREST_DOT, "color": color}
        trace["error_x"] = {**trace["error_x"], "color": INTERVAL, "thickness": 1.6, "width": 3}
        names = [str(v) for v in figures._decode(trace.get("y"))]  # noqa: SLF001
        arms = _arms(trace)
        if arms:
            # Three or more groups: a row is one feature in one group, and its name says which.
            said.update({f"{n} in {a}": (n, a) for n, a in zip(names, arms)})
            names = [f"{n} in {a}" for n, a in zip(names, arms)]
            trace["y"] = names
        rows += [v for v in names if v not in rows]
    narrow = max((len(r) for r in rows), default=0) > ONE_LINE
    title = effect_axis(given, compare, pairs, line="<br>" if narrow else None)
    if title and compare.get("ends") and narrow:
        title = _two_lines(title, compare["ends"])
    _put(layout, "xaxis", title)
    # SCIMAP Pro leaves pairs of one p in the file's order; the headline's order puts the largest first.
    rank = {name: i for i, name in enumerate(compare.get("order") or [])}
    if pairs and rank:
        rows.sort(key=lambda r: rank.get(said[r][0] if r in said else r, len(rank)))
    if rows and len(rows) <= figures.TICKS_ALL:
        # Names, never numbers: neighborhoods 0 to 7 were put on a number line, in that order and every other one
        # unlabelled, whatever their rank.
        layout["yaxis"] = {**(layout.get("yaxis") or {}), "type": "category", "categoryorder": "array",
                           "categoryarray": rows, "tickmode": "array", "tickvals": rows,
                           "ticktext": [f"{short(said[v][0], ROW_CHARS)}  <span style='color:#6b7689'>"
                                        f"{short(said[v][1])}</span>" if v in said else short(v, ROW_CHARS)
                                        for v in rows]}
        layout["height"] = int(max(200, min(900, 24 * len(rows) + 76)))


def _arms(trace) -> list:
    """The group each point of a forest is of, from the hover SCIMAP Pro gives it with three or more groups
    ("comparison: C", or "effect between: C vs A")."""
    found = re.search(r"(comparison|effect between): %\{customdata\[(\d+)\]\}", str(trace.get("hovertemplate")))
    rows = trace.get("customdata")
    if not found or not isinstance(rows, list):
        return []
    said = [str(row[int(found.group(2))]) for row in rows]
    return [v.rsplit(" vs ", 1)[0] for v in said] if found.group(1) != "comparison" else said


def _effect_name(compare, pairs, line) -> str:
    """What a By group square is colored by, over two lines: beside a few rows one long line ran off the plot."""
    if pairs and pairs.get("axis"):
        return effect_axis("", compare, {"axis": pairs["axis"].replace(" (95% CI)", "")}, line)
    return effect_axis("Log2 share ratio" if compare["share"] else "Difference", compare, None, line)


def _groups(data, layout, compare, pairs) -> None:
    """By group: whole row names with their star, the color bar and the key in the page's words."""
    from plexora.plugins.scimap.server import figures

    main = next((t for t in data if t.get("type") == "heatmap" and t.get("hovertemplate")), None)
    if main is None:
        return
    rows, columns = ([str(v) for v in figures._decode(main.get(k))] for k in ("y", "x"))  # noqa: SLF001
    for axis, names, most in (("yaxis", rows, ROW_CHARS), ("xaxis", columns, 34)):
        layout[axis] = {**(layout.get(axis) or {}), "type": "category", "tickmode": "array", "tickvals": names,
                        "ticktext": [short(v[:-2], most) + " *" if v.endswith(" *") else short(v, most)
                                     for v in names]}
    bar = main.setdefault("colorbar", {})
    bar["title"] = {**(bar["title"] if isinstance(bar.get("title"), dict) else {}),
                    "text": _effect_name(compare, pairs, "<br>"), "side": "right"}
    for trace in data:
        if trace.get("name"):
            trace["name"] = _plain_key(str(trace["name"]))
    layout["legend"] = {**(layout.get("legend") or {}), "orientation": "h", "x": 0, "xanchor": "left", "y": 1.0,
                        "yanchor": "bottom"}
    # Tall enough for the color bar's title beside a few rows.
    layout["height"] = max(int(layout.get("height") or 0), 300)


def _plain_key(text) -> str:
    """The key's FDR as the page says it everywhere else."""
    return re.sub(r"^FDR\b", "Adjusted p", text)


def _samples(data, layout, compare) -> None:
    import numpy as np

    from plexora.plugins.scimap.server import figures

    shapes = list(layout.get("shapes") or [])
    names, labels = [], []
    for trace in data:
        if trace.get("type") != "box":
            continue
        group = str(trace.get("name"))
        values = np.asarray(figures._decode(trace.get("y")), dtype=float)  # noqa: SLF001
        values = values[np.isfinite(values)]
        trace["marker"] = {**(trace.get("marker") or {}), "size": SAMPLE_DOT, "opacity": 0.85,
                           "line": {"color": "#ffffff", "width": 1}}
        trace.update(showlegend=False, jitter=0.35, pointpos=0)
        trace["hovertemplate"] = "<b>%{text}</b><br>" + ("%{y:.1%}" if compare["share"] else "%{y:.3g}") \
            + "<extra></extra>"
        names.append(group)
        labels.append(f"{short(group)}<br>n = {len(values)}")
        if len(values):
            middle = float(np.median(values))
            shapes.append({"type": "line", "xref": "x", "yref": "y", "x0": group, "x1": group, "y0": middle,
                           "y1": middle, "x0shift": -HALF, "x1shift": HALF, "line": {"color": MEDIAN, "width": 2.5}})
    if not names:
        return
    if compare.get("zero"):
        shapes.append({"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": 0, "y1": 0,
                       "layer": "below", "line": {"color": "#8a93a1", "width": 1, "dash": "dash"}})
        layout["annotations"] = [*(layout.get("annotations") or []), {
            "text": compare["zero"], "xref": "paper", "yref": "y", "x": 1, "y": 0, "xanchor": "right",
            "yanchor": "bottom", "showarrow": False, "font": {"size": 11, "color": "#6b7689"}}]
    layout["shapes"] = shapes
    layout["showlegend"] = False
    layout["height"] = min(int(layout.get("height") or 420), 400)
    layout["xaxis"] = {**(layout.get("xaxis") or {}), "type": "category", "categoryorder": "array",
                       "categoryarray": names, "tickmode": "array", "tickvals": names, "ticktext": labels,
                       "tickangle": "auto", "showgrid": False}
    _put(layout, "yaxis", compare.get("value"))
    layout["yaxis"]["zeroline"] = False
    if compare["share"] or compare.get("zero"):
        layout["yaxis"]["rangemode"] = "tozero"
    if compare["share"]:
        layout["yaxis"]["tickformat"] = ".2~%"


# -- the download ------------------------------------------------------------


def download(figure, spec) -> bool:
    """SCIMAP Pro's static figure the same way. `compare["rows"]`: a forest's features in the order drawn, whole."""
    compare = spec["compare"]
    axes = [a for a in figure.axes if a.get_visible()]
    if compare["kind"] == "groups":
        _groups_file(figure, axes, compare, spec.get("pairs"))
    elif compare["kind"] == "forest":
        _forest_file(figure, axes, compare, spec.get("pairs"))
    elif compare["kind"] == "samples":
        for axis in axes:
            _samples_file(axis, compare)
    elif compare["kind"] == "volcano":
        for axis in axes:
            said = _volcano_axis(compare, spec.get("pairs"))
            if said and axis.get_xlabel():
                axis.set_xlabel(said)
            if "pval_adj" in axis.get_ylabel():
                axis.set_ylabel("−log10 adjusted p")
    from matplotlib.colors import to_hex
    from matplotlib.text import Text

    for artist in figure.findobj(Text):  # "n = 12 images", in the same pale grey
        if artist.get_text() and to_hex(artist.get_color()) == PALE:
            artist.set_color(QUIET)
    return True


def _forest_file(figure, axes, compare, pairs) -> None:
    from matplotlib.collections import LineCollection, PathCollection
    from matplotlib.colors import to_hex

    left = list(compare.get("rows") or [])
    grown = 0.0
    for axis in axes:
        if axis.get_xlabel():
            axis.set_xlabel(effect_axis(axis.get_xlabel(), compare, pairs))
        for artist in axis.collections:
            if isinstance(artist, PathCollection):
                artist.set_sizes([26.0])
                for get, put in ((artist.get_facecolors, artist.set_facecolor),
                                 (artist.get_edgecolors, artist.set_edgecolor)):
                    colors = get()
                    if len(colors):
                        put([QUIET if to_hex(v) == PALE else v for v in colors])
            elif isinstance(artist, LineCollection):
                artist.set_color(INTERVAL)
        count = len(axis.get_yticks())
        here, left = left[:count], left[count:]
        grown = max(grown, _name_rows(axis, here, pairs))
    _widen(figure, grown)


def _name_rows(axis, rows, pairs) -> float:
    """An axis' rows named whole, a star after the name kept; the inches the longer names take."""
    labels, ticks = axis.get_yticklabels(), list(axis.get_yticks())
    if not rows or len(rows) != len(ticks) or len(labels) != len(ticks):
        return 0.0
    said = [short(resultpairs.name(r, pairs) if pairs else r, ROW_CHARS)
            + (" *" if label.get_text().endswith("*") else "") for r, label in zip(rows, labels)]
    size = labels[0].get_fontsize()
    longest = max((len(t.get_text()) for t in labels), default=0)
    axis.set_yticks(ticks, said)
    for label in axis.get_yticklabels():
        label.set_fontsize(size)
    return (max(map(len, said)) - longest) * size * 0.5 / 72


def _widen(figure, inches) -> None:
    """The plot keeps its width: the figure grows by what the whole names take."""
    if inches > 0:
        width, height = figure.get_size_inches()
        figure.set_size_inches((width + inches, height), forward=False)


def _groups_file(figure, axes, compare, pairs) -> None:
    rows = compare.get("rows") or []
    main = next((a for a in axes if a.images and len(a.get_yticks()) == len(rows)), None)
    if main is None:
        return
    for axis in axes:
        if axis is not main and axis.get_ylabel():
            axis.set_ylabel(_effect_name(compare, pairs, "\n"))
    for legend in figure.legends:
        for text in legend.get_texts():
            text.set_text(_plain_key(text.get_text()))
    _widen(figure, _name_rows(main, rows, pairs))


def _samples_file(axis, compare) -> None:
    from matplotlib.collections import PathCollection
    from matplotlib.ticker import FuncFormatter

    for artist in axis.collections:
        if isinstance(artist, PathCollection):
            artist.set_sizes([34.0])
            artist.set_edgecolor("white")
            artist.set_linewidth(0.5)
    for box in axis.patches:
        box.set_visible(False)
    for line in axis.lines:
        x, y = list(line.get_xdata()), list(line.get_ydata())
        # A box plot's median is the one line as wide as its box; its whiskers are upright, its caps half as wide.
        if len(x) == 2 and y[0] == y[1] and abs(x[1] - x[0]) > 0.4:
            line.set(color=MEDIAN, linewidth=1.8, zorder=4)
        else:
            line.set_visible(False)
    if compare.get("value"):
        axis.set_ylabel(compare["value"])
    if compare["share"]:
        axis.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: f"{100 * v:.3g}%"))
    if compare["share"] or compare.get("zero"):
        low, high = axis.get_ylim()
        room = 0.05 * (high - low)
        axis.set_ylim(min(low, -room if compare.get("zero") else 0.0), max(high, room))
    if compare.get("zero"):
        axis.axhline(0, color="#8a93a1", linewidth=0.7, linestyle="--", zorder=1)
        axis.annotate(compare["zero"], (1, 0), xycoords=("axes fraction", "data"), xytext=(-2, 2),
                      textcoords="offset points", ha="right", va="bottom", fontsize=6, color="#6b7689")
