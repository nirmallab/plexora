"""The words of a spatial result's values in Compare groups, Association, Survival and Mixed model.

Every spatial step SCIMAP Pro runs writes one value per image and feature (`uns[label_samples]`), so any of them can
be compared between groups of patients. `VALUES` says, for each step, what its value is, which way is which, and
what one of its features is called; a step joins the Statistics tools by having an entry there.

SCIMAP Pro names a pair `Epithelial::Macrophage` and measures it in one of three ways: a distance, how far a
distance or a neighbor count is from chance (log2), or a polarization. On the page the pair reads "Epithelial to
Macrophage" and the difference between groups "0.61x the distance", never the key and never a bare "shifted -0.707".
"""
from __future__ import annotations

import re

#: The spatial step a pair comes from -> the words between its two kinds.
WORDS = {"distance": " to ", "interaction": " next to ", "polarization": " toward "}
SEPARATOR = "::"
#: The share of each image's tissue a step's places cover (`tl.cellDensity(tissueShare=)`).
_COVER = {"title": "Difference in the share of the tissue covered", "axis": "Difference in share of the tissue",
          "ends": ("less", "more"), "value": "Share of the tissue", "unit": "points", "one": "Cell type",
          "many": "cell types"}
#: `{tool: {title, axis, ends, value, zero, unit, one, many, names}}` of the steps whose features are not read as pairs:
#: the forest's title, what its axis is the difference of, `(lower, higher)` in words, one sample's axis and what 0
#: is on it, the effect's `unit` ("points" for a share), and what one feature is called, and many. `names`: SCIMAP
#: Pro's own column names in the page's words; `parts`: the words an `A::B` name is said with; `every`: what `::all`
#: is said as.
VALUES = {
    "hotspots": {"title": "Difference in the share of hot and cold cells", "axis": "Difference in share of cells",
                 "ends": ("less", "more"), "value": "Share of cells", "unit": "points", "one": "Hotspot",
                 "many": "shares", "parts": "{0}: {1}"},
    "hotspots_together": {"title": "Difference in the share of cells in shared hotspots",
                          "axis": "Difference in share of cells", "ends": ("less", "more"), "value": "Share of cells",
                          "unit": "points", "one": "Shared hotspots", "many": "shares"},
    "hotspots_overlap": {"title": "Difference in how often hotspots meet, against chance",
                         "axis": "Log2 difference against chance", "ends": ("less often", "more often"),
                         "value": "Log2 shared against chance", "zero": "chance", "unit": "times",
                         "effect": "share hotspots, against chance, {0} as often",
                         "one": "Pair", "many": "pairs", "parts": "{0} + {1}"},
    "boundary": {"title": "Difference in how much of each region is at an edge",
                 "axis": "Difference in share of the region", "ends": ("less", "more"), "value": "Share of the region",
                 "unit": "points", "one": "Edge", "many": "edges", "parts": "{0}, edge facing {1}"},
    "boundary_edge": {"title": "Difference in who stands at the edge",
                      "axis": "Log2 difference in cells, against expected", "ends": ("fewer", "more"),
                      "value": "Log2 cells against expected", "zero": "as expected", "unit": "ratio",
                      "one": "Cell type", "many": "scores", "parts": "{0}, {1}"},
    "proximity": {"title": "Difference in the shared zone", "axis": "Difference in share of cells",
                  "ends": ("less", "more"), "value": "Share of cells", "unit": "points", "one": "Score",
                  "many": "scores", "names": {"Proximity Volume": "All cells in the zone",
                                              "Proximity Density": "Chosen cell types in the zone"}},
    "proximity_overlap": {"title": "Difference in how much they share the same spots, against chance",
                          "axis": "Log2 difference against chance", "ends": ("less", "more"),
                          "value": "Log2 zone against chance", "zero": "chance", "unit": "times",
                          "effect": "share the same spots, against chance, {0} as much", "one": "Cell types",
                          "many": "sets"},
    "aggregates": {"title": "Difference in the share of each type's cells in a patch",
                   "axis": "Difference in share of its cells", "ends": ("less", "more"),
                   "value": "Share of its cells in a patch", "unit": "points", "one": "Cell type",
                   "many": "cell types"},
    "aggregates_chance": {"title": "Difference in how much each type gathers in patches, against chance",
                          "axis": "Difference in share, chance taken off", "ends": ("less", "more"),
                          "value": "Share in a patch, above chance", "zero": "chance", "unit": "points",
                          "one": "Cell type", "many": "cell types"},
    "aggregates_density": {"title": "Difference in patches per mm²", "axis": "Difference in patches per mm²",
                           "ends": ("fewer", "more"), "value": "Patches per mm²", "unit": "patches per mm²",
                           "one": "Cell type", "many": "cell types"},
    "aggregates_size": {"title": "Difference in the size of patches", "axis": "Difference in cells per patch",
                        "ends": ("smaller", "larger"), "value": "Cells in the median patch",
                        "unit": "cells in the median patch", "one": "Cell type", "many": "cell types"},
    # `{0} near {1}`: the share of one type's cells with the other within the step's Count within (`value` says it).
    "distance_within": {"title": "Difference in the share of cells near the other type",
                        "axis": "Difference in share of cells", "ends": ("less", "more"), "value": "Share of cells",
                        "unit": "points", "one": "Pair", "many": "pairs", "parts": "{0} near {1}"},
    "interaction_areas": {"title": "Difference in the share of the tissue where two types meet, above chance",
                          "axis": "Difference in share of the tissue", "ends": ("less", "more"),
                          "value": "Share of the tissue, above chance", "zero": "chance", "unit": "points",
                          "one": "Pair", "many": "pairs", "parts": "{0} and {1}"},
    "boundary_along": {"title": "Difference in the share of the edge where a type gathers, above chance",
                       "axis": "Difference in share of the edge", "ends": ("less", "more"),
                       "value": "Share of the edge, above chance", "zero": "chance", "unit": "points",
                       "one": "Cell type", "many": "cell types", "parts": "{0}, {1}"},
    # `PD-1::PD-L1::CD8 T cell`: read as a polarization pair (`name`).
    "polarization_toward": {"title": "Difference in the share of cells pointing toward",
                            "axis": "Difference in share of cells", "ends": ("less toward", "more toward"),
                            "value": "Share pointing toward minus away", "zero": "no direction", "unit": "points",
                            "one": "Pair", "many": "pairs"},
    "hotspots_area_share": {**_COVER, "one": "Hotspot"},
    "aggregates_area_share": dict(_COVER),
    "proximity_area_share": {**_COVER, "one": "Zone", "many": "zones"},
    "gradients": {"title": "Difference in the trend with distance", "axis": "Difference in trend (Spearman rho)",
                  "ends": ("falls more with distance", "rises more with distance"),
                  "value": "Trend with distance (Spearman rho)", "zero": "no trend", "said": "trend with distance",
                  # Read inside each cell type: `PD-L1::Macrophage`, and `PD-L1::all` over every cell.
                  "every": " in all cells", "parts": "{0} in {1}", "one": "Marker", "many": None},
    "svg": {"title": "Difference in spatial patterning", "axis": "Difference in Moran's I",
            "ends": ("less patterned", "more patterned"), "value": "Moran's I", "zero": "no pattern",
            "said": "Moran's I", "one": "Marker", "many": None},
    # `8::EPCAM`: how well a gene tells its group's cells from the other cells of the same patient (`name` says it).
    "markers": {"title": "Difference in how well each marker sets its group apart", "axis": "Difference in AUROC",
                "ends": ("sets it apart less", "sets it apart more"), "value": "AUROC against the other cells",
                "said": "AUROC", "one": "Marker", "many": "markers"},
    "composition": {"title": "Difference in what the regions hold", "axis": "Log2 difference between the groups",
                    "ends": ("fewer there", "more there"), "value": "Log2 region against its reference",
                    "zero": "same in both", "unit": "times", "effect": "against the whole image, {0} as many",
                    "one": "Cell type", "many": "comparisons", "parts": "{1} in {0}"},
    "expression": {"title": "Difference between the two regions", "axis": "Difference in the log difference",
                   "ends": ("lower there", "higher there"), "value": "Log difference between the regions",
                   "zero": "same in both", "said": "difference between the regions", "one": "Marker", "many": None,
                   "parts": "{1} in {0}"},
    "density": {"title": "Difference in cells per mm²", "axis": "Difference in cells per mm²",
                "ends": ("fewer", "more"), "value": "Cells per mm²", "unit": "per mm²", "one": "Cell type",
                "many": "cell types"},
    # A function without its own card: its values per cell (a gene program's use, a pathway's activity) as each
    # sample's mean, or its value per sample.
    "function": {"title": "Difference between the groups", "axis": "Difference in the mean value",
                 "ends": ("lower", "higher"), "value": "Mean value", "said": "mean value", "one": "Value", "many": "values"},
}
#: The results of one value per gene, hundreds or thousands of them: nearly all tie at the lowest p a small cohort can
#: reach, so a comparison ranks the passing first and the rest by size.
MANY = frozenset({"svg", "markers"})
#: Results a step keeps beside its own, each with a per-image table: `{tool: {suffix: what it is called}}`.
BEYOND = "_overlap"
#: The suffix of a distance result measured against its label shuffles (`sp.spatialDistance` with shuffles), and of
#: the share in patches with chance taken off (`sp.spatialAggregate`).
CHANCE = "_chance"
#: The suffix of a Spatial distance step's share of cells within a distance (`sp.spatialDistance(within=)`). Read
#: against chance too (`has_chance`), as the distance itself is.
NEAR = "_within"
#: The suffixes of the share of the tissue where two types meet, of the edge where a type gathers (`tissueshare.py`),
#: and of the tissue a step's places cover.
AREAS, ALONG = "_areas", "_along"
COVER, COVER_SHARE = "_area", "_area_share"
PARTS = {"distance": {NEAR: "share within {reach}"},
         "interaction": {AREAS: "share of the tissue where they meet"},
         "boundary": {ALONG: "share of the edge"},
         "polarization": {"_toward": "share pointing toward"},
         "hotspots": {"_together": "shared hotspots", BEYOND: "shared, against chance",
                      COVER_SHARE: "shared, share of the tissue"},
         "proximity": {BEYOND: "the zone, against chance", COVER_SHARE: "the zone, share of the tissue"},
         "aggregates": {CHANCE: "in patches, against chance", "_density": "patches per mm²",
                        "_size": "size of patches", COVER_SHARE: "patches, share of the tissue"}}
