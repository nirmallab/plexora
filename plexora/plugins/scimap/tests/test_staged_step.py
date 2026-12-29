"""A tool picked on the page and never used is replaced by the next pick.

Only a page's tool pick is staged. It stops being replaceable once it runs,
once a setting is changed by the person (a form's own first save, `auto`,
does not count), or once it is moved. No SCIMAP Pro run here."""

from __future__ import annotations

import copy

import pytest

from plexora.plugins.scimap.server import notebooks, store


def document():
    return {"id": "nb_staged", "revision": 3, "working": {"path": "/tmp/work.h5ad", "file": "work.h5ad"},
            "cells": [{"id": "p", "tool": "prepare", "params": {}, "run": {"status": "done"}, "job_id": None}]}


@pytest.fixture()
def held(monkeypatch):
    """apply_ops on an in-memory notebook: the store's load/save are not touched."""
    box = {"doc": document()}

    def mutate(notebook_id, change, expected_revision=None):
        doc = copy.deepcopy(box["doc"])
        change(doc)
        doc["revision"] = int(doc.get("revision") or 0) + 1
        box["doc"] = doc
        return doc

    monkeypatch.setattr(store, "mutate", mutate)
    monkeypatch.setattr(notebooks, "view", lambda notebook_id, **k: box["doc"])
    return box


def ops(box, *given):
    given = [dict(op) for op in given]
    notebooks.apply_ops("nb_staged", given)
    return given


def tools_of(box):
    return [c["tool"] for c in box["doc"]["cells"]]


def test_an_unused_pick_is_replaced_in_its_own_place(held):
    first = ops(held, {"op": "add_cell", "tool": "cluster", "staged": True})[0]["_created"]
    ops(held, {"op": "add_cell", "tool": "umap", "staged": True})  # never names the first: both stay
    assert tools_of(held) == ["prepare", "cluster", "umap"]
    second = ops(held, {"op": "add_cell", "tool": "distance", "staged": True, "replace_staged": first})[0]
    assert second["_replaced"] == first
    assert tools_of(held) == ["prepare", "distance", "umap"]
    # Nothing to undo: the replaced step was never used.
    assert not held["doc"].get("deleted")


def test_a_pick_replacing_one_from_before_a_run_step_comes_after_it(held):
    """Cell types took an unused step's place above the Gate step it reads (2026-12-29)."""
    first = ops(held, {"op": "add_cell", "tool": "cluster", "staged": True})[0]["_created"]
    gate = ops(held, {"op": "add_cell", "tool": "gate"})[0]["_created"]
    next(c for c in held["doc"]["cells"] if c["id"] == gate)["run"] = {"status": "done"}
    ops(held, {"op": "add_cell", "tool": "umap", "staged": True, "replace_staged": first})
    assert tools_of(held) == ["prepare", "gate", "umap"]


def test_a_changed_setting_keeps_the_step(held):
    first = ops(held, {"op": "add_cell", "tool": "cluster", "staged": True})[0]["_created"]
    ops(held, {"op": "set_params", "id": first, "params": {"k": 5}})
    answer = ops(held, {"op": "add_cell", "tool": "umap", "staged": True, "replace_staged": first})[0]
    assert "_replaced" not in answer
    assert tools_of(held) == ["prepare", "cluster", "umap"]


def test_a_forms_own_first_save_does_not_count_as_use(held):
    first = ops(held, {"op": "add_cell", "tool": "cluster", "staged": True})[0]["_created"]
    ops(held, {"op": "set_params", "id": first, "params": {"k": 5}, "auto": True})
    answer = ops(held, {"op": "add_cell", "tool": "umap", "staged": True, "replace_staged": first})[0]
    assert answer["_replaced"] == first
    assert tools_of(held) == ["prepare", "umap"]


def test_a_moved_or_run_step_is_kept(held):
    moved = ops(held, {"op": "add_cell", "tool": "cluster", "staged": True})[0]["_created"]
    ops(held, {"op": "move_cell", "id": moved, "to": 0})
    ran = ops(held, {"op": "add_cell", "tool": "umap", "staged": True, "replace_staged": moved})[0]["_created"]
    assert tools_of(held) == ["cluster", "prepare", "umap"]
    next(c for c in held["doc"]["cells"] if c["id"] == ran)["run"] = {"status": "done"}
    answer = ops(held, {"op": "add_cell", "tool": "distance", "staged": True, "replace_staged": ran})[0]
    assert "_replaced" not in answer
    assert tools_of(held) == ["cluster", "prepare", "umap", "distance"]


def test_an_agents_or_follow_up_step_is_never_staged(held):
    added = ops(held, {"op": "add_cell", "tool": "cluster"})[0]["_created"]
    answer = ops(held, {"op": "add_cell", "tool": "umap", "staged": True, "replace_staged": added})[0]
    assert "_replaced" not in answer
    assert tools_of(held) == ["prepare", "cluster", "umap"]


def test_the_page_sees_which_step_is_unused(held):
    first = ops(held, {"op": "add_cell", "tool": "cluster", "staged": True})[0]["_created"]
    cell = next(c for c in held["doc"]["cells"] if c["id"] == first)
    assert cell["staged"] is True
    assert notebooks.is_unused(held["doc"], cell)


def test_a_shortcut_pick_opens_its_step_on_one_view_and_stays_replaceable(held):
    """Cell density: a Cell composition step that opens on Cells per mm²; an unknown view is dropped."""
    made = ops(held, {"op": "add_cell", "tool": "composition", "staged": True,
                      "views": [{"id": "density", "view": "density", "opts": {}}, {"id": "x", "view": "nope"}]})
    cell = next(c for c in held["doc"]["cells"] if c["id"] == made[0]["_created"])
    assert cell["views"] == [{"id": "density", "view": "density", "opts": {}}]
    answer = ops(held, {"op": "add_cell", "tool": "umap", "staged": True, "replace_staged": cell["id"]})[0]
    assert answer["_replaced"] == cell["id"]
