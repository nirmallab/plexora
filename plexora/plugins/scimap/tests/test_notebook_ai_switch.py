"""Notebook AI is held back from licences until it is released (credits.ENTITLEMENT, a root in Plexora's manifest and
in SCIMAP Pro's): without it the page shows nothing of the assistant, its routes refuse every change, and no background
job runs. What it made stays readable."""

from __future__ import annotations

import types
from pathlib import Path

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.licensing import manifest  # noqa: E402
from plexora.plugins.scimap.server import credits, jobs, licence  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

STATIC = Path(__file__).resolve().parents[1] / "static"


@pytest.fixture
def real_check(monkeypatch):
    """The real `entitled`, over a Plexora licence and a SCIMAP Pro licence the test sets."""
    from plexora.licensing import guards

    monkeypatch.undo()  # conftest grants it to every other test
    has = {"plexora": set(), "scimappro": set()}
    monkeypatch.setattr(guards, "_guard", lambda: types.SimpleNamespace(allows=lambda name: name in has["plexora"]))
    monkeypatch.setattr(licence, "gate_open", lambda: True)
    monkeypatch.setattr(licence, "allows", lambda name: name in has["scimappro"])
    return has


def test_it_is_a_root_of_its_own_so_the_platform_can_hold_it_back():
    assert credits.ENTITLEMENT == "notebook_ai" and "notebook_ai" in manifest.ROOTS
    assert "notebook_ai" in manifest.pro_default()  # part of Pro once released
    assert manifest.product_manifest()["ai"]["modules"]["notebook_ai"] == ["chat"]


def test_either_licence_carries_it_and_the_one_that_has_it_pays(real_check):
    assert not credits.entitled() and credits.payer() is None
    real_check["plexora"].add("ai:chat")  # Plexora's AI chat alone is not the notebook's AI
    assert not credits.entitled() and credits.payer() is None
    real_check["scimappro"].add("notebook_ai")
    assert credits.entitled() and credits.payer() == "scimappro"
    real_check["plexora"].add("notebook_ai")
    assert credits.payer() == "plexora"


def test_without_it_nothing_is_shown_nothing_changes_and_no_job_runs(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(credits, "entitled", lambda: False)
    said = world.get("/assistant").json
    assert said["available"] is False and said["held"] is True
    for path, body in [("/assistant/messages", {"text": "Which cells sit next to each other?"}),
                       ("/assistant/run", {"do": "start", "objective": "o", "budget": 10}),
                       ("/tasks", {"task": "tk_x", "do": "later"}), ("/jobs", None), ("/here", {}),
                       ("/questions", {"kind": "question", "text": "Do B cells differ?"})]:
        sent = world.client.patch(world.base + path, json={"on": False}) if body is None else world.post(path, **body)
        assert sent.status_code == 403 and sent.json["error"] == "license_required", path
    assert world.get("/questions").status_code == 200  # what it made stays readable
    assert jobs.tick() == []
    # The page: the box is never drawn, and the notebook menu has no row for it.
    js = (STATIC / "scimapAssistant.js").read_text(encoding="utf-8")
    assert "this.held = Boolean(this.state.held);\n            if (this.held) return;" in js
    assert "this.assistant && !this.assistant.held" in (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
