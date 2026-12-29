"""Start Plexora's Python in the website's worker.

`workers/pythonWorker.js` loads Pyodide and the base packages, mounts the
user's files and the project store, and then calls `start` here once. Every
part that talks to the page is handed in as a function -- JavaScript functions
arrive as callables -- so the same boot runs under CPython in the tests
(tests/test_boot.py) with Python functions in their place:

- `post(message)`: a dict to the page (job records, conversation events,
  wakeups);
- `cancelled(job_id)`: the page's cancel flags (shared memory);
- `idle(seconds)`: let time pass while the page is served;
- `waiting()`: whether a request is waiting to be served;
- `columns(spec)`: a picked table's frame, its columns parsed by the page
  (plexora/browser/columns.py);
- `ask(kind, args)`: a question only the page can answer -- a picked image's
  full-resolution maximum (providers/browser.py `page_window`), the AI token
  the page exchanged against its licence (browser/licence.py), magic
  select's model run (plexora/browser/sam_page.py) -- or None. numpy arrays
  at the top level of `args` cross as `{dtype, shape, data}`;
- `wait_on(promise)`: wait for a promise (the network) while the page is
  served;
- `deliver(source, staged)`: a picked file Python wrote, as a staged copy,
  handed to the page to save over the original (server/utils/
  source_writes.py; the worker's `plexoraSourceWrite`);
- `read_ahead(path, pieces)`: pieces of `read_piece` bytes of a picked file,
  by index, read at once and held for the reads that follow (the worker's
  `blockReads`): how many it read, negative for a file that is not a pick or
  where Python cannot wait on the reads (plexora/browser/tiff_ahead.py).

What it does, in order: the environment the app reads at build; the
`imagecodecs` stand-in, before anything imports tifffile, and a picked TIFF's
directories read ahead of tifffile's walk; the standard
library's urllib over the page's `fetch` (plexora/browser/fetch.py: streamed,
with urllib's errors); cooperative work, spatialagents' threads and sleeps
through it (plexora/browser/agents.py) and conversations' events to the page;
the wakeup, the column source and the page's answers (magic select's model
among them); and the app itself, built once.

Nothing here monkeypatches Plexora: every substitution the first proof needed
(P9's eight) is now a seam in the product, and each remaining one is a
function named here with a test that removes it when it is no longer needed.
"""

from __future__ import annotations

import asyncio
import os
import time


#: What the website's Python may keep, set through the variables each module
#: already reads, so the desktop is untouched. The worker's WebAssembly memory
#: stops at 4 GiB and an allocation that fails there ends Pyodide for good, and
#: the files under /data are held in the same tab's memory
#: (workers/storeSync.js). Budgets sized for a desktop -- an eighth of the
#: machine for decoded chunks, 96 MB of HDF5 cache per open dataset, a copy of
#: a stack under /data -- add up past that on a large stack (a 349 GB,
#: 70-channel .ims ended the website's Python on 2026-11-11). Smaller caches
#: cost re-reads, never a wrong answer. The remote chunk cache is not here: on
#: the website it is kept in the site's storage, not in memory
#: (plexora/browser/cachefiles.py).
WEBSITE_LIMITS = {
    # Decoded chunks of z-stacks (server/volume/chunk_cache.py; an eighth of
    # the machine, up to 8 GB).
    "PLEXORA_CHUNK_CACHE_MB": "256",
    # Whole 3-D levels kept for the next asker (server/volume/serve.py;
    # 512 MB).
    "PLEXORA_LEVEL_CACHE_MB": "128",
    # HDF5's decoded chunks per open .ims dataset, six open at most
    # (server/volume/sources/ims.py; 96 MB each).
    "PLEXORA_IMS_CHUNK_CACHE_MB": "24",
    # No z-chunked copy of a stack (server/volume/bricks.py): its coarse
    # levels alone are up to 256 MB a channel, and the cache of finer ones
    # 4 GB, all of it written under /data. Reads across planes go to the
    # stack itself instead: slower, the same pixels.
    "PLEXORA_VOLUME_BRICKS": "0",
}


