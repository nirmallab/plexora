"""One colour per category, by SCIMAP Pro's own rule, kept for the notebook.

The figures are SCIMAP Pro's (figures.py), so a cluster's colour is whatever
`scimappro.pl._theme.categoryColors` gives it: `uns['<column>_colors']` when the
file carries a palette of the right length, else Okabe-Ito, Vega 20 or Zeileis
28 by count, over the categories in SCIMAP Pro's order. The overlay in the
viewer and the page's swatches ask here, so the tissue, the table and the plot
agree.

A notebook keeps one map per label column (`stored`, in the notebook's meta,
WP35 / INTERPRETATION-R5-06): the first time a category is seen it takes the
colour SCIMAP Pro's rule gives it, unless another category of the column
already has that colour; then it takes the next free one. Never again does a
category change colour in that notebook, whatever the step, the data object,
the subset of categories a figure shows, or the download. `notebooks.work_of`
applies it to every label column, and from there it reaches every `pl.*` call
(`views._custom_colors`), the WebGL scatter (`embedding`), the viewer overlay
and the exports.
"""

from __future__ import annotations

import os
import re
import threading

_lock = threading.Lock()
_cache: dict = {}

# SCIMAP Pro's palettes (pl/_theme.py) as it draws them, every shade 3:1 on
# white and on dark (WP35, PR-5.3); the literals are for when it cannot be imported.
try:
    from scimappro.pl._theme import OKABE_ITO as _OKABE_ITO, VEGA_20 as _VEGA, ZEILEIS_28 as _ZEILEIS

    OKABE_ITO, _VEGA_20, _ZEILEIS_28 = tuple(_OKABE_ITO), tuple(_VEGA), tuple(_ZEILEIS)
except Exception:  # noqa: BLE001
    OKABE_ITO = ("#0072B2", "#C68800", "#009E73", "#CC79A7", "#4A9CCB", "#D55E00", "#9F9728", "#606060")
    _VEGA_20 = ("#1f77b4", "#E9730C", "#279e68", "#d62728", "#aa40fc", "#8c564b", "#D770B8", "#93994D",
                "#12A3B2", "#8296AF", "#BD8A57", "#6DA162", "#D27C7B", "#9F8EAC", "#B08C85", "#B7869B",
                "#979760", "#6F9BA3", "#ad494a", "#8c6d31")
    _ZEILEIS_28 = ()


def _read(path, column):
    import h5py
    import pandas as pd
    from anndata.io import read_elem

    with h5py.File(path, "r") as f:
        values = read_elem(f["obs"][column])
        stored = None
        name = f"{column}_colors"
        if "uns" in f and name in f["uns"]:
            raw = f["uns"][name][()]
            stored = [v.decode() if isinstance(v, bytes) else str(v) for v in list(raw)]
    return pd.Series(values), stored


#: Colours a notebook carries over to a column named from another
#: (`notebooks._inherit_colors`, PRINCIPLES-11), by (file, column).
_inherited: dict = {}


def inherit(path, column, mapping) -> None:
    """Remember that `column` of the file at `path` keeps the colours `mapping`."""
    if not path or not column or not mapping:
        return
    with _lock:
        if len(_inherited) > 256:
            _inherited.clear()
        _inherited[(str(path), str(column))] = {str(k): str(v) for k, v in mapping.items()}


def colors(path, column) -> dict[str, str]:
    """`{category: '#rrggbb'}` for one obs column of the working file: the
    colours carried over from the column it was named from when there are
    any, else SCIMAP Pro's own rule."""
    with _lock:
        carried = _inherited.get((str(path), str(column)))
    if carried:
        return dict(carried)
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    key = (str(path), column, stamp)
    with _lock:
        if key in _cache:
            return _cache[key]
    series, stored = _read(path, column)
    out = assign(distinct(series), stored)
    with _lock:
        if len(_cache) > 64:
            _cache.clear()
        _cache[key] = out
    return out


