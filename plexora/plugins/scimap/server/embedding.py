"""The embedding behind a lasso: every cell's coordinates, its identity in the
viewer, its colour, and labels written back.

The page draws every cell (scimapScatterGL.js, WebGL2), so what it needs is
compact and sent once: two float32 per cell for an embedding, one uint16 code
or one float32 per cell for a colour. These go as binary (`pack`), never JSON:
four million cells of JSON numbers is a hundred megabytes of text to parse.

**Identity.** A cell picked here must be the same cell on the tissue. The
viewer keys cells by (project, mask label) -- the id every cell layer's colour
table is indexed by (`label_overlay.cell_ids`: the cell-id role's column, else
the table's positional id). `identity()` maps each working-file row to that
pair from the working file itself (`_identity`: the cell-id column, else row order), once
per working file and set of projects, cached beside the notebook. The page
then speaks mask labels to core's selection (services/cellSelection.js), and
Cell Explorer draws it without asking anyone.

**Labels.** `write_label` puts a label on the chosen rows of one obs column,
a categorical, in place in the working file -- the samples.py pattern, under
the file's lock, so it can never land in the middle of a step's write. Only a
column made by labelling (or a new one) can be written: a step's result or a
column that came with the data is refused, so a label cannot quietly change
what a clustering said. The previous state of the column is kept, once, for
Undo.
"""

from __future__ import annotations

import json
import os
import re
import struct
import threading

import numpy as np

MISSING = 0xFFFF
UNLABELED = "Unlabeled"

#: The embeddings people mean by name, in the order the picker lists them.
KNOWN = (("X_umap", "UMAP"), ("X_tsne", "t-SNE"), ("X_pca", "PCA"), ("X_diffmap", "Diffusion map"),
         ("X_phate", "PHATE"), ("X_draw_graph_fa", "Force-directed"))
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

_lock = threading.Lock()
_values_cache: dict = {}


# -- binary framing -------------------------------------------------------


def pack(meta: dict, arrays: list[tuple[str, np.ndarray]]) -> bytes:
    """`PXB1 | uint32 json length | json | pad to 4 | arrays, each 4-aligned`.

    `meta["arrays"]` lists each array's name, dtype, length and byte offset,
    so the page makes typed-array views over one buffer with no copy."""
    blobs = []
    described = []
    offset = 0
    for name, array in arrays:
        data = np.ascontiguousarray(array)
        raw = data.tobytes()
        described.append({"name": name, "dtype": str(data.dtype), "length": int(data.size), "offset": offset})
        pad = (-len(raw)) % 4
        blobs.append(raw + b"\0" * pad)
        offset += len(raw) + pad
    head = json.dumps({**meta, "arrays": described}, separators=(",", ":")).encode()
    head += b" " * ((-(8 + len(head))) % 4)
    return b"PXB1" + struct.pack("<I", len(head)) + head + b"".join(blobs)


# -- what the file holds --------------------------------------------------


def catalogue(work) -> dict:
    """Embeddings and colour-by columns of the working file (`work_of`)."""
    import h5py

    path = work["path"]
    out = []
    with h5py.File(str(path), "r") as f:
        obsm = f.get("obsm")
        keys = list(obsm.keys()) if obsm is not None else []
        shapes = {k: tuple(obsm[k].shape) for k in keys if hasattr(obsm[k], "shape")}
    known = dict(KNOWN)
    order = [k for k, _ in KNOWN if k in shapes] + sorted(k for k in shapes if k not in known)
    for key in order:
        shape = shapes[key]
        if len(shape) != 2 or shape[1] < 2 or not is_embedding(key):
            continue
        out.append({"key": key, "label": label_of(key), "dims": int(shape[1])})
    image_column = work.get("image_column") or "imageid"
    columns = work.get("columns") or []
    labels = [c["name"] for c in columns if c.get("kind") == "category" and c["name"] != image_column]
    meta = work.get("metadata") or []
    meta = meta.get("columns") or [] if isinstance(meta, dict) else meta
    meta = {m if isinstance(m, str) else str((m or {}).get("name", "")) for m in meta}
    metadata = [c for c in labels if c in meta]
    positions_entry = None
    if has_positions(work):
        positions_entry = {"key": SPATIAL, "label": "Tissue", "images": images_of(work),
                           "y_down": True, "equal": True, **scale_of(work)}
    return {
        "embeddings": out,
        "positions": positions_entry,
        "n_cells": int(work.get("n_cells") or 0),
        "image_column": image_column,
        "columns": {
            "labels": [c for c in labels if c not in metadata],
            "metadata": metadata + ([image_column] if any(c["name"] == image_column for c in columns) else []),
            "numbers": [c["name"] for c in columns if c.get("kind") == "number"],
            "markers": list(work.get("markers") or []),
        },
    }


