"""A plot drawn by code, as a notebook step: for the figure no step's own plots can show.

A step's plots answer most questions, and `scimap_change_step` can order, recolor and pass them any argument
SCIMAP Pro takes. What is left is a figure SCIMAP Pro does not have: two results on one page, a layout a paper
asks for, a picture of one odd thing. This step is that figure. Its code is on the page, can be read, changed and
run again, keeps its versions, goes out of date with the columns it reads and is written into the exported script.

What the code is given:

    cells    one row per cell: `image`, `x`, `y` (in `unit`), and every column and marker it names; `umap_1` and
             `umap_2` (any map of the cells the same way: `pca_1`) when the code names them
    tables   `tables["<step id>"]`, the table of another step
    colors   `colors["<column>"]`, the notebook's color of each value
    markers, unit, plt, np, pd

What it names is what is read: a column, a marker or a step's id written as text in the code is found there
(`reads`) and loaded, nothing else is, so a file of millions of cells is never opened for three columns of it.

What it leaves: a matplotlib figure, and `numbers`, a table shown under it, which is also what an assistant reads.

**The code runs once, when the step is run**, and its picture, files and numbers are kept with the version
(`plotworker.py`). Opening a notebook, downloading the figure or putting an earlier version back runs no code.

**The code is fenced twice.** `check` reads it first: named libraries only, no files, no names that reach into
Python itself. Then it runs in a process of its own, which is ended when it takes too long, and which refuses the
network, other programs and every file but Python's own (`plotworker.fence`).

**It describes.** The step carries no test: a p-value its code works out was not checked by anything here, and the
step says so.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from plexora._subprocess import popen_kwargs
from plexora.plugins.scimap.server import registry

TOOL = "custom_plot"
SECONDS = 180
#: Markers `markers` stands for at most: every gene of a transcriptome is not a plot.
MOST_MARKERS = 200
FILES = {"png": "plot.png", "svg": "plot.svg", "pdf": "plot.pdf"}

MODULES = ("collections", "colorsys", "datetime", "functools", "itertools", "math", "matplotlib", "networkx", "numpy",
           "operator", "pandas", "re", "scipy", "seaborn", "sklearn", "statistics", "statsmodels", "string", "textwrap")
BUILTINS = (
    "abs", "all", "any", "bool", "bytes", "callable", "chr", "complex", "dict", "divmod", "enumerate", "filter",
    "float", "format", "frozenset", "hasattr", "hash", "int", "isinstance", "iter", "len", "list", "map", "max",
    "min", "next", "ord", "pow", "range", "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum",
    "tuple", "zip", "Ellipsis", "ArithmeticError", "AttributeError", "Exception", "IndexError", "KeyError",
    "LookupError", "RuntimeError", "StopIteration", "TypeError", "ValueError", "ZeroDivisionError")
_REFUSED = frozenset({"open", "exec", "eval", "compile", "getattr", "setattr", "delattr", "globals", "locals", "vars",
                      "input", "breakpoint", "exit", "quit", "help", "type", "object", "super", "memoryview"})
#: Doors out of a library into the computer, and calls that read or write files.
_DOORS = frozenset({"os", "sys", "subprocess", "shutil", "socket", "ctypes", "ctypeslib", "importlib", "builtins", "io",
                    "pathlib", "tempfile", "urllib", "pickle", "f2py", "savefig", "imread", "imsave", "tofile", "fromfile",
                    "memmap", "genfromtxt", "loadtxt", "savetxt", "savez", "savez_compressed", "f_globals", "f_locals",
                    "f_back", "gi_frame", "tb_frame"})
_FILE_CALL = re.compile(r"^(read_(?!only)\w+|to_(csv|excel|parquet|hdf|feather|json|pickle|sql|stata|orc|clipboard|"
                        r"html|latex|markdown|xml|gbq))$")


# -- before anything runs ----------------------------------------------------------------------


def check(code) -> ast.AST:
    """The code as a tree, or a ValueError naming the line and what a plot's code cannot do."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Write the code first.")
    try:
        tree = ast.parse(code, filename="<plot>")
    except SyntaxError as problem:
        raise ValueError(f"Line {problem.lineno}: {problem.msg}.") from None

    def refuse(node, why):
        raise ValueError(f"Line {getattr(node, 'lineno', '?')}: {why}")

    whole = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "adata"]
    if whole and not any(isinstance(n.ctx, ast.Store) for n in whole):
        refuse(whole[0], "a plot's code is given `cells`, a row per cell with image, x, y, and each column and marker it names "
                         "(cells['CD3']), not adata.")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            named = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for name in named:
                if getattr(node, "level", 0) or name.split(".")[0] not in MODULES:
                    refuse(node, f"a plot's code imports {', '.join(MODULES)}; not {name or 'a file beside it'}.")
            if any(a.name in _DOORS or "__" in a.name or "__" in (a.asname or "") for a in node.names) \
                    or any(part in _DOORS for name in named for part in name.split(".")):
                refuse(node, "a plot's code only draws: no files, programs or network.")
        elif isinstance(node, ast.Name):
            if "__" in node.id or node.id in _REFUSED:
                refuse(node, f"a plot's code cannot use {node.id}.")
        elif isinstance(node, ast.Attribute):
            if "__" in node.attr or node.attr in _DOORS:
                refuse(node, f"a plot's code cannot use .{node.attr}"
                       + (": the figure is saved for you." if node.attr == "savefig" else "."))
            if _FILE_CALL.match(node.attr):
                refuse(node, f".{node.attr} reads or writes a file. The data is in cells and tables.")
        elif isinstance(node, ast.ClassDef):
            refuse(node, "a plot's code defines functions, not classes.")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.arg)):
            name = node.arg if isinstance(node, ast.arg) else node.name
            if "__" in name:
                refuse(node, f"a plot's code cannot use {name}.")
    return tree


