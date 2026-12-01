"""Readers waiting on a session must not hold its lock (LSP35766A, 2026-12-01).

AutoQC answered on 32 lanes. While the bulk pass ran, and whenever every
decision left waited on an answer, each lane looked at the session again
every half-second -- each look loading and saving its ~20 MB record under the
session's lock. 31 lanes queued on the lock, the bulk pass's merges and
progress waited behind them, the panel stood on one stage for ten minutes,
and the run looked stuck. These pin what replaced it:

- the record is read and written with orjson, and a save of an unchanged
  record writes nothing (`store.SessionStore`);
- a reader told `busy` or `wait` does not look again until something it
  waits on changes (`tools._Idle`), and of the readers one wake sets going
  only one looks when it finds nothing (QC's `IDLE_SHARED`);
- `resume_bulk` reads the record once, not at every call, while the pass
  runs and after it;
- the bulk pass's progress never waits for the session (`bulk_stage`).
"""

from __future__ import annotations

import datetime
import json
import os
import threading
import time
import types

import numpy as np
import pytest

from plexora.agent.sessions import tools as session_tools
from plexora.agent.sessions.store import SessionStore


# -- the store ------------------------------------------------------------------------


@pytest.fixture
def st(tmp_path):
    return SessionStore("qc", root=tmp_path)


def _new(st, session_id="qs_store", **fields):
    record = {"session_id": session_id, "state": "deciding", "units": {}, **fields}
    st.create(record)
    return st.folder(session_id) / "session.json"


def test_saving_an_unchanged_record_writes_nothing(st):
    path = _new(st, units={"a": {"state": "pending", "mask": "x" * 1000}})
    record = st.load("qs_store")
    stamp = record["updated_at"]
    before = (path.read_bytes(), os.stat(path).st_mtime_ns)
    time.sleep(0.02)
    st.save(record)
    assert (path.read_bytes(), os.stat(path).st_mtime_ns) == before
    assert st.load("qs_store")["updated_at"] == stamp

    record["units"]["a"]["state"] = "decided"
    st.save(record)
    again = st.load("qs_store")
    assert again["units"]["a"]["state"] == "decided"
    assert again["updated_at"] > stamp
    # Saved twice from the same object: the second, unchanged, writes nothing.
    written = path.read_bytes()
    st.save(record)
    assert path.read_bytes() == written


def test_the_record_reads_back_as_the_standard_library_wrote_it(st):
    """orjson writes what `json.dumps(record, default=str)` wrote, for every
    kind of value a record holds."""
    when = datetime.datetime(2026, 12, 1, 15, 22, 7)
    record = {"session_id": "qs_types", "f64": np.float64(0.25), "f32": np.float32(0.5),
              "i64": np.int64(5), "flag": np.bool_(True), "pair": (1, 2), "when": when,
              "int_keys": {1: "a", 2.5: "b", True: "c", None: "d"}, "text": "µm · ✓",
              "big": 2 ** 70, "nested": {"list": [1, 2.0, None, "x"]}}
    st.folder("qs_types").mkdir(parents=True)
    st.save(dict(record))
    want = json.loads(json.dumps({**record, "updated_at": 0}, default=str,
                                 ensure_ascii=False))
    got = st.load("qs_types")
    got["updated_at"] = 0
    assert got == want
    record.pop("big")       # the one value orjson cannot write: the standard library did
    st.folder("qs_types2").mkdir(parents=True)
    st.save({**record, "session_id": "qs_types2"})
    got = st.load("qs_types2")
    got["updated_at"] = 0
    assert got == {**{k: v for k, v in want.items() if k != "big"}, "session_id": "qs_types2"}