def distinct(series):
    """`series` cut to one row per distinct value, for `assign`: the colours depend on which values there
    are, never on how many cells hold each, and SCIMAP Pro's rule walks every row in Python (seconds on a
    file of a few hundred thousand cells). A categorical keeps its declared categories (used or not) and
    its missing value; a text or yes/no column keeps one row per value. Anything else is returned whole:
    pandas counts 1, 1.0 and True (or 0.0 and -0.0) as one value, which are different names here."""
    import numpy as np
    import pandas as pd

    if not isinstance(series, pd.Series):
        return series
    dtype = series.dtype
    if isinstance(dtype, pd.CategoricalDtype):
        tally = np.bincount(np.asarray(series.cat.codes, dtype=np.int64) + 1, minlength=len(dtype.categories) + 1)
        return pd.Series(pd.Categorical.from_codes(np.flatnonzero(tally) - 1, dtype=dtype))
    if not (pd.api.types.is_bool_dtype(dtype) or isinstance(dtype, pd.StringDtype) or dtype == object):
        return series
    values = pd.unique(series.array)
    if dtype == object and not all(isinstance(v, str) or v is None or (isinstance(v, float) and v != v)
                                   for v in values):
        return series
    return pd.Series(values, dtype=dtype)


#: Categories whose colour says what they are, whatever their order: a hotspot call (Hotspots' `<label>_<name>`)
#: is warm when hot and cool when cold, and a cell Check quality keeps is a quiet grey under the coloured flags.
SEMANTIC = {"hot": "#D55E00", "cold": "#0072B2", "none": "#B9C0CB"}
KEEP, KEEP_COLOR = "keep", "#C9CED6"
#: Boundaries around one region: its edge in two strong colours, the rest of each side a pale one of the same.
ZONES = {"inside": "#F2C6A0", "inner edge": "#D55E00", "outer edge": "#0072B2", "outside": "#C3D3DF"}


#: Hotspots' map of all of them (`<label>_where`): each one's own, the places several share in warm colors, the rest
#: grey. Never a warm color for one alone: those are what the map is opened for.
ALONE = ("#0072B2", "#009E73", "#8B6FC9", "#56B4E9", "#7A8B2E", "#2A6F77", "#A6793C", "#5B6B8C")
SHARED = ("#F2A516", "#E4412B", "#B5005A")
_SEVERAL = re.compile(r"^(\d+) of (\d+)$")


def is_shared_map(names) -> bool:
    """Whether these are the groups of a map of several one's hotspots ("2 of 3", ...)."""
    return any(_SEVERAL.match(str(n)) for n in names)


def is_hot_map(names) -> bool:
    """Whether these are the calls of a hotspot map: one's own, or several one's on one map. Cells with neither are not
    without a value: they are not hot."""
    held = {str(n) for n in names} - {"none"}
    return bool(held) and (held <= {"hot", "cold"} or is_shared_map(names))


def _where(names) -> dict | None:
    """The colours of a map of several one's hotspots, else None."""
    several = sorted((n for n in names if _SEVERAL.match(n)), key=lambda n: int(_SEVERAL.match(n).group(1)))
    if not several or "none" not in names:
        return None
    # Every one of them at once is the hottest; fewer step down from it.
    out = {n: SHARED[max(len(SHARED) - 2 - i, 0)] for i, n in enumerate(reversed(several))}
    alone = [n for n in names if n not in out and n != "none"]
    out.update({n: ALONE[i % len(ALONE)] for i, n in enumerate(alone)})
    return {**out, "none": SEMANTIC["none"]}


def _semantic(names) -> dict | None:
    """The fixed colours of a hot / cold / none column, of a map of several, or of the places around an edge, else
    None."""
    ordered = [str(n) for n in names]
    several = _where(ordered)
    if several:
        return several
    names = set(ordered)
    if names and names <= set(ZONES):
        return {n: ZONES[n] for n in names}
    if names and names <= set(SEMANTIC) and names & {"hot", "cold"}:
        return {n: SEMANTIC[n] for n in names}
    return None


def assign(series, stored=None) -> dict[str, str]:
    """SCIMAP Pro's colours for the categories of `series` (a pandas Series; `distinct(series)` gives the
    same colours, faster), except the categories whose colour carries a meaning (`SEMANTIC`, `KEEP`)."""
    out = _assign(series, stored)
    if stored is not None and len(stored) == len(out):
        return out
    out = _by_type(out) or out
    fixed = _semantic(out)
    if fixed:
        return fixed
    if KEEP in out and len(out) > 1:
        out[KEEP] = KEEP_COLOR
    return out


#: A cell that got no type: a quiet grey, never a colour among the types.
NO_TYPE, NO_TYPE_COLOR = ("Unknown", "Unassigned"), "#BCC2CC"
#: How the marker graph marks a call one of whose parent markers reads negative: the type's own colour, lighter.
LIKELY = " (likely)"