#: The website's config folder (`XDG_CONFIG_HOME`), at the top of its data root.
CONFIG_DIRNAME = ".config"


def environment(origin: str, *, base_url: str = "", data_root: str = "/data",
                licence_dir: str = "/bioc", telemetry: dict | None = None) -> None:
    """What the app reads from the environment as it builds (create_app) and
    as it runs: where projects live, where the licence the page verified is,
    that the page's own origin may write, the path the site is served under
    (`base_url`: "" at a site's root; `/rnode/<host>/<port>/app` when a node
    serves the app behind a portal), which every page's links carry, and
    telemetry's endpoint and Do Not Track (`telemetry`: `{endpoint, dnt}`
    from the page, plexora/browser/telemetry.py; None or no endpoint: off)."""
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    endpoint = str(telemetry.get("endpoint") or "").strip()
    os.environ.update({
        "PLEXORA_BASE_URL": base_url or "",
        "PLEXORA_DATA_PATH": data_root,
        "PLEXORA_ALLOWED_ORIGINS": origin,
        # The page's own address, which its connections to servers are
        # reached at (server/models/web_remote.py).
        "PLEXORA_SITE_ORIGIN": origin,
        "PLEXORA_WORK": "cooperative",
        "PLEXORA_BACKEND": "browser",
        "PLEXORA_NO_NUMBA": "1",
        "BIOCOGNIA_DIR": licence_dir,
        "BIOCOGNIA_NO_HEARTBEAT": "1",
        # No library beside /data until the page mounts one (`set_libraries`):
        # unset, paths would look for Documents/Plexora and the workspaces
        # added in a settings file inside the worker's own filesystem.
        "PLEXORA_LIBRARY_PATH": "",
        # The settings file (paths.settings_path, platformdirs' config dir)
        # inside the store the page keeps, not in the worker's memory, where
        # every reload and every release lost it: the explorer's layout, the
        # 3-D viewer's choices, a notice dismissed. Kept in this browser's own
        # storage even when the store is a folder the desktop app shares
        # (workers/storeSync.js `OWN` ".config"): the desktop has its own.
        "XDG_CONFIG_HOME": f"{data_root.rstrip('/')}/{CONFIG_DIRNAME}",
        **WEBSITE_LIMITS,
    })
    for name in ("PLEXORA_SHARED_PATH", "PLEXORA_AUTH_TOKEN", "PLEXORA_TRUSTED_HOSTS",
                 "PLEXORA_PLUGINS", "PLEXORA_TELEMETRY", "PLEXORA_TELEMETRY_ENDPOINT",
                 "DO_NOT_TRACK"):
        os.environ.pop(name, None)
    if endpoint:
        os.environ["PLEXORA_TELEMETRY_ENDPOINT"] = endpoint
    else:
        # A build that names no endpoint (a test's) sends nothing, as before.
        os.environ["PLEXORA_TELEMETRY"] = "off"
    if telemetry.get("dnt"):
        os.environ["DO_NOT_TRACK"] = "1"


def set_libraries(paths: list[str]) -> list[str]:
    """The extra folders the page has mounted, each at /library/<id> and each
    that folder's `projects/`, named to Python as the user's libraries beside
    /data (`PLEXORA_LIBRARY_PATH`, which `paths.library_root_resolutions`
    reads): their projects are listed and opened in place, and a project can
    be saved into one (`/import/sample`'s `location`). Called again whenever
    the page mounts or lets go of one; the list it is given replaces the last.
    Returns the list in force.

    An empty list means no library rather than none named: the variable is
    set empty, not removed, for the reason `environment` gives."""
    from plexora import paths as plexora_paths

    named = [str(path) for path in (paths or []) if str(path or "").strip()]
    os.environ["PLEXORA_LIBRARY_PATH"] = os.pathsep.join(named)
    # Every cached root, not only the libraries: a project seen in a folder
    # that has gone must not be served from it.
    plexora_paths.reset()
    return named


