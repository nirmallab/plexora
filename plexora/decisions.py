"""What an algorithm suggested, and what the person kept: a small local record.

One ledger per project, for every algorithm that proposes something a person
may change: a gate from the mixture fit or a session, a channel's contrast, a
magic-select outline, a QC finding, a mask, a surface threshold. A row is
written when the suggestion is made and settled when the decision is known.
It generalises `plugins/gating/server/experience.py`, which keeps the
reasoning behind one kind of suggestion (a session's packets) for a run to
learn from; this keeps the outcome, for every kind.

Where it lives: the project's own database, through `api.store(project,
"decisions")`. That database is always on the coordinator, so a project whose
table is on a data node, and the website, need nothing of their own. The blob
is replaced in one transaction, under a lock that holds across processes, and
the whole record is bounded (`MAX_ROWS`, `MAX_BYTES`). A project without one
reads as empty. It may hold exact values: it is the user's own data in their
own project.

What is sent is another matter: `telemetry.decision(algorithm, outcome,
**bands)`, with bands and enums derived here, and a marker only as the id the
shipped knowledge base has for it (`subject_id`), else `unrecognised`.

The rules:

- **Keyed by slot and subject.** `slot` is what the suggestion is for (`gate`,
  `contrast`), so a second algorithm's suggestion for the same marker replaces
  the first one's. It is the algorithm's own name unless given.
- **Seen.** A row counts only once a person asked for the suggestion (`seen`
  at `suggest`: they pressed Auto) or acted on it (`keep`, `drop` with
  `by="user"`). A result nobody looked at stays in the ledger as undecided
  and is never reported, not even when the gates are exported.
- **Settled once.** `settle` (approve, lock, export, apply) reports each seen
  row and closes it. A row nobody settles is closed by `sweep`: no viewer tab
  on the project, and no change for `QUIET_SECONDS`. After that a change says
  nothing, except that taking the suggestion back says `reverted`, once.
- **Quiet.** A row suggested or changed while algorithm feedback was off is
  never reported, also when the switch is on later.

Nothing here raises to a caller: a gate is saved whether or not this is.
"""

from __future__ import annotations

import functools
import json
import logging
import math
import time
import uuid

from plexora import _process_lock, _work

_log = logging.getLogger(__name__)

STORE = "decisions"
SCHEMA = 1
#: Rows kept for a project; the oldest settled ones go first.
MAX_ROWS = 600
MAX_BYTES = 1_000_000
#: No change for this long, with no tab on the project, settles a row.
QUIET_SECONDS = 600
#: The points of a distribution that are kept with a suggestion, in percent:
#: close at the ends, where most gates are. A percentile between two of them
#: is interpolated.
GRID = (0, 0.5, 1, 2, 3, 5, 7.5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85,
        90, 92.5, 95, 97, 98, 99, 99.5, 100)
#: A distribution is sketched from at most this many of its values.
SKETCH_VALUES = 200_000
#: An outline is kept with at most this many corners.
MAX_POINTS = 120

ACCEPTED, ADJUSTED, REPLACED, REJECTED, REVERTED = (
    "accepted", "adjusted", "replaced", "rejected", "reverted")

_timers: dict = {}
#: The same projects where there are no threads (the website): `turn` looks at them.
_unsettled: set = set()


def _quietly(fn):
    """A record that cannot be kept is not kept; the work it is about stands."""
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:  # noqa: BLE001
            _log.debug("decision ledger: %s failed", fn.__name__, exc_info=True)
            return None
    return run


# -- the store ----------------------------------------------------------------


def _store(project):
    from plexora import api

    return api.store(project, STORE)


def _lock(project):
    return _process_lock.lock_for((STORE, project), lambda: _store(project).directory() / "ledger.lock")


