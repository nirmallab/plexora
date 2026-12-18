"""The QC review's ledger: every flag of every cell, small enough to recount.

Each finding (`qcfindings`) is one bit of a per-cell mask, set by SCIMAP Pro's
own `_where` evaluator on the finding's `test`, the evaluator `tl.subset`
runs when the review is applied. The cells are then counted by `(image,
mask, last cycle kept)`: a few hundred rows however many cells there are.
`impact` recounts any set of decisions from those rows, with overlap counted
once, on the server and (`scimapQcModel.js`, the same rules) on the page.

A cell flagged by two findings is one cell: excluding both removes it once,
and keeping one of them does not bring it back while the other is excluded.
"""

from __future__ import annotations

import numpy as np

from plexora.plugins.scimap.server import qcfindings

#: Bumped when the ledger's shape changes, so a cached one is rebuilt.
VERSION = 5
#: Bits a mask may hold and still travel to the page as an exact number.
MAX_BITS = 52
#: Most intersections the summary lists.
MAX_SETS = 12


class ObsTable:
    """The obs of a working file, a column at a time, as SCIMAP Pro's `Table` gives them (`hasObs`, `obsValues`,
    `nObs`): enough for `_where.mask`. `keep` restricts every column to those rows."""

    def __init__(self, path, keep=None):
        import h5py
        from anndata.io import read_elem

        self.path = str(path)
        self.keep = keep
        self.cache = {}
        with h5py.File(self.path, "r") as f:
            obs = f["obs"]
            index = obs.attrs.get("_index", "_index")
            self.columns = set(obs.keys()) - {"__categories", index}
            node = obs[index] if index in obs else None
            if node is None:
                total = 0
            elif isinstance(node, h5py.Dataset):
                total = int(node.shape[0])
            else:
                total = len(read_elem(node))
        self.total = total
        self.nObs = int(keep.sum()) if keep is not None else total

    def hasObs(self, column):
        return str(column) in self.columns

    def obsValues(self, column, rows=None):
        column = str(column)
        values = self.cache.get(column)
        if values is None:
            import h5py
            from anndata.io import read_elem

            with h5py.File(self.path, "r") as f:
                values = read_elem(f["obs"][column])
            if self.keep is not None:
                values = values[self.keep]
            self.cache[column] = values
        return values if rows is None else values[rows]


def build(path, eff, work, base=None, *, arrays=False, extents=None, extra=()):
    """The ledger of one Check quality run on the working file at `path`. `base`: an expression for the cells the
    review can keep at all (the cells Prepare left out are not part of it), or None for every cell. `extra`:
    findings made outside the registry (the tissue fragments, `pieces.fragment_finding`), counted like the rest.

    With `arrays`, returns `(ledger, per_cell)`: each counted cell's `masks`, image `codes`, `last` cycle and
    its `rows` in the file. `extents`: the x and y columns, for each image's bounds (`ledger["extents"]`)."""
    from scimappro.tl import _where

    keep = None
    if base:
        keep = _where.mask(ObsTable(path), base)
    table = ObsTable(path, keep)
    found = qcfindings.findings(eff, work, table) + [dict(f) for f in extra or () if f]
    tested = [f for f in found if f.get("test")]
    if len(tested) > MAX_BITS:
        tested = tested[:MAX_BITS]
        found = [f for f in found if not f.get("test") or f in tested]
    n = int(table.nObs)
    masks = np.zeros(n, dtype=np.int64)
    for bit, finding in enumerate(tested):
        finding["bit"] = bit
        hits = _where.mask(table, finding["test"])
        masks |= hits.astype(np.int64) << bit
    image_column = (work or {}).get("image_column") or (eff.get("kwargs") or {}).get("imageId") or "imageid"
    if table.hasObs(image_column):
        values = np.asarray(table.obsValues(image_column)).astype(str)
        images, codes = np.unique(values, return_inverse=True)
    else:
        images, codes = np.asarray(["all"]), np.zeros(n, dtype=np.int64)
    cycles = _cycles(path, eff, table)
    _cycle_suggestion(found, cycles, [str(i) for i in images], [str(m) for m in (work or {}).get("markers") or []])
    last = (np.asarray(table.obsValues(cycles["column"]), dtype=np.int64) if cycles
            else np.full(n, -1, dtype=np.int64))
    key = np.stack([codes.astype(np.int64), masks, last], axis=1) if n else np.zeros((0, 3), dtype=np.int64)
    rows, counts = (np.unique(key, axis=0, return_counts=True) if n
                    else (np.zeros((0, 3), dtype=np.int64), np.zeros(0, dtype=np.int64)))
    from plexora.plugins.scimap.server.results import natural

    order = natural([str(i) for i in images])
    bounds = {}
    if extents and n and all(table.hasObs(c) for c in extents):
        xs = np.asarray(table.obsValues(extents[0]), dtype=np.float64)
        ys = np.asarray(table.obsValues(extents[1]), dtype=np.float64)
        for code, name in enumerate(images):
            mine = codes == code
            if mine.any() and np.isfinite(xs[mine]).any():
                bounds[str(name)] = [float(np.nanmin(xs[mine])), float(np.nanmin(ys[mine])),
                                     float(np.nanmax(xs[mine])), float(np.nanmax(ys[mine]))]
    ledger = {"version": VERSION, "n": n, "n_base_out": int(table.total - n) if keep is not None else 0,
              "image_column": image_column, "images": [str(i) for i in images], "image_order": order,
              "findings": found,
              "rows": [[int(r[0]), int(r[1]), int(r[2]), int(c)] for r, c in zip(rows, counts)],
              "cycles": cycles, "markers": [str(m) for m in (work or {}).get("markers") or []],
              "extents": bounds}
    if not arrays:
        return ledger
    file_rows = np.flatnonzero(keep) if keep is not None else np.arange(n)
    return ledger, {"masks": masks, "codes": codes.astype(np.int32), "last": last.astype(np.int32),
                    "rows": file_rows.astype(np.int64)}


