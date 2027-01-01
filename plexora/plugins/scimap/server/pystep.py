"""A Python script as a notebook step: for the work no other step does.

The tools come first: a step of the notebook, then any SCIMAP Pro function (`functionstep.py`). What is left is work
nobody made a tool for, and this step is that work, whatever it is: the CD8 T cells within 20 µm of a tumor cell, a
model from another library, two results put together, a new layer, a table, a figure.

What the script is given:

    adata    the notebook's data, whole: obs, X, layers, obsm, obsp, uns
    cells    adata.obs with `image`, `x`, `y` (in `unit`) beside its columns
    tables   `tables["<step id>"]`, the table of another step
    subsets  `subsets["Macrophage"]`, the cells of a subset (or of "All cells") with the columns made on it
    colors, markers, unit, files, sm (SCIMAP Pro), plt, np, pd, and every library installed

What it leaves is what the step made: new columns on `adata.obs`, new entries of `layers`, `obsm`, `obsp` and `uns`,
tables in `numbers`, a figure, printed text. A new column is one like any other afterwards: colored on the tissue,
grouped by, set apart in a Subset, saved with the data.

**It is a step like any other.** The script is on the page, can be read, changed and run again. It works on a copy of
the data in a process of its own (`pyworker.py`); only what it added is then written into the file, inside the pending
write every step runs in. So a run that fails leaves the data as it was, an earlier result comes back as a version,
removing the step can remove what it made, and what reads its columns goes out of date with it. What was in the data
before is never changed: a script that does changes its own copy, and the step says so.

**Packages.** One the script needs and Plexora does not have is named in `packages` and installed for the step alone
(`pyenvs.py`).

**What it may not do** is reach past the data: no internet, no other programs, no files but the notebook's Files folder,
to read. What needs those is a command on the computer (`computer.py`), which asks where asking is due.

**It describes,** unless it leaves a test in the one shape the record reads (`TEST_COLUMNS`, `test_of`): a table
with the groups compared, their means, a p value, the column whose values were the replicates and how many each
group had. That table is read by code, never from the script's text; the record then counts it as an attempt, and it
tests a hypothesis only when that test was declared before the step ran. SCIMAP Pro did not check the arithmetic,
and the step says so.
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
from plexora.plugins.scimap.server import plotstep, registry

TOOL = "python"
#: What the step's run is called where a function's name stands (`effective["key"]`).
KEY = "notebook.python"
SECONDS = 1800
#: What a script cannot import, and what to do instead. The lock around its process is what holds (`pyworker.shut`);
#: this says it before anything runs.
_WEB = "has no internet. Download the file with a command on the computer first, then read it from files."
_PROGRAMS = "starts no other programs. Run them with a command on the computer."
_KEPT_OUT = {"requests": _WEB, "urllib": _WEB, "urllib3": _WEB, "http": _WEB, "httpx": _WEB, "aiohttp": _WEB, "socket": _WEB,
             "ftplib": _WEB, "ssl": _WEB, "subprocess": _PROGRAMS, "multiprocessing": _PROGRAMS, "pty": _PROGRAMS,
             "ctypes": "uses libraries, not compiled code directly.", "cffi": "uses libraries, not compiled code directly.",
             "biocognia": "works on the data only.", "plexora": "works on the data only."}


# -- before anything runs ----------------------------------------------------------------------


def check(code) -> ast.AST:
    """The script as a tree, or a ValueError naming the line and what it cannot do."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Write the script first.")
    try:
        tree = ast.parse(code, filename="<plot>")
    except SyntaxError as problem:
        raise ValueError(f"Line {problem.lineno}: {problem.msg}.") from None
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for name in [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]:
                why = _KEPT_OUT.get(name.split(".")[0])
                if why:
                    raise ValueError(f"Line {node.lineno}: a script in the notebook {why}")
        elif isinstance(node, ast.Attribute) and node.attr in ("license", "_license"):
            raise ValueError(f"Line {node.lineno}: a script in the notebook works on the data only.")
    return tree


def made_by(run) -> list:
    """What a run of the step put into the data, as `slot:name`."""
    return list(((run or {}).get("effective") or {}).get("writes_columns") or ())


