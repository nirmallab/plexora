"""What the notebook page reads about its working file, kept on disk beside the notebook.

A notebook opens with three readings of its working file: `working.describe` (its columns, keys and
matrices), SCIMAP Pro's reading of the data (`modes.advice`: `catalog.datafacts.roadmap` and `catalog.datafacts.recipe`, seconds
on a large file) and the cells' spacing (`datacard._spacing`). Each is kept in memory for as long as the
server runs; kept here as well, the first open after a restart answers from disk instead of reading the
file again.

One JSON file per reading in `<notebook>/cache/open/`, holding the reading and the key it was made under:
the file's real path, modification time (ns) and size, whatever else the reading depends on, and the
releases that made it (this module's format, the plugin, Plexora and SCIMAP Pro). A key that differs is a
miss, so a write to the file -- by a step, or outside Plexora -- or an upgrade reads it again. Nothing here
is needed: a folder that cannot be written, or a file that cannot be read, is a miss.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from pathlib import Path

#: Bumped when what a reading holds changes shape, so an older copy is never served.
FORMAT = 1
SUBDIR = ("cache", "open")

_lock = threading.Lock()
#: `(folder, name) -> key` already on disk (or found unkeepable), so a reading served from memory is written
#: once, not per view.
_written: dict = {}
_releases: list = []


def folder(notebook_id) -> Path | None:
    """Where a notebook keeps its readings; None for a document outside the store (no folder of its own)."""
    if not notebook_id:
        return None
    from plexora.plugins.scimap.server import store

    try:
        if not store.valid_id(notebook_id):
            return None
        base = store.notebook_dir(notebook_id)
        return base.joinpath(*SUBDIR) if base.is_dir() else None
    except Exception:  # noqa: BLE001 -- nothing is kept, everything is read
        return None


def file_key(path) -> list | None:
    """`[real path, mtime_ns, size]` of a file, or None when it cannot be seen."""
    if not path:
        return None
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return [os.path.realpath(str(path)), int(stat.st_mtime_ns), int(stat.st_size)]


def releases() -> list:
    """The releases a reading depends on: this format, the plugin, Plexora and SCIMAP Pro."""
    if not _releases:
        found = [FORMAT]
        try:
            from plexora.plugins.scimap import VERSION

            found.append(VERSION)
        except Exception:  # noqa: BLE001
            found.append(None)
        try:
            from importlib.metadata import version

            found.append(version("plexora"))
        except Exception:  # noqa: BLE001
            found.append(None)
        try:
            from plexora.plugins.scimap.server import install

            found.append(install.probe().get("version"))
        except Exception:  # noqa: BLE001
            found.append(None)
        _releases[:] = found
    return list(_releases)


def _file(where, name) -> Path:
    digest = hashlib.sha1(str(name).encode("utf-8")).hexdigest()[:16]
    stem = "".join(ch if ch.isalnum() else "_" for ch in str(name).split(":", 1)[0])[:24]
    return Path(where) / f"{stem}-{digest}.json"


def _full(key) -> list:
    return [releases(), key]


def load(where, name, key):
    """The reading kept under `name` when it was made under `key`, else None."""
    if where is None or key is None:
        return None
    try:
        with open(_file(where, name), encoding="utf-8") as handle:
            kept = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(kept, dict) or kept.get("key") != json.loads(json.dumps(_full(key), default=str)):
        return None
    with _lock:
        _written[(str(where), str(name))] = kept["key"]
    return kept.get("value")


def save(where, name, key, value) -> bool:
    """Keep `value` under `name` and `key`. Only a value JSON gives back as it is (no tuples, no numpy) is
    kept; anything else, or a folder that cannot be written, is left unkept."""
    if where is None or key is None:
        return False
    try:
        full = json.loads(json.dumps(_full(key), default=str))
    except (TypeError, ValueError):
        return False
    with _lock:
        if _written.get((str(where), str(name))) == full:
            return True
    try:
        text = json.dumps({"key": full, "value": value}, allow_nan=True)
        keepable = _same(json.loads(text)["value"], value)
    except (TypeError, ValueError):
        keepable = False
    if not keepable:
        with _lock:  # not tried again until the key moves
            _written[(str(where), str(name))] = full
        return False
    target = _file(where, name)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.stem}.{os.getpid()}.{threading.get_ident()}.part")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        return False
    with _lock:
        if len(_written) > 512:
            _written.clear()
        _written[(str(where), str(name))] = full
    return True


def _same(a, b) -> bool:
    """`a == b` with NaN equal to itself and a list never equal to a tuple."""
    if isinstance(a, float) and isinstance(b, float):
        return a == b or (math.isnan(a) and math.isnan(b))
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b