#: obsm entries that are not embeddings: positions, gate calls, neighbor
#: counts, graphs.
NOT_EMBEDDING = re.compile(r"spatial|gate|calls|count|connectiv|distance|neighbo", re.I)


def is_embedding(key) -> bool:
    return not NOT_EMBEDDING.search(str(key))


def label_of(key) -> str:
    """UMAP for `umap`, `X_umap` or `umap_2`; the key itself otherwise."""
    known = dict(KNOWN)
    if key in known:
        return known[key]
    low = str(key).lower()
    for word, name in (("umap", "UMAP"), ("tsne", "t-SNE"), ("pca", "PCA"), ("diffmap", "Diffusion map"),
                       ("phate", "PHATE")):
        if word in low:
            base = str(key).removeprefix("X_")
            return name if base.lower() == word else f"{name} ({base})"
    return str(key).removeprefix("X_")


def coords(path, key, dims=(0, 1)) -> tuple[np.ndarray, list]:
    """`(float32 [n*2] interleaved x,y, [xmin, xmax, ymin, ymax])`."""
    import h5py

    with h5py.File(str(path), "r") as f:
        if key not in f["obsm"]:
            raise KeyError(key)
        data = f["obsm"][key]
        a, b = int(dims[0]), int(dims[1])
        if max(a, b) >= data.shape[1] or min(a, b) < 0:
            raise KeyError(f"{key} has {data.shape[1]} dimensions")
        xy = np.asarray(data[:, [a, b]] if a < b else data[:, [b, a]][:, ::-1], dtype=np.float32)
    finite = np.isfinite(xy).all(axis=1)
    if finite.any():
        lo = xy[finite].min(axis=0)
        hi = xy[finite].max(axis=0)
        extent = [float(lo[0]), float(hi[0]), float(lo[1]), float(hi[1])]
    else:
        extent = [0.0, 1.0, 0.0, 1.0]
    xy[~finite] = np.nan
    return xy.reshape(-1), extent


#: Below this many cells the frame is the whole extent: a few outliers are a large share of a small dataset.
FRAME_MIN_CELLS = 2_000
#: The share of cells, per axis, cut from each end when framing an embedding.
FRAME_TAIL = 0.001
#: The margin around the framed cells, as a share of their span.
FRAME_MARGIN = 0.06


def frame(xy, extent) -> list:
    """The part of an embedding the plot opens on: per axis, the 0.1st to 99.9th percentile of the cells plus a
    margin, never past the extent. A principal component's tail of a few hundred cells otherwise sets the frame,
    and the cloud every other cell is in fills a quarter of the plot (a corrected PCA of 230,806 cells: 99.8% of
    them within -8.7 to 4.5 on PC1, the extent -18.2 to 5.9). The cells outside it are still drawn; zooming out
    or Fit shows them. `extent` stays the true bounds, which the binning of a heat surface relies on."""
    points = np.asarray(xy, dtype=np.float32).reshape(-1, 2)
    points = points[np.isfinite(points).all(axis=1)]
    if len(points) < FRAME_MIN_CELLS:
        return list(extent)
    lo, hi = np.quantile(points, [FRAME_TAIL, 1.0 - FRAME_TAIL], axis=0)
    pad = (hi - lo) * FRAME_MARGIN
    lo, hi = lo - pad, hi + pad
    out = [max(float(lo[0]), extent[0]), min(float(hi[0]), extent[1]),
           max(float(lo[1]), extent[2]), min(float(hi[1]), extent[3])]
    return out if out[1] > out[0] and out[3] > out[2] else list(extent)


# -- positions: the tissue as one more coordinate pair (C5, OWNER-REQ-04) ----

#: The coordinate key the page asks for to draw cells where they are.
SPATIAL = "spatial"


def scale_of(work) -> dict:
    """`{unit, microns_per_unit}` of the cell positions: the data facts'
    unit, then the one pixel size every project shares. `microns_per_unit`
    None when the size of a unit is not known (no scale bar in µm then)."""
    work = work or {}
    unit = work.get("coordinate_unit") or work.get("coordinates")
    per = work.get("microns_per_unit")
    if not per and unit == "um":
        per = 1.0
    if not per:
        sizes = {float(v) for v in (work.get("pixel_size") or {}).values() if v}
        per = sizes.pop() if len(sizes) == 1 else None
    try:
        per = float(per) if per else None
    except (TypeError, ValueError):
        per = None
    return {"unit": "µm" if unit == "um" else "px", "microns_per_unit": per}


