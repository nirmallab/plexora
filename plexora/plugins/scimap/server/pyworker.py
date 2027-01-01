"""Runs the script of one Python step, in a process of its own (`pystep.py` starts it and may end it).

    python -I pyworker.py <folder>

The folder holds `job.json` (the script, where the data and Python's packages are) and `given.pkl`, written by
Plexora. What comes back is `made.h5` (what the script added to the data, as the file keeps it), `plot.png`,
`plot.svg` and `plot.pdf` when it drew, and `made.json`: the names of what it made, its tables, what it printed, or
what went wrong and on which line. Nothing here comes back as a pickle, and nothing here writes the notebook's file.

**What it may do.** Anything Python and the installed libraries do with the data it is given. Once those are loaded
the process gives up the rest for good (`shut`): the internet, other programs, and every file but Python's own, the
notebook's data (to read) and the notebook's Files folder (to read). On macOS the system itself holds it to that; on
every system an audit hook does.
"""

import builtins
import ctypes
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import plotworker as plots  # noqa: E402 -- beside this file: the tables, the figure and the fence are the plot's

sys.path.pop(0)

#: Characters of what was printed, tables handed back, and different texts a column may hold: it names groups of cells.
PRINTED, TABLES, GROUPS = 6000, 8, 500
#: The parts of the data a script adds to, and the records kept there in passing that are nobody's result.
SLOTS = ("obs", "layers", "obsm", "obsp", "varm", "uns")
PASSING = ("scimappro", "spatialbridge", "plexora_analysis")
#: The share of the free memory the whole data may take; a larger file is read by the parts the script names.
SHARE = 0.5
SAID = ("The code of a Python step reads this notebook's data and its `files` folder, and writes no files: leave results "
        "on adata, in numbers, or as a figure.",
        "The code of a Python step has no internet and starts no programs.")


class Wrong(ValueError):
    """What the script left cannot be kept, said as it is shown."""


def shut(folder, reads, writes):
    """Give up everything the script has no need of, for the rest of this process."""
    if sys.platform == "darwin":
        _shut_by_macos(folder, reads, writes)
    plots.fence(folder, reads=reads, writes=writes, libraries=True, said=SAID)


def _shut_by_macos(folder, reads, writes):
    """The system's own lock, from inside: it holds compiled code too, which an audit hook never sees."""
    def q(path):
        return '"' + os.path.realpath(path).replace("\\", "\\\\").replace('"', '\\"') + '"'

    there = {sys.prefix, sys.base_prefix, folder, *reads, *writes, *(p for p in sys.path if p and os.path.isdir(p))}
    for module in list(sys.modules.values()):
        at = getattr(module, "__file__", None)
        if at:
            there.add(os.path.dirname(at))
    home = os.path.expanduser("~")
    rules = ("(version 1)(allow default)(deny network*)(deny process-exec*)(deny process-fork)(deny file-write*)"
             f"(allow file-write* {' '.join(f'(subpath {q(p)})' for p in (folder, *writes))} (literal \"/dev/null\"))"
             f"(deny file-read-data (subpath {q(home)}))"
             f"(allow file-read-data {' '.join(sorted(f'(subpath {q(p)})' for p in there))} "
             f"(subpath {q(os.path.join(home, 'Library/Fonts'))}))")
    try:
        system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        system.sandbox_init(rules.encode(), ctypes.c_uint64(0), ctypes.byref(ctypes.c_char_p()))
    except (OSError, AttributeError):
        pass  # the audit hook holds it


# -- the data -----------------------------------------------------------------------------------


def _size(node):
    if hasattr(node, "nbytes"):
        return int(node.nbytes)
    return sum(_size(node[k]) for k in node)


def _free():
    try:
        import psutil

        return int(psutil.virtual_memory().available)
    except Exception:  # noqa: BLE001 -- without it, by the computer's whole memory
        try:
            return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") * 0.6)
        except (AttributeError, ValueError, OSError):
            return 8 * 10 ** 9


def obs_of(path):
    """The cells of another data object of the notebook, with the columns made on it."""
    import h5py
    from anndata.io import read_elem

    with h5py.File(path, "r") as root:
        return read_elem(root["obs"])


