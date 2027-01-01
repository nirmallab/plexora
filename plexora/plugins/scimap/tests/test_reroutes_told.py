"""A call that ran as another analysis or another setting than it named says so in the reply's `read_as`: what was
asked, what ran. One test for each kind of re-route (agentsteps.rerouted)."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, notebooks, store  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_forgiving_calls import _HALVES, _by_script  # noqa: E402
from plexora.plugins.scimap.tests.test_handson import _composition, _done, hands  # noqa: E402,F401


def test_nothing_is_told_where_nothing_listens_and_an_inner_call_tells_the_outer():
    agentsteps._read_otherwise("a", "b")  # noqa: SLF001 -- no call is heard: nothing is kept
    with agentsteps.rerouted() as outer:
        with agentsteps.rerouted() as inner:
            agentsteps._read_otherwise("a", "b")  # noqa: SLF001
        assert inner is outer and outer == {"a": "b"}
    with agentsteps.rerouted() as fresh:
        assert fresh == {}


def test_a_setting_read_by_another_name_is_told():
    with agentsteps.rerouted() as told:
        assert agentsteps._said_otherwise("distance", {"radius": 50}) == {"reach": 50}  # noqa: SLF001
        assert agentsteps._said_otherwise("hotspots", {"fdr": 0.1}) == {"alpha": 0.1}  # noqa: SLF001
        assert agentsteps._said_otherwise("distance", {"reach": 50}) == {"reach": 50}  # noqa: SLF001
    assert told == {"radius": "setting reach", "fdr": "setting alpha"}


def test_a_choice_switched_on_for_a_setting_is_told():
    with agentsteps.rerouted() as told:
        assert agentsteps._switched_on("interaction", {"knn": 10})["graph"] == "knn"  # noqa: SLF001
        agentsteps._switched_on("interaction", {"knn": 10, "graph": "knn"})  # noqa: SLF001
    assert told == {"graph": "knn, not its default radius: knn is read only then"}


def test_a_test_asked_as_association_that_ran_as_compare_is_told():
    with agentsteps.rerouted() as told:
        assert agentsteps._test_of("composition", {"by": "arm", "test": "association"})[0] == "compare"  # noqa: SLF001
    assert list(told) == ["test association"] and told["test association"].startswith("compare: ")
    with agentsteps.rerouted() as told:
        agentsteps._test_of("composition", {"by": "arm"})  # noqa: SLF001
    assert not told


def test_a_comparison_by_a_number_that_ran_as_a_correlation_is_told(monkeypatch):
    from plexora.plugins.scimap.server import bynumber, functionstep

    monkeypatch.setattr(bynumber, "follows", lambda notebook_id, column: column == "age")
    monkeypatch.setattr(bynumber, "step", lambda *a: (functionstep.TOOL, {"function": bynumber.FUNCTION, "arguments": {"method": "spearman"}}))
    with agentsteps.rerouted() as told:
        assert agentsteps._by_number("n", "compare", {"what": "composition", "source": "phenotype"}, {"by": "age"})[0] == functionstep.TOOL  # noqa: SLF001
        agentsteps._by_number("n", "compare", {"what": "composition"}, {"by": "arm"})  # noqa: SLF001
    assert told == {"compare": "spearman correlation with age: a number of each sample, not groups"}


def test_expression_target_and_reference_on_a_sample_column_are_told_as_between(hands):  # noqa: F811
    with agentsteps.rerouted() as told:
        params, between = agentsteps._compares_samples(  # noqa: SLF001
            hands.world.id, "expression", {"source": "arm", "target": "A", "reference": "B"}, None)
    assert between["by"] == "arm" and params == {}
    assert told == {"target, reference": "between arm: a sample column, so groups of samples were compared"}


def test_one_group_drawn_inside_the_plot_is_told(hands):  # noqa: F811
    from plexora.plugins.scimap.server import views

    column = next(iter(agentsteps.labelled(hands.world.id)))
    kind = str(notebooks.summary(hands.world.id, _composition(hands))["categories"][0])
    view = next(v.id for v in views.CATALOGUE["expression"] if "within" in (v.controls or ()))
    with agentsteps.rerouted() as told:
        params, only, plots = agentsteps._within_plot(hands.world.id, "expression", {}, {column: [kind]}, [view], None)  # noqa: SLF001
    assert only is None and plots[0]["settings"]["within"] == kind
    assert told == {"only": f"plot setting within {kind}: the step ran on all cells, grouped by {column}"}


def test_a_number_of_each_sample_asked_of_another_tool_is_told_as_compare(hands):  # noqa: F811
    with agentsteps.rerouted() as told:
        said = agentsteps.inside_images(hands.world.id, {"tool": "composition", "params": {"measure": "ratio"}, "between": {"by": "arm"}})
    assert said["tool"] == "compare"
    assert told == {"composition": "compare: ratio is one number of each sample, compared between arm; no composition step was made"}


def test_two_kinds_of_cells_of_one_image_are_told_as_expression(hands):  # noqa: F811
    kinds = [str(k) for k in notebooks.summary(hands.world.id, _composition(hands))["categories"]]
    near = f"within 30 px of {kinds[1]}"
    with agentsteps.rerouted() as told:
        said = agentsteps.inside_images(hands.world.id, {"tool": "function", "params": {
            "function": "sc.differentialExpression", "arguments": {"groupBy": near, "target": "a", "reference": "b"}}})
    assert said["tool"] == "expression"
    assert list(told.values()) == [f"expression: {near} is inside every image, so its two values were compared inside each image"]


def test_parts_of_an_image_compared_inside_each_are_told_in_the_reply(hands):  # noqa: F811
    _by_script(hands, _HALVES)
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    said = _done(hands("scimap_analyze", tool="compare", params={"what": "expression", "markers": [marker]}, between={"by": "tissue_half"}))
    assert said["read_as"]["compare"] == "expression: tissue_half is part of every image, so its parts were compared inside each", said.get("read_as")
    # Asked of the tool that ran: the tool is the one named, and `between` is what was read otherwise.
    with agentsteps.rerouted() as told:
        agentsteps._parts_compared(hands.world.id, "expression", {"markers": [marker]}, {"by": "tissue_half"})  # noqa: SLF001
    assert told == {"between": "expression: tissue_half is part of every image, so its parts were compared inside each"}


def test_a_plain_call_carries_no_read_as(hands):  # noqa: F811
    said = _done(hands("scimap_analyze", tool="composition", params={}))
    assert "read_as" not in said, said.get("read_as")
