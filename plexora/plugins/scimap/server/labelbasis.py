"""What a step's cell labels rest on (WP36: BIOLOGIST-R5-01, BIOLOGIST-R5-02, BIOLOGIST-R5-10).

The labels are never changed here. Cell types from gates shows a "Check these" list under its headline: the
markers read as unmeasured and the types that removes, the cells that carried two identities, the cells named
with a negative parent, the "likely" types with none of their own markers on the panel, the share a neighbor
decided, and the rare calls. Only Cell types says the share a neighbor decided (owner 2026-12-16): the spatial
steps after it do not repeat it. A leave-out Subset made earlier (`tl.subset`, nothing relabelled) still gives
both cell counts on a spatial step's headline, its chip and its export line.

The counts are SCIMAP Pro's (`sm.hl.markerGraph.checks`, read only); a release without it shows nothing.
"""

from __future__ import annotations

import re

#: The steps that read a label column and the cells' positions, and the argument that names the column.
SPATIAL = {"interaction": "phenotype", "distance": "phenotype", "neighborhoods": "phenotype",
           "region_enrichment": "feature", "svg": "groupBy"}

#: The neighbor rules, as SCIMAP Pro names them in `<label>_reason` (its `checks` says the same).
REASONS = ("RESOLVED_SPILL", "RESOLVED_NEIGHBOURS")

#: Types under this many cells are named in the Rare calls line (BIOLOGIST-R5-10; never folded).
RARE = 10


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


def neighbor_line(spatial) -> str:
    """"32 cells (<0.1%) labelled partly from their neighbors (spill 32)." Said on Cell types only (owner
    2026-12-16): the spatial steps that read these labels no longer repeat it."""
    parts = [f"spill {int(spatial.get('spill') or 0):,}"] if spatial.get("spill") else []
    if spatial.get("neighbors"):
        parts.append(f"neighbors {int(spatial['neighbors']):,}")
    detail = f" ({', '.join(parts)})" if parts else ""
    return (f"{_cells(spatial.get('cells') or 0)} ({_pct(spatial.get('share'))}) labelled partly from their "
            f"neighbors{detail}.")


def rare_line(groups) -> str | None:
    """"Rare calls: Endothelial (likely) 1 cell, Mast cell 7 cells." Types kept as they are."""
    rare = [g for g in groups or () if 0 < int(g.get("count") or 0) < RARE]
    if not rare:
        return None
    rare.sort(key=lambda g: int(g["count"]))
    return "Rare calls: " + ", ".join(f"{g['id']} {_cells(g['count'])}" for g in rare) + "."


#: The steps that count cells of a type per image: there a type its gate kept from being called reads 0.
COUNTS = ("composition", "compare", "mixed", "association", "survival", "loo", "response")

_absent: dict = {}


def absent(path, label, image) -> dict:
    """`{type: {images, markers, of}}`: the images where no cell has the type, nor its "(likely)", and a marker it is
    called by was read as unmeasured there. Its 0 says nothing about the tissue (2026-12-29: Macrophage 0% in 12 of 20
    images, on stacked bars and in a test between groups). `of`: the images in all. {} without a report."""
    import os

    import h5py
    import numpy as np
    from anndata.io import read_elem

    if not (path and label and image):
        return {}
    try:
        key = (str(path), label, image, os.stat(path).st_mtime_ns)
    except OSError:
        return {}
    if key in _absent:
        return _absent[key]
    rows = [r for r in (read(path, label) or {}).get("unmeasured") or () if r.get("types")]
    out = {}
    if rows:
        import pandas as pd

        with h5py.File(path, "r") as f:
            kinds, images = (pd.Categorical(read_elem(f["obs"][c])) for c in (label, image))
        names = [str(v) for v in images.categories]
        held = np.zeros((len(kinds.categories), len(names)), dtype=np.int64)
        ok = (kinds.codes >= 0) & (images.codes >= 0)
        np.add.at(held, (kinds.codes[ok], images.codes[ok]), 1)
        rests = {name: held[:, i].sum() for i, name in enumerate(names)}
        for kind in dict.fromkeys(t for r in rows for t in r["types"]):
            mine = [i for i, c in enumerate(kinds.categories) if str(c).split(" (")[0] == kind]
            count = held[mine].sum(axis=0) if mine else np.zeros(len(names))
            none = [n for i, n in enumerate(names) if count[i] == 0 and rests[n]]
            marks = [r for r in rows if kind in r["types"]]
            where = [n for n in none if any(not r.get("images") or n in map(str, r["images"]) for r in marks)]
            if where:
                out[kind] = {"images": where, "of": sum(1 for n in names if rests[n]),
                             "markers": [(r.get("channels") or [r["marker"]])[0] for r in marks
                                         if not r.get("images") or set(where) & set(map(str, r["images"]))]}
    if len(_absent) > 32:
        _absent.clear()
    _absent[key] = out
    return out


