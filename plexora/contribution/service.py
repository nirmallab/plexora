"""Sending, listing and withdrawing: the only module here that uses the network.

`preview` keeps the bundle it made in memory; `send` takes the digest the page
was shown and sends that object, or refuses. Each send checks both keys again
and asks the platform for the licence as it is now, so an organisation that took
its agreement back stops the next contribution and not one weeks later.
"""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from plexora.contribution import bundle as bundles
from plexora.contribution import permission, record
from plexora.contribution.permission import NotAllowed

DEFAULT_SERVER = "https://contrib.biocognia.com"
ENV_SERVER = "PLEXORA_CONTRIBUTION_SERVER"
#: A preview older than this is made again before it is sent.
KEEP_SECONDS = 1800
TIMEOUT = 30
UPLOAD_TIMEOUT = 300

_previews: dict = {}
_lock = threading.Lock()
_sending = threading.Lock()


class SendFailed(Exception):
    """The service refused or could not be reached; the text is shown."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


# -- the preview --------------------------------------------------------------------


def preview(project) -> bundles.Bundle:
    made = bundles.build(project)
    with _lock:
        _previews.clear()   # one at a time: a bundle can be 25 MB
        _previews[project.name] = made
    return made


def previewed(name, sha256=None):
    """The bundle that was shown, or None when it is gone, old or another one."""
    with _lock:
        held = _previews.get(name)
    if held is None or time.time() - held.made_at > KEEP_SECONDS or (sha256 and held.sha256 != sha256):
        return None
    return held


def discard(name) -> None:
    with _lock:
        _previews.pop(name, None)


# -- the network ----------------------------------------------------------------------


def _server() -> str:
    from biocognia import store

    base = (os.environ.get(ENV_SERVER) or DEFAULT_SERVER).rstrip("/")
    if store.offline_only():
        raise SendFailed("BIOCOGNIA_OFFLINE is set, so no network call is made.")
    if not store.is_secure_url(base):
        raise SendFailed("The contribution service's address is not https.")
    return base


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _call(method, path, body: bytes, *, token=None, timeout=TIMEOUT) -> dict:
    headers = {"Content-Type": "application/zip" if token else "application/json",
               "Accept": "application/json", "User-Agent": "plexora"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{_server()}{path}", data=body, method=method, headers=headers)
    try:
        # A redirect would carry the certificate or the bundle to another address.
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            answer = json.loads(response.read(1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            said = json.loads(exc.read(64 * 1024).decode("utf-8"))["error"]["message"]
        except Exception:  # noqa: BLE001
            said = f"the service answered {exc.code}"
        raise SendFailed(f"Refused: {said}", exc.code) from None
    except (OSError, ValueError, http.client.HTTPException):
        raise SendFailed("The contribution service could not be reached.") from None
    if not isinstance(answer, dict):
        raise SendFailed("The contribution service answered with something unexpected.")
    return answer


def _identity() -> dict:
    """The licence's own proof of the organisation. Works for a lapsed licence:
    withdrawing never depends on paying, on the terms or on a policy."""
    from biocognia import environment

    from plexora.licensing import LICENSING, PRODUCT

    state = LICENSING.peek()
    if not state.certificate or state.certificate_type != "env":
        raise SendFailed("This device holds no licence, so the service cannot tell whose contribution it is.")
    return {"product": PRODUCT.id, "certificate": state.certificate, "binding": environment.binding()}


def _still_agreed(project) -> str:
    """The terms as the platform says them now, or a refusal."""
    from plexora.licensing import LICENSING

    if LICENSING.refresh_now(reason="contribution", manual=True) not in ("ok", "renewed"):
        raise SendFailed("The licence could not be checked, so nothing was sent.")
    return permission.require_enabled(project)


def _path(contribution_id, end) -> str:
    return f"/v1/contributions/{urllib.parse.quote(str(contribution_id), safe='')}/{end}"


# -- what a person asks for ---------------------------------------------------------------


def send(project, sha256: str) -> dict:
    """Send the bundle that was shown. Only ever called by the Send button's route."""
    if not _sending.acquire(blocking=False):
        raise NotAllowed("sending", "A contribution is being sent already.")
    try:
        return _send(project, sha256)
    finally:
        _sending.release()


def _send(project, sha256: str) -> dict:
    permission.require_enabled(project)
    held = previewed(project.name, sha256)
    if held is None:
        raise NotAllowed("preview_first", "Preview the contribution again before sending it.")
    if _still_agreed(project) != held.terms:
        raise NotAllowed("preview_first", "The terms have changed. Preview the contribution again.")
    counts = held.counts()
    made = _call("POST", "/v1/contributions", json.dumps({
        **_identity(), "schema": bundles.SCHEMA, "sha256": held.sha256, "bytes": len(held.data),
        **counts}).encode("utf-8"))
    try:
        contribution_id, token = str(made["id"]), str(made["upload"]["token"])
    except (KeyError, TypeError):
        raise SendFailed("The contribution service answered with something unexpected.") from None
    entry = {"id": contribution_id, "at": int(time.time()), "terms": held.terms, "counts": counts,
             "bytes": len(held.data), "status": "unfinished", "places": held.places}
    # Written first: whatever happens to the upload, there is something to withdraw.
    record.note(project.name, entry)
    try:
        _call("PUT", _path(contribution_id, "bundle"), held.data, token=token, timeout=UPLOAD_TIMEOUT)
    except SendFailed:
        # The answer may be what was lost, not the bundle: take it back either way.
        try:
            _call("POST", _path(contribution_id, "withdraw"), json.dumps(_identity()).encode("utf-8"))
        except SendFailed:
            raise SendFailed("The upload did not finish. Withdraw it below, then try again.") from None
        record.forget(project.name, contribution_id)
        raise
    record.note(project.name, {"id": contribution_id, "status": "sent"})
    discard(project.name)
    return {**entry, "status": "sent"}


def withdraw(name, contribution_id: str) -> dict:
    """Delete one contribution at the service. Needs none of the keys."""
    held = next((e for e in record.sent(name) if e.get("id") == contribution_id), None)
    if held is None:
        raise NotAllowed("unknown", "This project made no such contribution.")
    if held.get("status") != "withdrawn":
        _call("POST", _path(contribution_id, "withdraw"), json.dumps(_identity()).encode("utf-8"))
        record.note(name, {"id": contribution_id, "status": "withdrawn", "withdrawn_at": int(time.time()),
                           "places": []})
    return next(e for e in record.sent(name) if e.get("id") == contribution_id)
