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
#: Read as they are by SCIMAP Pro's `io.init`: an AnnData file, or the table
#: of a SpatialData store (an AnnData group inside the zarr).
ANNDATA = ("anndata", "spatialdata")
#: Vendor runs read by SCIMAP Pro's own reader for the platform, from the run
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


def has_image(name) -> bool:
    """Whether the project has a picture under its cells: its reference image
    is an image file, not the blank frame a table-only project is drawn on.

    The one definition the notebook reads wherever an image is needed (D6): the
    tissue maps' Image overlay (`tissue.pictures`), View in tissue, the gating
    routes and the image QC. It is what those draw: the reference image, the
    one the core's re-import makes of a linked image (`data.link_image`). A
    layer added over a blank frame is not it (no map, and no gate, reads a
    layer's pixels). Read from the record, nothing is opened. An unknown
    project has none."""
    try:
        image = _info(name).get("image")
    except ContextError:
        return False
    return bool(image and image.get("src"))


def images_missing(projects) -> list:
    """The projects of a notebook that have no tissue image (table-only), in order (D6)."""
    return [str(p) for p in projects or () if not has_image(p)]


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
    on_node = bool(info.get("on_node"))
    fetched = None
    if on_node:
        # A data node holds it: read from the copy Prepare fetched (fetch.py), if there is one.
        from plexora.plugins.scimap.server import fetch

        fetched = fetch.copy_of(name)
        if fetched:
            src = fetched["path"]
    run = _xenium_run(info) if kind in TABULAR and not on_node else None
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
        "on_node": on_node,
        # On a node: the copy on this computer (`fetched`), or `fetch` -- Prepare fetches it first.
        "fetched": fetched,
        "fetch": on_node and not fetched,
        "subset": dict(info.get("subset") or {}),
        "roles": {"cell_id": roles.get("cell_id"), "x": roles.get("x"), "y": roles.get("y"),
                  "image_id": roles.get("image_id"), "celltype": roles.get("celltype")},
        "markers": run_features(run) if run else list(info.get("markers") or ()),
        # A run's control probes: not genes, set aside by the reader.
        "controls": run_feature_roles(run)["controls"] if run else [],
        "run": run,
        "metadata": list(info.get("metadata_columns") or ()),
        "log_transformed": bool(info.get("log_transformed")),
        "obs_id_field": roles.get("cell_id") if kind in ANNDATA else None,
        "pixel_size": info.get("pixel_size_effective"),
        "image": info.get("image"),
        "mask": info.get("mask"),
        "coordinates": dict(info.get("coordinates") or {}),
        "supported": kind in TABULAR + ANNDATA + RUNS if not on_node else kind in TABULAR + ANNDATA,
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
    """The genes of a Xenium run's cell-feature matrix: its features without
    the control probes, which SCIMAP Pro's readXenium sets aside in
    `obsm["controls"]` by one rule for every vendor (`run_feature_roles`)."""
    return run_feature_roles(run)["genes"]


def run_feature_roles(run) -> dict:
    """`{genes, controls}` of a Xenium run's cell-feature matrix, split by
    SCIMAP Pro's control rule (name prefix or the 10x feature type); read
    from the matrix's own index, cached on the file."""
    import gzip
    import os

    path = Path(run) / "cell_feature_matrix.h5"
    folder = Path(run) / "cell_feature_matrix"
    target = path if path.is_file() else folder / "features.tsv.gz"
    try:
        stat = os.stat(target)
    except OSError:
        return {"genes": [], "controls": []}
    key = (str(target), stat.st_mtime_ns, stat.st_size)
    if key in _features:
        return _features[key]
    names, kinds = [], None
    text = lambda n: n.decode() if isinstance(n, bytes) else str(n)  # noqa: E731
    try:
        if target.suffix == ".h5":
            import h5py

            with h5py.File(target, "r") as root:
                names = [text(n) for n in root["matrix/features/name"][:]]
                if "matrix/features/feature_type" in root:
                    kinds = [text(n) for n in root["matrix/features/feature_type"][:]]
        else:
            with gzip.open(target, "rt") as handle:
                rows = [line.rstrip("\n").split("\t") for line in handle if line.strip()]
            names = [r[1] for r in rows]
            kinds = [r[2] if len(r) > 2 else None for r in rows]
    except Exception:  # noqa: BLE001 -- unknown features are an empty list
        names, kinds = [], None
    try:
        from scimappro._controls import controlMask

        mask = [bool(m) for m in controlMask(names, kinds)]
    except ImportError:  # an older SCIMAP Pro: every feature is a gene, as it read them
        mask = [False] * len(names)
    found = {"genes": [n for n, m in zip(names, mask) if not m],
             "controls": [n for n, m in zip(names, mask) if m]}
    _features[key] = found
    return found


