"""The telemetry singleton: cheap to call, impossible to be hurt by.

A request thread that counts something does a tuple build, an uncontended
lock and a dict increment -- about a microsecond -- and never touches SQLite,
JSON, the settings file or the network. A daemon writer thread swaps the
in-memory aggregate out every thirty seconds, validates it against the
schema and upserts it into the queue; a separate uploader thread
(`uploader.py`) is the only thing that ever opens a socket.

Where there are no threads (`_work.threaded()` is False: the website's
Python in Pyodide, or `PLEXORA_WORK=inline` in a test) nothing is started:
the writer's setup runs inside `start`, and whoever drives the process calls
`pump()` for what the two threads would have done -- the website's worker
does, every minute and when its tab is hidden (plexora/browser/telemetry.py).

`enabled` is one plain bool, False under pytest, in `off`, before `start()`
and after three internal failures, so the disabled cost of every hook is an
attribute read. Nothing here raises to a caller and nothing prints unless
`PLEXORA_TELEMETRY_DEBUG=1`.
"""

from __future__ import annotations

import atexit
import contextvars
import hashlib
import json
import threading
import time

from plexora import _work
from plexora.telemetry import catalogue, config, environment, identity, schema
from plexora.telemetry.queue import Queue, window_of

FLUSH_SECONDS = 30.0
MAX_KEYS = 5000
MAX_RECORDS = 500
TRIM_EVERY = 10
MAX_INTERNAL_FAILURES = 3
#: A session whose state row has not been refreshed for this long belonged
#: to a process that did not exit cleanly.
STALE_SESSION_SECONDS = 600
#: The same operation again within this long is a repeat (`feature.run`).
REPEAT_SECONDS = 120
#: A milestone reached before the level allowed saying so is told late, but
#: not later than this: it is about the first days of an install.
MILESTONE_SECONDS = 7 * 86400