def reads(tree, document, work, cell_id=None) -> dict:
    """`{columns, markers, steps}`: what the code names, by the texts written in it."""
    texts = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    texts |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}    # cells.phenotype
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    panel = [str(m) for m in work.get("markers") or []]
    columns = [str(c["name"]) for c in work.get("columns") or []]
    markers = [m for m in panel if m in texts]
    if "markers" in names:
        if len(panel) > MOST_MARKERS:
            raise ValueError(f"`markers` would read {len(panel):,} genes. Name the ones the plot needs.")
        markers = panel
    steps = [c["id"] for c in (document or {}).get("cells") or [] if c["id"] in texts and c["id"] != cell_id]
    lost = sorted(t for t in texts if re.fullmatch(r"c_[0-9a-f]{8}", t) and t not in steps)
    if lost:
        raise ValueError(f"This notebook has no other step {lost[0]}.")
    held = [c for c in columns if c in texts and c not in markers]
    signed = _signs(tree, document, work, set(columns) | set(panel))
    return {"columns": held, "markers": markers, "steps": steps, "signed": signed,
            "maps": _maps(document, work, texts - set(held) - set(markers) - set(signed))}


def _signs(tree, document, work, known) -> dict:
    """`{"Ki67+": [["Ki67", "+", {image: gate}, layer]]}`: the columns the code reads that say a marker's sign, by its gate
    in each image. A name only written on the plot, as an axis label, is no column. (2026-12-30: twelve gates typed in.)"""
    from plexora.plugins.scimap.server import cellsets, outlinestep, phenostep, tools

    read = {n.value for sub in ast.walk(tree) if isinstance(sub, ast.Subscript) for n in ast.walk(sub.slice)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)} - known
    read = {t for t in read if len(t) < 80 and t.rstrip()[-1:] in ("+", "-", "\u2212")}
    if not read or not work.get("path"):
        return {}
    names, out = phenostep.Names(work), {}
    for text in sorted(read):
        signs = cellsets.signed(text, names)
        if not signs:
            continue
        markers = [m for m, _s in signs]
        if tools._rna(work):  # noqa: SLF001 -- counted: positive is a count of one or more
            zero = {str(i): 0.0 for i in work.get("images") or ()}
            try:
                layer = tools.counts_layer(work)
            except ValueError:    # logged only: a count of none is 0 there too
                layer = None
            out[text] = [[m, s, zero, layer] for m, s in signs]
            continue
        outlinestep.gates_first(work, document, markers)
        held = {m: outlinestep.gated(work, document, m) for m in markers}
        lost = [m for m in markers if not held[m]["threshold"]]
        if lost:
            raise ValueError(f"{lost[0]} has no gate in this data yet: gate it first (scimap_gate), then draw {text}.")
        out[text] = [[m, s, held[m]["threshold"], held[m]["layer"]] for m, s in signs]
    return out