def codecs() -> bool:
    """The imagecodecs stand-in, when there is no imagecodecs (there never is
    in Pyodide; under CPython there is, and nothing changes). True if
    installed."""
    try:
        import imagecodecs  # noqa: F401
    except ImportError:
        from plexora.browser import imagecodecs_shim

        imagecodecs_shim.install()
        return True
    return False


def tiff_reads(read_ahead=None, piece: int = 64 << 10) -> bool:
    """A picked TIFF's directories read ahead of tifffile's walk, every piece
    a step of it names read at once (plexora/browser/tiff_ahead.py). True if
    installed."""
    if read_ahead is None:
        return False
    from plexora.browser import tiff_ahead

    return tiff_ahead.install(read_ahead, piece)


def http(wait_on=None) -> bool:
    """urllib through the page's `fetch` (plexora/browser/fetch.py), where
    there is no socket: streamed, urllib's errors, and the page served while
    Python waits on the network (`wait_on`). True if installed."""
    from plexora.browser import fetch

    return fetch.install(wait_on)


def buckets() -> bool:
    """`s3://`, `gs://` and `https://` read through the page's `fetch`
    (plexora/browser/buckets.py), where aiohttp, s3fs and gcsfs cannot run.
    True if installed."""
    from plexora.browser import buckets as page_buckets

    return page_buckets.install()


def cache() -> str:
    """The chunk cache of what was read from a bucket or web host, in the
    site's own storage rather than under /data, which the worker holds in
    memory and copies into the project store (plexora/browser/cachefiles.py):
    what it is kept in."""
    from plexora.browser import cachefiles

    return cachefiles.install()


def agents() -> dict:
    """spatialagents' threads and sleeps through `_work` (plexora/browser/
    agents.py): what was replaced."""
    from plexora.browser import agents as page_agents

    return page_agents.install()


def chat_events(post) -> None:
    """Every event a conversation records, sent to the page as it is
    recorded (`{kind: "chat", conversation, event}`): the page answers the
    chat panel's poll from them while the worker runs the turn, and wakes the
    poll it holds for that conversation (services/pythonClient.js)."""
    from plexora.ai.harness import conversations

    if post is None:
        conversations.set_observer(None)
        return
    conversations.set_observer(lambda conversation_id, event: post(
        {"kind": "chat", "conversation": conversation_id, "event": event}))


def native_parquet() -> bool:
    """Whether this polars reads and writes Parquet itself. Pyodide's is
    built without it (no `sink_parquet`, no `new_from_parquet`)."""
    import polars as pl

    return hasattr(type(pl.LazyFrame()._ldf), "sink_parquet")


