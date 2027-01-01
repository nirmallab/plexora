"""What a conversation supposed and tested is in the notebook's questions without anyone writing it there
(server/asked.py), a message or a step's purpose alone is not, and what the steps found is listed whoever ran them
(questions.findings)."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import asked, questions  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant, demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401


def _ledger(world, more=""):  # noqa: F811
    said = world.get("/questions" + more)
    assert said.status_code == 200, said.json
    return said.json["ledger"]


@pytest.fixture
def scripts():
    """Scripts in front of the demo's, for one test."""
    held = demo_assistant.SCRIPTS
    before = list(held)
    yield lambda pattern, script: held.insert(0, (pattern, script))
    held[:] = before


@pytest.mark.parametrize("said, asks", [
    ("need to find out if CD8 is higher in responders", "If CD8 is higher in responders"),
    ("can you check if there is a link between B cells and T cells?", "If there is a link between B cells and T cells"),
    ("i want to know whether B cells and T cells interact", "Whether B cells and T cells interact"),
    # The person's words are never turned around: by its first verb this read "Do the cells that express PD1 are exhausted?".
    ("check whether the cells that do express PD1 are exhausted", "Whether the cells that do express PD1 are exhausted"),
    ("Compare CD8 between arms", None), ("Compara las células T CD8 entre los grupos", None),
    ("¿Hay más células T CD8 en los respondedores?", "¿Hay más células T CD8 en los respondedores?"),
    ("Thanks. Which cells sit next to the tumor?", "Which cells sit next to the tumor?"),
    ("Investigate how the tumor differs in responders and find out what drives it",
     "How the tumor differs in responders"),
    ("find out how many T cells there are", "How many T cells there are?"),
    ("can you set it?", None), ("make the plot larger", None), ("run clustering", None), ("Why?", None), ("", None)])
def test_a_question_is_told_from_an_instruction(said, asks):
    assert asked.question_in(said) == asks


def test_names_are_found_with_typing_slips_and_the_longer_name_wins():
    names = ["T cell", "CD8 T cell", "neutrophil", "dendritic cell", "Unknown"]
    assert asked.named_in("do neurrophils and dendric cells interact", names) == ["neutrophil", "dendritic cell"]
    assert asked.named_in("CD8 T cells near unknown things", names) == ["CD8 T cell"]


def _kinds(world):  # noqa: F811
    mine, job = demo_cohort.step(world.id, "interaction")
    assert job["status"] == "done"
    from plexora.plugins.scimap.server import notebooks

    return sorted({p["from"] for p in notebooks.summary(world.id, mine)["pairs"]})


def test_a_message_that_was_answered_is_not_by_that_a_research_question(world, scripts):  # noqa: F811
    """Live test, 2027-01-01: "What did all of that cost me?" led the Research page with the credit sentence as its
    answer. A question is listed with a hypothesis, or when somebody put it there on purpose."""
    a, b = _kinds(world)[:2]
    world.clear()

    def script(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_analyze", {"tool": "interaction"}))
        step = demo_assistant.results(body)[0].get("step")
        return f"They sit apart [step {step}]. More follows.\n\nA second paragraph."

    scripts(r"neighborly", script)
    world.settled(world.ask(f"Can you check if {a} and {b} are neighborly?"))
    said = _ledger(world, "?map=1&findings=1")
    assert said["questions"] == [] and questions.load(world.id)["questions"] == []
    step = next(c for c in world.cells() if c["tool"] == "interaction")
    found = said["findings"]["highlights"]
    assert {f["cell_id"] for f in found} == {step["id"]} and all(f["title"] for f in found)
    assert {n["column"] for n in said["map"]["nodes"]} == {"finding"}

    # One a person wrote on the page is listed with nothing supposed, and the turn that answers it is kept with it.
    made = questions.record(world.id, "question", text=f"Are {a} and {b} neighbors?")["question"]
    scripts(r"again", lambda body, state: demo_assistant.call("", ("scimap_analyze", {"cell_id": step["id"], "question": made}))
            if state == 0 else "They sit apart [step 2].")
    world.settled(world.ask("Look again at that"))
    q, = _ledger(world)["questions"]
    assert q["id"] == made and q["answer"]["text"] == "They sit apart." and q["hypotheses"] == []
    assert [s["cell_id"] for s in q["answer"]["steps"]] == [step["id"]]


def test_questions_kept_from_messages_by_earlier_versions_are_not_listed(world):  # noqa: F811
    """No migration: one stored under the person's name with the turn it came from, and nothing supposed, stays in the
    record and is left off the page; with a hypothesis it is a research question."""
    by = {"kind": "person", "conversation": "cv_1", "turn": 1}
    kept = questions.record(world.id, "question", text="What did all of that cost me?", by=by)["question"]
    mine = questions.record(world.id, "question", text="Do they differ?")["question"]
    assert [q["id"] for q in _ledger(world)["questions"]] == [mine]
    assert {q["id"] for q in questions.load(world.id)["questions"]} == {kept, mine}
    questions.record(world.id, "hypothesis", question=kept, text="They cost more", by=by)
    assert {q["id"] for q in _ledger(world)["questions"]} == {kept, mine}


def test_a_message_that_asks_nothing_leaves_no_question(world, scripts):  # noqa: F811
    scripts(r"tidy", lambda body, state: demo_assistant.call("", ("scimap_analyze", {"tool": "interaction"}))
            if state == 0 else "Done [step 2].")
    world.settled(world.ask("tidy up and run it"))
    said = _ledger(world, "?findings=1")
    assert said["questions"] == [] and [f["step"] for f in said["findings"]["highlights"]]


def test_a_hypothesis_sent_with_an_analysis_is_declared_before_it_runs(world, scripts):  # noqa: F811
    a, b = _kinds(world)[:2]
    world.clear()
    seen = {}

    def script(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_analyze", {
                "tool": "interaction", "question": "Do they sit together?", "hypotheses": [
                    {"text": f"{a} avoid {b}", "row": [a + "s" if not a.endswith("s") else a, b], "expect": "less"},
                    {"text": "Nothing named here", "row": [], "expect": "less"}]}))
        seen.update(demo_assistant.results(body)[0])
        return "They do [step 2]."

    scripts(r"togetherness", script)
    world.settled(world.ask("Tell me about togetherness"))
    q, = _ledger(world)["questions"]
    h, = q["hypotheses"]
    step = next(c for c in world.cells() if c["tool"] == "interaction")
    assert q["text"] == "Do they sit together?" and q["answer"]["text"] == "They do."
    assert h["test"]["declared_at"] <= step["run"]["started_at"] and h["test"]["seen_in"] is None
    assert h["status"] in ("supported", "against", "unsettled", "too_few") and h["steps"][0]["cell_id"] == step["id"]
    # The model is told what came of it, and what could not be written down.
    assert seen["asked"]["hypotheses"][0]["verdict"] == h["word"] and len(seen["asked"]["not_written"]) == 1


