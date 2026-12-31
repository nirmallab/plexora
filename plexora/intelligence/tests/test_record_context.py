"""What a model is shown: compiled cards that keep the strongest contrary and
null evidence under a tight budget, a pack whose hash ignores revisions that
did not touch it, a cache that hits, a workspace topic that fits, and cards
rebuilt after many revisions that equal a fresh projection."""

from __future__ import annotations

import json

import pytest

from plexora.intelligence.record import compile, views
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def groups(n):
    return [f"S{n}_{i}" for i in range(4)]


def test_a_tight_card_keeps_the_strongest_challenge_and_the_null(rig):
    q = rig.question("Tregs and response")
    h = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    for n in range(6):
        fake(rig, [("Treg", 0.3 + n / 100, 0.01)], label=f"up{n}", samples=groups(n), means={"R": [0.4], "NR": [0.1]},
             arguments={"includeSamples": groups(n)})
    challenge = fake(rig, [("Treg", -0.5, 0.001)], label="down", samples=groups(9), means={"R": [0.1], "NR": [0.4]},
                     arguments={"includeSamples": groups(9)})
    null = fake(rig, [("Treg", 0.01, 0.7)], label="flat", samples=groups(8), means={"R": [0.2], "NR": [0.2]},
                arguments={"includeSamples": groups(8)})
    pack = compile.build(rig.store, role="critic", focus_ids=[h], budget_chars=1200)
    [card] = [c for c in pack["cards"] if c.get("claim_id") == h]
    runs = [e["run"] for e in card["evidence"]]
    assert challenge in runs and null in runs
    assert card["status"] == "mixed"
    assert pack["chars"] <= 1200 or pack["insufficient_budget"]
    assert all(k in card for k in ("claim_id", "status", "scope"))


def test_a_pack_is_unchanged_by_a_revision_that_did_not_touch_it(rig):
    q1, q2 = rig.question("first"), rig.question("second")
    h1 = rig.claim("Treg cells are higher in R than NR", question=q1, fields=TREG)
    rig.claim("NK cells are higher in R than NR", question=q2, fields={**TREG, "subject": "NK cells"})
    before = compile.build(rig.store, focus_ids=[q1], store=rig.store)
    fake(rig, [("NK cells", 0.3, 0.01)], means={"R": [0.4], "NR": [0.1]})
    after = compile.build(rig.store, focus_ids=[q1], store=rig.store)
    assert before["source_hash"] == after["source_hash"] and before["graph_revision"] < after["graph_revision"]
    assert rig.store.metrics()["card_hits"] >= 1
    fake(rig, [("Treg", 0.3, 0.01)], label="treg", means={"R": [0.4], "NR": [0.1]}, arguments={"what": "treg"})
    moved = compile.build(rig.store, focus_ids=[q1], store=rig.store)
    assert moved["source_hash"] != after["source_hash"]
    assert any(c.get("claim_id") == h1 and c["status"] == "weak" for c in moved["cards"])


def test_the_workspace_topic_fits_its_budget(rig):
    for n in range(12):
        q = rig.question(f"question number {n} about something long " * 3)
        rig.claim(f"Treg cells are higher in R than NR in setting {n}", question=q,
                  fields={**TREG, "scope": {**TREG["scope"], "stratum": f"s{n}"}})
    out = compile.overviewSlice(rig.store, store=rig.store)
    assert len(json.dumps(out, default=str)) <= compile.OVERVIEW_BUDGET


def test_a_note_line_is_short_and_says_where_to_read(rig):
    assert compile.note(rig.store) is None
    q = rig.question("Tregs and response")
    rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    line = compile.note(rig.store)
    assert line.startswith("[Investigation: ") and len(line) <= compile.NOTE_CHARS
    assert "workspace_context('inquiry')" in line


def test_cards_rebuilt_after_many_contradictions_equal_a_fresh_projection(rig):
    q = rig.question("Tregs and response")
    h = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    for n in range(25):
        up = n % 2 == 0
        fake(rig, [("Treg", 0.3 if up else -0.3, 0.01)], label=f"r{n}", samples=groups(n),
             means={"R": [0.4 if up else 0.1], "NR": [0.1 if up else 0.4]}, arguments={"includeSamples": groups(n)})
    cached = compile.card(rig.store, h, store=rig.store)
    rig.store.dropCards()
    rig.store.replay()
    assert compile.card(rig.store, h, store=rig.store) == cached == compile.claimCard(rig.store, h)
    assert cached["status"] == "mixed"


def test_a_pack_never_carries_the_whole_graph(rig):
    for n in range(30):
        q = rig.question(f"q{n}")
        rig.claim(f"Treg cells are higher in R than NR {n}", question=q,
                  fields={**TREG, "scope": {**TREG["scope"], "stratum": f"s{n}"}})
    pack = compile.build(rig.store, budget_chars=3000)
    assert len(pack["focus_ids"]) <= 3 and pack["chars"] <= 3000 + 200
    assert views.summary(rig.store)["questions"] == 30