#: The steps whose stored result the Statistics tools read (cell density is computed by the comparison itself).
COMPARED = frozenset({*WORDS, *VALUES} - {"density", "boundary_edge",
                                          *(f"{t}{part}" for t, parts in PARTS.items() for part in parts)})
#: The suffix of a Boundaries result's second table: each cell type at one region's edge (`sp.boundaryAnalysis(focus=)`).
#: It is offered beside the first as a result of its own.
EDGE = "_edge"
#: The group of a polarization pair read in every cell (`PD-1::PD-L1::all`), and how a form offers it.
EVERY, EVERY_SAID = "all", "All cells"
_IN_EVERY = re.compile(rf"{SEPARATOR}{EVERY}(?![\w-])(?! \w)")


def step_of(document, result) -> tuple:
    """`(cell, suffix)` of the step a result came from: its own (`""`) or one of its `PARTS`. `(None, "")` for one no
    step of this notebook made."""
    for cell in (document or {}).get("cells") or []:
        label = ((cell.get("run") or {}).get("effective") or {}).get("label")
        if label and label == result:
            return cell, ""
    for cell in (document or {}).get("cells") or []:
        label = ((cell.get("run") or {}).get("effective") or {}).get("label")
        part = next((k for k in PARTS.get(cell.get("tool"), ()) if label and f"{label}{k}" == result), None)
        if part:
            return cell, part
    return None, ""


