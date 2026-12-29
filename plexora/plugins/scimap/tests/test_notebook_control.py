"""The assistant works the whole notebook: it changes the step that is there, draws a plot with any argument it takes,
reads what a plot shows, brings the page to a step, recolors groups, and puts an earlier version back (owner,
2026-12-28: "make sure AI has full control")."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, autogates, figures, gates, gatestep, notebooks, palette, registry, store, tools  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_talk_client import run  # noqa: E402

BY = {"kind": "assistant"}


def cell_of(world, cell_id):
    return next(c for c in store.load(world.id)["cells"] if c["id"] == cell_id)


# -- plots ---------------------------------------------------------------------------------------


def test_a_plot_takes_arguments_the_page_has_no_control_for(world):
    made = agentsteps.analyze(world.id, "interaction", {}, views=["matrix"], confirm=True)
    cell_id = made["cell_id"]
    ran = cell_of(world, cell_id)["run"]["run_id"]
    out = agentsteps.change(world.id, cell_id, "views", views=[{"view": "matrix", "arguments": {"cmap": "PuOr"}}])
    assert out["shows"] == ["matrix"] and out["plot_numbers"]
    held = cell_of(world, cell_id)
    assert held["views"][0]["opts"]["extra"] == "cmap = 'PuOr'" and held["run"]["run_id"] == ran
    entry = notebooks.view_for(world.id, cell_id, "matrix", held["views"][0]["opts"])
    assert "cmap='PuOr'" in entry["call"], entry["call"]
    # The download is drawn the same.
    data, name = notebooks.figure_file(world.id, cell_id, "matrix", "svg", view="matrix", opts=held["views"][0]["opts"])
    assert data[:5] == b"<?xml" and name.endswith(".svg")


@pytest.mark.parametrize("arguments, why", [
    ({"noSuchThing": 1}, "noSuchThing"), ({"label": "other"}, "label"), ({"cmap": "no-such-map"}, "could not be drawn")])
def test_an_argument_that_cannot_be_drawn_changes_nothing(world, arguments, why):
    made = agentsteps.analyze(world.id, "interaction", {}, views=["matrix"], confirm=True)
    was = cell_of(world, made["cell_id"])["views"]
    with pytest.raises(Exception, match=why):
        agentsteps.change(world.id, made["cell_id"], "views", views=[{"view": "matrix", "arguments": arguments}])
    assert cell_of(world, made["cell_id"])["views"] == was


def test_what_a_plot_shows_can_be_read_as_numbers(world):
    made = agentsteps.analyze(world.id, "interaction", {}, views=["matrix"], confirm=True)
    said = made["plot_numbers"][0]
    assert said["view"] == "matrix" and said["table"]["columns"][2].startswith("log2 neighbors") and said["table"]["rows"]
    more = agentsteps.plot_numbers(world.id, made["cell_id"], "matrix", {}, offset=2, rows=3)["table"]
    assert more["rows"] == agentsteps.plot_numbers(world.id, made["cell_id"], "matrix", {})["table"]["rows"][2:5]


def test_a_umap_is_colored_as_asked_and_an_unknown_column_is_refused(world):
    column = next(c["name"] for c in notebooks.work_of(store.load(world.id))["columns"]
                  if "B cell" in (c.get("categories") or []))
    made = agentsteps.analyze(world.id, "umap", {}, views=[{"view": "embedding", "settings": {"color": column}}], confirm=True)
    assert cell_of(world, made["cell_id"])["params"]["color"] == column
    assert next(p for p in made["plots"] if p["view"] == "embedding")["colored_by"] == column
    marker = notebooks.work_of(store.load(world.id))["markers"][0]
    out = agentsteps.change(world.id, made["cell_id"], "views", views=[{"view": "embedding", "settings": {"color": marker}}])
    assert out["display"] == {"color": marker}
    assert agentsteps.settings_of(world.id, made["cell_id"], "embedding")["color"] == marker
    assert next(p for p in agentsteps.digest(world.id, made["cell_id"])["plots"] if p["view"] == "embedding")["colored_by"] == marker
    with pytest.raises(Exception, match="nothing_here"):
        agentsteps.change(world.id, made["cell_id"], "views", views=[{"view": "embedding", "settings": {"color": "nothing_here"}}])


# -- steps ----------------------------------------------------------------------------------------


def test_changed_settings_run_in_the_same_step_and_the_earlier_version_comes_back(world):
    first = agentsteps.analyze(world.id, "interaction", {"radius": 25}, confirm=True)
    again = agentsteps.analyze(world.id, None, {"radius": 40}, cell_id=first["cell_id"], confirm=True)
    assert again["cell_id"] == first["cell_id"]
    assert [c["tool"] for c in store.load(world.id)["cells"]] == ["prepare", "interaction"]
    listed = agentsteps.change(world.id, first["cell_id"], "version")["versions"]
    assert [v["version"] for v in listed if v.get("current")] == [max(v["version"] for v in listed)]
    agentsteps.change(world.id, first["cell_id"], "version", version=min(v["version"] for v in listed))
    assert cell_of(world, first["cell_id"])["params"]["radius"] == 25


def test_groups_are_recolored_everywhere(world):
    made = agentsteps.analyze(world.id, "composition", {}, confirm=True)
    out = agentsteps.change(world.id, made["cell_id"], "colors", colors={"b cell": "crimson"})
    assert out["colors"] == {"B cell": "#dc143c"}
    work = notebooks.work_of(store.load(world.id))
    assert notebooks._column_colors(work, out["column"])["B cell"] == "#dc143c"  # noqa: SLF001
    with pytest.raises(Exception, match="not a color"):
        agentsteps.change(world.id, made["cell_id"], "colors", colors={"B cell": "blurple"})
    palette.reset_color(world.id, out["column"], "B cell") if hasattr(palette, "reset_color") else None


def test_it_moves_folds_removes_and_restores_steps_and_names_the_notebook(world):
    one = agentsteps.analyze(world.id, "interaction", {}, confirm=True)["cell_id"]
    two = agentsteps.analyze(world.id, "composition", {}, confirm=True)["cell_id"]
    order = lambda: [c["id"] for c in store.load(world.id)["cells"][1:]]  # noqa: E731
    assert order() == [one, two]
    agentsteps.change(world.id, two, "move", position=2)
    assert order() == [two, one]
    agentsteps.change(world.id, one, "close")
    assert cell_of(world, one)["collapsed"]
    agentsteps.change(world.id, one, "remove")
    assert order() == [two]
    agentsteps.change(world.id, one, "restore")
    assert set(order()) == {one, two}
    title = store.load(world.id)["title"]
    assert agentsteps.change(world.id, None, "title", title="Neutrophils")["title"] == "Neutrophils"
    agentsteps.change(world.id, None, "title", title=title)


def test_a_step_refused_before_it_ran_is_not_left_behind(world):
    with pytest.raises(Exception):
        agentsteps.analyze(world.id, "interaction", {"source": "no_such_column"}, confirm=True, by=BY)
    assert [c["tool"] for c in store.load(world.id)["cells"]] == ["prepare"]


# -- cell type rules, however they are written -------------------------------------------------------


def test_cell_type_rules_are_read_in_any_plain_form():
    want = [{"name": "Neutrophils", "rule": "Ly6G+, CD11C-"}]
    for given in (want, {"Neutrophils": "Ly6G+, CD11C-"}, {"Neutrophils": {"Ly6G": "+", "CD11C": "-"}},
                  {"Neutrophils": {"Ly6G": "positive", "CD11C": False}}, [{"name": "Neutrophils", "rule": ["Ly6G+", "CD11C-"]}]):
        assert agentsteps._rules(given) == want, given  # noqa: SLF001
    for wrong in ("Neutrophils", [{"name": "Neutrophils"}], [{"rule": "Ly6G+"}], {"Neutrophils": {"Ly6G": "maybe"}}):
        with pytest.raises(Exception):
            agentsteps._rules(wrong)  # noqa: SLF001


def test_a_gate_the_ai_set_says_so():
    for how in ("ai_panel", "needs_review"):
        assert gatestep._SET_AS[how] == "ai" and "AI" in gates.SET_BY[how]  # noqa: SLF001
    assert autogates._to_review  # noqa: SLF001


def test_a_subset_made_after_a_correction_reads_it():
    batch = {"id": "b", "tool": "batch", "data_id": "main", "run": {"status": "done", "effective": {"display": {"rep": "h"}}}}
    document = {"cells": [batch], "data": [{"id": "d_q", "source": "main"}, {"id": "d_t", "source": "d_q"}]}
    for data_id in ("main", "d_q", "d_t"):
        assert tools.corrected_reps(document, {"data_id": data_id, "obsm": ["h"]}) == ["h"]
        assert tools.corrected_reps(document, {"data_id": data_id, "obsm": []}) == []


# -- the page goes along ----------------------------------------------------------------------------


def test_the_arguments_of_a_plot_can_be_looked_up():
    assert "pl.spatialCooccurrence" in {v.get("function") for v in registry.record("interaction")["views"]}
    named = {a["name"] for a in figures.arguments("pl.spatialCooccurrence")}
    assert {"cmap", "clusterRows"} <= named and not named & {"label", "outputDir", "data"}


def test_the_exchange_stands_beside_the_step_it_shows():
    said, = run("""
        const read = (events) => T.reduce(T.blank(), events.map((e, i) => ({ seq: i + 1, ...e })));
        const s = read([{ event: "anchor", after: "c3", turn: 1 }, { event: "user_message", text: "show the map" },
            { event: "show", cell_id: "c1", turn: 1, asked: true }, { event: "text", text: "Here. Look closer?", next: "Look closer" },
            { event: "turn_finished" }]);
        const waits = read([{ event: "anchor", after: "c3", turn: 1 }, { event: "user_message", text: "x" },
            { event: "text", text: "Which column?" }]);
        say({ at: T.placed(s, ["c1", "c2", "c3"]).map((p) => p.after), sent: s.turns[0].sent, asks: s.turns[0].asks,
            waits: waits.turns[0].asks });
    """)
    assert set(said["at"]) == {"c1"} and said["sent"] is True
    assert said["asks"] is False and said["waits"] is True  # an offer is no question it waits on


def test_gray_squares_are_a_mark_and_not_a_value():
    gray = {"type": "heatmap", "name": "p ≥ 0.05", "showscale": False, "x": ["A", "B"], "y": ["A"], "z": [[None, 1]]}
    ratio = {"type": "heatmap", "x": ["A", "B"], "y": ["A"], "z": [[0.8, None]], "colorbar": {"title": {"text": "log2"}}}
    held = agentsteps.drawn_table({"figure": {"data": [gray, ratio], "layout": {}}})
    assert held["columns"][2:] == ["log2", "marked"]
    assert held["rows"] == [["A", "A", 0.8, None], ["A", "B", None, "p ≥ 0.05"]]


def test_the_exchange_stands_before_the_words_that_lead_on():
    said, = run("""
        const s = T.reduce(T.blank(), [{ event: "anchor", after: null, turn: 1 }, { event: "user_message", text: "q" },
            { event: "step", cell_id: "c1", stage: "started" }, { event: "step", cell_id: "c1", stage: "finished" },
            { event: "note", text: "Next, I'll compare." },
            { event: "step", cell_id: "c2", stage: "started" }, { event: "step", cell_id: "c2", stage: "finished" },
            { event: "text", text: "All said." }, { event: "turn_finished" },
            { event: "anchor", after: "c2", turn: 2 }, { event: "user_message", text: "show it" },
            { event: "show", cell_id: "c1", asked: true }, { event: "text", text: "Here." }, { event: "turn_finished" }]
            .map((e, i) => ({ seq: i + 1, turn: i < 9 ? 1 : 2, ...e })));
        say(T.placed(s, ["c1", "c2"]).filter((p) => p.after === "c1").map((p) => p.turn.n + p.kind));
    """)
    assert said == ["2asked", "2text", "2end", "1say"]


def test_the_page_hears_that_a_step_is_shown():
    from plexora.plugins.scimap.server import assistant_routes

    assert "show" in assistant_routes.SHOWN


def test_showing_a_step_reaches_the_page(world):
    made = agentsteps.analyze(world.id, "interaction", {}, confirm=True)
    heard = []
    out = agentsteps.change(world.id, made["cell_id"], "show", on_show=lambda cell, asked: heard.append((cell, asked)))
    assert out["on_the_page"] and heard == [(made["cell_id"], True)]
