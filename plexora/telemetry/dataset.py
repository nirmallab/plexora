"""What kind of project was opened, and how long opening it took -- as kinds
and bands, never as content.

`on_load_finished` is called by `data_model.LoadProgress.finish`, under the
load lock, so it only captures a few O(1) facts there and hands the rest to
the telemetry writer thread (`telemetry.defer`). The descriptor reads the
project's own record -- kinds, sizes, counts -- and never a pixel, a column
name, a marker, a path or the project's name. The name is used for one thing,
deduplicating "opened this project already this session", and only as an
in-memory hash (`Telemetry.note_project`).
"""

from __future__ import annotations

from time import perf_counter

from plexora.telemetry import schema
from plexora.telemetry.client import telemetry


def _enum(value, allowed, fallback="other"):
    return value if value in allowed else fallback


def _tile(size):
    return str(size) if size in (256, 512, 1024) else "other"


def _bit_depth(dtype_name):
    name = str(dtype_name or "")
    if name in ("uint8", "int8"):
        return "8"
    if name in ("uint16", "int16"):
        return "16"
    if name in ("uint32", "int32"):
        return "32"
    if name.startswith("float"):
        return "float"
    return "unknown"


#: A file's format from the end of its name, longest first. The name itself is
#: never sent; only this word.
_SUFFIXES = ((".ome.tif", "ome_tiff"), (".ome.tiff", "ome_tiff"), (".ome.zarr", "ome_zarr"),
             (".qptiff", "qptiff"), (".tiff", "tiff"), (".tif", "tiff"), (".zarr", "zarr"),
             (".czi", "czi"), (".nd2", "nd2"), (".lif", "lif"), (".svs", "svs"),
             (".ndpi", "ndpi"), (".mrxs", "mrxs"), (".scn", "scn"), (".bif", "bif"),
             (".vsi", "vsi"), (".ims", "ims"), (".dcm", "dicom"), (".n5", "n5"),
             (".hdf5", "hdf5"), (".h5ad", "h5ad"), (".h5", "hdf5"), (".csv", "csv"),
             (".tsv", "csv"), (".parquet", "parquet"), (".geojson", "geojson"),
             (".png", "png"), (".jpg", "jpeg"), (".jpeg", "jpeg"), (".mcd", "mcd"),
             (".oir", "oir"))


def format_of_path(path) -> str | None:
    """`ome_tiff`, `czi`, ... from a path's ending, or None when it says nothing.
    No file is opened or stat'ed."""
    text = str(path or "").rstrip("/\\").lower()
    for suffix, name in _SUFFIXES:
        if text.endswith(suffix):
            return name
    return None


def format_of(proposal) -> str | None:
    """The format of the image a proposal (or one of its samples) would register,
    else of its first file."""
    try:
        samples = getattr(proposal, "samples", None)
        layers = list(samples[0].layers if samples else getattr(proposal, "layers", ()) or ())
        first = next((l for l in layers if getattr(l, "reference", False)), None)
        for layer in ([first] if first else []) + layers:
            found = format_of_path(getattr(layer, "src", None))
            if found:
                return found
    except Exception:
        pass
    return None


def platform_of(formats=(), modality=None) -> str | None:
    """The instrument, where a run's own bundle or the image's modality says it."""
    for fmt in formats:
        if fmt in ("xenium", "visium", "visium_hd"):
            return fmt
    if modality == "xenium_morphology":
        return "xenium"
    if modality == "he":
        return "he"
    return None


def failure_of(error) -> str:
    """An import failure's class from the exception's TYPE (and errno) alone:
    its message names files."""
    import errno

    name = type(error).__name__.lower()
    if isinstance(error, FileNotFoundError):
        return "missing"
    if isinstance(error, PermissionError):
        return "permission"
    if isinstance(error, MemoryError) or "outofmemory" in name:
        return "memory"
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "disk"
    if isinstance(error, (InterruptedError, KeyboardInterrupt)) or "cancel" in name:
        return "cancelled"
    if "supportmissing" in name or "unsupported" in name or name.endswith("dependencymissing"):
        return "unsupported"
    if name in ("tifffileerror", "badzipfile", "unicodedecodeerror") or "corrupt" in name:
        return "corrupt"
    if name == "folderofsamples":
        return "mismatch"
    return "other"


