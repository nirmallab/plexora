"""What the assistant has to work with: its licence and its credits.

One wallet pays for every BioCognia product's AI, and a call is filed under
the licence that made it: Plexora's when it covers the assistant, else SCIMAP
Pro's (`payer`). `state()` turns the gateway's answers into the one thing the
message box needs to know -- can a message be sent, and if not, what is there
to do about it -- as one of `STATES`. Money is never counted here: a balance
is the gateway's, read when the page asks and after each answer.

No state closes the notebook: every step, result and earlier conversation is
there without credit, and a turn that ran out is taken up again by the next
message (`spatialagents` keeps the history up to the refused call).
"""

from __future__ import annotations

import threading
import time

CREDIT_MICRO = 10_000
#: How long one reading of the balance is served again.
FRESH_S = 60.0
#: Fewer questions' worth than this is "running low".
LOW_QUESTIONS = 4
#: What a question costs before this wallet has a history, in credits: the offline benchmark's middle.
TYPICAL_CREDITS = 25
DAYS = 30
PORTAL = "/portal/ai"

#: name -> (can a message be sent, the line shown in the message box, the action's words)
STATES = {
    "ok": (True, None, None),
    "low": (True, "AI credits are running low.", "Get credits"),
    "out": (False, "No AI credits remaining. Add credits to continue conversational analysis.", "Get credits"),
    "never": (False, "No AI credits yet. Add credits to start conversational analysis.", "Get credits"),
    "cap": (False, "This month's AI limit for you or for this product is reached. An owner of the account can raise "
                   "it.", "See the limit"),
    "off": (False, "AI is turned off for this account. An owner can turn it on.", "Open the account"),
    "no_access": (False, "BioCognia Intelligence comes with a SCIMAP Pro or Plexora license that includes AI.",
                  "See what it needs"),
    "offline": (True, "The credit balance could not be read. Messages need a connection.", None),
    "unavailable": (False, None, None),
}

#: What the folded box says in a state no message can be sent in.
SHORT = {"out": "Out of AI credits", "never": "No AI credits", "cap": "AI limit reached", "off": "AI is turned off"}

#: A gateway refusal's code as a state. Anything else is `offline`.
CODES = {"insufficient_credits": "out", "payment_required": "out", "usage_limit_reached": "cap",
         "member_limit_reached": "cap", "product_limit_reached": "cap", "ai_disabled": "off",
         "ai_not_entitled": "no_access", "no_license": "no_access", "license_required": "no_access"}


#: The entitlement the notebook's AI needs, a root in Plexora's manifest and in SCIMAP Pro's. The platform holds it
#: back from every licence until it is released (admin Licensing > Features) and can give it to one licence early, on
#: its licence page. Without it nothing of the assistant is shown and its routes refuse.
ENTITLEMENT = "notebook_ai"


def _plexora_has(name) -> bool:
    from plexora.licensing import guards

    try:
        return bool(guards._guard().allows(name))  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- licensing never breaks a page
        return False


def _scimappro_has(name) -> bool:
    from plexora.plugins.scimap.server import licence

    try:
        return bool(licence.gate_open() and licence.allows(name))
    except Exception:  # noqa: BLE001
        return False


def entitled() -> bool:
    """Whether a licence on this computer carries the notebook's AI: Plexora's or SCIMAP Pro's."""
    return _plexora_has(ENTITLEMENT) or _scimappro_has(ENTITLEMENT)


def payer() -> str | None:
    """Which product's licence the assistant's calls go out under, or None."""
    if _plexora_has(ENTITLEMENT):
        return "plexora"
    return "scimappro" if _scimappro_has(ENTITLEMENT) else None


def gateway():
    """The gateway client of the licence that pays."""
    who = payer()
    if who == "plexora":
        from plexora.ai.harness.gateway import GatewayClient

        return GatewayClient()
    if who == "scimappro":
        from biocognia.gateway import TokenSource
        from spatialagents.gateway import GatewayClient

        from plexora.plugins.scimap.server import licence

        return GatewayClient(TokenSource(licence._licensing()))  # noqa: SLF001
    from biocognia.gateway import GatewayError

    raise GatewayError(STATES["no_access"][1], code="no_license", status=403)


_lock = threading.Lock()
_read = {"at": 0.0, "body": None}


def forget() -> None:
    with _lock:
        _read.update(at=0.0, body=None)


