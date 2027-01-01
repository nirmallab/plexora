"""Runs the code of one Custom plot step, in a process of its own (`plotstep.py` starts it and may end it).

    python -I plotworker.py <folder>

The folder holds `job.json` (the code, the colors, where Python's packages are), `cells.pkl` and `tables.pkl`,
written by Plexora. What comes back is `plot.png`, `plot.svg`, `plot.pdf` and `made.json`: the numbers the code
left, what it printed, or what went wrong and on which line.

`plotstep.check` has read the code before it gets here. This is the second fence: once the libraries are loaded,
an audit hook that cannot be taken off refuses the network, other programs, and every file outside Python's own
folders and this one. Nothing in this file imports Plexora.
"""

import builtins
import io
import json
import os
import sys
import threading

#: Rows of `numbers` handed back, and characters of what was printed.
ROWS, COLUMNS, PRINTED = 500, 40, 2000
#: Marks in one layer beyond which a PDF or SVG holds a picture of them, not each one.
MANY = 4000
#: The longest side of the PNG, in pixels.
PIXELS = 3200
READS = "The code of a plot reads and writes no files: use cells and tables."

_REFUSED = ("socket.", "subprocess.", "shutil.", "webbrowser.", "urllib.", "http.", "ftplib.", "smtplib.",
            "imaplib.", "poplib.", "telnetlib.", "ctypes.", "pty.", "winreg.", "msvcrt.", "syslog.", "signal.",
            "fcntl.", "resource.")
_READS = frozenset({"open", "os.listdir", "os.scandir", "os.walk", "glob.glob", "pathlib.Path.glob"})
_CODE = (".py", ".pyc", ".so", ".pyd", ".dll", ".dylib", ".json", ".txt", ".mplstyle", ".pth")
_FONTS = (".ttf", ".otf", ".ttc", ".afm", ".pfb", ".dfont")