def _by_type(names) -> dict | None:
    """The colours of a column of cell types that holds "Unknown" or "<type> (likely)" (2026-12-29: 19 unrelated
    colours, Unknown the loudest): one colour a type, its "(likely)" cells a lighter shade of it, no type grey. None
    for any other column."""
    likely = {n: n[: -len(LIKELY)] for n in names if n.endswith(LIKELY)}
    if not likely and not any(n in NO_TYPE for n in names):
        return None
    types = sorted({likely.get(n, n) for n in names if n not in NO_TYPE})
    if not types:
        return None
    import pandas as pd

    own = _assign(pd.Series(types))
    return {n: NO_TYPE_COLOR if n in NO_TYPE else _lighter(own[likely[n]]) if n in likely else own[n] for n in names}


def _lighter(colour, share=0.5) -> str:
    """`colour` mixed with white."""
    parts = [int(colour.lstrip("#")[i: i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(v + (255 - v) * share):02x}" for v in parts)


def _assign(series, stored=None) -> dict[str, str]:
    try:
        from scimappro.pl._theme import categoryColors, categoryOrder

        names = categoryOrder(series)
        if stored is not None and len(stored) == len(names):
            out = dict(zip(names, stored))
        else:
            out = categoryColors(series, verbose=False)
    except Exception:  # noqa: BLE001 -- the same rule, by hand
        names = sorted({str(v) for v in series.astype(str)})
        shades = OKABE_ITO if len(names) <= len(OKABE_ITO) else _VEGA_20
        out = {n: shades[i % len(shades)] for i, n in enumerate(names)}
    return {str(k): str(v) for k, v in out.items()}


# -- the notebook's own map (WP35) ---------------------------------------------

#: The meta key a notebook keeps its map under: `{column: {category: colour}}`.
META_KEY = "palette"
_stored: dict = {}


def pool() -> list[str]:
    """The colours a new category takes, in order: SCIMAP Pro's palettes, then
    its hue spread (each readable on white and on dark)."""
    out = [*OKABE_ITO, *_VEGA_20, *_ZEILEIS_28]
    try:
        from scimappro.pl._theme import _hueSpread

        out += _hueSpread(256)
    except Exception:  # noqa: BLE001
        pass
    seen, unique = set(), []
    for colour in out:
        if colour.lower() not in seen:
            seen.add(colour.lower())
            unique.append(colour)
    return unique


def extend(mapping: dict, categories, proposed: dict) -> dict:
    """`mapping` with every category of `categories` it lacks added: the
    proposed colour when no category of the column has it yet, else the next
    free colour of `pool()`. Colours already given are never changed."""
    out = dict(mapping or {})
    used = {str(v).lower() for v in out.values()}
    free = None
    for category in categories:
        category = str(category)
        if category in out:
            continue
        colour = (proposed or {}).get(category)
        if not colour or str(colour).lower() in used:
            if free is None:
                free = iter([c for c in pool() if c.lower() not in used])
            colour = next((c for c in free if c.lower() not in used), None)
            if colour is None:
                colour = "#7f7f7f"
        out[category] = str(colour)
        used.add(str(colour).lower())
    return out


def stored(notebook_id) -> dict:
    """The notebook's map, `{column: {category: colour}}` ({} before any)."""
    if not notebook_id:
        return {}
    with _lock:
        if notebook_id in _stored:
            return {k: dict(v) for k, v in _stored[notebook_id].items()}
    from plexora.plugins.scimap.server import store

    try:
        value = store.get_meta(notebook_id, META_KEY, {}) or {}
    except Exception:  # noqa: BLE001 -- a notebook not in the store (a test's document) keeps none
        return {}
    value = {str(k): {str(a): str(b) for a, b in (v or {}).items()} for k, v in value.items() if isinstance(v, dict)}
    with _lock:
        _stored[notebook_id] = value
    return {k: dict(v) for k, v in value.items()}


def put_stored(notebook_id, value) -> None:
    """Replace the notebook's map (an imported bundle carries its own)."""
    from plexora.plugins.scimap.server import store

    clean = {str(k): {str(a): str(b) for a, b in (v or {}).items()}
             for k, v in (value or {}).items() if isinstance(v, dict)}
    store.put_meta(notebook_id, META_KEY, clean)
    with _lock:
        _stored[notebook_id] = clean


#: The colours a person picked (`{column: {category: colour}}`), also written into the map: their digest is
#: part of every figure's cache key, so a plot drawn before the pick is drawn again.
USER_KEY = "palette_picked"
_HEX = __import__("re").compile(r"^#[0-9a-fA-F]{6}$")


def set_color(notebook_id, column, category, color) -> dict:
    """A person's colour for one category of one column, from now on everywhere in this notebook (every
    figure, the tissue map, the UMAP, the viewer's overlay, the downloads). Returns the column's map."""
    from plexora.plugins.scimap.server import store
    from plexora.plugins.scimap.server.adapter import RunError

    column, category, color = str(column or ""), str(category or ""), str(color or "")
    if not column or not category:
        raise RunError("invalid_input", "Name the column and the group to colour.")
    if not _HEX.match(color):
        raise RunError("invalid_input", f"{color!r} is not a colour: use #RRGGBB.")
    color = color.lower()

    def put(value):
        value = {str(k): dict(v) for k, v in (value or {}).items() if isinstance(v, dict)}
        value.setdefault(column, {})[category] = color
        return value

    current = store.update_meta(notebook_id, META_KEY, put, {})
    store.update_meta(notebook_id, USER_KEY, put, {})
    with _lock:
        _stored[notebook_id] = {k: dict(v) for k, v in current.items()}
    return dict(current.get(column) or {})


def picked(notebook_id) -> dict:
    """The colours a person picked, `{column: {category: colour}}` ({} before any)."""
    from plexora.plugins.scimap.server import store

    try:
        return store.get_meta(notebook_id, USER_KEY, {}) or {}
    except Exception:  # noqa: BLE001 -- a document outside the store has none
        return {}


def picked_digest(notebook_id) -> str | None:
    """A short digest of the colours a person picked, None before any."""
    import hashlib
    import json

    chosen = picked(notebook_id)
    if not chosen:
        return None
    return hashlib.sha1(json.dumps(chosen, sort_keys=True).encode()).hexdigest()[:10]


#: Cell aggregates' name for a cell in no patch (SCIMAP Pro's word: its place is too mixed).
NO_PATCH, NO_PATCH_SAID = "non-significant", "In no patch"
#: Proximity score's names for a cell of the zone that is of no chosen type, and for one outside it. The first is part
#: of the zone, so it is a color: gray, it read as outside, and the map as gray almost all over.
ZONE_REST = {"other type": "#E6B85C", "outside": "#D5DAE1"}
ZONE_SAID = {"other type": "Other types in the zone", "outside": "Outside the zone"}


def kin(cats, columns, held) -> dict | None:
    """The colours of a column of patches (Cell aggregates) or of a zone's cells (Proximity score): each in the colour
    its cell type already has, the cells in no patch or outside the zone a quiet grey. None for any other column, or
    when no column holds those types."""
    quiet = {NO_PATCH: KEEP_COLOR} if NO_PATCH in cats else ZONE_REST if ZONE_REST.keys() <= set(cats) else None
    if quiet is None:
        return None
    kinds = {c for c in cats if c not in quiet}
    for column in columns or ():
        name, theirs = str(column.get("name")), {str(c) for c in column.get("categories") or ()}
        if kinds and not quiet.keys() & theirs and kinds <= theirs:
            known = held.get(name) or {}
            if kinds <= set(known):
                return {**{c: known[c] for c in kinds}, **quiet}
    return None


def settle(notebook_id, columns) -> dict:
    """The notebook's colours for `columns` (`[{name, categories, colors}]`, the
    working file's label columns): `{column: {category: colour}}` over each
    column's categories, adding what is new to the stored map."""
    current = stored(notebook_id)
    wanted = {}
    for column in columns or ():
        name = str(column.get("name"))
        cats = [str(c) for c in column.get("categories") or ()]
        known = current.get(name) or {}
        if any(c not in known for c in cats):
            wanted[name] = (cats, column.get("colors") or {})

    def grow(value):
        value = dict(value or {})
        # A column of patches after the cell types it takes its colours from.
        for name, (cats, proposed) in sorted(wanted.items(), key=lambda w: NO_PATCH in w[1][0] or "outside" in w[1][0]):
            value[name] = extend(value.get(name) or {}, cats, kin(cats, columns, value) or proposed)
        return value

    if wanted and notebook_id:
        from plexora.plugins.scimap.server import store

        try:
            current = store.update_meta(notebook_id, META_KEY, grow, {})
            with _lock:
                _stored[notebook_id] = {k: dict(v) for k, v in current.items()}
        except Exception:  # noqa: BLE001 -- a document outside the store: the same rule, not kept
            current = grow(current)
    elif wanted:
        current = grow(current)
    out = {}
    for column in columns or ():
        name = str(column.get("name"))
        mapping = current.get(name) or {}
        out[name] = {str(c): mapping[str(c)] for c in column.get("categories") or () if str(c) in mapping}
    return out