def parquet(native=None) -> bool:
    """Parquet through pyarrow where polars has none (`native_parquet`).

    Plexora keeps tables beside a project as Parquet -- a z-stack's measured
    objects (volume/objects.py), a surface's object table (surface/store.py),
    QC results -- and the desktop's are the same files, so the format stays.
    pyarrow reads and writes it: its `parquet` stage is fetched the first time
    one is read or written (an import from here loads it, through JSPI), and
    polars, which decided at its own import that pyarrow was absent, is told
    it is not (`_tell_polars`). `scan_parquet` is a real scan and a head read
    reads only its rows: a schema probe (`is_boundary_table`) or a one-row
    read may meet a Xenium boundary table of millions of vertex rows, and
    reading all of it could exhaust the 4 GiB heap. True if patched."""
    import polars as pl

    if native_parquet() if native is None else native:
        return False
    write, read = pl.DataFrame.write_parquet, pl.read_parquet

    def arrow():
        import pyarrow.parquet  # noqa: F401 -- the parquet stage, on first use

        _tell_polars()

    def write_parquet(self, file, *args, **kwargs):
        arrow()
        kwargs["use_pyarrow"] = True
        # Text whose rows were picked out (a filter, a gather, a join) does not
        # know its own size, and handing it to pyarrow panics in 32 bits
        # ("capacity overflow"): written out afresh, it does.
        return write(self.with_columns(pl.col(pl.String) + ""), file, *args, **kwargs)

    def local(source, kwargs, allowed):
        # One file on this file system, asked nothing pyarrow's ParquetFile
        # cannot answer: read in batches. Anything else takes the full read.
        return (isinstance(source, (str, os.PathLike)) and "*" not in os.fspath(source)
                and all(k in allowed for k in kwargs if kwargs[k] is not None)
                and all(isinstance(c, str) for c in kwargs.get("columns") or ()))

    def leading(source, columns, n_rows, predicate=None, batch_size=None):
        # The file's first `n_rows` rows (all if None), batch by batch, then
        # `predicate` on them; reading stops once they are in.
        import pyarrow.parquet as pq

        with pq.ParquetFile(source) as file:
            size = batch_size or (max(n_rows, 1) if n_rows is not None else 65_536)
            for batch in file.iter_batches(batch_size=size, columns=columns):
                frame = pl.from_arrow(batch)
                if n_rows is not None:
                    frame = frame.head(n_rows)
                    n_rows -= frame.height
                yield frame if predicate is None else frame.filter(predicate)
                if n_rows is not None and n_rows <= 0:
                    return

    def schema(source, columns=None):
        # The footer alone, as polars types its columns.
        import pyarrow.parquet as pq

        arrow_schema = pq.read_schema(source)
        if columns is not None:
            import pyarrow as pa

            arrow_schema = pa.schema([arrow_schema.field(c) for c in columns])
        return pl.from_arrow(arrow_schema.empty_table()).schema

    def read_parquet(source, *args, n_rows=None, **kwargs):
        arrow()
        if n_rows is not None and not args and local(source, kwargs, ("columns",)):
            # A head read (a schema probe asks one row) reads only the rows it
            # returns, not the file: a boundary table is millions of vertices.
            columns = kwargs.get("columns")
            frames = list(leading(source, columns, n_rows))
            return (pl.concat(frames) if frames
                    else pl.DataFrame(schema=schema(source, columns)))
        kwargs["use_pyarrow"] = True
        frame = read(source, *args, **kwargs)
        return frame if n_rows is None else frame.head(n_rows)

    def scan_parquet(source, *args, n_rows=None, **kwargs):
        # What a scan takes and a read does not (row-group hints, cloud
        # options), dropped: an eager read has no use for them.
        keep = {k: v for k, v in kwargs.items() if k in ("columns", "storage_options")}
        try:
            from polars.io.plugins import register_io_source
        except ImportError:
            register_io_source = None
        if register_io_source is None or args or not local(source, keep, ("columns",)):
            return read_parquet(source, n_rows=n_rows, **keep).lazy()
        arrow()
        # A real scan: the schema from the footer, and only the columns and
        # leading rows the query asks for are read (`collect_schema()` reads
        # no row, a `select` of two columns reads two).
        limit = n_rows

        def source_batches(with_columns, predicate, n_rows, batch_size):
            if limit is not None:
                n_rows = limit if n_rows is None else min(n_rows, limit)
            yield from leading(source, with_columns, n_rows, predicate, batch_size)

        frame = register_io_source(source_batches, schema=lambda: schema(source))
        return frame if keep.get("columns") is None else frame.select(keep["columns"])

    write_parquet.__doc__, read_parquet.__doc__ = write.__doc__, read.__doc__
    pl.DataFrame.write_parquet = write_parquet
    pl.read_parquet = read_parquet
    pl.scan_parquet = scan_parquet
    return True


class _NoSelector:
    """What `asyncio.BaseEventLoop._run_once` asks of a selector, for a loop
    that watches no file or socket: the wait for the next timer is a sleep."""

    def __init__(self, sleep):
        self._sleep = sleep

    def select(self, timeout=None):
        if timeout is None:
            # Nothing ready and no timer: what the coroutine waits for can only
            # come from outside this loop -- another loop's task, a promise --
            # and nothing outside runs while it blocks. Said, not spun on.
            raise RuntimeError("a coroutine run to completion here waits on something "
                               "only another event loop could finish")
        if timeout:
            self._sleep(timeout)
        return []

    def close(self):
        pass


