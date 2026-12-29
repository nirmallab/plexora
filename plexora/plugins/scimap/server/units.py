"""One length for every spatial step (WP29: QA-DATA-16, BEGINNER-R5-02, owner D12).

A radius or a distance is one number for the whole data, so it means one length only when every image is in one
unit. `scale(document, work)` reads which case the data is in:

* micrometres (a Xenium run, a reader's record): nothing to convert, the radius is in µm;
* pixels of one known size, or one recorded `microns_per_unit`: the radius stays in pixels and the form says what
  it is in µm;
* pixels of different known sizes per image: each image is converted by its own size (SCIMAP Pro
  `pp.micronCoordinates` into `X_um` / `Y_um`, called before the step), and the radius is in µm;
* an image with no pixel size: the step asks for it (D12), and runs in pixels meanwhile, unless the images' cell
  spacings differ by more than `RATIO`, which says they are in different units: then the step is refused until
  each image has its pixel size.

The cells without a position (a missing X or Y) are counted from Prepare's deep checks (`unplaced`): SCIMAP Pro's
spatial functions leave them out, and the data card and the spatial steps say so (QA-R5-09).
"""

from __future__ import annotations

import re

#: Spacings this many times apart across images say the images are in different units.
RATIO = 3.0
#: The µm columns `pp.micronCoordinates` writes.
X_UM, Y_UM = "X_um", "Y_um"
#: The steps that read a radius or a distance.
SPATIAL = ("distance", "interaction", "neighborhoods", "svg", "quality", "proximity", "aggregates", "hotspots",
           "gradients", "boundary", "polarization")


def _number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _image_sizes(document, work) -> dict:
    """`{image: pixel size or None}`: each image's project's pixel size."""
    from plexora.plugins.scimap.server import images

    pixel = (work or {}).get("pixel_size")
    pixel = pixel if isinstance(pixel, dict) else {}
    try:
        entries = images.build(document, work)["entries"]
    except Exception:  # noqa: BLE001 -- no mapping, no per-image sizes
        return {}
    # Each image's own project: a split piece's is its viewer project (pieceprojects.py), recorded with the size
    # it was made with; a record from before that falls back to the project its cells were read from.
    return {str(e["value"]): _number(pixel.get(e.get("project"))) or _number(pixel.get(e.get("source")))
            for e in entries}


def _fmt(value) -> str:
    return f"{value:.3g}" if value < 100 else f"{value:,.0f}"


