"""Summary cells (server/summaries.py): an answer that closes a stretch of work is a cell of the notebook."""

from __future__ import annotations

import json

import pytest

from plexora.plugins.scimap.server import export, notebooks, store, summaries
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: F401 -- fixtures
from plexora.plugins.scimap.tests.test_talk_client import run as node


def _turn(*events, end=True):
    rows = [{"event": "anchor", "turn": 1, "after": "c_0"}, *events]
    return summaries.read(rows + ([{"event": "turn_finished", "at": 9}] if end else []))


def _step(cell, stage="done"):
    return {"event": "step", "cell_id": cell, "stage": stage}


def _said(text, **more):
    return {"event": "text", "text": text, **more}


def test_only_the_words_that_close_work_are_a_summary():
    lead, close = _said("I'll look at the mix."), _said("B cells lead [step 2].")
    cites = {"event": "cites", "steps": {"2": "c_1"}}
    found, = _turn(lead, _step("c_1"), close, cites)
    assert found["text"] == "B cells lead [step 2]." and found["cites"] == {"2": "c_1"} and found["made"] == ["c_1"]
    assert _turn(_step("c_1", "reused"), _said("The same as before.")), "a step that was there is one it is about"
    assert _turn(close, cites), "an answer that cites a step without making one"
    for name, events in {"no steps at all": [_said("Your data has 12 images.")], "words, then a step": [lead, _step("c_1")],
                         "a question back": [_step("c_1"), _said("Which column holds the stage?")],
                         "stopped": [_step("c_1"), close, {"event": "stopped"}], "out of credits": [_step("c_1"), close, {"event": "paused"}],
                         "another agent's": [_step("c_1"), {**close, "agent": "a1"}],
                         "a plan": [cites, _said("1. Count [step 2]\n2. Compare"), cites]}.items():
        assert not _turn(*events), name


def test_each_finished_answer_leaves_one_and_the_ones_before_it_fold(world):  # noqa: F811
    def held():
        return store.load(world.id)[summaries.KEY]

    world.settled(world.ask("Which cells sit next to each other?"))
    first, = [s for s in held() if not s["collapsed"]]
    assert first["after"] == world.cells()[-1]["id"] and "[step" in first["text"]
    assert not any(c["tool"] == "summary" for c in world.cells()), "it takes no step's number"
    count = len(held())
    world.settled(world.ask("How many of each cell type are there?"))
    after = held()
    assert len(after) == count + 1 and [s["collapsed"] for s in after[-2:]] == [True, False]
    # A step the person adds moves on from it too, and one they open by hand stays open until then.
    notebooks.apply_ops(world.id, [{"op": "fold_summary", "id": after[-1]["id"], "collapsed": True}, {"op": "fold_summary", "id": first["id"], "collapsed": False}])
    assert [s["collapsed"] for s in held()[-2:]] == [False, True]
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "composition"}])
    assert all(s["collapsed"] for s in held())
    # A new conversation takes the messages off the page, not the summaries.
    world.post("/assistant/choose", conversation=None)
    shown = notebooks.view(world.id)["notebook"][summaries.KEY]
    assert {first["id"], after[-1]["id"]} <= {s["id"] for s in shown}


def test_it_is_deleted_and_undone_and_follows_its_step(world):  # noqa: F811
    world.settled(world.ask("Which cells sit next to each other?"))
    said = store.load(world.id)[summaries.KEY][-1]
    ids = [c["id"] for c in world.cells()]

    def now():
        return next(s for s in store.load(world.id)[summaries.KEY] if s["id"] == said["id"])

    view = notebooks.apply_ops(world.id, [{"op": "remove_summary", "id": said["id"]}])
    assert next(s for s in view["notebook"][summaries.KEY] if s["id"] == said["id"])["removed"]
    notebooks.apply_ops(world.id, [{"op": "restore_summary", "id": said["id"]}])
    assert "removed" not in now()
    notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": ids[-1]}])
    notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": ids[-2]}])
    assert now()["after"] == ids[-3]
    notebooks.apply_ops(world.id, [{"op": "restore_deleted", "id": ids[-2]}])
    assert now()["after"] == ids[-2]
    notebooks.apply_ops(world.id, [{"op": "restore_deleted", "id": ids[-1]}])
    assert now()["after"] == ids[-1]
    with pytest.raises(notebooks.RunError, match="no longer exists"):
        notebooks.apply_ops(world.id, [{"op": "fold_summary", "id": "s_none"}])


