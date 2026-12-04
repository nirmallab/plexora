"""A cell table held by a data node, fetched to this computer for the notebook.

The notebook reads its tables by path, on this machine, with this machine's
SCIMAP Pro. A project whose table a data node holds is therefore prepared from
a copy: Prepare asks the node what its file is now (`scimap.source_info`) and
fetches it (`scimap.source`, tableops.py) into the notebook's results folder,
under `sources/<project>/`, unless the copy there is that file already. The
images stay on the node; only the cell table moves.

Where each copy is, and what the node's file was when it was fetched, is kept
in `sources.json` beside the notebook index, so `context.table_of` reads a
fetched project from its copy wherever it is asked.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tarfile
import threading
import time
from pathlib import Path

_lock = threading.Lock()


def _registry_path() -> Path:
    from plexora.plugins.scimap.server import store

    return store.root() / "sources.json"


def _read() -> dict:
    try:
        return json.loads(_registry_path().read_text())
    except (OSError, ValueError):
        return {}


def _write(entries) -> None:
    path = _registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(entries, indent=1, sort_keys=True))
    os.replace(tmp, path)


def copy_of(project) -> dict | None:
    """The fetched copy of a project's table, when it is still on disk:
    `{path, node, name, size, mtime, fetched_at}`."""
    entry = _read().get(str(project))
    if entry and entry.get("path") and os.path.exists(entry["path"]):
        return entry
    return None


def node_of(project) -> str | None:
    """The data node that holds a project's table."""
    try:
        from plexora.server.models.project import Project

        binding = Project.find(project).resources.get("table")
    except Exception:  # noqa: BLE001 -- no record: no node
        return None
    return getattr(binding, "node", None) if binding is not None else None


def _slug(text) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(text)).strip("_")[:60] or "table"


def current(project) -> dict:
    """What the node's file is now (`scimap.source_info`)."""
    from plexora import api

    from plexora.plugins.scimap.server.adapter import RunError

    try:
        return api.project_data(project).table.run("scimap.source_info", {})
    except Exception as exc:  # noqa: BLE001 -- said plainly, with the way forward
        text = str(exc)
        if "no table operation named" in text or "scimap.source_info" in text:
            raise RunError("not_available", f"Update Plexora on the data node {node_of(project) or ''} and "
                           "restart it: it cannot send the cell table yet.".replace("  ", " ")) from exc
        raise RunError("unavailable", f"The data node holding {project}'s table did not answer: {text}") from exc


def local_copy(project, folder, say=None) -> dict:
    """The project's table on this computer: the copy already fetched when the
    node's file has not changed since, else fetched now. Returns the registry
    entry."""
    say = say or (lambda message: None)
    info = current(project)
    entry = copy_of(project)
    if entry and entry.get("size") == info.get("size") and entry.get("mtime") == info.get("mtime") \
            and entry.get("name") == info.get("name"):
        return entry
    target_dir = Path(folder) / "sources" / _slug(project)
    target_dir.mkdir(parents=True, exist_ok=True)
    name = info.get("name") or "table"
    target = target_dir / name
    partial = target_dir / (name + ".part")
    node = node_of(project) or "the data node"
    total = int(info.get("size") or 0)
    say(f"Fetching {project}'s cell table from {node}")
    from plexora import api

    stream = api.project_data(project).table.stream("scimap.source", {})
    received, last = 0, 0.0
    if info.get("kind") == "folder":
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        reader = _StreamReader(stream, lambda n: None)
        with tarfile.open(fileobj=reader, mode="r|") as archive:
            for member in archive:
                parts = Path(member.name).parts[1:]
                if not parts or ".." in parts or member.issym() or member.islnk():
                    continue
                out = partial.joinpath(*parts)
                if member.isdir():
                    out.mkdir(parents=True, exist_ok=True)
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                handle = archive.extractfile(member)
                with open(out, "wb") as sink:
                    shutil.copyfileobj(handle, sink, 1 << 20)
                received = reader.count
                if time.time() - last > 1:
                    last = time.time()
                    say(f"Fetching {project}'s cell table from {node}: {_mb(received)} of {_mb(total)}")
        shutil.rmtree(target, ignore_errors=True)
        os.replace(partial, target)
    else:
        with open(partial, "wb") as sink:
            for block in stream:
                sink.write(block)
                received += len(block)
                if time.time() - last > 1:
                    last = time.time()
                    say(f"Fetching {project}'s cell table from {node}: {_mb(received)} of {_mb(total)}")
        if total and received != total:
            partial.unlink(missing_ok=True)
            from plexora.plugins.scimap.server.adapter import RunError

            raise RunError("unavailable", f"The cell table from {node} arrived incomplete "
                           f"({_mb(received)} of {_mb(total)}); prepare again.")
        os.replace(partial, target)
    entry = {"path": str(target), "node": node, "name": name, "size": info.get("size"),
             "mtime": info.get("mtime"), "kind": info.get("kind"), "fetched_at": time.time()}
    with _lock:
        entries = _read()
        entries[str(project)] = entry
        _write(entries)
    return entry


def _mb(n) -> str:
    return f"{(n or 0) / 1e6:,.0f} MB" if (n or 0) >= 1e6 else f"{(n or 0) / 1e3:,.0f} kB"


class _StreamReader:
    """Chunks from an iterator, read as a file (`tarfile`'s stream mode)."""

    def __init__(self, chunks, progress):
        self._chunks = iter(chunks)
        self._buffer = b""
        self.count = 0
        self._progress = progress

    def read(self, size=-1):
        while size < 0 or len(self._buffer) < size:
            try:
                block = next(self._chunks)
            except StopIteration:
                break
            self._buffer += block
            self.count += len(block)
        if size < 0:
            out, self._buffer = self._buffer, b""
        else:
            out, self._buffer = self._buffer[:size], self._buffer[size:]
        return out