def _maps(document, work, texts) -> dict:
    """`{"umap_1": ["umap_n15_md0p1", 0]}`: the axes of the cells' maps the code names. `umap` is the one of that name,
    else the last one a step here made, else the last in the data."""
    asked = {t: m for t in texts if (m := re.fullmatch(r"(?i)(?:X_)?([a-z][\w-]*?)[_ ]?([1-9]\d?)", t))}
    if not asked or not work.get("path"):
        return {}
    from plexora.plugins.scimap.server import embedding

    every = {re.sub(r"^x_", "", e["key"].lower()): e for e in embedding.catalogue(work)["embeddings"]}
    made = [re.sub(r"^x_", "", str(((c.get("run") or {}).get("effective") or {}).get("label") or "").lower())
            for c in (document or {}).get("cells") or [] if c.get("tool") in ("umap", "pca")]

    def named(word):
        alike = [k for k in every if re.match(rf"{re.escape(word)}(_|$)", k)]
        return every.get(word) or next((every[k] for k in reversed(made) if k in alike), None) or (every[alike[-1]] if alike else None)

    out = {}
    for text, m in sorted(asked.items()):
        entry = named(m[1].lower())
        if entry and int(m[2]) <= entry["dims"]:
            out[text] = [entry["key"], int(m[2]) - 1]
        elif m[1].lower() in ("umap", "pca", "tsne"):
            raise ValueError(f"The data has no {m[1].upper()} axis {m[2]}. Run that step first.")
    return out


def plan(params, work, document, cell_id) -> dict:
    """The step's settings as its run keeps them: the code and what it reads. It makes no SCIMAP Pro call."""
    from plexora import _work
    from plexora.plugins.scimap.server import tools

    p = params or {}
    if _work.mode() == "cooperative":
        raise ValueError("A custom plot runs in Plexora on your computer.")
    code = str(p.get("code") or "")
    found = reads(check(code), document, work, cell_id)
    read = tools.expression_layer(work, p.get("layer")) if found["markers"] else {}
    return {"key": None, "kwargs": {}, "label": None, "title": title(p), "code": code,
            "columns": found["columns"], "markers": found["markers"], "steps": found["steps"],
            **({"maps": found["maps"]} if found["maps"] else {}), **({"signed": found["signed"]} if found["signed"] else {}),
            "matrix": {"layer": read.get("layer"), "log": bool(read.get("log"))} if found["markers"] else None,
            "inputs": {f"column:{c}": c for c in found["columns"]} or
                      {"column:image": work.get("image_column") or "imageid"},
            "reads_sections": sections_of(found["steps"], document)
            + (["X", "uns:gates"] if found["signed"] else [])
            + sorted({f"obsm:{key}" for key, _axis in found["maps"].values()})}


def sections_of(steps, document) -> list:
    """What the tables of `steps` are in the file: a step reading them goes out of date with them."""
    from plexora.plugins.scimap.server import lineage

    out = []
    for step in steps:
        made = next(c for c in document["cells"] if c["id"] == step)
        label = ((lineage.shown_run(made) or {}).get("effective") or {}).get("label")
        if label:
            out += [f"uns:{label}", f"obs:{label}"]
    return out


def title(params) -> str:
    return re.sub(r"\s+", " ", str((params or {}).get("title") or "")).strip()[:90] or "Custom plot"


