"""Found in the live AI test of 2026-12-31 (scratchpad live/A and live/B reports).

- Every model call and every balance refresh asked the platform for a new AI token, one per client, and the platform
  gives a device 60 an hour: after an hour of normal use every AI call on the computer was refused. One token source
  per licence is kept for the process now.
- That refusal (`rate_limited`, with `retry_after` up to an hour) was shown as "offline", tried again six times two
  minutes apart, and ended with "try again shortly". A limit that clears in more than a minute is said at once now,
  with when it clears, and the credit ring has a state of its own for it.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from biocognia.gateway import GatewayError
from spatialagents.wire import ModelRequest

from plexora.ai import credits
from plexora.ai.harness import gateway


class _Licensing:
    """Just what a token source reads: the certificate, and the platform's token answer, counted."""

    def __init__(self):
        self.minted = 0
        self.certificate = "cert-1"
        self.product = SimpleNamespace(name="Plexora", cli="plexora")
        self.client = SimpleNamespace(ai_token=self._mint)

    def _mint(self, certificate):
        self.minted += 1
        now = time.time()
        return {"token": f"tok-{self.minted}-{certificate}", "server_time": now, "expires_at": now + 1800}

    def current(self, **_):
        return SimpleNamespace(certificate=self.certificate, licensed=True, certificate_type=None, offline_until=None)

    peek = current

    def reset(self):
        pass


@pytest.fixture
def licensing(monkeypatch):
    held = _Licensing()
    monkeypatch.setattr("plexora.licensing.LICENSING", held)
    monkeypatch.delenv("BIOCOGNIA_AI_TOKEN", raising=False)
    monkeypatch.delenv("BIOCOGNIA_OFFLINE", raising=False)
    monkeypatch.delenv("PLEXORA_BACKEND", raising=False)
    gateway.forget_tokens()
    yield held
    gateway.forget_tokens()


def test_many_clients_and_calls_ask_for_one_token(licensing):
    clients = [gateway.GatewayClient(sleep=lambda s: None) for _ in range(5)]
    for client in clients:
        for _ in range(4):
            client.tokens.get()
    assert licensing.minted == 1
    assert len({id(c.tokens) for c in clients}) == 1


def test_a_new_certificate_gets_a_new_token_and_a_given_token_its_own_source(licensing):
    source = gateway.TokenSource()
    first = source.get()
    licensing.certificate = "cert-2"            # activated again, or signed out and in
    assert source.get() != first and licensing.minted == 2
    fixed = gateway.TokenSource("BIOCAI1.test")
    assert fixed is not source and fixed.get() == "BIOCAI1.test" and licensing.minted == 2


def test_scimap_pros_licence_keeps_one_token_too(licensing, monkeypatch):
    from plexora.plugins.scimap.server import credits as notebook_credits, licence

    other = _Licensing()
    monkeypatch.setattr(licence, "_licensing", lambda: other)
    a, b = notebook_credits._scimappro_gateway(), notebook_credits._scimappro_gateway()  # noqa: SLF001
    a.tokens.get()
    b.tokens.get()
    assert a.tokens is b.tokens and other.minted == 1 and licensing.minted == 0


def _limited_client(retry_after, waits):
    client = gateway.GatewayClient("http://127.0.0.1:9", tokens=gateway.TokenSource("BIOCAI1.test"),
                                   sleep=waits.append)
    tries = []

    def refuse(*_args, **_kwargs):
        tries.append(1)
        raise GatewayError("AI sign-in was refused: Too many requests; try again shortly.", code="rate_limited",
                           status=429, retry_after=retry_after)

    client.open = refuse
    return client, tries


def _request():
    return ModelRequest(capability="text_routine", system=[], task="chat.turn",
                        messages=[{"role": "user", "content": "hi"}])


def test_a_long_limit_is_said_at_once_with_when_it_clears():
    waits = []
    client, tries = _limited_client(1800, waits)
    with pytest.raises(GatewayError) as said:
        client.messages(_request(), idempotency_key="k" * 16)
    assert len(tries) == 1 and waits == []
    assert said.value.code == "rate_limited" and said.value.retry_after == 1800
    assert "clears at" in str(said.value) and "shortly" not in str(said.value)


def test_a_short_limit_is_still_waited_out():
    waits = []
    client, tries = _limited_client(5, waits)
    with pytest.raises(GatewayError):
        client.messages(_request(), idempotency_key="k" * 16)
    assert len(tries) == client.max_attempts and waits and max(waits) <= 5


def test_the_ring_says_the_limit_and_does_not_ask_again_until_it_clears():
    credits.forget()
    asked = []

    def factory():
        asked.append(1)
        raise AssertionError("asked while the limit holds")

    credits.refused("rate_limited", 1800)
    said = credits.standing(factory, refresh=True)
    assert said["state"] == "limited" and said["can_send"] is False and said["short"] == "AI limit reached"
    assert "clears at" in said["message"] and asked == []
    credits.forget()


def test_a_cleared_limit_reads_the_balance_again():
    credits.forget()

    class Client:
        def balance(self):
            return {"available_micro": 500 * credits.CREDIT_MICRO}

        def json(self, *_):
            return {"rows": []}

    credits.refused("rate_limited", 0)
    assert credits.standing(lambda: Client())["state"] == "ok"
    credits.forget()


def test_a_balance_refused_for_the_limit_is_not_offline():
    credits.forget()

    class Client:
        def balance(self):
            raise GatewayError("too many", code="rate_limited", status=429, retry_after=900)

    said = credits.standing(lambda: Client(), refresh=True)
    assert said["state"] == "limited" and "clears at" in said["message"]
    credits.forget()