class Telemetry:
    def __init__(self):
        self.enabled = False
        self.mode = config.OFF
        self.resolved = config.Resolved(config.OFF, "default", None)
        self.serve_mode = None
        #: Set by the launch path before `start`: `detected`, and anything
        #: else the environment description wants that only the CLI knows.
        self.context = {}
        #: Which transport a capability call came in through (`stdio`, `web`).
        self.call_source = contextvars.ContextVar("plexora_telemetry_source", default=None)
        #: Who is driving, when it is not a person at the page: `agent`,
        #: `python` or `cli` (`driving`).
        self.driver = contextvars.ContextVar("plexora_telemetry_driver", default=None)
        self._lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._reset_state()

    def _reset_state(self):
        self._agg = {}
        self._records = []
        self._deferred = []
        self._started = False
        self._library_checked = False
        self._upload = False
        self._app = None
        self._queue = None
        self._writer = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._flushed = threading.Event()
        self._ready = threading.Event()
        self._flush_lock = threading.Lock()
        self._failures = 0
        self._flushes = 0
        self._started_at = time.time()
        self._health = {"rejected": 0, "dropped": 0, "internal_failures": 0}
        self._errors = {"server": 0, "browser": 0, "agent": 0, "node": 0}
        self._viewers = set()
        self._projects = set()
        self._env = None
        self._valid = {}
        self._atexit = False
        self._session_written = False
        self._last_run = {}
        self._reached = None
        #: The service's last word on whether the level must be chosen here,
        #: for a page that may not read the queue (report.status brief).
        self.consent_required = None

    # -- the hot path ---------------------------------------------------------

    def count(self, event, key="n", n=1, /, **dims):
        if not self.enabled:
            return
        try:
            slot_key = (event, key, tuple(sorted(dims.items())))
            with self._lock:
                slot = self._agg.get(slot_key)
                if slot is None:
                    if len(self._agg) >= MAX_KEYS:
                        self._health["dropped"] += 1
                        self._wake.set()
                        return
                    self._agg[slot_key] = [n, None, 0.0, 0.0]
                else:
                    slot[0] += n
        except Exception:
            self._fail()

    def observe(self, event, key, ms, /, **dims):
        """One timing into the histogram `event.key` for these dims."""
        if not self.enabled:
            return
        try:
            value = float(ms)
            if not value >= 0:
                return
            index = schema.ms_bin(value)
            slot_key = (event, key, tuple(sorted(dims.items())))
            with self._lock:
                slot = self._agg.get(slot_key)
                if slot is None:
                    if len(self._agg) >= MAX_KEYS:
                        self._health["dropped"] += 1
                        self._wake.set()
                        return
                    bins = [0] * schema.HIST_BINS
                    bins[index] = 1
                    self._agg[slot_key] = [1, bins, value, value]
                else:
                    slot[0] += 1
                    slot[1][index] += 1
                    slot[2] += value
                    if value > slot[3]:
                        slot[3] = value
        except Exception:
            self._fail()

    def add_hist(self, event, key, bins, total_s=0.0, max_ms=0.0, /, **dims):
        """Fold an already-binned histogram (from a browser or a node)."""
        if not self.enabled:
            return
        try:
            bins = [int(b) for b in bins]
            if len(bins) != schema.HIST_BINS or any(b < 0 for b in bins):
                return
            n = sum(bins)
            if n == 0:
                return
            slot_key = (event, key, tuple(sorted(dims.items())))
            with self._lock:
                slot = self._agg.get(slot_key)
                if slot is None:
                    if len(self._agg) >= MAX_KEYS:
                        self._health["dropped"] += 1
                        return
                    self._agg[slot_key] = [n, bins, float(total_s), float(max_ms)]
                else:
                    slot[0] += n
                    slot[1] = [a + b for a, b in zip(slot[1], bins)]
                    slot[2] += float(total_s)
                    slot[3] = max(slot[3], float(max_ms))
        except Exception:
            self._fail()

    def emit(self, event, props, priority=None, window=None):
        """Queue one record. Validated on the writer thread, not here."""
        if not self.enabled:
            return
        try:
            spec = schema.EVENTS.get(event)
            priority = priority if priority is not None else getattr(spec, "priority", 5)
            with self._lock:
                if len(self._records) >= MAX_RECORDS:
                    self._health["dropped"] += 1
                    return
                self._records.append((event, dict(props), priority, window or window_of()))
            if priority <= 2:
                self._wake.set()
        except Exception:
            self._fail()

    def defer(self, fn):
        """Run `fn()` on the writer thread before its next flush -- for work
        (reading a manifest, describing a project) that must not happen on
        the request thread that noticed it was needed."""
        if not self.enabled:
            return
        try:
            with self._lock:
                if len(self._deferred) >= 100:
                    self._health["dropped"] += 1
                    return
                self._deferred.append(fn)
            self._wake.set()
        except Exception:
            self._fail()

    # -- what people do (plexora/telemetry/catalogue.py) ----------------------

    def _driver(self, given=None):
        return given or self.driver.get() or ("cli" if self.serve_mode == "cli" else "ui")

    def driving(self, who):
        """`with telemetry.driving("agent"):` -- what is done inside was done
        by an agent, a script or a command, not by somebody at the page."""
        return _Driving(self, who)

    def use(self, feature, how=None, n=1, *, driver=None):
        """One completed gesture. The old name (`gate.commit`) still works."""
        if not self.enabled:
            return
        feature = catalogue.LEGACY_FEATURES.get(feature, feature)
        dims = {"feature": feature, "driver": self._driver(driver)}
        if how is not None:
            dims["how"] = how
        self.count("feature.use", "n", n, **dims)
        spec = catalogue.FEATURES.get(feature)
        if spec is not None and spec.qualifies:
            self.milestone("first_action")
            if spec.completes:
                self.milestone("first_workflow")

    def feature(self, key, plugin="core"):
        self.use(key)

    def run(self, feature, outcome="ok", seconds=0.0, *, driver=None, same=None, **facts):
        """One operation that has ended. `facts` are `feature.run`'s props;
        plain numbers are banded here (`cells=120345`). `same` is anything
        that tells this operation from another of its kind (a marker, a
        step): it is hashed in memory to notice a repeat and never sent."""
        if not self.enabled:
            return
        try:
            props = {"feature": feature, "driver": self._driver(driver), "outcome": outcome,
                     "duration": schema.band_run(seconds)}
            for key, value in facts.items():
                if value is None:
                    continue
                band = _RUN_BANDS.get(key)
                props[key] = band(value) if band and not isinstance(value, str) else value
            now = time.monotonic()
            mark = (feature, hash(str(same)))
            with self._lock:
                last = self._last_run.get(mark)
                if len(self._last_run) > 2000:
                    self._last_run.clear()
                self._last_run[mark] = now
            if last is not None and now - last - max(0.0, float(seconds)) < REPEAT_SECONDS:
                props["repeat"] = True
            self.emit("feature.run", props)
            spec = catalogue.FEATURES.get(feature)
            if outcome == "ok" and spec is not None and spec.qualifies:
                self.milestone("first_action")
                if spec.completes:
                    self.milestone("first_workflow")
        except Exception:
            self._fail()

    def running(self, feature, **facts):
        """`with telemetry.running("segquant.mask.run", cells=n) as op:` -- a
        `run` timed by the block. An exception ends it `failed` (or
        `cancelled`, for the exceptions that say so) and is raised on;
        `op.outcome = "cancelled"` and `op.set(cells=n)` say more."""
        return _Running(self, feature, facts)

    def flow(self, flow, start, to):
        self.count("feature.flow", "n", flow=flow, **{"from": start, "to": to})

    def friction(self, feature, kind, n=1):
        self.count("feature.friction", "n", n,
                   feature=catalogue.LEGACY_FEATURES.get(feature, feature), kind=kind)

    def milestone(self, name):
        """The first time on this install, remembered in the queue's state."""
        if not self.enabled:
            return
        reached = self._reached
        if reached is not None and reached.get(name, 0) is True:
            return
        self.defer(lambda: self._reach(name))

    def _reach(self, name):
        queue = self._queue
        if queue is None or name not in catalogue.MILESTONES:
            return
        install = identity.install_id(mint=False)
        kept = queue.get_state("milestones", {}) or {}
        if kept.get("install_id") != install:
            kept = {"install_id": install, "told": [], "at": {}}
        if name not in kept["told"]:
            kept["at"].setdefault(name, time.time())
        self._tell_milestones(queue, kept)

    def _tell_milestones(self, queue, kept):
        """Send what has been reached, if the level lets it be said."""
        if schema.mode_allows(schema.STANDARD, self.mode):
            for name, at in list(kept["at"].items()):
                if time.time() - float(at) < MILESTONE_SECONDS:
                    self.emit("app.milestone", {"milestone": name}, window=window_of(at))
                kept["told"].append(name)
                del kept["at"][name]
        queue.set_state("milestones", kept)
        self._reached = {name: True for name in kept["told"]}
        self._reached.update((name, False) for name in kept["at"])

    def decision(self, algorithm, outcome, **facts):
        """What an algorithm suggested against what the person kept (stream
        B). Bands and enums only, and only while its switch is on."""
        if not self.enabled or self.mode != config.STANDARD:
            return
        props = {"algorithm": algorithm, "outcome": outcome,
                 **{k: v for k, v in facts.items() if v is not None}}

        def tell():
            if config.feedback_allowed(self.mode):
                self.emit("algorithm.decision", props)

        self.defer(tell)

    def error(self, where, fp, /, **dims):
        """One error fingerprint. `dims` are schema dims, never a message."""
        if not self.enabled:
            return
        try:
            with self._lock:
                if where in self._errors:
                    self._errors[where] += 1
        except Exception:
            pass
        self.count("error.fingerprint", "n", where=where, fp=fp, **dims)

    def note_viewer(self, viewer_id):
        """A browser tab reported in. Held as a hash, in memory, per session."""
        if not self.enabled:
            return
        try:
            with self._lock:
                if len(self._viewers) < 10_000:
                    self._viewers.add(hashlib.sha256(str(viewer_id).encode()).digest()[:8])
        except Exception:
            pass

    def note_project(self, name) -> bool:
        """Whether this is the first time this session opened `name`. The
        name itself is kept only as an in-memory hash, never written."""
        if not self.enabled:
            return False
        try:
            digest = hashlib.sha256(str(name).encode("utf-8", "replace")).digest()[:8]
            with self._lock:
                if digest in self._projects:
                    return False
                self._projects.add(digest)
                return True
        except Exception:
            return False

    # -- lifecycle ------------------------------------------------------------

    def start(self, app=None, serve_mode="terminal", *, upload=True):
        """Turn telemetry on for this process, if the mode allows. Idempotent."""
        try:
            with self._state_lock:
                if self._started and self.serve_mode == "cli" and serve_mode != "cli":
                    # Library mode began first (a Python API call on the way
                    # to serving): become the serving process it now is.
                    self._app = app
                    self.serve_mode = serve_mode
                    self._upload = bool(upload)
                    self.defer(self._become_server)
                    return self.enabled
                if self._started:
                    return self.enabled
                self._started = True
                self._library_checked = True
                self._app = app
                self.serve_mode = serve_mode
                self._upload = bool(upload)
                resolved = config.resolve()
                self._apply(resolved)
                if not self.enabled:
                    # Off: the only thing left to do is to say so to the
                    # platform, if this install was linked to an account.
                    from plexora.telemetry import link

                    link.sync_soon(self)
                    return False
                self._started_at = time.time()
                if not _work.threaded():
                    self._start_threadless()
                    return self.enabled
                self._writer = threading.Thread(target=self._run_writer,
                                                name="plexora-telemetry-writer", daemon=True)
                self._writer.start()
                if not self._atexit:
                    atexit.register(self.shutdown)
                    self._atexit = True
                return True
        except Exception:
            self._fail()
            return False

    def _start_threadless(self):
        """The writer's setup, here and now: no thread to run it on."""
        try:
            self._setup_writer()
        except Exception:
            self._fail()
        finally:
            self._ready.set()

    def pump(self, *, upload=True, include_open=False) -> str:
        """What the writer and uploader threads do, once, for a process that
        has neither: the aggregate into the queue, then (with `upload`) one
        upload attempt that keeps the backoff. Returns the uploader's word,
        or `off` / `flushed`. Never raises."""
        try:
            if not (self.enabled or self.recheck()) or self._queue is None:
                return "off"
            self.flush()
            if not upload or not config.endpoint():
                return "flushed"
            from plexora.telemetry import uploader

            return uploader.upload_once(self, include_open=include_open)
        except Exception:
            self._fail()
            return "failed"

    def ensure_library(self):
        """Start in library mode (writer only, no uploader) the first time a
        Python API call is counted in a process that is not a server."""
        if self._library_checked:
            return
        self._library_checked = True
        if not self._started:
            self.start(None, "cli", upload=False)

    def _apply(self, resolved):
        self.resolved = resolved
        self.mode = resolved.mode
        self.enabled = resolved.mode != config.OFF and self._failures < MAX_INTERNAL_FAILURES

    def reconfigure(self):
        """Re-read the mode (settings changed, or the server said something).

        Turning telemetry off drops what is queued, unless it was the server
        that paused it: a pause is not the user asking for their data back.
        """
        try:
            with self._state_lock:
                server = self.server_state() if self._queue else None
                was, before = self.enabled, self.mode
                self._apply(config.resolve(server=server))
                if was and not self.enabled:
                    with self._lock:
                        self._agg.clear()
                        self._records.clear()
                    if self._queue is not None and self.resolved.source != "server":
                        # Under the flush lock: a flush that has already
                        # swapped the aggregate out must not write it after.
                        with self._flush_lock:
                            self._queue.clear()
                    self._wake.set()
                elif was and self._queue is not None and before != self.mode:
                    self.defer(self._retell_milestones)
                elif self.resolved.mode == config.OFF and \
                        self.resolved.source in ("settings", "env", "do_not_track", "paused"):
                    # Off from a process that was not counting (`plexora
                    # telemetry off` in a terminal): the queue on disk is the
                    # one a server on this data root uploads from.
                    self._clear_shared_queue()
                    if not self._started:
                        self.enabled = False
                elif self.enabled and self._started and not _work.threaded():
                    if self._queue is None or self._env is None:
                        self._ready.clear()
                        self._start_threadless()
                elif self.enabled and self._started and (
                        self._writer is None or not self._writer.is_alive()):
                    self._stop.clear()
                    self._writer = threading.Thread(target=self._run_writer,
                                                    name="plexora-telemetry-writer",
                                                    daemon=True)
                    self._writer.start()
                    if not self._atexit:
                        atexit.register(self.shutdown)
                        self._atexit = True
                elif not self._started:
                    # Never started in this process (a CLI command): nothing
                    # to run, and `enabled` must not claim otherwise.
                    self.enabled = False
            return self.resolved
        except Exception:
            self._fail()
            return self.resolved

    def _retell_milestones(self):
        kept = self._queue.get_state("milestones", {}) or {}
        if kept.get("at") and kept.get("install_id") == identity.install_id(mint=False):
            self._tell_milestones(self._queue, kept)

    def server_state(self, queue=None) -> dict:
        """What the telemetry service and the platform last said, together."""
        queue = queue or self._queue
        if queue is None:
            return {}
        from plexora.telemetry import link

        found = {**(queue.get_state("server", {}) or {}), **link.limits(queue)}
        self.consent_required = found.get("consent_required")
        return found

    def _clear_shared_queue(self):
        queue = self._queue
        if queue is None:
            queue = Queue()
            if not queue.path.exists():
                return  # nothing was ever queued here: do not create the file
        try:
            queue.clear()
        finally:
            if queue is not self._queue:
                queue.close()

    def recheck(self) -> bool:
        """Whether telemetry is still on, after re-reading the mode.

        A serving process reads settings.json once, at start; another process
        (`plexora telemetry off` in a terminal, a second server on this data
        root) may have changed it since. Called before every flush and every
        upload. Turning off goes through `reconfigure`, so what is queued is
        dropped; another mode is applied as it is. Turning telemetry back on
        is left to `reconfigure` (the settings page), which starts threads --
        except after a pause, the server's or the person's: once it has run
        out, telemetry comes back on here, or a long-lived process would stay
        off.
        """
        if not self.enabled:
            if self._started and self.resolved.source in ("server", "paused"):
                self.reconfigure()
            return self.enabled
        try:
            with self._state_lock:
                server = self.server_state() if self._queue else None
                resolved = config.resolve(server=server)
                if resolved.mode == config.OFF:
                    self.reconfigure()
                elif resolved.mode != self.mode:
                    self._apply(resolved)
                    self.defer(self._retell_milestones)
                else:
                    self.resolved = resolved
        except Exception:
            self._fail()
        return self.enabled

    def shutdown(self, budget_s=2.0):
        """Final flush, the session summary, and one last upload attempt."""
        deadline = time.monotonic() + max(0.1, budget_s)
        writer = self._writer
        if writer is None:
            return
        self._stop.set()
        self._wake.set()
        writer.join(timeout=max(0.05, (deadline - time.monotonic()) * 0.6))
        self._writer = None
        if self._upload and self.enabled and self._queue is not None:
            try:
                from plexora.telemetry import uploader

                uploader.final_attempt(self, deadline)
            except Exception:
                pass
        if self._queue is not None:
            self._queue.close()

    # -- the writer thread ----------------------------------------------------

    def _run_writer(self):
        try:
            self._setup_writer()
        except Exception:
            self._fail()
        finally:
            self._ready.set()
        if not self.enabled:
            return
        self._loop()

    def _setup_writer(self):
        self._queue = self._queue or Queue()
        if not self._queue.open():
            self.enabled = False
            config.debug("the queue could not be opened; telemetry is off")
            return
        self._apply(config.resolve(server=self.server_state()))
        if not self.enabled:
            return
        identity.install_id(mint=True)
        if self.serve_mode == "cli":
            # A command or a notebook kernel: it counts into the shared queue
            # and a serving process uploads it. No session of its own, and
            # none of describe()'s subprocesses on a short-lived command.
            return
        self._env = environment.describe(self._app, self.serve_mode, self.context)
        self._recover_sessions()
        self._first_launches()
        if self._upload and config.endpoint():
            from plexora.telemetry import uploader

            uploader.start(self)

    def _first_launches(self):
        self.milestone("first_run")
        if _license_tier() != "free":
            self.milestone("first_licensed_launch")

    def _become_server(self):
        """The serving half of `_setup_writer`, for a process that started in
        library mode (runs on the writer thread, via `defer`)."""
        self._env = environment.describe(self._app, self.serve_mode, self.context)
        self._recover_sessions()
        if self._upload and config.endpoint():
            from plexora.telemetry import uploader

            uploader.start(self)

    def _loop(self):
        while True:
            self._wake.wait(FLUSH_SECONDS)
            self._wake.clear()
            stopping = self._stop.is_set()
            try:
                if self.recheck():
                    self.flush()
                    if stopping:
                        self._write_session_summary("clean")
            except Exception:
                self._fail()
            self._flushed.set()
            if stopping:
                return
            if not self.enabled:
                # A pause runs out by itself, and this thread is what notices.
                if self.resolved.source not in ("server", "paused"):
                    return

    def sync(self, timeout=5.0) -> bool:
        """Flush now, once the writer has finished starting (tests, `send`)."""
        if not self._ready.wait(timeout) or not self.enabled:
            return False
        self.flush()
        return True

    def flush(self):
        """Move the in-memory aggregate into the queue."""
        with self._flush_lock:
            self._flush()

    def _flush(self):
        # What a deferred function defers itself (a decision found while a
        # project closes) goes with this flush; three rounds, so none can loop.
        for _round in range(3):
            with self._lock:
                deferred, self._deferred = self._deferred, []
            if not deferred:
                break
            for fn in deferred:
                try:
                    fn()
                except Exception:
                    self._health["dropped"] += 1
        with self._lock:
            agg, self._agg = self._agg, {}
            records, self._records = self._records, []
        queue = self._queue
        if queue is None:
            return
        window = window_of()
        rows, rejected = self._rows(agg)
        good_records = []
        for event, props, priority, rec_window in records:
            stripped = schema.strip_record(event, props, self.mode) if event in schema.EVENTS \
                and isinstance(schema.EVENTS[event], schema.Record) else None
            if stripped is None or not schema.validate_record(event, stripped, self.mode):
                rejected[event] = rejected.get(event, 0) + 1
                continue
            good_records.append((rec_window, event, json.dumps(stripped, sort_keys=True,
                                                              separators=(",", ":")), priority))
        for event, n in rejected.items():
            self._health["rejected"] += n
            config.debug(f"rejected {n} {event} value(s) that the schema does not allow")
        for event, n in rejected.items():
            name = event if event in schema.EVENTS else "unknown.event"
            rows.append(("telemetry.health", "rejected",
                         json.dumps({"event": name}, separators=(",", ":")),
                         "count", n, None, 0.0, 0.0))
        ok = queue.add_counters(window, rows)
        by_window = {}
        for rec_window, event, props, priority in good_records:
            by_window.setdefault(rec_window, []).append((event, props, priority))
        for rec_window, items in by_window.items():
            ok = queue.add_events(rec_window, items) and ok
        if not ok:
            self._fail()
        self._flushes += 1
        if self._flushes % TRIM_EVERY == 1:
            dropped = queue.trim()
            if dropped:
                self._health["dropped"] += dropped
        self._save_session_state()

    def _rows(self, agg):
        rows, rejected = [], {}
        for (event, key, dims), (n, bins, total, peak) in agg.items():
            cache_key = (event, key, dims, self.mode)
            verdict = self._valid.get(cache_key)
            if verdict is None:
                verdict = self._validate(event, key, dict(dims))
                if len(self._valid) < 20_000:
                    self._valid[cache_key] = verdict
            if verdict is False:
                rejected[event] = rejected.get(event, 0) + 1
                continue
            agg_kind = schema.key_agg(event, key)
            if (agg_kind == "hist") != (bins is not None):
                rejected[event] = rejected.get(event, 0) + 1
                continue
            rows.append((event, key, verdict, agg_kind, n, bins, total, peak))
        return rows, rejected

    def _validate(self, event, key, dims):
        """The canonical dims JSON for a valid row, or False."""
        spec = schema.EVENTS.get(event)
        if not isinstance(spec, schema.Counter) or key not in spec.keys:
            return False
        stripped = schema.strip_dims(event, key, dims, self.mode)
        if stripped is None or not schema.validate_row(event, key, stripped, self.mode):
            return False
        return json.dumps(stripped, sort_keys=True, separators=(",", ":"))

    # -- sessions -------------------------------------------------------------

    def session_props(self, ended):
        env = self._env or {}
        with self._lock:
            errors = dict(self._errors)
            viewers = len(self._viewers)
            projects = len(self._projects)
        props = {
            "duration": schema.band_duration(time.time() - self._started_at),
            "ended": ended,
            "container": bool(env.get("container")),
            "remote_env": bool(env.get("remote_env")),
            "server_is_remote": bool(env.get("server_is_remote")),
            "detected": env.get("detected") or "none",
            "plugins_installed": [p["id"] for p in env.get("plugins") or []],
            "viewers": schema.band_pow2(viewers),
            "projects_opened": schema.band_pow2(projects),
            "errors": errors,
            "telemetry": {**self._health, "internal_failures": self._failures},
        }
        for key in ("cpus", "memory_gb", "gpu_present"):
            if key in env:
                props[key] = env[key]
        peak = environment.peak_memory_gb()
        if peak is not None:
            props["peak_memory_gb"] = peak
        props.update(environment.gpu())
        if ended == "clean":
            props["crashed"] = False
        return schema.strip_record("session.summary", props, self.mode)

    def forget_session(self, old_session_id):
        """After a reset of the install id: drop what this process counted
        under the old id (the in-memory aggregate, the session's tallies and
        its saved session state), so nothing sent later links the two ids."""
        with self._flush_lock:
            with self._lock:
                self._agg.clear()
                self._records.clear()
                self._viewers.clear()
                self._projects.clear()
                self._errors = dict.fromkeys(self._errors, 0)
            self._started_at = time.time()
            self._session_written = False
            if self._queue is not None:
                self._queue.set_state(f"session:{old_session_id}", None)

    def _save_session_state(self):
        if self._queue is None or self.serve_mode == "cli":
            return
        self._queue.set_state(f"session:{identity.session_id()}",
                              {"updated": time.time(), "props": self.session_props("unknown"),
                               "window": window_of()})

    def _recover_sessions(self):
        """Report sessions that ended without saying so (killed, walltime)."""
        now = time.time()
        for key, value in self._queue.state_items("session:"):
            if key == f"session:{identity.session_id()}" or not isinstance(value, dict):
                continue
            if now - float(value.get("updated") or 0) < STALE_SESSION_SECONDS:
                continue  # another live process on this data root
            props = value.get("props")
            if isinstance(props, dict):
                props = {**props, "ended": "unknown"}
                if schema.validate_record("session.summary", props, self.mode):
                    self._queue.add_events(value.get("window") or window_of(), [(
                        "session.summary",
                        json.dumps(props, sort_keys=True, separators=(",", ":")), 1)])
            self._queue.set_state(key, None)

    def _write_session_summary(self, ended):
        if self._queue is None or self._session_written or self.serve_mode == "cli":
            return
        props = self.session_props(ended)
        if schema.validate_record("session.summary", props, self.mode):
            self._queue.add_events(window_of(), [(
                "session.summary", json.dumps(props, sort_keys=True, separators=(",", ":")), 1)])
        self._queue.set_state(f"session:{identity.session_id()}", None)
        self._session_written = True

    # -- introspection --------------------------------------------------------

    def environment(self):
        if self._env is None:
            self._env = environment.describe(self._app, self.serve_mode or "cli", self.context)
        return self._env

    def client_block(self, mode=None):
        env = self.environment()
        block = {key: env[key] for key in environment.CLIENT_KEYS if key in env}
        block["install_id"] = identity.install_id(mint=False) or "0" * 32
        block["session_id"] = identity.session_id()
        block["mode"] = mode or (self.mode if self.mode != config.OFF else config.ANONYMOUS)
        block["license_tier"] = _license_tier()
        return block

    def live_rows(self):
        """The in-memory aggregate as queue-shaped rows (for `preview`)."""
        with self._lock:
            agg = dict(self._agg)
            records = list(self._records)
        rows, _rejected = self._rows(agg)
        window = window_of()
        counter_rows = []
        for event, key, dims, agg_kind, n, bins, total, peak in rows:
            counter_rows.append((window, event, key, dims, agg_kind, n,
                                 *(bins or [0] * schema.HIST_BINS), total, peak))
        record_rows = [(-(i + 1), rec_window, event, json.dumps(props), priority)
                       for i, (event, props, priority, rec_window) in enumerate(records)]
        return counter_rows, record_rows

    @property
    def queue(self):
        return self._queue

    def open_queue(self):
        """The queue, opened on demand for the CLI and the settings page."""
        if self._queue is None:
            queue = Queue()
            if not queue.open():
                return None
            self._queue = queue
        return self._queue

    # -- failure --------------------------------------------------------------

    def _fail(self):
        self._failures += 1
        config.debug(f"internal failure {self._failures}")
        if self._failures >= MAX_INTERNAL_FAILURES:
            self.enabled = False

    def reset_for_tests(self):
        """Stop threads and forget everything (tests only)."""
        try:
            self._stop.set()
            self._wake.set()
            if self._writer is not None:
                self._writer.join(timeout=2)
            from plexora.telemetry import uploader

            uploader.stop(timeout=2)
            if self._queue is not None:
                self._queue.close()
        except Exception:
            pass
        self.enabled = False
        self.mode = config.OFF
        self.context = {}
        self._reset_state()
        identity._reset_for_tests()


