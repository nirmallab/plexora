"""The usage history is asked of the gateway with the first reading and after a model call, not on the clock."""
from plexora.ai import credits


class _Client:
    def __init__(self):
        self.asked = []

    def balance(self):
        self.asked.append("balance")
        return {"available_micro": 5_000_000}

    def json(self, method, path):
        self.asked.append(path.split("?")[0])
        return {"rows": []}


def test_the_clock_reads_the_balance_and_a_call_reads_the_usage(monkeypatch):
    client = _Client()
    monkeypatch.setattr(credits, "_read", {"at": 0.0, "body": None, "stale": False})
    monkeypatch.setattr(credits, "FRESH_S", -1.0)      # every reading is past its time

    credits.standing(lambda: client)
    assert client.asked == ["balance", "/v1/ai/usage", "/v1/ai/usage"]
    credits.standing(lambda: client)
    credits.standing(lambda: client)
    assert client.asked[3:] == ["balance", "balance"]

    credits.charged()
    credits.standing(lambda: client)
    assert client.asked[5:] == ["balance", "/v1/ai/usage", "/v1/ai/usage"]
    credits.standing(lambda: client)
    assert client.asked[8:] == ["balance"]

    credits.standing(lambda: client, refresh=True)
    assert client.asked[9:] == ["balance", "/v1/ai/usage", "/v1/ai/usage"]
