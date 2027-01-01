"""What BioCognia Intelligence has to work with here: a licence and its credits.

One wallet pays for every BioCognia product's AI. Any part of Plexora that asks
a model something reads this first: `state()` says whether a call can be made
and, if not, what there is to do about it, as one of `STATES`; `gateway()` is
the client of the licence that pays. Money is never counted here: a balance is
the gateway's, read when a page asks and again after a call.

`payers` are the licences that can pay, in order: Plexora's own, then any a
plugin adds (`add_payer`; the SCIMAP notebook adds SCIMAP Pro's).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

CREDIT_MICRO = 10_000
#: How long one reading of the balance is served again. The usage history is not read on this clock: it is asked
#: for with the first reading and after a run (`refresh`), as it only changes when something was charged.
FRESH_S = 60.0
#: Fewer questions' worth than this is "running low".
LOW_QUESTIONS = 4
#: What a question costs before this wallet has a history, in credits: the offline benchmark's middle.
TYPICAL_CREDITS = 25
DAYS = 30
PORTAL = "/portal/ai"
#: A request limit that clears sooner than this is waited out; a longer one is said at once.
LONG_WAIT_S = 60.0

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
    "limited": (False, "The hourly AI limit for this computer is reached. Try again later.", None),
    "unavailable": (False, None, None),
}

#: What the folded box says in a state no message can be sent in.
SHORT = {"out": "Out of AI credits", "never": "No AI credits", "cap": "AI limit reached", "off": "AI is turned off",
         "limited": "AI limit reached"}

#: A gateway refusal's code as a state. Anything else is `offline`.
CODES = {"insufficient_credits": "out", "payment_required": "out", "usage_limit_reached": "cap",
         "member_limit_reached": "cap", "product_limit_reached": "cap", "ai_disabled": "off",
         "ai_not_entitled": "no_access", "no_license": "no_access", "license_required": "no_access",
         "rate_limited": "limited"}

#: The parts of Plexora's licence that carry AI: its own, and the notebook's.
ENTITLEMENTS = ("ai", "notebook_ai")


@dataclass(frozen=True)
class Payer:
    """A licence that can pay: whether it carries AI here, its gateway client,
    and where it is bought."""

    name: str
    entitled: Callable
    gateway: Callable


def plexora_has(name) -> bool:
    from plexora.licensing import guards

    try:
        return bool(guards._guard().allows(name))  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- licensing never breaks a page
        return False


def _plexora_gateway():
    from plexora.ai.harness.gateway import GatewayClient

    # A person is waiting: fewer tries than a long run's.
    return GatewayClient(max_attempts=3)


_payers = [Payer("plexora", lambda: any(plexora_has(name) for name in ENTITLEMENTS), _plexora_gateway)]


def add_payer(payer: Payer) -> None:
    _payers[:] = [p for p in _payers if p.name != payer.name] + [payer]


def payer() -> Payer | None:
    """The licence a call made now goes out under, or None."""
    return next((p for p in _payers if p.entitled()), None)


def entitled() -> bool:
    return payer() is not None


def gateway():
    who = payer()
    if who is None:
        from biocognia.gateway import GatewayError

        raise GatewayError(STATES["no_access"][1], code="no_license", status=403)
    return who.gateway()


# -- the balance --------------------------------------------------------------------

_lock = threading.Lock()
_read = {"at": 0.0, "body": None, "stale": False}


def charged() -> None:
    """A model call was made: the usage history held is out of date, and the next reading asks for it again."""
    with _lock:
        _read["stale"] = True


def forget() -> None:
    with _lock:
        _read.update(at=0.0, body=None)


def limit_message(retry_after) -> str:
    """What the person is told when this computer's AI requests are paused for `retry_after` seconds. A short wait is
    the limit on how fast requests come, not the hour's."""
    wait = float(retry_after or 0)
    if wait <= 0:
        return STATES["limited"][1]
    if wait < 90:
        return f"Too many AI requests just now. Try again in {'a few seconds' if wait < 15 else 'a minute'}."
    return f"The hourly AI limit for this computer is reached. It clears at {time.strftime('%H:%M', time.localtime(time.time() + wait))}."


def spent(balance_micro) -> None:
    """The balance an answer left, from its `usage` event: the ring follows without another request."""
    if balance_micro is None:
        return
    with _lock:
        body = _read["body"]
        if body is not None and body.get("account"):
            used = int(body["account"].get("available_micro") or 0) - int(balance_micro)
            if used > 0:
                row = {"day": time.strftime("%Y-%m-%d", time.gmtime()), "charged_micro": used}
                body["rows"] = [*body["rows"], row]
                body["org_rows"] = [*body.get("org_rows", ()), row]
            body["account"]["available_micro"] = int(balance_micro)


def refused(code, retry_after=None) -> None:
    """A call was refused for `code`: what the page is told next is that, not an older balance. `retry_after`: when
    a limit clears, in seconds; the balance is read again from then."""
    with _lock:
        _read.update(at=time.monotonic(), body=_refusal(CODES.get(str(code), "offline"), retry_after))