def images_of(work) -> list:
    """The image names of the working file, in natural order ([] with no image column)."""
    column = work.get("image_column") or "imageid"
    if not any(c["name"] == column for c in work.get("columns") or []):
        return []
    try:
        names, codes = categorical_codes(work["path"], column)
    except KeyError:
        return []
    present = set(np.unique(codes[codes != MISSING]).tolist())
    return [n for i, n in enumerate(names) if i in present]


def positions(work, image=None) -> tuple[np.ndarray, list]:
    """Every cell's position, `(float32 [n*2] interleaved x,y, extent)`, rows
    as in the working file so a selection is the same bitmask as on the
    UMAP. With `image`, cells of other images are NaN (the page draws and
    selects none of them) and the extent is that image's."""
    from plexora.plugins.scimap.server import results

    path = work["path"]
    x = np.asarray(results.obs_column(path, work.get("x_column") or "X_centroid"), dtype=np.float32)
    y = np.asarray(results.obs_column(path, work.get("y_column") or "Y_centroid"), dtype=np.float32)
    xy = np.stack([x, y], axis=1)
    if image not in (None, ""):
        column = work.get("image_column") or "imageid"
        names, codes = categorical_codes(path, column)
        if str(image) not in names:
            raise KeyError(image)
        xy[codes != names.index(str(image))] = np.nan
    finite = np.isfinite(xy).all(axis=1)
    if finite.any():
        lo = xy[finite].min(axis=0)
        hi = xy[finite].max(axis=0)
        extent = [float(lo[0]), float(hi[0]), float(lo[1]), float(hi[1])]
    else:
        extent = [0.0, 1.0, 0.0, 1.0]
    xy[~finite] = np.nan
    return np.ascontiguousarray(xy).reshape(-1), extent


def has_positions(work) -> bool:
    names = {c["name"] for c in work.get("columns") or []}
    return (work.get("x_column") or "X_centroid") in names and (work.get("y_column") or "Y_centroid") in names


# -- identity: working-file row -> (project, mask label) --------------------


def identity(work, projects, cache_dir) -> tuple[list, np.ndarray, np.ndarray]:
    """`(projects, project code per row (uint16), mask label per row (uint32,
    0 where the row matches no cell of a loaded project))`."""
    path = work["path"]
    stamp = os.stat(path).st_mtime_ns
    tag = f"v2|{stamp}|{'|'.join(projects)}"
    cache = cache_dir / "identity.npz"
    try:
        # Closed before a stale cache is replaced below: an open NpzFile blocks os.replace on Windows.
        with np.load(cache, allow_pickle=False) as hit:
            if str(hit["tag"]) == tag:
                return list(projects), hit["codes"], hit["labels"]
    except (OSError, KeyError, ValueError):
        pass
    codes, labels = _identity(work, projects)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache_dir / "identity.part.npz"
        np.savez(tmp, tag=np.asarray(tag), codes=codes, labels=labels)
        os.replace(tmp, cache)
    except OSError:
        pass
    return list(projects), codes, labels


def image_codes(work) -> tuple[list, np.ndarray]:
    """`(image values, code per row (uint16; MISSING past 65,534 values))` of the working file's image column."""
    from plexora.plugins.scimap.server import results

    values = results.obs_column(work["path"], work.get("image_column") or "imageid").astype(str)
    names, inverse = np.unique(np.asarray(values), return_inverse=True)
    codes = inverse.astype(np.uint16) if len(names) < MISSING else np.full(len(values), MISSING, dtype=np.uint16)
    return [str(n) for n in names], codes