_values: dict = {}
#: The most markers whose values are read to tell raw from logged.
_VALUE_MARKERS = 300
_values_lock = threading.Lock()


def values_of(info) -> str | None:
    """`raw`, `logged`, `scaled` or `unclear`: what a table's marker values
    look like, from a sample of its rows (`api.preview_table`; an AnnData's X,
    `_anndata_values`). This, not the viewer's `log_transformed` switch,
    decides whether Prepare logs a flat table, and says when AnnData tables
    on different scales would be joined. None without a table, or for one
    that cannot be sampled. Cached on the file's size and time and the
    markers."""
    if not info.get("has_table") or info.get("fetch"):
        return None
    if info.get("type") not in TABULAR + ANNDATA:
        return None
    import os

    from plexora import api

    src = info["src"] if info["type"] in TABULAR else anndata_path(info)
    try:
        stat = os.stat(src)
    except OSError:
        return None
    key = (src, stat.st_mtime_ns, stat.st_size, tuple(info.get("markers") or ()))
    with _values_lock:
        if key in _values:
            return _values[key]
    markers = list(info.get("markers") or ())
    try:
        if info["type"] in ANNDATA:
            found = _anndata_values(src)
        elif markers:
            # The markers are known: read their values only, never classify the columns again. A sample of
            # them says what the values are as well as all of them do (a table of thousands of markers took
            # seconds each).
            from plexora.api.records import _flat_values

            step = max(1, len(markers) // _VALUE_MARKERS)
            kind = "parquet" if str(src).lower().endswith((".parquet", ".pq")) else "csv"
            found = _flat_values(src, kind, markers[::step][:_VALUE_MARKERS])
        else:
            found = api.preview_table(src).get("values")
    except (OSError, ValueError):
        found = "unclear"
    with _values_lock:
        _values[key] = found
        while len(_values) > 4096:
            _values.pop(next(iter(_values)))
    return found


def _anndata_values(path) -> str | None:
    """`values_of` for an AnnData file: its first rows of X, a sample of up to 300 features, judged as a flat
    table's are (`values_kind`). Read with h5py, never the whole matrix; None for a store it cannot read so
    (a zarr)."""
    import numpy as np

    from plexora.api.records import _VALUE_ROWS, values_kind

    if not str(path).lower().endswith(".h5ad"):
        return None
    import h5py

    with h5py.File(path, "r") as root:
        if "X" not in root:
            return None
        node = root["X"]
        if isinstance(node, h5py.Dataset):
            rows = np.asarray(node[:_VALUE_ROWS], dtype=np.float64)
        elif str(node.attrs.get("encoding-type", "")).startswith("csc"):
            return None  # by column: the first rows are spread through the whole file
        else:
            # CSR: the first rows are one slice of data and indices.
            n_cols = int(node.attrs["shape"][1])
            indptr = node["indptr"][: _VALUE_ROWS + 1]
            end = int(indptr[-1])
            data, indices = node["data"][:end], node["indices"][:end]
            rows = np.zeros((len(indptr) - 1, n_cols))
            for i in range(len(indptr) - 1):
                rows[i, indices[indptr[i]:indptr[i + 1]]] = data[indptr[i]:indptr[i + 1]]
    if not rows.size:
        return None
    step = max(1, rows.shape[1] // _VALUE_MARKERS)
    # Keyed by place: the judgement reads the values, not the names.
    return values_kind({str(i): rows[:, i] for i in list(range(0, rows.shape[1], step))[:_VALUE_MARKERS]})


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


def dataset_of(project) -> dict | None:
    """The dataset holding `project` when it holds other projects too, else None. An image of a
    dataset opens the whole dataset's notebook, not this image alone (owner, 2026-12-13; as
    segquant's Next card does): the viewer walks the dataset, and setup checks every image."""
    for found in datasets():
        if project in found["projects"] and len(found["projects"]) > 1:
            return found
    return None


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


#: Where each table added on the start page came from: `{project: folder}`.
#: A CSV or Parquet is copied into the project's own folder when it is
#: registered, so the record alone says the copy's folder, never the person's.
SOURCES_FILE = "table_sources.json"


def _sources_path():
    from plexora.plugins.scimap.server import store

    return store.root() / SOURCES_FILE


def remember_sources(projects, path) -> None:
    """Record that `projects` were made from the table at `path`: their
    results then default to a folder beside it, not beside Plexora's copy."""
    import json
    import os

    folder = str(Path(os.path.expanduser(str(path).strip().strip("'\"").rstrip("/\\"))).absolute().parent)
    target = _sources_path()
    try:
        known = json.loads(target.read_text()) if target.is_file() else {}
    except (OSError, ValueError):
        known = {}
    known.update({str(p): folder for p in projects or ()})
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(known, indent=1))
        os.replace(tmp, target)
    except OSError:
        pass  # only a default is lost


def forget_sources(projects) -> None:
    """Drop `projects` from the record of where tables came from (deleted)."""
    import json
    import os

    target = _sources_path()
    try:
        known = json.loads(target.read_text()) if target.is_file() else {}
    except (OSError, ValueError):
        return
    gone = {str(p) for p in projects or ()}
    if not isinstance(known, dict) or not gone & set(known):
        return
    try:
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: v for k, v in known.items() if k not in gone}, indent=1))
        os.replace(tmp, target)
    except OSError:
        pass  # only a default is kept too long