class SyncLoop(asyncio.BaseEventLoop):
    """An event loop with no I/O of its own, run to completion inside the call
    that needs a coroutine's answer. Pyodide's loop blocks for one only through
    JSPI (`run_until_complete` -> `run_sync`), and Python's selector loop needs a
    socket pair Pyodide has not got; this one needs neither, because what Plexora
    runs this way -- zarr's synchronous API over a store tifffile or the page
    reads -- never waits on a socket."""

    def __init__(self, sleep=time.sleep):
        super().__init__()
        self._selector = _NoSelector(sleep)

    def _process_events(self, event_list):
        pass

    def _write_to_self(self):
        pass

    def run_in_executor(self, executor, func, *args):
        """`func(*args)` here and now, as Pyodide's own loop runs it: the worker
        has no threads, and `asyncio.to_thread` (remote_store's chunk cache
        reads its files through it) would start one ("can't start new
        thread")."""
        future = self.create_future()
        try:
            future.set_result(func(*args))
        except Exception as exc:  # noqa: BLE001 -- the caller's to see
            future.set_exception(exc)
        return future


#: The loop `run_to_completion` keeps: one, so what a library binds to the
#: loop it first ran on (an asyncio.Lock in a store) still works the next time.
_sync_loop = None


def run_to_completion(awaitable, sleep=time.sleep):
    """`awaitable`'s result, on a `SyncLoop`, whatever loop is said to be
    running (Pyodide's always is). A call from inside one (a coroutine on it
    asking again) gets a loop of its own."""
    global _sync_loop
    nested = _sync_loop is not None and _sync_loop.is_running()
    if _sync_loop is None or _sync_loop.is_closed():
        _sync_loop = SyncLoop(sleep)
    loop = SyncLoop(sleep) if nested else _sync_loop
    running = asyncio.events._get_running_loop()
    # A task of the loop said to be running, if this call is inside one: set
    # aside while this loop's own tasks run, since a thread runs one task at a
    # time (Python 3.14 refuses to enter another, and this loop would wait on
    # a task that never started).
    outer = asyncio.current_task(running) if running is not None else None
    if outer is not None:
        asyncio.tasks._leave_task(running, outer)
    asyncio.events._set_running_loop(None)
    try:
        return loop.run_until_complete(awaitable)
    finally:
        asyncio.events._set_running_loop(running)
        if outer is not None:
            asyncio.tasks._enter_task(running, outer)
        if nested:
            loop.close()


def blocking_loop(sleep=time.sleep, jspi: bool = False) -> bool:
    """Pyodide's `run_until_complete` -- what zarr's synchronous API calls,
    every TIFF Plexora opens and every remote read going through it -- runs
    the coroutine on a `SyncLoop` where Python cannot suspend:

    - always, in a browser without JavaScript Promise Integration (Firefox
      and Safari before it shipped), where Pyodide's loop cannot block for a
      coroutine and zarr says so and stops;
    - with JSPI, inside `no_suspend.held()` (a C library's call back into
      Python: h5py reading a remote .ims), where suspending would end Python.

    Elsewhere JSPI waits as before. True if patched."""
    try:
        from pyodide import webloop
    except ImportError:
        return False
    original = webloop.WebLoop.run_until_complete
    if getattr(original, "plexora_sync", False):
        return True
    from plexora.server.utils import no_suspend

    def run_until_complete(self, future):
        if jspi and not no_suspend.active():
            return original(self, future)
        if asyncio.isfuture(future) and getattr(future, "get_loop", lambda: None)() is self:
            return original(self, future)  # a task of this loop: only JSPI can wait for it
        return run_to_completion(future, sleep)

    run_until_complete.plexora_sync = True
    webloop.WebLoop.run_until_complete = run_until_complete
    return True


def without_jspi(sleep=time.sleep) -> bool:
    """`blocking_loop` for a browser without JSPI."""
    return blocking_loop(sleep, jspi=False)


