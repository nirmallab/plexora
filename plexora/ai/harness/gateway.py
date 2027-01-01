"""Talking to the BioCognia AI gateway: Plexora's model call.

Two shared layers do the work, and this module only binds them to Plexora:

- `biocognia.gateway` is the transport: the 30-minute `BIOCAI1` token
  obtained against this device's certificate (`TokenSource(LICENSING)`), the
  gateway URL, one token refresh, server-sent event parsing, and the account
  endpoints (balance, usage, pricing, runs);
- `spatialagents.gateway` is the harness's call: `messages()` -- one streamed
  call, its retries, and reading Anthropic-shaped events between
  `biocognia.accepted` and `biocognia.usage` into a `ModelResponse` -- over the
  wire types in `spatialagents.wire`.

What is Plexora's is the token source (this device's licence) and the task
names on the wire, which come from `plexora/ai/tasks.py` (`tasks.wire_id`:
`plexora.<module>.<task>`).

`BIOCOGNIA_AI_TOKEN` supplies a token directly (a CI job, a test);
`BIOCOGNIA_AI_GATEWAY` overrides the gateway's address; `BIOCOGNIA_AI_DEV=1`
(or `dev=True`) uses the dev route, which only internal testing accounts may
call and which bills at provider cost. `BIOCOGNIA_OFFLINE=1` refuses before
any socket opens.

Retries: a refusal that happened before anything reached a provider (rate
limit, provider outage, unreachable gateway) is retried with the SAME
idempotency key, which the gateway frees in exactly those cases; an expired
token is refreshed once. Credit, cap and envelope refusals are never retried:
they are surfaced so the session can pause (`spatialagents.gateway.PAUSE_CODES`).
One provider refusal is answered here: an output schema it will not compile
("Schema is too complex") is asked for in words instead (`GatewayClient.messages`).
"""

from __future__ import annotations

import logging
import os
import threading

from biocognia import gateway as _shared
from biocognia.gateway import ENV_DEV, ENV_GATEWAY, ENV_TOKEN, RETRYABLE, GatewayError, dev_default, iter_sse
from spatialagents import gateway as _agent
from spatialagents.gateway import CALL_TIMEOUT, CIRCUIT_ATTEMPTS

__all__ = ["CALL_TIMEOUT", "CIRCUIT_ATTEMPTS", "ENV_DEV", "ENV_GATEWAY", "ENV_TOKEN", "RETRYABLE",
           "GatewayClient", "GatewayError", "TokenSource", "dev_default", "forget_tokens", "gateway_url", "iter_sse",
           "shared_tokens", "token_source"]

log = logging.getLogger(__name__)


class _DeviceTokens(_shared.TokenSource):
    """`biocognia.gateway.TokenSource`, kept for the process: a token obtained for one certificate is asked for
    again as soon as the device's certificate changes (activated again, signed out in the portal)."""

    _for = None

    def _certificate(self):
        try:
            return self.licensing.peek().certificate
        except Exception:  # noqa: BLE001 -- the token answer says what is wrong with the licence
            return None

    def get(self, *, force: bool = False) -> str:
        if not self._fixed and self._token and self._certificate() != self._for:
            force = True
        return super().get(force=force)

    def _obtain(self) -> None:
        self._for = self._certificate()
        super()._obtain()


_sources: dict = {}
_sources_lock = threading.Lock()


def shared_tokens(licensing) -> _shared.TokenSource:
    """The one token source of `licensing` in this process. The platform gives a device a few dozen tokens an hour
    and each lasts half an hour, so every client of a licence (the notebook's assistant, the balance, arranging, a
    gating run) shares the token it holds: a new client is not a new token."""
    key = (id(licensing), os.environ.get(ENV_TOKEN) or "", os.environ.get("PLEXORA_BACKEND") or "")
    with _sources_lock:
        source = _sources.get(key)
        if source is None or source.licensing is not licensing:
            source = _sources[key] = _new_source(licensing)
        return source


def forget_tokens() -> None:
    """Drop every kept token source (a licence signed out, a test)."""
    with _sources_lock:
        _sources.clear()