def test_a_record_an_older_build_wrote_still_reads(st):
    """json.dumps wrote spaces after separators, and NaN for a NaN; orjson
    reads neither form of the second, so the standard library does."""
    folder = st.folder("qs_old")
    folder.mkdir(parents=True)
    (folder / "session.json").write_text(
        json.dumps({"session_id": "qs_old", "state": "deciding", "score": float("nan"),
                    "units": {"u": {"state": "pending"}}}), encoding="utf-8")
    record = st.load("qs_old")
    assert record["state"] == "deciding" and np.isnan(record["score"])
    record["units"]["u"]["state"] = "decided"
    st.save(record)
    assert st.load("qs_old")["units"]["u"]["state"] == "decided"


def test_a_missing_session_is_an_agent_error(st):
    from plexora.agent.errors import AgentError

    with pytest.raises(AgentError) as raised:
        st.load("qs_nope")
    assert raised.value.code == "invalid_input"


# -- readers waiting with nothing to do --------------------------------------------------


class _Engine:
    """Answers every look with `verdict`; counts the looks."""

    PREPARABLE = ()

    def __init__(self, verdict="busy", state="deciding"):
        self.verdict = verdict
        self.record = {"state": state, "images": ["p"], "outstanding": {}, "mirror": {},
                       "bulk_job_id": "job_bulk", "units": {}}
        self.looks = 0
        self.lock = threading.Lock()

    def outstanding(self, reader=None):
        return []

    def handover(self, reader, tasks):
        return None

    def issue(self, unit=None, *, reader=None, parallel=None, tasks=None):
        with self.lock:
            self.looks += 1
        self.needs = None
        if self.verdict == "packet":
            return dict(self.packet), [], "packet"
        return None, [], self.verdict

    def progress(self):
        return {"units_done": 1, "units_total": 2}


class _Context:
    def __init__(self, st, session_id, engine):
        self.st, self.session_id, self.engine = st, session_id, engine

    def __enter__(self):
        self._lock = self.st.lock(self.session_id)
        self._lock.__enter__()
        return self.engine

    def __exit__(self, *exc):
        self._lock.__exit__(*exc)
        return False


class _Tools(session_tools.SessionTools):
    NEXT = "qc.next"
    FINISH = "qc.session_finish"
    REPORT = "qc.report"
    FINISHED_STATES = ("done",)
    IDLE_SHARED = True

    def __init__(self, st, engine):
        super().__init__()
        self._st, self._engine = st, engine

    def store(self):
        return self._st

    def engine_for(self, call, session_id, *, st=None, save=True):
        return _Context(self._st, session_id, self._engine)

    def announce(self, *a, **k):
        pass

    def phase_for(self, record, *, mirroring=False):
        return "analyzing"

    def resume_bulk(self, call, session_id, st):
        return None


_COUNT = [0]


@pytest.fixture
def session(tmp_path):
    """A session id of its own (the readers' memory is per process) and a
    store under the test's own folder."""
    _COUNT[0] += 1
    session_id = f"qs_wait_{os.getpid()}_{_COUNT[0]}"
    st = SessionStore("qc", root=tmp_path)
    st.folder(session_id).mkdir(parents=True)
    yield st, session_id
    session_tools.forget_idle(session_id)


def _next(tools, session_id, reader="lane1", wait_s=0.0, **extra):
    inp = types.SimpleNamespace(session_id=session_id, wait_s=wait_s, reader=reader,
                                parallel=32, tasks=None, rerender=False)
    for key, value in extra.items():
        setattr(inp, key, value)
    return tools.next_packet(object(), inp)


def test_a_reader_told_busy_looks_again_only_once_woken(session):
    st, session_id = session
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    first = _next(tools, session_id, wait_s=1.2)
    assert first["state"] == "busy"
    assert engine.looks == 1, "a busy reader looked again with nothing changed"
    again = _next(tools, session_id, wait_s=0.3)
    assert again["state"] == "busy" and again["outstanding"] == 0
    assert again["progress"] == {"units_done": 1, "units_total": 2}
    assert engine.looks == 1
    session_tools.wake(session_id)
    _next(tools, session_id)
    assert engine.looks == 2