def part_said(document, result, work=None) -> str | None:
    """How a picker names one of a step's `PARTS`: "hotspots: shared, against chance"."""
    cell, part = step_of(document, result)
    if not part:
        return None
    eff = cell["run"]["effective"]
    return f"{eff['label']}: " + PARTS[cell["tool"]][part].format(reach=reach_said(eff.get("kwargs"), work))


def step_said(document, result, work=None) -> str | None:
    """How a picker names a spatial result: by the step it came from, never its key ("08 Spatial distance",
    "08 Spatial distance: share within 12 µm")."""
    from plexora.plugins.scimap.server.tools import TOOLS

    base = result[:-len(EDGE)] if str(result).endswith(EDGE) else None
    cell, part = step_of(document, result)
    edge = cell is None and base is not None
    if edge:
        cell, part = step_of(document, base)
    if cell is None:
        return None
    number = next(i for i, c in enumerate(document["cells"], 1) if c is cell)
    said = f"{number:02d} {(TOOLS.get(cell.get('tool')) or {}).get('name') or cell.get('tool')}"
    if edge:
        return f"{said}: who stands at the edge"
    if part:
        reach = reach_said(cell["run"]["effective"].get("kwargs"), work)
        return f"{said}: " + PARTS[cell["tool"]][part].format(reach=reach)
    return said


