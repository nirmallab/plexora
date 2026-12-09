"""Datasets made over the agent surface, and gating run over one.

A notebook in SCIMAP Pro holds a cohort as one table; Plexora holds it as one
project per image. `create_dataset` is how the cohort becomes one thing in
Plexora again -- the folder in the library, and the scope a dataset-wide
gating session runs over -- without anyone dragging thirteen projects into a
folder. The AI run then takes that dataset as its scope.
"""

import numpy as np
import pytest
import tifffile

import plexora
from plexora.agent import AgentSession, invoke
from plexora.ai.harness import capabilities as harness
from plexora.ai.harness.decision import GATING, GatingOptions


def _image(tmp_path, name):
    path = tmp_path / f"{name}.ome.tif"
    tifffile.imwrite(path, np.zeros((2, 256, 256), dtype=np.uint8))
    return path


@pytest.fixture
def projects(tmp_path):
    from plexora.agent import registry

    names = [plexora.create_project(_image(tmp_path, f"img{i}")) for i in range(3)]
    registry.discover([])
    return names


def test_a_dataset_is_made_from_projects_in_one_call(projects):
    session = AgentSession()

    made = invoke(session, "create_dataset", {"name": "cohort", "projects": projects[:2],
                                              "description": "two images"})

    assert made["ok"], made
    result = made["result"]
    assert result["created"] is True
    assert result["added"] == projects[:2]
    found = plexora.dataset("cohort")
    assert list(found.projects) == projects[:2]
    assert found.description == "two images"


def test_a_second_call_adds_to_the_dataset_and_reports_what_it_moved(projects):
    session = AgentSession()
    invoke(session, "create_dataset", {"name": "first", "projects": [projects[2]]})
    invoke(session, "create_dataset", {"name": "cohort", "projects": projects[:1]})

    again = invoke(session, "create_dataset", {"name": "cohort", "projects": projects})

    assert again["ok"], again
    assert again["result"]["created"] is False
    assert again["result"]["added"] == projects[1:]
    assert again["result"]["moved_from"] == {projects[2]: "first"}
    assert list(plexora.dataset("cohort").projects) == projects
    assert list(plexora.dataset("first").projects) == []


def test_an_unknown_project_is_refused_and_nothing_is_made(projects):
    session = AgentSession()

    refused = invoke(session, "create_dataset", {"name": "cohort",
                                                 "projects": [projects[0], "no_such_image"]})

    assert not refused["ok"]
    assert "no_such_image" in refused["error"]["message"]
    assert "cohort" not in [d.name for d in plexora.list_datasets()]


def test_the_undo_hint_puts_each_project_back(projects):
    session = AgentSession()
    invoke(session, "create_dataset", {"name": "first", "projects": [projects[0]]})
    made = invoke(session, "create_dataset", {"name": "cohort", "projects": projects[:2]})
    undo = made["result"]["receipt"]["undo_hint"]

    undone = invoke(session, undo["tool"], undo["arguments"])

    assert undone["ok"], undone
    assert list(plexora.dataset("first").projects) == [projects[0]]
    assert list(plexora.dataset("cohort").projects) == []


# -- gating over a dataset -------------------------------------------------------


def test_a_dataset_run_starts_a_dataset_session():
    options = GatingOptions(project="img0", dataset="cohort", markers=["CD3"])

    arguments = GATING.start_arguments(options)

    assert arguments["scope"] == "dataset"
    assert arguments["dataset"] == "cohort"
    assert "project" not in arguments
    assert arguments["markers"] == ["CD3"]


def test_a_project_run_is_unchanged():
    arguments = GATING.start_arguments(GatingOptions(project="img0"))

    assert arguments["scope"] == "project"
    assert arguments["project"] == "img0"
    assert "dataset" not in arguments


def test_a_dataset_session_declares_its_own_units():
    options = GatingOptions(project="img0", dataset="cohort")
    started = {"n_units": 26, "channels": {"unmatched": ["X"]}}

    assert GATING.units_started(started, options) == 26


def test_a_dataset_quote_adds_up_its_images(monkeypatch):
    seen = []

    def units(call, kind, project, picked):
        seen.append(project)
        return 16, None, {}

    monkeypatch.setattr(harness, "_units", units)

    assert harness._dataset_units(None, ["a", "b", "c"], None) == (48, None, {})
    assert seen == ["a", "b", "c"]


def test_one_image_that_cannot_be_gated_makes_the_dataset_unavailable(monkeypatch):
    answers = {"a": (16, None, {}), "b": (0, "this project has no cell table to gate", {})}
    monkeypatch.setattr(harness, "_units", lambda call, kind, project, picked: answers[project])

    units, why, _words = harness._dataset_units(None, ["a", "b"], None)

    assert units == 0
    assert why == "b: this project has no cell table to gate"


def test_a_dataset_run_is_gating_only():
    with pytest.raises(Exception, match="gating only"):
        harness.run_session(None, harness.RunInput(kind="qc", project="img0", dataset="cohort"))
