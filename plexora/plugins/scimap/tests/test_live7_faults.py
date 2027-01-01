"""What the third live test through the browser found (2027-01-01): a setting of a comparison dropped without a word,
one column where a model holds several equal, refusals shown to the person as the model reads them, and small things
on the page."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import agentsteps, answercheck, notebooks, store, tools
from plexora.plugins.scimap.tests.test_answer_checks import steps  # noqa: F401
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: F401


def _years(hands):  # noqa: F811
    images = [r[0] for r in _done(hands("scimap_read_notebook", table="samples"))["table"]["rows"]]
    _done(hands("scimap_edit_data", samples=[{"column": "Years", "values": {i: 40 + 5 * (k % 4) for k, i in enumerate(images)}}]))


# -- a setting a call gives takes effect, or is refused by name -------------------------------------------------------


def test_a_setting_given_with_the_groups_of_a_test_is_not_dropped(hands):  # noqa: F811
    """`compare` with `between.settings.adjust` answered with the unadjusted step that was there."""
    if not tools.install_has("tl.compareGroups", "covariates"):
        pytest.skip("needs tl.compareGroups covariates")
    _years(hands)
    plain = _done(hands("scimap_analyze", tool="compare", between={"by": "arm"}))
    held = _done(hands("scimap_analyze", tool="compare", between={"by": "arm", "settings": {"adjust": ["Years"]}}))
    assert held["cell_id"] != plain["cell_id"] and not held.get("reused"), held
    cell = next(c for c in store.load(hands.world.id)["cells"] if c["id"] == held["cell_id"])
    assert cell["run"]["effective"]["kwargs"]["covariates"] == ["Years"]
    again = _done(hands("scimap_analyze", tool="compare", between={"by": "arm", "adjust": "Years"}))
    assert again["cell_id"] == held["cell_id"] and again["reused"], "the same call is the same step"


def test_a_setting_the_test_does_not_have_is_refused_by_name(hands):  # noqa: F811
    before = [c["id"] for c in store.load(hands.world.id)["cells"]]
    said = hands("scimap_analyze", tool="compare", between={"by": "arm", "settings": {"weights": "area"}})
    assert not said["ok"] and "compare has no setting 'weights'" in str(said), said
    twice = hands("scimap_analyze", tool="compare", params={"by": "arm", "reference": "a"}, between={"by": "arm", "reference": "b"})
    assert not twice["ok"] and "reference is given twice" in str(twice), twice
    other = hands("scimap_analyze", tool="compare", between={"by": "arm", "test": "survival"})
    assert not other["ok"] and "is the test itself" in str(other), other
    assert [c["id"] for c in store.load(hands.world.id)["cells"]] == before


def test_a_mixed_model_holds_several_columns_equal_in_one_step(monkeypatch):
    """"Holding center and plate equal" took two steps, one column each: SCIMAP Pro's `covariates` is a list."""
    from plexora.plugins.scimap.server import registry
    from plexora.plugins.scimap.tests import test_advanced_stats as stats

    rows = {i: {**r, "plate": f"p{k % 2}"} for k, (i, r) in enumerate(stats.ROWS.items())}
    work = stats._work(rows=rows)  # noqa: SLF001
    work["columns"].append({"name": "plate", "kind": "category", "n": 2, "categories": ["p0", "p1"]})
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {**stats.ROLES, "plate": "samples"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    field = next(f for f in tools.TOOLS["mixed_model"]["fields"] if f["name"] == "covariate")
    assert field["kind"] == "columns"
    given = registry.one_value("mixed_model", agentsteps._settings_named({"adjust": ["site", "plate"]}, ["by", "covariate"]))  # noqa: SLF001
    assert given == {"covariate": ["site", "plate"]} and registry.check("mixed_model", given) == []
    assert registry.one_value("mixed_model", {"covariate": "site"}) == {"covariate": ["site"]}
    eff = tools.effective("mixed_model", {"by": "condition", "source": "ct", "patient": "patient", **given}, work, {"cells": []}, "c1")
    assert eff["kwargs"]["covariates"] == ["site", "plate"]
    assert {"site", "plate"} <= set(eff["inputs"].values())
    assert "Adjusted for site, plate" in tools.chips("mixed_model", eff, work)
    with pytest.raises(ValueError, match="another column than the groups compared and the patient"):
        tools.effective("mixed_model", {"by": "condition", "source": "ct", "patient": "patient", "covariate": ["site", "patient"]}, work, {"cells": []}, "c1")


# -- a refused call is told to the person in one plain line; the reply stays the model's --------------------------------


def _events(hands, kind):  # noqa: F811
    return [e for e in hands.world.events(hands.conversation)["events"] if e["event"] == kind]


def test_a_refused_call_says_one_plain_line_to_the_person(hands):  # noqa: F811
    from plexora.plugins.scimap.server import assistant

    said = hands("scimap_analyze", tool="mixed_model", params={"by": "arm", "patient": ["imageid", "arm"], "formula": "x"})
    assert not said["ok"]
    message, detail = said["error"]["message"], said["error"].get("detail") or {}
    assert "patient takes one value (a column name), not a list of 2" in message and "it has what, by," in message, "the model's copy"
    assert "person" not in detail
    shown = _events(hands, "refused")[-1]
    assert shown["tool"] == "scimap_analyze" and shown["what"] == "Mixed model"
    assert shown["text"] == "Patient takes one value (a column name), not a list of 2. It has no setting called formula."
    twice = hands("scimap_analyze", tool="mixed_model", params={"by": "arm", "patient": ["imageid", "arm"], "formula": "x"})
    assert assistant.AGAIN in twice["error"]["message"] and "scimap_describe_tool" in twice["error"]["message"]
    assert _events(hands, "refused")[-1]["text"] == shown["text"], "what is said to the model alone never shows"


def test_only_sentences_a_person_can_read_are_shown():
    from plexora.plugins.scimap.server import assistant

    assert assistant.plainly("Each subject has one image: use Compare groups. A mixed model is for several images per subject. "
                             "Compare groups also holds age equal (`adjust`).") == \
        "Each subject has one image: use Compare groups. A mixed model is for several images per subject."
    assert assistant.plainly("A call needs `tool` (an id under ANALYSES) to add a step.") is None
    assert assistant.plainly("No gate is set for CD3. scimap_gate sets them.") == "No gate is set for CD3."
    assert assistant.plainly('Compare with {"by": "arm"}.') is None
    assert assistant.plainly("The data has no column antibody_lot.") == "The data has no column antibody_lot."


def test_the_page_shows_the_plain_line_and_never_the_calls_own_answer():
    from plexora.plugins.scimap.tests.test_talk_client import run

    lines = run("""
const E=[{event:"anchor",after:"a",turn:1},{event:"user_message",text:"q"},
 {event:"tool_call",tool:"scimap_analyze",tool_use_id:"x",arguments:{tool:"mixed_model"}},
 {event:"refused",tool:"scimap_analyze",what:"Mixed model",text:"Patient takes one value (a column name), not a list of 2."},
 {event:"tool_result",tool_use_id:"x",tool:"scimap_analyze",ok:false,summary:"invalid_input: patient takes one value (Refused 2 times in this turn"},
 {event:"tool_call",tool:"scimap_analyze",tool_use_id:"y",arguments:{}},
 {event:"refused",tool:"scimap_analyze",what:null,text:null},
 {event:"tool_result",tool_use_id:"y",tool:"scimap_analyze",ok:false,summary:"invalid_input: A call needs `tool`"},
 {event:"tool_call",tool:"scimap_read_notebook",tool_use_id:"z",arguments:{}},
 {event:"tool_result",tool_use_id:"z",tool:"scimap_read_notebook",ok:false,summary:"not_found: gone"},
 {event:"turn_finished"}].map((e,i)=>({seq:i+1,...e}));
const S=T.reduce(T.blank(),E);
say(S.turns[0].items.filter(i=>i.kind==="work").flatMap(i=>i.calls).map(T.callLine));
""")[0]
    assert lines == ["Mixed model: Patient takes one value (a column name), not a list of 2.", "An analysis did not run.",
                     "Read the notebook: it did not work."]


# -- the status line says a second reading is running ------------------------------------------------------------------


def test_the_page_knows_while_the_answer_is_being_checked():
    from plexora.plugins.scimap.tests.test_talk_client import run

    during, after, stopped = run("""
const E=[{event:"anchor",after:"a",turn:1},{event:"user_message",text:"q"},{event:"text",text:"Yes."},
 {event:"checking",on:true,turn:1}].map((e,i)=>({seq:i+1,...e}));
const S=T.reduce(T.blank(),E);
say(S.turns[0].reading);
say(T.reduce(S,[{seq:9,event:"checking",on:false,turn:1}]).turns[0].reading);
const R=T.reduce(T.blank(),E.concat([{seq:9,event:"stopped"}]));
say(R.turns[0].reading);
""")
    assert (during, after, stopped) == (True, False, False)
    js = (tools.Path(tools.__file__).parents[1] / "static" / "scimapAssistant.js").read_text(encoding="utf-8") if hasattr(tools, "Path") else None
    from pathlib import Path

    js = js or (Path(tools.__file__).parents[1] / "static" / "scimapAssistant.js").read_text(encoding="utf-8")
    assert 'if (turn && turn.reading) return "Checking the answer";' in js


# -- a number from the values a cited test was made from ---------------------------------------------------------------


def test_a_number_from_the_values_a_cited_test_was_made_from_is_found_there():
    """"Every image at 32% or higher" cited the comparison; the per-image shares are in the step it was computed from."""
    cells = {2: {"id": "a", "tool": "composition"}, 3: {"id": "b", "tool": "compare"}, 4: {"id": "c", "tool": "composition", "data_id": "sub"},
             5: {"id": "d", "tool": "expression"}, 6: {"id": "e", "tool": "cluster"}}
    ran = {2: {"inputs": {"source": "phenotype", "by": "response"}}, 3: {"inputs": {"source": "phenotype", "by": "response"}, "display": {"what": "composition"}},
           4: {"inputs": {"source": "phenotype"}}, 5: {"inputs": {"source": "phenotype"}}, 6: {"label": "leiden", "inputs": {}}}
    assert answercheck._made_from(cells, ran, 3) == [2], "the shares of the same labels on the same cells, and no other step"  # noqa: SLF001
    ran[3] = {"inputs": {"source": "leiden"}, "display": {"what": "composition"}}
    assert answercheck._made_from(cells, ran, 3) == [6], "the step that made the column the test reads"  # noqa: SLF001
    ran[3] = {"inputs": {"source": "phenotype", "result": "distance"}, "display": {"what": "result"}}
    assert answercheck._made_from(cells, ran, 3) == []  # noqa: SLF001


def test_a_share_of_one_image_cited_with_the_comparison_raises_no_doubt(steps, monkeypatch):  # noqa: F811
    check, at = steps
    world_id = store.list_all()[0]["id"]
    document = store.load(world_id)
    held = {name: answercheck._Step(world_id, n, document["cells"][n - 1]).numbers() for name, n in at.items() if name != "prepare"}  # noqa: SLF001
    value = next(v for v in held["composition"] if 1 < v < 99 and round(v, 1) != round(v) and not any(
        answercheck._near(round(v, 1) / scale, 1 + len(str(scale)) - 1, numbers, False)  # noqa: SLF001
        for name, numbers in held.items() if name != "composition" for scale in (1, 100)))
    text = f"One image holds {value:.1f}% macrophages [step {{shares}}]."
    assert [d for d in check(text)["doubts"] if d["rule"] == "number"] == [], "the test was made from the step that holds it"
    monkeypatch.setattr(answercheck, "_made_from", lambda *a: [])
    assert [d["why"] for d in check(text)["doubts"] if d["rule"] == "number"] == [f"{value:.1f}% is not in step {at['shares']}."]


# -- small wording ------------------------------------------------------------------------------------------------------


def test_a_measure_made_for_a_test_is_not_called_a_script():
    from plexora.plugins.scimap.server import narration

    cell = {"tool": "python", "params": {"title": "AT1 cell, % of all cells", "code": "x"}, "by": {"role": "check", "input": True, "measure": True}}
    assert narration._next(cell, first=True) == "First, I'll measure this in each sample: AT1 cell, % of all cells."  # noqa: SLF001
    cell["by"] = {}
    assert narration._next(cell, first=True) == "First, I'll run a script: AT1 cell, % of all cells."  # noqa: SLF001


def test_a_measure_step_is_marked_as_one(hands):  # noqa: F811
    said = hands("scimap_analyze", notebook_id=hands.world.id, tool="compare", params={"what": "measure", "measure": "share of T in all cells"},
                 between={"by": "arm", "replicate": "patient"})
    assert said["ok"], said
    made = [c for c in store.load(hands.world.id)["cells"] if c["tool"] == "python"]
    assert made and all((c.get("by") or {}).get("measure") for c in made), [c.get("by") for c in made]


def test_the_line_and_the_plot_say_one_p():
    """0.9451 read "0.95" on the step's line and "0.94" on its plot, which holds it at three digits; 0.0153 "0.02" and "0.015"."""
    from plexora.plugins.scimap.server import comparefigs, headlines

    for p in (0.9451, 0.0153, 0.0463, 0.651, 0.00352, 0.2449):
        on_the_plot = float(f"{p:.3g}")  # as SCIMAP Pro's plot holds it
        assert headlines.p_text(p) == comparefigs.p_said(on_the_plot) == headlines.p_text(on_the_plot), p
    assert [headlines.p_text(p) for p in (0.9451, 0.0153, 0.945, 0.015)] == ["0.95", "0.015", "0.95", "0.015"]


def test_a_removal_that_takes_the_results_too_says_so_on_its_card(monkeypatch):
    """"Remove 3 steps?" stood for a call that also took their columns from the data (live, 2027-01-01)."""
    from plexora.plugins.scimap.server import asking, store

    monkeypatch.setattr(store, "load", lambda nb: {"cells": [{"id": "a", "tool": "umap"}, {"id": "b", "tool": "cluster"}]})
    said = asking.words("nb", "scimap_change_step", {"action": "remove", "cell_ids": ["a", "b"], "drop_data": True})
    assert said["title"] == "Remove 2 steps and their results?" and said["done"] == "Removed 2 steps and their results."
    assert asking.words("nb", "scimap_change_step", {"action": "remove", "cell_ids": ["a", "b"]})["title"] == "Remove 2 steps?"