def _absent_line(kind, row, why=True) -> dict:
    """"Macrophage was not called in 12 of 20 images: its CD163 and CD68 gates look like background there. Its 0 there
    means not measured." The images on hover, the first gate linked."""
    marks = row["markers"]
    gates = f"its {_join(marks)} {'gate looks' if len(marks) == 1 else 'gates look'} like background"
    where = f" in {len(row['images'])} of {row['of']} images" if row["of"] > 1 else ""
    there = " there" if where else ""
    return {"kind": "computed", "marker": marks[0], "detail": ", ".join(row["images"]) if where else "",
            "text": f"{kind} was not called{where}: {gates}{there}. A 0{there} means not measured."}


def absent_note(body, tool_id, path, work, column) -> None:
    """On a step that counts the cell types per image: the types whose 0 is no count, said once. In place."""
    if tool_id not in COUNTS or not column:
        return
    try:
        found = absent(path, column, (work or {}).get("image_column") or "imageid")
    except Exception:  # noqa: BLE001 -- a note never costs a result
        return
    if not found:
        return
    said = _join([f"{kind} ({len(row['images'])} of {row['of']} images)" if row["of"] > 1 else kind for kind, row in found.items()])
    one = len(found) == 1
    body["check_these"] = [*(body.get("check_these") or []), {
        "kind": "computed", "text": f"Not measured, though counted as 0: {said}. {'Its gate looks' if one else 'Their gates look'} "
                                    "like background there. Move the gates, or leave those images out for "
                                    f"{'this type' if one else 'these types'}.",
        "marker": next(iter(found.values()))["markers"][0],
        "detail": "; ".join(f"{kind}: {', '.join(row['images'])}" for kind, row in found.items())}]


#: Why a cell has no type, from SCIMAP Pro's reason for each cell.
_NO_NAME = {"NO_POSITIVE_MARKER": "none", "ONLY_STATE_MARKERS": "state", "NOT_MEASURED": "none", "ONLY_SPILL": "none",
            "FOLDED_TO_UNKNOWN": "none", "REFUTED_SUPPORT_ONLY": "broken", "REQUIREMENT_NOT_MET": "broken",
            "NO_DEFINITION_MET": "broken"}
#: From this share of cells with no type, the step's check line says so first.
MANY_UNNAMED = 0.25
_NOT_MET = re.compile(r"not met \(([^)]*)\)")
_unnamed: dict = {}


def unnamed(path, label, unknown="Unknown") -> dict | None:
    """The cells with no type and why, from what SCIMAP Pro wrote for each: `{cells, of, share, none, state, excluded,
    partly, by, lacking}`. `none`: positive for no marker of a type; `state`: for state markers only; `excluded`: they fit
    a type but for a marker its rule excludes (`by`, most first); `partly`: they carry part of a rule (`lacking`)."""
    import os

    import h5py
    import pandas as pd
    from anndata.io import read_elem

    try:
        key = (str(path), label, unknown, os.stat(path).st_mtime_ns)
    except OSError:
        return None
    if key in _unnamed:
        return _unnamed[key]
    with h5py.File(path, "r") as f:
        if any(f"{label}{end}" not in f["obs"] for end in ("", "_reason", "_rationale")):
            return None
        kinds, why, said = (pd.Series(read_elem(f["obs"][f"{label}{end}"])).astype(str) for end in ("", "_reason", "_rationale"))
    bare = (kinds == unknown).to_numpy()
    out = {"cells": int(bare.sum()), "of": len(kinds), "share": float(bare.mean()) if len(kinds) else 0.0,
           "none": 0, "state": 0, "excluded": 0, "partly": 0}
    by, lacking = {}, {}
    for (reason, text), n in pd.DataFrame({"w": why[bare], "s": said[bare]}).groupby(["w", "s"]).size().items():
        what = _NO_NAME.get(reason, "none")
        if what != "broken":
            out[what] += int(n)
            continue
        clauses = _NOT_MET.findall(text)
        # A type it would be but for a "-": every marker its rule wants is there.
        kept_out = {m.strip()[: -len(" positive")] for c in clauses for m in c.split(",") if m.strip().endswith(" positive")
                    and not any(x.strip().endswith(" negative") for x in c.split(","))}
        lost = {m.strip()[: -len(" negative")] for c in clauses for m in c.split(",") if m.strip().endswith(" negative")}
        out["excluded" if kept_out else "partly"] += int(n)
        for m in kept_out or lost:
            held = by if kept_out else lacking
            held[m] = held.get(m, 0) + int(n)
    out["by"] = sorted(by.items(), key=lambda x: -x[1])
    out["lacking"] = sorted(lacking.items(), key=lambda x: -x[1])
    if len(_unnamed) > 32:
        _unnamed.clear()
    _unnamed[key] = out
    return out


