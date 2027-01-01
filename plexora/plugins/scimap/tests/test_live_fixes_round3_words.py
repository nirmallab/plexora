"""What the third live AI test (2027-01-01) found in the page's words: a word that held above an answer that doubted it, a
hypothesis of no difference supported by a difference, "Too little data" for a test on enough samples that found nothing,
and findings that did not say what they were computed on."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence.belief.shown import of as shown_of  # noqa: E402
from plexora.intelligence.record import verdicts  # noqa: E402
from plexora.plugins.scimap.server import asked, ideas, questions, research, secondlook, story, words  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_live_fixes_1231 import _supported  # noqa: E402
from plexora.plugins.scimap.tests.test_study_record import BETWEEN, _asked  # noqa: E402

DOUBT = {"id": "d_1", "about": ["Macrophage", "Tumor"], "where": "", "marker": "", "weight": .4,
         "seen": "phenotype: In every image, 42% of its 1,665 Macrophage look like Tumor.",
         "short": "42% of Macrophage look like Tumor."}


def _row(nb, hid):
    return next(h for q in questions.ledger(nb)["questions"] for h in q["hypotheses"] if h["id"] == hid)


def _everywhere(world, hid):  # noqa: F811
    """The word of one hypothesis in every place that shows it: the question's row, the study's home, the map, the
    finding it stands under, and what the ideas' writer is shown."""
    said = world.get("/questions?map=1&findings=1").json["ledger"]
    row = next(h for q in said["questions"] for h in q["hypotheses"] if h["id"] == hid)
    home = research.home(world.id)
    claim = next(c for f in said["findings"]["highlights"] for c in f["hypotheses"] if c["id"] == hid)
    node = next(n for n in said["map"]["nodes"] if n["id"] == hid)
    from plexora.plugins.scimap.server import notebooks

    shown = notebooks.view(world.id)
    found = story.highlights(world.id, shown, questions.findings(world.id, shown, said))
    return {"row": row, "established": [e for e in home["established"] if e["hypothesis"] == hid], "node": node,
            "claim": claim, "short": said["findings"]["short"], "digest": story.digest(world.id, shown, found, said)}


# -- the page shows the lower reading ---------------------------------------------------------------


def test_the_reply_to_a_test_gives_the_id_a_lower_reading_is_recorded_against(world):  # noqa: F811
    """The answer doubted the result and the page kept "Supported in one cohort": the model was told to record an
    objection and was never given the hypothesis's id to record it against."""
    held, out = _supported(world.id)
    told = held.ended(out)
    assert told["hypotheses"][0]["id"] == held.ids[0] and told["hypotheses"][0]["verdict"].startswith("Supported")
    assert "kind: critique" in told["how_to_read"] and "Weak" in told["how_to_read"]
    assert len(told["how_to_read"]) <= 313, "what is told with every verdict does not grow"


def test_a_lower_reading_the_assistant_records_is_the_word_everywhere(world):  # noqa: F811
    held, out = _supported(world.id)
    hid = held.ids[0]
    before = _everywhere(world, hid)
    assert before["row"]["shown"] == "one_cohort" and len(before["established"]) == 1
    made_ = questions.record(world.id, "critique", hypothesis=hid, by={"kind": "assistant", "conversation": "cv_1", "turn": 1},
                             text="The gap most likely reflects mislabeled cells.")
    now = _everywhere(world, hid)
    assert now["row"]["word"] == now["claim"]["word"] == "Weak"
    # The Research page and its map say the same lower reading in the page's word.
    assert now["row"]["page"] == now["claim"]["page"] == now["node"]["word"] == "Hint"
    assert now["established"] == [], "what the assistant reads lower is not listed as established"
    assert "(weak)" in now["digest"] and "supported" not in now["digest"].split("ASKED:")[1]
    assert now["short"]["note"].startswith("Macrophages are fewer in the responder arm: hint.")
    assert now["row"]["reason"] == "The test holds, but something that could explain it away is still open."
    # Addressed: the word returns to the most the evidence carries.
    questions.record(world.id, "addressed", critique=made_["critique"], note="Looked at the cells: they are macrophages.")
    back = _everywhere(world, hid)
    assert back["row"]["shown"] == back["established"][0]["badge"]["shown"] == "one_cohort"
    assert back["row"]["word"] == "Supported in one cohort" and back["row"]["mark"] is None


