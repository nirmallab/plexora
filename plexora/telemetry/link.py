"""The one tie between this install's id and an account, made by a call of its own.

An upload never says who holds the licence. At the `standard` level, on a
device with a licence, this module tells the BioCognia platform which install
id is this device's (`POST /v1/analytics/link`, authenticated by the licence
certificate the device already holds), and the platform keeps that row. The
telemetry service never sees the account; the platform never sees an upload.

The rules the client keeps, whatever the platform would accept:

- nothing is asked at any other level, without a licence, offline
  (`BIOCOGNIA_OFFLINE`), under the test suite, or while the service has not
  said that this country allows the default (config.py);
- leaving `standard` -- by choice, by an administrator, by the organisation or
  the account -- closes the link and *replaces the install id*, so what is
  counted afterwards cannot be traced through the closed row. An unlink that
  could not be delivered is kept (`telemetry.unlink_pending`) and tried again
  at every start, even when telemetry is off: it is the person's withdrawal;
- the platform's answer may only lower the level (the organisation's ceiling,
  the account's preference). It is kept in the queue's state, not in settings.

Runs on the uploader's thread, or on a short thread of its own when the level
is changed. Never on a request's, and never raises.
"""

from __future__ import annotations

import hashlib
import threading
import time

from plexora.telemetry import config, identity
from plexora.telemetry.queue import Queue

PRODUCT = "plexora"
#: How often a standing link is confirmed, so a change of the account's
#: preference or the organisation's ceiling reaches the device within a day.
CONFIRM_SECONDS = 24 * 3600
#: After a call that did not get through.
RETRY_SECONDS = 3600
STATE = "link"

_lock = threading.Lock()


def _licence():
    """`(LICENSING, state)` when this device holds a licence it can speak
    for, else None. An installed licence file has no seat to authenticate."""
    if config.under_pytest() and _client_override is None:
        return None
    if _client_override is not None:
        return _client_override
    import os

    if os.environ.get("PLEXORA_BACKEND") == "browser":
        return None  # the page holds the licence there (services/licenseClient.js)
    try:
        from biocognia import store

        from plexora.licensing import LICENSING

        state = LICENSING.peek()
        if store.offline_only() or not state.licensed or not state.certificate \
                or state.source not in ("cache", "token"):
            return None
        return LICENSING, state
    except Exception:
        return None


#: `(licensing, state)` a test puts in the place of the device's licence.
_client_override = None


def _mark(state) -> str:
    """Which licence a stored answer is about, without keeping its id."""
    return hashlib.sha256(str(getattr(state, "license_id", None)
                              or getattr(state, "certificate", "")).encode()).hexdigest()[:16]


def limits(queue) -> dict:
    """What the platform last said for the licence held now, as the keys
    `config.resolve` reads."""
    record = (queue.get_state(STATE, {}) if queue is not None else {}) or {}
    if not record:
        return {}
    return {key: record[key] for key in ("account_level", "organization_level")
            if record.get(key) in config.MODES}


def pending() -> list:
    found = config.read_prefs().get("unlink_pending")
    return [i for i in found if isinstance(i, str)][:8] if isinstance(found, list) else []


def sync(telemetry, *, force=False) -> str:
    """Bring the link in step with the level in force. Returns a word:
    `linked`, `unlinked`, `fresh`, `refused`, `none`, `failed`."""
    if not _lock.acquire(blocking=force, timeout=10 if force else -1):
        return "fresh"
    try:
        return _sync(telemetry, force)
    except Exception:
        config.debug("the account link could not be updated")
        return "failed"
    finally:
        _lock.release()