def data(path, code, mine):
    """`(adata, left_out)`: the notebook's data without what this step made before. A file too large for the memory
    is read by the parts the script names; `left_out` names those it did not."""
    import anndata as ad
    import h5py
    from anndata.io import read_elem

    left = []
    with h5py.File(path, "r") as root:
        free = _free()
        whole = _size(root) <= free * SHARE
        if whole:
            adata = ad.read_h5ad(path) if not path.endswith(".zarr") else ad.read_zarr(path)
        else:
            held = {k: read_elem(root[k]) for k in ("obs", "var", "obsm", "varm", "uns") if k in root}
            wants = {"X": ".X" in code or "sm." in code or "to_df" in code or "obs_vector" in code or ".raw" in code}
            for name in root.get("layers", {}):
                wants[f"layers/{name}"] = f'"{name}"' in code or f"'{name}'" in code
            values, layers = None, {}
            for at, wanted in wants.items():
                if at not in root:
                    continue
                if not wanted:
                    left.append(at.replace("layers/", "layer "))
                    continue
                if _size(root[at]) > free * SHARE:
                    raise Wrong(f"{at.replace('layers/', 'layer ')} is too large for this computer's free memory. Read it in "
                                "parts: for start, stop, values in blocks(layer=...)")
                if at == "X":
                    values = read_elem(root[at])
                else:
                    layers[at[7:]] = read_elem(root[at])
            adata = ad.AnnData(X=values, layers=layers, **held)
            if "obsp" in root:
                for name in root["obsp"]:
                    if f'"{name}"' in code or f"'{name}'" in code or "sm." in code:
                        adata.obsp[name] = read_elem(root["obsp"][name])
    for spec in mine:
        slot, _, name = spec.partition(":")
        held = getattr(adata, slot, None)
        if slot in SLOTS and held is not None and name in held:
            del held[name]
    return adata, left


def blocks_of(path):
    def blocks(layer=None, rows=50_000):
        """The values of X or a layer, a run of cells at a time: `for start, stop, values in blocks(layer="log")`."""
        import h5py
        from anndata.io import sparse_dataset

        with h5py.File(path, "r") as root:
            node = root["X" if layer in (None, "X") else f"layers/{layer}"]
            held = sparse_dataset(node) if isinstance(node, h5py.Group) else node
            for start in range(0, held.shape[0], rows):
                stop = min(start + rows, held.shape[0])
                yield start, stop, held[start:stop]
    return blocks


def gated(path, gates, image, index):
    def positive(marker):
        """Whether each cell is above the marker's gate, each image's own: True or False, None where it has no gate."""
        import h5py
        import numpy as np
        import pandas as pd
        from anndata.io import read_elem, sparse_dataset

        rule = gates.get(str(marker))
        if rule is None:
            raise Wrong(f"{marker} has no gates in this notebook's data." + (f" These have: {', '.join(list(gates)[:20])}." if gates else "")
                        + " Those set in the image viewer are read in by the Gate step: scimap_gate with this marker, first.")
        cut = image.astype(str).map(rule["threshold"]).to_numpy(dtype=float)
        level = np.empty(len(cut), dtype=np.float32)
        layer = rule["layer"]
        with h5py.File(path, "r") as root:
            own = layer == "raw" and "layers/raw" not in root    # kept as `.raw`, with a list of markers of its own
            node = root["raw/X" if own else "X" if layer is None else f"layers/{layer}"]
            at = list(read_elem(root["raw/var" if own else "var"]).index).index(str(marker))
            held = sparse_dataset(node) if isinstance(node, h5py.Group) else node
            for start in range(0, len(cut), 50_000):
                part = held[start:start + 50_000]
                part = part[:, at]
                level[start:start + 50_000] = np.ravel(part.toarray() if hasattr(part, "toarray") else part)
        above = pd.Series(level > cut.astype(np.float32), index=index, name=str(marker))
        return above if not np.isnan(cut).any() else above.astype(object).where(~np.isnan(cut), None)
    return positive