#: Refused files already counted this session, as hashes: the import screen
#: inspects the same picks again on every answer.
_refused: set = set()


def unsupported(proposal) -> None:
    """Count each file a proposal could not read, once per session. A folder of
    samples is not one: it opens New Dataset."""
    if not telemetry.enabled:
        return
    try:
        for entry in proposal.unrecognised or ():
            if entry.get("dataset"):
                continue
            mark = hash(str(entry.get("path")))
            if mark in _refused:
                continue
            if len(_refused) > 4096:
                _refused.clear()
            _refused.add(mark)
            telemetry.use("data.import.unsupported")
    except Exception:
        telemetry._fail()


def is_sample_data(project) -> bool | None:
    """Whether the project's image is one of Plexora's own example downloads
    (`plexora.samples`), from the recorded path alone; None without an image."""
    try:
        src = project.image.src
        if not src:
            return None
        from pathlib import Path

        from plexora import samples

        return Path(samples.folder()) in Path(src).parents
    except Exception:
        return None


def describe(project, facts=None) -> dict:
    """The `dataset.opened` props for `project`. Every field is attempted on
    its own and left out if it cannot be read: a descriptor with a gap is
    better than none, and none is better than an exception."""
    facts = facts or {}
    props = {}

    def put(key, compute):
        try:
            value = compute()
        except Exception:
            return
        if value is not None:
            props[key] = value

    try:
        image = project.image
    except Exception:
        image = None
    put("image_kind", lambda: _enum(getattr(image, "kind", None) or "none",
                                    schema.IMAGE_KINDS))
    put("modality", lambda: _enum(getattr(image, "modality", None) or "none", schema.MODALITIES))
    put("image_type", lambda: project.image_type
        if project.image_type in ("brightfield", "fluorescence") else None)
    put("width", lambda: schema.band10(image.width) if image.width else None)
    put("height", lambda: schema.band10(image.height) if image.height else None)
    put("pixels", lambda: schema.band10(int(image.width) * int(image.height))
        if image.width and image.height else None)
    put("levels", lambda: min(32, int(image.max_level) + 1) if image.max_level is not None else None)
    put("tile", lambda: _tile(image.tile_width) if image.tile_width else None)
    channels = None
    try:
        channels = len(image.real_channels)
    except Exception:
        pass
    if channels is not None:
        props["channels_band"] = schema.band_pow2(channels)
        props["channels"] = min(4096, channels)
    if getattr(image, "kind", None) in ("brightfield", "rgb"):
        props["bit_depth"] = "rgb"
    elif facts.get("dtype"):
        props["bit_depth"] = _bit_depth(facts["dtype"])
    try:
        segmentation = project.segmentation
    except Exception:
        segmentation = None

    def seg_kind():
        if segmentation is None or not (segmentation.derived or segmentation.source):
            return "none"
        return "derived" if segmentation.derived and not segmentation.source else "mask"

    put("segmentation", seg_kind)
    put("segmentation_status", lambda: _enum(segmentation.status,
                                             ("ready", "pending", "building", "failed"))
        if segmentation is not None and props.get("segmentation") != "none" else None)
    put("table_kind", lambda: _enum(project.source_kind or "none", schema.TABLE_KINDS))
    if facts.get("rows") is not None:
        props["rows"] = schema.band10(facts["rows"])
    put("markers", lambda: schema.band_pow2(len(project.columns.markers)))
    put("metadata", lambda: schema.band_pow2(len(project.columns.metadata)))

    def layers():
        counts = {"image": 0, "labels": 0, "points": 0, "shapes": 0}
        for layer in project.all_layers:
            if layer.kind in counts:
                counts[layer.kind] = min(256, counts[layer.kind] + 1)
        return counts

    put("layers", layers)
    put("distributed", lambda: bool(project.is_distributed))
    put("node_backed", lambda: bool(facts.get("node_backed")))

    def bundles():
        formats = []
        for bundle in project.bundles or ():
            fmt = _enum(bundle.get("format"), schema.BUNDLE_FORMATS)
            if fmt not in formats:
                formats.append(fmt)
        return formats[:8] or None

    put("bundle_formats", bundles)

    def platform():
        return platform_of([b.get("format") for b in project.bundles or ()],
                           getattr(image, "modality", None))

    put("platform", platform)
    put("format", lambda: format_of_path(getattr(image, "source", None) or image.src)
        or ("dicom" if image.kind == "dicom" else None))
    put("samples", lambda: schema.band_pow2(1)
        if project.dataset and (project.dataset.single_image or project.dataset.subset)
        else None)
    if image is not None and getattr(image, "src", None):
        put("z_planes", lambda: schema.band_pow2(image.depth))
        put("time_points", lambda: schema.band_pow2(image.frames))
        put("is_3d", lambda: image.depth > 1)

    def pixel_size():
        # Only what the record holds (a value somebody typed): what a file
        # states is read from the file, which this never opens.
        stated = image.pixel_size or {}
        value, unit = float(stated["value"]), str(stated.get("unit") or "um").lower()
        microns = value * {"nm": 0.001, "um": 1.0, "µm": 1.0, "mm": 1000.0}[unit]
        if microns <= 0:
            return None
        for upper, label in ((0.25, "<0.25"), (0.5, "0.25-0.5"), (1.0, "0.5-1"), (2.0, "1-2")):
            if microns < upper:
                return label
        return ">2"

    put("pixel_size", pixel_size)
    put("sample_data", lambda: is_sample_data(project))
    return props