def _sync(telemetry, force) -> str:
    if telemetry.queue is None and not Queue().path.exists():
        return "none"  # nothing was ever counted here: do not create the file
    queue = telemetry.queue or telemetry.open_queue()
    if queue is None:
        return "failed"
    record = queue.get_state(STATE, {}) or {}
    held = _licence()
    resolved = config.resolve(server=telemetry.server_state(queue))
    if resolved.source in ("server", "paused", "testing", "error"):
        return "none"  # stopped for a while, not withdrawn
    mode = resolved.mode
    linked_id = record.get("install_id") if record.get("linked") else None

    if mode != config.STANDARD:
        done = "none"
        if linked_id:
            _withdraw(telemetry, queue, record, linked_id)
            done = "unlinked"
        return _deliver(held) or done
    delivered = _deliver(held)
    if held is None:
        if record:
            # The licence is gone (released, removed): the platform closed the
            # link with the seat, and its last answer is about nobody here.
            queue.set_state(STATE, None)
            telemetry.reconfigure()
        return delivered or "none"

    licensing, state = held
    call = getattr(_library(), "link_analytics", None)
    if call is None:
        return "none"  # an older BioCognia client
    install = identity.install_id(mint=True)
    now = time.time()
    current = (record.get("licence") == _mark(state) and record.get("install_id") == install)
    if current and not force and now < float(record.get("next") or 0):
        return "fresh"
    from plexora.telemetry import environment

    answer = call(licensing, install, config.STANDARD, environment.plexora_version(),
                  "explicit" if config.explicit() else "notice",
                  notice_version=config.NOTICE_VERSION, internal=identity.internal())
    if answer is None or answer.reason in _UNDELIVERED:
        queue.set_state(STATE, {**(record if current else {}), "licence": _mark(state),
                                "install_id": install, "next": now + RETRY_SECONDS})
        return "failed"
    fresh = {"linked": bool(answer.linked), "licence": _mark(state), "install_id": install,
             "next": now + CONFIRM_SECONDS, "reason": str(answer.reason or "")[:32]}
    if answer.level_max in config.MODES:
        fresh["organization_level"] = answer.level_max
    if answer.account_level in config.MODES:
        fresh["account_level"] = answer.account_level
    queue.set_state(STATE, fresh)
    telemetry.reconfigure()
    if telemetry.mode != config.STANDARD and fresh["linked"]:
        _withdraw(telemetry, queue, fresh, install)
        return _deliver(held) or "unlinked"
    return "linked" if fresh["linked"] else "refused"


def _library():
    """`biocognia.client`, whose two calls never raise."""
    if _library_override is not None:
        return _library_override
    from biocognia import client

    return client


#: Reasons that mean the question did not reach an answer.
_UNDELIVERED = ("offline", "unreachable", "unsupported", "error")
_library_override = None


def _withdraw(telemetry, queue, record, linked_id):
    """Remember the unlink before anything else, then become a new install."""
    config.write_prefs(unlink_pending=list(dict.fromkeys([*pending(), linked_id])))
    # The limits stay: an account set to anonymous must not read as unset, be
    # linked again and be withdrawn again, once a day.
    queue.set_state(STATE, {**{k: record[k] for k in ("account_level", "organization_level")
                               if k in record}})
    replace_install(telemetry, queue)


def replace_install(telemetry, queue):
    """A new install id and session id, with nothing queued or held in memory
    under the old ones."""
    old_session = identity.session_id()
    identity.reset_install_id()
    telemetry.forget_session(old_session)
    if queue is not None:
        queue.clear()
        queue.set_state("token", None)


def _deliver(held) -> str | None:
    """Send the unlinks that are waiting. `unlinked` when there were any and
    all went."""
    waiting = pending()
    if not waiting or held is None:
        return None
    licensing, _state = held
    call = getattr(_library(), "unlink_analytics", None)
    if call is None:
        return None
    left = []
    for install in waiting:
        answer = call(licensing, install)
        if answer is None or answer.reason is not None:
            left.append(install)
    config.write_prefs(unlink_pending=left or None)
    return "failed" if left else "unlinked"


def sync_soon(telemetry):
    """`sync` on a thread of its own, for a request that changed the level.
    Returns the thread, or None where there are none (the website)."""
    from plexora import _work

    if config.under_pytest() or not _work.threaded():
        return None
    thread = threading.Thread(target=sync, args=(telemetry,), kwargs={"force": True},
                              name="plexora-telemetry-link", daemon=True)
    thread.start()
    return thread


def status(queue) -> dict:
    record = (queue.get_state(STATE, {}) if queue is not None else {}) or {}
    return {"linked": bool(record.get("linked")), "reason": record.get("reason") or None,
            "licensed": _licence() is not None, "unlink_pending": len(pending()),
            **{k: record.get(k) for k in ("account_level", "organization_level")}}


__all__ = ["limits", "pending", "replace_install", "status", "sync", "sync_soon"]
