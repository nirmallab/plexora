"""What the Settings page and `plexora telemetry` show: the mode and why, and
exactly what the next upload would contain."""

from __future__ import annotations

import time

from plexora.telemetry import batch, config, identity, link, redact, uploader
from plexora.telemetry.client import telemetry

#: How often a browser tab posts its aggregate to the local server.
INGEST_INTERVAL_S = 300


def resolved():
    return config.resolve(server=telemetry.server_state())


def _choice(current, prefs, consent_required) -> dict:
    """The mode and what the notice and the Settings page say about it."""
    due = current.source in ("notice", "default") and not config.notice_seen(prefs)
    return {
        "mode": current.mode,
        "source": current.source,
        "ceiling": current.ceiling,
        "enabled": telemetry.enabled,
        # What the person picked, which a rule may be holding down.
        "chosen": prefs.get("mode") if prefs.get("mode") in config.MODES else None,
        # Due once, until answered. Not when the level is somebody else's to
        # set, nor to somebody who has already picked one.
        "notice_pending": due and consent_required is not None,
        # The service has not said yet which notice applies here; ask again.
        "notice_waiting": due and consent_required is None,
        # Here the default is not enough: the notice asks, and until it is
        # answered nothing but anonymous counts is sent.
        "consent_required": consent_required,
        "ingest_interval_s": INGEST_INTERVAL_S,
        # So a tab labels a third-party plugin exactly as the server does;
        # this map never leaves the machine.
        "plugin_labels": plugin_labels(),
    }


def status(brief=False) -> dict:
    """The mode and why. `brief` is what every tab asks at page load: it
    touches no SQLite (the queue's lock is the writer thread's), only the
    settings file and what this process already holds in memory."""
    prefs = config.read_prefs()
    if brief:
        current = telemetry.resolved if telemetry._started else config.resolve()
        return _choice(current, prefs, telemetry.consent_required)
    server = telemetry.server_state()
    current = config.resolve(server=server)
    queue = telemetry.queue
    policy = config.managed_policy()
    return {
        **_choice(current, prefs, server.get("consent_required")),
        "feedback": prefs.get("feedback") is not False,
        "markers": prefs.get("markers") is not False,
        "feedback_locked": policy.get("feedback") is False,
        "markers_locked": policy.get("markers") is False,
        "paused_until": prefs.get("paused_until") if current.source == "paused" else None,
        "install_id": identity.install_id(mint=False),
        "session_id": identity.session_id(),
        "internal": identity.internal(),
        "run_class": identity.run_class(),
        "endpoint_configured": bool(config.endpoint()),
        "pending": queue.pending() if queue is not None else {},
        "uploader": uploader.status(queue),
        "link": link.status(queue),
    }


def plugin_labels() -> dict:
    """`{plugin name: telemetry label}` for the plugins and tools mounted."""
    import sys

    labels = {}
    try:
        from plexora.server import plugins as registry

        app = getattr(sys.modules.get("plexora"), "app", None)
        if app is not None:
            for plugin in registry.tools(app):
                labels[plugin.name] = identity.owner_label(plugin.name)
    except Exception:
        pass
    return labels


def set_mode(mode) -> dict:
    if mode not in config.MODES:
        raise ValueError(f"mode must be one of {', '.join(config.MODES)}")
    config.write_prefs(mode=mode, notice_shown=True, notice_version=config.NOTICE_VERSION,
                       paused_until=None, chosen_at=time.time())
    config.share_choice(level=mode, explicit=True, notice_version=config.NOTICE_VERSION, paused_until=None)
    telemetry.reconfigure()
    link.sync_soon(telemetry)
    return status()


def set_switches(**changes) -> dict:
    """The `feedback` and `markers` switches."""
    wanted = {k: v for k, v in changes.items() if k in ("feedback", "markers")}
    if not wanted or any(not isinstance(v, bool) for v in wanted.values()):
        raise ValueError("expected feedback or markers, true or false")
    config.write_prefs(**wanted)
    config.share_choice(**wanted)
    return status()


def pause(days) -> dict:
    """Stop for `days` (None: until turned on again; 0: resume now)."""
    if days is not None and (isinstance(days, bool) or not isinstance(days, (int, float))
                             or not 0 <= days <= 366):
        raise ValueError("expected a number of days, up to 366")
    until = config.PAUSED_FOR_GOOD if days is None else (
        time.time() + days * 86400 if days else None)
    config.write_prefs(paused_until=until)
    config.share_choice(paused_until=until)
    telemetry.reconfigure()
    return status()


def notice_seen() -> dict:
    config.write_prefs(notice_shown=True, notice_version=config.NOTICE_VERSION)
    config.share_choice(notice_version=config.NOTICE_VERSION)
    telemetry.reconfigure()
    return status()


def reset() -> dict:
    """A new install id (and session id), and nothing queued or held in
    memory under the old one."""
    queue = telemetry.queue or telemetry.open_queue()
    link.replace_install(telemetry, queue)
    link.sync_soon(telemetry)
    return status()


def marker_names() -> list:
    """What marker discovery would report from the datasets opened by this
    server: `[{name, key, status}]`."""
    try:
        from plexora.telemetry import markers

        return list(markers.waiting())
    except Exception:
        return []


def preview() -> dict:
    """The body the next upload would send -- every queued row, the open
    window and the in-memory aggregate included -- built by the same code as
    the real thing."""
    current = resolved()
    mode = current.mode if current.mode != config.OFF else config.ANONYMOUS
    queue = telemetry.queue or telemetry.open_queue()
    counter_rows, records = queue.snapshot(include_open=True) if queue is not None else ([], [])
    live_counters, live_records = telemetry.live_rows()
    events, _used_c, _used_r, dropped = batch.build_events(
        list(counter_rows) + live_counters, list(records) + live_records, mode,
        redact.personal_names())
    body = batch.body("preview", telemetry.client_block(mode), events)
    return {"mode": current.mode, "would_send": current.mode != config.OFF
            and bool(config.endpoint()), "dropped": dropped, "body": body}
