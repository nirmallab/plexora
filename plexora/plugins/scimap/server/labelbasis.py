"""What a step's cell labels rest on (WP36: BIOLOGIST-R5-01, BIOLOGIST-R5-02, BIOLOGIST-R5-10).

The labels are never changed here. Cell types from gates shows a "Check these" list under its headline: the
markers read as unmeasured and the types that removes, the cells that carried two identities, the cells named
with a negative parent, the "likely" types with none of their own markers on the panel, the share a neighbor
decided, and the rare calls. Every spatial step that reads such labels says the share a neighbor decided on its
headline and offers to leave those cells out: a Subset step (`tl.subset`, the Passed quality mechanism) that
the step then runs on.

The counts are SCIMAP Pro's (`sm.hl.markerGraph.checks`, read only); a release without it shows nothing.
"""

from __future__ import annotations

#: The steps that read a label column and the cells' positions, and the argument that names the column.
SPATIAL = {"interaction": "phenotype", "distance": "phenotype", "neighborhoods": "phenotype",
           "region_enrichment": "feature", "svg": "groupBy"}

#: What a neighbor-decided label does to each step's reading.
CONSEQUENCE = {
    "interaction": "contacts between cells of one kind are under-counted",
    "distance": "distances between cells of one kind read longer",
    "neighborhoods": "each neighborhood's mix partly reflects the labelling",
    "region_enrichment": "a kind's share in an ROI partly reflects the labelling",
    "svg": "patterns within a type partly reflect the labelling",
}

#: The neighbor rules, as SCIMAP Pro names them in `<label>_reason` (its `checks` says the same).
REASONS = ("RESOLVED_SPILL", "RESOLVED_NEIGHBOURS")

#: Types under this many cells are named in the Rare calls line (BIOLOGIST-R5-10; never folded).
RARE = 10

#: The data object the offer makes, and the offer's words.
SUBSET_NAME = "Without neighbor-decided cells"
OFFER = "Leave neighbor-decided cells out"


def read(path, label) -> dict | None:
    """SCIMAP Pro's counts for the labels in `label`, or None (no marker-graph result there, or a SCIMAP Pro
    without `hl.markerGraph.checks`)."""
    from plexora.plugins.scimap.server.adapter import scimappro

    try:
        reader = getattr(scimappro().hl.markerGraph, "checks", None)
        return reader(str(path), label) if reader else None
    except Exception:  # noqa: BLE001 -- a label without its record still shows; nothing is said of it
        return None


def _pct(share) -> str:
    value = 100.0 * float(share or 0.0)
    if 0 < value < 0.05:
        return "<0.1%"
    return f"{value:.0f}%" if value >= 10 else f"{value:.1f}%"


def _cells(n) -> str:
    from plexora.plugins.scimap.server import headlines

    return headlines.count(int(n), "cell")


