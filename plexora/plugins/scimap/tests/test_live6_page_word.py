"""What the live AI test of 2027-01-01 (job C2) found where the page said more than the answer: an answer that called a
result an artifact under a page that read "Supported in one cohort", a citation whose numbers came from other steps, a
count of comparisons that counted hypotheses, and a stopped question listed as open."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence.belief import attempts  # noqa: E402
from plexora.plugins.scimap.server import answercheck, asked, assistant, notebooks, questions, research, secondlook, story, words  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_live_fixes_1231 import _supported  # noqa: E402
from plexora.plugins.scimap.tests.test_live_fixes_round3_words import DOUBT, _row  # noqa: E402

STATIC = Path(__file__).resolve().parents[1] / "static"


def _marked(world, monkeypatch):  # noqa: F811
    """A hypothesis that reads "Supported in one cohort" with something noticed beside it: `(id, the number of its step)`."""
    monkeypatch.setattr(secondlook, "of", lambda *a, **k: [DOUBT])
    held, out = _supported(world.id)
    held.ended(out)
    row = _row(world.id, held.ids[0])
    assert row["shown"] == "one_cohort" and row["mark"]
    cells = [c["id"] for c in world.cells()]
    return held.ids[0], cells.index(row["steps"][-1]["cell_id"]) + 1


# -- the lower reading reaches the page (finding 3) --------------------------------------------------


def test_the_outline_gives_the_page_word_with_its_mark(world, monkeypatch):  # noqa: F811
    hid, _ = _marked(world, monkeypatch)
    line, = questions.brief(world.id)
    assert f"[{hid}] Macrophages are fewer in the responder arm (main): supported in one cohort, worth checking." in line


def test_an_answer_on_a_marked_hypothesis_is_told_the_page_word_once(world, monkeypatch):  # noqa: F811
    """Nothing of the answer's words is read: it cites a step behind a hypothesis whose word holds with something
    noticed beside it, and nobody recorded a reading. Whether it holds it lower is the writer's to record."""
    hid, step = _marked(world, monkeypatch)
    text = f"The drop is probably an artifact [step {step}]."
    told = answercheck.page_word(world.id, text, ("cv_1", 1))
    assert told["hypothesis"] == hid and told["word"] == "Supported in one cohort"
    assert f"[{hid}]" in told["note"] and DOUBT["short"] in told["note"] and "kind critique" in told["note"]
    assert answercheck.page_word(world.id, text, ("cv_1", 1)) is None, "once a turn"
    assert answercheck.page_word(world.id, "It is an artifact.", ("cv_1", 2)) is None, "an answer that cites no step"
    assert answercheck.page_word(world.id, "One table was read [step 1].", ("cv_1", 2)) is None, "a step it does not rest on"
    assert answercheck.page_word(world.id, text, ("cv_1", 2))["hypothesis"] == hid, "the next turn is told again"
    # Recorded: the page reads Weak, and there is nothing left to tell.
    questions.record(world.id, "critique", hypothesis=hid, by={"kind": "assistant"}, text="The labels are in doubt.")
    assert _row(world.id, hid)["word"] == "Weak"
    assert answercheck.page_word(world.id, text, ("cv_1", 3)) is None


def test_a_check_made_in_the_question_s_turn_is_a_step_behind_its_hypothesis(world, monkeypatch):  # noqa: F811
    """The live answer cited the check step of the turn that asked the question, not the test's own step."""
    from plexora.plugins.scimap.server import store
    from plexora.plugins.scimap.tests import demo_cohort

    hid, _ = _marked(world, monkeypatch)
    q = questions.load(world.id)["questions"][0]
    questions.in_turn(world.id, q["id"], ["cv_1", 1])
    demo_cohort.step(world.id, "interaction")
    other = len(world.cells())
    text = f"It may be an artifact [step {other}]."
    assert answercheck.page_word(world.id, text, ("cv_1", 2)) is None
    store.mutate(world.id, lambda d: d["cells"][other - 1].update(by={"kind": "assistant", "conversation": "cv_1", "turn": 1, "role": "check"}))
    assert answercheck.page_word(world.id, text, ("cv_1", 2))["hypothesis"] == hid


