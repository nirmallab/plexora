"""What the notebook's data is, and so which tools, words and defaults it gets.

The notebook never decides on its own whether an analysis fits the data:
SCIMAP Pro does (`catalog.datafacts.facts`, `catalog.datafacts.roadmap`), so the sidebar and the
agent give the same answer. This module gathers what Plexora knows that the
file does not say, hands it to SCIMAP Pro as context, and reduces the answer
to what the page needs:

    mode    imaging | st-cell | st-spot | st-bin, or None when unknown: the
            key the tool table, the lexicon and the recipes are chosen by
    chip    one line for the header ("Visium HD · cells · 18,085 genes · px")

Two moments:

- Plexora's records are the context: a 10x conversion's provenance
  (`tenx_matrix.read_provenance`: bins, cells or spots, Space Ranger's
  microns per pixel and bin size, as written), the project's pixel size.
  Plexora derives nothing from them.
- `catalog.datafacts.facts` reads the data with that context -- the working file after
  Prepare, the project's own AnnData before it -- cached on the file's
  modification time. Everything else (the modality of an unstamped table,
  raw counts, the panel) is SCIMAP Pro's reading. A SCIMAP Pro without
  `catalog.datafacts.facts` (0.1.28) gets the records alone, and nothing is guessed:
  the mode stays unknown unless the records name it.

A person's correction (`override`: modality, resolution, coordinate_unit)
wins over everything, as SCIMAP Pro treats the study context.

The coordinates' unit is read from a record, never from the numbers: the
working record Prepare wrote (which takes it from the SCIMAP Pro reader's own
record, `catalog.dataset.readerRecord`), else what Plexora knows of the table. A table
Plexora read from an image's segmentation is in that image's pixels
(`microns_per_unit` = the pixel size); a Xenium run is in micrometres
(`readXenium` writes them as they are). The unit is then checked against the
cells: the median distance from a cell to its nearest neighbor, over every
position, must be 3-30 µm (`plausibility`). Out of that band the page asks,
with a picture; it never refuses.
"""

from __future__ import annotations

import os
import threading

#: The modes the notebook adapts to, in the order the data-type menu lists them.
MODES = ("imaging", "st-cell", "st-spot", "st-bin")
#: What a person may correct, and the values each takes.
OVERRIDABLE = {"modality": ("imaging", "spatialTranscriptomics", "scRNASeq"),
               "resolution": ("cell", "spot", "bin"),
               "coordinate_unit": ("um", "px")}
#: Table types (`records.project_info`'s `type`) whose coordinates are whatever the file says, not image pixels.
ANNDATA_TYPES = ("anndata", "h5ad", "spatialdata")
#: A 10x conversion's row kind -> what one row is.
TENX_RESOLUTION = {"bins": "bin", "cells": "cell", "spots": "spot"}
#: The facts the page reads; everything else SCIMAP Pro returns stays on the server.
KEEP = ("modality", "resolution", "platform", "coordinate_unit", "microns_per_unit", "bin_size_um",
        "spot_diameter_um", "raw_counts", "normalised", "panel", "n_features", "cells", "n_samples",
        "sample_column", "group_by", "per_arm_min", "unit", "n_units", "deconvolved", "clustered", "phenotype",
        "coordinates", "caveats", "unknown", "provenance", "candidate_groups", "elements")
PLATFORM_NAMES = {"xenium": "Xenium", "cosmx": "CosMx", "merscope": "MERSCOPE", "merfish": "MERFISH",
                  "visium": "Visium", "visium_hd": "Visium HD", "cell-table": "Cell table",
                  "chromium": "Chromium"}

_cache: dict = {}
_lock = threading.Lock()


# -- what Plexora knows ------------------------------------------------------------------------------------------

#: The last `uns["plexora_tenx"]` read from each file, by (mtime, size), for a poll made while a step writes it.
_provenance_seen: dict = {}


