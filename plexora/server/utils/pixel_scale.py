"""What one pixel of a project's reference image is worth, without loading it.

The viewer learns this from `/get_ome_metadata`, which goes through
`data_model` and therefore loads the project it asks about -- the right trade
for the page that is showing it, and exactly the wrong one for anything else.
An agent sizing a 150 µm field, or drawing a scale bar on a rendered region,
must not swap out the project on the user's screen to find out.

So this reads the same facts from where they live: the calibration somebody
typed (the project record), else what the file states (read straight off the
file, or asked of the node that holds it). The order and the rule are
`data_model._with_pixel_size`'s: manual beats metadata, and a missing
calibration is `None` -- never a conventional default, because a scale bar that
is wrong looks exactly like one that is right.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from plexora.server.utils import metacache

_log = logging.getLogger(__name__)

#: Units a stated physical size may arrive in, as microns per unit.
_TO_MICRONS = {
    "µm": 1.0, "um": 1.0, "micron": 1.0, "microns": 1.0, "micrometer": 1.0,
    "micrometre": 1.0, "μm": 1.0,
    "nm": 1e-3, "nanometer": 1e-3, "nanometre": 1e-3,
    "mm": 1e3, "millimeter": 1e3, "millimetre": 1e3,
    "cm": 1e4, "m": 1e6, "meter": 1e6, "metre": 1e6,
    "å": 1e-4, "angstrom": 1e-4,
}


def to_microns(value, unit) -> float | None:
    """`value` in `unit`, as microns; None when either is unusable."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not value > 0:
        return None
    unit = getattr(unit, "value", unit)
    key = str(unit or "µm").strip().lower()
    factor = _TO_MICRONS.get(key)
    return value * factor if factor is not None else None


def _plain(raw) -> dict:
    if raw is None:
        return {}
    if hasattr(raw, "model_dump"):
        try:
            return raw.model_dump(mode="json")
        except Exception:
            return {}
    if isinstance(raw, Mapping):
        return dict(raw)
    return {}


def _from_metadata(raw) -> dict | None:
    plain = _plain(raw)
    value = to_microns(plain.get("physical_size_x"), plain.get("physical_size_x_unit"))
    if value is None:
        return None
    return {"value": value, "unit": "µm", "source": "metadata",
            "raw": {"value": plain.get("physical_size_x"),
                    "unit": str(getattr(plain.get("physical_size_x_unit"), "value",
                                        plain.get("physical_size_x_unit")) or "µm")}}


@metacache.per_file
def _local_metadata(path: str):
    """The file's own statement of scale, by the same layout dispatch
    `LocalImageProvider.open` makes -- but reading only the metadata."""
    from plexora.server.utils import brightfield, dicom_wsi, ome_zarr, xenium_focus

    if xenium_focus.is_focus_dir(path):
        return xenium_focus.physical_metadata(path)
    if ome_zarr.is_zarr_image_path(path):
        return ome_zarr.physical_metadata(ome_zarr.open_image(path))
    if dicom_wsi.is_dicom_path(path):
        # Closed here, not left to the garbage collector: the slide holds a
        # handle per instance file, which on Windows keeps them locked.
        opened = dicom_wsi.open_image(path)
        try:
            return dicom_wsi.physical_metadata(opened)
        finally:
            opened.close()
    from plexora.server.utils import formats

    if formats.handles(path):
        return formats.physical_metadata(path)
    if brightfield.is_rgb_layout(path):
        return brightfield.physical_metadata(path)

    import tifffile as tf
    from ome_types import from_xml

    from plexora.server.utils.tiff_series import ImageTiff

    with ImageTiff(path) as handle:
        xml = handle.pages[0].tags["ImageDescription"].value
    try:
        return from_xml(xml).images[0].pixels
    except Exception:
        # A schema before 2016-06 (ome_types converts those with lxml, which
        # is not shipped), or a document it finds invalid: the scale is read
        # all the same. Empty, and so "uncalibrated", only when the file
        # states none.
        from plexora.server.utils import ome_xml

        return ome_xml.pixels(xml)


def _image_metadata(path: str, index: int):
    """`_local_metadata` for image `index` of a microscope file holding
    several (server/utils/formats): each image states its own scale, and the
    package remembers what it read per file version and image -- the per-file
    cache above is keyed by the path alone, which would hand one scene's
    answer to the next."""
    from plexora.server.utils import formats

    return formats.physical_metadata(path, index=index)


