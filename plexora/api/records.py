"""Projects and datasets as records: read and edit them without opening one.

A plugin page that manages a cohort -- the SCIMAP notebook's project list --
needs to say what a project's table is, correct a column role, group projects
into a dataset and notice when another tab did any of that, all without
loading a datasource (which loads the image and the table into this process).
These are thin: every write goes through the function the core surfaces
already use, so a role set here means what it means on the edit page.

- `project_info` / `update_project` -- one project's cell-table facts. The
  edit applies the column answers through `plexora.datasets._apply_columns`
  (the requirements modal's and the edit page's `tool_routes._apply`, with the
  file checked against the answer and put back when it will not read) and a
  new table through `plexora.datasets.configure_project`, then tells the open
  viewers (`core`/`dataset.changed`).
- `preview_table` / `create_table_project` -- a cell table before it is a
  project (its columns, the inferred split and roles, whether its values look
  logged), and registering it as a project of its own.
- `list_datasets` / `create_dataset` / `update_dataset` / `delete_dataset` --
  the folder a cohort lives in (`server/models/datasets.py`).
- `records_stamp` -- a string that moves whenever any of the above changes
  on disk, for a page to poll.
"""

from __future__ import annotations

import hashlib
import os

#: Microns per one of each unit a calibration may be stated in.
_MICRONS_PER = {"µm": 1.0, "μm": 1.0, "um": 1.0, "micron": 1.0, "microns": 1.0,
                "nm": 1e-3, "mm": 1e3}


def _project(name):
    from plexora.server.models.project import Project

    project = Project.find(name)
    if project is None:
        raise KeyError(f"no project named {name!r}")
    return project


def _microns(pixel_size):
    """A `{value, unit}` calibration in µm per pixel, or None."""
    if not pixel_size:
        return None
    factor = _MICRONS_PER.get(str(pixel_size.get("unit") or "µm").strip())
    if factor is None:
        return None
    return float(pixel_size["value"]) * factor


def _roles(project) -> dict:
    """Every column role, in the file's own vocabulary -- what `update_project`
    takes back. For AnnData/SpatialData the cell id is the obs field and x/y
    are obs columns (None when the coordinates come from an obsm array, which
    `coordinates` then names); for a flat table they are its columns."""
    from plexora.server.models.project import ROLE_NAMES

    out = {role: project.roles.get(role) for role in ROLE_NAMES}
    if project.dataset is not None and project.columns_are_structural:
        coordinates = project.dataset.coordinates or {}
        obs = coordinates.get("source") == "obs"
        out.update(cell_id=project.dataset.obs_id_field,
                   x=coordinates.get("x_column") if obs else None,
                   y=coordinates.get("y_column") if obs else None)
    return out


def list_projects() -> list:
    """Every project's name, sorted, read from the records alone.

    Returns:
        list: Project names (str).
    """
    from plexora.server.models.project import Project

    stamp = _registry_stamp()
    if stamp is not None and _listed.get("stamp") == stamp:
        return list(_listed["names"])
    names = sorted(Project.load_all())
    if stamp is not None:
        _listed.update(stamp=stamp, names=tuple(names))
    return names


#: The last `list_projects` answer and the registry files it was read from (`_registry_stamp`).
_listed: dict = {}


def _registry_stamp():
    """Every root's config.json as `(path, inode, mtime_ns, size)`, or None when one cannot be read.

    A notebook view lists the projects some 150 times (every image a step names, every guide check), and each
    listing parsed every root's registry: 2026-12-16, a 1.6 MB config.json cost half a second a view."""
    from plexora import paths

    try:
        out = []
        for root in paths.roots():
            file = paths.config_path(root)
            try:
                st = os.stat(file)
            except FileNotFoundError:
                out.append((str(file), None))
                continue
            out.append((str(file), st.st_ino, st.st_mtime_ns, st.st_size))
        return tuple(out)
    except Exception:  # noqa: BLE001 -- no stamp: read the registry
        return None


