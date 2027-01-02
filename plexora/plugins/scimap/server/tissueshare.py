"""In how much of the tissue something happens: "6% of the tissue, beyond chance; 82% could be tested".

- Cell-cell interaction (`sp.spatialCooccurrence(areaSize=)`): the squares of tissue where two types meet.
- Boundaries (`sp.boundaryAnalysis(stretch=)`): the stretches of one region's edge where a type gathers.
- Hotspots, Proximity score, Cell aggregates (`tl.cellDensity(tissueShare=)`): the tissue their places cover.

SCIMAP Pro counts; this module sets what it is asked for and says what it found. A square passing its own test only
marks the map: the share is read against chance, and tests count images or patients.
"""
from __future__ import annotations

import functools

from plexora.plugins.scimap.server import resultpairs

#: The side of a square, in µm, a new step starts with: at 100 µm types of 5% each are read in 3% of a simulated tissue,
#: at 200 µm in 99%.
SIDE_UM = 200.0
#: A square is at least this many radii wide (SCIMAP Pro refuses a smaller one).
LEAST_RADII = 3
#: The side of the squares the covered tissue is counted in, in µm.
COVER_UM = 50.0
#: What each step asks and stores: its argument, its field, the table's suffix, the share in it, a feature's second half.
STEPS = {"interaction": {"call": ("sp.spatialCooccurrence", "areaSize"), "field": "area", "part": resultpairs.AREAS,
                         "share": "meets", "second": "neighbour_phenotype", "of": "tissue", "plot": "pl.spatialCooccurrence"},
         "boundary": {"call": ("sp.boundaryAnalysis", "stretch"), "field": "stretch", "part": resultpairs.ALONG,
                      "share": "gathers", "second": "place", "of": "edge", "plot": "pl.boundary"}}


def side_for(document, work, radius) -> float | int:
    """The side a new step starts with, in the unit its radius is in: 200 µm, or about seven radii where no pixel
    size is known."""
    from plexora.plugins.scimap.server import units

    scale = units.scale(document, work)
    per = 1.0 if scale.get("convert") else scale.get("microns_per_unit")
    radius = float(radius or 30)
    least = LEAST_RADII * radius
    if per:
        return units.kept(max(SIDE_UM, least * per), per)
    return int(round(max(7 * radius, least)))


def asked(tool_id, p, radius) -> dict:
    """The arguments of a step's call for its squares or stretches; {} when off or on an older SCIMAP Pro. Never under
    three radii wide: a Radius raised later raises them with it, and the step's settings line says the side used."""
    from plexora.plugins.scimap.server import install

    step = STEPS[tool_id]
    side = float(p.get(step["field"]) or 0)
    if side <= 0 or not install.has_param(*step["call"]):
        return {}
    return {step["call"][1]: max(side, LEAST_RADII * float(radius))}


def test_of(tool_id, label, replicate) -> dict:
    """The share above chance in each image against 0, each replicate counted once."""
    values = f"{label}{STEPS[tool_id]['part']}"
    across = f"{values}_across"
    return {"key": "tl.summarizeSamples", "label": across,
            "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
            "kwargs": {"values": values, "nullValue": 0.0, "replicateBy": replicate, "label": across, "recompute": True}}


def covered_by(label, column, names, document, work, image, xy) -> list:
    """`tl.cellDensity` on the column a step wrote: the share of each image's tissue its places cover, `names` saying
    which values count together. [] on an older SCIMAP Pro."""
    from plexora.plugins.scimap.server import install, units

    if not install.has_param("tl.cellDensity", "tissueShare") or not names:
        return []
    scale = units.scale(document, work)
    per = 1.0 if scale.get("convert") else scale.get("microns_per_unit")
    named = f"{label}{resultpairs.COVER}"
    # No pixel size: squares of about two rings of neighbors, in the coordinates' own unit.
    side = COVER_UM
    if not per:
        median = ((work or {}).get("spacing") or {}).get("median")
        per, side = 1.0, max(5.0 * float(median), 1.0) if median else COVER_UM
    return [{"key": "tl.cellDensity", "label": named, "role": "cover",
             "writes": [f"uns:{named}{end}" for end in ("", "_samples", "_params", "_share_samples", "_share_params")],
             "kwargs": {"phenotype": column, "imageId": image, "micronsPerUnit": float(per), "binSize": side,
                        "tissueShare": names, "label": named, "recompute": True, **xy}}]