def _new_source(licensing, token: str | None = None) -> _shared.TokenSource:
    if os.environ.get("PLEXORA_BACKEND") == "browser":
        from plexora.browser import licence as page_licence

        source = page_licence.token_source(licensing, token)
        if source is not None:
            return source
    return _DeviceTokens(licensing, token)


def TokenSource(token: str | None = None) -> _shared.TokenSource:  # noqa: N802 - a constructor
    """The gateway token for this device: Plexora's licence's one token source (`shared_tokens`).
    `token` short-circuits it with a source of its own. On the website the page holds the licence and exchanges the
    token (plexora/browser/licence.py `PageTokenSource`)."""
    from plexora.licensing import LICENSING

    if token:
        return _new_source(LICENSING, token)
    return shared_tokens(LICENSING)


token_source = TokenSource


def gateway_url() -> str:
    return _shared.gateway_url()


def origin() -> str | None:
    """The door a call is filed under on the gateway (`context.origin`): `web`
    for the website, once spatialagents names it (its `ORIGINS`) -- a release
    that comes after the gateway accepts it -- and none otherwise, which the
    gateway files as `app`."""
    if os.environ.get("PLEXORA_BACKEND") == "browser" and "web" in getattr(_agent, "ORIGINS", ()):
        return "web"
    return None


def _pause(seconds: float) -> None:
    # A retry's wait: on the website a sleep that lets the page in (`_work`).
    from plexora import _work

    _work.pause(seconds)


def _not_for_long(on_retry):
    """`on_retry` that waits out only a short limit. A limit that clears in more than a minute (the platform's
    hourly AI sign-in cap, say) is said at once, with when it clears, rather than tried again every two minutes."""
    def wrapped(attempt, exc):
        from plexora.ai import credits

        if exc.code == "rate_limited" and (exc.retry_after or 0) > credits.LONG_WAIT_S:
            raise GatewayError(credits.limit_message(exc.retry_after), code="rate_limited",
                               status=exc.status or 429, retry_after=exc.retry_after) from None
        return on_retry(attempt, exc) if on_retry is not None else None

    return wrapped


class GatewayClient(_agent.GatewayClient):
    """spatialagents' streamed call, on this device's token, naming Plexora's tasks."""

    def __init__(self, base_url: str | None = None, *, tokens: _shared.TokenSource | None = None,
                 dev: bool | None = None, max_attempts: int = 6, sleep=None):
        options = {"origin": origin()} if origin() else {}
        super().__init__(tokens or TokenSource(), base_url or None, dev=dev, max_attempts=max_attempts,
                         sleep=sleep or _pause, **options)

    def wire_task(self, task: str | None, *, module: str | None = None) -> str:
        """`gating.planning` as the gateway knows it: `plexora.gating.planning`
        (`tasks.wire_id`, the one place Plexora names its tasks)."""
        from plexora.ai import tasks

        return tasks.wire_id(task, module=module)

    def messages(self, request, *, idempotency_key: str, on_delta=None, on_retry=None, on_event=None):
        """spatialagents' call, and one safety net: a request whose output
        schema the provider will not compile ("Schema is too complex", a 400
        that would end the run) is sent once more with the schema asked for in
        words (`schema.in_words`), and the schema is remembered so no later
        call sends it. A refused call is not charged; the answer is validated
        against the same model either way."""
        from plexora.ai.harness import schema

        if schema.refused(request.output_schema):
            request = schema.in_words(request)
        on_retry = _not_for_long(on_retry)
        # `on_event` (a stop heard on any stream event) only where the package takes it.
        more = {"on_event": on_event} if on_event is not None else {}
        from plexora.ai import credits

        try:
            return super().messages(request, idempotency_key=idempotency_key, on_delta=on_delta,
                                    on_retry=on_retry, **more)
        except GatewayError as exc:
            if request.output_schema is None or not schema.too_complex(exc):
                raise
            schema.refuse(request.output_schema)
            log.warning("the provider would not compile the answer schema of %s (%s); it is asked "
                        "for in words from now on", request.task or "a call", str(exc)[:200])
            return super().messages(schema.in_words(request), idempotency_key=f"{idempotency_key}.words",
                                    on_delta=on_delta, on_retry=on_retry, **more)
        finally:
            credits.charged()       # whatever the call ended as, the usage history is read again when next shown
