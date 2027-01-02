"""The plots of Survival, and Association with outcome's Separation, in the page's words and at a readable size, on the
page and in the file.

SCIMAP Pro draws them (`pl.survivalAnalysis`, `pl.responseAssociation`): a forest of hazard ratios or of separations, and
Kaplan-Meier curves. What changes here is how they read: which way is more risk, or which outcome is higher, each row's
adjusted p, plain numbers on the ratio's log axis, the separation counted from chance both ways; on the curves, percent, what the time and the event are, a tick for each patient whose follow-up ended without the event, and how many
were still followed under the axis. No number is changed. `spec["outcome"]` (`describe`) carries the words.
"""
from __future__ import annotations

import math
import re

import numpy as np

from plexora.plugins.scimap.server import comparefigs

#: A row that passes, as SCIMAP Pro colours a comparison's.
PASSED = "#c1121f"
#: Ratios written on the axis, those within its range.
RATIOS = (0.001, 0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 4, 10, 20, 100, 1000)
#: The separations written on their axis: chance in the middle, the outcome on either side.
STEPS = [round(0.1 * i, 1) for i in range(11)]
#: At most this many times under the curves, and the room of one row of the numbers still followed, px.
TIMES, ROW = 6, 17


def describe(c, kind, feature=None) -> dict:
    """`{kind, time, event, counted, per, tests, adjusted}`: the words of one plot, and the adjusted p of each test."""
    said = c.outcome or {}
    tests = (said.get("curve_tests") if kind == "curves" else said.get("tests")) or {}
    # A spatial result's pairs are named in words on its figure.
    named = dict(zip(c.pair_keys, c.features)) if c.pairs else {}
    return {"kind": kind, "time": said.get("time"), "event": said.get("event"), "counted": c.counted,
            "per": said.get("per"), "adjusted": said.get("adjusted") or [], "one_test": len(tests) == 1,
            "tests": {} if c.hand else {named.get(k, k): p for k, p in tests.items()},
            "p": None if c.hand else tests.get(str(feature))}


def separation(c, groups, more="higher") -> dict:
    """The words of Association with outcome's Separation, from `c.tests` (`results.outcome_tests`): which outcome each
    side is higher in, and each row's adjusted p. `groups`: the two outcomes; `more`: what higher is called for a
    spatial result's pairs ("farther apart")."""
    named = dict(zip(c.pair_keys, c.features)) if c.pairs else {}
    tests = c.tests or {}
    rows = {named.get(n, n): next(iter(by.items()), (None, None)) for n, by in (tests.get("rows") or {}).items()}
    left, words = tests.get("baseline") or "the other", tests.get("words") or {}
    right = next((g for g, _ in rows.values() if g), None) or next((g for g in groups if g != left), "the outcome")
    out = {"kind": "separation", "left": words.get(left, left), "right": words.get(right, right), "more": more, "tests": {n: p for n, (_, p) in rows.items()},
           "adjusted": [str(c) for c in tests.get("adjusted") or ()]}
    if out["adjusted"] and tests.get("effects"):
        # Samples held alike in some columns: the plot draws the adjusted effect, which is what its p is of.
        scale = tests.get("scale") or "difference"
        # A share SCIMAP Pro adjusted as a difference (before it gave the ratio) is a fraction: drawn in points.
        scale = "points" if scale == "difference" and getattr(c, "what", None) == "composition" else scale
        out.update(effects={named.get(n, n): v for n, v in tests["effects"].items()}, scale=scale, level=tests.get("level") or 95)
    return out


def per_words(kwargs, what) -> str:
    """" per SD", " per 10 points of share": the step a run's hazard ratios are given per."""
    per = (kwargs or {}).get("hazardPer")
    if per == "sd":
        return " per SD"
    if what != "composition":
        return ""
    return " per whole share (0 to 100%)" if per is None else f" per {100 * float(per):g} points of share"


