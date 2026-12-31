"""The investigation counts what it does -- cache hits, reassessments,
deduplicated runs, invalidations -- keeps the counts, and shows them; none
of it joins telemetry."""

from __future__ import annotations

import json

import pytest

from plexora.intelligence.record import compile
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def test_counters_are_kept_and_survive_a_reopen(rig):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means={"R": [0.4], "NR": [0.1]})
    fake(rig, [("Treg", 0.4, 0.01)], means={"R": [0.4], "NR": [0.1]}, label="again")
    compile.card(rig.store, claim, store=rig.store)
    compile.card(rig.store, claim, store=rig.store)
    counted = rig.store.metrics()
    assert counted["dedup_hits"] == 1 and counted["card_hits"] >= 1 and counted["reassess_runs"] >= 2
    rig.store.keepMetrics()
    path = rig.store.path
    rig.store.close()
    from plexora.intelligence.record.store import InquiryStore

    reopened = InquiryStore(path)
    assert reopened.metrics()["dedup_hits"] == 1
    reopened.close()


def test_telemetry_fields_know_nothing_of_the_investigation():
    from plexora.telemetry import schema

    text = json.dumps(schema.vectors()).lower()
    assert '"events"' in text
    assert "inquiry" not in text and "claim" not in text and "harness" not in text