def reach_said(kwargs, work=None) -> str:
    """A Spatial distance step's Count within in words: "20 µm", "6.5 µm" for 20 px of 0.325 µm, or "20 px"."""
    from plexora.plugins.scimap.server import tools, views

    try:
        reach = float((kwargs or {}).get("within"))
    except (TypeError, ValueError):
        return "a distance"
    unit = tools._run_unit(kwargs, work)  # noqa: SLF001
    size = views._um_per_px(work or {}) if unit == "px" else None  # noqa: SLF001
    return f"{reach * size:.3g} µm" if size else f"{reach:g} {unit}"


def describe(document, work, result, measured=None) -> dict:
    """`{tool, chance}` of a spatial result: the step that made it, and whether its distances are read against
    chance (the default wherever the step holds them: a plain distance falls when a kind is only more common)."""
    cell, part = step_of(document, result)
    if cell is None and str(result).endswith(CHANCE):
        return describe(document, work, str(result)[:-len(CHANCE)], measured)  # the same step's, against chance
    tool = f"{cell.get('tool')}{part}" if cell else None
    if tool is None and str(result).endswith(EDGE):
        whole = describe(document, work, str(result)[:-len(EDGE)])
        if whole["tool"] == "boundary":
            return {"tool": "boundary_edge", "chance": False}
    chance = tool in ("distance", f"distance{NEAR}") and measured != "distance" and has_chance(work, result)
    # Geary's C runs the other way: a patterned gene has a low one.
    flipped = tool == "svg" and any(str(((c["run"]["effective"] or {}).get("kwargs") or {}).get("method")) == "geary"
                                    for c in (document or {}).get("cells") or []
                                    if (((c.get("run") or {}).get("effective") or {}).get("label")) == result)
    out = {"tool": tool, "chance": bool(chance), **({"statistic": "geary"} if flipped else {})}
    if tool == f"distance{NEAR}":
        out["reach"] = reach_said(cell["run"]["effective"].get("kwargs"), work)
    if tool == "markers":
        out["of"] = str((cell["run"]["effective"].get("kwargs") or {}).get("groupBy") or "")
    if tool in ("composition", "expression"):
        # Which region is held against which: "Tumor against Stroma".
        k = cell["run"]["effective"].get("kwargs") or {}
        out["beside"] = next((str(v) for v in (k.get("reference"), k.get("roiReference")) if v), None)
        out["target"] = str(k.get("target")) if k.get("target") else None
        out["per_area"] = k.get("measure") == "density"
        out["within"] = bool(k.get("cellType"))
    if tool == f"proximity{BEYOND}":
        # The whole set in few words: "CD8 T cell + Macrophage + Treg" is wider than a row.
        kinds = [str(k) for k in ((cell["run"]["effective"].get("kwargs") or {}).get("proximity")) or ()]
        if len(kinds) > 2:
            out["whole"] = [" + ".join(kinds), f"All {len(kinds)} together"]
    return out