def covered(path, label) -> dict:
    """`{name: {median, low, high, images}}`: the share of the tissue a step's places cover, over the images."""
    from plexora.plugins.scimap.server import results

    try:
        frame = results._samples_frame(path, f"{label}{resultpairs.COVER_SHARE}")  # noqa: SLF001
    except (KeyError, OSError):
        return {}
    out = {}
    for name in frame.columns:
        values = frame[name].astype(float).dropna()
        if str(name) != "nCells" and len(values):
            out[str(name)] = {"median": float(values.median()), "low": float(values.min()), "high": float(values.max()),
                              "images": int(len(values)), "by_image": {str(i): float(v) for i, v in values.items()}}
    return out


def covered_said(cover, what, sample="image") -> str | None:
    """"Shared hotspots cover 2.1% of the tissue in the median image (0% to 8.3%)." """
    if not cover:
        return None
    if cover["images"] < 2:
        return f"{what} {percent(cover['median'])} of the tissue."
    return (f"{what} {percent(cover['median'])} of the tissue in the median {sample} "
            f"({percent(cover['low'])} to {percent(cover['high'])}).")


def percent(share) -> str:
    """A share as a person reads it: 31%, 6.2%, 0%, <0.1%."""
    v = 100 * float(share)
    if v == 0:
        return "0%"
    if abs(v) < 0.1:
        return "<0.1%"
    return f"{v:.0f}%" if abs(v) >= 10 else f"{v:.2g}%"


@functools.lru_cache(maxsize=16)
def _read(path, stamp, label, tool_id) -> tuple:
    """`(rows, images)`: each pair (or type at a place) over the images, the furthest above chance first, and the images
    looked in. One groupby: 40 cell types over 300 images are a quarter of a million rows."""
    from plexora.plugins.scimap.server import results

    step = STEPS[tool_id]
    frame = results._uns_frame(path, f"{label}{step['part']}")  # noqa: SLF001
    table = frame[["tested", step["share"], "expected", "beyond", "significant"]].astype(float)
    table.columns = ["tested", "share", "expected", "beyond", "certain"]
    table["a"], table["b"] = frame["phenotype"].astype(str).to_numpy(), frame[step["second"]].astype(str).to_numpy()
    images = frame["image"].astype(str).to_numpy()
    read = table["beyond"].notna()
    table.loc[~read, ["share", "expected", "certain"]] = float("nan")
    table["read"], table["up"] = read, table["beyond"] > 0
    said = table.groupby(["a", "b"], sort=False).agg(
        images=("tested", "size"), read_in=("read", "sum"), above=("up", "sum"), tested=("tested", "median"),
        share=("share", "median"), expected=("expected", "median"), beyond=("beyond", "median"),
        certain=("certain", "median")).reset_index()
    rows = [{"key": f"{r['a']}{resultpairs.SEPARATOR}{r['b']}", "a": r["a"], "b": r["b"],
             **{k: int(r[k]) for k in ("images", "read_in", "above")},
             **{k: float(r[k]) if r[k] == r[k] else None for k in ("tested", "share", "expected", "beyond", "certain")}}
            for r in said.to_dict("records")]
    # Read in under half of the images the best read pair is: a rare type's one image led every plot (2026-12-29).
    most = max((r["read_in"] for r in rows), default=0)
    rows.sort(key=lambda r: (r["beyond"] is None, 2 * r["read_in"] < most, -(r["beyond"] or 0), -(r["share"] or 0)))
    first = next((r for r in rows if _apart(r) and r["read_in"]), None)
    best = None
    if first:
        mine = ((table["a"] == first["a"]) & (table["b"] == first["b"]) & read).to_numpy()
        best = str(images[mine][table["beyond"].to_numpy()[mine].argmax()])
    return rows, results.natural(sorted(set(images))), best


def _apart(row) -> bool:
    """Not a type with itself, nor with its own "(likely)" calls, nor with the cells that got no type."""
    from plexora.plugins.scimap.server.headlines import two_types

    return two_types(row["a"], row["b"])


def _held(path, label, tool_id) -> tuple:
    import os

    try:
        return _read(str(path), os.stat(path).st_mtime_ns, label, tool_id)
    except (KeyError, OSError):
        return [], [], None


