"""Whichever licence pays for the notebook's assistant, its calls are Plexora's tasks (`plexora.chat.turn`),
never `scimappro.*`: SCIMAP Pro has no assistant of its own any more."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import credits


class Licensing:
    """SCIMAP Pro's licence, as far as the token source reads it."""

    class product:  # noqa: N801
        id = "scimappro"


@pytest.mark.parametrize("who", ["plexora", "scimappro"])
def test_every_payer_names_plexora_tasks(monkeypatch, who):
    from plexora.plugins.scimap.server import licence

    monkeypatch.setattr(credits, "_plexora_has", lambda name: who == "plexora")
    monkeypatch.setattr(credits, "_scimappro_has", lambda name: who == "scimappro")
    monkeypatch.setattr(licence, "_licensing", lambda: Licensing())
    assert credits.payer() == who
    client = credits.gateway()
    assert client.wire_task("chat.turn") == "plexora.chat.turn"
    assert client.wire_task("chat.critic") == "plexora.chat.critic"