def value(pairs) -> dict | None:
    """The `VALUES` entry of a result that is not read as pairs, with Geary's C said the right way round."""
    entry = VALUES.get((pairs or {}).get("tool"))
    if entry and pairs.get("statistic") == "geary":
        return {**entry, "axis": "Difference in Geary's C", "ends": entry["ends"][::-1], "value": "Geary's C",
                "said": "Geary's C", "zero": None}
    if entry and pairs.get("tool") == f"distance{NEAR}":
        near = f"within {pairs.get('reach') or 'a distance'}"
        beyond = ", above chance" if pairs.get("chance") else ""
        return {**entry, "title": f"Difference in the share of cells with the other type {near}{beyond}",
                "axis": f"Difference in share {near}{beyond}", "value": f"Share {near}{beyond}",
                "zero": "chance" if pairs.get("chance") else None}
    if entry and pairs.get("tool") == "composition":
        beside = f"against {pairs['beside']}" if pairs.get("beside") else "against the whole image"
        many = "as many per mm²" if pairs.get("per_area") else "as many"
        return {**entry, "effect": f"{beside}, {{0}} {many}", "value": f"Log2 {beside}"}
    if entry and pairs.get("tool") == "expression" and pairs.get("beside"):
        said = f"{pairs.get('target') or 'The region'} against {pairs['beside']}"
        return {**entry, "title": f"Difference in {said}", "value": f"Log difference, {said}", "said": said,
                **({"many": "marker and cell type pairs"} if pairs.get("within") else {})}
    return entry


def noun(pairs, many=True, markers="markers") -> str:
    """What the features of a spatial result are called: "pairs", "hotspots", "genes"."""
    entry = value(pairs)
    if entry is None:
        return "pairs" if many else "Pair"
    if entry["many"] is None:
        return markers if many else (markers[:-1] if markers.endswith("s") else markers).capitalize()
    return entry["many"] if many else entry["one"]


def is_share(pairs) -> bool:
    """Whether one sample's value is a share of its cells, read as a percentage."""
    return (value(pairs) or {}).get("unit") == "points"


def is_paired(pairs) -> bool:
    """Whether each of its features is a pair of labels (which hotspots meet)."""
    return (value(pairs) or {}).get("many") == "pairs"


def has_chance(work, result) -> bool:
    """Whether a distance result also holds its distances against chance: one step, read either way. The patches of
    Cell aggregates against chance are a result of their own (`PARTS`)."""
    held = {str(k) for k in (work or {}).get("uns") or []}
    return f"{result}{CHANCE}_samples" in held and f"{result}_patches" not in held


def name(feature, pairs) -> str:
    """`Epithelial::Macrophage` as the page says it. A polarization pair has a third part, the cells it was read
    in: `PD-1::PD-L1::CD8 T cell` is "PD-1 toward PD-L1 in CD8 T cell", and in all cells "PD-1 toward PD-L1"."""
    text = str(feature)
    entry = value(pairs)
    if entry and pairs.get("tool") == "markers" and SEPARATOR in text:
        from plexora.plugins.scimap.server.headlines import feature_name

        # A sample table's column cannot hold a slash: CCL3/L1 is stored as CCL3|L1.
        group, _, gene = text.replace("|", "/").partition(SEPARATOR)
        return f"{gene} in {feature_name(group, pairs.get('of'))}"
    if entry and pairs.get("tool") != "polarization_toward":
        text = _IN_EVERY.sub(entry["every"], text) if entry.get("every") else text
        if pairs.get("whole"):
            text = text.replace(*pairs["whole"])
        for own, said in (entry.get("names") or {}).items():
            text = text.replace(own, said)
        first, _, second = text.partition(SEPARATOR)
        return entry["parts"].format(first, second) if second and entry.get("parts") else text
    if SEPARATOR in text and str((pairs or {}).get("tool")).startswith("polarization"):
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
    if value(pairs):
        return value(pairs)["title"]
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
    elif value(pairs):
        what, (low, high) = f"{value(pairs)['axis']} (95% CI)", value(pairs)["ends"]
    else:
        return None
    return f"← {low} in {group}    {what}    {high} in {group} →" if group else what


