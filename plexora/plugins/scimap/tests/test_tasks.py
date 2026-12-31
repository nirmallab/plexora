"""For you (server/tasks.py): what only the person can do, asked by the assistant with a tool, kept in the study's record,
answered on the page, told back to the conversation, and what a run waits for."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import assistant, runs, store, study, tasks  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_runs import _over  # noqa: E402
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)


@pytest.fixture
def fresh(world):  # noqa: F811
    store.put_meta(world.id, runs.KEY, None)
    held = study.store_of(study.ensure(world.id))
    for n in held.nodes("task"):
        held.transact(f"gone:{n['id']}:{time.time()}", lambda tx, n=n: tx.emit("node.updated", {"id": n["id"], "fields": {"retired": True}}),
                      actor={"kind": "system", "name": "test"})
    yield world
    _over(world)
    store.put_meta(world.id, runs.KEY, None)


def test_the_assistant_leaves_a_task_and_hears_the_answer(fresh, monkeypatch):
    q, _ = _asked(fresh.id)

    def script(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_ask_person", {
                "kind": "look", "title": "Are these B cell areas follicles?", "why": "Follicles would change what the areas mean.",
                "detail": "6 areas in 4 images. Outline the ones that are.", "blocks": [q, "q_none"],
                "outcomes": [{"if": "If yes", "then": "It tests whether responders have more of them"},
                             {"if": "If no", "then": "It drops the idea"}]}))
        return "I left you a task: whether these areas are follicles."

    brain, answers = demo_assistant.Brain([("follicle", script)]), demo_assistant.Brain.__call__
    monkeypatch.setattr(demo_assistant.Brain, "__call__", lambda self, packet, body: answers(brain, packet, body))
    cid = fresh.ask("Could the B cell areas be follicles?")
    fresh.settled(cid)
    listed = fresh.get("/tasks").json["tasks"]
    task, = listed["open"]
    assert task["kind"] == "look" and task["blocks"] == [q] and task["waiting"] == 1  # an id that is no question is dropped
    assert task["outcomes"][0] == ["If yes", "It tests whether responders have more of them"]
    assert tasks.ask(fresh.id, "look", "Are these  B cell areas follicles?", "again")["existing"]
    # The answer goes back to the conversation that asked, and the task is done.
    said = fresh.post("/tasks", task=task["id"], do="answer", value="Yes, in 3 of the 4 images").json["tasks"]
    assert not said["open"] and said["done"][0]["answer"] == "Yes, in 3 of the 4 images" and said["done_count"] == 1
    notes = assistant.service(fresh.id).store.load(cid).get("notes") or []
    assert any("Yes, in 3 of the 4 images" in n for n in notes)
    # Reopened, then set aside: it stays listed, after the open ones.
    fresh.post("/tasks", task=task["id"], do="later")
    assert fresh.get("/tasks").json["tasks"]["open"][0]["state"] == "later"


def test_a_run_waits_for_what_only_the_person_can_answer_and_goes_on_after(fresh):
    q, _ = _asked(fresh.id, text="Do B cells sit next to CD4 T cells more in responders?",
                  said="B cells and CD4 T cells are neighbors more often in responders", tool="interaction",
                  row=["B cell", "CD4 T cell"], expect="higher")
    made_ = tasks.ask(fresh.id, "info", "Which patients were treated before the biopsy?",
                      "Earlier treatment could explain the difference between the arms.", blocks=[q], by={"kind": "assistant"})
    assert fresh.get("/tasks").json["tasks"]["open"][0]["choices"] == list(tasks.INFO_CHOICES)
    fresh.post("/assistant/run", do="start", objective="What sets responders apart", questions=[q], budget=25)
    waited = _over(fresh)
    assert waited["state"] == "waiting" and waited["ended"] == "tasks" and not waited["moves"] and waited["tasks"] == 1
    fresh.post("/tasks", task=made_["task"], do="answer", value="None")
    done = _over(fresh)
    assert done["moves"] and done["moves"][0]["question"] == q and done["state"] == "finished"


def test_an_approval_waits_in_for_you_and_is_given_there(fresh):
    fresh.client.patch(fresh.base + "/assistant", json={"mode": "manual"})
    cid = fresh.ask("Show the composition")
    fresh.settled(cid)
    row = next(r for r in fresh.get("/tasks").json["tasks"]["open"] if r["kind"] == "approve")
    assert row["conversation"] == cid and tasks.count(fresh.id) == 1
    fresh.post("/tasks", conversation=cid, approval=row["id"], decision="approve")
    deadline = time.monotonic() + 60
    while "turn_finished" not in kinds(fresh.events(cid)) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "composition" in [c["tool"] for c in fresh.cells()]
    assert not [r for r in fresh.get("/tasks").json["tasks"]["open"] if r["kind"] == "approve"]


def test_a_task_needs_words_and_a_known_kind(fresh):
    with pytest.raises(Exception, match="look, info, experiment"):
        tasks.ask(fresh.id, "download", "Get it", "Because")
    with pytest.raises(Exception, match="what to do and why"):
        tasks.ask(fresh.id, "info", "Which?", "")
    made_ = tasks.ask(fresh.id, "experiment", "Stain CD21", "It shows follicular dendritic cells")
    refused = fresh.post("/tasks", task=made_["task"], do="answer", value="  ")
    assert refused.status_code >= 400 and "answer first" in refused.json["message"]
    fresh.post("/tasks", task=made_["task"], do="cant")
    assert fresh.get("/tasks").json["tasks"]["done"][0]["answer"] == "Can't be done"


def test_a_question_to_choose_from_is_asked_and_answered_with_one_of_its_choices(fresh):
    asked = tasks.ask(fresh.id, "choose", "Which cells count as tumor?", "The data has no tumor type.",
                      choices=["Epithelial", "Epithelial with Ki67", "Epithelial"],
                      outcomes=[{"if": "Epithelial", "then": "Every epithelial cell is counted"},
                                {"if": "Epithelial with Ki67", "then": "Only the dividing ones"}],
                      by={"kind": "assistant"})
    task, = fresh.get("/tasks").json["tasks"]["open"]
    assert task["id"] == asked["task"] and task["kind"] == "choose" and not task["several"]
    assert task["choices"] == ["Epithelial", "Epithelial with Ki67"]    # the same choice twice is one
    assert task["outcomes"][1] == ["Epithelial with Ki67", "Only the dividing ones"] and task["cant"] == "You decide"
    said = fresh.post("/tasks", task=task["id"], do="answer", value=["Epithelial", "Epithelial with Ki67"]).json["tasks"]
    assert said["done"][0]["answer"] == "Epithelial"    # one answer was asked for


def test_several_may_be_chosen_and_the_person_can_say_something_else(fresh):
    asked = tasks.ask(fresh.id, "choose", "Which images leave out?", "Three look folded.", several=True,
                      choices=["image 01", "image 04", "image 09"], by={"kind": "assistant"})
    said = fresh.post("/tasks", task=asked["task"], do="answer", value=["image 01", "the one with the tear"]).json["tasks"]
    assert said["done"][0]["answer"] == ["image 01", "the one with the tear"]


def test_none_of_them_goes_alone_where_several_may_be_chosen(fresh):
    asked = tasks.ask(fresh.id, "choose", "Which images are torn?", "Some look torn.", several=True,
                      choices=["image 01", "image 04", "None of them"], by={"kind": "assistant"})
    refused = fresh.post("/tasks", task=asked["task"], do="answer", value=["image 01", "None of them"])
    assert refused.status_code >= 400 and "goes alone" in refused.json["message"]
    said = fresh.post("/tasks", task=asked["task"], do="answer", value=["None of them"]).json["tasks"]
    assert said["done"][0]["answer"] == ["None of them"]
    assert tasks.alone("neither of these") and tasks.alone(" none ") and not tasks.alone("None that are folded")


def test_you_decide_hands_the_choice_back(fresh):
    asked = tasks.ask(fresh.id, "choose", "Median or mean?", "The two differ here.", choices=["Median", "Mean"],
                      by={"kind": "assistant"})
    said = fresh.post("/tasks", task=asked["task"], do="cant").json["tasks"]
    assert said["done"][0]["answer"] == "You decide"


@pytest.mark.parametrize("choices", [[], ["Only one"], ["a", "b", "c", "d", "e", "f"]])
def test_a_question_to_choose_from_gives_two_to_five_choices(fresh, choices):
    from plexora.plugins.scimap.server.adapter import RunError

    with pytest.raises(RunError):
        tasks.ask(fresh.id, "choose", "Which?", "It matters.", choices=choices, by={"kind": "assistant"})
