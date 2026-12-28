"""One registry for the notebook and the assistant: a tool registered once is on the page, runs, reads as a result
and is offered to the assistant, with nothing written for either. The function step is the first tool made that way;
it is how every other SCIMAP Pro function reaches the notebook."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import functionstep, graph, registry, tools, views  # noqa: E402

GUIDES = Path(__file__).resolve().parents[1] / "guides" / "modules"


def test_every_tool_is_registered_whole():
    assert registry.problems() == []


def test_a_record_says_everything_the_assistant_is_told_and_nothing_else_is_written_for_it():
    assert [r["tool"] for r in registry.capabilities_json()] == registry.offered()
    for tool_id in registry.offered():
        said = registry.record(tool_id)
        assert said["name"] and said["purpose"] and said["limits"], tool_id
        assert bool(said.get("parameters")) == bool([f for f in tools.TOOLS[tool_id]["fields"]
                                                     if tool_id != "function"]) or tool_id == "function", tool_id
        json.dumps(said)
        assert f"\n{tool_id}: " in registry.index(), tool_id


@pytest.fixture
def extra():
    entry = registry.Registration(
        id="zz_probe", category="spatial",
        form={"name": "Probe distances", "icon": "code", "summary": "Counts zebras near rivers.",
              "fields": [{"name": "radius", "label": "Radius", "kind": "number", "default": 30}]},
        graph={"calls": [], "gives": [{"slot": "uns:{label}", "role": "table"}], "next": [], "not_for": []},
        views=(views.TABLE,), opens=("table",), plan=lambda *a: {}, summarize=lambda *a: {})
    before = (tools.CATEGORIES, dict(tools.TOOLS), dict(views.CATALOGUE), dict(views.FAMILY), dict(views.DEFAULTS))
    registry.register(entry)
    yield entry
    tools.CATEGORIES = before[0]
    for held, was in ((tools.TOOLS, before[1]), (views.CATALOGUE, before[2]), (views.FAMILY, before[3]),
                      (views.DEFAULTS, before[4])):
        held.clear()
        held.update(was)
    registry._ADDED.pop("zz_probe")
    graph.ADDED.pop("zz_probe")
    graph.load.cache_clear()
    registry.record.cache_clear()


def test_a_new_tool_reaches_the_page_and_the_assistant_by_registering(extra):
    assert "zz_probe" in [t["id"] for c in tools.describe() for t in c["tools"]]
    assert "zz_probe" in registry.offered() and "zz_probe: Counts zebras" in registry.index()
    said = registry.record("zz_probe")
    assert [p["name"] for p in said["parameters"]] == ["radius"]
    assert registry.search("zebras near rivers")[0]["tool"] == "zz_probe"
    assert registry.check("zz_probe", {"radius": 12}) == []
    assert registry.check("zz_probe", {"raduis": 12})


def test_a_library_tool_without_a_card_is_refused():
    with pytest.raises(ValueError, match="card"):
        registry.register(registry.Registration(
            id="zz_bare", category="advanced", graph={},
            form={"name": "Bare", "icon": "code", "summary": "x", "fields": []}))
    assert "zz_bare" not in tools.TOOLS


@pytest.mark.parametrize("asked, tool", [
    ("which cells sit next to each other", "interaction"),
    ("compare cell type composition between arms", "composition"),
    ("how far are T cells from tumor", "distance"),
    ("find tumor nests", "aggregates"),
    ("is macrophage abundance linked to survival", "survival"),
    ("batch effects", "batch"),
    ("name my clusters", "name_groups"),
    ("pseudotime", "sc.pseudotime"),
    ("differential expression between clusters", "sc.differentialExpression"),
])
def test_an_analysis_is_found_in_the_persons_own_words(asked, tool):
    found = registry.search(asked)
    assert (found[0].get("function") or found[0]["tool"]) == tool, found


def test_words_that_name_no_analysis_find_none():
    assert registry.search("hello") == [] and registry.search("") == []


def test_a_function_that_has_a_step_is_sent_to_it():
    assert functionstep.refusal("tl.compareGroups")
    assert "tl.compareGroups" not in functionstep.offered()
    assert functionstep.refusal("tl.cellDensity") is None
    assert functionstep.refusal("tl.noSuchThing")


def test_every_function_offered_describes_itself():
    for key in functionstep.offered():
        said = functionstep.describe(key)
        assert said["name"] and said["summary"], key
        for setting in said["settings"]:
            assert setting["label"] and setting["kind"], (key, setting)
        json.dumps(said)


def test_the_pixel_size_is_the_notebooks_when_it_has_one():
    names = [f["name"] for f in functionstep.fields("tl.cellDensity")]
    assert functionstep.MICRONS in names
    asked = next(s for s in functionstep.describe("tl.cellDensity")["settings"] if s["name"] == functionstep.MICRONS)
    assert not asked["required"]
    assert functionstep._microns(None, {"coordinate_unit": "um"}) == 1.0
    assert functionstep._microns(None, {"microns_per_unit": 0.65}) == 0.65


def test_the_function_step_has_a_guide_like_any_library_tool():
    assert (GUIDES / "function.yaml").exists()


def test_cell_types_alone_finds_the_steps_that_name_them():
    """Each word of it is in most analyses, so none counts by itself."""
    found = [f["tool"] for f in registry.search("cell types", 4)]
    assert found[0] == "celltypes" and {"cluster", "name_groups"} <= set(found)
    assert registry.search("how many of each cell type", 1)[0]["tool"] == "composition"