def _provenance(table_path):
    """`tenx_matrix.read_provenance`, under the working file's lock and cached on its stamp. The page polls this
    while a step runs; an h5py handle open on the file then makes the step's own write fail ("file is already
    open", QA-STATE-05), so a file a step is writing answers from its last reading and is never opened."""
    from plexora.plugins.scimap.server import working

    path = str(table_path)
    try:
        stat = os.stat(path)
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _lock:
        seen = _provenance_seen.get(path)
    if seen is not None and seen[0] == stamp:
        return seen[1]
    held = working.read_lock(path)
    if held is None:
        return seen[1] if seen is not None else None
    try:
        from plexora.server.utils import tenx_matrix

        found = tenx_matrix.read_provenance(path)
    except Exception:  # noqa: BLE001 -- a table Plexora did not convert says nothing here
        found = None
    finally:
        held.release()
    with _lock:
        if len(_provenance_seen) > 256:
            _provenance_seen.clear()
        _provenance_seen[path] = (stamp, found)
    return found


def tenx_context(table_path) -> dict:
    """What a 10x conversion recorded about its rows and scale; `{}` for any other table."""
    if not table_path:
        return {}
    found = _provenance(table_path)
    if not found:
        return {}
    kind = TENX_RESOLUTION.get(str(found.get("kind") or ""))
    factors = found.get("scalefactors") or {}
    source = str(found.get("source") or "")
    out = {"modality": "spatialTranscriptomics", "coordinate_unit": "px"}
    if kind:
        out["resolution"] = kind
    per_pixel = _number(factors.get("microns_per_pixel"))
    bin_um = _number(factors.get("bin_size_um"))
    if "cell_feature_matrix" in source:
        out["platform"] = "xenium"
    elif kind == "bin" or bin_um or "segmented_outputs" in source or "binned_outputs" in source:
        out["platform"] = "visium_hd"
    elif kind == "spot":
        out["platform"] = "visium"
    if bin_um:
        out["bin_size_um"] = bin_um
    if per_pixel:
        out["microns_per_unit"] = per_pixel
    return out


def context_for(info=None, *, table_path=None, override=None, working=None) -> dict:
    """The context SCIMAP Pro reads the data with: Plexora's records, then the person's corrections on top.

    `info` is a project's `plexora.api.records.project_info` (or a list of them, for a dataset; their shared
    facts are kept). `working` is the notebook's working record (`document["working"]`): once Prepare has
    run, its `coordinates` is the unit (from the reader's record, or the person's change). `by` says who said
    each value, which SCIMAP Pro records as each fact's source."""
    infos = [i for i in (info if isinstance(info, (list, tuple)) else [info]) if i]
    found, by = {}, {}
    paths = [table_path] if table_path else [_table(i) for i in infos]
    readings = [tenx_context(p) for p in paths if p]
    shared = _shared(readings) if readings else {}
    for key, value in shared.items():
        found[key] = value
        by[key] = "decision"
    unit, unit_by = _recorded_unit(working)
    if unit is None and infos and "coordinate_unit" not in found:
        units = {table_unit(i) for i in infos}
        if len(units) == 1 and None not in units:
            unit, unit_by = units.pop(), "decision"
    if unit is not None:
        found["coordinate_unit"] = unit
        by["coordinate_unit"] = unit_by
    sizes = {_number(i.get("pixel_size_effective") or i.get("pixel_size")) for i in infos}
    sizes.discard(None)
    if found.get("coordinate_unit") == "um" and "microns_per_unit" not in found:
        # Micrometres are their own scale: the image's pixel size says nothing about them.
        found["microns_per_unit"] = 1.0
        by["microns_per_unit"] = by["coordinate_unit"]
    elif len(sizes) == 1 and "microns_per_unit" not in found:
        found["microns_per_unit"] = sizes.pop()
        by["microns_per_unit"] = "decision"
    for key, value in clean_override(override).items():
        found[key] = value
        by[key] = "user"
    if found:
        found["by"] = by
    return found


