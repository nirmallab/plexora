"""The study as a model reads it: one text, the same for the same record, never over its budget, the question last to go."""

from __future__ import annotations

import pytest

from plexora.intelligence.belief import shown
from plexora.intelligence.context import cards
from plexora.intelligence.profile import _say, infer
from plexora.intelligence.record import actions, exclusions, study
from plexora.intelligence.record.store import InquiryStore
from plexora.intelligence.tests._cases import Rig, fake

QUESTION = "Is PD-L1 tied to response? It was seen once before."
PDL1 = {"subject": "PD-L1", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


def task(store, title, why, state="open"):
    store.transact(f"task:{title}", lambda tx: tx.emit("task.created", {
        "id": f"tk_{title[-7:]}", "type": "task", "kind": "look", "title": title, "text": why, "state": state,
        "by": {"kind": "model"}, "props": {}}))


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    study.setObjective(made.store, "Find what separates responders", why="Half the patients do not respond")
    question = made.question(QUESTION)
    made.asked = question
    claim = made.claim("PD-L1 is higher in R than NR", question=question, fields=PDL1)
    rival = made.claim("Cell density explains PD-L1", question=question, kind="hypothesis")
    actions.link(made.store, "alternative_to", rival, claim)
    samples = [f"s{i}" for i in range(16)]
    for label, q in (("one", 0.01), ("two", 0.8)):
        fake(made, [("PD-L1", 0.5, q)], label=label, samples=[f"{label}{s}" for s in samples],
             means={"R": [0.6], "NR": [0.1]}, arguments={"includeSamples": [f"{label}{s}" for s in samples]})
    actions.feedback(made.store, "critique", "The antibody lot changed halfway", node_id=claim)
    study.decide(made.store, "Count patients, not images", why="two images each", instead=["count images"])
    study.decide(made.store, "Use the 30 um radius", why="it is the signaling range")
    study.learn(made.store, "Clustering all markers together split the T cells by batch", applies="melanoma")
    task(made.store, "Look at image P04_pre", "It may be folded.")
    task(made.store, "Look at image P05_pre", "It is done.", state="done")
    exclusions.record(made.store, dataset=made.dataset, target_kind="image", target={"ids": ["P08_pre"]},
                      reason="technical", criterion={"metric": "focus", "op": "<", "threshold": 0.2}, approved=True)
    yield made
    made.close()


def profile():
    made = infer.infer({"modality": "imaging", "sample_ids": ["a"], "markers": ["CD3"]}, {})
    return {**made, "disease": infer.field("melanoma", "person")}


def test_the_card_holds_what_a_model_needs(rig):
    text = cards.card(rig.store, profile=profile())
    for name, title in cards.TITLES.items():
        assert (f"{title}\n" in text) is (name != "others"), title            # one question: no other to list
    assert QUESTION in text and "Find what separates responders." in text
    assert "PD-L1 is higher in R than NR" in text and "q 0.01" in text
    assert "On this question: 1 of 2 comparisons passed. None was written down as a test first." in text
    assert text.count("tl.compareGroups, ") == 3 and "In the whole study" not in text     # all of it is on this question
    assert "The antibody lot changed halfway." in text
    assert "- Count patients, not images. Why: two images each. Turned down: count images." in text
    assert text.index("Use the 30 um radius") < text.index("Count patients, not images")       # latest first
    assert "Look at image P04_pre" in text and "P05_pre" not in text
    assert "- Image P08_pre. Why: technical, focus < 0.2." in text
    assert "Data: multiplexed imaging, disease: melanoma," in text
    assert "Not shown for length" not in text and len(text) <= cards.BUDGET


def test_a_follow_up_in_the_chat_never_stands_in_for_the_research_question(rig):
    """Live test 2026-12-31: the card after compaction named "How sure is that?" as the question and dropped the
    result of the one it followed."""
    later = rig.question("Do CD4 T cells differ between R and NR?")
    rig.claim("CD4 T cells are higher in R than NR", question=later,
              fields={**PDL1, "subject": "CD4 T cells"})
    rig.question("How sure is that?")                                     # a follow-up: a question with no hypothesis
    assert cards.in_hand(rig.store) == later
    text = cards.card(rig.store, profile=profile())
    assert "QUESTION\nDo CD4 T cells differ between R and NR?" in text and "How sure is that?" not in text
    others = text.split("OTHER OPEN QUESTIONS\n", 1)[1].split("\n\n", 1)[0]
    assert others.startswith("- Is PD-L1 tied to response?") and "PD-L1 is higher in R than NR" in others
    assert "q 0.01" in others or "q 0.8" in others                            # its result goes with it


def test_the_words_are_the_records_own(rig):
    text = cards.card(rig.store)
    claim = next(c for c in rig.store.claimsOf(rig.asked) if "higher" in rig.store.claim(c)["text"])
    word = cards.WORDS[shown.word(rig.store, claim)]
    assert f"- {word} (" in text and "(c_" not in text and "run_" not in text


def test_the_same_record_gives_the_same_text_and_nothing_is_written(rig):
    before, revision = cards.card(rig.store, profile=profile()), rig.store.revision()
    assert cards.card(rig.store, profile=profile()) == before and rig.store.revision() == revision
    other = InquiryStore(rig.store.path)
    try:
        assert cards.card(other, profile=profile()) == before
    finally:
        other.close()
    study.decide(rig.store, "Leave the margin out", why="it is torn")
    assert cards.card(rig.store, profile=profile()) != before


def test_it_never_goes_over_and_gives_way_in_order(rig):
    full = cards.card(rig.store, profile=profile())
    seen = {name for name, title in cards.TITLES.items() if f"{title}\n" in full}
    order = [name for name in cards.GIVES_WAY if name in seen]              # the sections this card has
    entries = set(full.splitlines())
    for budget in range(len(full), 40, -37):
        text = cards.card(rig.store, profile=profile(), budget=budget)
        assert len(text) <= budget
        if budget > 120:
            assert "Is PD-L1 tied to response?" in text
        held = {name for name, title in cards.TITLES.items() if f"{title}\n" in text}
        assert held <= seen                                                  # what went does not come back
        seen = held
        gone = [name for name in order if name not in held]
        assert gone == order[:len(gone)] or budget < 120
        # Whole lines only: every line is one of the full card's, or says what was left off.
        assert all(line in entries or line.startswith("Not shown for length:") for line in text.splitlines()) \
            or budget < 120
    assert "Not shown for length: 1 lesson" in cards.card(rig.store, profile=profile(), budget=len(full) - 1)


def test_a_tiny_budget_keeps_the_question_and_never_half_a_sentence(rig):
    assert cards.card(rig.store, budget=len(QUESTION)) == QUESTION
    assert cards.card(rig.store, budget=30) == "Is PD-L1 tied to response?"
    assert cards.card(rig.store, budget=10) == ""


def test_a_question_can_be_named_and_an_empty_record_is_an_empty_card(rig, tmp_path):
    other = rig.question("Do B cells gather?")
    text = cards.card(rig.store, question_id=other)
    assert "QUESTION\nDo B cells gather?" in text
    # Two comparisons ran; the lines that only describe the runs are not two more.
    assert "In the whole study: 1 of 2 comparisons passed." in text
    assert f"QUESTION\n{QUESTION}" in cards.card(rig.store, question_id=rig.asked)
    empty = InquiryStore(tmp_path / "empty.sqlite")
    try:
        assert cards.card(empty) == ""
    finally:
        empty.close()


def test_what_a_sections_own_limit_leaves_off_is_counted(rig):
    for i in range(cards.MOST["decisions"]):
        study.decide(rig.store, f"Choice {i}", why="it is so")
    text = cards.card(rig.store)
    assert "Choice 0." in text and "Count patients" not in text
    assert text.endswith("Not shown for length: 2 decisions.")


def test_a_long_entry_is_cut_between_its_sentences(rig):
    long = "This sentence is one of many that say the same. " * 30
    study.decide(rig.store, "Keep the long note", why=long)
    line = next(l for l in cards.card(rig.store).splitlines() if "Keep the long note" in l)
    assert len(line) <= cards.LINE_CHARS + 2 and line.endswith("say the same.")
    assert len(_say.sentences(line[2:])) > 2


def test_a_declared_test_is_told_by_its_own_numbers_and_the_word_the_page_shows(rig):
    """Live test 2026-12-31: the card said q 0.14, the whole table's, and another word than the page for a pair that was
    written down first and holds at p 0.004."""
    claim = next(c for c in rig.store.claimsOf(rig.asked) if "higher" in rig.store.claim(c)["text"])
    for node in [e["dst"] for e in rig.store.edgesFrom(claim, "confounded_by")]:
        rig.store.transact(f"close:{node}", lambda tx, n=node: tx.emit("node.updated", {"id": n, "fields": {"state": "addressed"}}))
    verdict = {"status": "supported", "sign": 1, "q": .0043, "family": 1, "row": {"effect": .5, "p": .0043, "q": .14, "n": 12, "unit": "patient"}}
    rig.store.transact("verdict", lambda tx: tx.emit("node.updated", {"id": claim, "fields": {"props": {
        "verdict": verdict, "without": "It holds without P03 (p 0.02)."}}}))
    line = next(s for s in cards.card(rig.store).splitlines() if "PD-L1 is higher in R than NR" in s)
    assert line.startswith(f"- {cards.WORDS[shown.word(rig.store, claim)]} (")
    assert "Its test: effect 0.5, p 0.0043, n 12 (patient)." in line and "0.14" not in line
    assert "It holds without P03 (p 0.02)." in line