def ends(pairs) -> tuple:
    """Which way is which of a pair's difference: `(low, high)`."""
    if value(pairs):
        return value(pairs)["ends"]
    return {"distance": ("closer", "farther"), "interaction": ("less often", "more often"),
            "polarization": ("less toward", "more toward")}.get(
        (pairs or {}).get("tool"), ("lower", "higher"))


def value_axis(pairs, unit="px") -> tuple:
    """`(title, zero)` of the axis one sample's value is read on: what it is, and what 0 means on it (None when it
    means nothing special)."""
    tool = (pairs or {}).get("tool")
    if value(pairs):
        return value(pairs)["value"], value(pairs).get("zero")
    if tool == "distance":
        return ("Log2 distance against chance", "chance") if pairs.get("chance") else (f"Distance ({unit})", None)
    if tool == "interaction":
        return "Log2 neighbors against chance", "chance"
    return ("Polarization score", "no direction") if tool == "polarization" else ("Value per sample", None)


def points(share, sign="") -> str:
    """A share's difference in points: "0.42", "3.1", "27"."""
    size = 100 * share
    return format(size, f"{sign}.0f" if abs(size) >= 9.95 else f"{sign}.2g")


def effect(size, pairs, unit="px", um_per_px=None) -> str | None:
    """A difference in words: "0.61x the distance", "1.8x as often", "14 µm shorter" (px where the size of a
    pixel is not given)."""
    from plexora.plugins.scimap.server.headlines import plain, times

    tool = (pairs or {}).get("tool")
    entry = value(pairs)
    if size is None or not (entry or tool in WORDS):
        return None
    if entry:
        low, high = entry["ends"]
        if entry.get("unit") == "ratio":
            return f"{times(size)} the cells (against expected)"
        if entry.get("unit") == "times":
            return entry["effect"].format(times(size))
        if entry.get("unit") == "points":
            return f"{points(abs(size))} points {low if size < 0 else high}"
        if entry.get("unit"):
            return f"{plain(abs(size), '')} {'fewer' if size < 0 else 'more'} {entry['unit']}"
        return f"{entry['said']} {abs(size):.2g} {'lower' if size < 0 else 'higher'}"
    if tool == "polarization":
        return f"mean score {abs(size):.3g} {'lower' if size < 0 else 'higher'}"
    if tool == "interaction":
        return f"neighbors {times(size)} as often"
    if pairs.get("chance"):
        return f"{times(size)} the distance, against chance"
    far = abs(size)
    if um_per_px and unit == "px":
        far, unit = far * um_per_px, "µm"
    return f"{far:.3g} {unit} {'shorter' if size < 0 else 'longer'}"


def interval(lo, hi, pairs, unit="px") -> str | None:
    from plexora.plugins.scimap.server.headlines import plain, times

    if lo is None or hi is None:
        return None
    entry = value(pairs)
    if entry and entry.get("unit") in ("ratio", "times"):
        return f"{times(lo)} to {times(hi)}"
    if entry:
        return (f"{points(lo, '+')} to {points(hi, '+')} points" if entry.get("unit") == "points"
                else f"{plain(lo)} to {plain(hi)}" + (f" {entry['unit']}" if entry.get("unit") else ""))
    logged = (pairs or {}).get("tool") == "interaction" or (pairs or {}).get("chance")
    return f"{times(lo)} to {times(hi)}" if logged else f"{lo:+.3g} to {hi:+.3g}" + (
        "" if (pairs or {}).get("tool") == "polarization" else f" {unit}")


def reword(node, pairs):
    """Every `A::B` inside a figure's JSON (labels, ticks, hovers, titles) in the page's words."""
    if isinstance(node, str):
        return name(node, pairs)
    if isinstance(node, list):
        return [reword(v, pairs) for v in node]
    if isinstance(node, dict):
        return {k: (v if k == "bdata" else reword(v, pairs)) for k, v in node.items()}
    return node
