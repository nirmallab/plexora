"""The guided workflow's state machine (server/workflow.py), on the imaging guide."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import workflow
from plexora.plugins.scimap.server.adapter import RunError

WORK = {"exists": True, "images": ["a"], "n_cells": 100, "markers": ["CD3", "CD8"], "columns": [],
        "data_mode": "imaging"}


def _cell(cid, tool, state="done", at=1):
    run = {"status": state} if state in ("done", "failed") else None
    return {"id": cid, "tool": tool, "params": {}, "run": run, "state": state, "created_at": at}


def _doc(cells=(), **wf):
    base = {"mode": "guided", "guide": "imaging-first-analysis", "status": "active", "choices": {},
            "skipped": [], "reached": 0, "started_at": 1}
    return {"id": "nb", "context": {"kind": "project", "id": "a", "name": "a", "projects": ["a"]},
            "working": {"path": "/tmp/x.h5ad"}, "cells": list(cells) or [_cell("p", "prepare")],
            "workflow": {**base, **wf}}


def _bits(doc, **availability):
    return {"availability": availability, "roles": {}, "data_type": {"mode": "imaging"}, "cells": doc["cells"]}


def _status(doc, bits=None):
    return {s["id"]: s["status"] for s in workflow.stages(doc, WORK, bits or _bits(doc))}


def test_a_notebook_from_before_is_custom_and_a_new_one_asks():
    assert workflow.stored({"cells": []})["mode"] == "custom"
    assert workflow.new_notebook()["mode"] is None


def test_prepared_data_opens_check_quality_and_keeps_later_steps_locked():
    doc = _doc()
    status = _status(doc)
    assert status["prepare"] == "done" and status["quality"] == "current"
    assert status["identity"] == "locked" and status["composition"] == "locked"
    ok, why, detail = workflow.may_add(doc, WORK, _bits(doc), "composition")
    assert not ok and why == "Opens at step 6: What the tissue is made of." and detail["index"] == 6
    assert workflow.may_add(doc, WORK, _bits(doc), "quality")[0]
    assert workflow.may_add(doc, WORK, _bits(doc), "subset")[0]  # a data helper: always open
    assert not workflow.may_add(doc, WORK, _bits(doc), "svg")[0]  # not in this guide


def test_nothing_prepared_holds_the_pointer_at_prepare():
    doc = _doc([_cell("p", "prepare", state="idle")])
    assert _status(doc)["prepare"] == "current"


def test_a_skip_moves_on_and_prepare_cannot_be_skipped():
    doc = _doc()
    workflow.apply(doc, {"op": "skip", "stage": "quality"})
    status = _status(doc)
    assert status["quality"] == "skipped" and status["identity"] == "current"
    with pytest.raises(RunError, match="cannot be skipped"):
        workflow.apply(doc, {"op": "skip", "stage": "prepare"})
    workflow.apply(doc, {"op": "unskip", "stage": "quality"})
    assert _status(doc)["quality"] == "current"


def test_a_failed_step_holds_its_stage_and_later_ones_stay_locked():
    doc = _doc([_cell("p", "prepare"), _cell("q", "quality", state="failed", at=2)])
    status = _status(doc)
    assert status["quality"] == "failed" and status["identity"] == "locked"


def test_a_stage_the_data_cannot_serve_is_blocked_with_its_reason():
    doc = _doc([_cell("p", "prepare")], skipped=["quality"], choices={"identity": "clustering"})
    bits = _bits(doc, cluster={"enabled": False, "reason": "Needs markers", "link": None})
    stage = next(s for s in workflow.stages(doc, WORK, bits) if s["id"] == "identity")
    assert stage["status"] == "blocked" and stage["reason"] == "Needs markers"


def test_reached_never_goes_back_so_a_deleted_step_reopens_without_relocking():
    doc = _doc(reached=5)
    status = _status(doc)
    assert status["quality"] == "current"
    assert status["identity"] == "available"  # index 2 <= reached
    assert workflow.may_add(doc, WORK, _bits(doc), "composition")[0]  # index 5 <= reached


def test_switching_to_custom_opens_everything_and_keeps_the_choices():
    doc = _doc(choices={"identity": "clustering"}, skipped=["quality"])
    workflow.apply(doc, {"op": "choose_mode", "mode": "custom"})
    assert doc["workflow"]["mode"] == "custom" and doc["workflow"]["status"] == "exited"
    assert doc["workflow"]["skipped"] == ["quality"] and doc["workflow"]["choices"] == {"identity": "clustering"}
    assert workflow.may_add(doc, WORK, _bits(doc), "composition")[0]
    workflow.apply(doc, {"op": "choose_mode", "mode": "guided"})
    assert doc["workflow"]["status"] == "active"


def test_choosing_guided_picks_the_guide_for_the_data():
    doc = _doc()
    doc["workflow"] = workflow.new_notebook()
    workflow.apply(doc, {"op": "choose_mode", "mode": "guided"}, WORK, _bits(doc))
    assert doc["workflow"]["guide"] == "imaging-first-analysis"
    assert doc["workflow"]["status"] == "active" and doc["workflow"]["started_at"]


def test_completion_is_explicit_and_sticky():
    doc = _doc()
    every = [s["id"] for s in workflow.stages(doc, WORK, _bits(doc)) if s["id"] != "prepare"]
    doc["workflow"]["skipped"] = every
    shown = workflow.view(doc, WORK, _bits(doc))
    assert shown["ready"] and not shown["complete"] and "final" not in shown
    change = workflow.sync(doc, WORK, _bits(doc)) or {}
    assert "status" not in change  # the last required step resolved completes nothing by itself
    doc["workflow"].update(change)
    workflow.apply(doc, {"op": "finish"})
    assert doc["workflow"]["status"] == "completed" and doc["workflow"]["completed_at"]
    doc["workflow"]["skipped"] = []  # later edits never lock again
    assert workflow.may_add(doc, WORK, _bits(doc), "composition")[0]
    assert workflow.sync(doc, WORK, _bits(doc)) is None
    assert workflow.view(doc, WORK, _bits(doc))["complete"]


def test_check_add_refuses_with_workflow_locked(monkeypatch):
    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: WORK)
    doc = _doc()
    with pytest.raises(RunError) as caught:
        workflow.check_add(doc, "composition")
    assert caught.value.code == "workflow_locked" and caught.value.detail["stage"] == "composition"
    workflow.check_add(doc, "quality")


def test_each_stage_carries_its_intro_in_the_data_words():
    doc = _doc()
    listed = workflow.stages(doc, WORK, _bits(doc))
    quality = next(s for s in listed if s["id"] == "quality")
    assert set(quality["intro"]) == {"what", "why", "how"}
    assert "{" not in quality["intro"]["what"] and "cells" in quality["intro"]["what"]
    identity = next(s for s in listed if s["id"] == "identity")
    assert all(o["intro"] and o["intro"]["how"] for o in identity["choose"]["options"])


def test_a_module_intro_must_say_what_why_and_how():
    from plexora.plugins.scimap.server import guide

    module = {"id": "m", "title": "M", "intro": {"what": "x", "why": "y"},
              "steps": [{"id": "a", "title": "A", "text": {"how": "z"}}]}
    assert any("intro" in e for e in guide._check_module(module, "m"))
    module["intro"]["how"] = "z"
    assert not guide._check_module(module, "m")


def test_a_stage_waiting_on_an_unfinished_step_is_locked_not_blocked():
    doc = _doc()
    off = {"enabled": False, "reason": "Requires cell labels", "link": "cluster"}
    bits = _bits(doc, expression=off, composition=off, distance=off)
    status = _status(doc, bits)
    assert status["expression"] != "blocked" and status["composition"] == "locked"
    assert workflow.view(doc, WORK, bits)["progress"]["done"] == 1