def test_the_page_word_is_sent_back_within_the_shared_count_and_lowers_nothing(world, monkeypatch):  # noqa: F811
    hid, step = _marked(world, monkeypatch)
    turn = SimpleNamespace(sent_back=0, number=4)
    monkeypatch.setattr(assistant, "_at_work", lambda nb: ("cv_9", turn))
    monkeypatch.setattr(assistant, "_read_by_another", lambda *a, **k: None)
    check = assistant._answer_problem(world.id)  # noqa: SLF001
    text = f"Macrophages are fewer in responders, though the labels may be at fault [step {step}]."
    note = check(text)
    assert note and f"[{hid}]" in note and turn.sent_back == 1
    assert assistant._DOUBTED[world.id][0]["rule"] == "page_word"  # noqa: SLF001
    assert check(text) is None and turn.sent_back == 1, "told once; the answer then stands"
    assert _row(world.id, hid)["shown"] == "one_cohort", "code never lowers the word"
    turn.sent_back, turn.number = assistant.SENT_BACK, 5
    assert check(text) is None, "past the count nothing is sent back"


def test_a_marked_claim_is_not_established_and_says_so_where_it_is_listed(world, monkeypatch):  # noqa: F811
    hid, _ = _marked(world, monkeypatch)
    home = research.home(world.id)
    assert home["established"] == []
    row, = home["open"]
    assert row["hypothesis"] == hid and row["mark"]["word"] == "Worth checking" and row["badge"]["word"] == "Supported in one cohort"
    moved = next(c for c in research.changed(world.id) if c.get("hypothesis") == hid)
    assert moved["now"]["word"] == "Supported in one cohort \u00b7 Worth checking" and moved["now"]["tone"] == "warn"
    assert DOUBT["short"] in moved["detail"]
    # Looked at: established again, and the chip is the word alone.
    monkeypatch.setattr(secondlook, "settled", lambda document: {DOUBT["id"]: {"text": "Looked: they are macrophages."}})
    home = research.home(world.id)
    assert [e["hypothesis"] for e in home["established"]] == [hid] and home["open"] == []
    assert next(c for c in research.changed(world.id) if c.get("hypothesis") == hid)["now"]["word"] == "Supported in one cohort"


def test_in_short_says_the_mark_and_the_hypothesis_before_its_rival():
    finding = {"title": "T cell is higher in responder than in non-responder", "strength": "tested", "over": "12 patients",
               "pair": None, "groups": {"of": "responder"}, "hypotheses": []}
    main = {"text": "T cell share differs between the groups.", "word": "Supported in one cohort", "tone": "good", "mark": None, "role": "main"}
    rival = {"text": "T cell share is the same in both groups.", "word": "Against", "tone": "bad", "mark": None, "role": "rival"}
    assert story.in_short([{**finding, "hypotheses": [rival, main]}])["note"] == \
        "T cell share differs between the groups: supported in one cohort. T cell share is the same in both groups: against."
    assert story.in_short([{**finding, "hypotheses": [main]}])["note"] is None
    marked = {**main, "mark": words.noticed(["42% of T cells look like B cells."])}
    assert story.in_short([{**finding, "hypotheses": [marked, rival]}])["note"] == (
        "T cell share differs between the groups: supported in one cohort, worth checking. 42% of T cells look like B cells. "
        "T cell share is the same in both groups: against.")


# -- a citation whose numbers came from another step (finding 8) -------------------------------------


def _step(number, rows, tested=True, shows=True):
    step = SimpleNamespace(number=number, name=f"Compare {number}", id=f"c_{number}", tested=tested, shows=shows, levels=lambda: rows,
                           numbers=lambda: sorted(v for r in rows for v in r), ratios=lambda loose: [])
    step.from_test = lambda: step
    return step


