"""What a notebook is about: one project, or a dataset of several.

Read from Plexora's own records and never by loading a datasource: the page
must open in milliseconds even when the viewer has nothing loaded, and asking
a datasource a question loads it.
"""

from __future__ import annotations

import threading
from pathlib import Path

#: Table formats the Prepare step can turn into a working AnnData.
TABULAR = ("csv", "parquet")
#: Read as they are by Scimap Pro's `io.init`: an AnnData file, or the table
#: of a SpatialData store (an AnnData group inside the zarr).
ANNDATA = ("anndata", "spatialdata")
#: Vendor runs read by Scimap Pro's own reader for the platform, from the run
#: folder the project was imported from (`api.project_info`'s `bundles`): a
#: Xenium project's table in Plexora is its cells.parquet (centroids and
#: summary counts), while the genes are in the run's cell_feature_matrix.
RUNS = ("xenium",)


def anndata_path(info) -> str:
    """What `io.init` is handed for a project's table: the file, or for a
    SpatialData store the table's own group (`<store>/tables/<name>`)."""
    if info.get("type") == "spatialdata":
        return str(Path(info["src"]) / "tables" / (info.get("table") or "table"))
    return str(info["src"])


class ContextError(ValueError):
    def __init__(self, message, code="invalid_context"):
        super().__init__(message)
        self.code = code


def _info(name) -> dict:
    from plexora import api

    try:
        return api.project_info(name)
    except KeyError as exc:
        raise ContextError(f"There is no project called {name!r}.", "unknown_project") from exc


def table_of(name) -> dict:
    """The project's cell table, as the Prepare step needs it, or a refusal
    that says what is missing. Read from Plexora's record (`api.project_info`),
    never by loading the project."""
    info = _info(name)
    if not info.get("has_table") or not info.get("src"):
        return {"project": name, "has_table": False}
    roles = info.get("roles") or {}
    src = str(info["src"])
    kind = info.get("type")
    run = _xenium_run(info) if kind in TABULAR else None
    if run:
        kind = "xenium"
    return {
        "project": name,
        "has_table": True,
        "type": kind,
        "src": src,
        "file": Path(run).name if run else Path(src).name,
        "folder": str(Path(src).parent),
        "table": info.get("table") or "",
        "on_node": bool(info.get("on_node")),
        "subset": dict(info.get("subset") or {}),
        "roles": {"cell_id": roles.get("cell_id"), "x": roles.get("x"), "y": roles.get("y"),
                  "image_id": roles.get("image_id"), "celltype": roles.get("celltype")},
        "markers": run_features(run) if run else list(info.get("markers") or ()),
        "run": run,
        "metadata": list(info.get("metadata_columns") or ()),
        "log_transformed": bool(info.get("log_transformed")),
        "obs_id_field": roles.get("cell_id") if kind in ANNDATA else None,
        "pixel_size": info.get("pixel_size_effective"),
        "image": info.get("image"),
        "mask": info.get("mask"),
        "coordinates": dict(info.get("coordinates") or {}),
        "supported": kind in TABULAR + ANNDATA + RUNS and not info.get("on_node"),
        "confirmed": list(info.get("confirmed") or ()),
        "single_image": bool(info.get("single_image")),
    }


def _xenium_run(info) -> str | None:
    """The Xenium run folder a project was imported from, when it is still
    there and still holds its cell-feature matrix."""
    for bundle in info.get("bundles") or ():
        root = bundle.get("root")
        if bundle.get("format") == "xenium" and root:
            path = Path(root)
            if (path / "cell_feature_matrix.h5").is_file() or (path / "cell_feature_matrix").is_dir():
                return str(path)
    return None


_features: dict = {}