def _identity(work, projects):
    """The mask label of each row, by the viewer's own rule without loading
    anything heavy: a project with a cell-id role is keyed by that column's
    value, which Prepare copied into the working file (`cell_column`); one
    without is keyed by its table's positional id, the row's place among that
    project's rows. Loading the project's geometry instead would open its
    image, which a project on a server or a moved drive may not have."""
    from plexora import api
    from plexora.plugins.scimap.server import results

    path = work["path"]
    images = results.obs_column(path, work.get("image_column") or "imageid").astype(str)
    n = len(images)
    codes = np.full(n, MISSING, dtype=np.uint16)
    labels = np.zeros(n, dtype=np.uint32)
    single = len(projects) == 1
    cell_column = work.get("cell_column")
    ids = None
    if cell_column:
        try:
            raw = np.asarray(results.obs_column(path, cell_column))
            ids = _as_labels(raw)
        except KeyError:
            ids = None
    # Values named after a project's file (Prepare), and the pieces of an image split into separate samples
    # (pieces.py), are that project's cells too.
    named = {str(k): str(v) for k, v in (work.get("image_projects") or {}).items()}
    owner = dict(named)
    for piece, parent in (work.get("image_pieces") or {}).items():
        owner[str(piece)] = named.get(str(parent), str(parent))
    for index, name in enumerate(projects):
        values = [name] + [v for v, p in owner.items() if p == name]
        mine = np.isin(images, values) if len(values) > 1 else images == name
        if single and not mine.any():
            # One project whose file names its image something else (an
            # AnnData opened in place): every row is this project's.
            mine = np.ones(n, dtype=bool)
        if not mine.any():
            continue
        try:
            roles = (api.project_info(name) or {}).get("roles") or {}
        except Exception:  # noqa: BLE001 -- a project that cannot be read matches nothing
            continue
        where = np.flatnonzero(mine)
        codes[where] = index
        if roles.get("cell_id") and ids is not None:
            labels[where] = ids[where]
        else:
            labels[where] = np.arange(len(where), dtype=np.uint32)
    return codes, labels


def _as_labels(raw) -> np.ndarray:
    """Ids as uint32 mask labels; 0 (background, never a cell) where a value
    will not survive the trip -- a text id, a negative, a NaN."""
    out = np.zeros(len(raw), dtype=np.uint32)
    try:
        values = raw.astype(np.float64)
    except (TypeError, ValueError):
        values = np.array([_number(v) for v in raw.tolist()], dtype=np.float64)
    keep = np.isfinite(values) & (values >= 0) & (values < 2 ** 32) & (values == np.floor(values))
    out[keep] = values[keep].astype(np.uint32)
    return out


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


# -- colour ---------------------------------------------------------------


def _result_values(work, key) -> np.ndarray:
    """A per-cell column of a stored result, `'<result>:<column>'` (a
    distance to one kind of cell), read by SCIMAP Pro the way its tissue map
    reads it: every cell, in row order."""
    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    frame = sm.pl.spatialScatterPlot(str(work["path"]), colorBy=[key], returnData=True, maxPoints=None,
                                     xCoordinate=work.get("x_column") or "X_centroid",
                                     yCoordinate=work.get("y_column") or "Y_centroid",
                                     show=False, verbose=False)
    if isinstance(frame, tuple):
        frame = frame[0]
    values = np.asarray(frame[key], dtype=np.float32)
    if values.size != int(work.get("n_cells") or values.size):
        raise ValueError(f"{key} has no value per cell.")
    return values


def color(work, column, layer=None) -> tuple[dict, np.ndarray]:
    """`(meta, values)`: uint16 codes and categories for a label column, or
    float32 values and a display range for a number or a marker (read from
    `layer` when one is named), or a stored result's per-cell column."""
    path = work["path"]
    kinds = {c["name"]: c.get("kind") for c in work.get("columns") or []}
    if column in kinds and kinds[column] in ("category", "id"):
        cats, codes = categorical_codes(path, column)
        if len(cats) >= MISSING:
            raise ValueError(f"{column} has too many groups to color by")
        return _category_meta(path, column, cats, codes, work), codes
    markers = set(work.get("markers") or [])
    if column not in kinds and column not in markers and ":" in str(column):
        values = _result_values(work, column)
    else:
        if layer not in (None, "", "X") and (column not in markers
                                             or layer not in (work.get("layers") or []) + ["raw"]):
            layer = None
        values = _numbers(work, column, layer if column in markers else None)
    finite = values[np.isfinite(values)]
    if finite.size:
        lo, hi = np.percentile(finite, [1, 99])
        if hi <= lo:
            lo, hi = float(finite.min()), float(finite.max())
    else:
        lo, hi = 0.0, 1.0
    return ({"column": column, "kind": "number", "range": [float(lo), float(hi)],
             "marker": column in markers, "layer": layer if column in markers else None}, values)


def _category_meta(path, column, cats, codes, work=None) -> dict:
    """A label column's legend: its groups in order, each one's colour (the
    notebook's map, which the figures are drawn in too: WP35) and count."""
    from plexora.plugins.scimap.server import overlay, palette

    missing = codes == MISSING
    counts = np.bincount(codes[~missing], minlength=len(cats)) if len(cats) else np.zeros(0)
    colors = next((dict(c.get("colors") or {}) for c in (work or {}).get("columns") or ()
                   if c.get("name") == column), None)
    try:
        colors = {**palette.colors(path, column), **(colors or {})}
    except Exception:  # noqa: BLE001
        colors = colors or {}
    fallback = overlay.colors_for(cats)
    # Clustering's suggested names of this data object's column (notebooks._column_names), for the legend.
    named = next((dict(c.get("names") or {}) for c in (work or {}).get("columns") or ()
                  if c.get("name") == column and c.get("names")), None)
    return {"column": column, "kind": "category", "categories": cats,
            "colors": [colors.get(c) or fallback[c] for c in cats],
            "counts": [int(v) for v in counts], "missing": int(missing.sum()), "n": int(codes.size),
            **({"names": [named.get(str(c)) for c in cats]} if named else {})}