def project_info(name) -> dict:
    """One project's cell-table facts, read from its record alone.

    Nothing is loaded: no image is opened and no table is read, so this is
    cheap enough to call for every project in a list.

    Args:
        name (str): The project's name.

    Returns:
        dict: `name`, `has_table` (a table that can be read: a file whose table
        has not been chosen yet is False), `type` (`"csv"`, `"anndata"`, ...),
        `src` (the table's path) and `table` (the table inside a multi-table
        store), all None without a table; `roles` (every column role --
        `cell_id`, `x`, `y`, `image_id`, `celltype`, `z`, `t` -- None where
        unset, in the file's own vocabulary); `coordinates` (AnnData and
        SpatialData: where positions are read from, `{}` otherwise);
        `markers`; `metadata_columns` (the obs columns of an AnnData, the
        non-marker columns of a flat table); `pixel_size` (µm per pixel when a
        person recorded one, else None -- a calibration the image file states
        is read from the file and is not in the record); `image` (`{src,
        channels}`, None for a sample with no image); `mask` (`{src, status}`,
        None without one); `log_transformed`; `subset` (the table's row filter,
        `{column, value}`, `{}` without one); `on_node` (the table is held by a
        data node); `pixel_size_effective` (µm per pixel as the scale bar uses
        it: the recorded calibration, else the image file's own, else None);
        `last_opened_at` (ISO time the viewer last opened it, or None);
        `single_image` (someone answered "this table is one image" instead of
        naming an image column); `confirmed` (the requirement keys a person
        answered, sorted -- `"markers"`, `"role:cell_id"`, ...; a role whose
        key is missing was guessed when the table was read); `bundles` (the
        vendor runs or stores the project was imported from, `[{format,
        root, label}]` -- `format` `"xenium"`, `"visium"`, ...; `[]` for
        loose files).

    Raises:
        KeyError: If no project is registered under `name`.
    """
    project = _project(name)
    spec = project.dataset
    structural = spec is not None and project.columns_are_structural
    image = project.image
    seg = project.segmentation
    return {
        "name": project.name,
        "has_table": project.has_table,
        "type": spec.type if spec else None,
        "src": spec.src if spec else None,
        "table": spec.table if spec else None,
        "roles": _roles(project),
        "coordinates": dict(spec.coordinates or {}) if structural else {},
        "markers": list(project.columns.markers),
        "metadata_columns": (list(spec.obs_columns) if structural and spec.obs_columns
                             else list(project.columns.metadata)),
        "pixel_size": _microns(image.pixel_size),
        "image": (None if image.is_blank
                  else {"src": image.src, "channels": image.channel_names}),
        "mask": ({"src": seg.source or seg.derived, "status": seg.status}
                 if seg.requested else None),
        "log_transformed": project.log_transformed,
        "subset": dict(spec.subset or {}) if spec else {},
        "on_node": _on_node(project),
        "pixel_size_effective": _effective_microns(project),
        "last_opened_at": getattr(project, "last_opened_at", None),
        "single_image": bool(spec is not None and spec.single_image),
        "confirmed": sorted(project.confirmed),
        "bundles": [{"format": b.get("format"), "root": b.get("root"), "label": b.get("label")}
                    for b in getattr(project, "bundles", ()) or () if b.get("root")],
    }


def _on_node(project) -> bool:
    binding = getattr(project, "resources", {}).get("table") if hasattr(project, "resources") else None
    return bool(binding is not None and getattr(binding, "is_node", False))


def _effective_microns(project):
    """µm per pixel as the viewer's scale bar uses it: a recorded calibration,
    else the image file's own. None when neither says."""
    try:
        from plexora.server.utils import pixel_scale

        size = pixel_scale.pixel_size(project)
        return size["value"] if size else None
    except Exception:  # noqa: BLE001 -- uncalibrated is an honest answer
        return None