def source_folder(project) -> str | None:
    """The folder `project`'s table was added from, when the start page added it."""
    import json

    try:
        return json.loads(_sources_path().read_text()).get(str(project))
    except (OSError, ValueError, AttributeError):
        return None


#: Folders too broad to hold one dataset's results: a match here means the
#: images share no real ancestor (`/Users`, `/Volumes`, `/home`, ...).
_NO_ANCESTOR = {"users", "volumes", "home", "mnt", "media", "private", "tmp", "var"}


def common_folder(folders) -> Path | None:
    """The deepest folder above every one of `folders`, or None when they
    share none worth writing to: a filesystem root, a drive, the home folder
    or a folder above it, or a top-level folder of mounts and accounts."""
    import os

    try:
        shared = Path(os.path.commonpath([str(Path(f).absolute()) for f in folders]))
    except ValueError:  # different drives, or relative and absolute mixed
        return None
    home = Path.home().absolute()
    if shared == Path(shared.anchor) or shared == home or shared in home.parents:
        return None
    if shared.parent == Path(shared.anchor) and shared.name.lower() in _NO_ANCESTOR:
        return None
    return shared


def default_results_dir(context) -> str:
    """`scimap_analysis/` beside the data: for a project, in its table's
    folder (the folder it was added from, for a table copied in); for a
    dataset, in the folder above all its tables, outside any one image's
    folder, else the first project's when they share none. Plexora's own
    folder when none of these can be written to."""
    import os

    folders = []
    for name in context.get("projects") or []:
        try:
            info = table_of(name)
        except ContextError:
            continue
        if info.get("has_table"):
            folders.append(source_folder(name) or info["folder"])
    candidates = []
    if len(set(folders)) > 1:
        shared = common_folder(folders)
        if shared is not None:
            candidates.append(shared)
    if folders:
        candidates.append(Path(folders[0]))
    for base in candidates:
        if os.access(base, os.W_OK):
            return str(base / RESULTS_DIRNAME)
    from plexora.plugins.scimap.server import store

    return str(store.root() / "results" / store.slug(context.get("name"), "analysis"))


def last_viewed(projects) -> str | None:
    """The member most recently opened in the viewer (`lastOpenedAt`), for a
    dataset step shown in the viewer: it lands on the image the user was
    looking at. A member with a tissue image comes before one without: opened
    on a table-only one, the page would ask for its image while another has one."""
    from plexora import api

    projects = [p for p in projects if has_image(p)] or list(projects)
    best, when = None, ""
    for name in projects:
        try:
            stamp = str(api.project_info(name).get("last_opened_at") or "")
        except KeyError:
            continue
        if stamp > when:
            best, when = name, stamp
    return best or (projects[0] if projects else None)