def table_unit(info) -> str | None:
    """The unit a project's table holds its positions in, as Plexora knows it: `um` for a Xenium run (its
    reader writes micrometres), `px` for a table read from an image's segmentation, None for an AnnData (the
    file's own reader record says)."""
    info = info or {}
    if info.get("type") in ("xenium",) or any((b or {}).get("format") == "xenium" for b in info.get("bundles") or ()):
        return "um"
    if (info.get("type") or "") in ANNDATA_TYPES:
        return None
    return "px"


def _recorded_unit(working) -> tuple:
    """`(unit, by)` from the working record: the person's change (`coordinates_by: user`) or what Prepare
    recorded; `(None, None)` before Prepare."""
    working = working or {}
    unit = working.get("coordinates")
    if unit not in ("um", "px") or not working.get("path"):
        return None, None
    return unit, "user" if working.get("coordinates_by") == "user" else "decision"


# -- is the unit plausible? ---------------------------------------------------------------------------------------

#: The median distance from a cell to its nearest neighbor, in micrometres, that a tissue's cells fall in.
SPACING_BAND_UM = (3.0, 30.0)
#: Cells probed per image for their nearest neighbor; the neighbors are searched among every position.
SPACING_PROBES = 20_000


def spacing(xy, groups=None, *, probes=SPACING_PROBES, seed=0) -> dict | None:
    """The median nearest-neighbor distance of the positions `xy` (n x 2), in their own units, within each
    group (`groups`: an image per position; images drawn in one plane share coordinates, so a cell's
    neighbor is looked for in its own image only).

    Every position is in the search tree, so the distance is a cell's true nearest neighbor whatever the
    number of probes: a distance read on a sample of the cells grows by about 1/sqrt(fraction), which is
    the size of the µm/px factor it must tell apart. Returns `{median, per_image, cells}` or None with
    fewer than 3 finite positions in every image."""
    import numpy as np
    from scipy.spatial import cKDTree

    xy = np.asarray(xy, dtype=float)
    if xy.ndim != 2 or xy.shape[0] < 3:
        return None
    labels = np.zeros(len(xy), dtype=int) if groups is None else np.asarray(groups).astype(str)
    finite = np.isfinite(xy).all(axis=1)
    rng = np.random.default_rng(seed)
    gaps, per, cells = [], {}, 0
    for group in np.unique(labels):
        points = xy[(labels == group) & finite]
        if len(points) < 3:
            continue
        cells += len(points)
        probe = points if len(points) <= probes else points[rng.choice(len(points), probes, replace=False)]
        distance, _ = cKDTree(points).query(probe, k=2)
        nearest = distance[:, 1]
        nearest = nearest[nearest > 0]
        if nearest.size:
            gaps.append(nearest)
            per[str(group)] = float(np.median(nearest))
    if not gaps:
        return None
    return {"median": float(np.median(np.concatenate(gaps))), "per_image": per, "cells": int(cells)}


