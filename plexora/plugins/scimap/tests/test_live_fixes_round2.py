"""What the second live AI test (2026-12-31) found: guards that never ran, a doubt that held down a result it does not touch,
and an answer check that took true warnings out of answers."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import answercheck, asked, designcheck, questions, secondlook, withoutthem
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_live_fixes_1231 import _supported


def _doubt(where="", about="Macrophage", like="Tumor", **more):
    return {"id": f"d_{where}_{about}", "about": [about, like], "where": where, "marker": "", "weight": .4,
            "seen": f"phenotype: {where}: 42% of its 1,665 {about} look like {like}.", "short": f"{where}: 42% of {about} look like {like}.",
            **more}


def _images(nb):
    from plexora.plugins.scimap.server import store, tools

    return {i: r["arm"] for i, r in tools._sample_rows(store.load(nb)).items()}  # noqa: SLF001


def _look(monkeypatch, *doubts):
    monkeypatch.setattr(secondlook, "of", lambda *a, **k: list(doubts))


# -- groups that are batches ----------------------------------------------------------------------


@pytest.mark.parametrize("declared", [
    {"tool": "composition", "between": {"by": "arm"}}, {"tool": "compare", "between": None, "params": {"by": "arm"}},
    {"tool": "mixed_model", "params": {"by": "arm"}}])
def test_groups_that_are_their_batches_are_seen_whichever_step_compares_them(world, monkeypatch, declared):  # noqa: F811
    """Live run, batch: declared on the Compare step itself, the effect read "Supported in one cohort"."""
    monkeypatch.setattr(designcheck, "of", lambda nb: [{"id": "lined_up", "level": "high", "columns": ["arm", "batch"], "text": "Its own batch."}])
    assert questions._lined_up(world.id, declared) == ["design", "Its own batch."]  # noqa: SLF001
    assert questions._lined_up(world.id, {"tool": "composition", "params": {"by": "arm"}}) is None  # noqa: SLF001


# -- a doubt about some images --------------------------------------------------------------------


def test_the_test_without_some_images_is_the_same_test_on_the_others(world):  # noqa: F811
    from scipy.stats import mannwhitneyu

    from plexora.plugins.scimap.server import notebooks, results, store

    _, out = _supported(world.id)
    cell = questions.load(world.id)["hypotheses"].popitem()[1]["ran"]["answer"]
    arms = _images(world.id)
    gone = {next(i for i, a in arms.items() if a == "responder")}
    found = withoutthem.images_out(world.id, cell, ["Macrophage"], gone)
    document = store.load(world.id)
    run = notebooks._shown_run(next(c for c in document["cells"] if c["id"] == cell))  # noqa: SLF001
    frame = results._samples_frame(notebooks.work_for(document, cell)["path"], run["effective"]["label"])  # noqa: SLF001
    rows = {str(r.get("patient")): (i, r["arm"]) for i, r in __import__(
        "plexora.plugins.scimap.server.tools", fromlist=["x"])._sample_rows(document).items()}  # noqa: SLF001
    sides = {"responder": [], "other": []}
    for name, value in frame["Macrophage"].items():
        image, arm = rows[str(name)]
        if image not in gone:
            sides["responder" if arm == "responder" else "other"].append(value)
    assert found["same_way"] and found["p"] == pytest.approx(mannwhitneyu(*sides.values(), method="exact").pvalue)
    assert withoutthem.images_out(world.id, cell, ["Macrophage"], set()) is None
    few = {i for i, a in arms.items() if a == "responder"}
    assert withoutthem.images_out(world.id, cell, ["Macrophage"], few)["p"] is None


def test_what_the_test_gives_without_those_images_is_told_and_code_settles_nothing(world, monkeypatch):  # noqa: F811
    """Live run, difference: two images with odd T cells held a real effect at "Weak", 3 of 3. What was noticed is told in
    numbers beside the verdict; code neither objects to the result nor answers an objection."""
    image = next(i for i, a in _images(world.id).items() if a == "responder")
    _look(monkeypatch, _doubt(image))
    held, out = _supported(world.id)
    told, = held.ended(out)["hypotheses"]
    assert told["verdict"].startswith("Supported") and not questions.load(world.id)["critiques"]
    less = told["noticed"]["without_those_images"]
    assert less.startswith(f"Without {image}: the same direction, median difference ") and ", p " in less and less in told["why"]
    assert "hold" not in less and told["noticed"]["what"] == [_doubt(image)["short"]]


def test_a_p_above_the_line_without_those_images_is_a_number_and_the_reader_objects(world, monkeypatch):  # noqa: F811
    """Live run, wrong_labels: p 0.041 with the two images and 0.15 without. No cutoff decides: the number is told, and the
    word goes down only when the assistant or a person objects."""
    image = next(iter(_images(world.id)))
    monkeypatch.setattr(withoutthem, "images_out", lambda *a: {
        "p": .15, "way": 1, "same_way": True, "effect": 2.0, "effect_all": 3.0, "left": {"a": 5, "b": 6}, "out": [image]})
    _look(monkeypatch, _doubt(image))
    held, out = _supported(world.id)
    told, = held.ended(out)["hypotheses"]
    assert told["verdict"].startswith("Supported") and not questions.load(world.id)["critiques"]
    assert f"Without {image}: the same direction, median difference 2 (3 with them), p 0.15, 5 a and 6 b." in told["why"]
    made = questions.record(world.id, "critique", hypothesis=held.ids[0], by={"kind": "assistant"},
                            text=f"Without {image} it is p 0.15: the result needs an image whose macrophages look like tumor.")
    assert questions.verdict_of(world.id, held.ids[0])["word"] == "Weak"
    held.ended(out)    # read again: code leaves the objection as it is
    assert questions.load(world.id)["critiques"][0]["state"] == "open"
    questions.record(world.id, "addressed", critique=made["critique"], note="Looked at the cells: they are macrophages.")
    assert questions.verdict_of(world.id, held.ids[0])["word"].startswith("Supported")


def test_what_was_noticed_about_other_cells_is_not_told_with_this_result(world, monkeypatch):  # noqa: F811
    _look(monkeypatch, _doubt("", "CD4 T cell", "CD8 T cell"), {**_doubt("", "CD4"), "about": ["CD4"], "marker": "CD4"})
    held, out = _supported(world.id)
    told, = held.ended(out)["hypotheses"]
    assert told["verdict"].startswith("Supported") and "noticed" not in told and not questions.load(world.id)["critiques"]
    assert asked._concerns({"about": ["CD8"], "marker": "CD8"}, ["CD8 T cell"])  # noqa: SLF001
    assert not asked._concerns({"about": ["T cell"], "marker": ""}, ["CD8 T cell"])  # noqa: SLF001


def test_what_was_noticed_holds_no_word_down_by_itself(world, monkeypatch):  # noqa: F811
    """An image unlike the others may be tissue of another kind. It is told; only an objection somebody records holds."""
    _look(monkeypatch, _doubt(""))
    held, out = _supported(world.id)
    told, = held.ended(out)["hypotheses"]
    assert told["noticed"]["what"] and questions.verdict_of(world.id, held.ids[0])["word"].startswith("Supported")
    questions.record(world.id, "critique", hypothesis=held.ids[0], text="The macrophages may be mislabelled tumor cells.")    # a person's
    assert questions.verdict_of(world.id, held.ids[0])["word"] == "Weak"


# -- the answer check -----------------------------------------------------------------------------


def _rules(nb, text):
    return [d["rule"] for d in answercheck.check(nb, text)["doubts"]]


def test_what_the_writer_was_told_is_never_taken_for_made_up(world, monkeypatch):  # noqa: F811
    """Live run: all 26 numbers the check questioned were true, and the warnings that held them were taken out."""
    _look(monkeypatch, _doubt("image_09"))
    monkeypatch.setattr(secondlook, "everywhere", lambda nb: {"doubts": [_doubt("image_09")], "steps": {}})
    held, out = _supported(world.id)
    held.ended(out)
    assert _rules(world.id, "In image 09, 42% of its 1,665 Macrophages look like tumor cells [step 2].") == []
    assert _rules(world.id, "Images 01 and 11 have macrophages that look like tumor cells [step 2].") == []
    assert _rules(world.id, "Macrophages are 87.31% of cells, and some look like tumor cells [step 2].") == ["number"]


def test_numbers_are_not_lost_among_names():
    stated = lambda s: [n[3] for n in answercheck._stated(s)]  # noqa: E731, SLF001
    assert stated("Images 01, 04 and 11 and patients 3-5 look odd.") == []
    assert stated("In image 9 and 42% of its cells") == ["42%"]
    assert stated("across 12 images and 1,665 cells") == ["12", "1,665"]


CLAIM = {"text": "CD8 T cells are closer to tumor", "word": "Supported in one cohort", "shown": "one_cohort",
         "test": {"row": ["CD8 T cell", "Epithelial"]}, "objections": [], "steps": [{"cell_id": "c1"}]}
KNOWN = {"CD8 T cell", "CD4 T cell", "Epithelial"}


@pytest.mark.parametrize("parts, n", [
    (["That CD8 T cells sit closer to epithelial cells is supported across patients."], 1),
    (["CD8 T cells near epithelial cells: supported in one cohort."], 1),
    # What a sentence is about is not guessed: one that names no row, or another pair, says nothing of the claim.
    (["CD8 T cells sit closer to epithelial cells.", "It is supported across patients."], 0),
    (["Yes, this is supported.", "CD8 T cells sit closer to epithelial cells in treated patients."], 0),
    (["CD8 T cells sit farther from CD4 T cells, which is supported."], 0),
    # Within one image is not the claim across patients, and no word but the page's own is read as its verdict.
    (["CD8 T cells sit significantly closer to epithelial cells within image 3."], 0),
    (["CD8 T cells sit closer to epithelial cells, and that holds in every image."], 0),
    (["That CD8 T cells sit closer to epithelial cells is not supported."], 0),
    (["Whether CD8 T cells sit closer to epithelial cells is supported depends on more patients."], 0)])
def test_only_a_claims_own_row_given_the_pages_word_is_overstated(parts, n):
    weak = {**CLAIM, "shown": "weak", "word": "Weak"}
    assert len(answercheck._overstated([weak], parts, KNOWN)) == n  # noqa: SLF001
    assert not answercheck._overstated([CLAIM], parts, KNOWN), "the page says it holds"  # noqa: SLF001


def test_an_overstated_claim_is_shown_beside_the_answer_and_never_sends_it_back():
    """It is read from words, which code cannot weigh: worth checking, not a contradiction."""
    assert "overstated" not in answercheck.CONTRADICTED
    assert not hasattr(answercheck, "_GOES_ON") and not hasattr(answercheck, "_HOLDS")


ROWS = [(["control", "treated"], [{"label": "CD8 T cell to CD4 T cell", "effect": 1.21, "of": "treated", "way": "distance"},
                                  {"label": "CD4 T cell to CD8 T cell", "effect": -.3, "of": "treated", "way": "distance"},
                                  {"label": "CD8 T cell to CD8 T cell", "effect": -.9, "of": "treated", "way": "distance"}])]


@pytest.mark.parametrize("said, wrong", [
    ("CD8 T cells sit farther from CD4 T cells in control than in treated, at a raw p of 0.004.", True),
    ("CD8 T cells sit farther from CD4 T cells in control than in treated patients (it doesn't survive correction).", True),
    ("CD8 T cells sit farther from CD4 T cells in treated than in control patients.", False),
    ("CD8 T cells sit closer to CD4 T cells in control than in treated patients.", False),
    ("CD8 T cells are not farther from CD4 T cells in control than in treated.", False)])
def test_a_difference_told_the_wrong_way_round_is_sent_back(said, wrong):
    found = answercheck._directions([said], ROWS)  # noqa: SLF001
    assert bool(found) is wrong
    assert not wrong or "farther in treated than in control" in found[0]["why"]


def _row(way, effect=1.21):
    return [(["control", "treated"], [{"label": "CD8 T cell to CD4 T cell", "effect": effect, "of": "treated", "way": way}])]


@pytest.mark.parametrize("said, way, wrong", [
    # A neighbor score that is higher in treated: the cells sit closer there, and "closer" says nothing of a score.
    ("CD8 T cells sit closer to CD4 T cells in treated than in control patients.", "amount", False),
    ("CD8 T cells sit farther from CD4 T cells in control than in treated patients.", "amount", False),
    ("CD8 T cells score higher next to CD4 T cells in control than in treated patients.", "amount", True),
    ("CD8 T cells score higher next to CD4 T cells in treated than in control patients.", "amount", False),
    # "More often near" is not more distance.
    ("CD8 T cells are more often near CD4 T cells in control than in treated patients.", "distance", False),
    ("CD8 T cells sit closer to CD4 T cells in treated than in control patients.", "distance", True),
    # A row that does not say which way its number runs is held against nothing.
    ("CD8 T cells sit closer to CD4 T cells in treated than in control patients.", None, False),
    ("CD8 T cells score higher next to CD4 T cells in control than in treated patients.", None, False)])
def test_a_direction_is_held_only_against_a_row_that_says_which_way_its_number_runs(said, way, wrong):
    found = answercheck._directions([said], _row(way))  # noqa: SLF001
    assert bool(found) is wrong, found
    assert not wrong or ("farther" if way == "distance" else "higher") + " in treated than in control" in found[0]["why"]


def test_a_compared_row_says_which_way_its_number_runs():
    way = questions._way  # noqa: SLF001
    assert way(None) == "amount", "a share, a count, a mean"
    assert way({"tool": "distance"}) == way({"tool": "distance", "chance": True}) == "distance"
    assert way({"tool": "interaction"}) == way({"tool": "polarization"}) == way({"tool": "svg"}) == "amount"
    assert way({"tool": "svg", "statistic": "geary"}) is None, "more of Geary's C is less of a pattern"
    table = {"columns": [{"key": k} for k in ("type", "effect", "p", "padj")], "rows": [["A to B", .5, .01, .02]]}
    body = {"contract": {"groups": ["control", "treated"], "reference": "control"}, "table": table}
    assert [r["way"] for r in questions.tested_rows("compare", {**body, "spatial": {"tool": "distance"}})] == ["distance"]
    assert [r["way"] for r in questions.tested_rows("compare", body)] == ["amount"]


def test_the_note_that_sends_an_answer_back_keeps_the_rest_of_it(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import assistant

    monkeypatch.setattr(answercheck, "after_answer", lambda *a, **k: {"doubts": [{"text": "x is 9", "rule": "direction", "outcome": "contradicted", "why": "It is the other way round."}]})
    note = assistant._answer_problem(world.id)("x is 9")  # noqa: SLF001
    assert "every warning" in note and "It is the other way round." in note
    # A contradiction is looked into: the step may be the one that is wrong (owner, 2026-12-31).
    assert "run what settles it" in note and "Run nothing new" not in note
    monkeypatch.setattr(answercheck, "after_answer", lambda *a, **k: {"doubts": [{"text": "x is 9", "rule": "number", "outcome": "unresolved", "why": "9 is not in step 2."}]})
    assert assistant._answer_problem(world.id)("x is 9") is None  # noqa: SLF001


# -- run again ------------------------------------------------------------------------------------


def test_an_analysis_run_again_brings_its_comparison_up_to_date_where_it_stands(world):  # noqa: F811
    """Live run, upstream_change: the rerun made a second Compare step, and the claim stayed "Out of date"."""
    import anndata

    from plexora.plugins.scimap.server import agentsteps, notebooks, store

    held, out = _supported(world.id)
    held.ended(out)
    nb, between, by = world.id, {"by": "arm", "replicate": "patient"}, {"kind": "assistant"}
    ran = questions.load(nb)["hypotheses"][held.ids[0]]["ran"]
    before = [c["id"] for c in store.load(nb)["cells"]]
    path = notebooks.work_of(store.load(nb), store.load(nb).get("data_current"))["path"]
    table = anndata.read_h5ad(path)    # the labels mended in another program
    first = table.obs.index[(table.obs["phenotype"].astype(str) == "Macrophage")][:5]
    table.obs["phenotype"] = [("Tumor" if i in set(first) else v) for i, v in table.obs["phenotype"].astype(str).items()]
    table.write_h5ad(path)
    assert questions.verdict_of(nb, held.ids[0])["word"] == "Out of date"
    said = agentsteps.analyze(nb, "composition", None, cell_id=ran["cell"], between=between, confirm=True, by=by)
    assert said["comparison"]["cell_id"] == ran["answer"]
    assert [c["id"] for c in store.load(nb)["cells"]] == before
    assert questions.verdict_of(nb, held.ids[0])["word"].startswith("Supported")


def test_a_claim_whose_test_ran_again_is_read_again_and_told_whoever_asked(world, monkeypatch):  # noqa: F811
    held, out = _supported(world.id)
    held.ended(out)
    _look(monkeypatch, _doubt(""))
    answer = questions.load(world.id)["hypotheses"][held.ids[0]]["ran"]["answer"]
    assert asked.told_again(world.id, {"status": "done", "cell_id": answer, "reused": True}) is None
    told = asked.told_again(world.id, {"status": "done", "cell_id": "c_other", "comparison": {"status": "done", "cell_id": answer}})
    assert told["hypotheses"][0]["verdict"].startswith("Supported") and told["hypotheses"][0]["noticed"]["what"]


def test_a_distance_against_chance_is_labelled_log2_where_it_is_read():
    """Live run: "about 3 times what chance gives" for a log2 of 2.9, which is 7.5 times."""
    import inspect

    from plexora.plugins.scimap.server import results

    assert results._result_pairs({"display": {"result": {"tool": "distance", "chance": True}}}, {})["logged"]  # noqa: SLF001
    assert '(pairs or {}).get("logged")' in inspect.getsource(results.compare_summary)


# -- evidence is checked, science is not ----------------------------------------------------------


def _outcomes(nb, text):
    return {d["rule"]: d["outcome"] for d in answercheck.check(nb, text)["doubts"]}


def test_only_what_the_results_contradict_sends_an_answer_back(world, monkeypatch):  # noqa: F811
    """Owner, 2026-12-31: an unresolved claim is looked into, never refused. In two live runs none of the 26 numbers
    that sent an answer back was wrong."""
    _look(monkeypatch)
    held, out = _supported(world.id)
    assert _outcomes(world.id, "Macrophages are at 87.31% in responders [step 2].").get("number") == "unresolved"
    held.ended(out)
    other = next(a for a in _images(world.id).values() if a != "responder")
    wrong = _outcomes(world.id, f"Macrophages are higher in the responder than in the {other} arm.")
    assert wrong.get("direction") == "contradicted"


def test_a_claim_may_be_told_more_carefully_than_the_page_but_not_more_surely():
    claim = {"text": "Macrophages are higher", "test": {"row": ["Macrophage"]}, "said": "p 0.3, across 12 patients.",
             "objections": [], "steps": []}
    weak = answercheck._overstated([{**claim, "word": "Weak", "shown": "weak"}], ["The macrophage difference is supported."], set())  # noqa: SLF001
    held = answercheck._overstated([{**claim, "word": "Supported in one cohort", "shown": "one_cohort"}],  # noqa: SLF001
                                 ["The macrophage difference is only a trend."], set())
    assert [d["rule"] for d in weak] == ["overstated"] and "p 0.3" in weak[0]["why"] and "\u201cWeak\u201d" in weak[0]["why"]
    assert held == [], "the writer may have a reason: a second scientist weighs it"


def test_a_sentence_about_another_cell_type_is_not_about_the_claim():
    claim = {"text": "T cells are higher", "test": {"row": ["T cell"]}, "said": "", "objections": [], "steps": [],
             "word": "Weak", "shown": "weak"}
    told = lambda s: answercheck._overstated([claim], [s], {"CD8 T cell", "T cell", "B cell"})  # noqa: SLF001, E731
    assert not told("The CD8 T cell difference is supported.")
    assert not told("B cells are supported, unlike T cells.")
    assert told("The T cell difference is supported.")


def test_what_a_look_at_cells_said_is_known_and_an_old_step_is_not():
    from plexora.plugins.scimap.server import assistant

    nb = "nb_given"
    answercheck.given(nb, {"ok": True, "result": {"cells": {"n": 24, "share_dim": .4173}, "grid": [[i + .77 for i in range(900)]]}})
    assert .4173 in answercheck._GIVEN[nb] and 24 in answercheck._GIVEN[nb]  # noqa: SLF001
    assert 500.77 not in answercheck._GIVEN[nb]  # noqa: SLF001
    assert {"scimap.analyze", "scimap.step.look", "scimap.notebook.read"} <= set(assistant.IN_STEPS)
    assert "scimap.cells.show" not in assistant.IN_STEPS


def test_later_turns_read_what_was_planned_before_the_screen_around_it(world, monkeypatch):  # noqa: F811
    """Live run: "No difference between the groups passes: of 109 pairs..." was read, turns later, as the answer to the
    one pair that was asked about and holds."""
    from plexora.plugins.scimap.server import agentsteps

    _look(monkeypatch)
    held, out = _supported(world.id)
    held.ended(out)
    row = questions.verdict_of(world.id, held.ids[0])
    cell = row["steps"][-1]["cell_id"]
    said = agentsteps.digest(world.id, cell)["result"]
    assert said.startswith("Written down before it ran: ") and row["said"] in said
    line = next(s for s in agentsteps.outline(world.id)["steps"] if "Written down before it ran: " in str(s))
    assert row["word"] in str(line)


def test_a_question_is_quoted_in_the_outline(world):  # noqa: F811
    """"P05, which image had a fold" came back as a fold in P05."""
    questions.record(world.id, "question", text="Does the fold in P05 matter?")
    assert "asked: \u201cDoes the fold in P05 matter?\u201d" in questions.brief(world.id)[0]


def test_a_scripts_test_may_be_written_down_between_groups(world):  # noqa: F811
    """"The result of Python is not compared between groups" refused the one way to declare a test of a script."""
    declared = questions._declared(world.id, {"tool": "python", "row": ["Macrophage"], "expect": "higher",  # noqa: SLF001
                                              "group": "responder", "between": {"by": "arm"}})
    assert declared["between"] is None and questions._groups_by(declared) == "arm"  # noqa: SLF001
