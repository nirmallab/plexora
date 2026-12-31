"""What the notebook's intelligence learns (server/learning.py): every turn and every run move in the study's ledger
with what it cost, the assistant's steps a person removes shown as discarded, and lessons from a person's corrections,
kept in the study and shared across studies only when two show them."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence.loop import ledger  # noqa: E402
from plexora.plugins.scimap.server import jobs, learning, notebooks, study  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)


@pytest.fixture
def here(world, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PLEXORA_INTELLIGENCE_DIR", str(tmp_path / "intelligence"))
    path = jobs._path(study.ensure(world.id))  # noqa: SLF001
    path.unlink(missing_ok=True)
    yield world
    path.unlink(missing_ok=True)


def _held(world):
    return study.store_of(study.ensure(world.id))


def _lessons(world, signal):
    return [n for n in _held(world).nodes("lesson") if (n.get("props") or {}).get("signal") == signal]


def test_a_turn_is_a_ledger_entry_with_its_steps_and_cost(here):
    before = len(ledger.moves(_held(here)))
    cid = here.ask("Which cells sit next to each other?")
    here.settled(cid)
    moves = ledger.moves(_held(here), conversation=cid)
    assert len(ledger.moves(_held(here))) == before + 1
    move, = moves
    assert move["kind"] == "turn" and move["role"] == "analyst" and move["notebook"] == here.id
    made_ = {c["id"] for c in here.cells() if (c.get("by") or {}).get("kind") == "assistant"}
    assert set(move["steps"]) == made_ and move["seconds"] >= 0 and move["calls"] >= 1
    said = here.get("/usage").json["usage"]
    assert said["totals"]["by_role"]["analyst"]["moves"] >= 1
    assert said["calls"]["calls"] >= 1 and "analyst" in said["calls"]["by_role"]
    one = here.get(f"/usage?conversation={cid}").json["usage"]
    assert [m["id"] for m in one["moves"]] == [move["id"]]


def test_a_step_of_the_assistants_a_person_removes_is_discarded_and_a_lesson(here):
    cid = here.ask("Which cells sit next to each other?")
    here.settled(cid)
    theirs = [c for c in here.cells() if (c.get("by") or {}).get("kind") == "assistant"]
    gone = theirs[-1]["id"]
    before = len(_lessons(here, "step_removed"))
    sent = here.client.patch(here.base, json={"ops": [{"op": "remove_cell", "id": gone}]})
    assert sent.status_code == 200, sent.json
    move, = ledger.moves(_held(here), conversation=cid)
    assert gone in move["discarded"] and gone not in move["kept"]
    assert len(_lessons(here, "step_removed")) == before + 1
    listed = here.get("/lessons").json["lessons"]
    assert any(n["signal"] == "step_removed" for n in listed["study"])
    assert any("removed" in e["text"] for e in listed["everywhere"])        # observed across studies, not yet shared
    assert listed["shared"] == [] or all(e.get("studies", 0) >= 2 for e in listed["shared"])


def test_a_hypothesis_a_person_rejects_teaches_and_the_job_switch_stops_it(here):
    _q, h = _asked(here.id, text="Are B cells rarer in responders?", said="B cells are rarer in responders")
    assert here.post(f"/why/{h}", do="reject").status_code == 200
    listed = here.get("/lessons").json["lessons"]["study"]
    assert any(n["signal"] == "claim_rejected" and "B cells are rarer" in n["text"] for n in listed)
    # Off: nothing more is noted until it is on again.
    jobs.configure(here.id, {"jobs": {"lessons": False}})
    _q2, h2 = _asked(here.id, text="Are NK cells rarer in responders?", said="NK cells are rarer in responders")
    here.post(f"/why/{h2}", do="reject")
    assert not any("NK cells" in n["text"] for n in here.get("/lessons").json["lessons"]["study"])
    jobs.configure(here.id, {"jobs": {"lessons": True}})
    assert any("NK cells" in n["text"] for n in here.get("/lessons").json["lessons"]["study"])


def test_a_person_promotes_a_lesson_and_the_card_reads_it(here):
    _q, h = _asked(here.id, text="Are T cells rarer in responders?", said="T cells are rarer in responders")
    here.post(f"/why/{h}", do="reject")
    entry = next(e for e in here.get("/lessons").json["lessons"]["everywhere"] if "T cells are rarer" in e["text"])
    assert not entry["holds"]
    refused = here.post("/lessons", id="lx_nothing", do="promote")
    assert refused.status_code >= 400
    said = here.post("/lessons", id=entry["id"], do="promote", scope="everywhere").json["lessons"]
    assert next(e for e in said["everywhere"] if e["id"] == entry["id"])["holds"]
    assert entry["id"] in {n["id"] for n in learning.shared_for("another-notebook")}
    assert here.post("/lessons", id=entry["id"], do="forget").status_code == 200
    assert here.post("/lessons", id=entry["id"], do="forget").status_code >= 400


def test_a_run_move_is_kept_once_with_the_steps_of_its_turn(here):
    cid = here.ask("Which cells sit next to each other?")
    here.settled(cid)
    run = {"id": "run_test", "conversation": cid, "moves": []}
    move = {"at": 2_000_000_000.0, "kind": "question", "question": None, "text": "Working on: x", "credits": 1.5,
            "seconds": 3.0, "steps": 2, "changed": False, "ended": "done"}
    learning.note_move(here.id, run, move)
    learning.note_move(here.id, run, move)
    kept = ledger.moves(_held(here), run="run_test")
    assert len(kept) == 1 and kept[0]["credits"] == 1.5 and kept[0]["conversation"] == cid
    assert set(kept[0]["steps"]) <= {c["id"] for c in here.cells()} and kept[0]["steps"]


def test_nothing_here_breaks_a_notebook_without_a_study(here, monkeypatch):
    monkeypatch.setattr(study, "available", lambda: False)
    learning.note_move(here.id, {"id": "r", "moves": []}, {"at": 1.0})
    assert learning.harvest(here.id) == [] and learning.before_ops(here.id, [{"op": "remove_cell", "id": "x"}]) == []
    assert notebooks.view(here.id)["notebook"]["cells"]
