"""Two notebooks on one data: what one of them ran is taken over by the other's assistant, and only when it is the
same call on the same contents."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, elsewhere, lineage, narration, notebooks, runner, store  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402

pytestmark = pytest.mark.pro
BY = {"kind": "assistant"}


def _half(notebook):
    """The first six images in a file of their own, as each notebook makes it."""
    op = {"op": "add_cell", "tool": "subset", "params": {"name": "Half", "where": {
        "imageid": [f"demo image_{i:02d}" for i in range(1, 7)]}}}
    notebooks.apply_ops(notebook, [op])
    done = runner.wait(notebooks.run_cell(notebook, op["_created"])["job_id"], 60)
    assert done["status"] == "done", done.get("error")


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    import plexora

    root = tmp_path_factory.mktemp("elsewhere")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        patch.setenv("PLEXORA_TELEMETRY", "off")
        with plexora.app.app_context():
            made = demo_cohort.notebook(root, cells=200)
            agentsteps.analyze(made, "quality", {}, confirm=True, by=BY)
            agentsteps.analyze(made, "composition", {}, confirm=True, by=BY)
            _half(made)
            agentsteps.analyze(made, "interaction", {"radius": 30}, confirm=True, by=BY)
            yield made, root


@pytest.fixture
def first(shared, monkeypatch):
    made, root = shared
    use_data_root(monkeypatch, root)
    return made


@pytest.fixture
def second(first):
    context = store.load(first)["context"]
    made = notebooks.create(context["kind"], context["id"], workflow_mode="custom", data="same")["id"]
    yield made
    while runner.active():
        runner.wait(runner.active()[0]["id"], 60)
    store.delete(made)


def _cell(notebook, tool):
    return next(c for c in notebooks.view(notebook)["notebook"]["cells"] if c["tool"] == tool)


def _name(run):
    return run["effective"]["label"]


def test_quality_is_taken_over_with_the_same_cells_left_out(first, second):
    heard = []
    said = agentsteps.analyze(second, "quality", {}, confirm=True, by=BY, on_step=lambda c, s: heard.append(s))
    title = store.load(first)["title"]
    mine, theirs = _cell(second, "quality"), _cell(first, "quality")
    assert said["taken_over_from"] == title and heard[0] == "started"
    assert mine["state"] == "done" and theirs["state"] == "done" and _name(mine["run"]) == _name(theirs["run"])
    assert mine["run"]["adopted"]["notebook"] == title and mine["run"]["seconds"] < theirs["run"]["seconds"]
    assert narration.between(second, mine["id"]) == f"The quality check was already done in {title}, so I'll use that."


def test_a_step_on_part_of_the_cells_is_copied_across(first, second):
    _half(second)
    said = agentsteps.analyze(second, "interaction", {"radius": 30}, confirm=True, by=BY)
    mine, theirs = _cell(second, "interaction"), _cell(first, "interaction")
    assert said.get("taken_over_from"), said
    assert mine["state"] == "done" and said["table"] == agentsteps.digest(first, theirs["id"])["table"]
    a, b = (notebooks.data_list(store.load(n))[-1] for n in (first, second))
    assert a["n_cells"] == b["n_cells"] == 1200 and a["path"] != b["path"]
    assert mine["run"]["lineage"]["file"] != theirs["run"]["lineage"]["file"]
    # It is this notebook's: running it with another setting computes, and the other notebook's stays as it was.
    changed = agentsteps.analyze(second, cell_id=mine["id"], params={"radius": 55}, confirm=True, by=BY)
    assert changed["status"] == "done" and not (_cell(second, "interaction")["run"].get("adopted"))
    assert _cell(first, "interaction")["state"] == "done"


def test_other_settings_are_computed(first, second):
    # The same settings on other cells are another question.
    assert "taken_over_from" not in agentsteps.analyze(second, "interaction", {"radius": 30}, confirm=True, by=BY)
    said = agentsteps.analyze(second, "interaction", {"radius": 44}, confirm=True, by=BY)
    assert said["status"] == "done" and "taken_over_from" not in said
    strict = agentsteps.analyze(second, "quality", {"strict": "strict"}, confirm=True, by=BY, data_id="main")
    assert "taken_over_from" not in strict


def test_an_outdated_step_and_another_version_are_not_taken(first, second, monkeypatch):
    op = {"op": "add_cell", "tool": "quality", "params": {}, "any_settings": True}
    assert elsewhere.find(second, op)
    with monkeypatch.context() as patch:
        patch.setattr(notebooks, "software", lambda: {"scimappro": "0.0.1"})
        assert elsewhere.find(second, op) is None
    cell = _cell(first, "quality")["id"]
    store.mutate(first, lambda d: lineage.mark(notebooks._find(d, cell), "changed"))  # noqa: SLF001
    try:
        assert elsewhere.find(second, op) is None
    finally:
        store.mutate(first, lambda d: lineage.clear(notebooks._find(d, cell)))  # noqa: SLF001


def test_removing_the_taken_over_step_leaves_the_other_notebooks_result(first, second):
    agentsteps.analyze(second, "quality", {}, confirm=True, by=BY)
    notebooks.apply_ops(second, [{"op": "remove_cell", "id": _cell(second, "quality")["id"]}])
    while runner.active():
        runner.wait(runner.active()[0]["id"], 60)
    assert _cell(first, "quality")["state"] == "done"


def test_the_outline_lists_what_the_other_notebook_holds(first, second):
    told = agentsteps.outline(second)["other_notebooks"]
    assert told[0]["notebook"] == store.load(first)["title"]
    assert any(s.startswith("quality") for s in told[0]["steps"]) and any(s.startswith("interaction") for s in told[0]["steps"])


def test_a_persons_review_comes_with_the_check(first, second):
    """What a person decided about the flagged cells is settled: it is taken before a later check nobody reviewed."""
    cell = _cell(first, "quality")["id"]
    decided = {"images": {"choice": "exclude", "by": "you"}}
    store.mutate(first, lambda d: notebooks._find(d, cell).__setitem__(  # noqa: SLF001
        "review", {"applied": {"decisions": decided}}))
    try:
        found = elsewhere.find(second, {"op": "add_cell", "tool": "quality", "params": {}, "any_settings": True})
        assert found["review"] == decided and found["taken"]["cell_id"] == cell
    finally:
        store.mutate(first, lambda d: notebooks._find(d, cell).pop("review"))  # noqa: SLF001


def test_a_notebook_that_took_a_result_never_writes_over_the_others(first, second):
    agentsteps.analyze(second, "quality", {}, confirm=True, by=BY)
    mine = _cell(second, "quality")
    notebooks.apply_ops(second, [{"op": "set_params", "id": mine["id"], "params": {
        "strict": "strict", "label": _name(mine["run"])}}])
    with pytest.raises(Exception, match="already exists"):
        notebooks.run_cell(second, mine["id"])