def test_answers_from_before_become_cells_once(world):  # noqa: F811
    world.settled(world.ask("Which cells sit next to each other?"))
    written = store.load(world.id)[summaries.KEY][-1]
    store.mutate(world.id, lambda d: d.pop(summaries.KEY))
    caught = world.client.get(world.base + "/assistant").get_json()["summaries"]
    assert caught[-1]["text"] == written["text"] and caught[-1]["id"] == written["id"] and not caught[-1]["collapsed"]
    assert world.client.get(world.base + "/assistant").get_json()["summaries"] is None


def test_it_goes_into_the_report_the_scripts_and_a_shared_notebook(world):  # noqa: F811
    world.settled(world.ask("Which cells sit next to each other?"))
    store.mutate(world.id, lambda d: d.update({summaries.KEY: d[summaries.KEY][-1:]}))    # the notebook is shared by these tests
    document = store.load(world.id)
    said, work = document[summaries.KEY][-1], notebooks.work_of(document)
    line = summaries.markdown(document, said).split("\n")[0]
    assert "## Summary" in export.script(document, work) and line in export.script(document, work)
    cells = json.loads(export.ipynb(document, work))["cells"]
    assert any(c["cell_type"] == "markdown" and "".join(c["source"]).startswith("## Summary") for c in cells)
    assert all("".join(c["source"]).strip() for c in cells)
    # The report gives a question's answer at its top: the same words are not said twice.
    assert export.report(document, work).count("It does not show that the cells signal") == 1
    raw = export.native(document, work, "workflow")
    made = export.import_native(raw if isinstance(raw, bytes) else raw.read())
    taken = store.load(made["id"])[summaries.KEY][-1]
    ids = [c["id"] for c in made["cells"]]
    assert taken["text"] == said["text"] and taken["after"] == ids[-1] and set(taken["cites"].values()) <= set(ids)
    assert "conversation" not in taken
    store.delete(made["id"])


def test_a_summary_in_an_opened_file_is_only_words_and_web_links():
    document = {"cells": [{"id": "c_1"}], "summaries": [
        {"text": "Yes [src_0a].", "after": "c_9", "cites": {"1": "c_1", "2": "c_9", "x": "c_1"}, "checks": "no",
         "sources": {"src_0a": {"label": "A", "url": "javascript:alert(1)"}, "src_0b": {"label": "B", "url": "https://b.org"}, "z": {}}},
        {"text": 5}, "no"]}
    summaries.taken_in(document)
    one, = document["summaries"]
    assert one["after"] is None and one["cites"] == {"1": "c_1"} and "checks" not in one
    assert one["sources"]["src_0a"]["url"] is None and one["sources"]["src_0b"]["url"] == "https://b.org" and "z" not in one["sources"]
    page = summaries.as_html({"cells": [{"id": "c_1"}]}, {"text": "**Yes** <b>x</b> [step 4]\n\n- a\n- b", "cites": {"4": "c_1"}})
    assert "<strong>Yes</strong> &lt;b&gt;x&lt;/b&gt; [step 1]" in page and "<li>a</li><li>b</li>" in page


def test_the_page_folds_it_to_its_first_sentence():
    leads, = node('say(["**B cells** lead at 5.2% [step 2]. More follows.","# Heading\\n\\nFirst [src_0a]. Second.","- one thing\\n- two","No end"].map(T.lead))')
    assert leads == ["B cells lead at 5.2%.", "First.", "one thing", "No end"]