def _stated(*values):
    return [(float(v), 0, True, f"{v}%", False, False) for v in values]


def test_two_numbers_side_by_side_are_found_in_the_row_that_holds_both():
    """Live: "In lot 1 it was 41% against 14% [step 3]" where step 3 is the overall comparison (37 against 15) and a
    check on 3 against 3 patients held the pair. One number alone is in any long table and says nothing."""
    cited = _step(3, [[14.63, 37.06], [26.66, 18.0], [14.22, 10.02]])
    lot = _step(6, [[13.72, 40.58], [28.35, 17.03]], shows=False)
    far = _step(9, [[15.54, 33.53]], shows=False)
    others = [(lot, ()), (far, ())]
    (pair, found), = answercheck._from_elsewhere(_stated(41, 14), [cited], others)  # noqa: SLF001
    assert found is lot and [p[3] for p in pair] == ["41%", "14%"]
    assert answercheck._from_elsewhere(_stated(37, 15), [cited], others) == [], "the cited step holds it"  # noqa: SLF001
    assert answercheck._from_elsewhere(_stated(37, 18), [cited], others) == [], "two rows of one column are the step's own"  # noqa: SLF001
    assert answercheck._from_elsewhere(_stated(41, 14), [cited], [*others, (_step(12, [[41.2, 14.1]]), ())]) == [], \
        "two analyses hold it: nothing is said"  # noqa: SLF001
    assert answercheck._from_elsewhere(_stated(41, 14), [cited], [(lot, (7,)), (_step(7, [[41.0, 13.9]]), (6,))])[0][1].number == 7, \
        "one analysis in two steps"  # noqa: SLF001
    # The sentence is what the step its numbers came from is: a test that cannot reach significance shows nothing.
    assert answercheck._kind("It was 41% against 14%.", [lot], every=True) == "observed"  # noqa: SLF001
    assert answercheck._kind("It was 37% against 15%.", [cited], stated=_stated(37, 15)) == "tested"  # noqa: SLF001
    assert answercheck._kind("It was compared.", [cited]) == "observed", "no number of the test in it"  # noqa: SLF001


def test_a_test_that_cannot_reach_significance_is_not_the_page_s_tested(world, monkeypatch):  # noqa: F811
    body = {"headline": "Too few patients to show a difference", "unit": {"unit": "patient", "n": 6, "describes": False},
            "contract": {"groups": ["a", "b"], "can_reach_alpha": False},
            "table": {"columns": [{"key": k, "label": k} for k in ("Cell type", "Mean % a", "Mean % b", "Share ratio (log2)")],
                      "rows": [["T cell", 13.72, 40.58, 1.62]]}}
    monkeypatch.setattr(notebooks, "summary", lambda nb, cid: body)
    held = answercheck._Step(world.id, 6, {"id": "c_x", "tool": "compare"})  # noqa: SLF001
    assert held.tested and not held.shows and held.levels() == [[13.72, 40.58]]
    monkeypatch.setattr(notebooks, "summary", lambda nb, cid: {**body, "contract": {"groups": ["a", "b"], "can_reach_alpha": True}})
    assert answercheck._Step(world.id, 6, {"id": "c_x", "tool": "compare"}).shows  # noqa: SLF001


# -- words and numbers (finding 14) ----------------------------------------------------------------


def test_a_hypothesis_and_its_rival_on_one_row_are_hypotheses_not_comparisons():
    one = {"claim": "h_1", "ref": "run_1", "outcome": "passed", "p": 0.0043, "effect": 0.85, "declared": True}
    counts = attempts.tally([one, {**one, "claim": "h_2", "outcome": "against"}])
    assert (counts["tried"], counts["comparisons"], counts["comparisons_passed"]) == (2, 1, 1)
    assert attempts.sentence(counts) == "1 of 1 comparison passed."
    screen = attempts.tally([{**one, "claim": f"h_{i}", "p": i / 100, "effect": i, "outcome": "passed" if i < 4 else "null"} for i in range(1, 42)])
    assert attempts.sentence(screen) == "3 of 41 comparisons passed."
    js = (STATIC / "scimapQuestions.js").read_text()
    assert "tried.comparisons > 1" in js, "one comparison is not a count worth a line"