def spent(balance_micro) -> None:
    """The balance an answer left, from its `usage` event: the ring follows without another request."""
    if balance_micro is None:
        return
    with _lock:
        body = _read["body"]
        if body is not None and body.get("account"):
            used = int(body["account"].get("available_micro") or 0) - int(balance_micro)
            if used > 0:
                body["rows"] = [*body["rows"], {"day": time.strftime("%Y-%m-%d", time.gmtime()), "charged_micro": used}]
            body["account"]["available_micro"] = int(balance_micro)


def refused(code) -> None:
    """A call was refused for `code`: what the page is told next is that, not an older balance."""
    with _lock:
        _read.update(at=time.monotonic(), body={"refused": CODES.get(str(code), "offline")})


def _fetch(client) -> dict:
    from biocognia.gateway import GatewayError

    try:
        account = client.balance()
    except GatewayError as exc:
        return {"refused": CODES.get(exc.code, "offline"), "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 -- no network, no balance
        return {"refused": "offline", "message": str(exc)}
    try:
        rows = client.usage(DAYS).get("rows") or []
    except Exception:  # noqa: BLE001 -- a balance without its history is still a balance
        rows = []
    return {"account": dict(account), "rows": rows}


def _cap_reached(account) -> bool:
    for block in (account.get("member"), account.get("product_cap") or account.get("product")):
        if isinstance(block, dict) and block.get("limit") is not None \
                and int(block.get("used") or 0) >= int(block["limit"]):
            return True
    return False


def _credits(micro) -> int:
    return int(int(micro or 0) // CREDIT_MICRO)


def state(client_factory=None, *, refresh=False, turns=()) -> dict:
    """`{state, can_send, message, action, credits, share, ...}` for the message box and its ring.

    `turns`: what this notebook's recent questions cost, in micro-USD, newest first: they make the estimate of how
    many more there are credits for."""
    from plexora.plugins.scimap.server import assistant

    ok, why = assistant.available()
    if not ok:
        return {"state": "unavailable", "can_send": False, "message": why, "action": None}
    if client_factory is None and payer() is None:
        return _say("no_access")
    with _lock:
        body, at = _read["body"], _read["at"]
    if refresh or body is None or time.monotonic() - at > FRESH_S:
        try:
            body = _fetch((client_factory or gateway)())
        except Exception as exc:  # noqa: BLE001 -- a licence that went while the page was open
            body = {"refused": CODES.get(getattr(exc, "code", None), "offline"), "message": str(exc)}
        with _lock:
            _read.update(at=time.monotonic(), body=body)
    if body.get("refused"):
        return _say(body["refused"])
    account = body["account"]
    left = max(0, int(account.get("available_micro") or 0))
    days = _by_day(body.get("rows") or ())
    used = sum(d["micro"] for d in days)
    costs = [int(t) for t in turns if t]
    typical = max(CREDIT_MICRO, sorted(costs)[len(costs) // 2] if costs else TYPICAL_CREDITS * CREDIT_MICRO)
    questions = left // typical
    if _cap_reached(account):
        name = "cap"
    elif left < CREDIT_MICRO:
        name = "out" if used or costs or account.get("prepaid_micro") or account.get("allowance_period") else "never"
    else:
        name = "low" if questions < LOW_QUESTIONS else "ok"
    return {**_say(name, account), "credits": _credits(left), "used": _credits(used), "days_counted": DAYS,
            "share": round(left / (left + used), 4) if left + used else 0.0,
            "questions": int(questions) if costs else None,
            "days": [{"day": d["day"], "credits": round(d["micro"] / CREDIT_MICRO, 1)} for d in days]}


def _by_day(rows) -> list:
    out: dict = {}
    for r in rows:
        if r.get("billing") == "dev":
            continue
        out[r.get("day")] = out.get(r.get("day"), 0) + int(r.get("charged_micro") or 0)
    return [{"day": d, "micro": out[d]} for d in sorted(k for k in out if k)]


def _say(name, account=None) -> dict:
    from plexora.links import ACCOUNT_URL
    from plexora.plugins.scimap.server import licence

    can, message, words = STATES[name]
    url = (account or {}).get("action_url") or (account or {}).get("top_up_url") or ACCOUNT_URL + PORTAL
    if name == "no_access":
        url = licence.PURCHASE_URL
    return {"state": name, "can_send": can, "message": message, "short": SHORT.get(name),
            "action": {"label": words, "url": url} if words else None,
            "manage": {"label": "Manage credits", "url": url} if name in ("ok", "low") else None}
