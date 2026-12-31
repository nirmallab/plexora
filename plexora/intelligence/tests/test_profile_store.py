"""The profile in the record: one node, and a person's correction on top of whatever is read."""

from __future__ import annotations

import pytest

from plexora.intelligence.profile import _graph, infer, store as profiles
from plexora.intelligence.record import store as records
from plexora.intelligence.record.actions import ActionError

FACTS = {"modality": "imaging", "sample_column": "imageid", "sample_ids": ["a", "b", "c", "d"], "markers": ["CD3"]}
ROWS = {i: {"arm": arm, "block": block} for i, arm, block in (("a", "x", "1"), ("b", "x", "1"), ("c", "y", "2"),
                                                             ("d", "y", "3"))}


@pytest.fixture
def store(tmp_path, monkeypatch):
    # The record learns the event with the wiring of this module; until then it is named here.
    monkeypatch.setitem(records._APPLY, profiles.CREATED, records._node)
    held = records.InquiryStore(tmp_path / "study.sqlite")
    yield held
    held.close()


def test_nothing_is_there_until_it_is_kept_and_there_is_one_node(store):
    assert profiles.current(store) is None and profiles.node(store) is None
    first = profiles.refresh(store, FACTS, ROWS, "Melanoma")
    assert set(first) == set(infer.FIELDS)
    revision = store.revision()
    assert profiles.refresh(store, FACTS, ROWS, "Melanoma") == first and store.revision() == revision
    profiles.refresh(store, {**FACTS, "markers": ["CD3", "CD8"]}, ROWS, "Melanoma")
    assert len(store.nodes(profiles.NODE_TYPE)) == 1
    assert profiles.current(store)["panel"]["value"]["n"] == 2


@pytest.mark.skipif(_graph.load() is None, reason="the marker graph is not installed")
def test_a_persons_correction_wins_from_then_on(store):
    profiles.refresh(store, FACTS, ROWS, "Melanoma")
    profiles.set_field(store, "disease", "uveal melanoma", why="it is from the eye clinic")
    held = profiles.refresh(store, FACTS, ROWS, "Colorectal adenocarcinoma of the intestine")
    assert {k: held["disease"][k] for k in ("value", "from", "why")} == {
        "value": "uveal melanoma", "from": "person", "why": "it is from the eye clinic"}
    assert held["disease"]["at"] > 0                                    # when it was said, for "You said, Monday"
    assert held["tissue"]["value"] == "intestine"                      # the other fields still follow what is read
    profiles.clear_field(store, "disease")
    assert profiles.current(store)["disease"]["value"] == "colorectal adenocarcinoma"


def test_no_disease_is_an_answer(store):
    profiles.refresh(store, FACTS, ROWS, "Melanoma")
    profiles.set_field(store, "disease", None)
    held = profiles.refresh(store, FACTS, ROWS, "Melanoma")
    assert held["disease"]["value"] is None and held["disease"]["from"] == "person"
    assert "no disease" in infer.lines(held)[0]


def test_a_part_of_the_design_is_corrected_and_the_patients_counted_again(store):
    assert profiles.refresh(store, FACTS, ROWS)["design"]["value"]["units"] == 4
    profiles.set_field(store, "design", {"unit": "block"})
    held = profiles.refresh(store, FACTS, ROWS)["design"]
    assert held["from"] == "person" and held["value"]["unit"] == "block" and held["value"]["units"] == 3
    assert held["value"]["patients_per_group"] == {"arm": {"x": 1, "y": 2}}
    profiles.set_field(store, "design", {"batches": ["block"]})
    assert profiles.current(store)["design"]["value"]["unit"] == "block"      # the first correction stands


def test_only_a_person_corrects_and_only_what_a_profile_holds(store):
    for by in ("model", "system", {"kind": "model", "name": "assistant"}, {"kind": "agent"}):
        with pytest.raises(ActionError, match="only a person"):
            profiles.set_field(store, "tissue", "skin", by=by)
    for name, value in (("mood", "x"), ("modality", "x-ray"), ("design", "patient"), ("design", {"color": 1}),
                        ("tissue", ""), ("tissue", 3)):
        with pytest.raises(ActionError):
            profiles.set_field(store, name, value)
    assert store.revision() == 0


def test_replay_rebuilds_the_profile(store):
    profiles.refresh(store, FACTS, ROWS)
    profiles.set_field(store, "tissue", ["skin", "lymph node"])
    before, held = store.snapshot(), profiles.current(store)
    store.replay()
    assert store.snapshot() == before and profiles.current(store) == held
