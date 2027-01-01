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
    for part in ("They can be wrong", "To settle it: compare, without that image", "Keep every number that is right", "T cells fall too [step 3]",
                 "open again"):
        assert part in said, part
    assert "No more analyses can run" in review.note(_accept(POINT), can_run=False)
    assert review.note(_accept()) is None


def test_what_was_asked_and_not_run_stays_open():
    points = _accept(POINT, {**POINT, "check": None})["points"]
    assert [p["state"] for p in review.after(points, ["compare"])] == ["checked", "open"]
    assert [p["state"] for p in review.after(points, [])] == ["open", "open"]


def test_the_reviewer_is_given_no_list_of_what_goes_wrong():
    """What could be wrong depends on the data: a list would only find what is on it."""
    text = " ".join(review.packet({"draft": "x"})["system"].split()).casefold()
    for word in ("batch", "spillover", "segmentation", "cd8", "patient", "staining", "gate"):
        assert word not in text, word