def pixel_size(project) -> dict | None:
    """`{value, unit: "µm", source: "manual"|"metadata", raw}` or None.

    `project` is a `Project`. Never loads a datasource and never guesses.
    """
    from plexora.server.models.project import normalize_pixel_size

    manual = normalize_pixel_size(project.image.pixel_size)
    if manual is not None:
        value = to_microns(manual["value"], manual["unit"])
        if value is not None:
            # The record's own source: a size the import read from the file
            # and wrote into the project is still the file's, not typed.
            return {"value": value, "unit": "µm", "source": manual["source"],
                    "raw": {"value": manual["value"], "unit": manual["unit"]}}

    if project.image.is_blank:
        # A table with no image: another tool's positions, kept in the microns
        # it wrote them in (`table_tidy`), are their own scale.
        # A stand-in project may have no table to ask about.
        table = getattr(project, "dataset", None)
        tidy = ((table.derived if table is not None else None) or {}).get("tidy") or {}
        if tidy.get("unit") == "um":
            return {"value": 1.0, "unit": "µm", "source": "metadata", "raw": {"value": 1.0, "unit": "µm"}}
        return None

    binding = project.resources.get("image")
    try:
        if binding is not None:
            from plexora.server.providers.node import NodeImageProvider

            return _from_metadata(NodeImageProvider(binding).ome_metadata())
        if not project.image.src:
            return None
        # An image's position in a file holding several (`ImageSpec.index`);
        # a stand-in project without one (the website's import check) is image 0.
        index = getattr(project.image, "index", 0)
        if index:
            return _from_metadata(_image_metadata(str(project.image.src), index))
        return _from_metadata(_local_metadata(str(project.image.src)))
    except ImportError as exc:
        # Not an answer about the image: a reader this environment lacks. Said
        # loudly, because "uncalibrated" is a fact users act on, and in the
        # website's first proof a missing package made a calibrated image read
        # as uncalibrated with no word anywhere (P9.md).
        _log.warning("%s: the pixel size could not be read -- %s is not installed",
                     project.name, exc.name or exc)
        return None
    except Exception as exc:
        # An unreadable header, a node that is asleep: no calibration is the
        # honest answer, and the caller already knows what to do with it.
        _log.debug("%s: no pixel size from the image -- %s", project.name, exc)
        return None


def of_file(path) -> float | None:
    """Microns per pixel as the image file at `path` states it, for an image
    that is no project's yet. None when it does not say or cannot be read."""
    try:
        return (_from_metadata(_local_metadata(str(path))) or {}).get("value")
    except Exception as exc:  # noqa: BLE001 -- as in `pixel_size`
        _log.debug("%s: no pixel size from the image -- %s", path, exc)
        return None


def describe(size: Mapping[str, Any] | None) -> str:
    """A one-line statement of the calibration, for a manifest or a reply."""
    if not size:
        return "uncalibrated (no physical pixel size is known)"
    return f"{size['value']:.4g} µm/px ({size['source']})"


def spacing(project) -> dict:
    """Micrometres per pixel along x and y and per plane along z.

    `{x, y, z}`, each `{value, unit: "µm", source}` or None: x and y are
    `pixel_size`; z is the step somebody typed (`pixel_size_z`) or, for a
    z-stack, the one its file states -- None for a flat image or a stack whose
    step nobody knows. Never guesses: a physical z from a default would put
    every cell at a made-up depth.
    """
    from plexora.server.models.project import normalize_pixel_size

    xy = pixel_size(project)
    out = {"x": xy, "y": xy, "z": None}
    manual = normalize_pixel_size(project.image.pixel_size_z)
    if manual is not None:
        value = to_microns(manual["value"], manual["unit"])
        if value is not None:
            out["z"] = {"value": value, "unit": "µm", "source": "manual"}
            return out
    if not project.image.is_volumetric:
        return out
    try:
        from plexora.server.utils.source_image import open_project_volume

        source = open_project_volume(project)
    except Exception:
        return out
    if source is None:
        return out
    try:
        step = source.volume.spacing.z
        if step.known and step.microns():
            out["z"] = {"value": step.microns(), "unit": "µm", "source": step.source}
    finally:
        source.close()
    return out