def update_project(name, *, roles=None, markers=None, metadata=None,
                   pixel_size=None, table_src=None, single_image=None) -> dict:
    """Edit a project's cell-table answers, as the edit page saves them.

    Each argument left None is left as it is. The answers are recorded as
    confirmed (nothing asks for them again), and the file is checked against
    them: an AnnData that cannot be read with a new cell id is put back and
    the call raises. Open viewers of the project are told its dataset changed
    (`core`/`dataset.changed`), and this server's copy is re-read if it has
    that project loaded.

    Args:
        name (str): The project's name.
        roles (dict, optional): Role -> column, in `project_info`'s `roles`
            vocabulary. `""` or None clears a role; a role not named is kept.
        markers (list, optional): The marker columns. Given alone, every
            other column the record knows becomes metadata.
        metadata (list, optional): The metadata columns. Given alone, every
            other column becomes a marker.
        pixel_size (float, optional): Microns per pixel; 0 clears it.
        table_src (str, optional): A new cell-table file (a path, or a
            `node://` address), read as `plexora.configure_project(data=...)`
            reads it. Applied before the roles, which then name its columns.
        single_image (bool, optional): True answers "the whole table is one
            image" instead of naming an image column (the image role is
            cleared). False is ignored: naming an image column in `roles`
            is what withdraws the answer.

    Returns:
        dict: `project_info(name)` after the edit.

    Raises:
        KeyError: If no project is registered under `name`.
        ValueError: If an answer cannot be applied or the file cannot be read
            with it. Nothing of the edit is kept.
    """
    from plexora import datasets as scripting
    from plexora.api import notify_viewers

    before = _project(name)
    sections = []
    try:
        if table_src is not None:
            scripting.configure_project(name, data=table_src)
            sections.append("file")
        payload = {}
        if roles:
            payload["roles"] = {role: (column or "") for role, column in roles.items()}
        if markers is not None or metadata is not None:
            payload["columns"] = {"markers": list(markers or ()),
                                  "metadata": list(metadata or ())}
        if single_image:
            payload.setdefault("roles", {})["image_id"] = ""
            payload["single_image"] = True
        if payload:
            scripting._apply_columns(name, payload)
            # Which columns are markers, and which is the id or a position,
            # change what every value of the table is read as: a viewer
            # re-reads the whole thing (agentBridge.js), as after the edit page.
            sections.append("var" if "roles" not in payload else "file")
        if pixel_size is not None:
            from plexora.datasource import set_pixel_size

            set_pixel_size(name, float(pixel_size) or None)
            # The scale bar is drawn from the loaded image's metadata, so a
            # tab reloads for it, as `/set_pixel_size` reloads the datasource.
            sections.append("file")
    except Exception:
        from plexora.server.models.project import Project

        if Project.find(name) != before:
            before.save()
        raise
    if sections:
        notify_viewers(name, "core", "dataset.changed",
                       {"sections": list(dict.fromkeys(sections)),
                        "by": "update_project"})
    return project_info(name)


# -- a table before it is a project ---------------------------------------

#: Suffixes read as each table type; anything else delimited is read as CSV.
_TABLE_TYPES = {".parquet": "parquet", ".pq": "parquet", ".h5ad": "anndata",
                ".zarr": "anndata"}
#: Rows sampled from a flat table to judge whether its values are logged.
_VALUE_ROWS = 2000


class TableSpansImages(ValueError):
    """The table holds the cells of several images, and a Plexora project is
    one image: `create_table_project(split_by=column)` makes one project per
    image. `column` names the first candidate, `images` every candidate
    column's values.

    Args:
        message (str): The sentence to show.
        images (dict): `{column: [values]}`, each obs column that tells the
            images apart and the images it names.
    """

    def __init__(self, message, images):
        super().__init__(message)
        self.images = dict(images)
        self.column = next(iter(self.images), None)


def _table_type(path) -> str:
    from pathlib import Path

    path = Path(str(path).rstrip("/"))
    kind = _TABLE_TYPES.get(path.suffix.lower(), "csv")
    if kind == "anndata" and (path / "tables").is_dir():
        # A SpatialData store: its tables are AnnData groups under tables/.
        return "spatialdata"
    return kind