def test_a_reader_told_wait_for_the_bulk_pass_sleeps_on_it(session):
    st, session_id = session
    engine = _Engine("wait", state="bulk_running")
    tools = _Tools(st, engine)
    out = _next(tools, session_id, wait_s=1.2)
    assert out["state"] == "bulk_running" and out["job_id"] == "job_bulk"
    assert engine.looks == 1, "a reader waiting for the bulk pass polled the session"
    out = _next(tools, session_id, wait_s=0.2)
    assert out["state"] == "bulk_running" and out["job_id"] == "job_bulk"
    assert engine.looks == 1
    session_tools.wake(session_id)          # a check scored
    _next(tools, session_id)
    assert engine.looks == 2


def test_of_the_readers_one_wake_sets_going_one_looks(session):
    st, session_id = session
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    readers = [f"lane{i}" for i in range(12)]
    for reader in readers:
        _next(tools, session_id, reader=reader)
    # A reader's first look is its own: it may hold a packet from before.
    assert engine.looks == 12
    results = {}

    def wait(reader):
        results[reader] = _next(tools, session_id, reader=reader, wait_s=1.5)

    threads = [threading.Thread(target=wait, args=(r,)) for r in readers]
    for thread in threads:
        thread.start()
    time.sleep(0.3)
    session_tools.wake(session_id)          # an answer
    for thread in threads:
        thread.join(10)
    assert all(r["state"] == "busy" for r in results.values()) and len(results) == 12
    assert engine.looks == 13, f"{engine.looks - 12} looks after one wake, for 12 readers"


def test_without_a_shared_idle_each_reader_looks_for_itself(session):
    st, session_id = session
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    tools.IDLE_SHARED = False
    for reader in ("a", "b", "c"):
        _next(tools, session_id, reader=reader)
    assert engine.looks == 3
    for reader in ("a", "b", "c"):
        _next(tools, session_id, reader=reader)
    assert engine.looks == 3
    session_tools.wake(session_id)
    for reader in ("a", "b", "c"):
        _next(tools, session_id, reader=reader)
    assert engine.looks == 6


def test_a_reader_scoped_to_tasks_looks_again_soon(session, monkeypatch):
    """A packet the default reader holds may be handed to a scoped reader
    with no wake (`handover`): it looks again within SCOPED_RECHECK_S."""
    st, session_id = session
    monkeypatch.setattr(session_tools, "SCOPED_RECHECK_S", 0.2)
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    _next(tools, session_id, reader="stain", tasks=["qc.stain_check"])
    _next(tools, session_id, reader="stain", tasks=["qc.stain_check"])
    assert engine.looks == 1
    time.sleep(0.25)
    _next(tools, session_id, reader="stain", tasks=["qc.stain_check"])
    assert engine.looks == 2


def test_nothing_new_is_looked_at_again_after_the_recheck_interval(session, monkeypatch):
    st, session_id = session
    monkeypatch.setattr(session_tools, "IDLE_RECHECK_S", 0.2)
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    _next(tools, session_id)
    _next(tools, session_id)
    assert engine.looks == 1
    time.sleep(0.25)
    _next(tools, session_id)
    assert engine.looks == 2


def test_a_rerender_is_always_a_look(session):
    st, session_id = session
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    _next(tools, session_id, reader="a")           # a: busy, remembered
    _next(tools, session_id, reader="a", rerender=True)
    assert engine.looks == 2


