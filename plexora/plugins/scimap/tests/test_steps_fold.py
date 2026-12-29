"""ROIs and Subset fold to one line once they ran; a run that follows the viewer leaves them as they were."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import notebooks


@pytest.mark.parametrize("tool, status, auto, was, folded", [
    ("regions", "done", False, False, True), ("subset", "done", False, False, True),
    ("regions", "failed", False, False, False), ("composition", "done", False, False, False),
    ("regions", "done", True, False, False), ("regions", "done", True, True, True)])
def test_a_finished_step_folds(monkeypatch, tool, status, auto, was, folded):
    document = {"cells": [{"id": "c", "tool": tool, "collapsed": was, "params": {}}]}
    monkeypatch.setattr(notebooks.store, "load", lambda _id: document)
    monkeypatch.setattr(notebooks.store, "put_run", lambda *a: None)
    monkeypatch.setattr(notebooks.store, "mutate", lambda _id, change: change(document) or document)
    monkeypatch.setattr(notebooks, "record_names", lambda *a: None)
    monkeypatch.setattr(notebooks, "_register_subset", lambda *a: None)
    try:
        notebooks._finish("nb", "c", {"run_id": "r1", "status": status, "auto": auto, "params": {}, "effective": {}})  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- what follows the change (views, notices) is not under test
        pass
    assert document["cells"][0]["collapsed"] is folded