def legend(work, column, image=None) -> dict | None:
    """The UMAP's legend for a map of one image colored by `column`: the same
    groups and colours, counted over that image's cells. None when the
    column is not a label column."""
    kinds = {c["name"]: c.get("kind") for c in work.get("columns") or []}
    if kinds.get(column) not in ("category", "id"):
        return None
    path = work["path"]
    cats, codes = categorical_codes(path, column)
    if len(cats) >= MISSING:
        return None
    image_column = work.get("image_column")
    if image is not None and image_column and image_column != column:
        names, where = categorical_codes(path, image_column)
        if str(image) in names:
            codes = codes[where == names.index(str(image))]
    return _category_meta(path, column, cats, codes, work)


NOT_A_VALUE = {"nan", "none", "", "<na>"}


def _read_categorical(obs, column):
    """One obs column as a pandas Categorical (missing values code -1)."""
    import pandas as pd
    from anndata.io import read_elem

    values = read_elem(obs[column])
    if isinstance(values, pd.Categorical):
        return values
    return pd.Categorical(pd.Series(values, dtype=object).where(pd.notna(values), None))


def categorical_codes(path, column) -> tuple[list, np.ndarray]:
    """`(categories in natural order, uint16 code per cell, MISSING where
    none)` -- on the codes, never a string per cell: four million cells
    colour in a fraction of a second."""
    import h5py

    from plexora.plugins.scimap.server import results

    with h5py.File(str(path), "r") as f:
        if column not in f["obs"]:
            raise KeyError(column)
        cat = _read_categorical(f["obs"], column)
    names = [str(c) for c in cat.categories]
    keep = [i for i, c in enumerate(names) if c.strip().lower() not in NOT_A_VALUE]
    ordered = results.natural([names[i] for i in keep])
    where = {c: i for i, c in enumerate(ordered)}
    remap = np.full(len(names) + 1, MISSING, dtype=np.uint16)  # last slot: code -1
    for i in keep:
        remap[i] = where[names[i]]
    codes = remap[np.asarray(cat.codes, dtype=np.int64)]
    return ordered, codes


def _numbers(work, column, layer=None) -> np.ndarray:
    """A numeric obs column, or one marker's column of X (or of `layer`:
    "raw", "X" or a named layer), as float32 (cached on the file's
    modification time: the matrix is read in row blocks)."""
    from plexora.plugins.scimap.server import results

    path = work["path"]
    stamp = os.stat(path).st_mtime_ns
    layer = None if layer in (None, "", "X") else str(layer)
    key = (str(path), column, layer, stamp)
    with _lock:
        if key in _values_cache:
            return _values_cache[key]
    markers = list(work.get("markers") or [])
    if column in markers or layer is not None:
        values = _marker(path, column if layer else markers.index(column), layer)
    else:
        values = np.asarray(results.obs_column(path, column), dtype=np.float32)
    with _lock:
        if len(_values_cache) > 16:
            _values_cache.clear()
        _values_cache[key] = values
    return values


def marker_values(work, marker, layer=None) -> np.ndarray:
    """One marker's value per cell, as stored in `layer` (no transform: the
    Gate step logs on the page when asked, the way the plots draw it)."""
    if marker not in set(work.get("markers") or []):
        raise KeyError(marker)
    if layer not in (None, "", "X") and layer not in (work.get("layers") or []):
        raise KeyError(layer)
    return _numbers(work, marker, layer)


def _layer_node(f, layer):
    """`(matrix node, var group)` for `layer`: "raw" is `layers/raw` when the
    file has one, else `.raw` (whose genes may be more than X's)."""
    if layer is None:
        return f["X"], f["var"]
    if layer == "raw" and not ("layers" in f and "raw" in f["layers"]):
        return f["raw/X"], f["raw/var"]
    return f["layers"][layer], f["var"]


_var_names_cache = {}