def scale(document, work) -> dict:
    """`{unit, microns_per_unit, convert, ask, refuse, spacing}`, see the module's docstring.

    `unit` is the unit a radius is entered in (`um` or `px`); `convert` is `{image: µm per pixel}` when each
    image is converted; `ask` lists the images with no pixel size; `refuse` is the plain reason a spatial step
    cannot run, or ""."""
    work = work or {}
    raw = work.get("coordinate_unit") or work.get("coordinates") or "px"
    out = {"unit": "um" if raw == "um" else "px", "microns_per_unit": None, "convert": None, "ask": [],
           "refuse": "", "spacing": None}
    if raw == "um":
        out["microns_per_unit"] = 1.0
        return out
    recorded = _number(work.get("microns_per_unit"))
    if recorded:
        out["microns_per_unit"] = recorded
        return out
    sizes = _image_sizes(document, work)
    if not sizes:
        return out
    known = {k: v for k, v in sizes.items() if v}
    missing = sorted(k for k, v in sizes.items() if not v)
    if not missing:
        if len(set(known.values())) == 1:
            out["microns_per_unit"] = next(iter(known.values()))
            return out
        per = ((work.get("spacing") or {}).get("per_image")) or {}
        in_um = sorted(float(per[k]) * known[k] for k in known if per.get(k))
        out.update(unit="um", convert=dict(sorted(known.items())),
                   spacing=in_um[len(in_um) // 2] if in_um else None)
        return out
    per = {k: float(v) for k, v in (((work.get("spacing") or {}).get("per_image")) or {}).items()
           if k in sizes and _number(v)}
    if len(per) >= 2 and max(per.values()) / min(per.values()) > RATIO:
        wide = max(per, key=per.get)
        tight = min(per, key=per.get)
        out["refuse"] = (f"The images seem to be in different units: cells are {_fmt(per[tight])} apart in "
                         f"{tight} and {_fmt(per[wide])} in {wide}, so one radius would mean different lengths. "
                         f"Set each image's pixel size in Prepare, then run this step.")
        out["ask"] = missing
        return out
    out["ask"] = missing
    return out


def ask_text(found) -> str:
    """The one line a spatial step shows when an image has no pixel size (D12), or ""."""
    missing = (found or {}).get("ask") or []
    if not missing or (found or {}).get("refuse"):
        return ""
    names = ", ".join(missing[:3]) + (f" and {len(missing) - 3} more" if len(missing) > 3 else "")
    return f"No pixel size for {names}: distances are in pixels. Set it to read them in µm."


def ask_projects(document, work, found) -> dict:
    """`{projects: [{project, images}], known}` for an ask: the projects whose images have no pixel size (a
    pixel size is a project's), and the size the other projects share, if they share one, else None."""
    from plexora.plugins.scimap.server import images

    missing = set((found or {}).get("ask") or ())
    held = (work or {}).get("pixel_size")
    held = held if isinstance(held, dict) else {}
    known = {_number(v) for v in held.values()} - {None}
    out: dict = {}
    if missing:
        try:
            entries = images.build(document, work)["entries"]
        except Exception:  # noqa: BLE001 -- no mapping: nothing to list
            entries = []
        for e in entries:
            if str(e["value"]) in missing and e.get("project"):
                out.setdefault(e["project"], []).append(str(e["value"]))
    return {"projects": [{"project": p, "images": v} for p, v in out.items()],
            "known": next(iter(known)) if len(known) == 1 else None}


def unplaced(document, work) -> int:
    """Cells with no position (a missing or infinite X or Y), from Prepare's deep checks (`io.checkData`)."""
    record = (document or {}).get("working") or {}
    checks = record.get("checks") or {}
    total = checks.get("n_obs") or (work or {}).get("n_cells")
    x, y = (work or {}).get("x_column"), (work or {}).get("y_column")
    for pair in checks.get("coordinates") or ():
        if pair.get("source", "obs") == "obs" and pair.get("x") == x and pair.get("y") == y:
            try:
                return max(0, int(total) - int(pair.get("finite")))
            except (TypeError, ValueError):
                return 0
    return 0


def unplaced_text(n) -> str:
    return (f"{n:,} cell{'s' if n != 1 else ''} without a position "
            f"{'are' if n != 1 else 'is'} left out of spatial steps") if n else ""


__all__ = ["RATIO", "SPATIAL", "X_UM", "Y_UM", "ask_projects", "ask_text", "scale", "unplaced", "unplaced_text"]


# -- a length a person sets --------------------------------------------------------------------------------
# A radius or a distance is kept, and given to SCIMAP Pro, in the coordinates' own unit. Where the size of a pixel is
# known it is shown, typed and named in µm, and a new step starts on a round number of them (owner, 2026-12-28).

_WITH_UNIT = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(µm|μm|um|microns?|px|pixels?)\s*$", re.IGNORECASE)


def per_px(work) -> float | None:
    """Micrometres per unit of a length kept in pixels; None for data in µm (nothing to convert) or of unknown size."""
    from plexora.plugins.scimap.server import views

    work = work or {}
    if views.unit_of(work) == "µm":
        return None
    found = work.get("spatial_scale")
    return _number(found.get("microns_per_unit")) if found else views._um_per_px(work)  # noqa: SLF001


def kept(um, per) -> float | int:
    """`um` micrometres as the settings keep it, in pixels of `per` µm."""
    v = float(f"{float(um) / per:.6g}")
    return int(v) if v == int(v) else v


def shown(value, per) -> str:
    """A kept length in µm, two decimals at most: "10", "9.43"."""
    return f"{round(float(value) * per, 2):g}"


def roundest(v) -> float | int:
    """The roundest whole number within a tenth of `v`: 9.43 is 10, 14 is 15, 12.4 is 12, 3.4 is 3."""
    for step in (10, 5, 2, 1):
        near = step * round(v / step)
        if near and abs(near - v) <= 0.1 * v:
            return int(near)
    return max(1, round(v))


def start(value, work) -> float | int:
    """A new step's length, from one in the coordinates' unit: a round number of what it is shown in."""
    per = per_px(work)
    return kept(roundest(float(value) * per), per) if per else roundest(float(value))


def with_unit(value) -> tuple | None:
    """`(number, "um" or "px")` of a length written with its unit ("10 µm"), else None."""
    found = _WITH_UNIT.match(value) if isinstance(value, str) else None
    return (float(found[1]), "px" if found[2].lower().startswith("p") else "um") if found else None
