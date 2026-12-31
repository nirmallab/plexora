"""Each workspace's folder on disk: what its work produced, and what the work needed.

    <the person's workspace folders>/<workspace>/
        results/    what the work produced and the person keeps: figures,
                    tables, AnnData objects, scripts
        system/     what can be made again: downloads, command logs, caches

A workspace's folder is chosen when it is made (`define`): under the person's
root (`ROOT_PREFERENCE`, ~/Biocognia unless they change it), named after the
workspace. Its path is kept in the workspace's own directory (`RECORD`), so
the record goes when the workspace does and the folder stays until the person
says otherwise. The person may move it
(`WorkspaceFolder.move`): new files go to the new folder, and what is already
in the old one stays there.

An environment the work makes stays where its own tool keeps them -- conda's
by name in conda's `envs` folder, a venv in ~/.virtualenvs -- where `conda
activate`, editors and Jupyter find it, and out of a folder that may sync to
the cloud. The record lists each one the work made (`track`), so deleting the
workspace can delete them with `system/`.

Who uses it: this computer's tools (computer.py) start a conversation's shell
in it, keep their logs under `system/` and record the environments they make;
the in-process provider is told where its results go when it can be
(`use_folder`, compose.py); and deleting a workspace asks about each part
(workspaces.py).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("plexora.intelligence.folders")

#: In a workspace's own directory: where its folder is.
RECORD = "biocognia-folder.json"
#: The person's preference: where a new workspace's folder is made.
ROOT_PREFERENCE = "results_root"
DEFAULT_ROOT = "~/Biocognia"
#: The parts of a workspace's folder, in the order the page shows them: `(label, what it holds)`.
PARTS = {
    "results": ("Results", "figures, tables, AnnData objects and scripts the work produced"),
    "system": ("System files", "downloads, command logs and caches, and the environments the work made, which "
                               "can all be made again"),
}
#: Whether deleting the workspace ticks each part to go with it.
DELETED_BY_DEFAULT = {"results": False, "system": True}
#: How long sizing one part may take before it says "more than".
SIZE_S = 1.5
#: Folders that sync to the cloud: thousands of small files in an environment do not belong there.
_SYNCED = re.compile(r"Dropbox|OneDrive|Google Drive|GoogleDrive|Box Sync|Library/Mobile Documents|"
                     r"Library/CloudStorage|iCloud", re.IGNORECASE)


def default_root(preferences: dict | None = None) -> Path:
    """Where a new workspace's folder is made: the person's choice, else ~/Biocognia."""
    chosen = (preferences or {}).get(ROOT_PREFERENCE)
    return Path(chosen if isinstance(chosen, str) and chosen.strip() else DEFAULT_ROOT).expanduser()


def preference_entry() -> dict:
    """The preference the page shows for `ROOT_PREFERENCE` (spatialagents' `folder` type)."""
    return {"type": "folder", "default": str(Path(DEFAULT_ROOT).expanduser()), "label": "Workspace folders",
            "help": "Where a new workspace's folder is made: its results, and the environments and downloads "
                    "its work needs."}


def name_for(title: str, fallback: str) -> str:
    """A folder name from a workspace's title: letters, digits, `-`, `_` and `.`, at most 60 characters."""
    name = re.sub(r"[^\w.-]+", "-", str(title or "")).strip("-.")[:60].strip("-.")
    return name or re.sub(r"[^\w.-]+", "-", str(fallback or "workspace")).strip("-.") or "workspace"


def _fresh(base: Path, name: str) -> Path:
    """`base/name`, or `base/name-2` and on: one that is not there yet, or is empty."""
    found, n = base / name, 1
    while found.exists() and (not found.is_dir() or any(found.iterdir())):
        n += 1
        found = base / f"{name}-{n}"
    return found


def title_of(root) -> str:
    """The title a workspace's record gives it (spatialagents' store), or ""."""
    try:
        found = json.loads((Path(root) / "workspace" / "workspace.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return ""
    return str(found.get("title") or "") if isinstance(found, dict) else ""


def synced(path: Path) -> bool:
    """Whether `path` lies in a folder a cloud service syncs."""
    return bool(_SYNCED.search(str(path)))


def kind_of(path) -> str | None:
    """"conda" or "venv" when `path` is a Python environment, else None."""
    path = Path(path)
    if (path / "conda-meta").is_dir():
        return "conda"
    return "venv" if (path / "pyvenv.cfg").is_file() else None


#: Read-modify-write of a record, one at a time in this process.
_record_lock = threading.Lock()


class WorkspaceFolder:
    """The folder of the workspace whose own directory is `root`.

    Its path is read from the record each time (a move from the page reaches
    every conversation at once); `listen` hears each move."""

    def __init__(self, root):
        self.root = Path(root)
        self._listeners: dict = {}

    # -- where it is -----------------------------------------------------------------------

    def _record(self) -> dict:
        try:
            found = json.loads((self.root / RECORD).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}

    def defined(self) -> bool:
        return bool(self._record().get("path"))

    @property
    def path(self) -> Path | None:
        found = self._record().get("path")
        return Path(found) if isinstance(found, str) and found else None

    def part(self, part: str) -> Path | None:
        return self.path / part if self.path is not None else None

    @property
    def results(self) -> Path | None:
        return self.part("results")

    @property
    def system(self) -> Path | None:
        return self.part("system")

    def ensure(self) -> Path | None:
        """The folder, made with its parts when they are not there (the person may have removed them)."""
        path = self.path
        if path is None:
            return None
        for part in PARTS:
            (path / part).mkdir(parents=True, exist_ok=True)
        return path

    # -- choosing it --------------------------------------------------------------------------

    def define(self, title: str = "", *, base: Path | None = None) -> Path:
        """Choose the folder, when none is chosen yet: under `base`, named after
        `title` (else the workspace's directory name). Made at once, so the
        person can find it before anything is written there."""
        if self.defined():
            return self.ensure()
        base = Path(base or default_root()).expanduser()
        found = _fresh(base, name_for(title, self.root.name))
        self._save(path=str(found), chosen_at=time.time())
        return self.ensure()

    def move(self, path) -> Path:
        """Use `path` from now on; what is in the old folder stays there."""
        from .computer import protected

        chosen = Path(str(path or "").strip()).expanduser()
        if not str(path or "").strip() or not chosen.is_absolute():
            raise ValueError("give the folder as a full path")
        chosen = chosen.resolve()
        if chosen.exists() and not chosen.is_dir():
            raise ValueError(f"{chosen} is a file, not a folder")
        if protected(chosen) or chosen == Path.home().resolve() or chosen == Path(chosen.anchor):
            raise ValueError(f"{chosen} is not a folder a workspace's files may go in: choose one of its own")
        self._save(path=str(chosen), chosen_at=time.time())
        self.ensure()
        for listener in list(self._listeners.values()):
            try:
                listener(self)
            except Exception:                 # noqa: BLE001 -- the move is made; a listener's trouble is its own
                log.exception("a listener did not hear the folder move")
        return chosen

    def _save(self, change=None, **fields) -> None:
        """The record with `fields` set, or as `change(record)` returns it."""
        with _record_lock:
            record = self._record()
            record = change(record) if change is not None else {**record, **fields}
            self.root.mkdir(parents=True, exist_ok=True)
            staging = self.root / f"{RECORD}.{os.getpid()}.{threading.get_ident()}.tmp"
            staging.write_text(json.dumps(record, indent=1), encoding="utf-8")
            staging.replace(self.root / RECORD)

    # -- the environments its work made -----------------------------------------------------------

    def track(self, path, kind: str) -> None:
        """Remember an environment the work made at `path`, wherever it is."""
        path = str(Path(path))

        def added(record):
            made = [entry for entry in record.get("environments") or []
                    if isinstance(entry, dict) and entry.get("path") != path]
            return {**record, "environments": [*made, {"path": path, "kind": kind, "made_at": time.time()}]}

        self._save(added)

    def environments(self) -> list:
        """The environments the work made that are still there: `[{"name", "path", "kind"}]`."""
        found = []
        for entry in self._record().get("environments") or []:
            path = Path(str(entry.get("path") or "")) if isinstance(entry, dict) else None
            kind = kind_of(path) if path is not None and path.is_absolute() else None
            if kind:
                found.append({"name": path.name, "path": str(path), "kind": kind})
        return found

    def listen(self, listener, *, key: str = "") -> None:
        """`listener(folder)` is called after each move; a later one under the same `key` replaces it."""
        self._listeners[key] = listener

    # -- what the page is shown -----------------------------------------------------------------

    def describe(self, *, base: Path | None = None) -> dict:
        """The folder for the page (spatialagents' `folder`): its path, its
        parts, where new workspaces' folders go, and a note when it syncs."""
        path = self.path
        parts = [{"id": part, "label": label, "what": what, "path": str(path / part) if path else ""}
                 for part, (label, what) in PARTS.items()]
        note = None
        if path is not None and synced(path):
            note = "This folder syncs to the cloud: large downloads and results in it will sync too."
        return {"path": str(path) if path else "", "parts": parts, "root": str(base or default_root()),
                "note": note}

    def also(self) -> list:
        """What deleting the workspace may also delete (spatialagents' removal
        `also`): each part that is there, with its size as far as it could be
        counted."""
        path = self.path
        found = []
        for part, (label, what) in PARTS.items():
            where = path / part if path is not None else None
            there = where is not None and where.is_dir() and not where.is_symlink()
            # The environments the work made go with system/, wherever they are.
            made = [env for env in self.environments() if not (there and _inside(Path(env["path"]), where))] \
                if part == "system" else []
            if not there and not made:
                continue
            size, more = size_of(where) if there else (0, False)
            for env in made:
                counted, cut = size_of(Path(env["path"]))
                size, more = size + counted, more or cut
            entry = {"id": part, "label": label, "what": what, "path": str(where), "bytes": size, "more": more,
                     "default": DELETED_BY_DEFAULT[part]}
            if made:
                entry["what"] = f"{what} -- " + ", ".join(f"{env['name']} ({env['kind']})" for env in made)
                entry["environments"] = [env["path"] for env in made]
            found.append(entry)
        return found



def checked_parts(parts) -> list:
    """`parts` as a list of part names, each one of `PARTS`; ValueError otherwise."""
    if parts is None:
        return []
    if not isinstance(parts, (list, tuple)) or not all(isinstance(part, str) for part in parts):
        raise ValueError("the parts to delete are a list of names")
    unknown = sorted(set(parts) - set(PARTS))
    if unknown:
        raise ValueError(f"{unknown} are not parts of a workspace's folder; known: {list(PARTS)}")
    return list(dict.fromkeys(parts))


def remove(path, parts, environments=()) -> list:
    """Delete the chosen parts of the folder at `path`, then the folder when
    nothing else is left in it; with `system/`, the `environments` the work
    made too. The paths removed. A part is only ever `results/` or `system/`
    of the folder, never the folder above them."""
    parts = checked_parts(parts)
    removed = []
    if "system" in parts:
        for env in environments:
            where = Path(env["path"] if isinstance(env, dict) else env)
            if _removable(where):
                shutil.rmtree(where, onexc=_writable_then_retry)
                removed.append(str(where))
    if not path:
        return removed
    path = Path(path)
    for part in parts:
        where = path / part
        if where.is_symlink():
            where.unlink()
        elif where.is_dir():
            shutil.rmtree(where, onexc=_writable_then_retry)
        else:
            continue
        removed.append(str(where))
    try:
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
            removed.append(str(path))
    except OSError:
        pass
    return removed


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


def _removable(env: Path) -> bool:
    """Whether `env` is still an environment that may go: never a conda
    installation's base, the Python this app runs in, or the home folder."""
    if env.is_symlink() or kind_of(env) is None or (env / "condabin").exists():
        return False
    resolved = env.resolve()
    own = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), Path.home().resolve()}
    return resolved not in own and len(resolved.parts) > 2


def _writable_then_retry(function, path, _problem) -> None:
    """A read-only file in an environment (conda makes some) is made writable and removed."""
    os.chmod(path, 0o700)
    function(path)


def size_of(folder: Path, budget_s: float = SIZE_S) -> tuple:
    """`(bytes, more)`: the size of what is under `folder`, links not followed,
    counted for at most `budget_s` (`more` when it stopped short)."""
    deadline = time.monotonic() + budget_s
    total, stack = 0, [folder]
    while stack:
        if time.monotonic() > deadline:
            return total, True
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total, False


#: One `WorkspaceFolder` per workspace directory in this process, so a move reaches its listeners.
_known: dict = {}
_known_lock = threading.Lock()


def of(root) -> WorkspaceFolder | None:
    """The folder of the workspace whose own directory is `root` (None without one)."""
    if not root:
        return None
    key = str(Path(root).resolve())
    with _known_lock:
        found = _known.get(key)
        if found is None:
            found = _known[key] = WorkspaceFolder(root)
        return found


def forget(root) -> None:
    """Let go of a deleted workspace's folder (and whoever listened to it)."""
    if root:
        with _known_lock:
            _known.pop(str(Path(root).resolve()), None)