def test_what_was_noticed_stands_beside_a_word_that_holds_until_somebody_judges_it(world, monkeypatch):  # noqa: F811
    """Nothing is recorded and nothing is lowered: the numbers the tool told beside the verdict are shown beside the
    word, so "Supported in one cohort" never stands alone above an answer that doubts it."""
    monkeypatch.setattr(secondlook, "of", lambda *a, **k: [DOUBT])
    held, out = _supported(world.id)
    hid = held.ids[0]
    held.ended(out)
    assert questions.load(world.id)["critiques"] == []
    now = _everywhere(world, hid)
    mark = {"word": "Worth checking", "tone": "warn", "text": DOUBT["short"]}
    assert now["row"]["shown"] == "one_cohort" and now["row"]["mark"] == mark
    assert now["established"] == [] and now["claim"]["mark"] == mark, "a marked claim is not listed as established"
    assert now["node"] == {**now["node"], "word": "Hint \u00b7 Worth checking", "tone": "warn", "said": DOUBT["short"]}
    assert f"noticed: {DOUBT['short']}" in now["digest"] and DOUBT["short"] in now["short"]["note"]
    # An objection is somebody's judgment of it: the word says so, and the mark has done its work.
    made_ = questions.record(world.id, "critique", hypothesis=hid, text="The macrophages may be mislabeled tumor cells.")
    assert (_row(world.id, hid)["word"], _row(world.id, hid)["mark"]) == ("Weak", None)
    questions.record(world.id, "addressed", critique=made_["critique"], note="They are macrophages.")
    assert (_row(world.id, hid)["shown"], _row(world.id, hid)["mark"]) == ("one_cohort", None)


