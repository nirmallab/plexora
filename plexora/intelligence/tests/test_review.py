"""A second reading of a conclusion: what is passed on, what is dropped, and that it only ever asks."""

from __future__ import annotations

from plexora.intelligence import review

POINT = {"about": "B cells are higher", "problem": "One image holds most of them", "would_change": "It would rest on one patient.",
         "steps": [2], "check": {"tool": "compare", "how": "without that image"}}


def _accept(*points, left=(), steps=(1, 2, 3), tools=("compare",)):
    return review.accept({"points": list(points), "left_out": list(left)}, steps=steps, tools=tools)


def test_a_point_rests_on_steps_there_are_and_says_what_it_would_change():
    assert _accept(POINT)["points"] == [POINT]
    assert not _accept({**POINT, "steps": [9]})["points"] and not _accept({**POINT, "would_change": ""})["points"]
    # What this data cannot run is no check, and the point stays.
    assert _accept({**POINT, "check": {"tool": "x_ray", "how": "look"}})["points"][0]["check"] is None
    assert len(_accept(*[POINT] * 9)["points"]) == review.MOST_POINTS
    assert review.accept("not an object at all" and None, steps=[1]) == {"points": [], "left_out": []}


def test_the_writer_is_asked_to_go_on_and_to_keep_what_is_right():
    said = review.note(_accept(POINT, left=[{"says": "T cells fall too", "steps": [3]}]))
    for part in ("they can be wrong", "To settle it: compare, without that image", "Keep every number that is right", "T cells fall too [step 3]",
                 "run it, or another that settles the point better"):
        assert part in said, part
    assert "No more analyses can run" in review.note(_accept(POINT), can_run=False)
    assert review.note(_accept()) is None


def test_a_point_is_the_readers_claim_and_one_that_names_no_check_asks_for_no_analysis():
    """Live run: the reader stated a confound the data did not have, and the answer repeated it."""
    said = review.note(_accept({**POINT, "check": None}))
    assert "the reader's claims" in said and "does not show" in said and "before you repeat it" in said
    assert "No new analysis is asked for" in said and "run it" not in said and "To settle it" not in said
    assert "No new analysis is asked for" not in review.note(_accept(POINT))


def test_what_is_passed_on_ends_at_a_whole_sentence_or_word():
    long = "One image holds most of them. " + "The second sentence goes on and on without an end " * 12
    point = _accept({**POINT, "problem": long, "would_change": "word " * 100})["points"][0]
    assert point["problem"] == "One image holds most of them."
    assert len(point["would_change"]) <= review.WOULD + 1 and point["would_change"].endswith("word\u2026")
    assert _accept({**POINT, "problem": "p = 0.04 in 3 vs. 4 images " * 30})["points"][0]["problem"].endswith("\u2026")


def test_the_page_is_told_what_is_being_checked_in_the_readers_words():
    plain = {**POINT, "problem": "No check for this one. It is long.", "check": None}
    assert review.checking(_accept(plain, POINT)) == "One image holds most of them"
    assert review.checking(_accept(plain)) == "No check for this one. It is long"
    assert review.checking(_accept(left=[{"says": "T cells fall too.", "steps": [3]}])) == "T cells fall too"
    assert review.checking(_accept()) == ""
    assert len(review.checking(_accept({**POINT, "problem": "A sentence that does not end " * 20}))) <= review.SHOWN + 1


def test_the_instruction_asks_for_what_matters_and_stays_short():
    text = " ".join(review.packet({"draft": "x"})["system"].split())
    assert len(text) <= 1_815, len(text)
    for part in ("already says or hedges", "never a statement", "No points is a good answer"):
        assert part in text, part


def test_what_was_asked_and_not_run_stays_open():
    points = _accept(POINT, {**POINT, "check": None})["points"]
    assert [p["state"] for p in review.after(points, ["compare"])] == ["checked", "open"]
    assert [p["state"] for p in review.after(points, [])] == ["open", "open"]


def test_the_reviewer_is_given_no_list_of_what_goes_wrong():
    """What could be wrong depends on the data: a list would only find what is on it."""
    text = " ".join(review.packet({"draft": "x"})["system"].split()).casefold()
    for word in ("batch", "spillover", "segmentation", "cd8", "patient", "staining", "gate"):
        assert word not in text, word
