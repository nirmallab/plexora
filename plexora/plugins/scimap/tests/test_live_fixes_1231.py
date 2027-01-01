"""What the live AI test of 2026-12-31 found in questions, the record and the answer check (job 2)."""

from __future__ import annotations

from plexora.plugins.scimap.server import questions
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: F401


def test_a_declared_row_is_found_by_its_parts_when_the_label_words_it_otherwise():
    """Live run, task batch: "PD-L1 in Macrophage" was declared and the row reads "PD-L1, mean in Macrophage"."""
    rows = [{"label": "PD-L1, mean in Macrophage"}, {"label": "CD68, mean in Macrophage"},
            {"label": "PD-L1, mean in Epithelial"}]
    assert questions.find_row(rows, ["PD-L1 in Macrophage"]) is rows[0]
    assert questions.find_row(rows, ["PD-L1", "Macrophage"]) is rows[0]
    assert questions.find_row(rows, ["CD3 in Macrophage"]) is None       # a part that is not there finds nothing


COLUMNS = [{"label": c} for c in ("marker", "group", "mean_group", "mean_reference", "p", "n_group", "n_reference")]


def test_a_row_that_was_tested_is_never_said_to_have_too_few_samples():
    """The reason `_no_row` gives is one it checked: a row with a p value and samples on both sides was tested."""
    body = {"table": {"columns": COLUMNS, "rows": [["PD-L1", "Macrophage", 2.1, 1.2, 0.0022, 6, 6]]}}
    said = questions._no_row(body, ["PD-L1 in Macrophage"])
    assert "too few samples" not in said
    short = {"table": {"columns": COLUMNS, "rows": [["PD-L1", "Macrophage", 2.1, None, None, 6, 1]]}}
    assert "too few samples" in questions._no_row(short, ["PD-L1 in Macrophage"])


def test_a_follow_up_about_other_cell_types_asks_a_question_of_its_own(world):  # noqa: F811
    """Live run: "Does the same hold for CD4 T cells?" was declared under the CD8 question, filed as its rival, and its
    answer took the place of the CD8 answer. A hypothesis about other cell types than the question's main one asks a
    question of its own, is its main hypothesis, and the earlier question is not tied to the follow-up's turn."""
    from plexora.plugins.scimap.server import asked

    nb, between = world.id, {"by": "arm", "replicate": "patient"}
    turn3 = {"kind": "assistant", "conversation": "cv_1", "turn": 3}
    first = asked.Expected(nb, turn3, tool="composition", between=between, question="Are CD8 T cells fewer in responders?",
                           hypotheses=[{"text": "CD8 T cells are fewer in responders", "row": ["CD8 T cell"],
                                        "expect": "less", "group": "responder"}])
    turn5 = {"kind": "assistant", "conversation": "cv_1", "turn": 5}
    then = asked.Expected(nb, turn5, tool="composition", between=between, question=first.question,
                          hypotheses=[{"text": "CD4 T cells are fewer in responders", "row": ["CD4 T cell"],
                                       "expect": "less", "group": "responder"}])
    book = questions.load(nb)
    cd8 = next(q for q in book["questions"] if q["id"] == first.question)
    follow = next(q for q in book["questions"] if then.ids[0] in q["hypotheses"])
    assert follow["id"] != cd8["id"]
    assert book["hypotheses"][then.ids[0]]["role"] == "main"
    assert ["cv_1", 5] not in (cd8.get("turns") or []) and ["cv_1", 5] in follow["turns"]
    assert [book["hypotheses"][h]["text"] for h in cd8["hypotheses"]] == ["CD8 T cells are fewer in responders"]

    rival = asked.Expected(nb, turn5, tool="composition", between=between, question=first.question,
                           hypotheses=[{"text": "Responders have fewer T cells of any kind", "row": ["CD4 T cell"],
                                        "expect": "less", "group": "responder", "role": "rival"}])
    cd8 = next(q for q in questions.load(nb)["questions"] if q["id"] == first.question)
    assert rival.ids[0] in cd8["hypotheses"], "one named a rival stays where it was asked"


def _supported(nb):
    """Macrophages fewer in responders, written down and tested: the page says it holds (as test_critic_adapter)."""
    from plexora.plugins.scimap.server import agentsteps, asked

    between, by = {"by": "arm", "replicate": "patient"}, {"kind": "assistant"}
    text = "Macrophages are fewer in the responder arm"
    held = asked.Expected(nb, by, tool="composition", params={}, between=between, question=f"{text}?",
                          hypotheses=[{"text": text, "row": ["Macrophage"], "expect": "less", "group": "responder"}])
    out = agentsteps.analyze(nb, "composition", {}, between=between, confirm=True, by=by, on_step=held.heard())
    return held, out


def test_the_answer_check_sends_back_a_verdict_the_page_does_not_show(world, monkeypatch):  # noqa: F811
    """Live run, task difference: the page said "Supported in one cohort" and the answer "only a trend"."""
    from plexora.plugins.scimap.server import answercheck, critic

    monkeypatch.setattr(critic, "argue", lambda *a, **k: None)
    held, out = _supported(world.id)
    told, = held.ended(out)["hypotheses"]
    assert told["verdict"].startswith("Supported")
    wrong = answercheck.check(world.id, "Macrophages are only a trend in responders and no longer hold after adjustment.")
    assert [d["rule"] for d in wrong["doubts"]] == ["verdict"]
    assert "Supported" in wrong["doubts"][0]["why"]
    right = answercheck.check(world.id, "Macrophages are fewer in responders: supported in one cohort, across patients.")
    assert not [d for d in right["doubts"] if d["rule"] == "verdict"]