def start(origin: str, *, base_url: str = "", post=None, cancelled=None, idle=None, waiting=None,
          columns=None, ask=None, wait_on=None, jspi: bool = True, sleep=None,
          deliver=None, read_ahead=None, read_piece: int = 64 << 10, data_root: str = "/data",
          licence_dir: str = "/bioc", telemetry: dict | None = None) -> dict:
    """Boot once; returns what the page shows in its status chip and records:
    `{version, rules, seconds, shims}`. `jspi` False: the browser has no JSPI,
    and `sleep(seconds)` blocks (the worker's Atomics.wait)."""
    started = time.perf_counter()
    # Where the boot's time goes, in ms, for the page's record and the
    # self-check (`timings`).
    timings = {}
    mark = [started]

    def lap(name):
        now = time.perf_counter()
        timings[name] = round((now - mark[0]) * 1000)
        mark[0] = now

    # threadpoolctl (scikit-learn's, imported with the first fit) calls a
    # method Pyodide 314 deprecated; the warning landed in every visitor's
    # console and says nothing to them.
    import warnings

    warnings.filterwarnings("ignore", message=r"JsProxy\.as_object_map\(\) is deprecated",
                            category=RuntimeWarning)
    environment(origin, base_url=base_url, data_root=data_root, licence_dir=licence_dir,
                telemetry=telemetry)
    lap("environment")
    shims = {"imagecodecs": codecs()}
    lap("codecs")
    shims["tiff_ahead"] = tiff_reads(read_ahead, read_piece)
    lap("tiff_ahead")
    shims["fetch"] = http(wait_on)
    lap("fetch")
    shims["parquet"] = parquet()
    lap("parquet")
    shims["buckets"] = buckets()
    lap("buckets")
    shims["cache"] = cache()
    lap("cache")
    # Without JSPI every coroutine runs on a SyncLoop; with it, those inside
    # `no_suspend.held()` (h5py reading a remote .ims) do.
    shims["sync_loop"] = blocking_loop(sleep or time.sleep, jspi=jspi)
    from plexora.browser import cooperative, licence
    from plexora.server.models import viewer_sessions
    from plexora.server.providers import browser as browser_provider

    lap("imports")
    cooperative.install(post=post, cancelled=cancelled, idle=idle, waiting=waiting)
    lap("cooperative")
    shims["spatialagents"] = sorted(agents())
    lap("agents")
    chat_events(post)
    lap("chat")
    if post is not None:
        viewer_sessions.set_wakeup(lambda: post({"kind": "wakeup"}))
        from plexora.server.utils import tab_room

        # A build this tab cannot hold, refused: said on the page as well
        # (services/handoffNotice.js, the "envelope" event).
        tab_room.set_teller(lambda notice: post({"kind": "envelope", **notice}))
        from plexora.server.utils import read_pace

        # How long reads wait on each remote host, for the page's "waiting on
        # the network" notice (services/handoffNotice.js `pace`).
        read_pace.set_reporter(lambda event: post({"kind": "pace", **event}))
    browser_provider.set_column_source(columns)
    browser_provider.set_asker(ask)
    licence.set_asker(ask)

    from plexora.server.models import web_remote
    from plexora.server.utils import sftp

    # Files-only servers: the page holds their connections, and Python finds
    # one when it first reads an `sftp://` address there.
    sftp.set_resolver(web_remote.files_client)

    from plexora.browser import remote_mount
    from plexora.server.utils import fs_mount

    # A remote file a C library reads (h5py: a remote .ims) is given to it as
    # a path in this filesystem, past the 4 GiB its file-object driver
    # addresses in 32-bit WebAssembly.
    if remote_mount.available():
        fs_mount.set_mounter(remote_mount.mount, remote_mount.release)

    from plexora.server.utils import source_writes

    # Saving into a picked file: the user's setting is the page's answer, and
    # the staged copy is the page's to save (services/sourceWrites.js).
    source_writes.configure(ask=ask, deliver=deliver)

    from plexora.browser import sam_page

    sam_page.install(ask)
    lap("page_seams")

    import plexora

    lap("import_plexora")
    app = plexora.app
    lap("create_app")

    from plexora import _work
    from plexora.server.models import data_model

    # PIL's format plugins and the tile encoders' first use, which the
    # desktop pays before its first request (data_model.prime_hot_code): here
    # behind the first page instead, as background work, so a visit's start
    # does not wait for it and the first image Python encodes does not either.
    _work.spawn(data_model.prime_encoders, background=True, name="prime-encoders")

    def scipy_stage():
        # The `scipy` stage (plexora/browser/stages.py), no longer in the
        # base: fetched and compiled once the first page has been answered,
        # while the user looks at it, rather than inside the request that
        # opens a project with cells (its cell index imports scipy).
        try:
            import scipy  # noqa: F401
        except ImportError:  # a stage that could not load: the index says so when asked
            pass

    _work.spawn(scipy_stage, background=True, name="stage-scipy")
    lap("spawned")
    return {"version": plexora.__version__, "rules": len(list(app.url_map.iter_rules())),
            "seconds": round(time.perf_counter() - started, 3), "shims": shims, "timings": timings}