def _var_index(var, name):
    """A gene's position in a layer's own var index, the index read once per file and version."""
    from anndata.io import read_elem

    index_key = var.attrs.get("_index", "_index")
    import os

    key = (var.file.filename, var.name, index_key, os.path.getmtime(var.file.filename))
    positions = _var_names_cache.get(key)
    if positions is None:
        positions = {str(v): i for i, v in enumerate(read_elem(var[index_key]))}
        if len(_var_names_cache) > 8:
            _var_names_cache.clear()
        _var_names_cache[key] = positions
    if str(name) not in positions:
        raise ValueError(f"{name} is not in this layer")
    return positions[str(name)]


def _marker(path, j, layer=None) -> np.ndarray:
    """Column `j` of X; with `layer`, `j` is the marker's name, looked up in
    that layer's own genes."""
    import h5py
    import scipy.sparse as sp
    from anndata.io import read_elem

    with h5py.File(str(path), "r") as f:
        X, var = _layer_node(f, layer)
        if layer is not None:
            j = _var_index(var, j)
        if isinstance(X, h5py.Dataset):
            n = X.shape[0]
            out = np.empty(n, dtype=np.float32)
            step = 500_000
            for start in range(0, n, step):
                out[start:start + step] = X[start:start + step, j]
            return out
        found = _sparse_column(X, j)
        if found is not None:
            return found
        matrix = read_elem(X)
        column = matrix[:, j]
        column = column.toarray() if sp.issparse(column) else np.asarray(column)
        return np.asarray(column, dtype=np.float32).reshape(-1)


#: Stored entries a CSR column read takes per block (data and indices, about 100 MB at float32/int32).
SPARSE_BLOCK = 12_000_000


def _sparse_column(group, j):
    """Column `j` of an AnnData sparse group read from its arrays, never the whole matrix (a 1M-cell, 5,000-gene
    file was read whole per marker). CSC: the column's own slice. CSR: the entries in blocks, those of column
    `j` kept and placed on their rows. None when the group is not one of these."""
    import h5py

    if not isinstance(group, h5py.Group) or not {"data", "indices", "indptr"} <= set(group.keys()):
        return None
    kind = str(group.attrs.get("encoding-type", ""))
    shape = tuple(int(v) for v in group.attrs.get("shape", ()))
    if len(shape) != 2:
        return None
    n_rows = shape[0]
    out = np.zeros(n_rows, dtype=np.float32)
    indptr = group["indptr"][...]
    if kind == "csc_matrix":
        lo, hi = int(indptr[j]), int(indptr[j + 1])
        out[group["indices"][lo:hi]] = group["data"][lo:hi]
        return out
    if kind != "csr_matrix":
        return None
    nnz = int(indptr[-1])
    for start in range(0, nnz, SPARSE_BLOCK):
        stop = min(nnz, start + SPARSE_BLOCK)
        hit = np.flatnonzero(group["indices"][start:stop] == j)
        if not hit.size:
            continue
        rows = np.searchsorted(indptr, start + hit, side="right") - 1
        out[rows] = group["data"][start:stop][hit]
    return out


# -- labels ---------------------------------------------------------------


class LabelError(ValueError):
    pass


class _write_lock:
    """The working file's lock, refused rather than waited on: a label typed
    while a step runs should say so, not hang the request for minutes. A lock
    held only by a reader (a finished step's summary, QA-STATE-05) is waited
    on, since that read ends in seconds."""

    #: How long a label waits on any holder, then on a reader, before it says the file is busy.
    WAIT = 3.0
    READER_WAIT = 60.0

    def __init__(self, path):
        from plexora.plugins.scimap.server import working

        self._path = path
        self._lock = working._file_lock(path)

    def __enter__(self):
        from plexora.plugins.scimap.server import working

        if self._lock.acquire(timeout=self.WAIT):
            return self
        if working.being_written(self._path) or not self._lock.acquire(timeout=self.READER_WAIT):
            raise LabelError("A step is writing the working file; label when it finishes.")
        return self

    def __exit__(self, *exc):
        self._lock.release()


def check_column(name, work, labelled):
    """Refuse a name that is not a column made by labelling or a new one."""
    name = str(name or "").strip()
    if not NAME.match(name):
        raise LabelError("A column name starts with a letter and holds letters, digits and _ only.")
    existing = {c["name"]: c.get("kind") for c in work.get("columns") or []}
    if name == (work.get("image_column") or "imageid"):
        raise LabelError(f"{name} names the images; label into another column.")
    if name in existing and name not in set(labelled or []):
        raise LabelError(f"{name} is a step's result or came with the data. Label into a new column.")
    return name