def plausibility(found_spacing, unit, microns_per_unit=None, *, pixel_size=None, mode=None) -> dict:
    """Whether the recorded unit puts the cells a cell's width apart.

    `found_spacing` is the median nearest-neighbor distance in the coordinates' units (`spacing()["median"]`
    or a number). Returns `{state, unit, spacing, spacing_um, band, readings, why}`:

    - `state` `ok` (in the band), `check` (out of it, or no unit: ask once, with a picture), `unknown` (no
      scale to convert pixels with, and nothing better to suggest) or `skip` (spots and bins have a pitch,
      not cells; no positions).
    - `readings` the two ways to read the numbers, `[{unit, microns_per_unit, spacing_um, plausible}]`: as
      micrometres, and as pixels of `pixel_size` (the project's) when one is known. The page draws the cells
      at each and the person picks the one where cells look cell-sized.
    - `suggest` the reading that is plausible when the recorded one is not.
    """
    low, high = SPACING_BAND_UM
    value = found_spacing.get("median") if isinstance(found_spacing, dict) else found_spacing
    value = _number(value)
    out = {"state": "skip", "unit": unit, "spacing": value, "spacing_um": None, "band": [low, high],
           "readings": [], "suggest": None, "why": ""}
    if mode in ("st-spot", "st-bin"):
        out["why"] = "Spots and bins sit on a fixed grid; the check is for cells."
        return out
    if value is None:
        out["why"] = "No positions to measure."
        return out
    scale = 1.0 if unit == "um" else _number(microns_per_unit) if unit == "px" else None
    pixel = _number(pixel_size) or (_number(microns_per_unit) if unit == "px" else None)
    readings = [{"unit": "um", "microns_per_unit": 1.0, "spacing_um": value}]
    if pixel and pixel != 1.0:
        readings.append({"unit": "px", "microns_per_unit": pixel, "spacing_um": value * pixel})
    for reading in readings:
        reading["plausible"] = low <= reading["spacing_um"] <= high
    out["readings"] = readings
    if unit not in ("um", "px"):
        out["state"] = "check"
        out["why"] = "Nothing recorded says what unit the positions are in."
    elif scale is None:
        out["state"] = "unknown"
        out["why"] = "The positions are in pixels and no pixel size is known."
    else:
        out["spacing_um"] = value * scale
        ok = low <= out["spacing_um"] <= high
        out["state"] = "ok" if ok else "check"
        if not ok:
            out["why"] = (f"Cells would sit {out['spacing_um']:.3g} µm apart; cells in a tissue sit "
                          f"{low:g}-{high:g} µm apart.")
    if out["state"] == "check":
        # Pixels with no pixel size cannot be checked (`unknown`): image pixels
        # and micrometres both put cells 10-30 units apart, so nothing is
        # suggested from the numbers alone.
        current = next((r for r in readings if r["unit"] == unit), None)
        better = [r for r in readings if r["plausible"] and r is not current]
        if better:
            out["suggest"] = better[0]["unit"]
    return out


def clean_override(override) -> dict:
    """A person's corrections, kept to `OVERRIDABLE`."""
    return {key: value for key, value in (override or {}).items()
            if key in OVERRIDABLE and value in OVERRIDABLE[key]}


def _table(info) -> str | None:
    table = (info or {}).get("table") or (info or {}).get("src")
    return str(table) if table and str(table).endswith(".h5ad") else None


def _shared(readings) -> dict:
    """The values every reading agrees on."""
    first, rest = readings[0], readings[1:]
    return {key: value for key, value in first.items() if all(r.get(key) == value for r in rest)}


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 and number == number and number != float("inf") else None


# -- the answer --------------------------------------------------------------------------------------------------

def detect(path=None, *, context=None, n_features=None) -> dict:
    """The facts of the AnnData at `path` as `catalog.datafacts.facts` reads them with `context` (or, with no file or no
    `catalog.datafacts.facts`, the context alone), reduced to `KEEP` plus `mode`, `chip` and `source` (`scimappro` or
    `records`)."""
    context = dict(context or {})
    key = None
    if path and os.path.exists(path):
        key = (str(path), os.stat(path).st_mtime_ns, repr(sorted(context.items(), key=lambda kv: kv[0])))
        with _lock:
            if key in _cache:
                return _cache[key]
    found = _from_scimappro(path, context) if key else None
    if found is None:
        found = _from_records(path, context, n_features)
    found["mode"] = mode(found)
    found["chip"] = chip(found)
    if key:
        with _lock:
            if len(_cache) > 64:
                _cache.clear()
            _cache[key] = found
    return found


def _from_scimappro(path, context) -> dict | None:
    try:
        from scimappro.catalog.datafacts import facts as reader

        found = reader(str(path), context=context)
    except ValueError as problem:
        # Facts that contradict each other (a correction the file refutes): said, and the records stand.
        found = _from_records(path, context, None)
        found.setdefault("caveats", []).append(str(problem))
        return found
    except Exception:  # noqa: BLE001 -- an unreadable file falls back to what Plexora recorded
        return None
    return reduce(found)