def _cycles(path, eff, table) -> dict | None:
    """What the cycles finding decides on: the cycles in order with their markers, and SCIMAP Pro's suggestion."""
    column = (((eff or {}).get("checks") or {}).get("cycles") or {}).get("column")
    if not column or not table.hasObs(column):
        return None
    from plexora.plugins.scimap.server import results

    panel = None
    try:
        panel = results.cycle_panel(path, (eff or {}).get("label"), {}, (eff or {}).get("checks"))
    except Exception:  # noqa: BLE001 -- without its tables the cycles are still read from the column
        panel = None
    if not panel:
        values = np.unique(np.asarray(table.obsValues(column), dtype=np.int64))
        cycles = [{"index": int(v), "stain": f"Cycle {int(v)}", "markers": None} for v in values if v >= 0]
        return {"column": column, "cycles": cycles, "suggest_through": cycles[0]["index"] if cycles else 1,
                "suggest_out": [], "panel": None}
    return {"column": column, "cycles": [{"index": c["index"], "stain": c["stain"], "markers": c["markers"]}
                                         for c in panel["cycles"]],
            "suggest_through": panel["suggest_through"], "suggest_out": panel["suggest_out"], "panel": panel}


# -- impact ---------------------------------------------------------------------


def choice(decisions, finding) -> str | None:
    """A finding's decision: "exclude", "keep", or None while not reviewed."""
    made = (decisions or {}).get(finding["id"]) or {}
    return made.get("choice") if made.get("choice") in ("exclude", "keep") else None


def effective_choice(decisions, finding, suggested=False) -> str:
    """The decision that counts: the scientist's, else (`suggested`) the suggestion, else keep."""
    made = choice(decisions, finding)
    if made:
        return made
    return finding.get("suggest", "keep") if suggested else "keep"


def through_of(ledger, decisions) -> int | None:
    cycles = ledger.get("cycles")
    if not cycles:
        return None
    made = (decisions or {}).get(qcfindings.CYCLES) or {}
    try:
        return int(made["through"])
    except (KeyError, TypeError, ValueError):
        # Not chosen yet: where the review starts (`start_through`, set when SCIMAP Pro's cut is not suggested).
        return int(cycles.get("start_through") or cycles.get("suggest_through") or 0)