def rows_from_bitmask(blob: bytes, n: int) -> np.ndarray:
    bits = np.unpackbits(np.frombuffer(blob, dtype=np.uint8), bitorder="little")[:n]
    if bits.size < n:
        raise LabelError("The selection does not match the working file's cells.")
    return bits.astype(bool)


def _column_codes(path, column, n):
    """`(existed, categories, codes)` of one obs column, read as it is."""
    import pandas as pd

    from plexora.plugins.scimap.server import results

    with results._open(path) as f:
        if column not in f["obs"]:
            return False, [], np.full(n, -1, dtype=np.int32)
        values = results._read(f["obs"], column)
    # Missing stays missing (code -1), never the text "nan".
    series = values if isinstance(values, pd.Categorical) else pd.Categorical(pd.Series(values).astype("object"))
    return True, [str(c) for c in series.categories], np.asarray(series.codes, dtype=np.int32)


def _label_with_scimappro(path, column, value, cells, overwrite, run_id=None):
    """One `tl.labelCells` call through the notebook's run path (it opens the
    file the way every step does and writes the column back)."""
    from plexora.plugins.scimap.server import adapter, install

    if not install.supports("labels"):
        raise LabelError(install.why_not("labels"))
    adapter.execute(path, "tl.labelCells",
                    {"cells": np.asarray(cells, dtype=bool), "value": value, "label": column,
                     "overwrite": bool(overwrite)},
                    label=None, writes=[f"obs:{column}"], run_id=run_id)


def write_label(path, column, label, chosen, *, overwrite, undo_path, run_id=None) -> dict:
    """Label the `chosen` rows (a bool mask) of `column` with SCIMAP Pro's
    `tl.labelCells`. Returns `{column, label, labelled, kept, counts}`; the
    column before is kept at `undo_path` for one Undo."""
    label = str(label or "").strip()
    if not label:
        raise LabelError("Type a label first.")
    if len(label) > 120:
        raise LabelError("A label is at most 120 characters.")
    n = int(chosen.size)
    with _write_lock(path):
        existed, categories, codes = _column_codes(path, column, n)
        if existed and codes.size != n:
            raise LabelError("The selection does not match the working file's cells; reopen the step.")
        np.savez(undo_path, column=np.asarray(column), existed=np.asarray(existed),
                 codes=codes, categories=np.asarray(categories, dtype=str))
        empty = codes < 0
        target = chosen if overwrite else (chosen & empty)
        _label_with_scimappro(path, column, label, chosen, overwrite, run_id)
        _existed, after_cats, after = _column_codes(path, column, n)
    used = np.bincount(after[after >= 0], minlength=len(after_cats))
    return {"column": column, "label": label, "labelled": int(target.sum()),
            "kept": int((chosen & ~empty).sum()) if not overwrite else 0,
            "counts": {c: int(k) for c, k in zip(after_cats, used) if k}}


def undo_label(path, undo_path, run_id=None) -> dict:
    """Put the column back as it was before the last label, one
    `tl.labelCells` call per earlier label (and one clearing the rest)."""
    # Read everything and close the .npz before removing it: an open NpzFile holds the file, and on Windows
    # os.remove then fails (WinError 32) after the column was already put back.
    try:
        with np.load(undo_path, allow_pickle=False) as saved:
            column = str(saved["column"])
            codes = saved["codes"]
            categories = [str(c) for c in saved["categories"].tolist()]
            existed = bool(saved["existed"])
    except OSError as exc:
        raise LabelError("Nothing to undo.") from exc
    with _write_lock(path):
        _label_with_scimappro(path, column, None, np.ones(codes.size, dtype=bool), True, run_id)
        if existed:
            for k, category in enumerate(categories):
                cells = codes == k
                if cells.any():
                    _label_with_scimappro(path, column, category, cells, True, run_id)
    os.remove(undo_path)
    # A column the label made stays, emptied: SCIMAP Pro writes columns, it
    # does not delete them.
    return {"column": column, "removed": False, "emptied": not existed}


# -- cells in relation: edges and nearest partners on one image (the tissue viewer's link layers) --------------

#: Most pairs one answer carries: past it the page would draw a mesh nobody can read, and the bytes cost a frame.
MAX_PAIRS = 400_000


def _rows_of(work, image, column, values):
    """`(rows, xy)`: the image's rows whose `column` is one of `values` (every row of the image when no column),
    and every row's position (NaN off the image)."""
    xy, _extent = positions(work, image)
    pts = xy.reshape(-1, 2)
    keep = np.isfinite(pts).all(axis=1)
    if column:
        cats, codes = categorical_codes(work["path"], column)
        wanted = [cats.index(str(v)) for v in values or [] if str(v) in cats]
        keep &= np.isin(codes, wanted) if wanted else False
        return np.flatnonzero(keep), pts, cats, codes
    return np.flatnonzero(keep), pts, None, None


