"""What is counted of licensing: that an activation was tried and how it ended,
that a locked feature was met, that checkout was opened.

Never which licence, plan or account, and nothing a person typed: a key, a
code or a refusal's sentence does not reach telemetry. A sign-in code waiting
for its approval is held in memory, to know its own end when it is polled
again, and nowhere else. Nothing here raises, and nothing changes what the
licence routes answer.

In server/ because plexora/licensing never imports telemetry. Used by
routes/license_routes.py (Plexora's licence) and the SCIMAP Pro
licence routes of the notebook; on the website the page tells the ends of the
activations it makes (`POST /license/usage`).
"""

from __future__ import annotations

import atexit
import contextlib
import functools
import threading
import time

FEATURE = "app.licence.activate"
FLOW = "activation"

#: Codes that say the question did not get an answer; any other is a refusal.
UNANSWERED = frozenset({"unreachable", "offline_refused", "no_server", "bad_response", "insecure_server",
                        "license_error", "rate_limited", "signing_unavailable"})
#: Codes for input that was never sent, and for a product that is not here.
NOT_TRIED = frozenset({"invalid_input", "not_installed"})
#: Sign-ins remembered at once: a person has one.
MAX_WAITING = 8

_lock = threading.Lock()
#: code -> (when it was asked for, when it lapses), monotonic seconds.
_waiting: dict = {}
_exit_hook = [False]


def _telemetry():
    from plexora.telemetry import telemetry

    return telemetry


def _quiet(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            telemetry = _telemetry()
            return fn(telemetry, *args, **kwargs) if telemetry.enabled else None
        except Exception:  # noqa: BLE001 -- counting never breaks licensing
            return None
    return wrapper


def outcome_of(code) -> str:
    if code == "expired":
        return "abandoned"
    return "failed" if not code or code in UNANSWERED else "refused"


@_quiet
def ended(telemetry, outcome, seconds, *, approved=False, began=False):
    """One activation is over. `approved`: it went through the sign-in page.
    `began`: its start was not told before."""
    if began:
        telemetry.flow(FLOW, "open", "start")
    telemetry.run(FEATURE, outcome, seconds)
    at = "start"
    if approved and outcome == "ok":
        telemetry.flow(FLOW, at, "approve")
        at = "approve"
    telemetry.flow(FLOW, at, "completed" if outcome == "ok" else "abandoned")


@contextlib.contextmanager
def activation():
    """A key, an activation code or a licence file, exchanged in one call."""
    since = time.monotonic()
    try:
        yield
    except Exception as exc:
        code = getattr(exc, "code", None)
        if code not in NOT_TRIED:
            ended(outcome_of(code), time.monotonic() - since, began=True)
        raise
    ended("ok", time.monotonic() - since, began=True)


@_quiet
def sign_in_started(telemetry, code, expires_in):
    """A sign-in was started. One still waiting is given up for it."""
    now = time.monotonic()
    with _lock:
        given_up = list(_waiting.values())
        _waiting.clear()
        _waiting[str(code)] = (now, now + float(expires_in or 900))
        if not _exit_hook[0]:
            _exit_hook[0] = True
            atexit.register(give_up)
    for since, until in given_up:
        ended("abandoned", min(now, until) - since)
    telemetry.flow(FLOW, "open", "start")


@_quiet
def sign_in_ended(telemetry, code, exc=None):
    """The poll of `code` was answered: approved, or refused with `exc`. A
    poll that did not get through is asked again, so it ends nothing."""
    refusal = getattr(exc, "code", None)
    if exc is not None and refusal in UNANSWERED | NOT_TRIED:
        return
    with _lock:
        held = _waiting.pop(str(code), None)
    if held is None:
        return
    ended("ok" if exc is None else outcome_of(refusal), time.monotonic() - held[0], approved=exc is None)


@_quiet
def give_up(telemetry):
    """Plexora is closing: a sign-in nobody approved was left."""
    now = time.monotonic()
    with _lock:
        left = list(_waiting.values())
        _waiting.clear()
    for since, until in left:
        ended("abandoned", min(now, until) - since)


@_quiet
def link_soon(telemetry):
    """The device's licence is new or was just confirmed: the account link follows it now, not within a day."""
    from plexora.telemetry import link

    link.sync_soon(telemetry)


#: The feature a lock on this entitlement stands before: the page knows the entitlement a refusal named.
BY_ENTITLEMENT = {
    "ai": "ai.session.run", "ai:chat": "ai.chat.turn", "ai:gating": "gating.session.run",
    "ai:qc": "qc.session.run", "volume": "view.volume.open", "volume:surfaces": "surface.model.create",
    "plugin:video_studio": "video.project.create",
}


def _feature(name):
    """The catalogue's id for `name`, an id or an entitlement; None for any other word."""
    from plexora.telemetry import catalogue

    name = BY_ENTITLEMENT.get(name, name)
    return name if name in catalogue.FEATURES else None


@_quiet
def locked(telemetry, feature=None):
    """A feature this licence does not carry was opened and explained."""
    telemetry.use("app.locked.open")
    feature = _feature(feature)
    if feature:
        telemetry.friction(feature, "lock_shown")
    telemetry.milestone("first_lock")


@_quiet
def lock_clicked(telemetry, feature=None):
    """The way on from a lock was taken: Add licence, Start a trial."""
    feature = _feature(feature)
    if feature:
        telemetry.friction(feature, "lock_clicked")


@_quiet
def checkout(telemetry):
    """The pricing, trial or purchase page was opened."""
    telemetry.use("app.checkout.open")
    telemetry.milestone("first_checkout")


def _reset_for_tests():
    with _lock:
        _waiting.clear()
