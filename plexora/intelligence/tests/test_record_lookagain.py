"""A decision or lesson resting on a result that went out of date says so, and stops saying so when the result counts
again. Nothing is rerun, rewritten or deleted."""

from __future__ import annotations

from plexora.intelligence.record import lookagain


class Reader:
    def __init__(self, evidence=(), edges=(), links=(), claims=()):
        self._evidence = {e["id"]: dict(e) for e in evidence}
        self._edges = list(edges)
        self._links = list(links)
        self._claims = set(claims)

    def edgesFrom(self, src, relation=None):
        return [e for e in self._edges if e["src"] == src and (relation is None or e["relation"] == relation)]

    def evidence(self, eid):
        return self._evidence.get(eid)

    def evidenceByRef(self, ref):
        return next((e for e in self._evidence.values() if e["execution_ref"] == ref), None)

    def claim(self, cid):
        return {"id": cid} if cid in self._claims else None

    def links(self, *, claim=None, evidence=None, retired=False):
        return [l for l in self._links if claim in (None, l["claim_id"])]


def ev(eid, validity="valid", reasons=(), created_rev=1, label="tl.compareGroups"):
    return {"id": eid, "execution_ref": f"run_{eid}", "label": label, "function": label, "validity": validity,
            "validity_detail": {"reasons": list(reasons)}, "created_rev": created_rev}


DECISION = {"id": "de_1", "created_rev": 5, "props": {}}


def test_a_decision_about_a_result_that_went_stale_needs_another_look():
    reader = Reader([ev("e1", "stale", ["Gates changed."])], [{"src": "de_1", "dst": "e1", "relation": "about"}])
    assert lookagain.of(reader, DECISION) == {
        "look_again": "The result of tl.compareGroups it rests on is out of date: Gates changed."}


def test_the_mark_goes_when_the_old_version_is_put_back():
    reader = Reader([ev("e1", "valid", ["current_again"])], [{"src": "de_1", "dst": "e1", "relation": "about"}])
    assert lookagain.of(reader, DECISION) == {}


def test_a_decision_about_a_claim_rests_on_what_was_linked_when_it_was_written():
    reader = Reader([ev("old", "stale", ["Labels changed"]), ev("new", "stale", ["later"], created_rev=9)],
                    [{"src": "de_1", "dst": "c1", "relation": "about"}],
                    [{"claim_id": "c1", "evidence_id": "old", "created_rev": 2, "retired_rev": None},
                     {"claim_id": "c1", "evidence_id": "new", "created_rev": 9, "retired_rev": None}], claims=["c1"])
    assert lookagain.of(reader, DECISION)["look_again"].endswith("out of date: Labels changed.")
    gone_first = Reader([ev("old", "stale", ["x"])], [{"src": "de_1", "dst": "c1", "relation": "about"}],
                        [{"claim_id": "c1", "evidence_id": "old", "created_rev": 2, "retired_rev": 3}], claims=["c1"])
    assert lookagain.of(gone_first, DECISION) == {}


def test_a_lesson_rests_on_its_runs():
    lesson = {"id": "le_1", "created_rev": 4, "props": {"refs": ["run_a", "run_b"]}}
    reader = Reader([ev("a", "superseded", label="sp.spatialDistance"), ev("b", "stale", label="tl.compareGroups")])
    said = lookagain.of(reader, lesson)["look_again"]
    assert said == "The results of sp.spatialDistance, tl.compareGroups it rests on are out of date."
    assert lookagain.marks(reader, [lesson, DECISION]) == {"le_1": said}


def test_prose_that_rests_on_nothing_is_left_alone():
    assert lookagain.of(Reader(), DECISION) == {} and lookagain.of(Reader(), None) == {}
