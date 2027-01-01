"""The Research view, a hypothesis's own page and the study's home (server/words.py, research.py, opportunities.py):
one set of words, the careful source wins, and nothing is shown that is not in the record."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence.belief.shown import of as shown_of  # noqa: E402
from plexora.plugins.scimap.server import agentsteps, ideas, notebooks, questions, research, store, story, study, words  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import BETWEEN, _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

ROW = {"effect": 1.0, "p": .001, "unit": "patient"}
FIRM = {"status": "weak", "reasons": ["single_group"]}


@pytest.mark.parametrize("verdict, record, held, word", [
    ({"status": "supported"}, None, False, "one_cohort"),
    ({"status": "supported"}, FIRM, False, "one_cohort"),
    ({"status": "supported"}, {"status": "supported", "reasons": ["independent_replication"]}, False, "supported"),
    # Another explanation stands, or an objection is open: the notebook's own test cannot settle it.
    ({"status": "supported"}, {"status": "weak", "reasons": ["single_group", "rival_standing:h_1"]}, False, "one_cohort"),
    ({"status": "supported"}, FIRM, True, "weak"),
    ({"status": "supported"}, {"status": "mixed", "reasons": ["sign_disagreement"]}, False, "mixed"),
    ({"status": "against"}, None, False, "against"),
    ({"status": "unsettled", "row": ROW, "sign": 1, "q": .06}, None, False, "weak"),
    # Close to the line, but the other way; or nowhere near it: a test ran and did not show it.
    ({"status": "unsettled", "row": ROW, "sign": -1, "q": .06}, None, False, "not_shown"),
    ({"status": "unsettled", "row": {**ROW, "p": .6}, "sign": 1, "q": .6}, None, False, "not_shown"),
    ({"status": "too_few"}, None, False, "too_little"), ({"status": "seen_first"}, None, False, "untested"),
    # The record never raises what did not hold here.
    ({"status": "unsettled", "row": {**ROW, "p": .6}, "sign": 1, "q": .6},
     {"status": "supported", "reasons": ["independent_replication"]}, False, "not_shown")])
def test_the_careful_source_gives_the_word(verdict, record, held, word):
    assert shown_of(verdict, record, held=held) == word
    assert words.why(word, verdict, record, held=held)


def test_every_word_shown_says_what_it_means():
    assert set(words.FINDINGS) == set(words.ORDER) and set(words.FINDINGS) <= set(words.MEANS)
    assert words.question([{"shown": "weak", "role": "main"}, {"shown": "supported", "role": "rival"}]) == "weak"


@pytest.fixture
def tested(world):  # noqa: F811
    """One question with a hypothesis that held between the arms, and a rival nobody tested."""
    world.clear()
    q, h = _asked(world.id)
    agentsteps  # noqa: B018 -- the module the tests below run steps with
    questions.test(world.id, h, by={"kind": "person", "role": "result"})
    return q, h


def _ledger(world, more=""):  # noqa: F811
    return world.get("/questions" + more).json["ledger"]


def test_a_page_says_why_and_a_person_can_pin_freeze_and_reject(world, tested):  # noqa: F811
    q, h = tested
    row = _ledger(world)["questions"][0]["hypotheses"][0]
    assert row["shown"] == "one_cohort" and row["word"] == "Supported in one cohort" and "No other cohort" in row["reason"]
    why = world.get(f"/why/{h}").json["why"]
    assert [r["kind"] for r in why["for"]] == ["tested"] and not why["against"] and why["for"][0]["number"]
    assert [w["word"] for w in why["history"]] == ["Not tested", "Supported in one cohort"]
    assert any(d["text"] == "Each patient counted once" for d in why["decisions"])
    # A rival nobody has ruled out is listed, and takes nothing from what the test showed.
    rival = questions.record(world.id, "hypothesis", question=q, role="rival", text="Responders have larger samples")["hypothesis"]
    now = world.get(f"/why/{h}").json["why"]
    assert now["hypothesis"]["shown"] == "one_cohort"
    assert [r["id"] for r in now["rivals"]] == [rival]
    for does, key in (("pin", "pinned"), ("freeze", "frozen")):
        said = world.post(f"/why/{h}", do=does).json["why"]["hypothesis"]
        assert said[key] is True
    assert world.post(f"/why/{h}", do="reject").json["why"]["hypothesis"]["word"] == "Rejected"
    assert world.post(f"/why/{h}", do="restore").json["why"]["hypothesis"]["word"] != "Rejected"
    assert world.post(f"/why/{h}", do="explode").status_code == 400


def test_frozen_it_keeps_its_word_whatever_happens_next(world, tested):  # noqa: F811
    q, h = tested
    _ledger(world)
    world.post(f"/why/{h}", do="freeze")
    questions.record(world.id, "hypothesis", question=q, role="rival", text="Responders have larger samples")
    assert _ledger(world)["questions"][0]["hypotheses"][0]["shown"] == "one_cohort"


def test_what_changed_is_told_once_and_only_when_a_word_moved(world, tested):  # noqa: F811
    _q, h = tested
    _ledger(world)
    mine = lambda: [c for c in world.get("/changed").json["changed"] if c.get("hypothesis") == h]  # noqa: E731
    assert [c["detail"] for c in mine()] == ["Not tested, now supported in one cohort"]
    _ledger(world)
    assert len(mine()) == 1


def test_the_home_puts_each_finding_in_one_list(world, tested):  # noqa: F811
    _q, h = tested
    questions.record(world.id, "question", text="Do macrophages keep CD8 T cells from the tumor?")
    home = world.get("/home").json["home"]
    assert [r["hypothesis"] for r in home["established"]] == [h]
    assert [(r["text"][:14], r["badge"]["word"]) for r in home["open"]] == [("Do macrophages", "Not tested")]
    assert home["counts"]["people"] == 12 and home["counts"]["unit"] == "patients"
    assert world.id in home["titles"] and home["notebooks"]


def test_an_opportunity_is_rated_from_what_is_recorded_and_followed_in_its_own_notebook(world):  # noqa: F811
    world.clear()
    step = agentsteps.analyze(world.id, "interaction", {}, confirm=True)["cell_id"]
    shown = notebooks.view(world.id)
    asked = questions.ledger(world.id, shown)
    now = ideas.key(story.highlights(world.id, shown, questions.findings(world.id, shown, asked)))
    written = [{"id": ideas.idea_id(text), "text": text, "question": f"{text}?", "kind": "prediction", "why": "They sit together",
                "basis": [step], "sources": [], "tool": None, "by": "assistant"} for text in ("B cells help", "Tregs hinder")]
    ideas._change(world.id, lambda book: book.update(ideas=written, dismissed=[], started={}, past={}, made={"key": now, "read": 0}))  # noqa: SLF001
    rows = world.get("/home").json["home"]["opportunities"]
    assert rows and all([r[0] for r in o["ratings"]] == ["New", "Matters", "Can be tested", "Cost", "First evidence"] for o in rows)
    # Nothing was searched for it, and it says so.
    assert rows[0]["ratings"][0][1] == "Not looked up"
    made_ = world.post("/opportunity", idea=rows[0]["id"], do="follow").json["made"]["notebook"]
    assert study.of(made_) == study.of(world.id)
    q, = questions.ledger(made_)["questions"]
    assert q["hypotheses"][0]["text"] == rows[0]["text"] and q["badge"]["word"] == "Not tested"
    # The new notebook reads the samples that suggested the idea, and says so, reworded or not.
    assert q["hypotheses"][0]["from_idea"] and questions.FROM_THESE_SAMPLES in q["hypotheses"][0]["limits"]
    questions.record(made_, "edit", hypothesis=q["hypotheses"][0]["id"], text="B cells help the response")
    again, = questions.ledger(made_)["questions"]
    assert again["hypotheses"][0]["from_idea"] and questions.FROM_THESE_SAMPLES in again["hypotheses"][0]["limits"]
    questions.record(made_, "edit", hypothesis=q["hypotheses"][0]["id"], text=rows[0]["text"])
    home = world.get("/home").json["home"]
    assert next(n for n in home["notebooks"] if n["id"] == made_)["from"] == rows[0]["text"]
    world.post("/opportunity", idea=rows[1]["id"], do="drop")
    assert rows[1]["id"] not in [o["id"] for o in world.get("/home").json["home"]["opportunities"] if o["notebook"] == world.id]
    study.left(made_)
    store.delete(made_)


def test_a_question_about_a_group_rests_on_the_comparison_and_never_on_chance(world, monkeypatch):  # noqa: F811
    world.clear()

    def script(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_analyze", {
                "tool": "interaction", "params": {}, "between": BETWEEN, "question": "Do B cells sit next to CD4 T cells more in responders?",
                "hypotheses": [{"text": "B cells and CD4 T cells are neighbors more often in responders", "row": ["B cell", "CD4 T cell"],
                                "expect": "more", "group": "responder"}]}))
        got = demo_assistant.results(body)[0]
        return f"They do [step {got['comparison']['step']}]."

    brain, answers = demo_assistant.Brain([("sit next", script)]), demo_assistant.Brain.__call__
    monkeypatch.setattr(demo_assistant.Brain, "__call__", lambda self, packet, body: answers(brain, packet, body))
    world.settled(world.ask("Do B cells sit next to CD4 T cells more in responders?"))
    h, = _ledger(world)["questions"][0]["hypotheses"]
    assert h["text"].endswith("more often in responders") and h["test"]["group"] == "responder"
    assert h["shown"] == "one_cohort" and "12 patients, p " in h["said"]
    why = research.why(world.id, h["id"])
    assert all("chance" not in r["text"] for side in ("for", "against") for r in why[side])


def test_an_objection_says_who_raised_it_and_the_move_for_it(world, tested):  # noqa: F811
    q, h = tested
    questions.record(world.id, "critique", hypothesis=h, text="Responders were biopsied later")
    why = world.get(f"/why/{h}").json["why"]
    said = {o["text"]: o for o in why["objections"]}
    mine = said["Responders were biopsied later"]
    assert mine["by"] == "You" and mine["rule"] is None and mine["mine"] and mine["at"]
    assert mine["move"]["by"] == "model" and mine["move"]["message"]
    # Rivals are the other hypotheses only; objections have their own list.
    assert all(r["hypothesis"] for r in why["rivals"])


def test_the_question_s_next_is_the_agenda_s_first_move_for_it(world, tested):  # noqa: F811
    q, _ = tested
    rival = questions.record(world.id, "hypothesis", question=q, role="rival", text="Responders have larger samples")["hypothesis"]
    shown = next(x for x in _ledger(world)["questions"] if x["id"] == q)
    agenda = world.get("/agenda").json["agenda"]
    first = next(m for m in agenda["moves"] if m["question"] == q and not m.get("waiting"))
    assert shown["next"]["id"] == first["id"] and shown["next"]["tier_name"] and shown["next"]["why"]
    assert rival in {first.get("hypothesis"), None} or first["kind"] in ("predict", "check", "robust", "rival")


def test_what_limits_a_hypothesis_is_what_was_counted_and_no_lecture_by_tool():
    """The limits are facts of the test (its unit and count, what it was corrected for); what they mean is the reader's."""
    row = {"n": 7, "unit": "patient", "against": "control"}
    for tool in ("interaction", "compare", "anything_else"):
        said = questions._limits({"status": "supported", "tool": tool, "row": row, "family": 3})  # noqa: SLF001
        assert said == ["It counts 7 patients, not cells.", "Corrected for the 3 hypotheses of this question that were tested."]
    assert "explain" not in questions.FROM_THESE_SAMPLES and "confirm" not in questions.FROM_THESE_SAMPLES