def found(path, label, tool_id, work=None, eff=None) -> dict | None:
    """What a step found of the tissue or the edge, each pair (or type at a place) the median over the images:
    `{rows, across, side, fixed, of}`, those furthest above chance first. None for a step without it."""
    from plexora.plugins.scimap.server import results

    step = STEPS[tool_id]
    rows = [{**r, "p_adjusted": None, "n": None} for r in _held(path, label, tool_id)[0]]
    if not rows:
        return None
    tests, across = results._tested_across(  # noqa: SLF001
        path, f"{label}{step['part']}_across", work, "signed-rank, each one's share above chance against 0")
    for row in rows if tests is not None else ():
        test = tests.loc[row["key"]] if row["key"] in tests.index else None
        if test is not None and str(test.get("test", "")) != "insufficient":
            row.update(p_adjusted=results._finite_num(test.get("pval_adj")), n=int(test.get("n") or 0))  # noqa: SLF001
    k = (eff or {}).get("kwargs") or {}
    return {"rows": rows, "across": across, "of": step["of"], "side": k.get(step["call"][1]),
            "fixed": [str(v) for v in k.get("fixed") or ()]}


def order(path, label, tool_id) -> dict:
    """What the views offer and open on: `pairs`, those some image could be read for, the furthest above chance first
    and a type with itself after the rest; the `images` looked in; the one where the first is most above chance."""
    rows, images, best = _held(path, label, tool_id)
    return {"pairs": [r["key"] for r in sorted((r for r in rows if r["read_in"]),
                                               key=lambda r: (not _apart(r), r["a"] == r["b"]))],
            "images": images, "best": best}


@functools.lru_cache(maxsize=256)
def _best(path, stamp, label, tool_id, key) -> str | None:
    from plexora.plugins.scimap.server import results

    step = STEPS[tool_id]
    frame = results._uns_frame(path, f"{label}{step['part']}")  # noqa: SLF001
    a, _, b = str(key).partition(resultpairs.SEPARATOR)
    mine = frame[(frame["phenotype"].astype(str) == a) & (frame[step["second"]].astype(str) == b) & frame["beyond"].notna()]
    return str(mine["image"].iloc[int(mine["beyond"].astype(float).to_numpy().argmax())]) if len(mine) else None


def best_image(path, label, tool_id, key) -> str | None:
    """The image where one pair (or type at a place) is furthest above chance: what its map opens on."""
    import os

    try:
        return _best(str(path), os.stat(path).st_mtime_ns, label, tool_id, str(key))
    except (KeyError, OSError):
        return None


def turned(key) -> str:
    """A pair the other way round: "A::B" as "B::A"."""
    one, _, two = str(key).partition(resultpairs.SEPARATOR)
    return f"{two}{resultpairs.SEPARATOR}{one}"


def named(key, tool_id, focus=None, column=None) -> str:
    """One of them in words: "CD8 T cell and Macrophage", "CD8 T cell just outside Tumor"."""
    from plexora.plugins.scimap.server.headlines import cells_of, feature_name

    one, _, two = str(key).partition(resultpairs.SEPARATOR)
    one = feature_name(one, column)
    if tool_id == "boundary":
        return f"{one} just {'inside' if two == 'inner edge' else 'outside'} {focus or 'the region'}"
    two = feature_name(two, column)
    return f"{cells_of(one)} with each other" if one == two else f"{one} and {two}"


#: Under this share of the tissue tested, the short sentence says so too.
MOSTLY = 0.9


def said(row, held, tool_id, *, focus=None, column=None, sample="image", brief=False) -> str:
    """One row as a sentence, the share that could be tested always with it: "CD8 T cell and Macrophage meet in 6% of
    the tissue, beyond chance; 82% could be tested". `brief`, under a step's headline: the FDR share is left to the
    plot, and the share tested is said only where much of the tissue was not."""
    of, name = held["of"], named(row["key"], tool_id, focus, column)
    name = name[:1].upper() + name[1:]
    many = " in the median " + sample if row["images"] > 1 else ""
    if row["beyond"] is None:
        return f"{name}: no square held enough cells of both to test." if tool_id == "interaction" else \
            f"{name}: no stretch held enough cells to test."
    does = "meet in" if tool_id == "interaction" else "gather along"
    could = f"{percent(row['tested'])} could be tested"
    if brief:
        both = "both" if tool_id == "interaction" else "them"
        could = f"only {percent(row['tested'])} of it held enough of {both} to test"
    whole = brief and row["tested"] >= MOSTLY
    if row["beyond"] <= 0:
        return f"{name} {does} no more of the {of} than chance gives{many}{'' if whole else '; ' + could}."
    if brief:
        return f"{name} {does} {percent(row['beyond'])} of the {of}, above chance{many}{'' if whole else '; ' + could}."
    sure = "" if row.get("certain") is None else f" ({percent(row['certain'])} at 5% FDR)"
    return f"{name} {does} {percent(row['beyond'])} of the {of}, above chance{many}{sure}; {could}."


