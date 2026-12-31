"""Patients set aside for confirmation: offered only for a cohort big enough, chosen by a fixed seed and by group,
kept as a person's decision, and taken back with why."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import holdout
from plexora.intelligence.record.actions import ActionError
from plexora.intelligence.record.store import InquiryStore

GROUPS = {"R": [f"R{i:02d}" for i in range(14)], "NR": [f"N{i:02d}" for i in range(20)]}


@pytest.fixture
def store(tmp_path):
    made = InquiryStore(tmp_path / "study.sqlite")
    yield made
    made.close()


def test_offered_only_with_enough_patients_in_every_group():
    assert holdout.offer(GROUPS)["can"] is True
    assert holdout.offer(GROUPS)["held_per_group"] == {"R": 4, "NR": 6}
    few = holdout.offer({"R": GROUPS["R"][:5], "NR": GROUPS["NR"]})
    assert few["can"] is False and "R has 5" in few["why"]
    assert holdout.offer({"R": GROUPS["R"]})["can"] is False


def test_the_same_cohort_and_seed_always_set_aside_the_same_patients_by_group():
    first, again = holdout.split(GROUPS), holdout.split({g: list(reversed(p)) for g, p in GROUPS.items()})
    assert first == again
    assert len(first["R"]) == 4 and set(first["R"]) <= set(GROUPS["R"])
    assert len(first["NR"]) == 6 and set(first["NR"]) <= set(GROUPS["NR"])
    assert holdout.split(GROUPS, seed=7) != first


def test_a_set_aside_is_a_recorded_decision_of_a_person(store):
    with pytest.raises(ActionError):
        holdout.choose(store, dataset="d1", column="patient", group_by="response", groups=GROUPS, by="assistant")
    made = holdout.choose(store, dataset="d1", column="patient", group_by="response", groups=GROUPS)
    held = holdout.current(store, "d1")
    assert held["decision"] == made["id"] and len(held["patients"]) == 10 and held["column"] == "patient"
    node = store.node(made["id"])
    assert node["state"] == "made" and node["props"]["why"]
    assert holdout.choose(store, dataset="d1", column="patient", group_by="response", groups=GROUPS)["changed"] is False
    assert holdout.current(store, "other") is None


def test_taken_back_with_why_and_kept_in_the_record(store):
    made = holdout.choose(store, dataset="d1", column="patient", group_by="response", groups=GROUPS)
    with pytest.raises(ActionError):
        holdout.release(store, dataset="d1", why="")
    holdout.release(store, dataset="d1", why="Too few events to confirm anything")
    assert holdout.current(store, "d1") is None
    assert store.node(made["id"])["state"] == "reversed"


def test_a_confirming_call_asks_for_set_aside_patients_only(store):
    holdout.choose(store, dataset="d1", column="patient", group_by="response", groups=GROUPS)
    held = holdout.current(store, "d1")
    assert holdout.confirms(held, {"patient": held["patients"][:3]})
    assert not holdout.confirms(held, {"patient": [*held["patients"][:3], "not-held"]})
    assert not holdout.confirms(held, {"imageid": ["x"]}) and not holdout.confirms(None, {"patient": ["R01"]})