def test_the_page_form_offers_either_way_and_the_sample_the_notebook_compares_by(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import tools

    world.clear()
    offered = questions.forms(world.id)
    assert all(["different", "different, either way"] in s["ways"] for s in offered["shapes"])
    # The sample is the one the notebook's own comparisons start from, not the column whose name reads like a patient.
    # Here each image is a sample, and `patient` has one value for each image: the same samples, by their own name.
    assert offered["unit"] == "patient" == offered["patients"][0]
    rows = tools._sample_rows(store.load(world.id))  # noqa: SLF001
    first = next(iter(rows.values()))["patient"]
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {i: {**r, "patient": ""} for i, r in rows.items()})
    assert questions.forms(world.id)["unit"] is None, "each image is a sample and no column says the same: the form starts from none"
    # Every image from one patient, in both groups: the patient is the sample whichever group an image is in.
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {i: {**r, "patient": first} for i, r in rows.items()})
    assert questions.forms(world.id)["unit"] == "patient"
    monkeypatch.setattr(tools, "replicate_for", lambda *a: "patient")
    assert questions.forms(world.id)["unit"] == "patient", "images nest in it: the notebook's comparisons use it"
    monkeypatch.setattr(tools, "replicate_for", lambda *a: 1 / 0)
    assert "unit" not in questions.forms(world.id) and questions.forms(world.id)["patients"][0] == "patient"
    monkeypatch.undo()

    declared = questions.from_form(world.id, {"shape": "share", "column": offered["types"][0]["name"], "a": "Macrophage",
                                              "way": "different", "by": "arm", "replicate": "patient", "group": "responder"})
    assert declared["expect"] == "different" and declared["group"] is None and declared["between"] == BETWEEN
    q = questions.record(world.id, "question", text="Do macrophages differ between the arms?")["question"]
    h = questions.record(world.id, "hypothesis", question=q, text="Macrophages differ between the arms", role="main",
                         test=declared)["hypothesis"]
    questions.test(world.id, h, by={"kind": "person", "role": "result"})
    row, = _ledger(world)["questions"][0]["hypotheses"]
    assert row["expects"] == "Macrophage: different between arm groups, either way, by cell composition", row["expects"]
    assert row["status"] in ("supported", "unsettled", "too_few"), "no direction was supposed, so none can be against it"
    # Two cell types between groups, either way: the groups stay, though the analysis also tests against chance by itself.
    pair = questions.from_form(world.id, {"shape": "neighbors_between", "column": offered["types"][0]["name"], "a": "B cell",
                                          "b": "CD4 T cell", "way": "different", "by": "arm", "replicate": "patient"})
    kept = questions._declared(world.id, pair)  # noqa: SLF001
    assert kept["between"] == BETWEEN and kept["group"] is None
