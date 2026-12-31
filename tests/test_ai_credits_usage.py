"""Defect 12: "used in the last 30 days" is the caller's own; the ring's share is the wallet's."""

from __future__ import annotations

import pytest

from plexora.ai import credits

CREDIT = credits.CREDIT_MICRO


class Client:
    """A gateway client that answers the organisation's usage and one member's apart, by the query."""

    def __init__(self, *, left=600, mine=40, others=360):
        self.left, self.mine, self.others = left, mine, others
        self.paths: list[str] = []

    def balance(self):
        return {"available_micro": self.left * CREDIT}

    def json(self, method, path, body=None):
        self.paths.append(path)
        mine = [{"day": "2026-12-30", "feature": "chat", "billing": "credits", "charged_micro": self.mine * CREDIT}]
        if "mine=1" in path:
            return {"scope": "mine", "rows": mine}
        others = [{"day": "2026-12-29", "feature": "chat", "billing": "credits", "charged_micro": self.others * CREDIT}]
        return {"scope": "org", "rows": mine + others}


@pytest.fixture(autouse=True)
def _fresh():
    credits.forget()
    yield
    credits.forget()


def test_used_is_the_callers_own_and_the_share_the_wallets():
    client = Client()
    got = credits.standing(lambda: client, refresh=True)
    assert got["used"] == 40
    assert [d["credits"] for d in got["days"]] == [40]
    assert got["share"] == 0.6                      # 600 left of the 1000 the wallet had over the days
    assert sorted(p.rsplit("&", 1)[1] for p in client.paths) == ["mine=1", "org=1"]


def test_a_call_counts_in_both():
    client = Client()
    credits.standing(lambda: client, refresh=True)
    credits.spent((600 - 10) * CREDIT)
    got = credits.standing(lambda: client)
    assert got["used"] == 50 and got["credits"] == 590
    assert got["share"] == round(590 / 1000, 4)


def test_an_empty_wallet_others_spent_is_out_not_never():
    got = credits.standing(lambda: Client(left=0, mine=0, others=500), refresh=True)
    assert got["state"] == "out" and got["used"] == 0


def test_no_history_still_gives_the_balance():
    class Bare(Client):
        def json(self, method, path, body=None):
            raise OSError("no usage here")

    got = credits.standing(lambda: Bare(), refresh=True)
    assert got["credits"] == 600 and got["used"] == 0