def values_kind(samples) -> str:
    """`raw`, `logged`, `scaled` or `unclear` for `{marker: values}`: the
    rule the gating session uses (`plexora.agent.expression`), in one word.
    Raw intensities or counts read `raw`; log1p-like values whose shape says
    logged read `logged`; a matrix with negative values reads `scaled` (it was
    transformed already and log1p of it is undefined); anything else
    `unclear`."""
    from plexora.agent import expression

    stats = expression.classify_markers(samples)
    kind = stats.get("kind")
    says = (stats.get("shape") or {}).get("says")
    if kind == "scaled":
        return "scaled"
    if kind in ("raw_counts", "raw_intensity"):
        return "raw"
    if kind == "log_like":
        return {"logged": "logged", "raw": "raw"}.get(says, "unclear")
    return "unclear"


def preview_table(path, *, markers=None) -> dict:
    """What a cell table holds and how Plexora would read it, before it is
    registered. Reads the header and a few thousand rows, never the file.

    The same inference a new project gets (`server/models/adapters`): column
    dtypes, the marker/metadata split and the role guesses from the names.

    Args:
        path (str): A CSV, TSV, Parquet, `.h5ad`, AnnData `.zarr` or a
            SpatialData store.
        markers (list, optional): Judge `values` over these columns instead
            of the ones inferred as markers (a project's confirmed markers).

    Returns:
        dict: `type` (`"csv"`, `"parquet"`, `"anndata"` or `"spatialdata"`,
        whose first table is read); `columns`
        (`[{name, dtype}]`, a flat table's columns or an AnnData's obs
        columns); `markers`; `metadata`; `roles` (role -> guessed column,
        `cell_id`/`x`/`y`/`image_id`/`celltype`...); `values` (`raw`,
        `logged`, `scaled` or `unclear`, from a sample of the markers; None
        for AnnData, whose matrices are not sampled here); `cells` (an
        AnnData's cell count; None for a flat table, which is not counted);
        `coordinates` (AnnData: where positions would be read from);
        `images` (AnnData: `{column: [values]}` for each obs column that
        splits the table into several images -- such a table is registered
        one project per image, `create_table_project(split_by=)`).

    Raises:
        FileNotFoundError: If nothing is at `path`.
        ValueError: If the file cannot be read as a table.
    """
    from pathlib import Path

    from plexora.server.models.adapters import inspection

    if not Path(path).exists():
        raise FileNotFoundError(f"no file at {path}")
    kind = _table_type(path)
    try:
        if kind in ("anndata", "spatialdata"):
            source = Path(path)
            if kind == "spatialdata":
                tables = sorted(p.name for p in (source / "tables").iterdir() if p.is_dir())
                if not tables:
                    raise ValueError("the store holds no table")
                source = source / "tables" / tables[0]
            document = inspection.inspect_anndata(str(source))
            spec = inspection.propose_read_spec(document)
            return {"type": kind,
                    "columns": [{"name": c.get("name"), "dtype": c.get("dtype")}
                                for c in document.get("obs_columns") or ()],
                    "markers": spec["markers"], "metadata": spec["metadata"],
                    "roles": spec["roles"], "values": None,
                    "cells": document.get("n_obs"),
                    "coordinates": spec["coordinates"],
                    "images": {c["name"]: list(c.get("values") or ())
                               for c in document.get("obs_columns") or ()
                               if c.get("name") in spec["ambiguous"]} if kind == "anndata" else {}}
        document = inspection.inspect_flat_table(str(path), kind)
    except FileNotFoundError:
        raise
    except Exception as exc:  # noqa: BLE001 -- one message for any unreadable file
        raise ValueError(f"{Path(path).name} cannot be read as a table: {exc}") from exc
    return {"type": kind, "columns": document["columns"],
            "markers": document["markers"], "metadata": document["metadata"],
            "roles": document["roles"],
            "values": _flat_values(path, kind, list(markers) if markers else document["markers"]),
            "cells": None, "coordinates": {}, "images": {}}