def _number(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _axis_words(said) -> str:
    if said["kind"] == "separation":
        left, right = (comparefigs.short(said[side], 24) for side in ("left", "right"))
        if said.get("effects"):
            middle = {"ratio": "Adjusted ratio of shares (1 is no difference)",
                      "points": "Adjusted difference, points of share (0 is none)"}.get(said.get("scale"), "Adjusted difference (0 is none)")
            return f"← {said['more']} in {left}    {middle}    {said['more']} in {right} →"
        # Samples held alike in some columns: the p beside each row is the adjusted test's, the separation is not.
        plain = ", not adjusted" if said.get("adjusted") else ""
        return f"← {said['more']} in {left}    Separation{plain} (0.5 is chance)    {said['more']} in {right} →"
    return f"← less risk    Hazard ratio{said.get('per') or ''}    more risk →"


def _event_words(said) -> str:
    many = "images" if said.get("counted") == "image" else f"{said.get('counted') or 'sample'}s"
    return f"{many[:1].upper() + many[1:]} without the event"


def restyle(data, layout, spec) -> None:
    """The page's figure, after `figures.restyle` gave it the page's look."""
    said = spec["outcome"]
    (_curves if said["kind"] == "curves" else _forest)(data, layout, said)


def _forest(data, layout, said) -> None:
    from plexora.plugins.scimap.server import figures

    rows, low, high = [], [], []
    held = said["kind"] == "separation" and bool(said.get("effects"))
    if held:
        _adjusted_rows(data, layout, said)
    for trace in data:
        if trace.get("type") != "scatter" or not trace.get("error_x"):
            continue
        names = [str(v) for v in figures._decode(trace.get("y"))]  # noqa: SLF001
        values = [_number(v) for v in figures._decode(trace.get("x"))]  # noqa: SLF001
        bars = trace["error_x"]
        up = [_number(v) for v in figures._decode(bars.get("array"))]  # noqa: SLF001
        down = [_number(v) for v in figures._decode(bars.get("arrayminus") or bars.get("array"))]  # noqa: SLF001
        passes = [comparefigs._low(said["tests"].get(n)) for n in names]  # noqa: SLF001
        trace["marker"] = {**(trace.get("marker") or {}), "size": comparefigs.FOREST_DOT,
                           "color": [PASSED if p else comparefigs.QUIET for p in passes]}
        trace["error_x"] = {**bars, "color": comparefigs.INTERVAL, "thickness": 1.6, "width": 3}
        low += [v - d for v, d in zip(values, down) if v is not None and d is not None and v - d > 0]
        high += [v + u for v, u in zip(values, up) if v is not None and u is not None]
        rows += [n for n in names if n not in rows]
    comparefigs._put(layout, "xaxis", _axis_words(said))  # noqa: SLF001
    if held and said.get("scale") != "ratio":
        layout["xaxis"] = {k: v for k, v in layout["xaxis"].items() if k not in ("tickmode", "tickvals", "ticktext", "range")}
        layout["xaxis"].update(type="linear", autorange=True)
    elif said["kind"] == "separation" and not held:
        layout["xaxis"] = {**layout["xaxis"], "tickmode": "array", "tickvals": STEPS,
                           "ticktext": [_from_chance(v) for v in STEPS]}
        for trace in data:
            if trace.get("error_x"):
                _hover_separation(trace, said)
    elif low and high:
        if held:
            layout["xaxis"] = {k: v for k, v in layout["xaxis"].items() if k != "range"}
            layout["xaxis"].update(type="log", autorange=True)
        ticks = ratio_ticks(min(low), max(high))
        layout["xaxis"] = {**layout["xaxis"], "tickmode": "array", "tickvals": ticks,
                           "ticktext": [f"{v:g}" for v in ticks]}
    if not rows or len(rows) > figures.TICKS_ALL:
        return
    layout["yaxis"] = {**(layout.get("yaxis") or {}), "type": "category", "categoryorder": "array",
                       "categoryarray": rows, "tickmode": "array", "tickvals": rows,
                       "ticktext": [comparefigs.short(v, comparefigs.ROW_CHARS) for v in rows]}
    layout["height"] = int(max(200, min(900, 24 * len(rows) + 76)))
    beside = [(i, said["tests"].get(n)) for i, n in enumerate(rows)]
    if any(p is not None for _, p in beside):
        comparefigs._p_column(layout, beside)  # noqa: SLF001
        if _corrected(said):
            # "adjusted for age" in the title and "p adj" beside it are two things under one word.
            for note in layout["annotations"]:
                if note.get("text") == P_ADJ:
                    note["text"] = "<i>p</i>, corrected"
            layout["margin"] = {**layout["margin"], "r": max(layout["margin"].get("r") or 0, 84)}


def _corrected(said) -> bool:
    """Whether a forest's p is called corrected, not adjusted: an Association drawn as its adjusted effect, and a
    Cox fit with samples held alike in some columns."""
    return bool(said.get("effects")) if said["kind"] == "separation" else bool(said.get("adjusted"))


#: The heading `comparefigs._p_column` gives its column.
P_ADJ = "<i>p</i><sub>adj</sub>"


def scaled(said, v):
    """An adjusted effect as its axis has it: a log2 ratio as the ratio, a share in points, anything else as it is."""
    if v is None:
        return None
    return 2.0 ** v if said.get("scale") == "ratio" else 100.0 * v if said.get("scale") == "points" else v


def effect_words(said, v, lo, hi) -> str:
    """"2.3x the share, 95% interval 1.7x to 3x" or "difference 10.1 points, ...", told from the side it is higher in."""
    ratio, points = said.get("scale") == "ratio", said.get("scale") == "points"
    if v < 0 and lo is not None and hi is not None:
        lo, hi = -hi, -lo
    one = (lambda x: f"{2 ** x:.2g}x") if ratio else (lambda x: f"{100 * x:.1f}") if points else (lambda x: f"{x:.3g}")
    text = f"{one(abs(v))} the share" if ratio else f"Difference {one(abs(v))}{' points' if points else ''}"
    return text + (f", {said.get('level') or 95}% interval {one(lo)} to {one(hi)}" if lo is not None and hi is not None else "")


def _adjusted_rows(data, layout, said) -> None:
    """The forest SCIMAP Pro drew of the separations, redrawn as the adjusted effect of each row with its interval:
    a ratio of shares on a log axis with its line at 1, a difference with its line at 0, in the headline's order."""
    from plexora.plugins.scimap.server import figures

    effects = said["effects"]
    ratio = said.get("scale") == "ratio"
    for trace in data:
        if trace.get("type") != "scatter" or not trace.get("error_x"):
            continue
        drawn = {str(v) for v in figures._decode(trace.get("y"))}  # noqa: SLF001
        names = [n for n in effects if n in drawn and effects[n][0] is not None]
        xs, up, down, text = [], [], [], []
        for n in names:
            v, lo, hi = effects[n]
            x, a, b = scaled(said, v), scaled(said, lo), scaled(said, hi)
            xs.append(x)
            up.append(b - x if b is not None else 0.0)
            down.append(x - a if a is not None else 0.0)
            p = said["tests"].get(n)
            side = "" if not v else f"<br>{said['more'].capitalize()} in {said['right' if v > 0 else 'left']}"
            text.append(effect_words(said, v, lo, hi) + side + ", adjusted for " + ", ".join(said["adjusted"])
                        + (f"<br>{comparefigs.p_label(p, adjusted=False)} after correcting for {len(said['tests'])} tests"
                           if p is not None and len(said["tests"]) > 1 else f"<br>{comparefigs.p_label(p, adjusted=False)}"
                           if p is not None else ""))
        trace.update(x=xs, y=names, text=text, hovertemplate="%{y}<br>%{text}<extra></extra>")
        trace.pop("customdata", None)
        trace["error_x"] = {**trace["error_x"], "type": "data", "symmetric": False, "array": up, "arrayminus": down}
    at = 1 if ratio else 0
    for shape in layout.get("shapes") or []:
        if shape.get("type") == "line" and shape.get("x0") == shape.get("x1") == 0.5:
            shape["x0"] = shape["x1"] = at


def _from_chance(auc) -> str:
    """A separation read from the side it is higher in: 0.15 on the axis is 0.85 for the outcome on the left."""
    return f"{max(auc, 1 - auc):g}"


def _hover_separation(trace, said) -> None:
    from plexora.plugins.scimap.server import figures

    names = [str(v) for v in figures._decode(trace.get("y"))]  # noqa: SLF001
    text = []
    for name, v in zip(names, figures._decode(trace.get("x"))):  # noqa: SLF001
        v, p = _number(v), said["tests"].get(name)
        side = "" if v is None or v == 0.5 else f"<br>{said['more'].capitalize()} in {said['right' if v > 0.5 else 'left']}"
        held = said.get("adjusted") or []
        text.append("" if v is None else f"Separation {max(v, 1 - v):.2f}{', not adjusted' if held else ''}{side}"
                    + (f"<br>{comparefigs.p_label(p)}{', adjusted for ' + ', '.join(held) if held else ''}" if p is not None else ""))
    trace["text"], trace["hovertemplate"] = text, "%{y}<br>%{text}<extra></extra>"


def ratio_ticks(low, high) -> list:
    """The ratios to write on a log axis from `low` to `high`; always 1, the line of no difference."""
    found = [v for v in RATIOS if v == 1 or low * 0.9 <= v <= high * 1.1]
    if len(found) < 3:
        found = sorted({*found, *(v for v in (0.6, 0.8, 1.25, 1.6) if low * 0.9 <= v <= high * 1.1)})
    return found if len(found) <= 8 else [v for v in found if v in (0.001, 0.01, 0.1, 1, 10, 100, 1000)]


def time_ticks(end) -> list:
    """Round times from 0 to the end of follow-up, at most TIMES of them."""
    if not end or end <= 0:
        return [0]
    step = 10 ** math.floor(math.log10(end))
    for size in (0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5):
        if end / (size * step) <= TIMES - 1 + 1e-9:
            step *= size
            break
    return [round(i * step, 6) for i in range(int(end / step + 1e-9) + 1)]


def ended_without(times, share, at_risk) -> list:
    """`[(time, share)]` of a curve where someone's follow-up ended without the event: everyone who left between
    two times, less those the drop of the curve accounts for."""
    out = []
    for i, (when, now) in enumerate(zip(times, share)):
        left = at_risk[i] - (at_risk[i + 1] if i + 1 < len(times) else 0)
        before = share[i - 1] if i else 1.0
        events = at_risk[i] * (1 - now / before) if before else 0
        if left - events > 0.5:
            out.append((when, now))
    return out


def _curves(data, layout, said) -> None:
    from plexora.plugins.scimap.server import figures

    groups, marks = [], []
    for trace in data:
        if trace.get("fill") == "toself" or trace.get("type") != "scatter" or not trace.get("customdata"):
            continue
        times = [float(v) for v in figures._decode(trace.get("x"))]  # noqa: SLF001
        share = [float(v) for v in figures._decode(trace.get("y"))]  # noqa: SLF001
        at_risk = [float(v if np.ndim(v) == 0 else v[0]) for v in figures._decode(trace["customdata"])]  # noqa: SLF001
        name, color = str(trace.get("name")), (trace.get("line") or {}).get("color")
        groups.append((name, color, times, at_risk))
        trace["hovertemplate"] = ("%{y:.0%} without the event<br>%{customdata[0]:.0f} still followed"
                                  f"<br>{said.get('time') or 'Time'} %{{x:.4g}}<extra>{name}</extra>")
        ended = ended_without(times, share, at_risk)
        if ended:
            marks.append({"type": "scatter", "mode": "markers", "x": [t for t, _ in ended], "y": [y for _, y in ended],
                          "marker": {"symbol": "line-ns-open", "size": 9, "color": color, "line": {"width": 1.6}},
                          "legendgroup": trace.get("legendgroup"), "showlegend": False, "name": name,
                          "hovertemplate": f"Follow-up ended here without the event<extra>{name}</extra>"})
    data += marks
    end = max((g[2][-1] for g in groups if g[2]), default=0)
    ticks = time_ticks(end)
    layout["yaxis"] = {**(layout.get("yaxis") or {}), "tickformat": ".0%", "range": [0, 1.04]}
    comparefigs._put(layout, "yaxis", _event_words(said))  # noqa: SLF001
    layout["xaxis"] = {**(layout.get("xaxis") or {}), "tickmode": "array", "tickvals": ticks,
                       "range": [-0.02 * end, 1.03 * end] if end else None}
    comparefigs._put(layout, "xaxis", said.get("time") or "Follow-up")  # noqa: SLF001
    notes = [a for a in layout.get("annotations") or [] if not str(a.get("text", "")).startswith("p = ")]
    if said.get("p") is not None:
        notes.append({"text": comparefigs.p_label(said["p"], adjusted=not said["one_test"]) + " (log-rank)", "xref": "paper", "yref": "paper", "x": 0.015,
                      "y": 0.03, "xanchor": "left", "yanchor": "bottom", "showarrow": False,
                      "font": {"size": 12, "color": comparefigs.PASSES if comparefigs._low(said["p"])  # noqa: SLF001
                               else comparefigs.NOT}})
    if groups and end:
        below = {"yref": "paper", "y": 0, "yanchor": "middle", "showarrow": False}
        down = 62
        notes.append({**below, "text": "Still followed", "xref": "paper", "x": 0, "xanchor": "left", "yshift": -down,
                      "font": {"size": 11, "color": comparefigs.NOT}})
        for i, (name, color, times, at_risk) in enumerate(groups):
            shift = -(down + ROW * (i + 1))
            notes.append({**below, "text": comparefigs.short(name, 16), "xref": "paper", "x": 0, "xanchor": "right",
                          "xshift": -8, "yshift": shift, "font": {"size": 11, "color": color}})
            notes += [{**below, "text": str(followed(when, times, at_risk)), "xref": "x", "x": when, "xanchor": "center",
                       "yshift": shift, "font": {"size": 11, "color": comparefigs.PASSES}} for when in ticks]
        margin = layout.get("margin") or {}
        # Room for the names beside the counts: cut off, "non-responder" and "responder" read alike.
        named = max(len(comparefigs.short(name, 16)) for name, *_ in groups)
        layout["margin"] = {**margin, "l": max(margin.get("l") or 0, 16 + round(6.4 * named)),
                            "b": down + ROW * (len(groups) + 1)}
        layout["height"] = 300 + layout["margin"]["b"]
    layout["annotations"] = notes


def followed(when, times, at_risk) -> int:
    """How many were still followed at `when`: those whose own time is `when` or later."""
    return int(next((n for t, n in zip(times, at_risk) if t >= when), 0))


# -- the file ----------------------------------------------------------------

#: What SCIMAP Pro writes beside a row, which the page swaps for its p: "n=33, 23 events", "23 yes / 10 no".
_COUNTS = re.compile(r"n=|\d+ .* / \d+ ")


def download(figure, spec) -> bool:
    """SCIMAP Pro's static figure the same way: its axes in the page's words, each p adjusted."""
    from matplotlib.collections import LineCollection, PathCollection
    from matplotlib.text import Text
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator, PercentFormatter

    said = spec["outcome"]
    axes = [a for a in figure.axes if a.get_visible()]
    if said["kind"] != "curves":
        held = said["kind"] == "separation" and bool(said.get("effects"))
        for axis in axes:
            rows = {round(float(y), 3): t.get_text() for y, t in zip(axis.get_yticks(), axis.get_yticklabels())}
            edge = _adjusted_file(axis, rows, said) if held else None
            for artist in [t for t in axis.findobj(Text) if _COUNTS.match(t.get_text().strip())]:
                at = artist.xy[1] if hasattr(artist, "xy") else artist.get_position()[1]
                p = said["tests"].get(rows.get(round(float(at), 3)))
                artist.set_math_fontfamily(comparefigs.MATH)
                label = comparefigs.p_label(p, file=True) if p is not None else ""
                if _corrected(said):
                    label = label.replace(r"\mathrm{adj}", r"\mathrm{corrected}")
                if held:
                    artist.set_x(edge)
                artist.set_text("  " + label if p is not None else "")
            for artist in axis.collections:
                if isinstance(artist, PathCollection):
                    artist.set_sizes([26.0])
                    ps = [said["tests"].get(rows.get(round(float(y), 3))) for y in artist.get_offsets()[:, 1]]
                    artist.set_color([PASSED if comparefigs._low(p) else comparefigs.QUIET for p in ps])  # noqa: SLF001
                elif isinstance(artist, LineCollection):
                    artist.set_color(comparefigs.INTERVAL)
            axis.set_xlabel(_axis_words(said))
            if held and said.get("scale") != "ratio":
                continue
            if said["kind"] == "separation" and not held:
                axis.xaxis.set_major_locator(FixedLocator(STEPS))
                axis.xaxis.set_major_formatter(FuncFormatter(lambda v, _: _from_chance(round(v, 1))))
                continue
            low, high = axis.get_xlim()
            axis.xaxis.set_major_locator(FixedLocator(ratio_ticks(max(low, 1e-9), high)))
            axis.xaxis.set_minor_locator(NullLocator())
            axis.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
        return True
    for axis in axes:
        for artist in axis.texts:
            if artist.get_text().startswith("p = ") and said.get("p") is not None:
                artist.set_math_fontfamily(comparefigs.MATH)
                artist.set_text(comparefigs.p_label(said["p"], file=True, adjusted=not said["one_test"]) + " (log-rank)")
        if axis.get_ylabel() == "survival":
            axis.set_ylabel(_event_words(said))
            axis.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        elif axis.get_ylabel() == "at risk":
            axis.set_ylabel("still\nfollowed")
        if axis.get_xlabel() == "time":
            axis.set_xlabel(said.get("time") or "Follow-up")
    return True


def _adjusted_file(axis, rows, said) -> float:
    """SCIMAP Pro's static forest of the separations redrawn as the adjusted effects (as `_adjusted_rows` on the page);
    the right edge of the axis, where each row's p is written."""
    from matplotlib.collections import LineCollection, PathCollection

    effects = said["effects"]
    ratio = said.get("scale") == "ratio"

    def of(y):
        got = effects.get(rows.get(round(float(y), 3)))
        return [scaled(said, v) for v in got] if got and got[0] is not None else None
    ends = []
    caps = 0
    for artist in axis.collections:
        if isinstance(artist, PathCollection):
            spots = artist.get_offsets()
            kept = [(of(y)[0], y) for _, y in spots if of(y)]
            artist.set_offsets(kept or spots[:0])
        elif isinstance(artist, LineCollection):
            lines, flat = [], None
            for seg in artist.get_segments():
                (x0, y0), (x1, y1) = seg[0], seg[-1]
                flat = bool(abs(y0 - y1) < 1e-9)
                got = of((y0 + y1) / 2)
                if not got or got[1] is None or got[2] is None:
                    continue
                if flat:
                    lines.append([(got[1], y0), (got[2], y1)])
                    ends += [got[1], got[2]]
                else:
                    lines.append([(got[1 + caps % 2], y0), (got[1 + caps % 2], y1)])
            if flat is False:
                caps += 1
            artist.set_segments(lines)
    at = 1.0 if ratio else 0.0
    for line in axis.lines:
        xs = list(line.get_xdata())
        if len(xs) == 2 and xs[0] == xs[1] == 0.5:
            line.set_xdata([at, at])
    ends = [v for v in ends if v is not None] + [at]
    low, high = min(ends), max(ends)
    if ratio:
        axis.set_xscale("log")
        low, high = low / 1.15, high * 1.15
    else:
        pad = 0.06 * ((high - low) or 1.0)
        low, high = low - pad, high + pad
    axis.set_xlim(low, high)
    return high


__all__ = ["describe", "download", "ended_without", "followed", "per_words", "ratio_ticks", "restyle", "separation", "time_ticks"]