def run_features(run) -> list:
    """The features of a Xenium run's cell-feature matrix (genes and the
    control probes), as Scimap Pro's readXenium keeps them; read from the
    matrix's own index, cached on the file."""
    import gzip
    import os

    path = Path(run) / "cell_feature_matrix.h5"
    folder = Path(run) / "cell_feature_matrix"
    target = path if path.is_file() else folder / "features.tsv.gz"
    try:
        stat = os.stat(target)
    except OSError:
        return []
    key = (str(target), stat.st_mtime_ns, stat.st_size)
    if key in _features:
        return _features[key]
    names = []
    try:
        if target.suffix == ".h5":
            import h5py

            with h5py.File(target, "r") as root:
                names = [n.decode() if isinstance(n, bytes) else str(n) for n in root["matrix/features/name"][:]]
        else:
            with gzip.open(target, "rt") as handle:
                names = [line.split("\t")[1] for line in handle if line.strip()]
    except Exception:  # noqa: BLE001 -- unknown features are an empty list
        names = []
    _features[key] = names
    return names


_values: dict = {}
_values_lock = threading.Lock()


def values_of(info) -> str | None:
    """`raw`, `logged`, `scaled` or `unclear`: what a flat table's marker
    values look like, from a sample of its rows (`api.preview_table`). This,
    not the viewer's `log_transformed` switch, decides whether Prepare logs
    them. None for an AnnData (its matrices are read as they are) or without
    a table. Cached on the file's size and time and the markers."""
    if not info.get("has_table") or info.get("type") not in TABULAR or info.get("on_node"):
        return None
    import os

    from plexora import api

    src = info["src"]
    try:
        stat = os.stat(src)
    except OSError:
        return None
    key = (src, stat.st_mtime_ns, stat.st_size, tuple(info.get("markers") or ()))
    with _values_lock:
        if key in _values:
            return _values[key]
    try:
        found = api.preview_table(src, markers=info.get("markers") or None).get("values")
    except (OSError, ValueError):
        found = "unclear"
    with _values_lock:
        _values[key] = found
        while len(_values) > 256:
            _values.pop(next(iter(_values)))
    return found


def projects() -> list:
    """Every project, for the project picker."""
    from plexora import api

    out = []
    for name in api.list_projects():
        try:
            info = api.project_info(name)
        except KeyError:
            continue
        out.append({"name": name, "has_table": bool(info.get("has_table")), "type": info.get("type")})
    return out


def datasets() -> list:
    from plexora import api

    return [{"id": d["id"], "name": d["name"], "projects": list(d.get("projects") or []),
             "meta": d.get("meta") or {}} for d in api.list_datasets()]


def dataset(dataset_id) -> dict:
    for found in datasets():
        if found["id"] == dataset_id:
            return found
    raise ContextError("That dataset no longer exists.", "unknown_dataset")


def resolve(kind, ref) -> dict:
    """`{kind, id, name, projects}` for a project name or a dataset id."""
    if kind == "project":
        _info(ref)
        return {"kind": "project", "id": ref, "name": ref, "projects": [ref]}
    if kind == "dataset":
        found = dataset(ref)
        if not found["projects"]:
            raise ContextError("That dataset has no projects yet.", "empty_dataset")
        return {"kind": "dataset", "id": found["id"], "name": found["name"],
                "projects": found["projects"]}
    raise ContextError(f"unknown context kind {kind!r}")


#: The folder results go in, beside the data.
RESULTS_DIRNAME = "scimap_analysis"


def default_results_dir(context) -> str:
    """`scimap_analysis/` beside the data: for a project, in its table's
    folder; for a dataset, in the folder its tables share, else the first
    project's. Plexora's own folder when that cannot be written to."""
    import os

    folders = []
    for name in context.get("projects") or []:
        try:
            info = table_of(name)
        except ContextError:
            continue
        if info.get("has_table"):
            folders.append(info["folder"])
    if folders:
        shared = folders[0] if len(set(folders)) == 1 else None
        base = Path(shared or folders[0])
        if os.access(base, os.W_OK):
            return str(base / RESULTS_DIRNAME)
    from plexora.plugins.scimap.server import store

    return str(store.root() / "results" / store.slug(context.get("name"), "analysis"))


def last_viewed(projects) -> str | None:
    """The member most recently opened in the viewer (`lastOpenedAt`), for a
    dataset step shown in the viewer: it lands on the image the user was
    looking at."""
    from plexora import api

    best, when = None, ""
    for name in projects:
        try:
            stamp = str(api.project_info(name).get("last_opened_at") or "")
        except KeyError:
            continue
        if stamp > when:
            best, when = name, stamp
    return best or (projects[0] if projects else None)