def out_of(ledger, decisions, suggested=False) -> list:
    """The images left out whole for cell loss: the ones chosen, else none. SCIMAP Pro's suggested images only when
    the suggestions are taken for an undecided cycles finding: an image leaves only when someone says so."""
    cycles = ledger.get("cycles")
    if not cycles:
        return []
    made = (decisions or {}).get(qcfindings.CYCLES) or {}
    if isinstance(made.get("out"), list):
        return [str(i) for i in made["out"]]
    if suggested and choice(decisions, {"id": qcfindings.CYCLES}) is None:
        return [str(i) for i in cycles.get("suggest_out") or []]
    return []


def lost_of(decisions) -> bool:
    """Whether the cycles decision removes the cells lost before the cycle kept through: its `lost` switch, on
    unless set off (a draft made before the switch always removed them)."""
    made = (decisions or {}).get(qcfindings.CYCLES) or {}
    return made.get("lost") is not False


def _cycle_suggestion(found, cycles, images, markers):
    """What the review suggests for the cycles finding, from SCIMAP Pro's cut. Its rule (the last cycle where every
    image keeps most of its nuclei; images below a share by the last cycle out) can name every image, or stop so
    early that most markers go: then that part is not suggested, and why is said."""
    finding = next((f for f in found if f["id"] == qcfindings.CYCLES), None)
    if finding is None or not cycles:
        return
    notes = []
    out = [str(i) for i in cycles.get("suggest_out") or []]
    if out and set(out) >= {str(i) for i in images}:
        cycles["suggest_out"] = []
        notes.append("SCIMAP Pro's rule would leave every image out, so no image is suggested out.")
    through = cycles.get("suggest_through")
    share = round(100 * float(((cycles.get("panel") or {}).get("keep_share")) or 0.95))
    if markers and through is not None and all(isinstance(c.get("markers"), list) for c in cycles.get("cycles") or []):
        later = {str(m) for c in cycles["cycles"] if c["index"] > through for m in c["markers"]}
        kept = sum(1 for m in markers if str(m) not in later)
        if kept < len(markers) / 2:
            best = next((o for o in (cycles.get("panel") or {}).get("options") or [] if o.get("kind") == "best"), None)
            if best is not None:
                # Counted and shown at SCIMAP Pro's "Most data" option until someone picks a cycle.
                cycles["start_through"] = int(best["through"])
            finding["suggest"] = "keep"
            finding["suggest_why"] = (
                f"SCIMAP Pro's cut (the last cycle where every image keeps {share}% of its nuclei) is cycle {through} "
                f"here, which keeps {kept} of {len(markers)} markers: the loss is too broad for one cut. Compare "
                "removing the lost cells with removing the images that lost the most, or keep these cells and read "
                "late-cycle markers with care.")
            return
    if notes:
        finding["suggest_why"] = finding["suggest_why"] + " " + " ".join(notes)


def dropped_markers(ledger, decisions, suggested=False) -> list:
    """The markers of the cycles after the one kept through, when the cycles finding is excluded."""
    cycles = ledger.get("cycles")
    finding = next((f for f in ledger["findings"] if f["id"] == qcfindings.CYCLES), None)
    if not cycles or finding is None or effective_choice(decisions, finding, suggested) != "exclude":
        return []
    through = through_of(ledger, decisions)
    out = []
    for c in cycles["cycles"]:
        if c["index"] > through and isinstance(c.get("markers"), list):
            out += [m for m in c["markers"] if m not in out]
    return out