def _flat_values(path, kind, markers):
    import numpy as np

    from plexora.server.models.adapters.flat_table import read_flat_table

    if not markers:
        return "unclear"
    try:
        frame = read_flat_table(str(path), kind, n_rows=_VALUE_ROWS)
        samples = {}
        present = set(frame.columns)  # once: a property call per marker was seconds for thousands
        for name in markers:
            if name in present:
                values = frame[name].cast(float, strict=False).to_numpy()
                samples[name] = np.asarray(values, dtype=np.float64)
        return values_kind(samples) if samples else "unclear"
    except Exception:  # noqa: BLE001 -- a guess that cannot be made is unclear
        return "unclear"


def create_table_project(path, *, name=None, dataset=None, split_by=None) -> dict:
    """Register a cell table on its own as a new project, and return it.

    The project has no image (a blank frame the size of the cells' extent):
    a CSV or Parquet is copied into the project's folder, an AnnData is read
    where it is. Column roles are guessed, not confirmed, so the viewer's
    requirements screen (or `update_project`) still settles them.

    Args:
        path (str): The table: CSV, TSV, Parquet, `.h5ad` or AnnData `.zarr`.
        name (str, optional): The project's name (refused when taken);
            derived from the file name when omitted, with a number added
            when that name is taken.
        dataset (str | dict, optional): File it under this dataset: an
            existing dataset's id, or `{"new": "Name"}`.
        split_by (str, optional): The column that tells the table's images
            apart: one project per image, named `"<name> <image>"` and filed
            together in `dataset` -- a new dataset named after the file when
            none is given. An AnnData (`preview_table`'s `images`) keeps one
            file and each project reads its own cells (`subset`); a CSV, TSV
            or Parquet is written again as one file per image (cells copied
            as written), each registered on its own. A flat table is never
            refused for holding several images: without `split_by` it is one
            project.

    Returns:
        dict: `project_info` of the new project (the first one, when split),
        plus `projects`: the names of every project made.

    Raises:
        FileNotFoundError: If nothing is at `path`.
        TableSpansImages: If the table holds several images and `split_by`
            does not say which column tells them apart. Nothing is registered.
        ValueError: If the file is not a table Plexora can register.
    """
    from pathlib import Path

    from plexora import datasets as scripting

    if not Path(path).exists():
        raise FileNotFoundError(f"no file at {path}")
    base = name or Path(str(path).rstrip("/")).stem
    taken = {n.casefold() for n in list_projects()}

    def free(wanted):
        # A name given is used as given (and refused when taken); a derived
        # one steps aside: "tonsil 2" beside an older "tonsil".
        if name is not None and wanted == name:
            return wanted
        out, i = wanted, 2
        while out.casefold() in taken:
            out, i = f"{wanted} {i}", i + 1
        taken.add(out.casefold())
        return out
    def own_dataset():
        # A dataset of its own, never one that happens to share the name --
        # except an empty one by that name (what deleting an earlier import's
        # projects leaves): it holds nothing, so the import goes back into it.
        held = {d["name"].casefold(): d for d in list_datasets()}
        label, i = base, 2
        while label.casefold() in held:
            if not held[label.casefold()].get("projects"):
                return held[label.casefold()]["id"]
            label, i = f"{base} {i}", i + 1
        return {"new": label}

    kind = _table_type(path)
    if split_by is not None and kind in ("csv", "parquet"):
        # A flat table of several images: one file per image, each registered
        # as its own project (each is copied into its project's folder, so the
        # parts are written to a temporary folder and gone afterwards).
        import tempfile

        from spatialbridge.tables import image_label

        try:
            with tempfile.TemporaryDirectory(prefix="plexora-split-") as tmp:
                parts = _split_flat(path, split_by, tmp)
                if len(parts) < 2:
                    made = [scripting.import_sample(str(path), name=free(base), dataset=dataset, wait=True)]
                else:
                    dataset = dataset or own_dataset()
                    made = []
                    for label, part in parts:
                        # "S1.ome.tif" is the image S1.
                        project = scripting.import_sample(part, name=free(f"{base} {image_label(label)}"), dataset=dataset,
                                                          wait=True)
                        made.append(project)
                        if isinstance(dataset, dict):
                            dataset = _dataset_of(project) or dataset
        except Exception as exc:  # noqa: BLE001 -- one message for any refusal
            raise ValueError(str(exc) or f"{Path(path).name} could not be registered") from exc
        info = project_info(made[0])
        if not info["has_table"]:
            raise ValueError(f"{Path(path).name} was registered but holds no cell table")
        return {**info, "projects": made}
    images = preview_table(path).get("images") or {} if kind == "anndata" else {}
    if images and split_by is None:
        column, values = next(iter(images.items()))
        shown = ", ".join(str(v) for v in values[:4]) + (" ..." if len(values) > 4 else "")
        raise TableSpansImages(f"{Path(path).name} holds {len(values)} images in the column "
                               f"{column} ({shown}); a project is one image.", images)
    try:
        if split_by is None:
            made = [scripting.import_sample(str(path), name=free(base), dataset=dataset, wait=True)]
        else:
            if split_by not in images:
                raise ValueError(f"{split_by!r} is not a column that splits {Path(path).name} into images")
            dataset = dataset or own_dataset()
            made = []
            for value in images[split_by]:
                project = scripting.import_sample(str(path), name=free(f"{base} {value}"), dataset=dataset, wait=True)
                scripting.configure_project(project, data=str(path),
                                            subset={"column": split_by, "value": str(value)})
                made.append(project)
                if isinstance(dataset, dict):
                    # The first project made the dataset; the rest join it.
                    dataset = _dataset_of(project) or dataset
    except TableSpansImages:
        raise
    except Exception as exc:  # noqa: BLE001 -- one message for any refusal
        raise ValueError(str(exc) or f"{Path(path).name} could not be registered") from exc
    info = project_info(made[0])
    if not info["has_table"]:
        raise ValueError(f"{Path(path).name} was registered but holds no cell table")
    return {**info, "projects": made}