@pytest.mark.parametrize("said, question", [
    ("Compara las células entre los grupos y dime qué ves", "¿Qué células están juntas más de lo esperado por azar?"),
    ("Compare the neighbors across the images", "Which cells are neighbors more often than chance?")])
def test_the_purpose_of_a_step_is_not_a_research_question(world, scripts, said, question):  # noqa: F811
    """Live test, 2027-01-01: every call's `question` became a question of the page ("Keep all cells except the 100
    flagged as isolated"), four of them with the same answer. With nothing supposed, it is the step's purpose."""
    scripts(r"Compar", lambda body, state: demo_assistant.call("", ("scimap_analyze", {"tool": "interaction", "question": question}))
            if state == 0 else "Se agrupan [step 2].")
    world.settled(world.ask(said))
    assert _ledger(world)["questions"] == [] and questions.load(world.id)["questions"] == []


def test_a_question_whose_hypotheses_could_not_be_written_down_is_not_kept(world):  # noqa: F811
    held = asked.Expected(world.id, {"kind": "agent"}, tool="interaction", question="Do they sit together?",
                          hypotheses=[{"text": "Nothing named here", "row": [], "expect": "less"}])
    assert held.question is None and len(held.refused) == 1 and questions.load(world.id)["questions"] == []


def test_a_move_s_button_is_never_read_as_a_question_of_the_person_s(world, scripts):  # noqa: F811
    """The page sends a move's title and the fact it rests on: the question inside it is one that is already there."""
    scripts(r"Choose a test", lambda body, state: demo_assistant.call("", ("scimap_analyze", {"tool": "interaction"}))
            if state == 0 else "Done [step 2].")
    world.settled(world.ask("Choose a test: Do they sit together? No hypothesis is recorded for this question: Do they sit together?",
                            origin="next"))
    assert _ledger(world)["questions"] == []


def test_findings_need_no_assistant(world):  # noqa: F811
    mine, job = demo_cohort.step(world.id, "interaction")
    assert job["status"] == "done"
    found = _ledger(world, "?findings=1")["findings"]["highlights"][0]
    assert found["cell_id"] == mine and found["by"] == "person" and found["strength"] in ("tested", "trend")
    assert found["over"].endswith(("images", "patients")) and found["questions"] == [] and not found["outdated"]


def test_an_answer_travels_with_the_notebook_without_its_conversation(world):  # noqa: F811
    mine, _ = demo_cohort.step(world.id, "interaction")
    made = questions.record(world.id, "question", text="Is it so?")["question"]
    questions.in_turn(world.id, made, ["cv_x", 1])
    questions.answered(world.id, made, {"text": "Yes.", "steps": [mine], "conversation": "cv_x", "turn": 1, "at": 1.0})
    q = questions.ledger(world.id)["questions"][0]
    assert q["status"] == "answered" and q["next"] is None
    book = questions.carried(world.id)
    assert book["questions"][0]["answer"] == {"text": "Yes.", "steps": [mine], "at": 1.0} and "turns" not in book["questions"][0]
    assert questions.put_carried(world.id, book)
    book["questions"][0]["answer"]["steps"] = "c_1"
    assert not questions.put_carried(world.id, book)


@pytest.mark.parametrize("effect, sign, above, of, leans", [
    (-1.6, 1, 0, 4, -1), (-1.6, -1, 0, 4, 1), (1.2, 1, 4, 4, 1), (1.2, 1, 3, 4, 0), (1.2, 1, 12, 12, 0), (1.2, 1, 2, 2, 0)])
def test_few_images_that_all_agree_are_a_trend(effect, sign, above, of, leans):
    held = {"status": "unsettled", "sign": sign, "row": {"effect": effect, "agree": [above, of]}}
    assert questions._leans(held) == leans  # noqa: SLF001
    assert questions._leans({**held, "status": "seen_first"}) == 0  # noqa: SLF001


def test_groups_only_set_side_by_side_do_not_answer_a_question(world, monkeypatch):  # noqa: F811
    mine, _ = demo_cohort.step(world.id, "interaction")
    made = questions.record(world.id, "question", text="Is it lower in one arm?")["question"]
    questions.answered(world.id, made, {"text": "It looks lower.", "steps": [mine], "at": 1.0})
    assert questions.ledger(world.id)["questions"][0]["status"] == "answered"
    monkeypatch.setattr(questions, "_described_only", lambda notebook_id, cell: True)
    q = questions.ledger(world.id)["questions"][0]
    assert q["status"] == "open" and q["few"]