def _join(names) -> str:
    names = [str(n) for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def spatial_text(spatial, consequence=None) -> str:
    """"37% of these labels were decided partly by neighbors (spill 22,302, neighbors 619)"."""
    text = (f"{_pct(spatial.get('share'))} of these labels were decided partly by neighbors "
            f"(spill {int(spatial.get('spill') or 0):,}, neighbors {int(spatial.get('neighbors') or 0):,})")
    return f"{text}: {consequence}." if consequence else text + "."


def rare_line(groups) -> str | None:
    """"Rare calls: Endothelial (likely) 1 cell, Mast cell 7 cells." Types kept as they are."""
    rare = [g for g in groups or () if 0 < int(g.get("count") or 0) < RARE]
    if not rare:
        return None
    rare.sort(key=lambda g: int(g["count"]))
    return "Rare calls: " + ", ".join(f"{g['id']} {_cells(g['count'])}" for g in rare) + "."


def check_these(found, groups=None, n_images=1) -> list[dict]:
    """The Check these list under Cell types from gates, each `{text, kind: "computed"}` with its number;
    `marker` on a line whose gate to open. [] when the report is clean and no type is rare."""
    out = []
    found = found or {}
    n = int(found.get("cells") or 0)
    for row in found.get("unmeasured") or ():
        where = (f" in {_join(row['images'])}" if row.get("images") and n_images > 1
                 and len(row["images"]) < n_images else "")
        text = (f"{_join(row['types'])} can't be called: {row['marker']} was read as unmeasured{where}"
                if row.get("types") else f"{row['marker']} was read as unmeasured{where}")
        if row.get("outside") is not None and row.get("within"):
            text += (f". {_pct(row['outside'])} of its {int(row.get('positive') or 0):,} positive cells are "
                     f"{'/'.join(row['within'])}-negative: its gate looks like background")
        channels = row.get("channels") or []
        out.append({"kind": "computed", "text": text + ".", "marker": channels[0] if channels else row["marker"]})
    conflicts = found.get("conflicts") or {}
    if conflicts.get("cells"):
        parts = [f"{int(conflicts.get('settled') or 0):,} settled by the conflict rules, at lower confidence"]
        if conflicts.get("guessed"):
            parts.append(f"{int(conflicts['guessed']):,} given the best guess")
        if conflicts.get("conflict"):
            parts.append(f"{int(conflicts['conflict']):,} left as conflict")
        out.append({"kind": "computed",
                    "text": f"{int(conflicts['cells']):,} cells ({_pct(conflicts['cells'] / n if n else 0)}) carried "
                            f"two incompatible identities: {'; '.join(parts)}."})
    likely = parent_negative_line(found)
    if likely:
        out.append(likely)
    elif found.get("parentNegative"):
        # No call took "(likely)" from it (the gate check blames that marker, or an older SCIMAP Pro): the count.
        k = int(found["parentNegative"])
        out.append({"kind": "computed",
                    "text": f"{k:,} {'cell' if k == 1 else 'cells'} ({_pct(k / n if n else 0)}) named although a "
                            "parent marker is negative: check that marker's gate."})
    lone = found.get("noOwnMarker") or []
    if lone:
        names = _join([f"{r['label']} {int(r['cells']):,}" for r in lone])
        out.append({"kind": "computed",
                    "text": f"{names}: none of {'its' if len(lone) == 1 else 'their'} own markers is on the panel; "
                            "the name is the most likely of the types the markers allow."})
    spatial = found.get("spatial") or {}
    if spatial.get("cells"):
        out.append({"kind": "computed", "text": spatial_text(spatial, "spatial steps on these labels say so")})
    rare = rare_line(groups)
    if rare:
        out.append({"kind": "computed", "text": rare})
    return out


#: The types named in the negative-parent line; the rest are counted.
PARENT_TYPES = 3


def parent_negative_line(found) -> dict | None:
    """WP37e (owner D22): the calls labelled "(likely)" because a working parent marker reads negative, summed by
    type in one line (SCIMAP Pro's `parentNegativeTypes` and `parentNegativeMarkers`): "Named although CD45 reads
    negative, so labelled (likely): Plasma cell 338, CD8 T cell 120, NK cells 3 and 2 more types (470 cells,
    0.8%)." `marker` links the gate when one marker accounts for them all. None when there are none."""
    types = [r for r in found.get("parentNegativeTypes") or () if int(r.get("cells") or 0) > 0]
    if not types:
        return None
    n = int(found.get("cells") or 0)
    k = sum(int(r["cells"]) for r in types)
    named = ", ".join(f"{r.get('name') or r.get('label')} {int(r['cells']):,}" for r in types[:PARENT_TYPES])
    rest = len(types) - PARENT_TYPES
    if rest > 0:
        named += f" and {rest} more {'type' if rest == 1 else 'types'}"
    marks = [m for m in found.get("parentNegativeMarkers") or () if m.get("marker")]
    # WP37g: more than PARENT_TYPES markers end "or n more", never dropped silently.
    more = len(marks) - PARENT_TYPES
    if more > 0:
        which = ", ".join(m["marker"] for m in marks[:PARENT_TYPES]) + f" or {more} more"
    else:
        which = " or ".join(m["marker"] for m in marks) if marks else "a parent marker"
    # `combine`: the result offers to rerun with these counted as their type (the builder's Merge likely calls,
    # `likely: ""`; owner 2026-12-11).
    line = {"kind": "computed", "combine": True,
            "text": f"Likely calls, named from their own markers although {which} "
                    f"{'read' if more > 0 else 'reads'} negative: {named} "
                    f"({k:,} {'cell' if k == 1 else 'cells'}, {_pct(k / n if n else 0)})."}
    if len(marks) == 1:
        channels = marks[0].get("channels") or []
        line["marker"] = channels[0] if channels else marks[0]["marker"]
    return line


def column_read(tool_id, eff) -> str | None:
    """The label column a spatial step reads, or None."""
    key = SPATIAL.get(tool_id)
    value = ((eff or {}).get("kwargs") or {}).get(key) if key else None
    return value if isinstance(value, str) and value else None


def is_leave_out(where) -> str | None:
    """The `<label>_reason` column of a Subset made by the offer, or None."""
    for column, rule in (where or {}).items():
        if (str(column).endswith("_reason") and isinstance(rule, dict)
                and set(REASONS) <= {str(v) for v in rule.get("not") or ()}):
            return str(column)
    return None


def left_out(work) -> dict | None:
    """`{cells, of, label}` when the step's data is a leave-out Subset: the cells left out and the cells of the
    data it was made from."""
    column = is_leave_out((work or {}).get("data_where"))
    of, here = (work or {}).get("data_from_cells"), (work or {}).get("n_cells")
    if not column or not isinstance(of, int) or not isinstance(here, int) or of < here:
        return None
    return {"cells": of - here, "of": of, "label": column[: -len("_reason")]}


def chip(work) -> str | None:
    gone = left_out(work)
    return f"Without {gone['cells']:,} neighbor-decided cells" if gone else None


def annotate(body, tool_id, eff, path, work) -> None:
    """A spatial step's headline: the share of its labels a neighbor decided, with the offer to leave them out;
    on a leave-out Subset, both cell counts instead. In place."""
    column = column_read(tool_id, eff)
    if not column:
        return
    gone = left_out(work)
    if gone and gone["label"] == column:
        said = (f"On {gone['of'] - gone['cells']:,} of {gone['of']:,} cells: the {gone['cells']:,} whose label was "
                "decided partly by neighbors are left out.")
        body["label_basis"] = {"column": column, "left_out": gone["cells"], "of": gone["of"]}
        _onto_headline(body, said)
        return
    found = read(path, column)
    spatial = (found or {}).get("spatial") or {}
    if not spatial.get("cells"):
        return
    text = spatial_text(spatial, CONSEQUENCE.get(tool_id))
    body["label_basis"] = {"column": column, **{k: spatial.get(k) for k in ("spill", "neighbors", "cells",
                                                                           "share")}}
    note = {"kind": "basis", "computed": True, "text": text,
            "leave_out": {"label": OFFER, "tool": "subset", "data_id": (work or {}).get("data_id") or "main",
                          "params": {"where": {spatial.get("column") or f"{column}_reason":
                                               {"not": list(spatial.get("reasons") or REASONS)}},
                                     "name": SUBSET_NAME}}}
    body["notes"] = [*(body.get("notes") or []), note]
    contract = body.get("contract")
    if isinstance(contract, dict):
        contract["labels_by_neighbors"] = spatial.get("share")


def _onto_headline(body, said) -> None:
    head = body.get("headline")
    if isinstance(head, dict):
        body["headline"] = {**head, "rest": (str(head.get("rest") or "").rstrip() + " " + said)}
    else:
        body["notes"] = [*(body.get("notes") or []), {"kind": "basis", "computed": True, "text": said}]