def unnamed_line(found) -> str | None:
    """"47% of cells have no type: 17% carry no marker of one, 8% only state markers, 20% fit one but for a marker its rule
    excludes (SMA, CD4 and CD68)."""
    if not found or not found["cells"]:
        return None
    of = found["of"] or 1
    parts = [(found["none"], "carry no marker of one"), (found["state"], "carry only state markers"),
             (found["excluded"], "fit one but for a marker its rule excludes" + (f" ({_join([m for m, _n in found['by'][:3]])})" if found["by"] else "")),
             (found["partly"], "carry only part of a rule" + (f" (no {_join_or([m for m, _n in found['lacking'][:3]])})" if found["lacking"] else ""))]
    said = [f"{_pct(n / of)} {words}" for n, words in sorted(parts, key=lambda x: -x[0]) if n]
    return f"{_pct(found['share'])} of cells have no type: {', '.join(said)}."


def check_these(found, groups=None, n_images=1, absent=None) -> list[dict]:
    """The Check these list under Cell types from gates, each `{text, kind: "computed"}` with its number;
    `marker` on a line whose gate to open. [] when the report is clean and no type is rare."""
    out = []
    found = found or {}
    n = int(found.get("cells") or 0)
    # The types with no cell where their gate failed, a line each; then the other gates that failed, in one line.
    out += [_absent_line(kind, row) for kind, row in (absent or {}).items()]
    told = {m for row in (absent or {}).values() for m in row["markers"]}
    rest = [r for r in found.get("unmeasured") or () if (r.get("channels") or [r["marker"]])[0] not in told]
    if absent is not None and rest:
        marks = [(r.get("channels") or [r["marker"]])[0] for r in rest]
        many = [f"{m} ({len(r['images'])} of {n_images} images)" if n_images > 1 and r.get("images") else m
                for m, r in zip(marks, rest)]
        out.append({"kind": "computed", "marker": marks[0], "text":
                    f"{'Gate' if len(rest) == 1 else 'Gates'} that {'looks' if len(rest) == 1 else 'look'} like background, "
                    f"so not used there: {_join(many)}."})
    for row in (found.get("unmeasured") or ()) if absent is None else ():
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
    plain = parent_plain_line(found, beside=bool(likely))
    if plain:
        out.append(plain)
    lone = found.get("noOwnMarker") or []
    if lone:
        names = _join([f"{r['label']} {int(r['cells']):,}" for r in lone])
        out.append({"kind": "computed",
                    "text": f"{names}: none of {'its' if len(lone) == 1 else 'their'} own markers is on the panel; "
                            "the name is the most likely of the types the markers allow."})
    spatial = found.get("spatial") or {}
    if spatial.get("cells"):
        out.append({"kind": "computed", "text": neighbor_line(spatial)})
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


#: A negative parent marker is named when it reads negative in this share of the cells the first one does.
PARENT_SHARE = 0.05


def parent_plain_line(found, beside=False) -> dict | None:
    """The cells named with a negative parent whose label does not say "(likely)", with that marker and its gate:
    where the gate check blames the marker's gate, or the likely calls were merged (SCIMAP Pro's
    `parentNegativePlain`). "3,062 cells (91%) named although CD45 is negative: check its gate." `beside` the likely
    calls' line, only the cells it does not count. A SCIMAP Pro without the markers: the count alone."""
    n = int(found.get("cells") or 0)
    marks = [m for m in found.get("parentNegativePlain") or () if m.get("marker") and int(m.get("cells") or 0) > 0]
    if beside and not marks:
        return None
    k = int(marks[0]["cells"]) if beside else int(found.get("parentNegative") or 0)
    if not k:
        return None
    marks = [m for m in marks if int(m["cells"]) >= PARENT_SHARE * int(marks[0]["cells"])]
    if beside:
        marks = marks[:1]  # the count is the first marker's own
    which = _join_or([m["marker"] for m in marks[:PARENT_TYPES]]) if marks else "a parent marker"
    line = {"kind": "computed",
            "text": f"{k:,} {'more ' if beside else ''}{'cell' if k == 1 else 'cells'} ({_pct(k / n if n else 0)}) named "
                    f"although {which} is negative: check "
                    + ("its gate." if len(marks) == 1 else "their gates." if marks else "that marker's gate.")}
    if len(marks) == 1:
        line["marker"] = (marks[0].get("channels") or [marks[0]["marker"]])[0]
    return line


def _join_or(names) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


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
    """On a leave-out Subset made earlier, a spatial step's headline gives both cell counts. In place. The share
    a neighbor decided is said on Cell types only (owner 2026-12-16), never on the steps after it."""
    column = column_read(tool_id, eff)
    if not column:
        return
    gone = left_out(work)
    if gone and gone["label"] == column:
        said = (f"On {gone['of'] - gone['cells']:,} of {gone['of']:,} cells: the {gone['cells']:,} whose label was "
                "decided partly by neighbors are left out.")
        body["label_basis"] = {"column": column, "left_out": gone["cells"], "of": gone["of"]}
        _onto_headline(body, said)


def _onto_headline(body, said) -> None:
    head = body.get("headline")
    if isinstance(head, dict):
        body["headline"] = {**head, "rest": (str(head.get("rest") or "").rstrip() + " " + said)}
    else:
        body["notes"] = [*(body.get("notes") or []), {"kind": "basis", "computed": True, "text": said}]
