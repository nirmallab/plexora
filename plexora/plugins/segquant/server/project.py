"""What a run needs from the project record, read without loading the project.

- The image SCIMAP Pro reads: the original file when Plexora keeps a copy
  for the viewer, never the lossy `.pyramid.approx` copy.
- The channel names the viewer shows, with a blank one called `channel_<n>`
  (owner, 2026-12-12: never blocks).
- The pixel size, or None: then the run is in pixels (owner, 2026-12-12).
- Where outputs go: beside the image by default, named after it
  (`<image>_cells.ome.tif`, `<image>_nuclei.ome.tif`, `<image>.h5ad`),
  the formats from Settings. A folder that cannot be written falls back to
  Plexora's own and says so.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SETTINGS_KEY = "segquant"
MASK_FORMATS = ("ome-tiff", "zarr", "both")
TABLE_FORMATS = ("h5ad", "csv")
DEFAULTS = {"maskFormat": "ome-tiff", "tableFormat": "h5ad"}
_IMAGE_SUFFIXES = (".ome.tiff", ".ome.tif", ".ome.zarr", ".tiff", ".tif", ".zarr", ".svs", ".ndpi",
                   ".qptiff", ".czi", ".nd2", ".lif", ".vsi", ".scn", ".mrxs", ".btf")


def settings() -> dict:
    from plexora import paths

    saved = dict(paths.read_settings().get(SETTINGS_KEY) or {})
    out = dict(DEFAULTS)
    if saved.get("maskFormat") in MASK_FORMATS:
        out["maskFormat"] = saved["maskFormat"]
    if saved.get("tableFormat") in TABLE_FORMATS:
        out["tableFormat"] = saved["tableFormat"]
    if saved.get("python"):
        out["python"] = saved["python"]
    return out


def image_stem(path: str | Path) -> str:
    name = Path(path).name
    lower = name.lower()
    for suffix in _IMAGE_SUFFIXES:
        if lower.endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem


def channel_names(names) -> list[str]:
    return [str(n).strip() if str(n or "").strip() else f"channel_{i + 1}" for i, n in enumerate(names)]


def writable(folder: Path) -> bool:
    folder = Path(folder)
    probe = folder
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return os.access(probe, os.W_OK)


def fallback_folder(project: str) -> Path:
    from plexora import paths

    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", project) or "project"
    return paths.data_root() / "segquant" / safe


def working_root(project: str) -> Path:
    """Where the .masks.zarr working store lives when the masks go out as TIFFs."""
    from plexora import paths

    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", project) or "project"
    return paths.data_root() / ".cache" / "segquant" / "stores" / safe


def describe(name: str) -> dict:
    """The project as the page and a run see it."""
    from plexora import api
    from plexora.server.utils.pixel_scale import pixel_size

    data = api.project_data(name)
    project = data.project
    spec = project.image
    source = data.image.source
    out = {"project": name, "problems": []}
    if source is None:
        out["problems"].append({"kind": "no-image", "text": "This project has no image."})
        return out
    if not source.is_local:
        out["problems"].append({"kind": "node", "text": "The image is on a data node; segment it there."})
    original = spec.source if spec.source and Path(spec.source).exists() else spec.src
    out["image"] = str(original)
    out["viewerImage"] = str(spec.src)
    out["size"] = list(source.size)
    if str(original).endswith(".approx") or ".pyramid.approx" in str(original):
        out["problems"].append({"kind": "approx",
                                "text": "Only Plexora's approximate copy of this image is here; "
                                        "measurements need the original file."})
    if getattr(spec, "index", 0):
        out["problems"].append({"kind": "multi",
                                "text": "This image is one of several in its file; "
                                        "segmenting it on its own is not supported yet."})
    raw_names = data.image.channel_names
    out["channels"] = channel_names(raw_names)
    out["unnamed"] = sum(1 for n in raw_names if not str(n or "").strip())
    size = pixel_size(project)
    out["pixelSize"] = size["value"] if size else None
    out["pixelSizeSource"] = size["source"] if size else None
    out["hasMask"] = bool(project.segmentation.requested)
    # The mask the project shows, as the person's own file: what "Measure this
    # mask" measures. None when there is none, or when it is not a file
    # SCIMAP Pro can measure (polygons, a mask on a data node).
    own = project.segmentation.source if project.segmentation else None
    out["mask"] = None
    out["maskProblem"] = None
    if own:
        problem = mask_problem(own, out.get("size"))
        out["mask"] = None if problem else str(own)
        out["maskProblem"] = problem
    out["hasTable"] = bool(data.table.available)
    out["outputs"] = outputs(name, out["image"])
    out["dataset"] = dataset_of(name)
    return out


MASK_SUFFIXES = (".ome.tif", ".ome.tiff", ".tif", ".tiff")


def _zarr(path: Path) -> bool:
    return path.is_dir() and any((path / name).exists() for name in (".zarray", ".zgroup", ".zattrs", "zarr.json"))


def mask_size(path: Path) -> tuple[int, int] | None:
    """(width, height) of a TIFF label mask, read from its header; None when
    the header does not say (a Zarr, an unreadable file)."""
    try:
        import tifffile

        with tifffile.TiffFile(str(path)) as tif:
            shape = tif.series[0].shape
    except Exception:  # noqa: BLE001 - SCIMAP Pro reads it, and says what is wrong
        return None
    return (int(shape[-1]), int(shape[-2])) if len(shape) >= 2 else None


def mask_problem(path, image_size=None) -> str | None:
    """Why this file cannot be measured as a label mask of this image, or None.

    A TIFF (OME-TIFF) or a Zarr label array on this computer, the image's size
    when its header says so. Read from the header only, never the pixels."""
    text = str(path or "").strip()
    if not text:
        return "Choose a mask file."
    target = Path(text).expanduser()
    if not target.is_absolute():
        return "Give the mask's full path."
    if not target.exists():
        return f"There is no file at {target}."
    if target.is_dir():
        if not _zarr(target):
            return "That is a folder, not a mask. Choose a TIFF, or a Zarr label image."
        return None
    if not target.name.lower().endswith(MASK_SUFFIXES):
        return "A mask to measure is a TIFF (or OME-TIFF) of cell labels, or a Zarr label image."
    size = mask_size(target)
    if size and image_size and tuple(size) != tuple(int(v) for v in image_size):
        return (f"The mask is {size[0]:,} × {size[1]:,} pixels and the image {int(image_size[0]):,} × "
                f"{int(image_size[1]):,}: a mask must match its image pixel for pixel.")
    return None


def dataset_of(name: str) -> dict | None:
    """The dataset holding this project, in its own order, or None."""
    try:
        from plexora.server.models import datasets as registry

        found = registry.membership().get(name)
    except Exception:  # noqa: BLE001 - no datasets file is no dataset
        return None
    if found is None:
        return None
    return {"id": found.id, "name": found.name, "projects": list(found.projects)}


def clean_stem(name) -> str | None:
    """A file name typed on the page, as the stem of every file a run writes.

    None for nothing typed; ValueError for a name that is not one file name.
    """
    text = str(name or "").strip()
    for suffix in (".ome.tif", ".ome.tiff", ".tif", ".tiff", ".h5ad", ".csv", ".masks.zarr", ".zarr"):
        if text.lower().endswith(suffix):
            text = text[: -len(suffix)]
    if not text:
        return None
    if any(c in text for c in '/\\:*?"<>|') or text in (".", "..") or text.startswith("."):
        raise ValueError("A file name cannot hold / \\ : * ? \" < > | or start with a dot.")
    return text


def outputs(project: str, image: str, folder: str | None = None, fmt: dict | None = None,
            stem: str | None = None, table_only: bool = False) -> dict:
    """The files a run writes, before it runs. `stem` replaces the image's name.
    `table_only`: a run that measures a mask it was given writes the table alone."""
    fmt = fmt or settings()
    default = image_stem(image)
    stem = stem or default
    chosen = Path(folder).expanduser() if folder else Path(image).parent
    fallback = None
    if not writable(chosen):
        fallback = str(chosen)
        chosen = fallback_folder(project)
    files = {}
    if table_only:
        pass
    elif fmt["maskFormat"] in ("ome-tiff", "both"):
        files["cells"] = str(chosen / f"{stem}_cells.ome.tif")
        files["nuclei"] = str(chosen / f"{stem}_nuclei.ome.tif")
    if fmt["maskFormat"] in ("zarr", "both") and not table_only:
        files["masks"] = str(chosen / f"{stem}.masks.zarr")
    files["table"] = str(chosen / f"{stem}.{fmt['tableFormat']}")
    exists = [p for p in files.values() if Path(p).exists()]
    return {"folder": str(chosen), "stem": stem, "defaultStem": default, "custom": stem != default,
            "files": files, "exists": exists,
            "readOnly": fallback, "maskFormat": fmt["maskFormat"], "tableFormat": fmt["tableFormat"]}