def flat_images(path, column) -> list:
    """The distinct values of `column` in a CSV, TSV or Parquet, in the order
    they first appear, read from the whole column (never a sample: a table
    sorted by image holds its second image past any sample). Empty cells are
    not an image."""
    from pathlib import Path

    import polars as pl

    from plexora.server.models.adapters.flat_table import delimited_options, readable
    from plexora.server.providers.browser import page_table

    kind = _table_type(path)
    # On the website the page reads a picked table (polars there cannot).
    held = page_table(path, kind, only=(column,), as_text=(column,))
    if held is not None:
        frame = held.lazy()
    elif kind == "parquet":
        frame = pl.scan_parquet(str(path))
    else:
        path = readable(path)
        options = delimited_options(path)
        options.pop("decimal_comma", None)
        frame = pl.scan_csv(str(path), infer_schema=False, **options)
    if column not in frame.collect_schema().names():
        raise ValueError(f"{Path(path).name} has no column {column!r}")
    values = (frame.select(pl.col(column).cast(pl.Utf8)).unique(maintain_order=True)
              .collect().get_column(column).to_list())
    return [v for v in values if v is not None and str(v).strip() != ""]


def _split_flat(path, column, folder) -> list:
    """`[(image, part)]`: the table at `path` written again as one file per
    value of `column`, into `folder`, in the table's own format. A delimited
    table's cells are copied as the text they were written as (`as_text`), so
    no value is re-spelled; a Parquet keeps its types. Rows with no image are
    one more part, named "no image"."""
    import re
    from pathlib import Path

    import polars as pl

    from plexora.server.models.adapters.flat_table import delimited_options, read_flat_table

    source = Path(path)
    kind = _table_type(path)
    frame = read_flat_table(source, kind, as_text=True)
    if column not in frame.columns:
        raise ValueError(f"{source.name} has no column {column!r}")
    key = pl.col(column).cast(pl.Utf8)
    frame = frame.with_columns(pl.when(key.str.strip_chars() == "").then(None).otherwise(key).alias("__image__"))
    separator = delimited_options(source).get("separator", ",") if kind != "parquet" else None
    out, used = [], set()
    for (value,), part in frame.partition_by("__image__", as_dict=True, maintain_order=True).items():
        part = part.drop("__image__")
        label = "no image" if value is None else str(value)
        stem = re.sub(r"[^\w.+-]+", "_", f"{source.stem}_{label}").strip("_") or "part"
        name, i = stem, 2
        while name.casefold() in used:
            name, i = f"{stem}_{i}", i + 1
        used.add(name.casefold())
        target = Path(folder) / (name + (source.suffix or ".csv"))
        if kind == "parquet":
            part.write_parquet(target)
        else:
            part.write_csv(target, separator=separator)
        out.append((label, str(target)))
    return out