def test_what_somebody_looked_at_is_no_longer_beside_the_word(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(secondlook, "of", lambda *a, **k: [DOUBT])
    held, out = _supported(world.id)
    held.ended(out)
    assert _row(world.id, held.ids[0])["mark"]
    monkeypatch.setattr(secondlook, "settled", lambda document: {DOUBT["id"]: {"text": "Looked: they are macrophages."}})
    assert _row(world.id, held.ids[0])["mark"] is None
    # Run again with nothing noticed: nothing is kept from the run before.
    monkeypatch.setattr(secondlook, "settled", lambda document: {})
    monkeypatch.setattr(secondlook, "of", lambda *a, **k: [])
    questions.test(world.id, held.ids[0])
    assert questions.load(world.id)["hypotheses"][held.ids[0]].get("noticed") is None


def test_a_summary_written_before_a_word_changed_gives_way_to_the_steps_own_lines(world, monkeypatch):  # noqa: F811
    """"In short" said "this held up in a formal test" beside an answer that doubted it."""
    held, out = _supported(world.id)
    hid = held.ids[0]
    questions.ledger(world.id)    # the word is kept, with when
    import time

    found = story.highlights(world.id)
    book = ideas.load(world.id)
    written = {"text": "Macrophages are fewer in responders, and this held up in a formal test.", "key": ideas.key(found), "unresolved": []}
    monkeypatch.setattr(ideas, "load", lambda nb: {**book, "summary": written, "made": {"key": ideas.key(found), "at": time.time() + 1}})
    short = world.get("/questions?findings=1").json["ledger"]["findings"]["short"]
    assert short["by"] == "assistant" and short["text"] == written["text"]
    monkeypatch.setattr(ideas, "load", lambda nb: {**book, "summary": written, "made": {"key": ideas.key(found), "at": time.time() - 1}})
    questions.record(world.id, "critique", hypothesis=hid, text="The gap may be mislabeled cells.")
    short = world.get("/questions?findings=1").json["ledger"]["findings"]["short"]
    assert short["by"] == "steps" and "held up" not in short["text"] and ": hint." in short["note"]


# -- a hypothesis of no difference ------------------------------------------------------------------


def test_no_difference_is_never_supported_and_a_difference_is_against_it():
    row = {"effect": 1.0, "p": .004, "unit": "patient", "n": 11, "smallest": 5}
    item = {"question": "q", "populations": ["Tumor cell"], "sign": 1, "row": row}
    plain, same = verdicts.settle({"a": dict(item), "b": {**item, "same": True}}).values()
    assert (plain["status"], same["status"]) == ("supported", "against")
    assert shown_of(verdicts.kept(same)) == "against" and words.why("against", same) == "It supposes no difference, and a test found one."
    quiet = verdicts.settle({"b": {**item, "same": True, "row": {**row, "p": .9}}})["b"]
    assert quiet["status"] == "unsettled" and shown_of(verdicts.kept(quiet)) == "not_shown"
    # Close to the line leans to a difference, which is nothing a hypothesis of none can lean on.
    near = verdicts.settle({"b": {**item, "same": True, "row": {**row, "p": .06}}})["b"]
    assert shown_of(verdicts.kept(near)) == "not_shown" and verdicts.leans({**near, "row": {**row, "agree": [4, 4]}}) == 0
    assert shown_of({**verdicts.kept(quiet), "short": ["same_split", "x"]}) == "not_shown"
    assert shown_of({**verdicts.kept(quiet), "short": ["design", "x"]}) == "too_little"


def test_a_rival_of_no_difference_reads_against_on_the_p_that_supports_the_main_one(world):  # noqa: F811
    """Live test: "No difference; any gap comes from run or staining batch" read "Supported in one cohort" on the same
    p of 0.0043 as the hypothesis it is the rival of."""
    q, main = _asked(world.id)
    rival = questions.record(world.id, "hypothesis", question=q, role="rival", text="No difference between the arms", test={
        "tool": "composition", "params": {}, "between": BETWEEN, "row": ["Macrophage"], "expect": "same"})["hypothesis"]
    assert questions.expectation(questions.load(world.id)["hypotheses"][rival]["test"]).startswith(
        "Macrophage: no difference between arm groups, by ")
    questions.test(world.id, main)
    questions.test(world.id, rival)
    a, b = _row(world.id, main), _row(world.id, rival)
    assert (a["shown"], b["shown"], b["status"]) == ("one_cohort", "against", "against")
    assert b["reason"] == "It supposes no difference, and a test found one."
    from plexora.plugins.scimap.server import door

    assert door.sync(world.id).status(rival) == "contradicted"
    form = questions.forms(world.id)
    assert all(["same", "no difference"] in s["ways"] for s in form["shapes"])
    assert questions.from_form(world.id, {"shape": "share", "a": "Macrophage", "way": "same", "by": "arm", "group": "responder",
                                          "column": form["types"][0]["name"]})["group"] is None


def test_the_tool_takes_no_difference_as_an_expectation(world):  # noqa: F811
    from plexora.agent import registry

    for name in ("scimap.analyze", "scimap.questions.record"):
        assert '"same"' in __import__("json").dumps(registry.get(name).input_model.model_json_schema())


# -- tested on enough samples, and nothing found ----------------------------------------------------


def test_a_test_on_enough_samples_that_found_nothing_is_not_too_little_data(world):  # noqa: F811
    """Live test: 7 against 7 subjects at p 0.9 read "Too little data", the word of fewer than 3 per arm."""
    row = {"effect": -.01, "p": .9, "unit": "subject", "n": 14}
    assert shown_of({"status": "unsettled", "row": row, "sign": 1, "q": .9}) == "not_shown"
    assert shown_of({"status": "too_few"}) == "too_little"
    assert shown_of({"status": "unsettled", "row": row, "sign": 1, "q": .9, "short": ["design", "Each arm is its own batch."]}) == "too_little"
    assert words.badge("not_shown") == {"shown": "not_shown", "word": "Not shown", "tone": words.SHOWN["too_little"][1],
                                        "page": "No difference seen", "page_tone": "plain",
                                        "tip": "A test ran and did not show it. It is not ruled out"}
    assert words.why("not_shown", {"status": "unsettled", "row": row}) == "A test ran and did not show it. It is not ruled out."
    assert words.why("too_little", {"status": "too_few"}) == "Too few samples to test it."
    assert set(words.SHOWN) >= set(words.FINDINGS) == set(words.ORDER) == set(words.MEANS) - {"rejected"}
    from plexora.intelligence.agenda import moves
    from plexora.intelligence.belief import shown
    from plexora.intelligence.context import cards
    from plexora.plugins.scimap.server import answercheck

    assert shown.FINDINGS == words.FINDINGS and cards.WORDS["not_shown"] == "Not shown"
    assert "not_shown" in moves.SETTLED and "not_shown" in answercheck._DOWN  # noqa: SLF001
    # In the page of a live notebook: a cell type that does not differ between the arms.
    q = questions.record(world.id, "question", text="Does any other type differ?")["question"]
    flat = []
    for name in questions.forms(world.id)["types"][0]["values"]:
        h = questions.record(world.id, "hypothesis", question=q, text=f"{name} differs", test={
            "tool": "composition", "params": {}, "between": BETWEEN, "row": [name], "expect": "different"})["hypothesis"]
        questions.test(world.id, h)
        flat.append(_row(world.id, h))
    quiet = [h for h in flat if h["status"] == "unsettled" and h["shown"] != "weak"]
    assert quiet and all(h["word"] == "Not shown" and h["tone"] == "plain" for h in quiet), [(h["text"], h["word"]) for h in flat]
    assert research.why(world.id, quiet[0]["id"])["neither"], "a test that found nothing is neither for it nor against it"


# -- what a finding was computed on, and what an idea says ---------------------------------------------


def test_a_finding_on_part_of_the_cells_says_which_part():
    """Live test: "Mast cells are the most common: 20% of cells" (2 images left by a filter) stood beside "Endothelial
    cells are the most common: 21% of cells" (all 11) as if they were one finding told twice."""
    document = {"working": {"path": "w.h5ad", "n_cells": 2064}, "cells": [{"id": "c_1"}, {"id": "c_2", "data_id": "d_1"}],
                "data": [{"id": "d_1", "name": "Passed quality", "kind": "subset", "path": "s.h5ad", "source": None, "n_cells": 428}]}
    assert questions._part(document, "c_1") is None  # noqa: SLF001
    assert questions._part(document, "c_2") == "On the subset Passed quality: 428 of 2,064 cells."  # noqa: SLF001


def test_a_written_idea_never_shows_the_ids_of_the_findings():
    """Live test: "Mast cells and endothelial cells are the two most common types (F3, F5), so ..."."""
    found = [{"cell_id": f"c_{i}", "title": f"Finding {i}", "tool": "composition", "pair": None} for i in range(1, 6)]
    said = {"ideas": [{"text": "Mast cells gather around vessels [F3].", "question": "Do mast cells gather around vessels (F3)?",
                       "kind": "mechanism", "why": "Mast and endothelial cells are the two most common types (F3, F5), so it is plausible.",
                       "findings": ["F3", "F5"], "if_so": "More often than chance (F3 and F5).", "search": "mast cells vessels",
                       "needs": ""}]}
    idea, = ideas.kept_ideas(said, found)
    assert idea["basis"] == ["c_3", "c_5"]
    assert idea["why"] == "Mast and endothelial cells are the two most common types, so it is plausible."
    assert not [v for v in (idea["text"], idea["question"], idea["why"], idea["shows"]) if "F3" in v or "F5" in v]
    assert ideas.kept_summary("Mast cells are common (F3). CAF1 is a cell type.", ["1"])[0] == "Mast cells are common. CAF1 is a cell type."
    assert "too few samples to test" not in ideas.WRITE_SYSTEM


def test_the_lines_in_short_never_say_more_than_the_page_s_word():
    finding = {"title": "Tumor cell is higher in untreated than in treated", "strength": "tested", "over": "11 patients",
               "pair": None, "groups": {"of": "untreated"}, "hypotheses": []}
    assert story.in_short([finding])["note"] is None
    weak = {"text": "Treated patients have fewer tumor cells.", **words.badge("weak"), "mark": None}
    assert story.in_short([{**finding, "hypotheses": [weak]}])["note"] == "Treated patients have fewer tumor cells: hint."
    marked = {**weak, **words.badge("one_cohort", True), "mark": words.noticed(["42% of Tumor look like Fibroblast."])}
    assert story.in_short([{**finding, "hypotheses": [marked]}])["note"] == \
        "Treated patients have fewer tumor cells: hint, worth checking. 42% of Tumor look like Fibroblast."
    assert story.in_short([{**finding, "hypotheses": [{**weak, **words.badge("one_cohort")}]}])["note"] is None