class LoadTimer:
    """Stage timestamps for one load, kept by `LoadProgress`."""

    __slots__ = ("start", "stages")

    def __init__(self):
        self.start = perf_counter()
        self.stages = []

    def stage(self, key):
        self.stages.append((key, perf_counter()))

    def durations(self, end=None) -> dict:
        end = perf_counter() if end is None else end
        found = {}
        marks = self.stages + [("end", end)]
        for (key, at), (_next, until) in zip(marks, marks[1:]):
            found[key] = found.get(key, 0.0) + (until - at) * 1000.0
        found["total"] = (end - self.start) * 1000.0
        return found


def outcome_of(error) -> str:
    if error is None:
        return "ready"
    if not isinstance(error, Exception):
        return "error"
    try:
        from plexora.server.models.data_model import classify_image_error

        status = classify_image_error(error)[0]
    except Exception:
        return "error"
    return status if status in schema.LOAD_OUTCOMES else "error"


def _opened(project, facts):
    telemetry.emit("dataset.opened", describe(project, facts))
    sample = is_sample_data(project)
    if sample is not None:
        telemetry.milestone("first_sample_dataset" if sample else "first_own_dataset")
    if not sample:
        _offer_markers(project)


def _offer_markers(project):
    """The panel's names, for the ones the knowledge base lacks (`markers.offer`
    decides what is read at all)."""
    image = project.image
    # A project from before images recorded what they are has no modality.
    modality = getattr(image, "modality", None) or (
        "multiplex" if project.image_type == "fluorescence" and not image.is_blank else None)
    if modality:
        from plexora.telemetry import markers

        markers.offer(image.channel_names, modality, project.name)


def on_load_finished(name, project, timer, error=None, facts=None):
    """Record one load. Called from `LoadProgress.finish`; never raises."""
    if not telemetry.enabled or project is None:
        return
    try:
        durations = timer.durations() if timer is not None else {}
        facts = dict(facts or {})
        modality = _enum(getattr(project.image, "modality", None) or "none", schema.MODALITIES)
        record = {
            "outcome": outcome_of(error),
            "remote": bool(facts.get("remote")),
            "node_backed": bool(facts.get("node_backed")),
            "modality": modality,
        }
        for stage in ("table", "segmentation", "image", "total"):
            if stage in durations:
                record[f"{stage}_ms"] = schema.band_ms(durations[stage])
        telemetry.emit("project.load", record)
        if error is None and telemetry.note_project(name):
            telemetry.defer(lambda: _opened(project, facts))
    except Exception:
        telemetry._fail()
