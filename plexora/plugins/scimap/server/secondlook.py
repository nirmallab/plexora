"""What a person working on this data would have noticed and kept in mind: one image unlike the rest, a gate that caught
nearly every cell, a cell type whose cells look like another one.

It is said with every result that rests on it, whichever step that is, until its cause is gone or somebody has settled
it. A doubt that is only told where it arises (the gates) is forgotten two steps later, and the answer to an ordinary
question ("do responders have more macrophages?") then rests on it unsaid (2026-12-30).

    of(notebook_id, cell_id=None)    [{id, seen, look}] behind one step, or behind the notebook's cell types and gates
    everywhere(notebook_id)          {doubts: [...], steps: {cell_id: [ids]}}: the same for the page, over all steps
    settled(document)                {id: {seen, text, by, at}}: what somebody looked at, and what it turned out to be
    settle(document, op)             the notebook operation that writes one down

Nothing here is about one analysis or one cell type. Gates are held against the other images' gates; labels against what
the same label looks like in the other images (`tl.checkLabels`, SCIMAP Pro's). Both read a sample of the cells and are
kept by what they were read from, so a result waits for them once.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import re
import time
import warnings

log = logging.getLogger("plexora.scimap.secondlook")

#: Cells read for each label in each image, for each image's gates, and altogether.
PER_LABEL, PER_IMAGE, ALTOGETHER = 400, 3000, 150_000
#: Doubts told with one result.
MOST = 6
#: Statistics, not biology (12 images, 16 markers, two gates set wrong on purpose, 2026-12-30). A marker is carried by cells
#: of every kind when the log odds among the cells with another marker rise by this much over all of them; the cells that
#: should carry it are those of which this share do elsewhere, and theirs falls by this much. Fewer cells say nothing.
EVERY_KIND, SHOULD, SHOULD_FALL, FEWEST = 2.5, 0.3, 3.0, 30
#: A marker says nothing of the kinds of cell in an image when it goes with the other markers this little as it does
#: elsewhere (1 is as usual), where it is this many times (odds) as common and tells the kinds apart elsewhere at all.
SAYS_LITTLE, COMMON, TELLS = 0.3, 3.0, 1.0
#: Endings a naming step gives a label it is less sure of.
_SURE = re.compile(r"\s*\((?:likely|possible|probable)\)$", re.I)
_UNNAMED = re.compile(r"^(unknown|unassigned|other|others|none|nan|unnamed.*|unclear.*|low[- ].*|\W*|\d+)$", re.I)


# -- what a step rests on -----------------------------------------------------------------------


def _ran(cell) -> dict:
    from plexora.plugins.scimap.server import notebooks

    return (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001


def _behind(document, cell_id) -> tuple:
    """`(columns, words)`: the columns of labels a step's result rests on, through the steps it reads, and everything its
    settings say, where a marker may be named."""
    cells = document.get("cells") or []
    made = {str(_ran(c).get("label")): c for c in cells if _ran(c).get("label")}
    columns, words, seen = [], [], set()
    todo = [next((c for c in cells if c["id"] == cell_id), None)]
    while todo:
        cell = todo.pop()
        if cell is None or cell["id"] in seen:
            continue
        seen.add(cell["id"])
        ran = _ran(cell)
        words.append(json.dumps(cell.get("params") or {}, default=str))
        if cell["tool"] in _NAMES and ran.get("label"):
            columns.append(str(ran["label"]))
        for value in (ran.get("inputs") or {}).values():
            for name in value if isinstance(value, (list, tuple)) else [value]:
                if isinstance(name, str):
                    columns.append(name)
                    todo.append(made.get(name))
    return list(dict.fromkeys(columns)), " ".join(words)


#: Steps that make a column of labels.
_NAMES = ("celltypes", "name_groups")


def of(notebook_id, cell_id=None, document=None, held=None, whole=False) -> list:
    """The doubts behind a step, or behind all the notebook's cell types and gates, those that weigh most first. `whole`:
    every one of them, with what it is about (`about`: a marker, or the cell type whose cells look wrong) and the image
    it is in (`where`, "" for all of them)."""
    from plexora.plugins.scimap.server import agentsteps, notebooks, store

    document = document or store.load(notebook_id)
    work = notebooks.work_for(document, cell_id) if cell_id else notebooks.work_of(document, document.get("data_current"))
    if not work.get("exists") or not work.get("path"):
        return []
    labels = agentsteps.labelled(notebook_id) if held is None else held
    cells = {c["id"]: c for c in document["cells"]}
    if cell_id:
        if cells[cell_id]["tool"] in ("prepare", "quality"):
            return []
        columns, words = _behind(document, cell_id)
        columns = [c for c in columns if c in labels]
    else:
        # The labels in use: the ones made last, else those the data came with.
        made = [str(_ran(c).get("label")) for c in reversed(document["cells"]) if c["tool"] in _NAMES and _ran(c).get("label")]
        columns, words = [c for c in made if c in labels][:1] or [c for c in labels if not _numbered(labels[c])][:1], ""
    gated = {str(_ran(c).get("label")) for c in document["cells"] if c["tool"] == "celltypes"}
    every = cell_id is None or cells[cell_id]["tool"] == "gate" or bool(gated & set(columns))
    found = [d for d in _gates(work) if every or re.search(rf"(?<![\w-]){re.escape(d['marker'])}(?![\w-])", words)]
    for column in columns:
        if not _numbered(labels[column]):
            found += _labels(work, column, document)
    done = settled(document)
    found = [d for d in found if d["id"] not in done]
    if found and not _can_look(document, work):     # a cell table alone: nothing to look at, only numbers to read
        found = [{**d, "look": None} if re.search(r"scimap_show_cells|render_region", str(d.get("look"))) else d for d in found]
    found.sort(key=lambda d: -d["weight"])
    if whole:
        return found
    told = ("id", "seen", "look") if held is None else ("id", "seen", "short", "marker")    # the page has fewer words
    return [{k: d[k] for k in told if d.get(k)} for d in found[:MOST]]


def _can_look(document, work) -> bool:
    from plexora.plugins.scimap.server import showcells

    return showcells.can_show(document, work)


def everywhere(notebook_id) -> dict:
    """What every finished step rests on, for the page: each thing told once, and under which steps it stands."""
    from plexora.plugins.scimap.server import agentsteps, notebooks, store

    document = store.load(notebook_id)
    held = agentsteps.labelled(notebook_id)
    told, steps = {d["id"]: d for d in of(notebook_id, document=document, held=held)}, {}
    for cell in document["cells"]:
        if not _ran(cell) or notebooks._shown_run(cell).get("status") != "done":  # noqa: SLF001
            continue
        found = of(notebook_id, cell["id"], document, held)
        told.update({d["id"]: d for d in found})
        if found:
            steps[cell["id"]] = [d["id"] for d in found]
    # Labels and gates the data came with stand under the step that read it.
    under = {i for c in document["cells"] if c["tool"] in (*_NAMES, "gate") for i in steps.get(c["id"]) or ()}
    first = next((c["id"] for c in document["cells"] if c["tool"] == "prepare"), None)
    if first and (loose := [i for i in told if i not in under]):
        steps[first] = loose
    return {"doubts": list(told.values()), "steps": steps}


def _numbered(values) -> bool:
    """Clusters by number: they were made from these markers, and do not say what a cell is."""
    return all(re.fullmatch(r"\D{0,12}\d+", str(v).strip()) or _UNNAMED.match(str(v)) for v in values)


def settled(document) -> dict:
    return document.get("settled_doubts") or {}


def settle(document, op) -> None:
    """`{op: "settle_doubt", id, seen, text, by}`; without a text it is open again."""
    held = document.setdefault("settled_doubts", {})
    if op.get("text"):
        held[str(op["id"])] = {"seen": str(op.get("seen") or "")[:600], "text": str(op["text"])[:400], "by": op.get("by") or {}, "at": time.time()}
    else:
        held.pop(str(op["id"]), None)


# -- the cells ------------------------------------------------------------------------------------


class _Cells:
    """The working file, a sample of it at a time. Read here and not by SCIMAP Pro out of core, which not every licence
    has: a wrong gate is worth telling to everybody."""

    #: Bytes of one matrix read at most. Past it, blocks picked over the whole file stand for it.
    MOST, BLOCK = 1_200_000_000, 4000

    def __init__(self, path):
        import h5py

        self.f = h5py.File(path, "r")
        self.names = [str(n) for n in self._elem(self.f["var"], self.f["var"].attrs["_index"])]
        held = self.f["X"]
        self.n = int(held.shape[0] if isinstance(held, h5py.Dataset) else held.attrs["shape"][0])

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.f.close()

    @staticmethod
    def _elem(group, key):
        from anndata.io import read_elem

        return read_elem(group[key])

    def codes(self, column):
        """`(codes, names)` of a column of labels, None where the file has none."""
        import pandas as pd

        if column not in self.f["obs"]:
            return None
        held = pd.Categorical(self._elem(self.f["obs"], column))
        return held.codes.astype("int64"), [str(n) for n in held.categories]

    def matrix(self, layer):
        return self.f["X"] if layer == "X" else self.f["layers"][layer]

    def near(self, layer):
        """Which rows a sample may come from: all, or those of blocks that together are not too much to read."""
        import h5py
        import numpy as np

        held = self.matrix(layer)
        size = held.size * held.dtype.itemsize if isinstance(held, h5py.Dataset) else held["data"].size * 12
        if size <= self.MOST:
            return np.ones(self.n, dtype=bool)
        blocks = np.arange(0, self.n, self.BLOCK)
        kept = np.random.default_rng(0).permutation(blocks)[:max(1, int(len(blocks) * self.MOST / size))]
        out = np.zeros(self.n, dtype=bool)
        for start in kept:
            out[start:start + self.BLOCK] = True
        return out

    def take(self, layer, rows, columns):
        """The values of sorted `rows`, a block at a time: rows asked for one by one are read a chunk each."""
        import h5py
        import numpy as np
        import scipy.sparse as sparse
        from anndata.io import sparse_dataset

        held = self.matrix(layer)
        dense = isinstance(held, h5py.Dataset)
        source = held if dense else sparse_dataset(held)
        at = {n: i for i, n in enumerate(self.names)}
        cols, parts, step = np.array([at[c] for c in columns]), [], self.BLOCK * 5
        for start in range(0, self.n, step):
            mine = rows[np.searchsorted(rows, start):np.searchsorted(rows, start + step)]
            if len(mine):
                low, high = int(mine[0]), int(mine[-1]) + 1
                parts.append(source[low:high][mine - low][:, cols])
        return np.concatenate(parts) if dense else sparse.vstack(parts).tocsr()


def _some(key, most):
    """Up to `most` rows of every value of `key`, the same ones every time."""
    import numpy as np

    rng = np.random.default_rng(0)
    order = rng.permutation(np.flatnonzero(key >= 0))
    ranked = order[np.argsort(key[order], kind="stable")]
    sizes = np.bincount(key[order])
    while np.minimum(sizes, most).sum() > ALTOGETHER and most > 40:
        most = int(most * 0.8)
    starts = np.repeat(np.concatenate(([0], np.cumsum(sizes)[:-1])), sizes)
    return np.sort(ranked[np.arange(len(ranked)) - starts < most])


def _mark(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()[:10]


def _pct(share) -> str:
    share = 100 * float(share)
    return f"{share:.1f}%" if 0 < share < 1 else f"{share:.0f}%"


def _names(items, most=3) -> str:
    items = [str(i) for i in items]
    shown = items[:most]
    more = f" and {len(items) - most} more" if len(items) > most else ""
    return (", ".join(shown) + more) if more or len(shown) < 2 else f"{', '.join(shown[:-1])} and {shown[-1]}"


# -- gates ----------------------------------------------------------------------------------------


def _gates(work) -> list:
    from plexora.plugins.scimap.server import results, working

    if "gates" not in (work.get("uns") or []) and "gates" not in str(work.get("uns")):
        return []
    try:
        with working.read_turn(work["path"]):
            frame = results._uns_frame(work["path"], "gates")  # noqa: SLF001
            if frame is None or not len(frame.columns):
                return []
            stamp = hashlib.sha1(frame.to_csv().encode()).hexdigest()
            return list(_gates_read(str(work["path"]), str(work.get("prepared_at")), stamp, work.get("image_column") or "imageid"))
    except Exception:  # noqa: BLE001 -- a word beside the result, which stands without it
        log.debug("gates not looked at", exc_info=True)
        return []


@functools.lru_cache(maxsize=32)
def _gates_read(path, prepared, stamp, image) -> tuple:
    """The gates that do not hold in one image. How many cells are above a gate says little: one image is nearly all tumor.
    What stays the same from image to image is which markers go together. A gate set too low, below the other images',
    makes cells of every kind positive; one set too high, above them, leaves the cells that should have the marker (CD3 on
    the FOXP3+ cells) without it; and a stain that is background goes with nothing it goes with elsewhere."""
    import numpy as np

    from plexora.plugins.scimap.server import results

    frame = results._uns_frame(path, "gates").rename(columns=str)  # noqa: SLF001
    with _Cells(path) as cells:
        known = set(cells.names)
        markers = [str(m) for m in frame.index if str(m) in known]
        if cells.codes(image) is None or len(markers) < 3:
            return ()
        codes, images = cells.codes(image)
        rows = _some(np.where(cells.near("X"), codes, -1), PER_IMAGE)
        values, at = cells.take("X", rows, markers), codes[rows]
    values = np.asarray(values.todense() if hasattr(values, "todense") else values, dtype=float)
    gate = np.array([[float(frame.at[m, i]) if i in frame.columns else np.nan for m in markers] for i in images])
    share = np.full(gate.shape, np.nan)
    given = np.full((len(images), len(markers), len(markers)), np.nan)    # of the cells with the second, those with the first
    goes = np.full_like(given, np.nan)    # how much the two go together (log odds ratio), however many cells have either
    for i in range(len(images)):
        above = (values[at == i] > gate[i]).astype(float)
        if len(above) < 200:
            continue
        held = above.sum(axis=0)
        share[i] = np.where(np.isfinite(gate[i]), above.mean(axis=0), np.nan)
        both = above.T @ above
        only, neither = held[:, None] - both, len(above) - held[:, None] - held[None] + both
        goes[i] = np.log((both + .5) * (neither + .5) / ((only + .5) * (only.T + .5)))
        np.fill_diagonal(goes[i], np.nan)
        given[i] = np.where((held >= FEWEST) & np.isfinite(gate[i])[:, None], both / np.maximum(held, 1), np.nan)

    def odds(p):
        p = np.clip(p, 0.005, 0.995)
        return np.log(p / (1 - p))

    out = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)    # a marker with no gate in the other images
        for i, m in np.argwhere(np.isfinite(share)):
            rest = np.arange(len(images)) != i
            if np.isfinite(share[rest, m]).sum() < 2:
                continue
            usual, among = float(np.nanmedian(share[rest, m])), np.nanmedian(given[rest, m], axis=0)
            here = given[i, m]
            others = np.flatnonzero(np.isfinite(among) & np.isfinite(here) & (np.arange(len(markers)) != m))
            if len(others) < 2:
                continue
            moved = odds(here[others]) - odds(among[others])
            should = others[among[others] > SHOULD]
            should = should[np.argsort(-among[should], kind="stable")][:3]
            name, where = markers[m], images[i]
            level, elsewhere = gate[i, m], float(np.nanmedian(gate[rest, m]))
            as_usual = np.nanmedian(goes[rest, m], axis=0)
            told = np.isfinite(as_usual) & np.isfinite(goes[i, m])
            alike = float((as_usual[told] * goes[i, m][told]).sum() / max((as_usual[told] ** 2).sum(), 1e-9))
            tells = float(np.sqrt(np.mean(as_usual[told] ** 2))) if told.any() else 0.0
            if alike < SAYS_LITTLE and tells > TELLS and odds(share[i, m]) - odds(usual) > np.log(COMMON):
                seen = (f"{where}: {_pct(share[i, m])} of cells are {name}+, against {_pct(usual)} in the usual image, and they are not the "
                        f"cells that carry it elsewhere. The {name} stain is mostly background there, or its gate is too low.")
                weight, way = 2.5 + float(np.log(share[i, m] / max(usual, 0.005))), "low"
            elif np.median(moved) > EVERY_KIND and share[i, m] > usual and level < elsewhere:
                kinds = others[np.argsort(-moved, kind="stable")]
                kinds = [k for k in kinds if here[k] > 0.3][:2]
                seen = (f"{where}: {_pct(share[i, m])} of cells are {name}+, against {_pct(usual)} in the usual image, and cells of every kind "
                        f"are" + (": " + " and ".join(f"{_pct(here[k])} of its {markers[k]}+ cells ({_pct(among[k])} usually)" for k in kinds) if kinds else "")
                        + f". The {name} gate is too low there, or the stain is background.")
                weight, way = float(np.median(moved)), "low"
            elif len(should) and np.median(odds(here[should]) - odds(among[should])) < -SHOULD_FALL and share[i, m] < usual / 3 and level > elsewhere:
                seen = (f"{where}: {_pct(share[i, m])} of cells are {name}+, against {_pct(usual)} in the usual image, and the cells that should "
                        "be are not: " + " and ".join(f"{_pct(here[k])} of its {markers[k]}+ cells ({_pct(among[k])} usually)" for k in should[:2])
                        + f". The {name} gate is too high there, or the stain failed.")
                weight, way = float(-np.median(odds(here[should]) - odds(among[should]))), "high"
            else:
                continue
            out.append({"id": _mark("gate", name, where, round(float(gate[i, m]), 3)), "marker": name, "about": [name], "where": where, "weight": weight, "seen": seen,
                        "short": f"{where}: the {name} gate may be too {way}. {_pct(share[i, m])} positive, usually {_pct(usual)}.",
                        "look": f'render_region of {where} with {name}, or scimap_show_cells with group "brightest {name}", image "{where}"'})
    return tuple(out)


# -- labels ---------------------------------------------------------------------------------------


def _labels(work, column, document) -> list:
    from plexora.plugins.scimap.server import install, phenostep, working

    if not install.has_function("tl.checkLabels"):
        return []
    named = next((c for c in reversed(document["cells"]) if c.get("tool") == "celltypes"), None)
    try:
        with working.read_turn(work["path"]):
            with _Cells(work["path"]) as cells:
                codes, names = cells.codes(column)
            stamp = hashlib.sha1(codes.tobytes() + "\0".join(names).encode()).hexdigest()
            return list(_labels_read(str(work["path"]), str(work.get("prepared_at")), column, stamp, work.get("image_column") or "imageid",
                                     tuple(work.get("markers") or ()), _layer(work),
                                     phenostep.species_of((named or {}).get("params") or {})))
    except Exception:  # noqa: BLE001 -- a word beside the result, which stands without it
        log.debug("labels not looked at", exc_info=True)
        return []


def _layer(work) -> tuple:
    """`(matrix, modality)` the labels are held against: transcript counts, else log intensities, else what there is."""
    from plexora.plugins.scimap.server import datacard

    kinds = datacard.matrix_kinds(work)
    wanted = ("log", "intensity") if work.get("data_mode") == "imaging" else ("counts", "log")
    found = next((name for kind in wanted for name, is_ in kinds.items() if is_ == kind), "X")
    return found, "protein" if work.get("data_mode") == "imaging" else "rna"


@functools.lru_cache(maxsize=32)
def _labels_read(path, prepared, column, stamp, image, markers, layer, species) -> tuple:
    import anndata
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import headlines
    from plexora.plugins.scimap.server.adapter import scimappro

    layer, modality = layer
    cells = _Cells(path)
    codes, names = cells.codes(column)
    plain = [_SURE.sub("", n) for n in names]    # "Macrophage (likely)" is a macrophage: how sure is not another type
    kinds = list(dict.fromkeys(plain))
    codes = np.where(codes >= 0, np.array([kinds.index(p) for p in plain] or [0])[np.maximum(codes, 0)], -1)
    at, images = cells.codes(image) or (np.zeros(cells.n, dtype=np.int64), ["this image"])
    rows = _some(np.where((codes >= 0) & (at >= 0) & cells.near(layer), codes * len(images) + at, -1), PER_LABEL)
    known = set(cells.names)
    cols = [m for m in markers if m in known] or cells.names
    values = cells.take(layer, rows, cols)
    cells.f.close()
    held = np.zeros((len(kinds), len(images)))
    np.add.at(held, (codes[(codes >= 0) & (at >= 0)], at[(codes >= 0) & (at >= 0)]), 1)
    small = anndata.AnnData(values, var=pd.DataFrame(index=cols), obs=pd.DataFrame(
        {"kind": pd.Categorical.from_codes(codes[rows], kinds), "image": pd.Categorical.from_codes(at[rows], images)},
        index=[str(r) for r in rows]))
    scimappro().tl.checkLabels(small, groupBy="kind", imageId="image", layer=None, modality=modality, cellsPerGroup=PER_LABEL,
                               label="found", verbose=False, progress=False)
    found = small.uns["found"]
    found = found[found["odd"] != ""]
    kin = _kin(tuple(cols), tuple(kinds), species) if modality == "protein" else {}
    out, both = [], {(r.group, r.image, r.looksLike): r for r in found.itertuples(index=False)}
    told = set()
    for (kind, where, other), r in both.items():
        if _UNNAMED.match(kind) or _UNNAMED.match(other):
            continue
        # Some T cells look like CD8 T cells by nature; not where the image has no CD8 T cell of its own.
        if _related(kin, kind, other) and (r.odd == "every image" or held[kinds.index(other), images.index(where)]):
            continue
        these, those = headlines.cells_of(kind), headlines.cells_of(other)
        if r.odd == "every image":
            if (kind, other) in told:
                continue
            told.add((kind, other))
            seen = f"In every image, about {_pct(r.usual)} of the {these} look like {those} ({r.markers})."
            short, weight, about = f"{these}: {_pct(r.usual)} look like {those}, in every image.", r.usual, [kind]
        else:
            total = int(held[kinds.index(kind), images.index(where)])
            swapped = both.get((other, where, kind))
            short, about = f"{where}: {_pct(r.share)} of {these} look like {those}.", [kind, other]
            if swapped is not None and swapped.odd == "this image" and min(r.share, swapped.share) > 0.5:
                if (other, where, kind) in told:
                    continue
                told.add((kind, where, other))
                short = f"{where}: {these} and {those} look swapped."
                seen = (f"{where}: {these} and {those} look swapped. {_pct(r.share)} of its {total:,} {these} look like {those}, and "
                        f"{_pct(swapped.share)} of its {those} like {these}; {_pct(r.usual)} in the usual image.")
            else:
                seen = f"{where}: {_pct(r.share)} of its {total:,} {these} look like {those} ({r.markers}), against {_pct(r.usual)} in the usual image."
            weight = r.share
        out.append({"id": _mark("label", column, kind, where if r.odd != "every image" else "", other, round(weight, 1)), "marker": "",
                    "about": about, "where": where if r.odd != "every image" else "", "weight": weight, "seen": f"{column}: {seen}", "short": short,
                    "look": f'scimap_show_cells with group "{kind}"' + (f', image "{where}"' if r.odd != "every image" else "")})
    # A cell type every other image has and this one lacks.
    share = held / np.maximum(held.sum(axis=0, keepdims=True), 1)
    if len(images) > 3:
        for k, kind in enumerate(kinds):
            usual = float(np.median(share[k]))
            if usual < 0.02 or _UNNAMED.match(kind):
                continue
            for i in np.flatnonzero((held[k] == 0) & (held.sum(axis=0) >= 200)):
                out.append({"id": _mark("absent", column, kind, images[i]), "marker": "", "about": [kind], "where": images[i],
                            "weight": 0.5 + usual, "short": (
                    f"{images[i]}: no {kind}, usually {_pct(usual)} of cells."), "seen": (
                    f"{column}: {images[i]} has no {kind} at all, {_pct(usual)} of the cells in the usual image."),
                    "look": f"render_region of {images[i]}"})
    return tuple(out)


@functools.lru_cache(maxsize=64)
def _kin(markers, kinds, species) -> dict:
    """`{label: (the marker graph's type, what that is a kind of)}` for the labels that name one."""
    from plexora.plugins.scimap.server import panelcheck
    from plexora.plugins.scimap.server.adapter import scimappro

    try:
        types = scimappro().hl.markerGraph.definitions(list(markers), **({"species": species} if species else {}))["types"]
        found = {k: panelcheck._named(k, types) or panelcheck._read(k, types)[0] for k in kinds}  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- without the graph every pair of labels is two types
        return {}
    return {k: (t["id"], tuple(t.get("path") or ())) for k, t in found.items() if t}


def _related(kin, one, other) -> bool:
    """Whether one label holds the other: some T cells are CD8 T cells by nature."""
    a, b = kin.get(one), kin.get(other)
    if a and b:
        return a[0] in b[1] or b[0] in a[1]
    return one.casefold() in other.casefold() or other.casefold() in one.casefold()
