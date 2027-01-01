"""Compare groups' and Mixed model's plots in the page's words and at a readable size, on the page and in the file.

SCIMAP Pro draws both (`pl.compareGroups`): a forest, and the samples behind one feature. What changes here is how
they read: which way is which on the axis, dots large enough to see, a line at each group's median, percent for a
share, and the adjusted p of each test as Abundance writes it: over a bracket, beside a row, in a square. No number is
changed. `spec["compare"]` (`describe`) carries the words; `resultpairs` has a pair's own.
"""
from __future__ import annotations

import re

from plexora.plugins.scimap.server import resultpairs

#: SCIMAP Pro's grey of a row that did not pass, too pale to see on its interval, and what is drawn instead.
PALE = "#d9d9d9"
QUIET = "#5b6470"
INTERVAL = "#aab2bf"
MEDIAN = "#1f2733"
JOIN = "#c3cad4"
CLEAR = "rgba(0,0,0,0)"
FOREST_DOT, SAMPLE_DOT = 10, 11


def volcano_dot(n) -> float:
    """A volcano's dot, px: as large as a forest's with a panel's few rows, smaller once hundreds would touch."""
    return FOREST_DOT if n <= 60 else max(4.0, FOREST_DOT * (60 / n) ** 0.35)


#: Longest row name drawn whole: "Smooth muscle cell to Smooth muscle cell" and a little more.
ROW_CHARS = 44
#: A longer row name than this leaves the plot too narrow for the axis' words on one line.
ONE_LINE = 26
#: Half the width of a median's line, of a group's width.
HALF = 0.22
#: A p below ALPHA, and one that is not.
ALPHA, PASSES, NOT = 0.05, "#1d2939", "#667085"
#: Up to this many groups against a baseline, a bracket each; more, and each p stands over its own group.
MAX_BRACKETS = 3
#: Every pair tested: a bracket each up to this many groups, past it the pairs that differ (as Abundance), and none
#: once more than MAX_PAIR_BRACKETS of them do.
ALL_PAIRS, MAX_PAIR_BRACKETS = 3, 6
#: Leave one out: a difference that changes direction, amber.
TURNS = "#b45309"
#: By group writes each p in its square up to this many groups; more, and a dot marks the ones that pass.
MAX_WRITTEN = 6
#: The narrowest square of a file a p is written in, pt.
WRITTEN_PT = 18
#: The maths letters nearest the figure's own font.
MATH = "stixsans"
#: By group's group names stand over the squares past this many rows: under them they were off the screen.
NAMES_ON_TOP = 18
#: The room of the forest's p column and of By group's, px.
P_COLUMN = 58


def describe(c, kind, feature=None) -> dict:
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
    tests = getattr(c, "tests", None)
    out["tested"] = not getattr(c, "hand", False)
    if (tests or {}).get("level") is not None:
        out["level"] = tests["level"]
    if tests and kind == "samples":
        rows = tests["rows"]
        name = str(feature) if feature is not None else next(iter(c.pair_keys or c.features), None)
        out["tests"] = {**tests, "rows": None, "by": rows.get(name) or {},
                        "pairs": (tests.get("pairs") or {}).get(name) or []}
    elif tests and kind == "groups":
        out["tests"] = tests
    if kind == "pairs":
        # A row is one pair, "B vs A": which way is which is said of its first group.
        low, high = resultpairs.ends(c.pairs) if c.what == "result" else \
            (("less", "more") if c.what == "composition" else ("lower", "higher"))
        out.update(ends=(f"← {low} in the first group", f"{high} in the first group →"), baseline=None, order=[])
    if kind == "left_out":
        out["unit"], out["flips"] = c.left_out["unit"], c.left_out["flips"]
    if c.what == "composition":
        out["value"] = "Share of cells"
        if c.tool == "mixed_model":
            # What it models is the share itself, never a ratio: "5%" on the axis, as the headline's "5 points".
            out["points"] = kind != "samples"
            out["measured"] = "Difference in share (95% CI)"
    elif c.what == "expression":
        out["value"] = f"Mean per {c.counted}"
    elif c.what == "result":
        out["value"], out["zero"] = resultpairs.value_axis(c.pairs, c.length_unit)
        # A share of cells reads as a percentage on the samples' axis; the difference stays a difference.
        out["share"] = kind == "samples" and resultpairs.is_share(c.pairs)
        # So does the axis its difference is read on: 0.2 is "20%", as the headline's "20 points".
        out["points"] = kind != "samples" and resultpairs.is_share(c.pairs)
    if kind == "samples" and getattr(c, "paired_in", None) and c.path:
        from plexora.plugins.scimap.server import headlines, results

        name = str(feature) if feature is not None else next(iter(c.features), None)
        out["value"] = headlines.without_place(name, {"groupBy": c.by})
        out["paired"] = results.paired_values(c.path, c.label, name)
    out["ratio"] = c.what == "composition" and c.tool != "mixed_model"
    if c.tool == "mixed_model" and kind == "samples" and c.path and c.nested and c.by:
        from plexora.plugins.scimap.server import results

        # Which patient each image is of: the images of one stand on one line.
        feature = feature if feature is not None else next(iter(c.pair_keys or c.features), None)
        rows = results.nested_values(c.path, c.label, c.image, feature, c.nested, c.by)
        out["nest"] = {"rows": rows, "unit": _patient_word(c.nested)} if rows else None
    return out


def _patient_word(column) -> str:
    from plexora.plugins.scimap.server import headlines

    word = headlines._replicate_word(column, "image")[0]  # noqa: SLF001
    return "patient" if word.startswith("value of ") else word


def short(name, most=24) -> str:
    name = str(name)
    return name if len(name) <= most else name[:most - 1].rstrip() + "…"


def interval_words(text, compare):
    """`text` with the interval called by the coverage it reached: "(97% CI)" where the test of 5 against 6 samples
    reaches 97%, "(CI)" where the rows differ. The step's own sentence says the same (`headlines`)."""
    level = (compare or {}).get("level")
    if level in (None, 95) or not isinstance(text, str):
        return text
    return text.replace("95% CI", f"{level}% CI" if level else "CI")


def effect_axis(title, compare, pairs=None, line=None) -> str | None:
    return interval_words(_effect_axis(title, compare, pairs, line), compare)


