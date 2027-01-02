"""How large a difference is, in words picked from the number.

The Research page says sizes in words ("about half as many", "about three times as common") and never writes a
ratio or a p into a sentence. The words are picked here, by code, from the number itself, so a sentence cannot drift
from its result. The number is shown once, under Evidence, in brackets after the words (`number`).

    ratio(x, kind)       one amount against another, `x` times: `(words, link)`, to be read "<words> in A <link> in B"
    percent(pct, kind)   the same from a percent difference (+25 is a quarter more)
    points(d, kind)      a difference of two shares, in percentage points
    link_of(r)           how closely two things go together, from a correlation
    of_row(row, kind)    a tested row (`questions.tested_rows`) in the same form, with its number
    kind_of(tool, row, contract)  what a row counts: how common, how high, how often, how far

A ratio is read in bands, each named for the round value in it. The bands are the page's wording and hold no
judgment: which difference matters is not said here.
"""

from __future__ import annotations

import math

#: What a kind of amount is called when it is the same, a multiple, more, less, and almost none.
KINDS = {
    "many": {"near": "about as many", "as": "as many", "more": "more", "less": "fewer", "far": "far fewer"},
    "common": {"near": "about as common", "as": "as common", "more": "more common", "less": "less common",
               "far": "far less common"},
    "high": {"near": "about as high", "as": "as high", "more": "higher", "less": "lower", "far": "far lower"},
    "often": {"near": "about as often", "as": "as often", "more": "more often", "less": "less often",
              "far": "far less often"},
    "far": {"near": "about as far", "as": "as far", "more": "farther", "less": "closer", "far": "far closer"},
    "risk": {"near": "about the same risk", "as": "the risk", "more": "higher risk", "less": "lower risk",
             "far": "far lower risk"},
}
#: A ratio this close to 1, either way, is "about as many".
NEAR = 1.07
_COUNT = ("three", "four", "five", "six", "seven", "eight", "nine", "ten")
#: Below 1: the largest ratio a band holds, and its words ("{as}" a multiple, "{less}" a little less).
_BELOW = ((0.07, None), (0.15, "about a tenth {as}"), (0.22, "about a fifth {as}"), (0.29, "about a quarter {as}"),
          (0.408, "about a third {as}"), (0.58, "about half {as}"), (0.71, "about two thirds {as}"),
          (0.85, "about a quarter {less}"), (1 / NEAR, "slightly {less}"))
#: Above 1: the ratio a band starts at, and its words.
_ABOVE = ((NEAR, "slightly {more}"), (1.18, "about a quarter {more}"), (1.38, "about one and a half times {as}"),
          (1.75, "nearly twice {as}"), (1.9, "about twice {as}"), (2.25, "about two and a half times {as}"),
          (2.75, "about three times {as}"))


def ratio(x, kind="many") -> tuple | None:
    """`(words, link)` for one amount `x` times another: ("about three times as many", "as"), ("slightly fewer",
    "than"), ("about as many", "as"). None for a number that is no ratio."""
    words = KINDS[kind]
    if not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
        return None
    if 1 / NEAR < x < NEAR:
        return words["near"], "as"
    if x < 1:
        form = next(form for top, form in _BELOW if x <= top)
        if form is None:
            return words["far"], "than"
    elif x >= 100:
        form = "more than a hundred times {as}"
    elif x >= 10.5:
        form = "more than ten times {as}"
    elif x >= 3.5:
        form = f"about {_COUNT[min(len(_COUNT) - 1, int(x + 0.5) - 3)]} times {{as}}"
    else:
        form = [form for start, form in _ABOVE if x >= start][-1]
    return form.format(**{"as": words["as"], "more": words["more"], "less": words["less"]}), \
        "as" if "{as}" in form else "than"


def percent(pct, kind="many") -> tuple | None:
    """The same for a percent difference: +25 is a quarter more, -50 is half as many."""
    if not isinstance(pct, (int, float)) or not math.isfinite(pct) or pct <= -100:
        return None
    return ratio(1 + pct / 100.0, kind)


def points(d, kind="common") -> tuple | None:
    """A difference of two shares, in percentage points: under one point is about the same, ten or more is much."""
    words = KINDS[kind]
    if not isinstance(d, (int, float)) or not math.isfinite(d):
        return None
    size, way = abs(d), words["more"] if d > 0 else words["less"]
    if size < 1:
        return words["near"], "as"
    return ("slightly " if size < 3 else "much " if size >= 10 else "") + way, "than"


def link_of(r) -> str | None:
    """How closely two things go together, from a correlation between -1 and 1."""
    if not isinstance(r, (int, float)) or not math.isfinite(r):
        return None
    size = abs(r)
    if size < 0.1:
        return "no clear link"
    strength = "a weak" if size < 0.3 else "a moderate" if size < 0.5 else "a strong" if size < 0.7 else "a very strong"
    return f"{strength} link, " + ("rising together" if r > 0 else "one falling as the other rises")