def _crc(value, np):
    import zlib

    if hasattr(value, "tocsr") or hasattr(value, "indptr"):
        value = value if hasattr(value, "indptr") else value.tocsr()
        return (value.shape, *(_crc(getattr(value, k), np) for k in ("data", "indices", "indptr")))
    if hasattr(value, "to_numpy") and not isinstance(value, np.ndarray):
        import pandas as pd

        try:
            return tuple(int(pd.util.hash_pandas_object(value[c] if hasattr(value, "columns") else value, index=False).sum())
                         for c in (value.columns if hasattr(value, "columns") else [0]))
        except (TypeError, ValueError):
            return id(value)
    if isinstance(value, np.ndarray) and value.dtype != object:
        return value.shape, zlib.crc32(np.ascontiguousarray(value).view(np.uint8).data) if value.size else 0
    return None


def look(adata, np):
    """What the data holds before the script runs, each by its content: what is new after it, and what changed."""
    out = {"obs": {c: _crc(adata.obs[c], np) for c in adata.obs.columns}, "uns": {k: None for k in adata.uns},
           "X": _crc(adata.X, np) if adata.X is not None else None, "var": list(adata.var.columns)}
    for slot in ("layers", "obsm", "obsp", "varm"):
        out[slot] = {k: _crc(v, np) for k, v in getattr(adata, slot).items()}
    return out


# -- what it left -------------------------------------------------------------------------------


def column(name, made, n, pd, np):
    """A new column of the cells as it is kept: `(values, holds, groups)`. True and False become the groups Yes and
    No; text names groups; numbers are a measure."""
    import re

    blank = made.isna()
    if blank.all():
        raise Wrong(f"{name} is blank for every cell. Values are matched to cells by the row names of adata.obs (cells "
                    "has the same ones): a Series with other row names needs .to_numpy()")
    order = None
    if isinstance(made.dtype, pd.CategoricalDtype):
        order, made = [c for c in made.cat.categories], made.astype(object)
    kinds = {type(v) for v in made[~blank].unique()} if made.dtype == object else set()
    if pd.api.types.is_bool_dtype(made.dtype) or (kinds and kinds <= {bool, np.bool_}):
        there = ["Yes", "No"]
        codes = np.where(blank, -1, np.where(made.astype(object).where(~blank, False).astype(bool), 0, 1))
        return pd.Categorical.from_codes(codes.astype(np.int8), there), "yes_no", there
    if order is None and (pd.api.types.is_numeric_dtype(made.dtype)
                          or (kinds and all(issubclass(k, (int, float, np.number)) for k in kinds))):
        if pd.api.types.is_integer_dtype(made.dtype) and not blank.any():
            return made.to_numpy(np.int64), "number", None
        values = pd.to_numeric(made).to_numpy(np.float64, na_value=np.nan).copy()
        values[~np.isfinite(values)] = np.nan
        if np.isnan(values).all():
            raise Wrong(f"{name} holds no number")
        return values, "number", None
    text = made.astype(object).where(blank, made.astype(str)).where(~blank, None)
    text = text.where(~text.isin(["", "nan", "<NA>"]), None)
    there = list(text.dropna().unique())
    if not there:
        raise Wrong(f"{name} is blank for every cell")
    if len(there) > GROUPS:
        raise Wrong(f"{name} holds {len(there):,} different texts. Text names groups of cells, {GROUPS} at most; for a "
                    "measurement leave numbers")
    if order is None:
        def natural(value):
            return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in re.split(r"(\d+)", value) if p]
        there.sort(key=natural)
    else:
        there = [v for v in dict.fromkeys(str(o) for o in order) if v in set(there)]
    return pd.Categorical(text, categories=there), "groups", there