def _effect_axis(title, compare, pairs=None, line=None) -> str | None:
    """The effect axis' title: SCIMAP Pro's, plain, between the two directions; with three or more groups, with the
    baseline every row is read against, on a line of its own when `line` (a break) is given."""
    ends, base = compare.get("ends"), compare.get("baseline")
    title = compare.get("measured") or title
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


# -- the adjusted p ----------------------------------------------------------


def p_said(p) -> str:
    """The p in few digits, never rounded onto the other side of 0.05: 0.0035, 0.046, 0.65, < 0.0001."""
    from plexora.plugins.scimap.server import headlines

    if p is None or not 0.01 <= p < 0.1:
        return headlines.p_text(p)
    said = f"{p:.3f}"
    return (said if (float(said) < ALPHA) == (p < ALPHA) else f"{p:.5f}").rstrip("0")


def p_label(p, file=False, adjusted=True) -> str:
    said = p_said(p)
    name = (r"$\mathit{p}_{\mathrm{adj}}$" if file else "<i>p</i><sub>adj</sub>") if adjusted else \
        r"$\mathit{p}$" if file else "<i>p</i>"
    if not file:
        said = said.replace("<", "&lt;")
    return f"{name} {said}" if p_said(p).startswith("<") else f"{name} = {said}"


def _low(p) -> bool:
    return p is not None and p < ALPHA


def tested_pairs(tests, groups) -> dict:
    """What a Samples plot of these `groups` says of its test: `brackets`, `[(from, to, level, p)]` by the groups'
    places, the short ones lowest; `over`, `{place: p}`, with too many for brackets; `all`, one test's p; `differ`,
    `(how many, of how many)` pairs, when only those that differ have a bracket."""
    out = {"brackets": [], "over": {}, "all": None, "differ": None}
    by, spots = (tests or {}).get("by") or {}, {str(g): i for i, g in enumerate(groups)}
    if not by or len(groups) < 2:
        return out
    if len(groups) == 2:
        p = next(iter(by.values()))
        return {**out, "brackets": [(0, 1, 0, p)]} if p is not None else out
    if tests.get("omnibus"):
        out["all"] = next(iter(by.values()))
        every = [(spots[a], spots[b], p) for a, b, p, *_ in tests.get("pairs") or ()
                 if a in spots and b in spots and p is not None]
        shown = every
        if len(groups) > ALL_PAIRS and every:
            shown = [v for v in every if _low(v[2])]
            out["differ"] = (len(shown), len(every))
        return {**out, "brackets": _placed(shown) if len(shown) <= MAX_PAIR_BRACKETS else []}
    base = spots.get(str(tests.get("baseline")))
    pairs = {spots[g]: p for g, p in by.items() if g in spots and p is not None and spots[g] != base}
    if base is None or len(pairs) > MAX_BRACKETS:
        return {**out, "over": pairs}
    return {**out, "brackets": _placed([(base, place, p) for place, p in pairs.items()])}


def _placed(pairs) -> list:
    """`[(from, to, level, p)]`: each bracket on the lowest level where it meets no other, the short ones first."""
    out = []
    for low, high, p in sorted(((*sorted((a, b)), p) for a, b, p in pairs), key=lambda v: (v[1] - v[0], v[0])):
        level = 0
        while any(at == level and low < b and a < high for a, b, at, _p in out):
            level += 1
        out.append((low, high, level, p))
    return out


def _of_all(drawn, groups) -> str | None:
    """What the pairs left without a bracket would have said: "3 of 10 pairs differ"."""
    if not drawn["differ"]:
        return None
    n, of = drawn["differ"]
    return f"{n} of {of} pairs differ" if n else f"none of {of} pairs differs"


def _from_zero(values) -> bool:
    """Whether a Samples plot's axis starts at 0: a count or a length whose values run from near it (23 to 350 per
    mm²), where an axis cut above 0 would overstate the difference. Marker means on a log scale keep their own span."""
    return bool(values) and 0 <= min(values) < 0.5 * max(values)


def _roof(low, high, drawn) -> dict:
    """Where a Samples plot's brackets stand over its values: `{base, step, tick, top, bottom}` in the axis' units."""
    span = (high - low) or abs(high) or 1.0
    levels = max([b[2] + 1 for b in drawn["brackets"]] or [1 if drawn["over"] else 0])
    base, step = high + 0.08 * span, 0.13 * span
    return {"base": base, "step": step, "tick": 0.022 * span, "bottom": low - 0.05 * span,
            "top": base + levels * step if levels else high + 0.06 * span}


# -- the page ----------------------------------------------------------------


def restyle(data, layout, spec) -> None:
    """The page's figure, after `figures.restyle` gave it the page's look."""
    compare = spec["compare"]
    if compare["kind"] in ("forest", "pairs"):
        _forest(data, layout, compare, spec.get("pairs"))
    elif compare["kind"] == "left_out":
        _left_out(data, layout, compare, spec.get("pairs"))
    elif compare["kind"] == "samples":
        _samples(data, layout, compare)
    elif compare["kind"] == "groups":
        _groups(data, layout, compare, spec.get("pairs"))
    elif compare["kind"] == "volcano":
        _put(layout, "xaxis", _volcano_axis(compare, spec.get("pairs")))
        if "pval_adj" in str(_text(layout.get("yaxis"))):
            _put(layout, "yaxis", "−log10 adjusted p")
        if compare.get("points"):
            _percent(layout.setdefault("xaxis", {}))
        dots = [t for t in data if str(t.get("type", "")).startswith("scatter") and "markers" in str(t.get("mode", ""))]
        size = volcano_dot(sum(len(_values(t.get("x"))) for t in dots))
        for trace in dots:
            trace["marker"] = {**(trace.get("marker") or {}), "size": size, "opacity": 0.9}
        axis = layout.setdefault("yaxis", {})
        if isinstance(axis.get("range"), list) and axis["range"][0] == 0:
            axis["range"] = [-0.02 * axis["range"][1], axis["range"][1]]  # a p of 1 sits on the axis: its dot is whole


def _values(values) -> list:
    from plexora.plugins.scimap.server import figures

    return list(figures._decode(values)) if values is not None else []  # noqa: SLF001


def _percent(axis) -> None:
    axis["tickformat"] = ".2~%"  # 0.2%, not 0%, on a short axis; no trailing zeros on a long one


def _put(layout, name, text) -> None:
    axis = layout.setdefault(name, {})
    if text:
        axis["title"] = {**(axis["title"] if isinstance(axis.get("title"), dict) else {}), "text": text}


