"""The local end of licensing: what the Settings page and the Pro-feature
modal ask, and the few things they can change.

- `GET  /license/status` -- plan, state, grants, dates; whether the BioCognia
  platform is reachable by configuration; where the portal, the trial page and
  the pricing page are. Never the certificate, never a code, never a token. No network: a page
  load must not wait on the platform.
- `POST /settings/license/connect` `{name?, cluster?, trial?}` -- Connect this
  device: start the device flow. Answers `{code, verify_url, interval,
  expires_in}`; the page shows the code and the link and polls.
- `POST /settings/license/connect/poll` `{code}` -- `{pending: true}` until the
  person approves at account.biocognia.com, then the certificates are saved
  and the status comes back.
- `POST /settings/license/activate` `{credential, name?, cluster?}` -- the
  seat's licence key from the portal (`BIOC-XXXX-XXXX-XXXX-XXXX`), a one-time
  activation code (`BIOC-XXXX-XXXX`) or a `BIOCT1_` token, exchanged for this
  device's certificate.
- `POST /settings/license/install` `{certificate}` -- an offline licence file's
  text, or a bare `BIOC1` certificate.
- `POST /settings/license/refresh` -- check with the platform now.
- `POST /settings/license/deactivate` -- release this device, then remove.
- `POST /settings/license/remove` -- remove the local licence (no network).
- `GET  /settings/license/account` -- who this device is signed in as (email,
  name, organisation), asked of the platform each time for the Account page.
- `POST /settings/license/forget` -- the website's "Forget this browser"
  (release, then clear what the browser keeps). Answered by the page there;
  anywhere else there is no browser to forget.

On the website (`PLEXORA_BACKEND=browser`) the page holds the licence (client
services/licenseClient.js, plan D8): it answers every change and the account
itself (`PAGE_ENDPOINTS`, class "js" in plexora/browser/routes.py) and writes
the files this process reads (plexora/browser/licence.py). Here those routes
only say so: Python there never talks to the platform.

Sign-in, seats and payment happen only at account.biocognia.com; Plexora
holds no account and never sees a password. The person's own email is shown
on the Account page and kept nowhere: not on disk, not in a log, not in
telemetry, and not in any capability an agent or a model can call (the
platform's invariant 1).

Every mutation, and the account, answers this machine only unless the server
has an auth token, exactly like the agent control plane: a neighbour on the
network must not be able to install, swap or release somebody's licence, or
read whose it is, because the tiles happen to be reachable.

Nothing here is needed for anything Free, and nothing Free calls it.
"""

from __future__ import annotations

import ipaddress
import os
import re

from flask import Blueprint, current_app, jsonify, request

from plexora.server import licence_usage as usage

license_bp = Blueprint("license", __name__)

#: What the page answers on the website: every change, and the account.
PAGE_ENDPOINTS = frozenset({
    "license.license_connect", "license.license_connect_poll", "license.license_activate",
    "license.license_install", "license.license_refresh", "license.license_deactivate",
    "license.license_remove", "license.license_forget", "license.license_account",
})


def _on_the_website() -> bool:
    return os.environ.get("PLEXORA_BACKEND") == "browser"