def _dataset_of(project):
    for dataset in list_datasets():
        if project in dataset.get("projects", ()):
            return dataset["id"]
    return None


# -- datasets --------------------------------------------------------------


def _known() -> set:
    from plexora.server.models.project import Project

    return set(Project.load_all())


def list_datasets() -> list:
    """Every dataset, by name.

    Returns:
        list: One dict per dataset, `{id, name, description, createdAt,
        meta, projects, projectCount}` -- the same record `GET /datasets`
        lists. `projects` holds the member projects that exist now.
    """
    from plexora.server.models import datasets

    return [dataset.to_wire()
            for dataset in sorted(datasets.load_all(known=_known()).values(),
                                  key=lambda d: d.name.casefold())]


def create_dataset(name, projects=()) -> dict:
    """Make a dataset. Each project is taken out of any dataset it was in.

    Args:
        name (str): Its name; unique, ignoring case.
        projects (list, optional): Names of projects to put in it.

    Returns:
        dict: The new dataset, as `list_datasets` lists one.

    Raises:
        ValueError: If the name is empty or taken, or a project does not exist.
    """
    from plexora.server.models import datasets

    return datasets.create(name, projects=projects or (), known=_known()).to_wire()


def update_dataset(dataset_id, *, name=None, projects=None, meta=None) -> dict:
    """Rename a dataset, set its members, or edit its `meta`.

    Args:
        dataset_id (str): The dataset's id.
        name (str, optional): A new name.
        projects (list, optional): Exactly the projects it holds afterwards.
            A project added is taken out of any other dataset; one dropped is
            in none.
        meta (dict, optional): Merged into its `meta` key by key; a key set to
            None is removed.

    Returns:
        dict: The dataset after the edit, as `list_datasets` lists one.

    Raises:
        ValueError: If there is no such dataset, the name is taken, or a
            project does not exist.
    """
    from plexora.server.models import datasets

    known = _known()
    dataset = datasets.get(dataset_id, known=known)
    if name is not None:
        dataset = datasets.rename(dataset_id, name)
    if projects is not None:
        wanted = datasets._check_projects(projects, known)
        dropped = [member for member in dataset.projects if member not in wanted]
        if dropped:
            datasets.assign(dropped, None, known=known)
        added = [member for member in wanted if member not in dataset.projects]
        if added:
            datasets.assign(added, dataset_id, known=known)
    if meta is not None:
        datasets.describe(dataset_id, meta=dict(meta))
    return datasets.get(dataset_id, known=known).to_wire()


def delete_dataset(dataset_id) -> dict:
    """Delete a dataset. Its projects are not touched; they are in none.

    Args:
        dataset_id (str): The dataset's id.

    Returns:
        dict: `{id, released}`, the projects it held.

    Raises:
        ValueError: If there is no such dataset.
    """
    from plexora.server.models import datasets

    dataset = datasets.remove(dataset_id)
    if dataset is None:
        raise datasets.DatasetError(f"no dataset with id {dataset_id!r}")
    return {"id": dataset.id, "released": list(dataset.projects)}