def _forest(data, layout, compare, pairs) -> None:
    from plexora.plugins.scimap.server import figures

    given, rows, said, beside, empty = _text(layout.get("xaxis")), [], {}, [], {}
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
            # Three or more groups, or a test in each level of a column: a row's name says which it is.
            said.update({f"{n} in {a}": (n, a) for n, a in zip(names, arms)})
            names = [f"{n} in {a}" for n, a in zip(names, arms)]
            trace["y"] = names
        if compare.get("measured"):
            _hovered_points(trace)
        if trace.get("hovertemplate"):
            trace["hovertemplate"] = interval_words(trace["hovertemplate"], compare)
        beside += zip(names, _hovered_p(trace))
        for name, at in zip(names, _values(trace.get("x"))):
            empty[name] = empty.get(name, True) and (at is None or at != at)
        rows += [v for v in names if v not in rows]
    narrow = max((len(r) for r in rows), default=0) > ONE_LINE
    title = effect_axis(given, compare, pairs, line="<br>" if narrow else None)
    if title and compare.get("ends") and narrow:
        title = _two_lines(title, compare["ends"])
    _put(layout, "xaxis", title)
    if compare.get("points"):
        _percent(layout["xaxis"])
    # SCIMAP Pro leaves pairs of one p in the file's order; the headline's order puts the largest first.
    rank = {name: i for i, name in enumerate(compare.get("order") or [])}
    if rank and (pairs or compare["kind"] == "left_out"):
        rows.sort(key=lambda r: rank.get(said[r][0] if r in said else r, len(rank)))
    if rows and len(rows) <= figures.TICKS_ALL:
        # Names, never numbers: neighborhoods 0 to 7 were put on a number line, in that order and every other one
        # unlabelled, whatever their rank.
        layout["yaxis"] = {**(layout.get("yaxis") or {}), "type": "category", "categoryorder": "array",
                           "categoryarray": rows, "tickmode": "array", "tickvals": rows,
                           "ticktext": [f"{short(said[v][0], ROW_CHARS)}  <span style='color:#6b7689'>"
                                        f"{short(said[v][1])}</span>" if v in said else
                                        pair_said(v) if compare["kind"] == "pairs" else short(v, ROW_CHARS)
                                        for v in rows]}
        layout["height"] = int(max(200, min(900, 24 * len(rows) + 76)))
    if compare.get("tested") and beside and len(dict(beside)) == len(beside):
        # By its place, never its name: plotly reads the name "4" as the fifth row.
        _p_column(layout, [(rows.index(row), p) for row, p in beside])
    # A row with no dot says why, as SCIMAP Pro's own file does.
    none = "no ratio" if compare.get("ratio", True) else "no difference"
    layout["annotations"] = [*(layout.get("annotations") or []), *(
        {"text": none, "xref": "x", "x": 0, "yref": "y", "y": rows.index(name), "showarrow": False,
         "bgcolor": "#ffffff", "font": {"size": 11, "color": NOT}} for name, bare in empty.items() if bare)]


def pair_said(row) -> str:
    """A row of Pairs of groups, "B vs A", each group's name cut on its own."""
    return " vs ".join(short(v) for v in str(row).split(" vs ")) if str(row).count(" vs ") == 1 else short(row, 52)


def _left_out(data, layout, compare, pairs) -> None:
    """Leave one out: the difference with every sample, the range it moves over without any one, and beside each row
    the sample it moves most without. No p column: a range is not a test."""
    from plexora.plugins.scimap.server import figures

    def dots():
        return [t for t in data if t.get("type") == "scatter" and t.get("error_x")]
    # Read before the forest's own look, which draws SCIMAP Pro's grey in the page's ink.
    flipped = {id(t): _turns(t.get("marker") or {}) for t in dots()}
    _forest(data, layout, {**compare, "tested": False}, pairs)
    beside = {}
    for trace in dots():
        found = re.search(r"that matters most: %\{customdata\[(\d+)\]\}", str(trace.get("hovertemplate")))
        if found and isinstance(trace.get("customdata"), list):
            names = [str(v) for v in figures._decode(trace.get("y"))]  # noqa: SLF001
            beside.update(zip(names, (str(row[int(found.group(1))]) for row in trace["customdata"])))
    rows, turned = (layout.get("yaxis") or {}).get("categoryarray") or [], False
    for trace in dots():
        marker, flips = trace.get("marker") or {}, flipped.get(id(trace), False)
        n = len(trace["y"]) if isinstance(trace.get("y"), list) else len(rows)
        flips = flips if isinstance(flips, list) else [flips] * n
        trace["marker"] = {**marker, "color": [TURNS if f else QUIET for f in flips]}
        trace["showlegend"] = False
        turned = turned or any(flips)
    title = _range_axis(compare, pairs)
    _put(layout, "xaxis", _two_lines(title, compare["ends"]) if compare.get("ends") else title)
    layout["showlegend"] = False
    if beside:
        _side_column(layout, "Moves most<br>without", [(rows.index(row), short(v, 14), QUIET) for row, v in beside.items()
                                                       if row in rows],
                     room=max([84] + [7 * min(14, len(v)) + 18 for v in beside.values()]))
        layout["margin"]["t"] = max(36, layout["margin"].get("t") or 0)
    if turned:
        layout["annotations"] = [*(layout.get("annotations") or []), {
            "text": f"<span style='color:{TURNS}'>●</span> changes direction", "xref": "paper", "yref": "paper", "x": 0,
            "y": 1, "xanchor": "left", "yanchor": "bottom", "showarrow": False, "font": {"size": 11, "color": NOT}}]
    elif compare.get("flips") and rows:
        # The title counts every difference; the plot shows the surest, which may all hold.
        layout["annotations"] = [*(layout.get("annotations") or []), {
            "text": f"The {len(rows)} surest keep their direction", "xref": "paper", "yref": "paper", "x": 0, "y": 1,
            "xanchor": "left", "yanchor": "bottom", "showarrow": False, "font": {"size": 11, "color": NOT}}]


def _turns(marker):
    """Which of SCIMAP Pro's dots are the grey of a difference that changes direction."""
    grey = {"#bfbfbf", "#cccccc", "#c0c0c0", PALE}
    color = marker.get("color")
    return [str(v).lower() in grey for v in color] if isinstance(color, list) else str(color).lower() in grey