def fence(folder, reads=(), writes=(), libraries=False, said=None):
    """Refuse what a plot has no need of, for the rest of this process. The Python step (pyworker.py) also reads the
    files and folders in `reads`, writes in those in `writes`, lets its libraries (`libraries`) talk to the compiled
    code they come with, and says what it refuses in its own words (`said`: files, everything else)."""
    said = said or (READS, "The code of a plot only draws: it starts no programs and reaches no network.")
    refused = tuple(e for e in _REFUSED if not (libraries and e in ("ctypes.", "signal.", "resource.", "syslog.")))

    def real(path):
        return os.path.normcase(os.path.realpath(path))

    own = tuple(real(p) + os.sep for p in (folder, *writes))
    given = tuple(real(p) + os.sep for p in reads)
    homes = tuple({real(p) + os.sep for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)})
    paths = tuple({real(p) + os.sep for p in sys.path if p and os.path.isdir(p)})
    inside = set()  # threads asking the fence itself: realpath reads folders
    me = threading.get_ident

    def allowed(path, writes):
        if isinstance(path, int) or path is None:
            return True
        at = real(os.fsdecode(path))
        if (at + os.sep).startswith(own):
            return True
        if writes:
            return at == real(os.devnull)
        if (at + os.sep).startswith(given) or at.startswith(homes) or "site-packages" in at or "dist-packages" in at or at.lower().endswith(_FONTS):
            return True
        return (at + os.sep).startswith(paths) and (os.path.isdir(at) or at.lower().endswith(_CODE))

    def hook(event, args):
        if me() in inside or event == "import":
            return
        if event == "ctypes.dlopen" and args and args[0] is None:
            return
        if not (event == "open" or event.startswith("os.") or event in _READS or event.startswith(refused)):
            return
        inside.add(me())
        try:
            if event == "open":
                path, mode, flags = (tuple(args) + (None, None, 0))[:3]
                writes = any(c in str(mode or "") for c in "wax+") or \
                    bool((flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
                if allowed(path, writes):
                    return
            elif event in _READS:
                if allowed(args[0] if args else None, False):
                    return
            elif event in ("os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.utime", "os.chmod"):
                if all(allowed(p, True) for p in args[:2 if event == "os.rename" else 1]):
                    return
            elif event in ("os.putenv", "os.unsetenv", "os.add_dll_directory"):
                return
            raise PermissionError(said[0] if event == "open" or event in _READS else said[1])
        finally:
            inside.discard(me())

    sys.addaudithook(hook)


def style(plt):
    import matplotlib

    matplotlib.rcdefaults()
    plt.rcParams.update({
        "figure.figsize": (7, 4.5), "figure.dpi": 100, "figure.facecolor": "white", "axes.facecolor": "white",
        "font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"],
        "font.size": 10, "axes.titlesize": 11, "axes.labelsize": 10, "axes.spines.top": False, "axes.spines.right": False,
        "axes.edgecolor": "#8a94a6", "axes.labelcolor": "#2b324b", "text.color": "#2b324b", "xtick.color": "#4d566b",
        "ytick.color": "#4d566b", "axes.linewidth": 0.8, "legend.frameon": False, "pdf.fonttype": 42,
        "svg.fonttype": "none", "axes.prop_cycle": matplotlib.cycler(color=[
            "#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948", "#b07aa1", "#9c755f", "#ff9da7",
            "#bab0ac"]),
    })


def plain(value):
    if value is None or isinstance(value, (str, bool)):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return int(number) if number.is_integer() and abs(number) < 1e15 else float(f"{number:.6g}")


def rows_of(numbers, pd):
    """What the code left as `numbers`, as `{columns, rows, total}`."""
    if numbers is None:
        return None
    if isinstance(numbers, pd.Series):
        numbers = numbers.rename(numbers.name or "value").to_frame()
    if isinstance(numbers, dict):
        numbers = pd.DataFrame(numbers) if any(hasattr(v, "__len__") and not isinstance(v, str)
                                               for v in numbers.values()) \
            else pd.DataFrame({"name": list(numbers), "value": list(numbers.values())})
    if not isinstance(numbers, pd.DataFrame):
        numbers = pd.DataFrame(numbers)
    if numbers.empty:
        return None
    if isinstance(numbers.columns, pd.MultiIndex):
        numbers.columns = [" ".join(str(p) for p in c if str(p)) for c in numbers.columns]
    if not isinstance(numbers.index, pd.RangeIndex):
        index = numbers.index
        names = [str(n) if n is not None else ("name" if index.nlevels == 1 else f"name {i + 1}")
                 for i, n in enumerate(index.names)]
        held = numbers.reset_index(drop=True)
        held.columns = [str(c) for c in held.columns]
        for at, name in enumerate(names):
            if name not in held.columns:
                held.insert(at, name, index.get_level_values(at).astype(object))
        numbers = held
    numbers = numbers.iloc[:, :COLUMNS]
    kept = numbers.head(ROWS)
    number = [pd.api.types.is_numeric_dtype(kept.iloc[:, i]) and not pd.api.types.is_bool_dtype(kept.iloc[:, i])
              for i in range(kept.shape[1])]
    return {"columns": [{"label": str(c), "num": bool(n)} for c, n in zip(kept.columns, number)],
            "rows": [[plain(v) for v in row] for row in kept.itertuples(index=False, name=None)],
            "total": int(len(numbers))}


def line_of(problem):
    """The line of the plot's own code the error came through."""
    at, line = problem.__traceback__, None
    while at is not None:
        if at.tb_frame.f_code.co_filename == "<plot>":
            line = at.tb_lineno
        at = at.tb_next
    return line


def public(names) -> list:
    """The data's own columns: without the ones Plexora keeps for itself (a piece of tissue found by Prepare)."""
    return [n for n in names if not str(n).startswith("plexora_")]


def missing(problem) -> str:
    """A KeyError in words: the name that was not found, or the sentence the library raised with."""
    if not problem.args:
        return "a name was not found"
    key = problem.args[0]
    return key.strip() if isinstance(key, str) and " " in key.strip() else f"there is no {key!r}"


def words(problem, names):
    said = str(problem).strip() or type(problem).__name__
    if isinstance(problem, PermissionError):
        return said
    if isinstance(problem, KeyError):
        return f"{missing(problem)}. cells holds: {', '.join(public(names)[:40])}"
    return f"{type(problem).__name__}: {said}"[:800]


def _legends_beside(figure) -> None:
    """A key put wherever there was room ("best", matplotlib's own choice) sat on the bars: it stands to the right
    of the plot. One the code placed stays, and so does one with another plot to its right."""
    axes = [a for a in figure.axes if a.get_visible()]
    if not axes:
        return
    right = max(a.get_position().x1 for a in axes)
    for ax in axes:
        key = ax.get_legend()
        if key is not None and getattr(key, "_loc_real", None) == 0 and ax.get_position().x1 >= right - 0.01:
            key.set_loc("upper left")
            key.set_bbox_to_anchor((1.02, 1.0), transform=ax.transAxes)


def drawn(space, plt):
    """The figure the code left as `fig`, or the last one it drew; None without one that holds anything."""
    figure = space.get("fig")
    if not hasattr(figure, "savefig"):
        figure = plt.figure(plt.get_fignums()[-1]) if plt.get_fignums() else None
    return figure if figure is not None and (figure.axes or figure.texts or figure.images) else None


def keep(figure, folder):
    """The figure as the three files a plot is downloaded as."""
    wide, high = figure.get_size_inches()
    if max(wide, high) > 30:
        figure.set_size_inches(wide * 30 / max(wide, high), high * 30 / max(wide, high))
    _legends_beside(figure)
    figure.savefig(os.path.join(folder, "plot.png"), bbox_inches="tight", pad_inches=0.12, facecolor="white",
                   dpi=min(170, PIXELS / max(*figure.get_size_inches(), 1)))
    for ax in figure.axes:
        for layer in ax.collections:
            if len(layer.get_offsets()) > MANY:
                layer.set_rasterized(True)
        for line in ax.lines:
            if len(line.get_xdata(orig=False)) > MANY:
                line.set_rasterized(True)
    for kind in ("svg", "pdf"):
        figure.savefig(os.path.join(folder, f"plot.{kind}"), bbox_inches="tight", pad_inches=0.12,
                       facecolor="white", dpi=300)


def main(folder):
    with open(os.path.join(folder, "job.json"), encoding="utf-8") as f:
        job = json.load(f)
    sys.path[:] = list(dict.fromkeys([*sys.path, *job["paths"]]))

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.font_manager  # noqa: F401 -- reads the list of fonts before the fence is up
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    for name in ("scipy.stats", "scipy.cluster.hierarchy", "scipy.spatial", "scipy.ndimage", "scipy.interpolate",
                 "matplotlib.backends.backend_svg", "matplotlib.backends.backend_pdf", "PIL.PngImagePlugin"):
        try:
            __import__(name)
        except ImportError:
            pass
    if "seaborn" in job["code"]:
        try:
            import seaborn  # noqa: F401
        except ImportError:
            pass
    cells = pd.read_pickle(os.path.join(folder, "cells.pkl"))
    tables = pd.read_pickle(os.path.join(folder, "tables.pkl"))
    style(plt)
    modules = frozenset(job["modules"])
    true_import = builtins.__import__

    def guarded(name, globals=None, locals=None, fromlist=(), level=0):
        if level or name.split(".")[0] not in modules:
            raise ImportError(f"the code of a plot imports {', '.join(sorted(modules))}; not {name}")
        return true_import(name, globals, locals, fromlist, level)

    printed = io.StringIO()

    def say(*values, sep=" ", end="\n", **_rest):
        if printed.tell() < PRINTED:
            printed.write(str(sep).join(str(v) for v in values) + str(end))

    given = {name: getattr(builtins, name) for name in job["builtins"] if hasattr(builtins, name)}
    given.update({"__import__": guarded, "print": say, "True": True, "False": False, "None": None})
    names = list(cells.columns)
    space = {"__builtins__": given, "__name__": "plot", "cells": cells, "tables": tables, "colors": job["colors"],
             "markers": job["markers"], "unit": job["unit"], "plt": plt, "np": np, "pd": pd}
    out = {}
    code = compile(job["code"], "<plot>", "exec")
    fence(folder)
    try:
        exec(code, space)  # noqa: S102 -- read by plotstep.check, behind the fence
        figure = drawn(space, plt)
        if figure is None:
            raise ValueError("nothing was drawn: draw with plt, or leave the figure as fig")
        out["numbers"] = rows_of(space.get("numbers"), pd)
        keep(figure, folder)
    except BaseException as problem:  # noqa: BLE001 -- said on the step, with its line
        line = line_of(problem)
        out = {"error": (f"Line {line}: " if line else "") + words(problem, names)}
    out["printed"] = printed.getvalue()[:PRINTED]
    with open(os.path.join(folder, "made.json"), "w", encoding="utf-8") as f:
        json.dump(out, f)


if __name__ == "__main__":
    main(sys.argv[1])
