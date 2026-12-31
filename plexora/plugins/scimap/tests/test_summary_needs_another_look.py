"""A summary that rests on a step since gone out of date says so, and stops saying so when the step stands again."""

from plexora.plugins.scimap.server import summaries


def _cells(state, cause=None):
    # A step as the page's view has it: why it is out of date sits under `stale`.
    return [{"id": "c1", "state": "done"}, {"id": "c2", "state": state, "stale": {"reason": cause} if cause else None},
            {"id": "c3", "state": "done"}]


SUMMARY = {"id": "s_1", "text": "CD8 T cells are closer [step 2].", "cites": {"2": "c2"}, "after": "c3"}


def test_a_summary_citing_an_outdated_step_needs_another_look():
    said = summaries.look_again(SUMMARY, _cells("outdated", "Gates changed."))
    assert said == {"look_again": "Step 2 is out of date: Gates changed."}


def test_the_mark_goes_when_the_step_is_current_again():
    assert summaries.look_again(SUMMARY, _cells("done")) == {}


def test_a_summary_that_cites_nothing_is_left_alone():
    assert summaries.look_again({"id": "s", "text": "Hello."}, _cells("outdated")) == {}


def test_several_steps_are_named_once_each():
    both = {**SUMMARY, "cites": {"1": "c1", "2": "c2", "3": "c2"}}
    cells = [{"id": "c1", "state": "outdated"}, {"id": "c2", "state": "outdated"}]
    assert summaries.look_again(both, cells) == {"look_again": "Steps 1, 2 are out of date."}


def test_the_page_reads_the_mark_with_the_summary():
    document = {"cells": [{"id": "c1"}, {"id": "c2"}, {"id": "c3"}], summaries.KEY: [dict(SUMMARY)]}
    assert summaries.public(document, _cells("outdated"))[0]["look_again"].startswith("Step 2 is out of date")
    assert "look_again" not in summaries.public(document)[0]


# -- answers in the conversation, decisions and lessons: the same mark ------------------------------


def test_an_answer_citing_an_outdated_step_needs_another_look(monkeypatch):
    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(notebooks, "step_states", lambda _nb: [
        {"id": "c1", "state": "done", "cause": None}, {"id": "c2", "state": "outdated", "cause": "Gates changed."}])
    events = [{"event": "text", "text": "Closer."}, {"event": "cites", "steps": {"2": "c2"}}]
    out = summaries.answers_look_again("nb", events)
    assert out[0] == events[0]
    assert out[1]["look_again"] == "Step 2 is out of date: Gates changed."
    assert "look_again" not in events[1]    # what is stored is not rewritten


def test_the_answer_mark_goes_when_the_step_is_current_again(monkeypatch):
    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(notebooks, "step_states", lambda _nb: [{"id": "c2", "state": "done", "cause": None}])
    out = summaries.answers_look_again("nb", [{"event": "cites", "steps": {"2": "c2"}}])
    assert "look_again" not in out[0]


def test_steps_are_not_judged_when_no_answer_cites_one(monkeypatch):
    from plexora.plugins.scimap.server import notebooks

    def boom(_nb):
        raise AssertionError("judged for nothing")

    monkeypatch.setattr(notebooks, "step_states", boom)
    assert summaries.answers_look_again("nb", [{"event": "text", "text": "Hi"}]) == [{"event": "text", "text": "Hi"}]


def test_decisions_and_lessons_on_the_card_carry_the_mark(monkeypatch):
    from plexora.intelligence.record import lookagain
    from plexora.plugins.scimap.server import notes

    class Held:
        def node(self, nid):
            return {"id": nid}

    monkeypatch.setattr(lookagain, "of", lambda _r, node: {"look_again": "Out of date."} if node["id"] == "de_1" else {})
    said = notes._looked(Held(), {"decisions": [{"id": "de_1"}, {"id": "de_2"}], "lessons": [{"id": "le_1"}]})  # noqa: SLF001
    assert said["decisions"][0]["look_again"] == "Out of date."
    assert "look_again" not in said["decisions"][1] and "look_again" not in said["lessons"][0]