def test_an_adjusted_p_says_what_it_covers_in_plain_words():
    h = {"test": {"row": ["Tumor cell"]}}
    v = {"status": "supported", "q": 0.0043, "family": 2,
         "row": {"label": "Tumor cell", "n": 11, "unit": "patient", "size": "1.8x in untreated against treated"}}
    assert questions._said(h, v) == "Tumor cell: 1.8x in untreated against treated, across 11 patients, adjusted p 0.0043 (2 tests)."  # noqa: SLF001
    assert questions._said(h, {**v, "family": 1}).endswith("across 11 patients, p 0.0043.")  # noqa: SLF001
    # As a step's line says a p (headlines.p_text): three decimals from 0.01 to 0.1, never "below 0.001".
    assert questions._said(h, {**v, "q": 0.0312}).endswith("adjusted p 0.031 (2 tests).")  # noqa: SLF001
    assert questions._said(h, {**v, "q": 0.00004, "family": 1}).endswith("p < 0.0001.")  # noqa: SLF001


def test_a_hypothesis_and_its_rival_on_one_row_show_one_p_not_an_adjusted_one():
    """Live, three rounds: step 03 said "adjusted p 0.011" for Tumor cell and Research "adjusted p 0.0043 (2 tests)". The
    two tests were the hypothesis and its rival on that one row: one comparison, whose p nothing had adjusted."""
    row = {"label": "Tumor cell", "n": 11, "unit": "patient", "size": "1.8x in untreated against treated", "p": 0.0043, "q": 0.011}
    verdicts = {"h_1": {"status": "supported", "q": 0.0043, "family": 2, "cell": "c_3", "row": row},
                "h_2": {"status": "against", "q": 0.0043, "family": 2, "cell": "c_3", "row": row},
                "h_3": {"status": "untested"}}
    questions._count_comparisons(verdicts, {"h_1": "q_1", "h_2": "q_1", "h_3": "q_1"})  # noqa: SLF001
    assert verdicts["h_1"]["comparisons"] == verdicts["h_2"]["comparisons"] == 1 and "comparisons" not in verdicts["h_3"]
    h = {"test": {"row": ["Tumor cell"]}}
    assert questions._said(h, verdicts["h_1"]).endswith("across 11 patients, p 0.0043.")  # noqa: SLF001
    assert questions._limits(verdicts["h_1"]) == ["It counts 11 patients, not cells."]  # noqa: SLF001
    # Two rows, or the same row of two steps: the p of each was corrected for the other, and the line says over how many.
    other = {"h_1": dict(verdicts["h_1"]), "h_2": {**verdicts["h_2"], "row": {**row, "label": "T cell"}}}
    questions._count_comparisons(other, {"h_1": "q_1", "h_2": "q_1"})  # noqa: SLF001
    assert questions._said(h, other["h_1"]).endswith("adjusted p 0.0043 (2 tests).")  # noqa: SLF001