def collect(given, now, before, folder, pd, np):
    """What the script added to the data, written to `made.h5`; and in words, what it changed that is not kept."""
    import h5py
    from anndata.io import write_elem

    notes, made, columns = [], [], {}
    if now is not given:
        if not hasattr(now, "obs_names"):
            now = given  # the name was used for something else
        elif len(now.obs_names) != len(given.obs_names) or not (now.obs_names == given.obs_names).all():
            notes.append(f"adata held {len(now.obs_names):,} cells at the end; the notebook keeps all {len(given.obs_names):,}. "
                         "To go on with some of them, leave a column that marks them and make a Subset by it.")
            now = given
    if len(now.var_names) != len(before["genes"]) or list(now.var_names) != before["genes"]:
        notes.append("The markers of adata changed: values of other markers are kept only in obsm.")
        given_shape = False
    else:
        given_shape = True
    n = len(now.obs_names)
    changed = [c for c, was in before["obs"].items() if c not in now.obs.columns or _crc(now.obs[c], np) != was]
    if given_shape and now.X is not None and _crc(now.X, np) != before["X"]:
        changed.append("X")
    if [c for c in now.var.columns if c not in before["var"]]:
        notes.append("Columns added to adata.var are not kept: leave them as a table in numbers.")

    def named(name):
        name = str(name)
        if "/" in name or name.startswith(("_", "plexora_")) or not name.strip() or len(name) > 120:
            raise Wrong(f"{name!r} cannot be a name here: use letters, numbers and _")
        return name

    with h5py.File(os.path.join(folder, "made.h5"), "w") as root:
        for slot in SLOTS:
            root.require_group(slot)
        for name in now.obs.columns:
            if name in before["obs"]:
                continue
            values, holds, groups = column(named(name), pd.Series(now.obs[name]).reset_index(drop=True), n, pd, np)
            write_elem(root["obs"], str(name), values)
            columns[str(name)] = {"holds": holds, **({"groups": groups} if groups else {})}
            made.append(f"obs:{name}")
        for slot in ("layers", "obsm", "obsp", "varm"):
            if slot in ("layers", "varm") and not given_shape:
                continue
            for name, value in getattr(now, slot).items():
                if name in before[slot]:
                    if _crc(value, np) != before[slot][name]:
                        changed.append(str(name))
                    continue
                write_elem(root[slot], named(name), value)
                made.append(f"{slot}:{name}")
        for name, value in now.uns.items():
            if name in before["uns"] or str(name) in PASSING:
                continue
            try:
                write_elem(root["uns"], named(name), value)
                made.append(f"uns:{name}")
            except Wrong:
                raise
            except Exception:  # noqa: BLE001 -- something no file holds (a model, a function)
                if str(name) in root["uns"]:
                    del root["uns"][str(name)]
                notes.append(f"adata.uns[{str(name)!r}] is not kept: a file cannot hold a {type(value).__name__}.")
    if changed:
        notes.append(f"Changed inside the step only, and not kept: {', '.join(dict.fromkeys(changed))}. What is in the data is "
                     "never written over: give a new name to what should stay.")
    return made, columns, notes


def tables_of(numbers, pd, folder=None):
    """What the script left as `numbers`: one table, or several in a dictionary of tables. The page shows the first
    rows; a longer one is kept whole in `folder`, to be saved as a file."""
    if isinstance(numbers, dict) and numbers and all(isinstance(v, (pd.DataFrame, pd.Series)) for v in numbers.values()):
        given = [(str(k), v) for k, v in list(numbers.items())[:TABLES]]
    else:
        given = [("Numbers", numbers)]
    out = []
    for name, value in given:
        table = plots.rows_of(value, pd)
        if not table:
            continue
        if folder and table["total"] > len(table["rows"]) and isinstance(value, (pd.DataFrame, pd.Series)):
            value.to_csv(os.path.join(folder, f"table_{len(out)}.csv"), encoding="utf-8-sig",
                         index=not isinstance(value.index, pd.RangeIndex))
        out.append({"name": name, **table})
    return out


def words(problem, names):
    if isinstance(problem, Wrong):
        return str(problem)
    if isinstance(problem, ModuleNotFoundError) and problem.name:
        return (f"{problem.name.split('.')[0]} is not installed here. Name the package that has it in packages, and it is "
                "installed for this step")
    if isinstance(problem, MemoryError):
        return "this computer has too little free memory for it. Work in parts: for start, stop, values in blocks()"
    if isinstance(problem, KeyError):
        return plots.missing(problem)    # what cells holds is told beside it (`holds`), not in the same sentence
    return plots.words(problem, names)


