"""Name the cell types stays open in the notebook (owner, 2026-12-22).

Once a route was chosen the stage left the page: its route cards were part of the Next block, the Next moved
on, and pressing the stage in the step list only toasted "Using the gates already set" and jumped to Cell types.
The person could not go back to gate again in the image or on the data, or mix the two. Now a chosen route
stage keeps a card at its place in the notebook with every route on it, and the step list scrolls to it.
"""

from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_a_chosen_route_stage_keeps_a_card_with_every_route():
    flow = _js("scimapWorkflow.js")
    assert "function lasting(ws, st)" in flow
    # Chosen, routes, not locked or blocked, and not while the viewer's gating has its own Next block.
    body = flow.split("function lasting(ws, st)", 1)[1].split("\n    }\n", 1)[0]
    assert "st.choose.chosen" in body and "o.route" in body and "!under" in body
    # ... but only while that gating is under way: outdated or failed (gating again in the viewer made the stage
    # outdated, and the card went exactly when re-gating was needed; the review of 2026-12-22), the card stays.
    assert 'gatingRoute(st) && !["outdated", "failed"].includes(st.status)' in body
    card = flow.split("function stageCard(ws, stageId)", 1)[1].split("\n    }\n", 1)[0]
    # Every route is a tile, the chosen one marked; none is hidden by the choice.
    assert 'st.choose.options.filter((o) => o.route)' in card
    assert '"In use"' in card
    assert "useRoute(ws, st, o, e.currentTarget)" in card
    assert "stageCards, stageCard };" in flow


def test_each_route_goes_where_it_gates():
    flow = _js("scimapWorkflow.js")
    use = flow.split("async function useRoute(ws, st, o, from)", 1)[1].split("\n    }\n", 1)[0]
    assert 'if (o.id === "viewer") { ws.pickTool("gating"); return; }' in use
    assert 'if (o.id === "gating") { ws.pickTool("gate"); return; }' in use
    # Another route becomes the chosen one first; the route's own step opens without landing on the card again.
    assert '{ op: "choose", stage: st.id, option: o.id }' in use
    assert "open(ws, st.id, { from, route: true })" in use


def test_the_step_list_opens_the_card_again():
    flow = _js("scimapWorkflow.js")
    once = flow.split("async function openOnce(ws, stageId, options)", 1)[1].split("\n    }\n", 1)[0]
    assert "if (!o.option && !o.route && lasting(ws, st) && focusCard(ws, st.id)) return;" in once
    # Before the stage's own steps (a Gate step belongs to it) and before the done-gating jump to Cell types.
    assert once.index("focusCard(ws, st.id)") < once.index("const existing =")
    assert once.index("focusCard(ws, st.id)") < once.index("gatedAlready(ws, st)")


def test_the_notebook_draws_the_card_at_its_place():
    ws = _js("scimapWorkspace.js")
    assert "Flow.stageCards(this)" in ws
    assert "cards.filter((c) => c.before === cell.id).forEach(placeCard);" in ws
    assert "cards.filter((c) => !c.before).forEach(placeCard);" in ws
    css = _js("scimap.css")
    assert ".sm-wf-stagecard {" in css and ".sm-wf-stagecard.is-flash" in css