def impact(ledger, decisions, suggested=False) -> dict:
    """What a set of decisions does, every cell counted once.

    `decisions`: `{finding id: {choice, except: [images], through, out: [images], lost}}`. The cycles finding's
    three settings combine freely: `through` drops the markers of later cycles, `out` leaves whole images out, and
    `lost` (on unless set off) removes the cells lost before `through`. A finding not decided is
    kept, or with `suggested` takes its suggestion. Returns the totals, each image, each finding (`flagged`,
    `only`: flagged by nothing else, `added`: what excluding it adds to the other exclusions, `already`: its
    cells the others exclude anyway, `images`: flagged per image) and the largest intersections of what is
    excluded."""
    images = ledger["images"]
    findings = ledger["findings"]
    through = through_of(ledger, decisions)
    out_images = set(out_of(ledger, decisions, suggested))
    cycle_finding = next((f for f in findings if f["id"] == qcfindings.CYCLES), None)
    cycles_on = cycle_finding is not None and effective_choice(decisions, cycle_finding, suggested) == "exclude"
    lost_on = lost_of(decisions)
    excepted = {}
    for f in findings:
        made = (decisions or {}).get(f["id"]) or {}
        excepted[f["id"]] = {str(i) for i in made.get("except") or []}
    bits = [f for f in findings if f.get("bit") is not None]
    on = [f for f in bits if effective_choice(decisions, f, suggested) == "exclude"]
    total = {"n": 0, "excluded": 0}
    per_image = {name: {"n": 0, "excluded": 0} for name in images}
    stats = {f["id"]: {"flagged": 0, "only": 0, "added": 0, "already": 0, "images": {}} for f in findings}
    sets = {}
    any_flag = multi = 0
    for img, mask, last, n in ledger["rows"]:
        name = images[img]
        # As the compiled condition reads it (`{obs: column, min: through}`): below the cycle is lost.
        cycle_flag = cycle_finding is not None and ((through is not None and last < through) or name in out_images)
        lost = cycles_on and ((lost_on and through is not None and last < through) or name in out_images)
        flags_here = [f for f in bits if mask >> f["bit"] & 1]
        count = len(flags_here) + (1 if cycle_flag else 0)
        if count:
            any_flag += n
        if count >= 2:
            multi += n
        hit = [f["id"] for f in on if mask >> f["bit"] & 1 and name not in excepted[f["id"]]]
        if lost:
            hit.append(qcfindings.CYCLES)
        gone = bool(hit)
        total["n"] += n
        per_image[name]["n"] += n
        if gone:
            total["excluded"] += n
            per_image[name]["excluded"] += n
            key = tuple(hit)
            sets[key] = sets.get(key, 0) + n
        for f in flags_here + ([cycle_finding] if cycle_flag else []):
            s = stats[f["id"]]
            s["flagged"] += n
            s["images"][name] = s["images"].get(name, 0) + n
            if count == 1:
                s["only"] += n
            if name in excepted[f["id"]]:
                continue
            others = [h for h in hit if h != f["id"]]
            if others:
                s["already"] += n
            else:
                s["added"] += n
    for name in images:
        per_image[name]["kept"] = per_image[name]["n"] - per_image[name]["excluded"]
    markers = ledger.get("markers") or []
    dropped = dropped_markers(ledger, decisions, suggested)
    ranked = sorted(sets.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_SETS]
    return {"n": total["n"], "excluded": total["excluded"], "kept": total["n"] - total["excluded"],
            "share": (total["excluded"] / total["n"]) if total["n"] else 0.0,
            "any": any_flag, "multi": multi,
            "images": [{"image": name, **per_image[name]} for name in ledger.get("image_order") or images],
            "images_gone": sum(1 for name in images if per_image[name]["n"] and not per_image[name]["kept"]),
            "markers": {"of": len(markers), "kept": len(markers) - len([m for m in dropped if m in markers]),
                        "dropped": dropped},
            "findings": stats, "through": through if cycles_on else None,
            "out": sorted(out_images) if cycles_on else [], "lost": bool(cycles_on and lost_on),
            "sets": [{"ids": list(k), "n": v} for k, v in ranked]}


def empty(ledger) -> set:
    """The findings that flag no cell in this run: nothing to decide, so never asked (they keep every cell)."""
    counts = {f["id"]: 0 for f in ledger["findings"] if f.get("bit") is not None}
    bits = [(f["id"], int(f["bit"])) for f in ledger["findings"] if f.get("bit") is not None]
    for _img, mask, _last, n in ledger.get("rows") or []:
        for fid, bit in bits:
            if (int(mask) >> bit) & 1:
                counts[fid] += int(n)
    return {fid for fid, k in counts.items() if not k}


def undecided(ledger, decisions) -> list:
    """The findings with no decision yet, in rail order; a finding that flags no cell needs none."""
    none = empty(ledger)
    return [f["id"] for f in ledger["findings"] if choice(decisions, f) is None and f["id"] not in none]


def public(ledger) -> dict:
    """The ledger as the page reads it (the cycles finding's page draws its panel from `cycles.panel`)."""
    return dict(ledger)