def plan(params, work, document, cell_id) -> dict:
    """The step's settings as its run keeps them: the script, its packages, and what it reads."""
    from plexora import _work
    from plexora.plugins.scimap.server import lineage, pyenvs

    p = params or {}
    if _work.mode() == "cooperative":
        raise ValueError("A Python step runs in Plexora on your computer.")
    code = str(p.get("code") or "")
    tree = check(code)
    texts = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    texts |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}  # adata.obs.phenotype
    me = next((c for c in (document or {}).get("cells") or [] if c["id"] == cell_id), None)
    mine = made_by(lineage.shown_run(me)) if me else []
    own = {s.partition(":")[2] for s in mine if s.startswith("obs:")}
    columns = [str(c["name"]) for c in work.get("columns") or [] if c["name"] in texts and c["name"] not in own]
    markers = [str(m) for m in work.get("markers") or () if m in texts][:plotstep.MOST_MARKERS]
    steps = [c["id"] for c in (document or {}).get("cells") or [] if c["id"] in texts and c["id"] != cell_id]
    lost = sorted(t for t in texts if re.fullmatch(r"c_[0-9a-f]{8}", t) and t not in steps)
    if lost:
        raise ValueError(f"This notebook has no other step {lost[0]}.")
    image, x, y = (work.get("image_column") or "imageid", work.get("x_column") or "X_centroid",
                   work.get("y_column") or "Y_centroid")
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    sections = [f"obs:{c}" for c in ((image, x, y) if {"cells", "sm"} & names else ())]
    if "positive" in names:
        from plexora.plugins.scimap.server import outlinestep

        outlinestep.gates_first(work, document, markers)
        sections += ["X", "uns:gates"]
    elif markers or {"X", "to_df", "obs_vector", "raw"} & texts or {"sm", "blocks"} & names:
        sections.append("X")
    for slot in ("layers", "obsm", "obsp", "uns"):
        sections += [f"{slot}:{k}" for k in work.get(slot) or () if k in texts and f"{slot}:{k}" not in mine and k != "X"]
    sets = [[str(d["name"]), d["id"]] for d in _sets(document, cell_id)] if "subsets" in names else []
    sets = [s for s in sets if s[0] in texts] or sets
    return {"key": KEY, **({"subsets": sets} if sets else {}), "kwargs": {"code": code}, "label": None, "title": title(p), "code": code, "mine": mine,
            "packages": pyenvs.named(p.get("packages")), "columns": columns, "markers": markers, "steps": steps,
            "inputs": {f"column:{c}": c for c in columns} or {"column:image": image},
            "reads_sections": sections + plotstep.sections_of(steps, document)}


def _sets(document, cell_id=None) -> list:
    """The notebook's data: all cells and each subset, for a step in place the ones made above it."""
    from plexora.plugins.scimap.server import notebooks, subsetstep

    order = [c["id"] for c in (document or {}).get("cells") or ()]
    below = {subsetstep.data_id(c) for c in order[order.index(cell_id):]} if cell_id in order else set()
    return [d for d in notebooks.data_list(document or {}) if d["id"] not in below
            and d.get("name") and d.get("path") and os.path.exists(d["path"])]


#: The columns of the data told with a name that was not found.
HOLDS = 20


class Failed(ValueError):
    """A script that ran and failed: the error alone is the message; the line, what it had printed by then and, for a
    name that was not found, the data's columns are kept apart (`detail`)."""

    def __init__(self, message, *, line=None, printed="", holds=None, title=None):
        super().__init__(message)
        self.line, self.printed, self.holds, self.title = line, printed, holds, title

    def detail(self) -> dict:
        held = list(self.holds or ())
        return {**({"line": self.line} if self.line else {}), **({"printed": self.printed} if self.printed else {}),
                **({"holds": held[:HOLDS], **({"holds_more": len(held) - HOLDS} if len(held) > HOLDS else {})} if held else {})}


def failed(error, detail=None) -> dict:
    """A failed script's reply: that it failed and where, what it had printed by then, marked as partial, and the
    data's columns where a name was not found."""
    detail = detail if isinstance(detail, dict) else {}
    head = f"The script failed at line {detail['line']}." if detail.get("line") else "The script failed."
    more = f" and {detail['holds_more']} more" if detail.get("holds_more") else ""
    return {"error": f"{head} {str(error or '').strip()}".strip(),
            **({"cells_holds": ", ".join(map(str, detail["holds"])) + more} if detail.get("holds") else {}),
            **({"printed_before_it_failed": detail["printed"],
                "partial": "Printed before the error only. The script did not finish, and its step is marked failed."}
               if detail.get("printed") else {})}


def title(params) -> str:
    return re.sub(r"\s+", " ", str((params or {}).get("title") or "")).strip()[:90] or "Python"


# -- running it ----------------------------------------------------------------------------------