def _load(project) -> list:
    blob = _store(project).get_state()
    if not blob:
        return []
    try:
        held = json.loads(bytes(blob).decode("utf-8"))
        return [r for r in held["rows"] if isinstance(r, dict) and r.get("algorithm")]
    except (ValueError, KeyError, TypeError):
        return []


def _save(project, rows):
    if len(rows) > MAX_ROWS:
        rows = _trimmed(rows, len(rows) - MAX_ROWS)
    blob = _pack(rows)
    while len(blob) > MAX_BYTES and rows:
        rows = _trimmed(rows, max(1, len(rows) // 4))
        blob = _pack(rows)
    _store(project).put_state(blob)


def _pack(rows):
    return json.dumps({"schema": SCHEMA, "rows": rows}, separators=(",", ":")).encode("utf-8")


def _trimmed(rows, n):
    """Without `n` rows: one a person still has before them goes last."""
    gone = {r["id"] for r in sorted(rows, key=lambda r: (_waits(r), r.get("at") or 0))[:n]}
    return [r for r in rows if r["id"] not in gone]


class _Edit:
    """`with _Edit(project) as rows:` -- the rows under the lock, saved when
    the block changed them."""

    def __init__(self, project):
        self.project = str(project)

    def __enter__(self):
        self._held = _lock(self.project)
        self._held.__enter__()
        try:
            self.rows = _load(self.project)
            self._before = _pack(self.rows)
        except BaseException:
            self._held.__exit__(None, None, None)
            raise
        return self.rows

    def __exit__(self, kind, value, trace):
        try:
            if kind is None and _pack(self.rows) != self._before:
                _save(self.project, self.rows)
        finally:
            self._held.__exit__(None, None, None)
        return False


# -- values ---------------------------------------------------------------------


def _plain(value):
    """`value` as JSON keeps it: numbers, short text, lists of them."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    number = float(value)
    return number if math.isfinite(number) else None


def same(a, b, tolerance=0.0) -> bool:
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y, tolerance) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= max(float(tolerance or 0.0), 1e-9 * max(1.0, abs(a), abs(b)))
    return a == b


def sketch(values) -> list | None:
    """The distribution of `values` at `GRID`'s percentiles, for `suggest`.
    For a caller that has the values in hand; nothing is read for it."""
    import numpy as np

    try:
        values = np.asarray(values).ravel()
        if values.size > SKETCH_VALUES:
            values = values[::values.size // SKETCH_VALUES + 1]
        values = values[np.isfinite(values)]
        if values.size < 20:
            return None
        return [float(f"{v:.6g}") for v in np.percentile(values, GRID)]
    except Exception:  # noqa: BLE001
        return None


def sketch_of_quantiles(shares, values) -> list | None:
    """The same from quantiles somebody else made: `shares` in 0..1."""
    import numpy as np

    try:
        return [float(f"{v:.6g}") for v in
                np.interp(np.asarray(GRID) / 100.0, np.asarray(shares, float), np.asarray(values, float))]
    except Exception:  # noqa: BLE001
        return None


def sketch_of_histogram(counts, edges) -> list | None:
    """The same from a histogram: `edges` one longer than `counts`."""
    import numpy as np

    try:
        counts = np.asarray(counts, float)
        total = counts.sum()
        if total <= 0 or len(edges) != len(counts) + 1:
            return None
        return sketch_of_quantiles(np.concatenate([[0.0], np.cumsum(counts) / total]), edges)
    except Exception:  # noqa: BLE001
        return None


def outline(shape) -> list | None:
    """A region small enough to keep: whole pixels, at most `MAX_POINTS`
    corners. `shape` is a ring of points or a GeoJSON (Multi)Polygon, of which
    the outer ring (of the largest part) is kept."""
    points = shape
    if isinstance(shape, dict):
        rings = shape.get("coordinates") or []
        if shape.get("type") == "MultiPolygon":
            rings = max(rings, key=lambda polygon: len(polygon[0])) if rings else []
        points = rings[0] if rings else None
    points = list(points or [])
    if not points:
        return None
    step = max(1, math.ceil(len(points) / MAX_POINTS))
    return [[round(float(p[0])), round(float(p[1]))] for p in points[::step]]


def _percentile(dist, value):
    """Where `value` is in the sketched distribution, in percent."""
    import numpy as np

    return float(np.interp(float(value), dist, GRID))


def _numbers(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    if isinstance(value, list) and value and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
        return [float(v) for v in value]
    return None


def moved(row) -> dict:
    """`{shift, direction, fraction_change}` of a row, each where it is known:
    percentile points between the value suggested and the one kept (of a pair,
    the end that moved further), and the points the positive fraction changed
    by. Arithmetic on the kept sketch; no table is read."""
    first, last = _numbers(row.get("suggested")), _numbers(row.get("kept"))
    if row.get("outcome") != ADJUSTED or first is None or last is None or len(first) != len(last):
        return {}
    dist = row.get("dist")
    if dist and len(dist) == len(GRID):
        was = [_percentile(dist, v) for v in first]
        now = [_percentile(dist, v) for v in last]
        steps = [b - a for a, b in zip(was, now)]
        far = max(range(len(steps)), key=lambda i: (abs(steps[i]), abs(last[i] - first[i])))
        out = {"shift": abs(steps[far])}
        if row.get("fraction"):
            # A gate's cells are between its two ends; a lone threshold's are above it.
            share = [(p[1] if len(p) > 1 else 100.0) - p[0] for p in (was, now)]
            out["fraction_change"] = share[1] - share[0]
    else:
        far = max(range(len(first)), key=lambda i: abs(last[i] - first[i]))
        out = {}
    out["direction"] = "up" if last[far] > first[far] else "down" if last[far] < first[far] else "none"
    return out


# -- what is said about a row ------------------------------------------------------


def subject_id(name) -> str:
    """The shipped knowledge base's id for a marker (`m:cd3`), `unrecognised`
    for any other name (one taught on this machine included), `none` for none."""
    if not name:
        return "none"
    try:
        from plexora.ai import vocabulary
        from plexora.telemetry import schema

        said = vocabulary.canonical(str(name), learned=False)
        entry = vocabulary.load()["entries"].get(said) if said else None
        found = (entry or {}).get("id")
        if found and entry.get("origin") != "learned" and schema.SUBJECT.check(found):
            return found
    except Exception:  # noqa: BLE001
        pass
    return "unrecognised"


def kb_version() -> str | None:
    try:
        from plexora.ai import vocabulary

        return str(vocabulary.load()["shipped_graph"].shipped_version)
    except Exception:  # noqa: BLE001
        return None


def _banded(value, edges, labels):
    for edge, label in zip(edges, labels):
        if value < edge:
            return label
    return labels[-1]


def band_shift(points) -> str:
    points = abs(points)
    return "none" if points < 1e-6 else _banded(points, (1, 5, 10, 25, 50),
                                                ("<1", "1-5", "5-10", "10-25", "25-50", ">50"))


def band_fraction(points) -> str:
    points = abs(points)
    return "none" if points < 1e-6 else _banded(points, (1, 5, 20, 50),
                                                ("<1", "1-5", "5-20", "20-50", ">50"))


def band_seconds(seconds) -> str:
    return _banded(max(0.0, seconds), (5, 30, 120, 600), ("<5s", "5-30s", "30s-2m", "2-10m", ">10m"))


def bands(row) -> dict:
    """What `telemetry.decision` is given for a row, the algorithm and the
    outcome aside. Every value is a band, an enum of the schema or a
    knowledge-base id; one the schema does not have is left out."""
    from plexora.telemetry import schema

    how = moved(row)
    said = {**(row.get("facts") or {}), "subject": subject_id(row.get("marker"))}
    if row.get("marker"):
        said["kb_version"] = kb_version()
    if row.get("reason"):
        said["reason"] = row["reason"]
    if "shift" in how:
        said["shift"] = band_shift(how["shift"])
    elif row["outcome"] == ACCEPTED:
        said["shift"] = "none"
    if "direction" in how:
        said["direction"] = how["direction"]
    if "fraction_change" in how:
        said["fraction_change"] = band_fraction(how["fraction_change"])
    said["edits"] = schema.band_pow2(row.get("edits") or 0)
    if row.get("changed_at") and row.get("at"):
        said["seconds"] = band_seconds(row["changed_at"] - row["at"])
    fields = schema.EVENTS["algorithm.decision"].props
    return {k: v for k, v in said.items() if k in fields and v is not None and fields[k].type.check(v)}


def _telemetry():
    from plexora.telemetry import telemetry

    return telemetry


def _may_report() -> bool:
    """Whether a decision taken now may be told, now or later."""
    telemetry = _telemetry()
    if not telemetry.enabled:
        return False
    from plexora.telemetry import config

    return telemetry.mode == config.STANDARD and bool(config.feedback_allowed(telemetry.mode))


def _tell(row):
    """Hand a settled row to telemetry. The bands are worked out on the
    telemetry writer's thread, from a copy."""
    row = dict(row)
    telemetry = _telemetry()
    if not telemetry.enabled:
        return

    def say():
        telemetry.decision(row["algorithm"], row["outcome"], **bands(row))

    telemetry.defer(say)


# -- writing ------------------------------------------------------------------------


def _live(rows, slot, subject):
    """The newest row of a slot and subject, settled or not."""
    for row in reversed(rows):
        if row.get("slot") == slot and row.get("subject") == subject:
            return row
    return None


def _close(row, now):
    """Settle one row, and say it if it may be said. A row nobody looked at
    stays open."""
    if row.get("final_at") or not row.get("seen") or not row.get("outcome"):
        return False
    row["final_at"] = now
    if not row.get("quiet") and _may_report():
        row["reported"] = True
        _tell(row)
    return True


def _decide(row, outcome, *, reason=None, kept=None, now=None, seen=False):
    row["outcome"] = outcome
    row["reason"] = reason
    row["changed_at"] = now
    if kept is not None:
        row["kept"] = kept
    if seen:
        row["seen"] = True
    if not _may_report():
        row["quiet"] = True


def _take_back(row, now):
    """A settled suggestion was undone: said once, and never a second outcome."""
    if row.get("taken_back"):
        return
    row["taken_back"] = now
    row["outcome"], row["reason"] = REVERTED, "undone"
    row["changed_at"] = now
    if row.get("reported") and _may_report():
        _tell(row)


@_quietly
def suggest(project, algorithm, subject=None, value=None, *, slot=None, marker=None, before=None,
            seen=False, tolerance=0.0, dist=None, fraction=False, session=None, facts=None):
    """An algorithm proposed `value` for `subject` (a marker's name, a region's
    id, a run's id: local, never sent). Returns the row's id.

    `marker` is the subject's marker name when it is one; `before` what was
    there; `seen` that a person asked for this very suggestion; `dist` a
    `sketch` of the distribution the value is in; `fraction` that the value
    decides which cells are positive; `facts` the schema's own enums
    (`confidence`, `tier`, `model_version`).

    The same suggestion again changes nothing; another one for the slot
    replaces the row it finds open."""
    slot, subject = slot or algorithm, "" if subject is None else str(subject)
    value, now = _plain(value), time.time()
    with _Edit(project) as rows:
        held = _live(rows, slot, subject)
        if held is not None and not held.get("final_at"):
            if held["algorithm"] == algorithm and held.get("session") == session \
                    and same(held.get("suggested"), value, tolerance):
                if seen and not held.get("seen"):
                    held["seen"] = True
                if held.get("outcome") not in (None, ACCEPTED) or (seen and not held.get("outcome")):
                    _decide(held, ACCEPTED, kept=value, now=now)
                _later(project, held)
                return held["id"]
            if not held.get("seen"):
                rows.remove(held)       # nobody looked at it: there was no decision
            else:
                if held.get("outcome") not in (REJECTED, REVERTED):
                    _decide(held, REPLACED, now=now)
                _close(held, now)
        row = {"id": uuid.uuid4().hex[:12], "algorithm": algorithm, "slot": slot, "subject": subject,
               "marker": str(marker) if marker else None, "at": now, "suggested": value,
               "before": _plain(before), "kept": None, "outcome": None, "reason": None, "edits": 0,
               "changed_at": None, "final_at": None, "reported": False, "seen": bool(seen),
               "quiet": not _may_report(), "session": session, "tolerance": float(tolerance or 0.0),
               "fraction": bool(fraction), "dist": dist, "facts": dict(facts or {})}
        if seen:
            _decide(row, ACCEPTED, kept=value, now=now)
        rows.append(row)
        _later(project, row)
        return row["id"]


@_quietly
def keep(project, slot, subject, value, *, by="user", reason=None, acted=False, imported=False):
    """`value` is what stands for the subject now. `by="user"`: a person put it
    there. `acted`: they acted on the suggestion itself (approved it), so an
    unchanged value is one they looked at.

    Unchanged is `accepted`, moved is `adjusted`; `imported` says it came from
    a file, not from the suggestion, and is `replaced`."""
    subject, value, now = "" if subject is None else str(subject), _plain(value), time.time()
    with _Edit(project) as rows:
        row = _live(rows, slot, subject)
        if row is None:
            return None
        tolerance = row.get("tolerance") or 0.0
        unmoved = same(row.get("suggested"), value, tolerance)
        if row.get("final_at"):
            # Settled: only going back to what was there before says anything.
            if not unmoved and row.get("before") is not None and not same(row.get("kept"), value, tolerance) \
                    and same(row["before"], value, tolerance):
                _take_back(row, now)
            return row["id"]
        last = row["kept"] if row.get("kept") is not None else row.get("suggested")
        changed = not same(last, value, tolerance)
        if by != "user":
            # Another program's write: neither accepted nor corrected.
            if changed:
                _decide(row, REPLACED, kept=value, now=now)
                _close(row, now)
            return row["id"]
        if changed:
            row["edits"] = int(row.get("edits") or 0) + 1
            if imported:
                outcome = REPLACED
            elif unmoved:
                outcome = ACCEPTED
            elif row.get("before") is not None and same(row["before"], value, tolerance):
                outcome, reason = REVERTED, "undone"
            else:
                outcome = ADJUSTED
            _decide(row, outcome, reason=reason, kept=value, now=now, seen=True)
        elif acted:
            # Approving what a file brought does not make it the suggestion's.
            outcome = ACCEPTED if unmoved else REPLACED if row.get("outcome") == REPLACED else ADJUSTED
            _decide(row, outcome, reason=reason, kept=value,
                    now=row.get("changed_at") or now, seen=True)
        _later(project, row)
        return row["id"]


@_quietly
def drop(project, slot, subject, outcome=REJECTED, *, reason=None, by="user", settle=False):
    """The suggestion was refused, deleted, cleared or undone. Of a settled
    row, taking it back is `reverted`, said once. With `by="agent"` a row
    nobody looked at stays one."""
    subject, now = "" if subject is None else str(subject), time.time()
    with _Edit(project) as rows:
        row = _live(rows, slot, subject)
        if row is None:
            return None
        if row.get("final_at"):
            if row.get("outcome") in (ACCEPTED, ADJUSTED):
                _take_back(row, now)
            return row["id"]
        _decide(row, outcome, reason=reason or ("undone" if outcome == REVERTED else None), now=now,
                seen=by == "user")
        if settle:
            _close(row, now)
        _later(project, row)
        return row["id"]


@_quietly
def decided(project, algorithm, subject, outcome, *, slot=None, value=None, kept=None, reason=None,
            marker=None, tolerance=0.0, facts=None, at=None, settle=False):
    """A person's decision about a suggestion that is kept somewhere else (a QC
    finding, in its result): the row and what became of it in one step. `at`:
    when it was suggested. Accepting what was adjusted before keeps the
    adjustment: the person approved their own version."""
    slot, subject, now = slot or algorithm, "" if subject is None else str(subject), time.time()
    with _Edit(project) as rows:
        row = _live(rows, slot, subject)
        if row is not None and row.get("final_at"):
            if outcome in (REJECTED, REVERTED) and row.get("outcome") in (ACCEPTED, ADJUSTED):
                _take_back(row, now)
            return row["id"]
        if row is None:
            row = {"id": uuid.uuid4().hex[:12], "algorithm": algorithm, "slot": slot, "subject": subject,
                   "marker": str(marker) if marker else None, "at": at or now, "suggested": _plain(value),
                   "before": None, "kept": None, "outcome": None, "reason": None, "edits": 0,
                   "changed_at": None, "final_at": None, "reported": False, "seen": True,
                   "quiet": not _may_report(), "session": None, "tolerance": float(tolerance or 0.0),
                   "fraction": False, "dist": None, "facts": dict(facts or {})}
            rows.append(row)
        if outcome == ADJUSTED:
            row["edits"] = int(row.get("edits") or 0) + 1
        if outcome == ACCEPTED and row.get("outcome") == ADJUSTED:
            row["seen"] = True
        else:
            _decide(row, outcome, reason=reason, kept=_plain(kept), now=now, seen=True)
        if settle:
            _close(row, now)
        _later(project, row)
        return row["id"]


@_quietly
def settle(project, slot=None, subjects=None):
    """The person is done with these: approved, locked, exported, applied.
    Every row they looked at is reported and closed; `subjects=None` is all of
    the slot's."""
    wanted, now, closed = None if subjects is None else {str(s) for s in subjects}, time.time(), 0
    with _Edit(project) as rows:
        for row in rows:
            if (slot is None or row.get("slot") == slot) and (wanted is None or row.get("subject") in wanted):
                closed += bool(_close(row, now))
    return closed


@_quietly
def rename(project, names, slots):
    """Markers or channels were renamed: the rows of `slots` go by the new
    names. A table's markers and an image's channels are renamed apart."""
    names = {str(k): str(v) for k, v in dict(names or {}).items() if k != v}
    if not names:
        return
    with _Edit(project) as rows:
        for row in rows:
            if row.get("slot") not in slots:
                continue
            if row.get("subject") in names:
                row["subject"] = names[row["subject"]]
            if row.get("marker") in names:
                row["marker"] = names[row["marker"]]


@_quietly
def convert(project, slot, fn, applies=lambda subject: True):
    """The values of a slot are in other units now (the log switch): `fn` of
    one number is that number in the new ones. A row with a value that has no
    image is dropped."""
    def turned(value):
        if isinstance(value, list):
            return [turned(v) for v in value]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(fn(value))
        return value

    with _Edit(project) as rows:
        for row in list(rows):
            if row.get("slot") != slot or not applies(row.get("subject")):
                continue
            try:
                if row.get("tolerance"):
                    first = _numbers(row.get("suggested")) or [0.0]
                    row["tolerance"] = abs(float(fn(first[0] + row["tolerance"])) - float(fn(first[0])))
                for key in ("suggested", "before", "kept", "dist"):
                    row[key] = turned(row.get(key))
            except (ValueError, TypeError, OverflowError):
                rows.remove(row)


# -- nobody settled it ---------------------------------------------------------------


def _tab_open(project) -> bool:
    try:
        from plexora.server.models import viewer_sessions

        return bool(viewer_sessions.list_sessions(str(project)))
    except Exception:  # noqa: BLE001
        return False


@_quietly
def sweep(project, *, now=None):
    """Settle what was left as it is: the project's tabs are closed and
    nothing changed for `QUIET_SECONDS`. Returns how many rows are still open
    and wait for that."""
    if _tab_open(project):
        return sum(1 for r in _load(str(project)) if _waits(r))
    now = time.time() if now is None else now
    left = 0
    with _Edit(project) as rows:
        for row in rows:
            if _waits(row) and (now - (row.get("changed_at") or row["at"]) < QUIET_SECONDS
                                or not _close(row, now)):
                left += 1
    return left


def _waits(row) -> bool:
    return bool(row.get("seen") and row.get("outcome") and not row.get("final_at"))


def _later(project, row):
    """Look at this project again when its quiet time is over. One timer for a
    project, and only while there is somebody to tell."""
    project = str(project)
    if not _waits(row) or project in _timers or not _telemetry().enabled:
        return
    if not _work.threaded():
        _unsettled.add(project)
        return
    _timers[project] = _work.daemon_timer(QUIET_SECONDS + 5, _look_again, project,
                                          name="plexora-decisions")


def _look_again(project):
    _timers.pop(project, None)
    left = sweep(project)
    if left and project not in _timers and _telemetry().enabled:
        _timers[project] = _work.daemon_timer(QUIET_SECONDS + 5, _look_again, project,
                                              name="plexora-decisions")


@_quietly
def turn():
    """What the timers do, for a process that has no threads: called every few
    minutes by the website's worker (browser/telemetry.py `tick`)."""
    for project in list(_unsettled):
        if not sweep(project):
            _unsettled.discard(project)


@_quietly
def opened(project):
    """A person opened the project: what an earlier session left unsettled
    (Plexora was closed before the quiet time was over) is settled. Called
    before the page's own tab is known."""
    if _telemetry().enabled and any(_waits(r) for r in _load(str(project))):
        now = time.time()
        with _Edit(project) as rows:
            for row in rows:
                if _waits(row) and now - (row.get("changed_at") or row["at"]) >= QUIET_SECONDS:
                    _close(row, now)


# -- reading --------------------------------------------------------------------------


def rows(project) -> list:
    """The ledger as it is kept, oldest first; `[]` for a project without one."""
    try:
        return _load(str(project))
    except Exception:  # noqa: BLE001
        return []


def export_rows(project) -> list:
    """The ledger for the research contribution: one dict for a suggestion,
    exact where the ledger is, and without a name: a marker is its shipped
    knowledge-base id or `unrecognised`, and the project, the region and the
    session are not in it. Reads only; nothing is sent."""
    out = []
    for row in rows(project):
        first, dist = _numbers(row.get("suggested")), row.get("dist")
        how = moved(row)
        out.append({
            "algorithm": row["algorithm"], "subject": subject_id(row.get("marker")),
            "outcome": row.get("outcome") if row.get("seen") else None,
            "looked_at": bool(row.get("seen")), "settled": bool(row.get("final_at")),
            "reason": row.get("reason"), "suggested": row.get("suggested"), "kept": row.get("kept"),
            "percentile": [round(_percentile(dist, v), 3) for v in first] if first and dist else None,
            "shift": how.get("shift"), "direction": how.get("direction"),
            "fraction_change": how.get("fraction_change"), "distribution": dist,
            "edits": row.get("edits") or 0,
            "seconds": round(row["changed_at"] - row["at"], 1) if row.get("changed_at") else None,
            "facts": dict(row.get("facts") or {}), "kb_version": kb_version() if row.get("marker") else None})
    return out


__all__ = ["convert", "decided", "drop", "export_rows", "keep", "opened", "outline", "rename", "rows", "settle",
           "sketch", "sketch_of_histogram", "sketch_of_quantiles", "subject_id", "suggest", "sweep", "turn"]