def kind_of(tool, row, contract=None) -> str:
    """What a tested row counts, read off how it was measured: against chance is how often, a distance how far, a
    share how common, a risk a risk; anything else is how high."""
    if row.get("of") == "chance":
        return "far" if row.get("way") == "distance" or tool == "distance" else "often"
    if row.get("of") == "risk":
        return "risk"
    if row.get("way") == "distance":
        return "far"
    if tool == "composition" or row.get("scale") == "points" or "share" in str((contract or {}).get("effect") or "").lower():
        return "common"
    return "high"


def _figure(value) -> str:
    return f"{value:.2g}" if abs(value) < 10 else f"{value:,.0f}"


def number(row) -> str | None:
    """A row's number as Evidence shows it, in brackets after the words: "3.1, likely 2.3 to 4.2"."""
    effect = row.get("effect")
    if row.get("size"):
        return str(row["size"])
    if not isinstance(effect, (int, float)) or not math.isfinite(effect):
        return None
    lo, hi = row.get("lo"), row.get("hi")
    both = all(isinstance(v, (int, float)) and math.isfinite(v) for v in (lo, hi))
    scale = row.get("scale")
    if scale == "log2":
        said = _figure(2 ** effect)
        return said + (f", likely {_figure(2 ** lo)} to {_figure(2 ** hi)}" if both else "")
    if scale == "points":
        return f"{effect:+.2g} percentage points" + (f", likely {lo:+.2g} to {hi:+.2g}" if both and row.get("held_equal") else "")
    if scale == "adjusted":
        return f"adjusted difference {effect:+.2g}" + (f", likely {lo:+.2g} to {hi:+.2g}" if both else "")
    if scale == "separation":
        a, b = row.get("medians") or (None, None)
        return (f"median {_figure(a)}% against {_figure(b)}%, " if a is not None and b is not None else "") \
            + f"separation {abs(effect) * 2:.2f} of 1"
    if scale == "score":
        return f"mean score {effect:+.2g}"
    return f"{effect:+.2g}" + (f", likely {lo:+.2g} to {hi:+.2g}" if both else "")


def _of_medians(row) -> float | None:
    """One group's median share over the other's, for a row told by its separation; None where either is zero, they are
    about the same, or they go the other way than the separation does: its direction is then all there is to say."""
    a, b = row.get("medians") or (None, None)
    if not a or not b or a < 0 or b < 0 or (a > b) != (row["effect"] > 0) or 1 / NEAR < a / b < NEAR:
        return None
    return a / b


def of_row(row, kind="high") -> dict | None:
    """A tested row in words: `{words, link, more, number}`. `more`: whether it is more in the row's `of` (None when
    about the same, or when the row has no direction). A scale whose size has no plain reading gives the direction
    alone ("higher")."""
    effect = row.get("effect")
    if not isinstance(effect, (int, float)) or not math.isfinite(effect):
        return None
    words, scale = KINDS[kind], row.get("scale")
    if scale == "log2":
        said = ratio(2 ** effect, kind)
    elif scale == "points":
        said = points(effect, kind)
    elif scale == "separation" and (x := _of_medians(row)) is not None:
        said = ratio(x, kind)
    elif effect == 0:
        said = (words["near"], "as")
    else:
        said = (words["more"] if effect > 0 else words["less"], "than")
    if said is None:
        return None
    return {"words": said[0], "link": said[1], "more": None if said[0] == words["near"] else effect > 0,
            "number": number(row)}


PHRASES = frozenset(
    form.format(**{"as": w["as"], "more": w["more"], "less": w["less"]})
    for w in KINDS.values() for form in [f for _, f in _BELOW if f] + [f for _, f in _ABOVE]
    + [f"about {n} times {{as}}" for n in _COUNT] + ["more than ten times {as}", "more than a hundred times {as}"]
) | {w[k] for w in KINDS.values() for k in ("near", "far")}


def phrase_in(text) -> str | None:
    """The size phrase a sentence carries, the longest one: what a rewording of it has to keep."""
    low = str(text or "").casefold()
    return max((p for p in PHRASES if p in low), key=len, default=None)


#: The amount in each band's words, without what is counted: "about half", "nearly twice", "about three times".
AMOUNTS = frozenset(
    form.split(" {")[0] for form in [f for _, f in _BELOW if f] + [f for _, f in _ABOVE]
    + [f"about {n} times {{as}}" for n in _COUNT] + ["more than ten times {as}", "more than a hundred times {as}"]
    if " " in form.split(" {")[0])


def amounts_in(text) -> frozenset:
    """The amounts a sentence names in this table's words, whatever it counts: a rewording may name none that the
    number did not give."""
    low = str(text or "").casefold()
    return frozenset(a for a in AMOUNTS if a in low)