def test_a_doubt_about_the_labels_a_claim_rests_on_holds_its_word_down(world, monkeypatch):  # noqa: F811
    """Live run, task wrong_labels: the run noticed the labels were doubtful, and the claim stayed supported."""
    from plexora.plugins.scimap.server import critic, secondlook

    monkeypatch.setattr(critic, "argue", lambda *a, **k: None)
    doubt = {"id": "d1", "about": ["Macrophage"], "where": "", "seen": "phenotype: In every image, about 40% of the Macrophage look like Tumor (PanCK).", "look": ""}
    monkeypatch.setattr(secondlook, "of", lambda *a, **k: [doubt])
    held, out = _supported(world.id)
    told, = held.ended(out)["hypotheses"]
    assert not told["verdict"].startswith("Supported")
    book = questions.load(world.id)
    assert [(c["text"], c["by"]["kind"], c["state"]) for c in book["critiques"]] == [
        (f"Second look: {doubt['seen']}", "system", "open")]
    held.ended(out)
    assert len(questions.load(world.id)["critiques"]) == 1, "said once"


def test_a_sentence_citing_no_step_is_not_set_aside_for_a_number_another_step_holds(world):  # noqa: F811
    """Live run: "12 is not in step ; step 2 says it" set aside a true sentence that cited no step."""
    from plexora.plugins.scimap.server import answercheck

    _supported(world.id)
    found = answercheck.check(world.id, "There are 12 patients in this data.")
    assert not [d for d in found["doubts"] if "step ;" in d["why"] or d["rule"] == "number"]


def test_a_scripts_p_value_is_a_description_unless_its_test_was_written_down(world, monkeypatch):  # noqa: F811
    """Live run: "p 0.002, my own script [step 6]" was marked tested though no test of the script was declared."""
    from plexora.plugins.scimap.server import answercheck, notebooks

    cell = {"id": "c_x", "tool": "python"}
    monkeypatch.setattr(notebooks, "summary", lambda nb, cid: {"headline": "p 0.002", "contract": {"tested": True}})
    monkeypatch.setattr(answercheck, "_declared_scripts", lambda nb: set())
    held = answercheck._Step(world.id, 6, cell)  # noqa: SLF001
    assert held.script and not held.tested and not held.between
    monkeypatch.setattr(answercheck, "_declared_scripts", lambda nb: {"c_x"})
    assert answercheck._Step(world.id, 6, cell).tested  # noqa: SLF001


def test_what_changed_names_each_lesson_by_what_it_came_from(world):  # noqa: F811
    """Live run: the person's own correction read "Did not work" under What changed."""
    from plexora.intelligence.record import study as studies
    from plexora.plugins.scimap.server import door, research

    _supported(world.id)
    held = door.sync(world.id)
    store = getattr(held, "store", held)
    studies.learn(store, "Its tissue is colorectal cancer, as a person said.", kind="corrected", by="person")
    studies.learn(store, "The distance step gave nothing on 12 images.", kind="failed")
    lessons = {c["text"]: c["detail"] for c in research.changed(world.id) if c["kind"] == "lesson"}
    assert lessons == {"Its tissue is colorectal cancer, as a person said.": "You corrected it",
                       "The distance step gave nothing on 12 images.": "Did not work"}


def test_a_look_at_the_cells_is_offered_only_where_there_are_images_and_with_the_tools_own_names(world, monkeypatch):  # noqa: F811
    """Live run: "look: scimap_show_cells of CD4 T cell in image_01" on a cell table with no images: 9 failed calls, some
    with `cell_type=` for the tool's `group`."""
    from plexora.plugins.scimap.server import secondlook, showcells

    doubt = {"id": "d1", "weight": 1.0, "marker": "", "seen": "phenotype: image_01: 42% of its CD4 T cell look like CD8 T cell.",
             "short": "image_01: 42% of CD4 T cell look like CD8 T cell.",
             "look": 'scimap_show_cells with group "CD4 T cell", image "image_01"'}
    monkeypatch.setattr(secondlook, "_gates", lambda work: [])
    monkeypatch.setattr(secondlook, "_labels", lambda work, column, document: [doubt])
    monkeypatch.setattr(showcells, "can_show", lambda document, work: False)
    assert [d.get("look") for d in secondlook.of(world.id)] == [None]
    monkeypatch.setattr(showcells, "can_show", lambda document, work: True)
    assert [d.get("look") for d in secondlook.of(world.id)] == [doubt["look"]]
    import inspect
    assert 'scimap_show_cells of' not in inspect.getsource(secondlook)


def test_a_refused_move_is_titled_as_a_move_not_a_setting(world):  # noqa: F811
    """Live run: refusals on Research Next read "That setting cannot be used"."""
    import pytest

    from plexora.plugins.scimap.server import agenda, errors
    from plexora.plugins.scimap.server.adapter import RunError

    with pytest.raises(RunError) as refused:
        agenda.mark(world.id, "shuffle", "mv_1")
    assert errors.answer(refused.value)["title"] == "That move can't be made"