def edges(work, image, *, column=None, a=None, b=None, radius=None, knn=None) -> tuple[dict, np.ndarray]:
    """Pairs of cells of one image that are neighbors: within `radius` (the working file's units), or each cell's
    `knn` nearest. With `column`, `a` and `b`, only pairs of an `a` cell and a `b` cell (the pair an interaction
    scores). `(meta, int32 [n*2] row pairs)`, at most MAX_PAIRS, the nearest first when cut."""
    from scipy.spatial import cKDTree

    values = [v for v in (a, b) if v not in (None, "")]
    # A column with no kinds named: every pair of neighbors (an interaction with no pair chosen yet).
    rows, pts, cats, codes = _rows_of(work, image, column if values else None, values)
    meta = {"image": image, "column": column, "a": a, "b": b, "radius": radius, "knn": knn, "cut": False}
    if len(rows) < 2:
        return {**meta, "n": 0}, np.zeros(0, dtype=np.int32)
    tree = cKDTree(pts[rows])
    if knn:
        k = int(max(1, min(30, knn)))
        dist, idx = tree.query(pts[rows], k=min(k + 1, len(rows)))
        i = np.repeat(np.arange(len(rows)), idx.shape[1])
        j = idx.reshape(-1)
        d = dist.reshape(-1)
        ok = (i != j) & np.isfinite(d)
        i, j, d = i[ok], j[ok], d[ok]
        lo, hi = np.minimum(i, j), np.maximum(i, j)
        pair = np.unique(np.stack([lo, hi], axis=1), axis=0)
        i, j = pair[:, 0], pair[:, 1]
        d = np.hypot(*(pts[rows[i]] - pts[rows[j]]).T)
    else:
        r = float(radius or 0)
        if not r > 0:
            raise ValueError("A radius or a number of neighbors is needed.")
        pair = tree.query_pairs(r, output_type="ndarray")
        if not len(pair):
            return {**meta, "n": 0}, np.zeros(0, dtype=np.int32)
        i, j = pair[:, 0], pair[:, 1]
        d = np.hypot(*(pts[rows[i]] - pts[rows[j]]).T)
    if column and len(values) == 2 and values[0] != values[1]:
        ca, cb = cats.index(str(values[0])), cats.index(str(values[1]))
        ci, cj = codes[rows[i]], codes[rows[j]]
        across = ((ci == ca) & (cj == cb)) | ((ci == cb) & (cj == ca))
        i, j, d = i[across], j[across], d[across]
    if len(i) > MAX_PAIRS:
        order = np.argsort(d, kind="stable")[:MAX_PAIRS]
        i, j = i[order], j[order]
        meta["cut"] = True
    out = np.empty(2 * len(i), dtype=np.int32)
    out[0::2], out[1::2] = rows[i], rows[j]
    return {**meta, "n": int(len(i))}, out


def links(work, image, *, column, source, target) -> tuple[dict, np.ndarray, np.ndarray]:
    """Each `source` cell of one image joined to its nearest `target` cell: what a nearest-neighbor distance
    measures, drawn. No `source`: every cell of the image (what Spatial distance measures from when no kind is
    chosen). `(meta, int32 [n*2] row pairs, float32 [n] distances)`."""
    from scipy.spatial import cKDTree

    src_rows, pts, _cats, _codes = _rows_of(work, image, column if source not in (None, "") else None, [source])
    dst_rows, _pts, _c, _k = _rows_of(work, image, column, [target])
    meta = {"image": image, "column": column, "source": source, "target": target, "cut": False}
    if not len(src_rows) or not len(dst_rows):
        return {**meta, "n": 0}, np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.float32)
    tree = cKDTree(pts[dst_rows])
    same = str(source) == str(target)
    dist, idx = tree.query(pts[src_rows], k=2 if same and len(dst_rows) > 1 else 1)
    if dist.ndim == 2:
        dist, idx = dist[:, 1], idx[:, 1]
    ok = np.isfinite(dist)
    i, j, d = src_rows[ok], dst_rows[idx[ok]], dist[ok].astype(np.float32)
    if len(i) > MAX_PAIRS:
        keep = np.argsort(d, kind="stable")[:MAX_PAIRS]
        i, j, d = i[keep], j[keep], d[keep]
        meta["cut"] = True
    out = np.empty(2 * len(i), dtype=np.int32)
    out[0::2], out[1::2] = i, j
    return {**meta, "n": int(len(i))}, out, d