def tested_said(row, held) -> str | None:
    """What a share above chance is worth across the images or patients: set against chance inside each image, it is
    a lead (`headlines.seen_against`), and its p stays in the table."""
    from plexora.plugins.scimap.server.headlines import INSIDE_SAID, plural

    across = held.get("across") or {}
    if row["beyond"] is None or not across.get("n"):
        return None
    units = f"{across['n']} {plural(across['n'], across['unit'])}"
    if not across.get("can_reach_alpha"):
        return f"With {units} the test cannot reach p below 0.05: this describes."
    return None if row.get("p_adjusted") is None else INSIDE_SAID


def note(held, tool_id, lead=None, *, focus=None, column=None, sample="image") -> str | None:
    """The line under a step's headline: the pair it leads with, else the one furthest above chance."""
    rows = [r for r in (held or {}).get("rows") or () if r["read_in"]]
    if not rows:
        return None
    keys = {frozenset(lead)} if lead and tool_id == "interaction" else {tuple(lead)} if lead else set()
    pick = next((r for r in rows if (frozenset((r["a"], r["b"])) if tool_id == "interaction" else (r["a"], r["b"])) in keys),
                None) or next((r for r in rows if _apart(r)), rows[0])
    return said(pick, held, tool_id, focus=focus, column=column, sample=sample, brief=True)


def facts(body, tool_id, view_id, opts, *, sample="image", column=None) -> tuple:
    """`(facts, caveats, could)` as plain sentences for the three views of a step's squares or stretches."""
    held = body["share_of"]
    focus = body.get("focus")
    rows = [r for r in held["rows"] if r["read_in"]]
    asked = str((opts or {}).get("area_pair") or "")
    pick = next((r for r in rows if r["key"] in (asked, turned(asked))), None)
    if pick is None or view_id == "areas":
        pick = next((r for r in rows if _apart(r)), rows[0] if rows else None)
    if pick is None:
        return [f"No {'square' if tool_id == 'interaction' else 'stretch'} held enough cells to test."], [], None
    out = [said(pick, held, tool_id, focus=focus, column=column, sample=sample)]
    if pick["images"] > 1:
        out.append(f"Above chance in {pick['above']} of the {pick['read_in']} {sample}s that could be tested.")
    out.append(tested_said(pick, held))
    if tool_id == "interaction":
        caveats = [("Kept in place when chance was measured: " + ", ".join(held["fixed"]) + ".") if held["fixed"] else
                   "Types kept out of one structure, such as tumor nests, meet more for that alone; Held in place "
                   "leaves that out.",
                   "A type that is most of the tissue cannot stand out as a neighbor, so its pairs read low."]
        could = "Places where two types meet may be niches; it does not show that the cells signal."
    else:
        caveats = ["The share runs a little low: a type that truly gathers along a third of an edge reads as 19% to 33%."]
        could = "A type along part of an edge may be entering or being held there; where it stands does not say which."
    return [s for s in out if s], caveats, could


def lead_table(held, tool_id, *, focus=None, column=None) -> dict:
    """The rows as a table for the page and the assistant."""
    of = held["of"]
    columns = [{"key": "pair", "label": "Pair" if tool_id == "interaction" else "Cell type"},
               {"key": "beyond", "label": f"% of the {of} above chance", "num": True},
               {"key": "share", "label": f"% where they {'meet' if tool_id == 'interaction' else 'gather'}", "num": True},
               {"key": "expected", "label": "% by chance", "num": True},
               {"key": "certain", "label": f"% of the {of} at 5% FDR", "num": True},
               {"key": "tested", "label": f"% of the {of} tested", "num": True},
               {"key": "above", "label": "Images above chance", "num": True},
               {"key": "images", "label": "Images tested", "num": True}]
    across = held.get("across")
    if across:
        from plexora.plugins.scimap.server import headlines

        model = headlines.SQUARES if tool_id == "interaction" else headlines.EDGE_DRAW
        columns.append({"key": "padj", "label": headlines.chance_p(model, adjusted=True), "num": True})

    def cell(v):
        return None if v is None else round(100 * v, 2)

    rows = [[named(r["key"], tool_id, focus, column), cell(r["beyond"]), cell(r["share"]), cell(r["expected"]),
             cell(r.get("certain")), cell(r["tested"]), r["above"], r["read_in"]] + ([None if r["p_adjusted"] is None else round(r["p_adjusted"], 4)]
                                                             if across else []) for r in held["rows"]]
    return {"columns": columns, "rows": rows}
