"""A stopped question reopens for evidence from patients it has not seen, never for a rerun on the same patients
(one left out, say): that has a group of its own and is no new evidence."""

from __future__ import annotations

from plexora.intelligence.record import propagate


def ev(eid, group, who, family="cohort"):
    return {"id": eid, "independence_group": group, "validity": "valid", "execution_ref": f"run_{eid}",
            "record": {"cohort_family": family, "individuals": list(who)}}


class Tx:
    def __init__(self, *records):
        self.records = list(records)

    def evidenceList(self, **_):
        return self.records


ALL = [f"P{i:02d}" for i in range(1, 13)]


def test_a_leave_one_out_rerun_is_the_same_people():
    first = ev("e1", "g_all", ALL)
    left_out = ev("e2", "g_minus_one", ALL[1:])
    assert propagate._samePeople(Tx(first, left_out), left_out, {"g_all"})  # noqa: SLF001


def test_other_patients_or_another_cohort_are_new():
    first = ev("e1", "g_all", ALL)
    others = ev("e2", "g_new", [f"Q{i}" for i in range(8)])
    elsewhere = ev("e3", "g_far", ALL, family="other cohort")
    assert not propagate._samePeople(Tx(first, others), others, {"g_all"})  # noqa: SLF001
    assert not propagate._samePeople(Tx(first, elsewhere), elsewhere, {"g_all"})  # noqa: SLF001


def test_evidence_that_names_nobody_is_judged_by_its_group_alone():
    assert not propagate._samePeople(Tx(ev("e1", "g", ALL)), ev("e2", "h", []), {"g"})  # noqa: SLF001