# -- running it ----------------------------------------------------------------------------------


def _cells(eff, document, work):
    """`(cells, colors, unit)`: one row per cell, with what the code names."""
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import embedding, notebooks, results, units

    path = work["path"]
    held, colors = {}, {}
    known = {c["name"]: c for c in work.get("columns") or []}

    def column(name):
        values = results.obs_column(path, name)
        if values.dtype.kind in "fiu":
            return values
        text = pd.Series(values).astype(str).where(pd.notna(values), None)
        order = [str(v) for v in (known.get(name) or {}).get("categories") or ()]
        there = [v for v in text.dropna().unique() if v != "nan"]
        order = order if set(there) <= set(order) else sorted(there, key=_natural)
        return pd.Categorical(text, categories=order)

    image = work.get("image_column") or "imageid"
    if image in known:
        held["image"] = column(image)
    space = units.scale(document, work)
    per = 1.0 if space["convert"] else space["microns_per_unit"]
    for axis, name in (("x", work.get("x_column") or "X_centroid"), ("y", work.get("y_column") or "Y_centroid")):
        if name in known:
            values = np.asarray(results.obs_column(path, name), dtype=np.float64)
            if space["convert"] and image in known:
                values = values * pd.Series(np.asarray(held["image"], dtype=object)).map(space["convert"]).to_numpy(float)
            held[axis] = values * (per or 1.0)
    for name in eff["columns"]:
        held[name] = column(name)
        if (known.get(name) or {}).get("kind") == "category" or not hasattr(held[name], "dtype") \
                or isinstance(held[name], pd.Categorical):
            colors[name] = notebooks._column_colors(work, name) or {}  # noqa: SLF001
    if image in known:
        colors.setdefault("image", notebooks._column_colors(work, image) or {})  # noqa: SLF001
    matrix = eff.get("matrix") or {}
    for name in eff["markers"]:
        values = np.asarray(embedding.marker_values(work, name, matrix.get("layer")), dtype=np.float32)
        held[name] = np.log1p(np.clip(values, 0, None)) if matrix.get("log") else values
    for name, signs in (eff.get("signed") or {}).items():
        said = None
        for marker, sign, gates, layer in signs:
            cut = pd.Series(np.asarray(held["image"], dtype=object)).astype(str).map(gates).to_numpy(float) if "image" in held \
                else np.full(len(next(iter(held.values()))), next(iter(gates.values())))
            level = np.asarray(embedding.marker_values(work, marker, layer), dtype=np.float32)
            above = pd.Series(level > cut.astype(np.float32) if sign == "+" else level <= cut.astype(np.float32)).astype(object).where(~np.isnan(cut), None)
            said = above if said is None else above.where(said.notna(), None).where(above.isna() | said.isna(), above.eq(True) & said.eq(True))
        held[name] = said.to_numpy() if said.isna().any() else said.astype(bool).to_numpy()
    read = {}
    for name, (key, axis) in (eff.get("maps") or {}).items():
        if axis not in read.setdefault(key, {}):
            read[key][axis] = embedding.coords(path, key, (axis, axis - 1 if axis else 1))[0].reshape(-1, 2)[:, 0]
        held[name] = read[key][axis]
    n = len(next(iter(held.values()))) if held else 0
    return pd.DataFrame(held, index=pd.RangeIndex(n)), colors, "µm" if per else "px"


def _natural(text):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", str(text))]


def _tables(notebook_id, eff, document) -> dict:
    import pandas as pd

    from plexora.plugins.scimap.server import agentsteps, notebooks

    out = {}
    for step in eff["steps"]:
        body = notebooks._summary(notebook_id, step)  # noqa: SLF001
        held = body.get("table") or {}
        table = {"columns": [c["label"] for c in held["columns"]], "rows": held["rows"]} if held.get("rows") \
            else agentsteps.main_table(body, 200) or {}
        if not table.get("rows"):
            name = agentsteps.step_name(next(c for c in document["cells"] if c["id"] == step))
            raise ValueError(f"{name} has no table to plot.")
        out[step] = pd.DataFrame(table["rows"], columns=table["columns"])
    return out