def stage(name: str) -> None:
    """A package stage the page has just loaded (`stages.json`): whatever it
    needs before Plexora's adapters import it."""
    if name in ("parquet", "h5ad"):
        # polars decided at its own import that pyarrow and pandas were absent
        # (they were); it is told otherwise now they are here.
        _tell_polars()
    if name == "dicom":
        _venv_stand_in()
    if name == "spatialdata":
        _numba_stand_in()
        import dask

        # One thread: dask's default scheduler starts a pool.
        dask.config.set(scheduler="synchronous")


def _venv_stand_in() -> None:
    """wsidicom 0.35 imports `logger` from the stdlib's `venv` (wsidicom/file/
    io/frame_index/extended.py, a stray auto-import), and Pyodide's standard
    library has no `venv`: `import wsidicom` failed on the website. A module
    with a logger of that name is all it uses."""
    try:
        import venv  # noqa: F401
    except ImportError:
        import logging
        import sys
        import types

        stand_in = types.ModuleType("venv")
        stand_in.logger = logging.getLogger("venv")
        sys.modules["venv"] = stand_in


def _tell_polars() -> None:
    try:
        from polars import dependencies
    except ImportError:
        return
    for module, flag in (("pyarrow", "_PYARROW_AVAILABLE"), ("pandas", "_PANDAS_AVAILABLE")):
        import importlib.util

        if importlib.util.find_spec(module) is not None:
            lazy = getattr(dependencies, module, None)
            if lazy is not None and hasattr(lazy, "_module_available"):
                lazy._module_available = True
            if hasattr(dependencies, flag):
                setattr(dependencies, flag, True)


def _numba_stand_in() -> None:
    """spatialdata imports numba at module scope for a few optional kernels
    Plexora never calls; there is no numba for WebAssembly. Its decorators
    become the identity, which `plexora.server.utils.jit` already treats as
    "run the Python" (PLEXORA_NO_NUMBA)."""
    import sys
    import types

    if "numba" in sys.modules:
        return
    numba = types.ModuleType("numba")
    numba.__version__ = "0+plexora-browser"

    def decorator(*args, **kwargs):
        if len(args) == 1 and callable(args[0]) and not kwargs:
            return args[0]
        return lambda function: function

    for name in ("jit", "njit", "vectorize", "guvectorize", "generated_jit", "cfunc",
                 "stencil", "jit_module"):
        setattr(numba, name, decorator)
    class _Anything:
        """`numba.types.float64[:]`, `numba.types.int64(...)` in a signature."""

        def __getattr__(self, name):
            return _Anything()

        def __getitem__(self, key):
            return _Anything()

        def __call__(self, *args, **kwargs):
            return _Anything()

    numba.prange = range
    numba.types = _Anything()
    numba.typed = _Anything()
    numba.core = _Anything()
    numba.config = types.SimpleNamespace(DISABLE_JIT=True)
    sys.modules["numba"] = numba