def test_a_step_a_comparison_was_made_from_is_not_listed_as_found(monkeypatch):
    """Live: the Map's Found column listed "3. AT1 cell, % of all cells", a measure step's name."""
    from plexora.plugins.scimap.server import agentsteps

    monkeypatch.setattr(agentsteps, "step_name", lambda c: c["name"])
    cells = [{"id": "c_p", "tool": "prepare", "name": "Prepare", "state": "done"},
             {"id": "c_m", "tool": "python", "name": "AT1 cell, % of all cells", "state": "done"},
             {"id": "c_c", "tool": "compare", "name": "Compare groups", "state": "done"}]
    shown = {"notebook": {"cells": cells}, "dependents": {"c_m": {"direct": ["c_c"]}, "c_p": {"direct": ["c_m"]}}}
    h = {"id": "h_1", "text": "AT1 share differs", "status": "unsettled", "word": "Not shown", "tone": "plain", "mark": None,
         "steps": [{"cell_id": "c_m"}, {"cell_id": "c_c"}], "objections": [], "expects": None}
    book = {"questions": [{"id": "q_1", "text": "Do AT1 shares differ?", "status": "open", "badge": None, "answer": None, "hypotheses": [h]}]}
    found = [{"cell_id": "c_c", "title": "No clear difference between active and placebo", "strength": "tested", "clear": False, "detail": ""}]
    said = questions.graph("nb", shown, book, found, {})
    assert [n["id"] for n in said["nodes"] if n["column"] == "finding"] == ["c_c"]
    assert not [e for e in said["edges"] if "c_m" in (e["from"], e["to"])]
    # A step with a finding of its own that the comparison was made from still stands beside it.
    said = questions.graph("nb", shown, book, [{**found[0], "cell_id": "c_m", "title": "AT1 is 13% of cells"}, *found], {})
    assert [n["id"] for n in said["nodes"] if n["column"] == "finding"] == ["c_m", "c_c"]


# -- a question from a stopped turn (finding 20) ---------------------------------------------------


def test_a_turn_stopped_before_its_answer_is_read_as_stopped():
    events = [{"event": "anchor", "turn": 5}, {"event": "user_message", "text": "Compare AT1 cell shares between the arms."},
              {"event": "text", "text": "AT1 shares do not differ [step 4]."}, {"event": "stopped"},
              {"event": "turn_finished", "state": "stopped", "seq": 9}]
    turn, = asked.turns(events)
    assert turn["stopped"] and turn["answer"] == ""


def test_a_question_whose_only_turn_was_stopped_is_not_listed_as_open(world):  # noqa: F811
    by = {"kind": "assistant", "conversation": "cv_1", "turn": 5}
    qid = questions.record(world.id, "question", text="Do AT1 cell shares differ between the arms?", by={**by, "kind": "person"})["question"]
    hid = questions.record(world.id, "hypothesis", question=qid, text="AT1 cell share differs between arms", by=by)["hypothesis"]
    questions.in_turn(world.id, qid, ["cv_1", 5])
    assert [r["question"] for r in research.home(world.id)["open"]] == [qid]
    questions.stopped_in(world.id, qid, ["cv_1", 5])
    row, = questions.ledger(world.id)["questions"]
    assert row["stopped"] and row["id"] == qid, "it stays in the record and on the Research page"
    assert research.home(world.id)["open"] == []
    assert "stopped" not in questions.carried(world.id)["questions"][0]
    # Somebody went on with it (an objection in a later turn): it is open again.
    questions.record(world.id, "critique", hypothesis=hid, text="The arms differ in center.", by={**by, "turn": 6})
    assert [r["question"] for r in research.home(world.id)["open"]] == [qid]


def test_a_later_turn_or_a_question_from_the_page_is_never_hidden(world):  # noqa: F811
    qid = questions.record(world.id, "question", text="Is the stroma different?")["question"]
    questions.in_turn(world.id, qid, ["cv_1", 2])
    questions.stopped_in(world.id, qid, ["cv_1", 2])
    assert [r["question"] for r in research.home(world.id)["open"]] == [qid], "written on the page, on purpose"
    other = questions.record(world.id, "question", text="Do B cells differ?", by={"kind": "person", "conversation": "cv_1", "turn": 3})["question"]
    questions.record(world.id, "hypothesis", question=other, text="B cells differ", by={"kind": "assistant", "conversation": "cv_1", "turn": 3})
    for turn in (3, 4):
        questions.in_turn(world.id, other, ["cv_1", turn])
    questions.stopped_in(world.id, other, ["cv_1", 3])
    assert other in [r["question"] for r in research.home(world.id)["open"]], "a later turn about it was not stopped"


# -- the page's own files (findings 3, 10, 16, 17) ---------------------------------------------------