def _environment(folder) -> dict:
    """What the code's process is told of this computer: where Python's things are, and no secret."""
    kept = ("PATH", "HOME", "USERPROFILE", "LANG", "LC_ALL", "SYSTEMROOT", "WINDIR", "LD_LIBRARY_PATH", "CONDA_PREFIX",
            "MPLCONFIGDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "LOCALAPPDATA", "APPDATA")
    return {**{k: os.environ[k] for k in kept if k in os.environ}, "TMPDIR": folder, "TEMP": folder, "TMP": folder,
            "MPLBACKEND": "Agg", "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2", "PYTHONUTF8": "1"}


def draw(code, cells, tables, colors, markers, unit, into, job=None, seconds=SECONDS) -> dict:
    """Run the code in its own process and keep what it drew in `into`. A ValueError says what went wrong."""
    from plexora.plugins.scimap.server import runner

    into = Path(into)
    with tempfile.TemporaryDirectory(prefix="plexora-plot-") as folder:
        cells.to_pickle(os.path.join(folder, "cells.pkl"))
        import pandas as pd

        pd.to_pickle(tables, os.path.join(folder, "tables.pkl"))
        with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"code": code, "colors": colors, "markers": list(markers), "unit": unit,
                       "modules": MODULES, "builtins": BUILTINS,
                       "paths": [os.path.abspath(p) for p in sys.path if p and os.path.exists(p)]}, f)
        with open(os.path.join(folder, "said.txt"), "wb") as said:
            process = subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).with_name("plotworker.py")), folder],
                cwd=folder, env=_environment(folder), stdin=subprocess.DEVNULL, stdout=said, stderr=said,
                **popen_kwargs())
        until = time.monotonic() + seconds
        try:
            while process.poll() is None:
                if job is not None and job.cancel_requested:
                    raise runner.Cancelled()
                if time.monotonic() > until:
                    raise ValueError(f"The code ran for {seconds} seconds and was stopped. Summarize the cells "
                                     "before drawing them, or draw a sample.")
                time.sleep(0.05)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        try:
            made = json.loads(Path(folder, "made.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tail = Path(folder, "said.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()
            raise ValueError("The plot's code ended without drawing"
                             + (f": {tail[-1][:300]}" if tail else ", most likely out of memory.")) from None
        if made.get("error"):
            raise ValueError(made["error"][:1200])
        into.mkdir(parents=True, exist_ok=True)
        for name in FILES.values():
            shutil.copyfile(os.path.join(folder, name), into / name)
        (into / "made.json").write_text(json.dumps(made), encoding="utf-8")
    return made


def run(notebook_id, eff, document, work, folder, job=None) -> dict:
    """The step's run: read what the code names, draw, and keep it with the version."""
    from plexora.plugins.scimap.server import adapter, working

    check(eff["code"])
    try:
        tables = _tables(notebook_id, eff, document)
        if job is not None:
            job.say("Reading the cells")
        with working.reading(work["path"]):
            cells, colors, unit = _cells(eff, document, work)
        if job is not None:
            job.say("Drawing")
        draw(eff["code"], cells, tables, colors, eff["markers"], unit, folder, job)
    except ValueError as problem:
        said, more = str(problem), [str(c["name"]) for c in work.get("columns") or () if str(c["name"]) not in eff["columns"]]
        if re.search(r"cells holds|no attribute|IndexError|KeyError", said) and more:    # `cells` has what the code names, no more
            said += f". The data also has, once the code names them: {', '.join(more[:20])}"
        raise adapter.RunError("invalid_input", said, title="The plot was not drawn") from None
    return {"outputs": [], "experimental_unit": None, "warnings": []}


def kept(folder) -> bool:
    """Whether a version's picture is there."""
    return bool(folder) and all((Path(folder) / name).is_file() for name in ("made.json", *FILES.values()))


# -- its result -----------------------------------------------------------------------------------


GONE = "This version's picture is no longer on disk. Run the step to draw it again."


def _made(eff) -> dict:
    if not kept(eff.get("files")):
        raise KeyError(GONE)
    return json.loads((Path(eff["files"]) / "made.json").read_text(encoding="utf-8"))


def summarize(eff, path, work) -> dict:
    made = _made(eff)
    read = [*(eff.get("columns") or ()), *(eff.get("markers") or ())]
    said = ", ".join(read[:4]) + (f" and {len(read) - 4} more" if len(read) > 4 else "")
    body = {"headline": {"strong": "Drawn by the code in this step", "rest": f", from {said}." if said else ".",
                         "plain": True},
            "notes": [{"kind": "caveat", "text": "Describes. SCIMAP Pro did not check the numbers its code works out."}],
            "contract": {"tested": False, "p_read": False, "describes": True}}
    held = made.get("numbers")
    if held and held.get("rows"):
        body["table"] = {"name": "Numbers", "total": held["total"], "rows": held["rows"],
                         "columns": [{"key": c["label"], "label": c["label"], **({"num": True} if c["num"] else {})}
                                     for c in held["columns"]]}
    if made.get("printed"):
        body["printed"] = made["printed"]
    return body


def picture(eff, view) -> dict:
    """The view as the page shows it: the picture the run made."""
    import base64

    entry = {"view": view.id, "title": eff.get("title") or "Custom plot", "kind": view.kind, "fn": None}
    if view.kind != "image":
        return entry
    if not kept(eff.get("files")):
        return {**entry, "error": GONE}
    data = (Path(eff["files"]) / FILES["png"]).read_bytes()
    return {**entry, "image": "data:image/png;base64," + base64.b64encode(data).decode(), "call": eff["code"]}


def export(eff, fmt) -> tuple[bytes, str]:
    if fmt not in FILES or not kept(eff.get("files")):
        raise ValueError(GONE)
    stem = re.sub(r"[^A-Za-z0-9]+", "_", eff.get("title") or "plot").strip("_").lower() or "plot"
    return (Path(eff["files"]) / FILES[fmt]).read_bytes(), f"{stem[:60]}.{fmt}"


def chips(eff, work) -> list:
    return [*(eff.get("columns") or ()), *(eff.get("markers") or ())][:4]


def script(eff, work, tables) -> list:
    """The step in the exported script: the data its code was given, then the code as it is on the page."""
    image = work.get("image_column") or "imageid"
    x, y = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"
    lines = ["import matplotlib.pyplot as plt", "import numpy as np", "", "plt.close('all')", "fig = numbers = None",
             f"cells = adata.obs[{list(eff.get('columns') or ())!r}].copy()",
             f"cells['image'] = adata.obs[{image!r}]",
             f"cells['x'], cells['y'] = adata.obs[{x!r}], adata.obs[{y!r}]"]
    matrix = eff.get("matrix") or {}
    for marker in eff.get("markers") or ():
        read = f"adata.obs_vector({marker!r}" + (f", layer={matrix['layer']!r})" if matrix.get("layer") not in
                                                 (None, "", "X") else ")")
        lines.append(f"cells[{marker!r}] = " + (f"np.log1p({read})" if matrix.get("log") else read))
    for name, signs in (eff.get("signed") or {}).items():
        held = [f"(adata.obs_vector({m!r}" + (f", layer={layer!r})" if layer not in (None, "", "X") else ")")
                + f" {'>' if s == '+' else '<='} adata.obs[{image!r}].astype(str).map({gates!r}).to_numpy(float))" for m, s, gates, layer in signs]
        lines.append(f"cells[{name!r}] = {' & '.join(held)}  # above the marker's gate in its image")
    lines += [f"markers = {list(eff.get('markers') or ())!r}",
              "colors = COLORS if 'COLORS' in globals() else {}", "unit = 'µm'" if _per(work) else "unit = 'px'", "tables = {}"]
    if _per(work) not in (None, 1.0):
        lines.append(f"cells[['x', 'y']] *= {_per(work)!r}  # pixels to µm")
    for step, table in tables.items():
        lines.append(f"tables[{step!r}] = pd.DataFrame({table['rows']!r}, columns={table['columns']!r})")
    name = re.sub(r"[^A-Za-z0-9]+", "_", eff.get("title") or "plot").strip("_").lower() or "plot"
    return [*lines, "", *str(eff.get("code") or "").splitlines(), "",
            f"(fig or plt.gcf()).savefig(ROOT / '{name[:60]}.png', dpi=300, bbox_inches='tight')"]


def _per(work):
    from plexora.plugins.scimap.server import views

    return 1.0 if views.unit_of(work) == "µm" else views._um_per_px(work)  # noqa: SLF001


EXAMPLE = ('counts = cells.groupby(["image", "phenotype"], observed=True).size().unstack()\n'
           'counts.plot.barh(stacked=True, color=colors["phenotype"])\n'
           'plt.xlabel("Cells")\n'
           'numbers = counts')
#: What whoever writes the code is told (the assistant reads it with the tool's description).
HOW = (
    "Python that draws one matplotlib figure. Given: `cells`, a DataFrame with one row per cell, holding `image`, `x`, `y` "
    "(in `unit`) and every column and marker named as text in the code (markers logged, as the plots show them; `umap_1` and `umap_2` once a UMAP is there; `cells[\"Ki67+\"]`, whether each is above its image's gate); "
    "`tables[\"c_1a2b3c4d\"]`, another step's table as a DataFrame with the column names scimap_read_notebook shows; "
    "`colors[\"column\"]`, {value: hex}, the notebook's colors; `markers`, `unit`, `plt`, `np`, `pd`. "
    "%s can be imported. Leave the numbers drawn as a DataFrame in `numbers`: they are shown under the plot and "
    "returned to you. Label axes with units, start bars at zero, use `colors`, group per image or patient before "
    "comparing, and summarize or sample above 50,000 marks. No files, no network, no savefig.")


def _how() -> str:
    from importlib.machinery import PathFinder  # installed or not, without asking for an import: this runs as Plexora starts

    there = ["scipy", *(m for m in ("seaborn", "sklearn", "statsmodels", "networkx") if PathFinder.find_spec(m))]
    return HOW % (", ".join(there[:-1]) + " and " + there[-1] if len(there) > 1 else there[0])


def install() -> None:
    """Register the step. Called once, when the plugin's server side loads."""
    from plexora.plugins.scimap.server import views

    registry.register(registry.Registration(
        id=TOOL,
        category="advanced", run_label="Draw",
        card={"diagram": "custom_plot", "group": "More", "line": "A figure of your own, drawn by a few lines of Python."},
        form={"name": "Custom plot", "icon": "code", "call": None,
              "summary": "Draws a figure no other step has, from the cells and other steps' tables, with Python code.",
              "fields": [
                  {"name": "title", "label": "Title", "kind": "text", "default": None, "placeholder": "Custom plot", "wide": True,
                   "how": "What the plot shows, in a few words; the step goes by it."},
                  {"name": "code", "label": "Code", "kind": "code", "default": None, "need": 1,
                   "need_text": "Write the code first", "placeholder": EXAMPLE, "how": _how(),
                   "help": "cells: a row per cell, with the columns and markers you name. colors: each column's colors."},
                  {"name": "layer", "label": "Marker values", "kind": "layer", "default": None, "group": "advanced"}]},
        graph={"calls": [], "gives": [], "next": [], "not_for": []},
        views=(views.View("picture", "Plot", "What the code draws", "figure", None, kind="image"), views.TABLE),
        opens=("picture",),
        plan=plan, summarize=summarize, chips=chips, run=run, draw=picture, export=export,
        reads=("images", "coords", "markers", "policy"),
        limits={"tests": "nothing: it describes. Claims between groups need a step that tests.",
                "use": "only when no step's own plot, setting or argument shows it"}))
