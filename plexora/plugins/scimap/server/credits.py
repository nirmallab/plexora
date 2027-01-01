"""What the assistant has to work with: its licence and its credits.

One wallet pays for every BioCognia product's AI. The licence that pays is
Plexora's when it covers the assistant, else SCIMAP Pro's (`payer`); either
way the calls are Plexora's tasks (`plexora.chat.turn`), as the assistant is
Plexora's. The wallet itself is `plexora.ai.credits`, shared with every
other part of Plexora that asks a model something; this is the notebook's own
door to it, which opens on the `notebook_ai` entitlement.

No state closes the notebook: every step, result and earlier conversation is
there without credit, and a turn that ran out is taken up again by the next
message (`spatialagents` keeps the history up to the refused call).
"""

from __future__ import annotations

from plexora.ai import credits as wallet
from plexora.ai.credits import (  # noqa: F401 -- read here by the notebook
    CODES,
    CREDIT_MICRO,
    DAYS,
    FRESH_S,
    LOW_QUESTIONS,
    PORTAL,
    SHORT,
    STATES,
    TYPICAL_CREDITS,
    _cap_reached,
    _credits,
    _fetch,
    _read,
    forget,
    refused,
    spent,
)
from plexora.ai.credits import plexora_has as _plexora_has

#: What a call to the AI that failed is told as. The gateway's own text for a fault ("HTTP 503") says nothing to a person.
NO_ANSWER = "BioCognia Intelligence is not answering right now. Try again in a minute."
NO_CONNECTION = "BioCognia Intelligence could not be reached. Check the internet connection, then try again."
WENT_WRONG = "Something went wrong and the answer stopped. Try again."
#: Codes whose message is already a sentence for a person, beside those the licence package words (`codes.SENTENCES`).
_SAID = frozenset(("invalid_input", "max_steps", "interrupted", "offline_refused", "no_license", "insecure_gateway",
                   "invalid_token"))


def plainly(event) -> dict:
    """An `error` or `paused` event of a conversation in words for a person; the original stays as `detail`."""
    from biocognia import codes

    code, said = str(event.get("code") or event.get("reason") or ""), str(event.get("message") or "")
    if code in codes.SENTENCES or code in _SAID or not code:
        return {**event, "message": said.replace("organisation", "organization").replace("recognised", "recognized")} \
            if said else event
    words = {"unreachable": NO_CONNECTION, "internal_error": WENT_WRONG}.get(code, NO_ANSWER)
    return {**event, "message": words, **({"detail": said} if said else {})}


#: The entitlement the notebook's AI needs, a root in Plexora's manifest and in SCIMAP Pro's. The platform holds it
#: back from every licence until it is released (admin Licensing > Features) and can give it to one licence early, on
#: its licence page. Without it nothing of the assistant is shown and its routes refuse.
ENTITLEMENT = "notebook_ai"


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


def _scimappro_gateway():
    from plexora.ai.harness.gateway import GatewayClient, shared_tokens
    from plexora.plugins.scimap.server import licence

    # SCIMAP Pro's licence pays; Plexora's client names the tasks (`plexora.*`, never `scimappro.*`), on the one
    # token SCIMAP Pro's licence holds in this process.
    return GatewayClient(tokens=shared_tokens(licence._licensing()))  # noqa: SLF001


def gateway():
    """The gateway client of the licence that pays."""
    who = payer()
    if who == "plexora":
        from plexora.ai.harness.gateway import GatewayClient

        return GatewayClient()
    if who == "scimappro":
        return _scimappro_gateway()
    from biocognia.gateway import GatewayError

    raise GatewayError(STATES["no_access"][1], code="no_license", status=403)


#: SCIMAP Pro's licence pays for the rest of Plexora's AI too, where Plexora's own does not carry it.
wallet.add_payer(wallet.Payer("scimappro", lambda: _scimappro_has(ENTITLEMENT), _scimappro_gateway))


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
    return wallet.standing(client_factory or gateway, refresh=refresh, turns=turns, say=_say)


def _say(name, account=None) -> dict:
    from plexora.plugins.scimap.server import licence

    return wallet._say(name, account, purchase=licence.PURCHASE_URL)  # noqa: SLF001