def delete_project(name) -> dict:
    """Delete a project: its record, its dataset membership and the folder
    Plexora keeps for it (what the Projects page's Delete does).

    Plexora's own folder for the project goes -- a CSV copied in when it was
    registered goes with it -- and so does what a plugin wrote for it
    elsewhere (`Plugin.project_deleted_factory`): the masks and tables
    Segment & Quantify made beside the image. The person's own files (the
    image, a mask or table they brought) are never touched, and neither are
    files another project still reads or files at web addresses.

    Args:
        name (str): The project's name.

    Returns:
        dict: `{name, released, left_on_disk, removed, kept}`: what was
        released of its remote cache, the folder's path when some of it could
        not be removed (None when it is gone), and the files plugins removed
        and kept (`{path, why}`).

    Raises:
        KeyError: If no project is registered under `name`.
        PermissionError: If the project is on a shared data directory.
    """
    import shutil
    import time
    from pathlib import Path

    from plexora import paths
    from plexora.server.models import data_model, datasets, layer_jobs, remote_sources
    from plexora.server.models.project import all_projects

    project = _project(name)
    if project.is_shared:
        # A shared project belongs to whoever provisioned the root it sits on:
        # refused rather than allowed to fail against a read-only filesystem,
        # and so a WRITABLE shared root cannot let one user delete a project
        # every other user on the machine is working from.
        raise PermissionError("This project is on a shared data directory and cannot be deleted from Plexora.")
    # Where its folder is, asked while the project is still registered:
    # `project_state_dir` finds a project of the library the website shares by
    # its entry in that library's registry, and answers the data root once the
    # entry is gone -- which would leave the real folder on disk.
    directory = Path(paths.project_state_dir(name))
    # The server holding it open would keep serving it to a project imported
    # later under the same name, and holds its files open besides.
    data_model.unload(name)
    project.delete()
    # The grouping goes with it. Here rather than inside `Project.delete()`:
    # that primitive is also how a half-finished registration is rolled back.
    datasets.forget_project(name)
    # Its finished layer builds too, so a sample imported again under this
    # name is not shown the old one's outcome (a running build keeps its record).
    layer_jobs.forget(name, keep_running=True)
    # Retried a few times: on Windows a file another process has open refuses
    # deletion, and `rmtree` would otherwise give up with part of it left.
    for attempt in range(10):
        if not directory.exists():
            break
        shutil.rmtree(directory, ignore_errors=True)
        if directory.exists() and attempt < 9:
            time.sleep(0.2)
    left = str(directory) if directory.exists() else None
    released = remote_sources.release(project, all_projects())
    removed, kept = [], []
    from plexora.api.features import _call_plugins

    for _plugin, answer in _call_plugins(name, "project_deleted_factory", "delete"):
        removed += list(answer.get("removed") or [])
        kept += list(answer.get("kept") or [])
    return {"name": name, "released": released, "left_on_disk": left, "removed": removed, "kept": kept}


def records_stamp() -> str:
    """A short string that changes whenever a project record or a dataset does.

    Made from the modification time and size of every root's `config.json`
    and of the user's `datasets.json` files: no file is read. A page polls it
    and re-lists only when it moves. It moves for writes that change nothing
    a page shows as well -- opening a project stamps when it was last opened.

    Returns:
        str: 16 hex characters.
    """
    from plexora import paths
    from plexora.server.models import datasets

    files = [paths.config_path(root) for root in paths.roots()]
    files += [datasets.datasets_path(root) for root in paths.owned_roots()]
    parts = []
    for path in dict.fromkeys(files):
        try:
            stat = os.stat(path)
            parts.append(f"{path}\0{stat.st_mtime_ns}\0{stat.st_size}")
        except OSError:
            parts.append(f"{path}\0-")
    return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()[:16]
