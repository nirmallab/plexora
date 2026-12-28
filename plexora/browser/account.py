"""The website's half of the account link (plexora/telemetry/link.py).

On a desktop one process holds the licence, the level and the network, and
link.py is the whole of it. On the website the page holds the licence and
speaks to the platform (services/licenseClient.js `linkAccount`), and Python
holds the level, the install id and what the platform last said. So the page
asks here what is due, makes the calls, and brings the answers back; the rules
are link.py's, and so is the record.

`turn(telemetry, told)` is one step of that. `told` is {} (what is due?),
`{unlinked: [install id]}` (these were delivered), or the platform's answer
about one install id: `{install_id, linked, reason, organization_level,
account_level}`. The answer:

    {success, kept, mode,
     link:   null, or what `POST /v1/analytics/link` should say of this install,
     unlink: [install ids whose link is still to be closed]}

Only the tab whose queue is the one kept (browser/telemetry.py) does any of
it: another tab's record would be forgotten with the tab, and the platform
asked again by every tab opened.
"""

from __future__ import annotations

import time


def _held():
    """This browser's licence, from the files the page wrote, when it can
    speak for itself; else None. As link.py's `_licence`."""
    from plexora.licensing import LICENSING

    state = LICENSING.peek()
    if not state.licensed or not state.certificate or state.source not in ("cache", "token"):
        return None
    return state


def turn(telemetry, told=None) -> dict:
    from plexora.browser import telemetry as website
    from plexora.telemetry import config, link

    told = told if isinstance(told, dict) else {}
    kept = bool(website._kept) and telemetry.queue is not None
    if kept:
        delivered = told.get("unlinked")
        if isinstance(delivered, list) and delivered:
            config.write_prefs(unlink_pending=[i for i in link.pending() if i not in delivered] or None)
        due = _turn(telemetry, told)
    else:
        due = None
    return {"success": True, "kept": kept, "mode": config.resolve(server=telemetry.server_state()).mode,
            "link": due, "unlink": link.pending() if kept else []}


def _turn(telemetry, told) -> dict | None:
    from plexora.telemetry import config, environment, identity, link

    queue = telemetry.queue
    held = _held()
    if isinstance(told.get("install_id"), str) and held is not None:
        _answered(telemetry, queue, held, told)
    resolved = config.resolve(server=telemetry.server_state(queue))
    if resolved.source in ("server", "paused", "testing", "error"):
        return None  # stopped for a while, not withdrawn
    record = queue.get_state(link.STATE, {}) or {}
    if resolved.mode != config.STANDARD:
        if record.get("linked") and record.get("install_id"):
            link._withdraw(telemetry, queue, record, record["install_id"])
        return None
    if held is None:
        if record:
            queue.set_state(link.STATE, None)
            telemetry.reconfigure()
        return None
    install = identity.install_id(mint=True)
    current = record.get("licence") == link._mark(held) and record.get("install_id") == install
    if current and time.time() < float(record.get("next") or 0):
        return None
    due = {"install_id": install, "level": config.STANDARD, "app_version": environment.plexora_version(),
           "notice_version": config.NOTICE_VERSION, "consent": "explicit" if config.explicit() else "notice"}
    if identity.internal():
        due["internal"] = True
    return due


def _answered(telemetry, queue, held, told):
    """The platform's answer about `install_id`, kept as link.py keeps it."""
    from plexora.telemetry import config, identity, link

    install = told["install_id"]
    linked = told.get("linked") is True
    reason = str(told.get("reason") or "")[:32]
    if install != identity.install_id(mint=False):
        # The id was replaced while the page was asking: that link is nobody's.
        if linked and identity._ID.fullmatch(install):
            config.write_prefs(unlink_pending=list(dict.fromkeys([*link.pending(), install])))
        return
    record = queue.get_state(link.STATE, {}) or {}
    current = record.get("licence") == link._mark(held) and record.get("install_id") == install
    now = time.time()
    if not linked and reason in link._UNDELIVERED:
        queue.set_state(link.STATE, {**(record if current else {}), "licence": link._mark(held),
                                     "install_id": install, "next": now + link.RETRY_SECONDS})
        return
    fresh = {"linked": linked, "licence": link._mark(held), "install_id": install,
             "next": now + link.CONFIRM_SECONDS, "reason": reason}
    for key in ("organization_level", "account_level"):
        if told.get(key) in config.MODES:
            fresh[key] = told[key]
    queue.set_state(link.STATE, fresh)
    telemetry.reconfigure()