def main(folder):
    with open(os.path.join(folder, "job.json"), encoding="utf-8") as f:
        job = json.load(f)
    sys.path[:] = list(dict.fromkeys([*job["packages"], *sys.path, *job["paths"]]))
    out, names, code = {}, [], job["code"]
    printed = io.StringIO()
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.font_manager  # noqa: F401 -- reads the list of fonts before the lock
        import matplotlib.pyplot as plt
        import numpy as np
        import pandas as pd

        for name in ("anndata", "scipy.stats", "scipy.spatial", "scipy.sparse", "scipy.ndimage",
                     "matplotlib.backends.backend_svg", "matplotlib.backends.backend_pdf", "PIL.PngImagePlugin",
                     *(("scimappro",) if "sm." in code or "scimappro" in code else ())):
            try:
                __import__(name)
            except ImportError:
                pass
        sm = sys.modules.get("scimappro")
        if sm is not None:
            try:
                kept, sys.stdout = sys.stdout, io.StringIO()
                sm.license.status()  # read while its file can be
                for key in [k for k in os.environ if "LICEN" in k]:
                    del os.environ[key]
            except Exception:  # noqa: BLE001
                pass
            finally:
                sys.stdout = kept
        given = pd.read_pickle(os.path.join(folder, "given.pkl"))
        adata, left = data(job["path"], code, job["mine"])
        cells = adata.obs.copy(deep=False)
        for name, values in given["cells"].items():
            cells[name] = values
        names = [str(c) for c in cells.columns]
        plots.style(plt)
        before = {**look(adata, np), "genes": list(adata.var_names)}
        if left:
            out["left"] = left

        def say(*values, sep=" ", end="\n", file=None, flush=False):
            if printed.tell() < PRINTED:
                printed.write(str(sep).join(str(v) for v in values) + str(end))

        space = {"__builtins__": {**vars(builtins), "print": say}, "__name__": "step", "adata": adata, "cells": cells,
                 "tables": given["tables"], "colors": job["colors"], "markers": job["markers"], "unit": job["unit"],
                 "files": __import__("pathlib").Path(job["files"]), "blocks": blocks_of(job["path"]), "np": np, "pd": pd,
                 "positive": gated(job["path"], given.get("gates") or {}, cells.get("image"), cells.index),
                 "plt": plt, "sm": sm}
        if job.get("subsets"):
            space["subsets"] = {}
            for name, path in job["subsets"]:    # the same cells set apart twice: every column made on either
                here, had = obs_of(path), space["subsets"].get(name)
                space["subsets"][name] = here if had is None else had.join(here[[c for c in here if c not in had]], how="outer")
        made = compile(code, "<plot>", "exec")
        reads = [job["path"], job["files"], *job["packages"]]
        shut(folder, reads, [job["cache"]])
        exec(made, space)  # noqa: S102 -- behind the lock
        out["made"], out["columns"], out["notes"] = collect(adata, space.get("adata"), before, folder, pd, np)
        out["tables"] = tables_of(space.get("numbers"), pd, folder)
        figure = plots.drawn(space, plt)
        if figure is not None:
            plots.keep(figure, folder)
            out["drew"] = True
        if not (out["made"] or out["tables"] or figure is not None or printed.getvalue().strip()):
            raise Wrong(" ".join(["nothing was left: put a new column on adata.obs, a table in numbers, draw a figure, or print",
                                  *out["notes"]]))
    except BaseException as problem:  # noqa: BLE001 -- said on the step, with its line
        out = {"error": words(problem, names), "line": plots.line_of(problem),
               **({"holds": plots.public(names)} if isinstance(problem, KeyError) else {})}
    out["printed"] = printed.getvalue()[:PRINTED]
    with open(os.path.join(folder, "made.json"), "w", encoding="utf-8") as f:
        json.dump(out, f)


if __name__ == "__main__":
    main(sys.argv[1])
