"""A wait for another thread, made while this one holds h5py's lock.

h5py runs every call under one process-wide lock, and frees every object of
its own under it too. Reading a remote .ims, HDF5 calls back into Python for
the file's bytes (`ims._HeldReads`), and the bytes come from zarr's IO loop:
the calling thread waits for that thread while holding the lock.

If the garbage collector then runs on the loop's thread (or on a worker the
loop handed a cache read to) and the garbage holds an h5py object -- a failed
read leaves some, in the frames of its traceback -- freeing it waits for the
lock. The loop never answers, the reader never lets go, and every h5py call in
the process waits behind them, for good. It took a collection of an older
generation landing inside one fetch, so it showed as a test that hung about
once in a full run of the suite (2027-01-01) and passed alone.

Inside `held()`:

- the collector does not start on its own, in any thread. What it would have
  freed is freed by the first collection after the wait, on a thread that is
  not being waited for;
- `limit()` is how long the wait may last. Nothing above stops a collection
  that was already under way on the loop's thread when the reader took the
  lock, or one somebody asks for by name; after `LIMIT_S` the read fails, the
  reader leaves HDF5 and the lock, and whoever was stuck behind it goes on --
  the fetch included, so the next read of the same bytes finds them cached.

The website's Python has one thread: nobody to wait for, and nothing here
applies.
"""

from __future__ import annotations

import contextlib
import gc
import sys
import threading

#: Longer than a fetch can take to fail by itself: a connection that goes
#: quiet is dropped after 90 s and tried three times (remote_store).
LIMIT_S = 300.0

_THREADS = sys.platform != "emscripten"
_state = threading.local()
_lock = threading.Lock()
_waiting = 0
_resume = False


@contextlib.contextmanager
def held():
    """No automatic collection anywhere for the duration; nests, and several
    threads may be inside at once."""
    global _waiting, _resume
    if not _THREADS:
        yield
        return
    with _lock:
        if _waiting == 0:
            _resume = gc.isenabled()
            gc.disable()
        _waiting += 1
    _state.depth = getattr(_state, "depth", 0) + 1
    try:
        yield
    finally:
        _state.depth -= 1
        with _lock:
            _waiting -= 1
            if _waiting == 0 and _resume:
                gc.enable()


def waiting() -> int:
    """How many threads are inside `held()` now."""
    return _waiting


def limit():
    """Seconds this thread may wait for another, or None outside `held()`."""
    return LIMIT_S if getattr(_state, "depth", 0) > 0 else None