_CERTIFICATE = re.compile(r"BIOC1\.[A-Za-z0-9]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
#: A device-flow or portal code as the platform prints it (`BIOC-7F3K-9Q2M`).
_CODE = re.compile(r"^BIOC-[A-Z0-9]{4}(?:-[A-Z0-9]{4}){1,4}$")

#: What the credential field accepts, as a sanity bound before any parsing.
MAX_CREDENTIAL = 128
MAX_CERTIFICATE_TEXT = 64 * 1024


def _local_or_token():
    if current_app.config.get("PLEXORA_AUTH_TOKEN"):
        return None
    try:
        if ipaddress.ip_address(request.remote_addr or "").is_loopback:
            return None
    except ValueError:
        pass
    return jsonify(success=False, error="licence changes are accepted from this machine only"), 403


@license_bp.before_request
def _guard():
    if _on_the_website() and request.endpoint in PAGE_ENDPOINTS:
        # The page answers these (backend.js, class "js"); one reaching Python
        # means the page's licence client is not running.
        return jsonify(success=False, code="page_licence",
                       error="This page keeps the licence, and its licence client is not running. "
                             "Reload the page."), 409
    if request.endpoint == "license.license_usage":
        return None  # changes no licence: a person in a browser elsewhere is counted like any other
    if request.method != "GET" or request.endpoint == "license.license_account":
        return _local_or_token()
    return None


def _body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def status_payload() -> dict:
    """The status every licence surface shows. Safe to render into a page."""
    from biocognia import store

    from plexora import licensing, links
    from plexora.licensing import LICENSING, PRODUCT, manifest, switches

    try:
        info = licensing.describe(network=False)
    except Exception:
        # Licensing never breaks a page: an unexpected failure reads as Free,
        # which is what it would resolve to.
        from biocognia.models import free_state

        info = licensing.describe(state=free_state(PRODUCT.id, PRODUCT.free_limits,
                                                   "unreadable_file", state="invalid"))
    # What each root grants on this licence ("External MCP access: Not
    # included"), so Settings lists what a licence lacks as well as has --
    # less what the platform holds back from every licence (Plexora 3D and
    # Video Studio until they are released), which no licence has.
    known = switches.for_page()
    info["unlocks"] = manifest.unlocks(info.get("entitlements"), paid=bool(info.get("paid")), held=known["off"])
    info["service_configured"] = bool(store.server_url())
    info["offline_only"] = store.offline_only()
    info["portal_url"] = store.portal_url()
    # The portal's trial page, or "" where the page could not finish the job:
    # offline, a build with no platform to connect to afterwards, or trials
    # switched off on the platform (Settings then offers none).
    info["trial_offered"] = bool(known["trial"])
    info["trial_url"] = (store.portal_url(f"start?product={PRODUCT.id}")
                         if info["service_configured"] and not info["offline_only"] and known["trial"] else "")
    # Where Pro is bought: the pricing page, then checkout in the portal. A
    # page on the website, so it stands even offline -- a bought licence can
    # still reach an air-gapped machine as a licence file.
    info["pricing_url"] = links.PRICING_URL
    info["license_dir"] = str(LICENSING.store.path.parent)
    return info


def _refusal(exc, status=400):
    return jsonify(success=False, error=str(exc), code=getattr(exc, "code", "license_error"),
                   license=status_payload()), status


def _kind(body):
    return "cluster" if body.get("cluster") else None


def _name(body):
    return str(body.get("name") or "").strip()[:80] or None


@license_bp.route("/license/status", methods=["GET"])
def license_status():
    return jsonify(success=True, license=status_payload())


#: `POST /license/usage`'s events that end an activation the page made (the website's).
_ACTIVATIONS = ("ok", "failed", "refused", "abandoned")


@license_bp.route("/license/usage", methods=["POST"])
def license_usage():
    """What only the page sees of licensing, for the usage counts
    (server/licence_usage.py): `{event, feature?}`, `event` being `locked` (a
    locked feature was opened), `lock_clicked` (its way on was taken) or
    `checkout` (the pricing, trial or purchase page was opened). On the
    website also `activation` with `{outcome, seconds, approved}`: the page
    makes the activations there."""
    body = _body()
    event, feature = body.get("event"), str(body.get("feature") or "")
    if event == "locked":
        usage.locked(feature)
    elif event == "lock_clicked":
        usage.lock_clicked(feature)
    elif event == "checkout":
        usage.checkout()
    elif event == "activation" and _on_the_website() and body.get("outcome") in _ACTIVATIONS:
        seconds = body.get("seconds")
        usage.ended(body["outcome"], float(seconds) if isinstance(seconds, (int, float)) else 0.0,
                    approved=body.get("approved") is True, began=True)
    return "", 204


@license_bp.route("/settings/license/connect", methods=["POST"])
def license_connect():
    """Connect this device: a short code the person approves in the portal."""
    from plexora.licensing import LICENSING, LicenseError

    body = _body()
    try:
        started = LICENSING.client.activate_start(kind=_kind(body), name=_name(body),
                                                  trial=bool(body.get("trial")))
    except LicenseError as exc:
        return _refusal(exc)
    from biocognia import store

    usage.sign_in_started(started["code"], started.get("expires_in"))
    return jsonify(success=True, code=started["code"],
                   verify_url=started.get("verify_url") or store.portal_url("activate"),
                   interval=max(1, int(started.get("interval") or 5)),
                   expires_in=int(started.get("expires_in") or 900))


@license_bp.route("/settings/license/connect/poll", methods=["POST"])
def license_connect_poll():
    from plexora.licensing import LICENSING, LicenseError

    code = str(_body().get("code") or "").strip().upper()
    if not _CODE.match(code):
        return jsonify(success=False, error="That is not a connection code."), 400
    try:
        answer = LICENSING.client.activate_poll(code)
    except LicenseError as exc:
        usage.sign_in_ended(code, exc)
        return _refusal(exc, 410 if getattr(exc, "code", "") in ("expired", "denied") else 400)
    if answer.get("status") == "pending":
        return jsonify(success=True, pending=True, retry_after=answer.get("retry_after"))
    LICENSING.save_certificates(answer, credential=None, source="activation")
    LICENSING.reload(network=False)
    usage.sign_in_ended(code)
    usage.link_soon()
    return jsonify(success=True, pending=False, license=status_payload())


@license_bp.route("/settings/license/activate", methods=["POST"])
def license_activate():
    from plexora.licensing import LICENSING, LicenseError

    body = _body()
    credential = str(body.get("credential") or "").strip()
    if not credential or len(credential) > MAX_CREDENTIAL:
        return jsonify(success=False,
                       error="Enter your licence key from account.biocognia.com "
                             "(BIOC-XXXX-XXXX-XXXX-XXXX), an activation code or a BIOCT1_ token."), 400
    try:
        with usage.activation():
            LICENSING.activate(credential, kind=_kind(body), name=_name(body))
    except LicenseError as exc:
        return _refusal(exc, 409 if getattr(exc, "status", None) == 409 else 400)
    usage.link_soon()
    return jsonify(success=True, license=status_payload())


@license_bp.route("/settings/license/install", methods=["POST"])
def license_install():
    from plexora.licensing import LICENSING, LicenseError

    text = str(_body().get("certificate") or "")
    if not text.strip() or len(text) > MAX_CERTIFICATE_TEXT:
        return jsonify(success=False, error="Paste the licence file's contents."), 400
    # The certificate line, found anywhere: a pasted file keeps its comment
    # lines, and a one-line box may have run them together.
    found = _CERTIFICATE.search(text)
    cert = found.group(0) if found else None
    if cert is None:
        return jsonify(success=False, error="That does not contain a licence certificate."), 400
    try:
        with usage.activation():
            LICENSING.install_certificate(cert, source="install")
    except LicenseError as exc:
        return _refusal(exc)
    return jsonify(success=True, license=status_payload())


@license_bp.route("/settings/license/refresh", methods=["POST"])
def license_refresh():
    from plexora.licensing import LICENSING, LicenseError

    current = LICENSING.reload(network=False)
    if not current.certificate or current.source not in ("cache", "token"):
        return jsonify(success=False, error="There is no activated licence here to check."), 400
    # Asked for by a person, so neither the heartbeat switch nor the weekly
    # schedule applies -- only BIOCOGNIA_OFFLINE, which the client enforces.
    try:
        result = LICENSING.client.refresh(current.certificate, timeout=15)
    except LicenseError as exc:
        return _refusal(exc)
    outcome = LICENSING.apply_refresh(result, current)
    usage.link_soon()
    return jsonify(success=True, outcome=outcome, license=status_payload())


@license_bp.route("/settings/license/deactivate", methods=["POST"])
def license_deactivate():
    from plexora.licensing import LICENSING, LicenseError

    current = LICENSING.reload(network=False)
    if not current.certificate or current.source != "cache":
        return jsonify(success=False, error="There is no activated licence here to deactivate."), 400
    try:
        result = LICENSING.deactivate()
    except LicenseError as exc:
        return _refusal(exc, 429 if getattr(exc, "code", "") == "cooldown_active" else 400)
    return jsonify(success=True, next_allowed_at=result.get("next_allowed_at"), license=status_payload())


@license_bp.route("/settings/license/remove", methods=["POST"])
def license_remove():
    from plexora.licensing import LICENSING

    LICENSING.remove()
    return jsonify(success=True, license=status_payload())


@license_bp.route("/settings/license/forget", methods=["POST"])
def license_forget():
    """Forget this browser: the website's (the page answers it there). A
    desktop or a server has Release This Device and Remove Licence."""
    return jsonify(success=False, code="website_only",
                   error="Forget this browser is the website's. Here, use Release This Device."), 400


@license_bp.route("/settings/license/account", methods=["GET"])
def license_account():
    """Who this device is signed in as: `{email, name, org: {name, kind}}`,
    asked of the platform now and answered `no-store`. Only these four fields
    pass, and nothing here writes them anywhere."""
    from plexora.licensing import LICENSING, LicenseError

    # `Licensing.account` arrived in biocognia 0.1.2; an older client has no
    # way to ask, which the page says rather than failing.
    ask = getattr(LICENSING, "account", None)
    if ask is None:
        reply = jsonify(success=False, code="client_too_old",
                        error="Showing your account needs a newer BioCognia client.")
        reply.status_code = 501
    else:
        try:
            answer = ask()
        except LicenseError as exc:
            code = getattr(exc, "code", None) or "license_error"
            reply = jsonify(success=False, error=str(exc), code=code)
            reply.status_code = 409 if code == "not_activated" else 502
        else:
            org = answer.get("org") if isinstance(answer.get("org"), dict) else {}
            reply = jsonify(success=True, account={
                "email": str(answer.get("email") or ""), "name": str(answer.get("name") or ""),
                "org": {"name": str(org.get("name") or ""), "kind": str(org.get("kind") or "")}})
    reply.headers["Cache-Control"] = "no-store"
    return reply
