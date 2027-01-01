"""What a person says of the samples' design in chat is kept where the study card keeps it (server/notes.py `design`,
profile.correct): the column that names the patient, the columns that are batches. Live, 2027-01-01: "plate is a batch"
said in chat was recorded nowhere, and the result stayed at "Weak" until the person found the card."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import asking, assistant, designcheck, notes, profile, questions, study, tools  # noqa: E402
from plexora.plugins.scimap.server.adapter import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import _compared, made, world  # noqa: E402, F401

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

ASSISTANT = {"kind": "assistant", "conversation": "cv_1"}
SAID = ["Charge is the staining batch, and MRN is the patient."]


@pytest.fixture
def cohort(world, monkeypatch):  # noqa: F811
    """The notebook in a study of its own, its samples two stages that are each their own Charge and their own site, one
    image a patient."""
    study.left(world.id)
    rows = {f"{g}{i}": {"stage": g, "Charge": f"lot {g}", "site": f"s {g}", "center": f"c{i % 2}", "MRN": f"{g}{i}"}
            for g in ("late", "early") for i in range(8)}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    return world


def _word(monkeypatch, notebook_id) -> str:
    """The page's word for a declared test between the stages that passed, with the design as it is said now."""
    from plexora.intelligence.belief import shown

    body = _compared([["beta", "early", 3., 2., 4., 7.5, .0003, .001]], ("late", "early"))
    monkeypatch.setattr(questions, "_answer", lambda *a, **k: {
        "cell": {"tool": "compare"}, "body": body, "started_at": 2., "state": "done", "why": None})
    monkeypatch.setattr(questions, "_changed", lambda *a: False)
    held = {"id": "h", "question": "q", "ran": {"cell": "a", "answer": "b"}, "test": {
        "tool": "composition", "params": {}, "row": ["beta"], "expect": "less", "group": "late", "declared_at": 1.,
        "between": {"by": "stage", "replicate": "imageid"}}}
    return shown.of(questions._verdicts(notebook_id, {"hypotheses": {"h": held}}, {})["h"])  # noqa: SLF001


def _line(notebook_id, key=None) -> dict:
    return next(ln for ln in profile.about(notebook_id)["lines"] if ln["field"] == "design" and ln.get("key") == key)


def test_a_batch_said_in_chat_changes_the_word_as_the_card_would(cohort, monkeypatch):
    assert _word(monkeypatch, cohort.id) == "weak", "nobody said what Charge is"
    made_ = notes.say(cohort.id, "design", batches=["charge"], unit="mrn", quote="Charge is the staining batch",
                      said=SAID, by=ASSISTANT)
    assert (made_["unit"], made_["batches"]) == ("MRN", ["Charge"]), "the columns as the data spells them"
    assert designcheck.declared(cohort.id) == {"unit": "MRN", "batches": ["Charge"]}
    # It shows on the study card as what the person said.
    assert (_line(cohort.id, "batches")["text"], _line(cohort.id, "batches")["said"]) == ("Charge", True)
    assert _line(cohort.id)["said"] and _line(cohort.id)["edit"]["value"] == "MRN"
    assert _word(monkeypatch, cohort.id) == "too_little", "each stage is its own batch, as a person said"
    # The reply states what the design now holds against a comparison, and what the list leaves out.
    assert any("its own Charge" in text for text in made_["design"]), made_
    assert made_["not_a_batch_by_this_list"] == [["stage", "site"]], made_
    # One column more, and one taken back: the list the card shows, not a second one.
    notes.say(cohort.id, "design", batches=["center"], quote="center is a batch too", said=["center is a batch too"], by=ASSISTANT)
    assert designcheck.declared(cohort.id)["batches"] == ["Charge", "center"]
    gone = notes.say(cohort.id, "design", not_batches=["Charge"], quote="Charge is not a batch",
                     said=["Sorry, Charge is not a batch."], by=ASSISTANT)
    assert gone["batches"] == ["center"] and "not_a_batch_by_this_list" not in gone
    assert designcheck.declared(cohort.id) == {"unit": "MRN", "batches": ["center"]}
    assert _word(monkeypatch, cohort.id) == "one_cohort", "nothing said of the design holds it now"


@pytest.mark.parametrize("given, why", [
    (dict(batches=["Charge"], quote="Charge is the staining batch", said=["What is in here?"]), "Only the person"),
    (dict(batches=["Charge"], said=SAID), "Only the person"),
    (dict(batches=["plate"], quote="Charge is the staining batch", said=SAID), "No sample column is called plate"),
    (dict(unit="subject", quote="MRN is the patient", said=SAID), "No sample column is called subject"),
    (dict(batches=["Charge"], not_batches=["charge"], quote="Charge is the staining batch", said=SAID), "both"),
    (dict(quote="Charge is the staining batch", said=SAID), "unit"),
])
def test_only_the_persons_words_about_a_column_that_is_there_are_kept(cohort, given, why):
    with pytest.raises(RunError, match=why) as refused:
        notes.say(cohort.id, "design", by=ASSISTANT, **given)
    if "No sample column" in why:
        assert "Charge" in str(refused.value) and "MRN" in str(refused.value), "the columns there are"
    assert designcheck.declared(cohort.id) == {}


def test_through_a_conversation_it_is_a_call_like_any_other_write(cohort, monkeypatch):
    told = []

    def writes(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_write_down", {
                "do": "design", "batches": ["Charge"], "quote": "Charge is the staining batch"}))
        told.append(demo_assistant.results(body))
        return "Noted."

    brain = demo_assistant.Brain([("Charge", writes)])
    answers = demo_assistant.Brain.__call__
    monkeypatch.setattr(demo_assistant.Brain, "__call__", lambda self, packet, body: answers(brain, packet, body))
    chat = cohort.ask(SAID[0])
    cohort.settled(chat)
    assert designcheck.declared(cohort.id) == {"batches": ["Charge"]}, told
    # In Manual mode it waits on a card that says what would be recorded.
    service = assistant.service(cohort.id)
    backend = service._backend_of(chat)  # noqa: SLF001
    call = {"do": "design", "unit": "MRN", "quote": "MRN is the patient"}
    cohort.client.patch(cohort.base + "/assistant", json={"mode": "manual"})
    assert service.policy().asks(backend.permission("scimap_write_down", call))
    assert asking.words(cohort.id, "scimap_write_down", call)["title"] == "Record MRN as the patient column?"
    assert asking.words(cohort.id, "scimap_write_down", {"do": "design", "batches": ["Charge"]}) == {
        "title": "Record Charge as a batch?", "done": "Recorded Charge as a batch.", "skipped": "Not run: record Charge as a batch."}
    assert asking.words(cohort.id, "scimap_write_down", {"do": "design", "not_batches": ["Charge"]})["title"] == "Record Charge as no batch?"
    assert asking.words(cohort.id, "scimap_write_down", {"do": "design", "batches": ["Charge"], "unit": "MRN"})["title"] == "Record the design of the samples?"
    assert asking.words(cohort.id, "scimap_write_down", {"do": "learn"})["title"] == "Write this down?"


def test_the_tool_says_it_takes_the_design(world):  # noqa: F811
    words = assistant.IN_SHORT["scimap_write_down"]
    assert "patient" in words and "batch" in words
    cap = next(s for s in notes.specs(*_models()) if s["tool_name"] == "scimap_write_down")
    schema = cap["input_model"].model_json_schema()
    assert "design" in schema["properties"]["do"]["enum"] and {"unit", "batches", "not_batches"} <= set(schema["properties"])


def _models():
    from plexora.plugins.scimap.tests.test_cells_measured import _models as models

    return models()