def test_a_reader_given_a_packet_makes_its_next_look_itself(session):
    """Given a packet, a reader may call again holding it: what another
    reader found then does not stand for it."""
    st, session_id = session
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    _next(tools, session_id, reader="b")           # b: nothing, shared
    engine.verdict = "packet"
    engine.packet = {"packet_id": "pk_0001", "kind": "score_review", "units": []}
    session_tools.wake(session_id)
    got = _next(tools, session_id, reader="a")
    assert got["state"] == "decision" and engine.looks == 2
    engine.verdict = "busy"
    _next(tools, session_id, reader="b")           # b looks after the wake: nothing
    assert engine.looks == 3
    _next(tools, session_id, reader="a")           # a was given one: looks itself
    assert engine.looks == 4
    _next(tools, session_id, reader="a")           # and now it is remembered
    assert engine.looks == 4


def test_a_pause_still_holds_a_sleeping_reader(session):
    st, session_id = session
    engine = _Engine("busy")
    tools = _Tools(st, engine)
    _next(tools, session_id)
    st.set_control(session_id, paused=True, paused_by="viewer")
    out = _next(tools, session_id, wait_s=0.5)
    assert out["state"] == "paused"


# -- resume_bulk ----------------------------------------------------------------------


class _Jobs:
    def __init__(self):
        self.status = "running"

    def get(self, job_id):
        return {"job_id": job_id, "status": self.status}


class _CountingTools(_Tools):
    def __init__(self, st, engine):
        super().__init__(st, engine)
        self.loads = 0

    def engine_for(self, call, session_id, *, st=None, save=True):
        self.loads += 1
        return super().engine_for(call, session_id, st=st, save=save)

    resume_bulk = session_tools.SessionTools.resume_bulk


def test_resume_bulk_reads_the_record_once_while_the_pass_runs(session, monkeypatch):
    from plexora.agent import jobs

    st, session_id = session
    fake = _Jobs()
    monkeypatch.setattr(jobs, "store", lambda: fake)
    engine = _Engine("wait", state="bulk_running")
    tools = _CountingTools(st, engine)
    for _ in range(5):
        assert tools.resume_bulk(object(), session_id, st) is None
    assert tools.loads == 1, "every call loaded the record while the job ran"

    fake.status = "done"
    engine.record["state"] = "deciding"
    for _ in range(5):
        assert tools.resume_bulk(object(), session_id, st) is None
    assert tools.loads == 2, "every call loaded the record after the pass"


# -- the bulk pass's progress -------------------------------------------------------------


def test_a_bulk_report_never_waits_for_the_session(monkeypatch):
    """With the session's lock held elsewhere for good, the stage is still
    kept and the tabs still told, with the counts of the newest look."""
    from plexora.plugins.qc import capabilities_session
    from plexora.plugins.qc.server import bulk, bulk_stage
    from plexora.plugins.qc.server.engine import store

    session_id = f"qs_report_{os.getpid()}"
    seen = []
    monkeypatch.setattr(capabilities_session.TOOLS, "phase",
                        lambda call, record, sid, phase, **payload: seen.append((record, payload)))
    bulk_stage.remember(session_id, {"units_done": 7, "bulk": {"job_id": "j",
                                                                "state": "bulk_running"}},
                        ["proj"])
    st = store()
    held = threading.Event()
    release = threading.Event()

    def hold():
        with st.lock(session_id):
            held.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    held.wait(5)
    try:
        announce = bulk._progress_announcer(object(), session_id)
        started = time.monotonic()
        announce("checks", "blur check: Scoring tiles (55/56)", done=61, total=68)
        assert time.monotonic() - started < 1.0
    finally:
        release.set()
        holder.join(10)
    try:
        assert bulk_stage.read(st, session_id) == {
            "stage": "checks", "message": "blur check: Scoring tiles (55/56)",
            "done": 61, "total": 68}
        record, payload = seen[-1]
        assert record == {"images": ["proj"]}
        assert payload["progress"]["units_done"] == 7
        assert payload["progress"]["bulk"]["message"] == "blur check: Scoring tiles (55/56)"
        assert payload["progress"]["bulk"]["job_id"] == "j"
    finally:
        bulk_stage.clear(st, session_id)
    assert bulk_stage.read(st, session_id) is None