def files_of(notebook_id) -> Path:
    """The notebook's Files folder: what its commands download or make, and its scripts read."""
    from plexora.plugins.scimap.server import store

    held = store.notebook_dir(notebook_id) / "files"
    held.mkdir(parents=True, exist_ok=True)
    return held


def _refuse(problem):
    """The refusal the step shows. A script that ran says where it failed, with the error alone as its message."""
    from plexora.plugins.scimap.server import adapter

    if not isinstance(problem, Failed):
        return adapter.RunError("invalid_input", str(problem), title="The script did not run")
    said = str(problem).strip()
    said = said[:1].upper() + said[1:] + ("" if said.endswith((".", "?", "!")) else ".")
    title = problem.title or (f"The script failed at line {problem.line}" if problem.line else "The script failed")
    return adapter.RunError("invalid_input", said, problem.detail(), title=title)


def make(notebook_id, eff, document, work, folder, job=None) -> None:
    """Run the script on a copy of the data and keep what it left in the version's `folder`; the data is not touched.
    `eff` is told what it made (`writes_columns`), which the pending write declares before anything is written."""
    from plexora.plugins.scimap.server import pyenvs

    try:
        check(eff["code"])
        # Named again from the file as it is: the settings may have been read a while ago.
        tables = plotstep._tables(notebook_id, eff, document)  # noqa: SLF001
        held = pyenvs.site(eff.get("packages"), job)
        if held:
            eff["installed"] = pyenvs.versions(held, eff["packages"])
        if job is not None:
            job.say("Reading the cells")
        seen = {**eff, "markers": [], "matrix": None}
        cells, colors, unit = plotstep._cells(seen, document, work)  # noqa: SLF001
        gates, unused = _gates(eff, work, document)
        given = {"gates": gates, "cells": {c: cells[c].array if c == "image" else cells[c].to_numpy() for c in ("image", "x", "y")
                           if c in cells}, "tables": tables}
        if job is not None:
            job.say("Running the script")
        eff["subset_files"] = [[str(d["name"]), str(d["path"])] for d in _sets(document)
                               if [str(d["name"]), d["id"]] in [list(s) for s in eff["subsets"]]] if eff.get("subsets") else []
        try:
            made = _work_out(notebook_id, eff, work, given, colors, unit, held, folder, job, notes=unused)
        finally:
            eff.pop("subset_files", None)
    except ValueError as problem:
        raise _refuse(problem) from None
    specs = made["made"]
    first = next((s.partition(":")[2] for s in specs if s.startswith("obs:")), None)
    eff.update(writes_columns=specs, made=made["columns"], label=first, drew=bool(made.get("drew")))


def _gates(eff, work, document) -> tuple:
    """`(gates, notes)`: the gates of the markers the script names, for `positive()`; and what to say of a script that
    draws its own line through a marker somebody has gated."""
    from plexora.plugins.scimap.server import outlinestep, tools

    held = {}
    if tools._rna(work):  # noqa: SLF001 -- counted, not stained: a cell is positive for a gene it holds a count of
        images = [str(i) for i in work.get("images") or ()]
        try:
            layer = tools.counts_layer(work)
        except ValueError:    # logged only: a count of none is 0 there too
            layer = None
        return {m: {"threshold": {i: 0.0 for i in images}, "layer": layer} for m in eff.get("markers") or ()}, []
    for marker in eff.get("markers") or ():
        found = outlinestep.gated(work, document, marker)
        if found["threshold"]:
            held[marker] = found
    if not held or re.search(r"\bpositive\(", eff["code"]):
        return held, []
    names = ", ".join(held)
    return held, [f"{names} {'has' if len(held) == 1 else 'have'} gates, one an image, which this script does not use. Which "
                  f"cells are positive is given by positive(\"{next(iter(held))}\")."]