def _range_axis(compare, pairs) -> str:
    """Leave one out's axis: what a dot is, and that its bar is a range, never an interval."""
    if pairs and pairs.get("axis"):
        said = pairs["axis"]
        what = "(95% CI)"
        return said.replace(what, f"(bar: without any one {compare['unit']})") if what in said else said
    said = f"{'Log2 share ratio' if compare['share'] else 'Difference'} (bar: without any one {compare['unit']})"
    if compare.get("ends"):
        return f"{compare['ends'][0]}    {said}    {compare['ends'][1]}"
    return said


def _hovered_points(trace) -> None:
    """The hover's difference and its interval in points of share, as the headline and the axis have them."""
    template, rows = str(trace.get("hovertemplate")), trace.get("customdata")
    if not isinstance(rows, list):
        return
    for name in ("Effect", "95% CI"):
        found = re.search(re.escape(name) + r": %\{customdata\[(\d+)\]\}", template)
        if found:
            at = int(found.group(1))
            for row in rows:
                row[at] = re.sub(r"-?\d+(\.\d+)?(e-?\d+)?", lambda m: f"{100 * float(m.group(0)):.1f}", str(row[at]))
    trace["hovertemplate"] = template.replace("Effect:", "Difference (points):")


def _hovered_p(trace) -> list:
    """The adjusted p of each point, from the hover SCIMAP Pro gives it; the hover then says it as the page does."""
    template = str(trace.get("hovertemplate"))
    found, rows = re.search(r"FDR[^:<]*: %\{customdata\[(\d+)\]\}", template), trace.get("customdata")
    trace["hovertemplate"] = re.sub(r"\bFDR\b", "Adjusted p", template)
    if not found or not isinstance(rows, list):
        return []

    def number(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    at = int(found.group(1))
    return [[number(v[at]) for v in row] if row and isinstance(row[0], list) else number(row[at]) for row in rows]


def _p_column(layout, beside) -> None:
    """Each row's adjusted p at the right of the plot, under one heading. `beside`: `(place, p)`."""
    _side_column(layout, "<i>p</i><sub>adj</sub>", [(row, _plain(p), PASSES if _low(p) else NOT) for row, p in beside],
                 room=P_COLUMN)


def _side_column(layout, heading, rows, room) -> None:
    """A column at the right of the plot: `(place, text, color)` a row, under one heading."""
    side = {"xref": "paper", "x": 1, "xanchor": "left", "xshift": 10, "showarrow": False, "align": "left"}
    notes = list(layout.get("annotations") or [])
    notes.append({**side, "text": heading, "yref": "paper", "y": 1, "yanchor": "bottom",
                  "font": {"size": 11, "color": NOT}})
    notes += [{**side, "text": text, "yref": "y", "y": row, "yanchor": "middle", "font": {"size": 11, "color": color}}
              for row, text, color in rows]
    layout["annotations"] = notes
    margin = layout.get("margin") or {}
    layout["margin"] = {**margin, "r": max(room, margin.get("r") or 0), "t": max(20, margin.get("t") or 0)}
    layout["height"] = int(layout.get("height") or 0) + 14 if layout.get("height") else None


def _arms(trace) -> list:
    """What each point of a forest is of besides its feature, from the hover SCIMAP Pro gives it: its group with
    three or more ("comparison: C", or "effect between: C vs A"), its level when each was tested on its own."""
    template, rows = str(trace.get("hovertemplate")), trace.get("customdata")
    if not isinstance(rows, list):
        return []
    parts = []
    for name in ("comparison", "effect between", "stratum"):
        found = re.search(name + r": %\{customdata\[(\d+)\]\}", template)
        if found and not (name == "effect between" and parts):
            said = [str(row[int(found.group(1))]) for row in rows]
            parts.append([v.rsplit(" vs ", 1)[0] for v in said] if name == "effect between" else said)
    return [" · ".join(v) for v in zip(*parts)]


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
    on_top = len(rows) > NAMES_ON_TOP
    if on_top:
        layout["xaxis"]["side"] = "top"
    bar = main.setdefault("colorbar", {})
    bar["title"] = {**(bar["title"] if isinstance(bar.get("title"), dict) else {}),
                    "text": _effect_name(compare, pairs, "<br>"), "side": "right"}
    if compare.get("points"):
        _percent(bar)
    for trace in data:
        if trace.get("name"):
            trace["name"] = _plain_key(str(trace["name"]))
    layout["legend"] = {**(layout.get("legend") or {}), "orientation": "h", "x": 0, "xanchor": "left", "y": 1.0,
                        "yanchor": "bottom"}
    # Tall enough for the color bar's title beside a few rows.
    layout["height"] = max(int(layout.get("height") or 0), 300)
    ps, tests = _hovered_p(main), compare.get("tests")
    if not tests or not ps:
        return
    if tests["omnibus"]:
        # One test a row: its p beside the row, and no star to look up.
        layout["yaxis"]["ticktext"] = [v[:-2] if v.endswith(" *") else v for v in layout["yaxis"]["ticktext"]]
        _p_column(layout, [(i, next((p for p in line if p is not None), None)) for i, line in enumerate(ps)])
        bar["xpad"] = P_COLUMN
        layout["margin"]["r"] = 6
        data[:] = [t for t in data if t is main or not _is_key(t)]
    elif len(columns) <= MAX_WRITTEN:
        main["text"] = [["" if p is None else f"<b>{_plain(p)}</b>" if _low(p) else _plain(p) for p in line]
                        for line in ps]
        main["texttemplate"], main["textfont"] = "%{text}", {"size": 11}
        data[:] = [t for t in data if t is main or not _is_key(t)]
        layout["annotations"] = [*(layout.get("annotations") or []), {
            "text": f"In each square: <i>p</i><sub>adj</sub> against {compare.get('baseline')}, <b>bold</b> below {ALPHA:g}",
            # Over the squares, or under them where the groups' names are on top.
            "xref": "paper", "yref": "paper", "x": 0, "y": 0 if on_top else 1, "xanchor": "left",
            "yanchor": "top" if on_top else "bottom", "yshift": -4 if on_top else 0,
            "showarrow": False, "font": {"size": 11, "color": NOT}}]
        margin = layout.get("margin") or {}
        layout["margin"] = {**margin, "b": max(int(margin.get("b") or 0), 26)} if on_top else {**margin, "t": 22}


def _plain(p) -> str:
    return p_said(p).replace("<", "&lt;")


def _is_key(trace) -> bool:
    """The dots or the star of what passes, said by the p itself once it is written."""
    return trace.get("type") == "scatter" and "Adjusted p" in str(trace.get("name"))


def _plain_key(text) -> str:
    """The key's FDR as the page says it everywhere else."""
    return re.sub(r"^FDR\b", "Adjusted p", text)


#: Images nested in their patient: how far from its group's middle a patient may stand, the dot and its room, px.
NEST_HALF, NEST_ROOM = 0.42, 3
#: The plot's own height and width a patient's place is worked out for, px.
NEST_PX = (300, 900)


def nested_dot(n) -> float:
    """A dot of an Images plot, px: large with a cohort's tens of images, smaller once hundreds would touch."""
    return SAMPLE_DOT if n <= 80 else max(4.0, SAMPLE_DOT * (80 / n) ** 0.5)


def nested_places(rows, groups) -> dict:
    """Where an Images plot puts each patient: `{group: [(patient, x, [(image, value)])]}`, `x` from the group's
    middle. A patient's images share one place, and no patient stands over another while the group has room: the
    closest free place to the middle, then the emptiest. Two joined pairs share a place only when none is left."""
    import numpy as np

    held = {g: {} for g in groups}
    for group, patient, image, value in rows:
        if group in held:
            held[group].setdefault(patient, []).append((image, float(value)))
    values = [float(r[3]) for r in rows if r[0] in held]
    if not values:
        return {g: [] for g in groups}
    height, width = NEST_PX
    size = nested_dot(len(values)) + NEST_ROOM
    tall = size * ((max(values + [0.0]) - min(values + [0.0])) or 1.0) / height
    step = size / (width / max(1, len(held)))
    most = max(0, int(NEST_HALF / step))
    order = [0] + [s * i for i in range(1, most + 1) for s in (1, -1)]
    out = {}
    for group, patients in held.items():
        taken = {i: [] for i in order}
        out[group] = []
        for patient, images in sorted(patients.items(), key=lambda v: (float(np.mean([x for _i, x in v[1]])), v[0])):
            low, high = min(v for _i, v in images) - tall / 2, max(v for _i, v in images) + tall / 2

            def over(place):
                return sum(max(0.0, min(high, b) - max(low, a)) for a, b in taken[place])  # noqa: B023
            # Two lines on one place would read as one patient: each takes a place of its own while there is one.
            place = next((i for i in [*(i for i in order if i % 3 == 0), *order] if not taken[i]), None) \
                if len(images) > 1 else None
            place = next((i for i in order if not over(i)), None) if place is None else place
            place = min(order, key=lambda i: (over(i), abs(i))) if place is None else place
            taken[place].append((low, high))
            out[group].append((patient, place * step, sorted(images, key=lambda v: v[1])))
    return out


def _nest_label(group, patients, unit) -> str:
    images = sum(len(images) for _p, _x, images in patients)
    return f"{short(group)}<br>{_count(len(patients), unit)}, {_count(images, 'image')}"


def _count(n, word) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _patients_mean(patients):
    """The mean of the patients of a group, each one's images averaged first."""
    each = [sum(v for _i, v in images) / len(images) for _p, _x, images in patients]
    return sum(each) / len(each) if each else None


def _nested(data, layout, compare) -> bool:
    """Mixed model's Images: a patient's images on one line, so ten dots of five patients read as five. The bar is
    the mean of the patients, which is what the model compares."""
    nest, drawn = compare["nest"], [t for t in data if t.get("type") == "box"]
    names = [str(t.get("name")) for t in drawn]
    places = nested_places(nest["rows"], names)
    if not names or not any(places.values()):
        return False
    size, said = nested_dot(len(nest["rows"])), "%{y:.1%}" if compare["share"] else "%{y:.3g}"
    shapes, traces, ends = list(layout.get("shapes") or []), [], []
    for i, (name, box) in enumerate(zip(names, drawn)):
        color = (box.get("marker") or {}).get("color")
        x, y, dots, images, who = [], [], [], [], []
        for patient, at, held in places[name]:
            if len(held) > 1:
                x += [i + at, i + at, None]
                y += [held[0][1], held[-1][1], None]
            for image, value in held:
                dots.append((i + at, value))
                images.append(image)
                who.append(patient)
        traces.append({"type": "scatter", "mode": "lines", "x": x, "y": y, "hoverinfo": "skip", "showlegend": False,
                       "line": {"color": color, "width": max(1.5, size / 4)}, "opacity": 0.55, "name": name})
        traces.append({"type": "scatter", "mode": "markers", "x": [d[0] for d in dots], "y": [d[1] for d in dots],
                       "text": images, "customdata": who, "name": name, "showlegend": False,
                       "marker": {"color": color, "size": size, "opacity": 0.9,
                                  "line": {"color": "#ffffff", "width": 1}},
                       "hovertemplate": f"<b>%{{text}}</b> · %{{customdata}}<br>{said}<extra></extra>"})
        mean = _patients_mean(places[name])
        if mean is not None:
            shapes.append({"type": "line", "xref": "x", "yref": "y", "x0": i - NEST_HALF, "x1": i + NEST_HALF, "y0": mean,
                           "y1": mean, "line": {"color": MEDIAN, "width": 2.5}})
        ends += [d[1] for d in dots]
    data[:] = [t for t in data if t not in drawn] + traces
    layout["xaxis"] = {**{k: v for k, v in (layout.get("xaxis") or {}).items() if k not in ("categoryorder", "categoryarray")},
                       "type": "linear", "tickmode": "array", "tickvals": list(range(len(names))),
                       "ticktext": [_nest_label(n, places[n], nest["unit"]) for n in names],
                       "range": [-0.5, len(names) - 0.5], "autorange": False, "showgrid": False, "zeroline": False,
                       "tickangle": "auto"}
    layout["shapes"], layout["showlegend"] = shapes, False
    layout["height"] = min(int(layout.get("height") or 420), 400)
    _values_axis(layout, compare)
    _brackets(layout, names, compare, ends)
    for shape in layout["shapes"]:
        # A linear axis has no category to shift from: the brackets' feet stand where the shift would put them.
        for end in ("x0", "x1"):
            if f"{end}shift" in shape:
                shape[end] += shape.pop(f"{end}shift")
    return True


def nested_note(compare) -> str:
    """Under an Images plot: how many patients and images, and what the line and the bar are."""
    rows, unit = compare["nest"]["rows"], compare["nest"]["unit"]
    many = len({r[1] for r in rows}) < len(rows)
    return (f"{_count(len({r[1] for r in rows}), unit)}, {_count(len(rows), 'image')}"
            + (f" · A line joins the images of one {unit}" if many else "") + f" · Bar: mean of the {unit}s")


def _values_axis(layout, compare) -> None:
    _put(layout, "yaxis", compare.get("value"))
    layout["yaxis"]["zeroline"] = False
    if compare["share"] or compare.get("zero"):
        layout["yaxis"]["rangemode"] = "tozero"
    if compare["share"]:
        layout["yaxis"]["tickformat"] = ".2~%"


def _zero_line(layout, compare) -> None:
    if compare.get("zero"):
        layout["shapes"] = [*(layout.get("shapes") or []), {
            "type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": 0, "y1": 0, "layer": "below",
            "line": {"color": "#8a93a1", "width": 1, "dash": "dash"}}]
        layout["annotations"] = [*(layout.get("annotations") or []), {
            "text": compare["zero"], "xref": "paper", "yref": "y", "x": 1, "y": 0, "xanchor": "right",
            "yanchor": "bottom", "showarrow": False, "font": {"size": 11, "color": "#6b7689"}}]


def _samples(data, layout, compare) -> None:
    import numpy as np

    if compare.get("nest"):
        held = dict(layout)
        _zero_line(layout, compare)
        if _nested(data, layout, compare):
            return
        layout.update(shapes=held.get("shapes"), annotations=held.get("annotations"))

    from plexora.plugins.scimap.server import figures

    shapes = list(layout.get("shapes") or [])
    names, labels, ends = [], [], []
    for trace in data:
        if trace.get("type") != "box":
            continue
        group = str(trace.get("name"))
        values = np.asarray(figures._decode(trace.get("y")), dtype=float)  # noqa: SLF001
        values = values[np.isfinite(values)]
        trace["marker"] = {**(trace.get("marker") or {}), "size": SAMPLE_DOT, "opacity": 0.85,
                           "line": {"color": "#ffffff", "width": 1}}
        # The dots answer the cursor, never the box: its six figures lay over the plot. It is drawn when asked for,
        # else its median alone.
        trace.update(showlegend=False, jitter=0.35, pointpos=0, hoveron="points", fillcolor=CLEAR, width=2 * HALF,
                     line={"color": MEDIAN if compare.get("box") else CLEAR, "width": 1.6})
        trace["hovertemplate"] = "<b>%{text}</b><br>" + ("%{y:.1%}" if compare["share"] else "%{y:.3g}") \
            + "<extra></extra>"
        names.append(group)
        labels.append(f"{short(group)}<br>n = {len(values)}")
        if len(values):
            # A group is placed by its number: plotly reads the name "1" as the second group.
            ends += [float(values.min()), float(values.max())]
            if compare.get("box"):
                continue
            middle = float(np.median(values))
            shapes.append({"type": "line", "xref": "x", "yref": "y", "x0": len(names) - 1, "x1": len(names) - 1, "y0": middle,
                           "y1": middle, "x0shift": -HALF, "x1shift": HALF, "line": {"color": MEDIAN, "width": 2.5}})
    if not names:
        return
    if compare.get("paired"):
        # Each image's two dots, joined: which way it goes in each is what the test reads.
        for trace in data:
            if trace.get("type") == "box":
                trace.update(jitter=0, text=[str(t).partition("::")[0] for t in figures._decode(trace.get("text"))])  # noqa: SLF001
        held = [[v.get(n) for n in names[:2]] for v in compare["paired"].values()]
        data.insert(0, {"type": "scatter", "mode": "lines", "x": [x for _v in held for x in (*names[:2], None)],
                        "y": [y for v in held for y in (*v, None)], "line": {"color": JOIN, "width": 1}, "hoverinfo": "skip", "showlegend": False})
    layout["shapes"] = shapes
    _zero_line(layout, compare)
    layout["showlegend"] = False
    layout["height"] = min(int(layout.get("height") or 420), 400)
    layout["xaxis"] = {**(layout.get("xaxis") or {}), "type": "category", "categoryorder": "array",
                       "categoryarray": names, "tickmode": "array", "tickvals": names, "ticktext": labels,
                       "tickangle": "auto", "showgrid": False}
    _values_axis(layout, compare)
    if ends:
        _brackets(layout, names, compare, ends)


def _brackets(layout, names, compare, ends) -> None:
    """The adjusted p over the groups it compares, as Abundance draws it."""
    drawn = tested_pairs(compare.get("tests"), names)
    notes = list(layout.get("annotations") or [])
    if drawn["all"] is not None:
        rest = _of_all(drawn, names)
        notes.append(_corner(f"All {len(names)} groups: {p_label(drawn['all'])}" + (f" · {rest}" if rest else ""),
                             drawn["all"]))
    if drawn["over"]:
        notes.append(_corner(f"<i>p</i><sub>adj</sub> against {short(compare['tests']['baseline'])}"))
    if drawn["all"] is not None or drawn["over"]:
        layout["margin"] = {**(layout.get("margin") or {}), "t": 24}
    if drawn["brackets"] or drawn["over"]:
        fixed = compare["share"] or compare.get("zero") or _from_zero(ends)
        at = _roof(min(ends + [0.0]) if fixed else min(ends), max(ends + [0.0]) if fixed else max(ends), drawn)
        for a, b, level, p in drawn["brackets"]:
            y = at["base"] + level * at["step"]
            line = {"type": "line", "xref": "x", "yref": "y", "line": {"color": NOT, "width": 1}}
            left, right = {"x0": a, "x0shift": 0.03}, {"x0": b, "x0shift": -0.03}
            layout["shapes"] += [{**line, **left, "x1": b, "x1shift": -0.03, "y0": y, "y1": y}] + [
                {**line, **side, "x1": side["x0"], "x1shift": side["x0shift"], "y0": y - at["tick"], "y1": y}
                for side in (left, right)]
            notes.append({"text": p_label(p), "xref": "x", "yref": "y", "x": (a + b) / 2, "y": y, "yanchor": "bottom",
                          "showarrow": False, "font": {"size": 11, "color": PASSES if _low(p) else NOT}})
        notes += [{"text": _plain(p), "xref": "x", "yref": "y", "x": i, "y": at["base"], "yanchor": "bottom",
                   "showarrow": False, "font": {"size": 11, "color": PASSES if _low(p) else NOT}}
                  for i, p in drawn["over"].items()]
        axis = layout["yaxis"]
        axis.pop("rangemode", None)
        axis.update(range=[at["bottom"], at["top"]], autorange=False)
        # The dots keep their room under a stack of brackets.
        layout["height"] += 26 * max(0, max([b[2] for b in drawn["brackets"]] or [0]) - 1)
        if compare["share"] and at["top"] > 1:
            axis.update(tickmode="array", tickvals=[0, 0.25, 0.5, 0.75, 1])  # no share is above 100%
    layout["annotations"] = notes


def _corner(text, p=None) -> dict:
    return {"text": text, "xref": "paper", "yref": "paper", "x": 1, "y": 1, "xanchor": "right", "yanchor": "bottom",
            "showarrow": False, "font": {"size": 11, "color": PASSES if _low(p) else NOT}}


# -- the download ------------------------------------------------------------


def download(figure, spec) -> bool:
    """SCIMAP Pro's static figure the same way. `compare["rows"]`: a forest's features in the order drawn, whole."""
    compare = spec["compare"]
    axes = [a for a in figure.axes if a.get_visible()]
    if compare.get("points"):
        from matplotlib.ticker import FuncFormatter

        for axis in axes:
            # The effect's axis, and By group's color bar: the one that names the difference.
            for scale, label in ((axis.xaxis, axis.get_xlabel()), (axis.yaxis, axis.get_ylabel())):
                if label and "adj" not in label and "p" != label:
                    scale.set_major_formatter(FuncFormatter(lambda v, _pos: f"{100 * v:.3g}%"))
    if compare["kind"] == "groups":
        _groups_file(figure, axes, compare, spec.get("pairs"))
    elif compare["kind"] in ("forest", "pairs"):
        _forest_file(figure, axes, compare, spec.get("pairs"))
    elif compare["kind"] == "left_out":
        _left_out_file(figure, axes, compare, spec.get("pairs"))
    elif compare["kind"] == "samples":
        for axis in axes:
            _samples_file(axis, compare)
    elif compare["kind"] == "volcano":
        from matplotlib.collections import PathCollection

        dots = [a for a in figure.findobj(PathCollection) if len(a.get_offsets())]
        for artist in dots:
            artist.set_sizes([(volcano_dot(sum(len(a.get_offsets()) for a in dots)) * 0.51) ** 2])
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

    from matplotlib.text import Text

    for artist in figure.findobj(Text):
        found = re.match(r"\s*FDR (\S+)(\s+)?", artist.get_text())
        if found:
            rest = artist.get_text()[found.end():]
            artist.set_math_fontfamily(MATH)
            said = p_label(_float(found.group(1)), file=True) + ("   " if rest else "") if compare.get("tested") else ""
            # A value alike in every sample has no difference to place; only a composition's effect is a ratio.
            artist.set_text(said + (rest if compare.get("ratio", True) else rest.replace("no ratio", "no difference")))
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
        grown = max(grown, _name_rows(axis, here, pairs, compare["kind"] == "pairs"))
        if axis.get_title(loc="left") in ("all", "all arms") or compare.get("title"):
            axis.set_title(compare.get("title") or "", loc="left", fontsize=axis.xaxis.label.get_fontsize())
    _widen(figure, grown)


def _left_out_file(figure, axes, compare, pairs) -> None:
    """The file of Leave one out: its dots and axis as the page has them, before the forest's own pass."""
    from matplotlib.collections import PathCollection
    from matplotlib.colors import to_hex

    turns = {}
    for axis in axes:
        for artist in axis.collections:
            if isinstance(artist, PathCollection) and len(artist.get_facecolors()):
                turns[artist] = [_turns({"color": to_hex(v)}) for v in artist.get_facecolors()]
    _forest_file(figure, axes, {**compare, "tested": False}, pairs)
    for artist, flips in turns.items():
        colors = [TURNS if f else QUIET for f in flips]
        artist.set_facecolor(colors)
        artist.set_edgecolor(colors)
    for axis in axes:
        if axis.get_xlabel():
            axis.set_xlabel(_range_axis(compare, pairs))
        for text in axis.texts:
            if text.get_text().strip().startswith("without "):
                text.set_text("  moves most " + text.get_text().strip())


def _name_rows(axis, rows, pairs, groups=False) -> float:
    """An axis' rows named whole, a star after the name kept; the inches the longer names take. `groups`: each row
    is a pair of groups."""
    labels, ticks = axis.get_yticklabels(), list(axis.get_yticks())
    if not rows or len(rows) != len(ticks) or len(labels) != len(ticks):
        return 0.0
    said = [(pair_said(r) if groups else short(resultpairs.name(r, pairs) if pairs else r, ROW_CHARS))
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
    grown = _name_rows(main, rows, pairs)
    tests = compare.get("tests")
    if tests:
        grown += _groups_p(figure, main, rows, tests, compare)
    _widen(figure, grown)


def _groups_p(figure, axis, rows, tests, compare) -> float:
    """By group's adjusted p in the file; the inches a column of them takes."""
    size = axis.get_yticklabels()[0].get_fontsize() if len(axis.get_yticks()) else 6
    lines = [tests["rows"].get(str(r)) or {} for r in rows]
    if tests["omnibus"]:
        return 0.0  # the star after the name, and the forest beside it, say it
    columns = [_group(t.get_text(), {g for line in lines for g in line}) for t in axis.get_xticklabels()]
    wide = axis.get_position().width * figure.get_size_inches()[0] * 72 / max(1, len(columns))
    if len(columns) > MAX_WRITTEN or not all(columns) or wide < WRITTEN_PT:
        return 0.0  # the dots stay
    for line in axis.lines:
        line.set_visible(False)
    colors = axis.images[0]
    for r, line in enumerate(lines):
        for c, group in enumerate(columns):
            p = line.get(group)
            if p is None:
                continue
            red, green, blue, _a = colors.cmap(colors.norm(axis.images[0].get_array()[r, c]))
            dark = 0.299 * red + 0.587 * green + 0.114 * blue < 0.55
            axis.text(c, r, p_said(p), ha="center", va="center", fontsize=min(size, 5.5),
                      fontfamily=axis.yaxis.label.get_fontfamily(),
                      fontweight="bold" if _low(p) else "normal", color="white" if dark else PASSES)
    for legend in figure.legends:
        for mark, text in zip(legend.legend_handles, legend.get_texts()):
            if "Adjusted p" in text.get_text():
                mark.set_visible(False)
                text.set_math_fontfamily(MATH)
                text.set_text(f"In each square: {p_name()} against {compare.get('baseline')}, bold below {ALPHA:g}")
    return 0.0


def p_name() -> str:
    return r"$\mathit{p}_{\mathrm{adj}}$"


def _group(label, groups):
    """The group an axis label names: SCIMAP Pro cuts the middle out of a long one and writes its n under it."""
    said = str(label).split("\n(n=")[0].replace("\n", " ").strip()
    if said in groups:
        return said
    head, cut, tail = said.partition("…")
    found = [g for g in groups if cut and g.startswith(head.strip()) and g.endswith(tail.strip())]
    return found[0] if len(found) == 1 else None


def _float(text):
    try:
        return float(text)
    except ValueError:
        return None


def _nested_file(axis, compare) -> None:
    """The file's dots placed as the page places them, a patient's joined; SCIMAP Pro's own are taken away."""
    from matplotlib.collections import PathCollection

    rows, unit = compare["nest"]["rows"], compare["nest"]["unit"]
    known = {r[0] for r in rows}
    ticks, names = list(axis.get_xticks()), [_group(t.get_text(), known) for t in axis.get_xticklabels()]
    dots = [a for a in axis.collections if isinstance(a, PathCollection)]
    if not all(names) or len(dots) != len(names):
        return
    places = nested_places(rows, names)
    for line in list(axis.lines):
        line.remove()
    for at, name, old in zip(ticks, names, dots):
        color = old.get_facecolor()[0]
        old.remove()
        for _patient, x, held in places[name]:
            if len(held) > 1:
                axis.plot([at + x] * 2, [held[0][1], held[-1][1]], color=color, alpha=0.6, linewidth=1.4, gid="nested")
        axis.scatter([at + x for _p, x, held in places[name] for _v in held],
                     [v for _p, _x, held in places[name] for _i, v in held], color=[color], zorder=3)
        mean = _patients_mean(places[name])
        axis.plot([at - NEST_HALF, at + NEST_HALF], [mean, mean], color=MEDIAN, linewidth=1.8, zorder=4, gid="nested")
    axis.set_xticks(ticks, [_nest_label(n, places[n], unit).replace("<br>", "\n") for n in names])


def _samples_file(axis, compare) -> None:
    from matplotlib.collections import PathCollection
    from matplotlib.ticker import FixedLocator, FuncFormatter

    if compare.get("nest"):
        _nested_file(axis, compare)
    values = [float(v) for a in axis.collections if isinstance(a, PathCollection) for v in a.get_offsets()[:, 1]]

    for artist in axis.collections:
        if isinstance(artist, PathCollection):
            artist.set_sizes([34.0])
            artist.set_edgecolor("white")
            artist.set_linewidth(0.5)
    if compare.get("paired"):
        for artist in axis.collections:
            if isinstance(artist, PathCollection):
                artist.set_offsets([(round(x), y) for x, y in artist.get_offsets()])
        order = [_group(t.get_text(), {g for v in compare["paired"].values() for g in v}) for t in axis.get_xticklabels()]
        for v in compare["paired"].values():
            if all(n in v for n in order):
                axis.plot(range(len(order)), [v[n] for n in order], color=JOIN, linewidth=0.6, zorder=1, gid="nested")
    boxed = bool(compare.get("box")) and not compare.get("nest")
    for box in axis.patches:
        box.set_visible(boxed)
        box.set(facecolor="none", edgecolor=MEDIAN, linewidth=1.0)
    for line in axis.lines:
        x, y = list(line.get_xdata()), list(line.get_ydata())
        # A box plot's median is the one line as wide as its box; its whiskers are upright, its caps half as wide.
        if line.get_gid() == "nested":
            continue
        if len(x) == 2 and y[0] == y[1] and abs(x[1] - x[0]) > 0.4:
            line.set(color=MEDIAN, linewidth=1.8, zorder=4)
        else:
            line.set_visible(boxed)
            line.set(color=MEDIAN, linewidth=1.0)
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
                      textcoords="offset points", ha="right", va="bottom", fontsize=6, color="#6b7689",
                      fontfamily=axis.yaxis.label.get_fontfamily())
    # SCIMAP Pro's own line over the plot is the first group's test alone; the brackets say each.
    axis.set_title("")
    tests = compare.get("tests") or {}
    known = {*(tests.get("by") or {}), str(tests.get("baseline")),
             *(g for pair in tests.get("pairs") or () for g in pair[:2])}
    names = [_group(t.get_text(), known) or t.get_text() for t in axis.get_xticklabels()]
    drawn = tested_pairs(tests, names)
    look = {"fontsize": 6, "fontfamily": axis.yaxis.label.get_fontfamily(), "math_fontfamily": MATH}
    text = {"ha": "center", "va": "bottom", **look}

    def color(p):
        return PASSES if _low(p) else NOT
    if drawn["all"] is not None:
        rest = _of_all(drawn, names)
        axis.set_title(f"All {len(names)} groups: {p_label(drawn['all'], file=True)}" + (f" · {rest}" if rest else ""),
                       **look, color=color(drawn["all"]))
    if drawn["over"]:
        axis.set_title(f"{p_name()} against {short(tests['baseline'])}", **look, color=NOT)
    if not values or not (drawn["brackets"] or drawn["over"]):
        return
    fixed = compare["share"] or compare.get("zero") or _from_zero(values)
    at = _roof(min(values + [0.0]) if fixed else min(values), max(values + [0.0]) if fixed else max(values), drawn)
    for a, b, level, p in drawn["brackets"]:
        y = at["base"] + level * at["step"]
        axis.plot([a + 0.03, a + 0.03, b - 0.03, b - 0.03], [y - at["tick"], y, y, y - at["tick"]], color=NOT,
                  linewidth=0.7, clip_on=False)
        axis.text((a + b) / 2, y, p_label(p, file=True), color=color(p), **text)
    for i, p in drawn["over"].items():
        axis.text(i, at["base"], p_said(p), color=color(p), **text)
    axis.set_ylim(at["bottom"], at["top"])
    if compare["share"] and at["top"] > 1:
        axis.yaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1]))