def reduce(found) -> dict:
    """SCIMAP Pro's facts (`catalog.datafacts.facts`) as the page and the tools read them: `KEEP`, `mode`, `chip`."""
    out = {key: found.get(key) for key in KEEP}
    out["elements"] = {k: v for k, v in (found.get("elements") or {}).items() if k != "var"}
    out["source"] = "scimappro"
    out["mode"] = mode(out)
    out["chip"] = chip(out)
    return out


def _from_records(path, context, n_features) -> dict:
    """What Plexora's records say and the file's header counts, nothing read past them."""
    found = {key: None for key in KEEP}
    found.update(caveats=[], unknown={}, provenance={})
    if n_features is None and path:
        n_features = _header_features(path)
    for key in ("modality", "resolution", "platform", "coordinate_unit", "microns_per_unit", "bin_size_um",
                "spot_diameter_um"):
        if context.get(key) is not None:
            found[key] = context[key]
            found["provenance"][key] = {"source": (context.get("by") or {}).get(key, "user"),
                                        "basis": "Plexora's records" if (context.get("by") or {}).get(key) !=
                                        "user" else "the person"}
    if found["modality"] is None:
        found["unknown"]["modality"] = "SCIMAP Pro has not read the data, and Plexora's records do not say"
    if n_features:
        found["n_features"] = int(n_features)
    found["source"] = "records"
    return found


def _header_features(path) -> int | None:
    """`n_vars` from an `.h5ad` header, without reading the matrix: X's shape (a dense dataset's, or the `shape`
    a sparse group records; the var index itself is a group in newer anndata)."""
    try:
        import h5py

        with h5py.File(path, "r") as handle:
            matrix = handle["X"]
            shape = matrix.shape if isinstance(matrix, h5py.Dataset) else matrix.attrs.get("shape")
            return int(shape[1])
    except Exception:  # noqa: BLE001
        return None


def mode(found) -> str | None:
    """`imaging`, `st-cell`, `st-spot` or `st-bin`; None when the modality is not known."""
    modality, resolution = found.get("modality"), found.get("resolution")
    if modality == "imaging":
        return "imaging"
    if modality in ("spatialTranscriptomics", "scRNASeq"):
        return {"spot": "st-spot", "bin": "st-bin"}.get(resolution, "st-cell")
    return None


def chip(found) -> str:
    """One line naming the data: platform, what one row is, how many features, the coordinates' unit."""
    parts = []
    platform = found.get("platform")
    if platform and platform != "cell-table":
        parts.append(PLATFORM_NAMES.get(platform, platform))
    current = mode(found)
    parts.append({"imaging": "multiplexed imaging", "st-cell": "single-cell RNA", "st-spot": "spots",
                  "st-bin": f"{_um(found.get('bin_size_um'))} bins" if found.get("bin_size_um") else "bins",
                  None: "data type unknown"}[current])
    n = found.get("n_features")
    if n:
        word = "markers" if current == "imaging" else "genes" if current else "features"
        parts.append(f"{int(n):,} {word}")
    # The coordinates' own unit, which is what every radius and distance is
    # entered in -- not µm because a pixel size is known.
    unit = {"px": "px", "um": "µm"}.get(found.get("coordinate_unit"))
    if unit:
        parts.append(unit)
    return " · ".join(parts)


def _um(value) -> str:
    number = float(value)
    return f"{number:g} µm"


def forget(path=None):
    """Drop the cached facts (of one file, or all)."""
    with _lock:
        for key in [k for k in _cache if path is None or k[0] == str(path)]:
            _cache.pop(key, None)
        for key in [k for k in _provenance_seen if path is None or k == str(path)]:
            _provenance_seen.pop(key, None)


__all__ = ["MODES", "OVERRIDABLE", "SPACING_BAND_UM", "chip", "clean_override", "context_for", "detect", "forget",
           "mode", "plausibility", "spacing", "table_unit", "tenx_context"]
