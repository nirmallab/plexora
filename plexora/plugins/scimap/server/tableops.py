"""The notebook's table operations: what has to run where a project's cell table is.

A data node imports a plugin's `tableops` module and nothing else of it, so
this module imports nothing of the notebook's own and nothing of SCIMAP Pro.
The notebook works on its own copy of a table (Prepare's working file); for a
table held by a data node, that copy is made from the bytes these send:

- `scimap.source_info`: the table file's name, size and modification time, so
  a copy already fetched is known to be current without moving a byte;
- `scimap.source`: the file itself, a block at a time, or a store folder
  (`.zarr`, a run folder) as one tar stream.

Both read only. They run on the primary too, against a local table, which is
what the tests drive.
"""

from __future__ import annotations

import os
import tarfile

from plexora.api import table_operation, table_stream

#: Bytes per block sent.
CHUNK = 4 << 20


def _path(dataset) -> str:
    source = getattr(dataset.table, "source", None)
    path = getattr(source, "path", "") or ""
    if not path or not os.path.exists(path):
        raise FileNotFoundError("The table's file is not on this machine.")
    return path


def _size(path) -> int:
    if not os.path.isdir(path):
        return os.path.getsize(path)
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


def _mtime(path) -> int:
    if not os.path.isdir(path):
        return os.stat(path).st_mtime_ns
    latest = os.stat(path).st_mtime_ns
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                latest = max(latest, os.stat(os.path.join(root, name)).st_mtime_ns)
            except OSError:
                continue
    return latest


@table_operation("scimap.source_info")
def source_info(dataset, payload):
    """`{name, kind, size, mtime}` of the table's file (or folder)."""
    path = _path(dataset)
    return {"name": os.path.basename(os.path.normpath(path)), "kind": "folder" if os.path.isdir(path) else "file",
            "size": int(_size(path)), "mtime": int(_mtime(path))}


class _Sink:
    """A file object for `tarfile` that hands back what was written to it."""

    def __init__(self):
        self.parts = []

    def write(self, data):
        self.parts.append(bytes(data))
        return len(data)

    def take(self):
        out, self.parts = b"".join(self.parts), []
        return out


@table_stream("scimap.source")
def source(dataset, payload):
    """The table's bytes: a file as it is, a folder as an uncompressed tar."""
    path = _path(dataset)
    if not os.path.isdir(path):
        with open(path, "rb") as handle:
            while True:
                block = handle.read(CHUNK)
                if not block:
                    return
                yield block
    sink = _Sink()
    base = os.path.basename(os.path.normpath(path))
    with tarfile.open(fileobj=sink, mode="w|") as archive:
        for root, dirs, files in os.walk(path):
            dirs.sort()
            for name in sorted(files):
                full = os.path.join(root, name)
                archive.add(full, arcname=os.path.join(base, os.path.relpath(full, path)), recursive=False)
                if sum(len(p) for p in sink.parts) >= CHUNK:
                    yield sink.take()
    rest = sink.take()
    if rest:
        yield rest