def _refusal(name, retry_after=None, message=None) -> dict:
    body = {"refused": name, "message": message}
    if name == "limited":
        body["until"] = time.time() + float(retry_after or 0)
        body["said"] = limit_message(retry_after)
    return body


def _fetch(client, held=None) -> dict:
    """The balance, and the usage history: read again, or `held`'s when a reading that has one is given."""
    from biocognia.gateway import GatewayError

    try:
        account = client.balance()
    except GatewayError as exc:
        return _refusal(CODES.get(exc.code, "offline"), exc.retry_after, str(exc))
    except Exception as exc:  # noqa: BLE001 -- no network, no balance
        return {"refused": "offline", "message": str(exc)}
    if held is not None and "rows" in held:
        return {"account": dict(account), "rows": held["rows"], "org_rows": held.get("org_rows") or []}
    return {"account": dict(account), "rows": _usage(client, "mine"), "org_rows": _usage(client, "org")}


def _usage(client, scope) -> list:
    """The last `DAYS` days' usage rows: `mine`, what this person used (the line under the ring), or `org`, what
    the wallet paid for (the ring's share). Each is asked for by name, as the gateway's default is not the same in
    every deployed version."""
    try:
        return client.json("GET", f"/v1/ai/usage?days={DAYS}&{scope}=1").get("rows") or []
    except Exception:  # noqa: BLE001 -- a balance without its history is still a balance
        return []


def _cap_reached(account) -> bool:
    for block in (account.get("member"), account.get("product_cap") or account.get("product")):
        if isinstance(block, dict) and block.get("limit") is not None \
                and int(block.get("used") or 0) >= int(block["limit"]):
            return True
    return False


def _credits(micro) -> int:
    return int(int(micro or 0) // CREDIT_MICRO)


def standing(client_factory, *, refresh=False, turns=(), say=None) -> dict:
    """The wallet as `{state, can_send, message, action, credits, share, ...}`,
    read through the client `client_factory` makes.

    `turns`: what recent questions cost, in micro-USD, newest first: they make the estimate of how many more there
    are credits for. `say`: the caller's own `say`."""
    say = say or _say
    with _lock:
        body, at, stale = _read["body"], _read["at"], _read.get("stale")
    cleared = body is not None and body.get("until") is not None and time.time() >= body["until"]
    if refresh or body is None or cleared or time.monotonic() - at > FRESH_S:
        if body is not None and body.get("until") is not None and not cleared:
            pass        # a limit that has not cleared: asking again would only count against it
        else:
            try:
                body = _fetch(client_factory(), None if refresh or stale else body)
            except Exception as exc:  # noqa: BLE001 -- a licence that went while the page was open
                body = _refusal(CODES.get(getattr(exc, "code", None), "offline"), getattr(exc, "retry_after", None),
                                str(exc))
            with _lock:
                _read.update(at=time.monotonic(), body=body, stale=False)
    if body.get("refused"):
        said = say(body["refused"])
        return {**said, "message": body["said"]} if body.get("said") else said
    account = body["account"]
    left = max(0, int(account.get("available_micro") or 0))
    days = _by_day(body.get("rows") or ())
    used = sum(d["micro"] for d in days)
    paid = sum(d["micro"] for d in _by_day(body.get("org_rows") or ()))
    costs = [int(t) for t in turns if t]
    typical = max(CREDIT_MICRO, sorted(costs)[len(costs) // 2] if costs else TYPICAL_CREDITS * CREDIT_MICRO)
    questions = left // typical
    if _cap_reached(account):
        name = "cap"
    elif left < CREDIT_MICRO:
        name = "out" if paid or costs or account.get("prepaid_micro") or account.get("allowance_period") else "never"
    else:
        name = "low" if questions < LOW_QUESTIONS else "ok"
    return {**say(name, account), "credits": _credits(left), "used": _credits(used), "days_counted": DAYS,
            "share": round(left / (left + paid), 4) if left + paid else 0.0,
            "questions": int(questions) if costs else None,
            "days": [{"day": d["day"], "credits": round(d["micro"] / CREDIT_MICRO, 1)} for d in days]}


def state(*, refresh=False) -> dict:
    """Whether BioCognia Intelligence can be asked something here, and what it says when not."""
    who = payer()
    return _say("no_access") if who is None else standing(who.gateway, refresh=refresh)


def _by_day(rows) -> list:
    out: dict = {}
    for r in rows:
        if r.get("billing") == "dev":
            continue
        out[r.get("day")] = out.get(r.get("day"), 0) + int(r.get("charged_micro") or 0)
    return [{"day": d, "micro": out[d]} for d in sorted(k for k in out if k)]


def _say(name, account=None, *, purchase=None) -> dict:
    from plexora.links import ACCOUNT_URL

    can, message, words = STATES[name]
    url = (account or {}).get("action_url") or (account or {}).get("top_up_url") or ACCOUNT_URL + PORTAL
    if name == "no_access":
        url = purchase or url
    return {"state": name, "can_send": can, "message": message, "short": SHORT.get(name),
            "action": {"label": words, "url": url} if words else None,
            "manage": {"label": "Manage credits", "url": url} if name in ("ok", "low") else None}