def _work_out(notebook_id, eff, work, given, colors, unit, held, into, job, notes=()):
    import pandas as pd

    from plexora.plugins.scimap.server import pyenvs, runner

    into = Path(into)
    with tempfile.TemporaryDirectory(prefix="plexora-step-") as folder:
        pd.to_pickle(given, os.path.join(folder, "given.pkl"))
        cache = str(pyenvs.cache())
        with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"code": eff["code"], "path": str(work["path"]), "mine": eff.get("mine") or [], "colors": colors,
                       "markers": [str(m) for m in work.get("markers") or ()], "unit": unit, "cache": cache,
                       "subsets": eff.get("subset_files") or [],
                       "files": str(files_of(notebook_id)), "packages": [held] if held else [],
                       "paths": [os.path.abspath(p) for p in sys.path if p and os.path.exists(p)]}, f)
        threads = str(max(1, (os.cpu_count() or 2) - 1))
        env = {**plotstep._environment(folder), "NUMBA_CACHE_DIR": cache, "OMP_NUM_THREADS": threads,  # noqa: SLF001
               "OPENBLAS_NUM_THREADS": threads, "SCIMAPPRO_TELEMETRY": "0", "DO_NOT_TRACK": "1", "HDF5_USE_FILE_LOCKING": "FALSE",
               **{k: v for k, v in os.environ.items() if k.startswith(("BIOCOGNIA_", "SCIMAPPRO_"))
                  and (k.endswith(("_DIR", "_HOME")) or "LICEN" in k)}}
        with open(os.path.join(folder, "said.txt"), "wb") as said:
            process = subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("pyworker.py")), folder],
                                       cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=said, stderr=said, **popen_kwargs())
        until = time.monotonic() + SECONDS
        try:
            while process.poll() is None:
                if job is not None and job.cancel_requested:
                    raise runner.Cancelled()
                if time.monotonic() > until:
                    raise Failed(f"The script ran for {SECONDS // 60} minutes and was stopped. Work on whole columns "
                                 "instead of cell by cell, one image at a time, or on a sample.", title="The script was stopped")
                time.sleep(0.05)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        try:
            made = json.loads(Path(folder, "made.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tail = Path(folder, "said.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()
            raise Failed("The script ended without a result"
                         + (f": {tail[-1][:300]}" if tail else ", most likely out of memory.")) from None
        if made.get("error"):
            # What it printed before it stopped is how whoever wrote it finds out why.
            raise Failed(made["error"][:1200], line=made.get("line"), printed=made.get("printed", "").strip()[-1500:],
                         holds=made.get("holds"))
        made["notes"] = [*(made.get("notes") or []), *notes]
        into.mkdir(parents=True, exist_ok=True)
        for name in ("made.h5", *(plotstep.FILES.values() if made.get("drew") else ())):
            shutil.copyfile(os.path.join(folder, name), into / name)
        for whole in Path(folder).glob("table_*.csv"):    # a table longer than the page shows (handson.save_file)
            shutil.copyfile(whole, into / whole.name)
        (into / "made.json").write_text(json.dumps(made), encoding="utf-8")
        return made


def write(notebook_id, eff, document, work, run_id, folder, job=None) -> dict:
    """Put what the script added into the data, inside the step's pending write (`notebooks._calls`), and take out
    what its last run made and this one did not."""
    import h5py

    from plexora.plugins.scimap.server import adapter, commit, versions

    specs, path = list(eff.get("writes_columns") or ()), work["path"]
    gone = [s for s in eff.get("mine") or () if s not in specs and not _read_elsewhere(document, s, path)]
    kept = Path(folder) / "made.h5"
    if specs or gone:
        if job is not None:
            job.say("Writing the result")
        with commit.committed(path, [versions.section_of(s) for s in (*specs, *gone)], run_id=run_id, what=TOOL):
            adapter.drop_elements(path, gone)
            with h5py.File(str(path), "r+") as root, h5py.File(str(kept), "r") as made:
                obs = root["obs"]
                order = [c.decode() if isinstance(c, bytes) else str(c) for c in obs.attrs.get("column-order", [])]
                for spec in specs:
                    slot, _, name = spec.partition(":")
                    parent = root.require_group(slot)
                    if name in parent:
                        del parent[name]
                    made.copy(made[slot][name], parent, name=name)
                    if slot == "obs" and name not in order:
                        order.append(name)
                obs.attrs["column-order"] = order
    kept.unlink(missing_ok=True)  # in the file now; a version keeps its own copy when another run replaces it
    held = commit.workspace(path)
    return {"outputs": specs, "written": specs, "experimental_unit": None, "warnings": [], "mode": "in-memory",
            **({"workspace": held.id} if held is not None else {})}


def _read_elsewhere(document, spec, path) -> bool:
    from plexora.plugins.scimap.server import sharing

    slot, _, name = spec.partition(":")
    return slot == "obs" and bool(sharing.readers_elsewhere(document, [name], path))


def left(path, was, now) -> None:
    """Another version is the step's result now: what only the other one made goes."""
    from plexora.plugins.scimap.server import adapter, commit

    gone = [s for s in made_by(was) if s not in made_by(now)]
    if gone:
        with commit.committed(path, (), what=TOOL):
            adapter.drop_elements(path, gone)


# -- its result -----------------------------------------------------------------------------------


_SLOT_WORDS = {"obs": "column", "layers": "layer", "obsm": "obsm", "obsp": "obsp", "varm": "varm", "uns": "uns"}


def made_words(eff) -> list:
    """What the step put into the data, in words: `column near_tumor`, `layer smoothed`."""
    return [f"{_SLOT_WORDS[s.partition(':')[0]]} {s.partition(':')[2]}" for s in eff.get("writes_columns") or ()]


def _share(cells, of) -> str:
    pct = 100.0 * cells / max(1, of)
    return "under 0.1%" if cells and pct < 0.1 else f"{pct:.0f}%" if pct >= 10 or not cells else f"{pct:.1f}%"


def _said(name, held, table, facts, n) -> dict:
    """One line on a new column: how many cells each value has, or a number's middle by image."""
    if held["holds"] != "number":
        counts = {r[0]: int(r[1]) for r in table["rows"]}
        if held["holds"] == "yes_no":
            yes = counts.get("Yes", 0)
            return {"strong": f"{name}: {yes:,} cells are Yes", "rest": f", {_share(yes, n)} of {n:,}."}
        there = [(k, v) for k, v in counts.items() if k != "not set"]
        return {"strong": f"{name}: {len(there):,} group{'s' if len(there) != 1 else ''} of cells",
                "rest": f". The largest is {there[0][0]}, {_share(there[0][1], n)} of cells." if there else "."}
    if facts.get("per_part"):
        return {"strong": f"{name}: a number for each part of an image", "rest": ", from {:.3g} to {:.3g}.".format(*facts["per_part"])}
    medians = [v for v in (facts.get("medians") or {}).values() if v == v]
    if not medians:
        return {"strong": f"{name}: a number for each cell", "rest": "."}
    low, high = min(medians), max(medians)
    if facts.get("per_image"):
        return {"strong": f"{name}: a number for each image", "rest": f", from {low:.3g} to {high:.3g}."}
    return {"strong": f"{name}: a number for each cell", "rest": f". Its median is {low:g}." if low == high else
            f". Its median is {low:g} to {high:g}, depending on the image."}


# -- a test the script ran ---------------------------------------------------------------------

#: The columns a table in `numbers` needs to be read as a test (`test_of`), beside its first column, which names what
#: was compared. One group and one reference for the whole table; `unit` names the data column whose values were the
#: replicates, and `n_group`, `n_reference` how many of them each arm had.
TEST_COLUMNS = ("group", "reference", "mean_group", "mean_reference", "p", "unit", "n_group", "n_reference")
#: Read where they are: `effect` (mean_group - mean_reference when not given), `padj`, `lo` and `hi` around the effect.
TEST_OPTIONAL = ("effect", "padj", "lo", "hi")


def made_of(folder) -> dict:
    """What a run of the script left (`made.json` in its version's folder); {} when nothing can be read."""
    try:
        return json.loads((Path(folder or "") / "made.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def units_of(work) -> dict:
    """`{column: its values}`: what a test's replicates can be. The images, and a column of the cells named for a patient
    or a sample (`tools._UNIT_NAME`)."""
    from plexora.plugins.scimap.server import tools

    out = {}
    if work.get("image_column") and work.get("images"):
        out[str(work["image_column"])] = [str(i) for i in work["images"]]
    for c in work.get("columns") or ():
        name = str(c.get("name") or "")
        if c.get("categories") and name not in out and tools._UNIT_NAME.search(name):  # noqa: SLF001
            out[name] = [str(v) for v in c["categories"]]
    return out


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def test_of(made, work) -> dict | None:
    """The first table the script left that meets the test contract (`TEST_COLUMNS`), read by code; None when none
    does, and then the step describes. The table as kept: `{name, columns, rows, unit, group, reference, n, per_group,
    units}`, with `effect` filled in where the script left it out."""
    units = units_of(work)
    for held in (made or {}).get("tables") or ():
        found = _test_in(held, units)
        if found is not None:
            return found
    return None


def _test_in(held, units) -> dict | None:
    names = [str(c["label"]) for c in held.get("columns") or ()]
    rows = [list(r) for r in held.get("rows") or ()]
    if not rows or held.get("total") != len(rows) or not set(TEST_COLUMNS) <= set(names) \
            or names[0] in (*TEST_COLUMNS, *TEST_OPTIONAL):
        return None    # a test is read whole, and its first column says what each row compared
    at = {n: i for i, n in enumerate(names)}

    def one(key):
        said = {str(r[at[key]]).strip() for r in rows}
        return said.pop() if len(said) == 1 else None

    group, reference, unit = one("group"), one("reference"), one("unit")
    if not group or not reference or group == reference or unit not in units:
        return None
    if "effect" not in at:
        names.append("effect")
        at["effect"] = len(names) - 1
        for r in rows:
            high, low = _number(r[at["mean_group"]]), _number(r[at["mean_reference"]])
            r.append(None if high is None or low is None else high - low)
    most, tested = len(set(units[unit])), 0
    for r in rows:
        p = _number(r[at["p"]])
        if r[at["p"]] is None:
            continue    # a row that was not tested
        counts = [_number(r[at["n_group"]]), _number(r[at["n_reference"]])]
        if p is None or not 0 <= p <= 1 or _number(r[at["effect"]]) is None \
                or any(c is None or c < 1 or c != int(c) for c in counts) or sum(counts) > most:
            return None
        tested += 1
    if not tested:
        return None
    per_group = [min(int(r[at[k]]) for r in rows if r[at["p"]] is not None) for k in ("n_group", "n_reference")]
    return {"name": held.get("name") or "Numbers", "columns": names, "rows": rows, "unit": unit, "group": group,
            "reference": reference, "per_group": per_group,
            "n": max(int(r[at["n_group"]]) + int(r[at["n_reference"]]) for r in rows if r[at["p"]] is not None),
            "units": units[unit]}


def summarize(eff, path, work) -> dict:
    from plexora.plugins.scimap.server import functionstep

    made = made_of(eff.get("files"))
    test = test_of(made, work)
    n, lead, tables = int(work.get("n_cells") or 0), None, []
    for held in made.get("tables") or ():
        if test is not None and held.get("name") == test["name"]:
            added = test["columns"][len(held["columns"]):]    # the effect, where it was worked out here
            held = {**held, "rows": test["rows"], "columns": [*held["columns"], *({"label": c, "num": True} for c in added)]}
        tables.append({"name": held["name"], "total": held["total"], "rows": held["rows"],
                       "columns": [{"key": c["label"], "label": c["label"], **({"num": True} if c["num"] else {})}
                                   for c in held["columns"]]})
    if test is not None:    # the test first: the notebook reads a tested result from its first table
        tables.sort(key=lambda t: t["name"] != test["name"])
    for name, held in (eff.get("made") or {}).items():
        table, facts = functionstep._column_table(path, name, work)  # noqa: SLF001
        table["name"] = name
        lead = lead or _said(name, held, table, facts, n)
        tables.append(table)
    if lead is None:
        others = made_words(eff)
        lines = len((made.get("printed") or "").strip().splitlines())
        lead = {"strong": f"Made {', '.join(others[:4])}", "rest": "."} if others else \
            {"strong": f"{tables[0]['total']:,} row{'s' if tables[0]['total'] != 1 else ''} in {tables[0]['name']}", "rest": "."} \
            if tables else {"strong": "Drawn by the script in this step" if eff.get("drew") else
                            f"The script printed {lines:,} line{'' if lines == 1 else 's'}", "rest": "."}
    body = {"headline": {**lead, "plain": True},
            "notes": [{"kind": "caveat", "text": "Worked out by the script in this step. SCIMAP Pro did not check it."},
                      *({"kind": "caveat", "text": t} for t in made.get("notes") or ())],
            "contract": {"tested": False, "p_read": False, "describes": True}}
    if test is not None:
        tried = sum(1 for r in test["rows"] if r[test["columns"].index("p")] is not None)
        body["headline"] = {"strong": f"{test['group']} against {test['reference']}", "plain": True,
                            "rest": f", {tried} comparison{'s' if tried != 1 else ''}, {test['unit']} as the unit."}
        body["contract"] = {"tested": True, "p_read": True, "describes": False, "unit": test["unit"], "n": test["n"],
                            "per_group": test["per_group"], "groups": [test["group"], test["reference"]],
                            "reference": test["reference"]}
        body["unit"] = {"unit": test["unit"], "n": test["n"]}
    if made.get("left"):
        body["notes"].append({"kind": "caveat", "text": f"The data is larger than the free memory: {', '.join(made['left'])} "
                                                        "was not read, as the script does not name it."})
    if tables:
        body["table"], body["tables"] = tables[0], tables[1:8]
    if (made.get("printed") or "").strip():
        body["printed"] = made["printed"].strip()
    return body


def draw(eff, view) -> dict:
    return plotstep.picture(eff, view)


def export(eff, fmt):
    return plotstep.export(eff, fmt)


def chips(eff, work) -> list:
    return [*made_words(eff), *(f"{k} {v}" for k, v in (eff.get("installed") or {}).items())][:4] or list(eff.get("columns") or ())[:4]


def script(eff, work, tables) -> list:
    """The step in the exported script: what its script was given, the script, and its new columns as the step keeps them."""
    image, x, y = (work.get("image_column") or "imageid", work.get("x_column") or "X_centroid",
                   work.get("y_column") or "Y_centroid")
    per = plotstep._per(work)  # noqa: SLF001
    installed = eff.get("installed") or {}
    lines = ["# pip install " + " ".join(f"{k}=={v}" for k, v in installed.items())] if installed else []
    lines += ["import matplotlib.pyplot as plt", "import numpy as np", "", "numbers = fig = None",
              "cells = adata.obs.copy()", f"cells['image'] = adata.obs[{image!r}]",
              f"cells['x'], cells['y'] = adata.obs[{x!r}], adata.obs[{y!r}]",
              *([f"cells[['x', 'y']] *= {per!r}  # pixels to µm"] if per not in (None, 1.0) else []),
              f"markers = {[str(m) for m in work.get('markers') or ()][:plotstep.MOST_MARKERS]!r}",
              "colors = COLORS if 'COLORS' in globals() else {}", f"unit = {'µm' if per else 'px'!r}", "files = ROOT / 'files'",
              "tables = {}"]
    lines += [f"tables[{step!r}] = pd.DataFrame({t['rows']!r}, columns={t['columns']!r})" for step, t in tables.items()]
    if eff.get("subsets"):    # the exporter knows what each is called there
        lines += ["subsets = {}", "for name, held in [" + ", ".join(f"({name!r}, __DATA_{data_id}__.obs)" for name, data_id in eff["subsets"]) + "]:",
                  "    had = subsets.get(name)", "    subsets[name] = held if had is None else had.join(held[[c for c in held if c not in had]], how='outer')"]
    lines += ["", *str(eff.get("code") or "").splitlines(), ""]
    for name, held in (eff.get("made") or {}).items():
        if held["holds"] == "yes_no":
            lines.append(f"adata.obs[{name!r}] = pd.Categorical(adata.obs[{name!r}].map({{True: 'Yes', False: 'No'}}), "
                         "categories=['Yes', 'No'])")
    return lines


# -- its views -------------------------------------------------------------------------------------


def _views() -> tuple:
    from plexora.plugins.scimap.server import views

    def shown(c, o=None, control="made_column"):
        there = c.left(control)
        chosen = (o or {}).get(control)
        return chosen if chosen in there else (there or [None])[0]

    def spread(c, o):
        return dict(keys=[shown(c, o, "made_number")], groupBy=c.image, imageId=c.image,
                    customColors=views._custom_colors(c, c.image))  # noqa: SLF001

    def shares(c, o):
        name = shown(c, o, "made_group")
        return dict(xAxis=c.image, yAxis=name, method=o.get("bars") or "percent",
                    subsetXAxis=views._clean(o, "images"), color=views._custom_colors(c, name))  # noqa: SLF001

    def pick(control):
        return {control: lambda c: shown(c, None, control)}

    tissue = views.View(
        "tissue", "Tissue map", "Where the cells of each value are", "map", "spatialScatterPlot",
        lambda c, o: views._scatter(c, o, shown(c, o)), lambda c, o: f"{shown(c, o)} in the tissue",  # noqa: SLF001
        controls=("made_column", "image", "points"), quick=("made_column", "image"), defaults={"points": 1.0, **pick("made_column")},
        kind="embedding", when=lambda c: bool(c.images and c.made))
    return (
        views.View("picture", "Plot", "What the script draws", "figure", None, kind="image", when=lambda c: c.drew),
        tissue, views._overlay(tissue, "Each cell's value on the image"),  # noqa: SLF001
        views.View("perimage", "By image", "Share of each value in each image", "columns", "barplot",
                   shares, lambda c, o: f"{shown(c, o, 'made_group')} in each image",
                   controls=("made_group", "images", "bars"), quick=("made_group",),
                   defaults={"bars": "percent", **pick("made_group")}, when=lambda c: bool(c.images and c.left("made_group"))),
        views.View("spread", "Spread", "The spread of the values in each image", "violin", "violin",
                   spread, lambda c, o: f"{shown(c, o, 'made_number')} in each image", controls=("made_number",),
                   quick=("made_number",), defaults=pick("made_number"),
                   when=lambda c: bool(c.images and c.left("made_number"))),
        views.TABLE,
    )


#: Runs on any data as it stands (`scimapCells.exampleFor`): it names no cell type.
EXAMPLE = ('# How many cells lie within 30 µm of each one\n'
           'from scipy.spatial import cKDTree\n'
           'near = pd.Series(0, index=cells.index)\n'
           'for image, here in cells.groupby("image", observed=True):\n'
           '    tree = cKDTree(here[["x", "y"]])\n'
           '    near[here.index] = tree.query_ball_point(here[["x", "y"]], 30, return_length=True) - 1\n'
           'adata.obs["cells_near"] = near')
#: What whoever writes the script is told (the assistant reads it with the tool's description).
HOW = (
    "Any Python on the notebook's data. Given: `adata`, the whole AnnData; `cells`, adata.obs with `image`, `x`, `y` (in "
    "`unit`) beside its columns, the same row names; `tables[\"c_1a2b3c4d\"]`, another step's table; `subsets[\"Macrophage\"]`, the cells "
    "of a subset with the columns made on it (\"All cells\" from one); `colors[\"column\"]`, "
    "{value: hex}; `positive(\"CD8\")`, whether each cell is above that marker's gate (each image's own; a gene: whether "
    "it holds a count): use it for any marker that has gates, never a cut of your own; `markers`, `unit`, `sm` (SCIMAP Pro), `plt`, `np`, `pd`; `files`, the notebook's Files folder, to read what "
    "a command put there; `blocks(layer=None)`, (start, stop, values) a run of cells at a time, for data larger than memory. "
    "Kept: new columns on adata.obs (True and False become Yes and No, text names groups, numbers are a measure; blank where "
    "None), new adata.layers, obsm, obsp and uns; tables in `numbers` (a DataFrame, or {name: DataFrame}); the last figure; "
    "what you print, which is returned to you. What was in the data already is never changed: use new names. To drop cells, "
    "mark them in a column and make a Subset by it. Anything with distances goes one image at a time (cKDTree). Every "
    "library installed here can be imported; put others in `packages`. No internet, other programs or file writing inside. "
    "A table in `numbers` is read as a test when its first column names what each row compared and it has `group`, `reference` "
    "(one each), `mean_group`, `mean_reference`, `p`, `unit` (the column whose values were the replicates: the image column or "
    "a patient column) and `n_group`, `n_reference` (optional `effect`, `padj`, `lo`, `hi`); anything else describes.")


def install() -> None:
    """Register the step. Called once, when the plugin's server side loads."""
    registry.register(registry.Registration(
        id=TOOL,
        category="advanced", run_label="Run script",
        card={"diagram": "python", "group": "More", "line": "Anything else, with a script of your own."},
        form={"name": "Python", "icon": "code", "call": None, "produces": "custom",
              "summary": "Runs a Python script on the data, for work no other step does: new columns, layers, tables, plots.",
              "fields": [
                  {"name": "title", "label": "Title", "kind": "text", "default": None, "placeholder": "Python", "wide": True,
                   "how": "What the script does, in a few words; the step goes by it."},
                  {"name": "code", "label": "Script", "kind": "code", "default": None, "need": 1,
                   "need_text": "Write the script first", "placeholder": EXAMPLE, "how": HOW,
                   "help": "adata: the data. cells: a row per cell with image, x and y. New columns on adata.obs are kept, "
                           "and so are numbers and the last figure."},
                  {"name": "packages", "label": "Packages", "kind": "text", "default": None, "placeholder": "None", "wide": True,
                   "help": "Installed for this step only.",
                   "how": "Python packages the script needs and Plexora does not have, as pip names them, separated by spaces: "
                          "\"scvelo igraph==0.11\". Installed for this step alone, from PyPI."}]},
        graph={"calls": [], "gives": [{"slot": "obs:{label}", "role": "custom",
                                       "external": "the step's own script makes it (pystep.write)"}],
               "next": [], "not_for": []},
        views=_views(), opens=("picture", "tissue"),
        plan=plan, summarize=summarize, chips=chips, make=make, write=write, left=left, draw=draw, export=export,
        reads=("images", "coords", "markers", "policy"),
        limits={"tests": "nothing unless it leaves a table in the test shape (see Script); anything else describes.",
                "use": "when no other step, SCIMAP Pro function or Subset condition does what was asked"}))