def test_the_map_s_legend_names_what_its_amber_dot_marks():
    js = (STATIC / "scimapQuestions.js").read_text()
    assert 'h("span.is-dot.is-warn", null, "Trend, or worth checking")' in js


def test_the_mode_has_one_name_and_each_choice_says_what_it_asks():
    """As the server holds it (spatialagents `policy.ASKS`): the words are true only while that table says so."""
    from spatialagents.policy import ASKS

    assert ASKS == {"auto": ("destructive",), "cowork": ("source_file_write", "destructive"),
                    "manual": ("reversible_write", "source_file_write", "destructive")}
    js = (STATIC / "scimapAssistant.js").read_text()
    assert '"Co-work"' not in js and '["cowork", "Co-working", "Co-working", "Asks before writing to your file, and before what cannot be undone"]' in js
    assert '["auto", "Automatic", "Auto", "Asks only before what cannot be undone"]' in js
    assert '["manual", "Manual", "Manual", "Asks before every step and every change"]' in js
    assert "current: id === now, tip: what" in js
    assert '"data-tooltip": item.tip || null' in (STATIC / "scimapWorkspace.js").read_text()


def test_the_credits_ring_is_a_meter_and_the_switches_have_no_second_line():
    css = (STATIC / "scimapAssistant.css").read_text()
    fill = re.search(r"\.sm-as-ring-fill \{[^}]*\}", css).group(0)
    assert "stroke-linecap: round" not in fill and "stroke-width: 5.6" in fill and "animation" not in fill
    for name in ("scimapAssistant.js", "scimapArrange.js"):
        assert 'class="sm-as-ring-fill" cx="9" cy="9" r="2.8" pathLength="100"' in (STATIC / name).read_text(), name
    js = (STATIC / "scimapAssistant.js").read_text()
    for title in ("Look things up online", "Use this computer", "Second reading"):
        line = next(ln for ln in js.splitlines() if f'"{title}"' in ln)
        assert 'h("small"' not in line, title
    assert ".sm-as-online small" not in css
    # "While it works", in the same dialog: what a switch does is on hover, and so is "For every notebook".
    block = (STATIC / "scimapNotebookSettings.js").read_text()
    check = block[block.index("const check = "):block.index("const panes = ")]
    assert 'h("small"' not in check and '"data-tooltip": tip' in check
    assert 'h("p.sm-nbs-scope", null, "For every notebook.")' not in block


def test_second_reading_is_a_switch_that_execution_mode_turns_off():
    js = (STATIC / "scimapAssistant.js").read_text()
    form = js[js.index("settingsForm() {"):js.index("/** The workspace drew its shell")]
    assert 'checked: s.second_reading || null' in form and "second_reading: reads" in form
    assert 'second.disabled = runsOnly' in form and '"Not used in Execution mode."' in form
    assert '"A second model checks each conclusion. Uses more AI credits."' in form


def test_no_grey_tag_after_a_sentence_and_no_grey_line_under_a_plot_title_or_the_mode_card_ring():
    js, css = (STATIC / "scimapAssistant.js").read_text(), (STATIC / "scimapAssistant.css").read_text()
    # What a sentence with no step is: the chip a cited step has, with what it means on hover (live: a grey "Reading"
    # read as the first word of the next sentence).
    assert "sm-as-kind" not in js + css and 'h("span.sm-as-cite.is-kind", { "data-tooltip": UNCITED[s] }, s)' in js
    assert re.search(r"\.sm-as-cite\.is-kind \{[^}]*border: 1px solid", css)
    # A plot's unit and pooling are on its title's tooltip, not a grey line under it.
    views = (STATIC / "scimapViews.js").read_text()
    caption = views[views.index("function caption(reg, title, note, extra)"):views.index("function offerButton")]
    assert 'h("span"' not in caption and "note].filter(Boolean)" in caption
    # The mode card's focus ring follows its rounded corners.
    assert ".sm-as-way:first-child { border-radius: 11px 11px 0 0; }" in css and ".sm-as-way:last-child { border-radius: 0 0 11px 11px; }" in css
