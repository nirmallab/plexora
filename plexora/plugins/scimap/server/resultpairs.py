"""The words of a spatial result's pairs in Compare groups and Mixed model.

SCIMAP Pro names a pair `Epithelial::Macrophage` and measures it in one of three ways: a distance, how far a
distance or a neighbor count is from chance (log2), or a polarization. On the page the pair reads "Epithelial to
Macrophage" and the difference between groups "0.61x the distance", never the key and never a bare "shifted -0.707".
"""
from __future__ import annotations

import re

#: The spatial step a pair comes from -> the words between its two kinds.
WORDS = {"distance": " to ", "interaction": " next to ", "polarization": " toward "}
SEPARATOR = "::"
#: The suffix of a distance result measured against its label shuffles (`sp.spatialDistance` with shuffles).
CHANCE = "_chance"
#: The group of a polarization pair read in every cell (`PD-1::PD-L1::all`), and how a form offers it.
EVERY, EVERY_SAID = "all", "All cells"
_IN_EVERY = re.compile(rf"{SEPARATOR}{EVERY}(?![\w-])(?! \w)")


def describe(document, work, result, measured=None) -> dict:
    """`{tool, chance}` of a spatial result: the step that made it, and whether its distances are read against
    chance (the default wherever the step holds them: a plain distance falls when a kind is only more common)."""
    tool = next((c.get("tool") for c in (document or {}).get("cells") or []
                 if (((c.get("run") or {}).get("effective") or {}).get("label")) == result), None)
    chance = tool == "distance" and measured != "distance" and has_chance(work, result)
    return {"tool": tool, "chance": bool(chance)}


def has_chance(work, result) -> bool:
    return f"{result}{CHANCE}_samples" in {str(k) for k in (work or {}).get("uns") or []}


def name(feature, pairs) -> str:
    """`Epithelial::Macrophage` as the page says it. A polarization pair has a third part, the cells it was read
    in: `PD-1::PD-L1::CD8 T cell` is "PD-1 toward PD-L1 in CD8 T cell", and in all cells "PD-1 toward PD-L1"."""
    text = str(feature)
    if SEPARATOR in text and (pairs or {}).get("tool") == "polarization":
        parts = _IN_EVERY.sub(f"{SEPARATOR}\0", text).split(SEPARATOR)
        said = parts[0]
        for i, part in enumerate(parts[1:]):
            said += part[1:] if part.startswith("\0") else (" in " if i % 2 else " toward ") + part
        return said
    return text.replace(SEPARATOR, WORDS.get((pairs or {}).get("tool"), " – ")) if SEPARATOR in text else text


def key(said, pairs, features=()) -> str:
    """SCIMAP Pro's name of a pair from the page's words."""
    return next((str(f) for f in features if name(f, pairs) == str(said)), str(said))


def title(pairs) -> str:
    tool = (pairs or {}).get("tool")
    if tool == "distance":
        return "Difference in distance" + (" against chance" if pairs.get("chance") else "")
    if tool == "interaction":
        return "Difference in how often two kinds are neighbors"
    if tool == "polarization":
        return "Difference in polarization"
    return "Difference in each pair"


def axis(pairs, group=None, unit="px") -> str | None:
    """The value axis: what the difference is of, and which way is which for `group` (the one not the baseline)."""
    tool = (pairs or {}).get("tool")
    if tool == "distance" and not pairs.get("chance"):
        what, low, high = f"Difference in distance, {unit} (95% CI)", "closer", "farther"
    elif tool == "distance":
        what, low, high = "Log2 difference against chance (95% CI)", "closer", "farther"
    elif tool == "interaction":
        what, low, high = "Log2 difference against chance (95% CI)", "less often", "more often"
    elif tool == "polarization":
        what, low, high = "Difference in mean score (95% CI)", "less toward", "more toward"
    else:
        return None
    return f"← {low} in {group}    {what}    {high} in {group} →" if group else what


def ends(pairs) -> tuple:
    """Which way is which of a pair's difference: `(low, high)`."""
    return {"distance": ("closer", "farther"), "interaction": ("less often", "more often"),
            "polarization": ("less toward", "more toward")}.get(
        (pairs or {}).get("tool"), ("lower", "higher"))


def value_axis(pairs, unit="px") -> tuple:
    """`(title, zero)` of the axis one sample's value is read on: what it is, and what 0 means on it (None when it
    means nothing special)."""
    tool = (pairs or {}).get("tool")
    if tool == "distance":
        return ("Log2 distance against chance", "chance") if pairs.get("chance") else (f"Distance ({unit})", None)
    if tool == "interaction":
        return "Log2 neighbors against chance", "chance"
    return ("Polarization score", "no direction") if tool == "polarization" else ("Value per sample", None)


def effect(value, pairs, unit="px", um_per_px=None) -> str | None:
    """A difference in words: "0.61x the distance", "1.8x as often", "44 px (14 µm) shorter"."""
    from plexora.plugins.scimap.server.headlines import times

    tool = (pairs or {}).get("tool")
    if value is None or tool not in ("distance", "interaction", "polarization"):
        return None
    if tool == "polarization":
        return f"mean score {abs(value):.3g} {'lower' if value < 0 else 'higher'}"
    if tool == "interaction":
        return f"neighbors {times(value)} as often"
    if pairs.get("chance"):
        return f"{times(value)} the distance, against chance"
    size = abs(value)
    um = f" ({size * um_per_px:.3g} µm)" if um_per_px and unit == "px" else ""
    return f"{size:.3g} {unit}{um} {'shorter' if value < 0 else 'longer'}"


def interval(lo, hi, pairs, unit="px") -> str | None:
    from plexora.plugins.scimap.server.headlines import times

    if lo is None or hi is None:
        return None
    logged = (pairs or {}).get("tool") == "interaction" or (pairs or {}).get("chance")
    return f"{times(lo)} to {times(hi)}" if logged else f"{lo:+.3g} to {hi:+.3g}" + (
        "" if (pairs or {}).get("tool") == "polarization" else f" {unit}")


def reword(value, pairs):
    """Every `A::B` inside a figure's JSON (labels, ticks, hovers, titles) in the page's words."""
    if isinstance(value, str):
        return name(value, pairs)
    if isinstance(value, list):
        return [reword(v, pairs) for v in value]
    if isinstance(value, dict):
        return {k: (v if k == "bdata" else reword(v, pairs)) for k, v in value.items()}
    return value