telemetry = Telemetry()


_RUN_BANDS = {"cells": schema.band10, "pixels": schema.band10, "samples": schema.band_pow2,
              "markers": schema.band_pow2, "params_changed": schema.band_pow2}
#: Exception class names that mean somebody stopped it.
_CANCELLED = ("cancel", "KeyboardInterrupt", "Aborted")


class _Driving:
    __slots__ = ("_t", "_who", "_token")

    def __init__(self, telemetry_, who):
        self._t, self._who, self._token = telemetry_, who, None

    def __enter__(self):
        self._token = self._t.driver.set(self._who)
        return self

    def __exit__(self, *exc):
        self._t.driver.reset(self._token)
        return False


class _Running:
    __slots__ = ("_t", "feature", "facts", "outcome", "_at")

    def __init__(self, telemetry_, feature, facts):
        self._t, self.feature, self.facts = telemetry_, feature, facts
        self.outcome, self._at = None, 0.0

    def set(self, **facts):
        self.facts.update(facts)

    def __enter__(self):
        self._at = time.monotonic()
        return self

    def __exit__(self, kind, error, trace):
        try:
            outcome = self.outcome or "ok"
            if kind is not None:
                name = kind.__name__
                outcome = "cancelled" if any(w.lower() in name.lower() for w in _CANCELLED) \
                    else "failed"
                if issubclass(kind, MemoryError) or "OutOfMemory" in name:
                    self.facts["out_of_memory"] = True
            self._t.run(self.feature, outcome, time.monotonic() - self._at, **self.facts)
        except Exception:
            pass
        return False


def _license_tier() -> str:
    """`free`, `pro` or `trial`, from the licence on this machine -- never a
    network call, never an identifier, and `free` if licensing misbehaves."""
    try:
        from plexora import licensing

        state = licensing.peek()
    except Exception:
        return "free"
    if not state.licensed:
        return "free"
    return "trial" if state.trial else "pro"
