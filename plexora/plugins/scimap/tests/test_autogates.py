"""Naming cells on a stained panel without a person at the gates (2026-12-26): what the panel can name, the way gates
are set and what the person is asked first, quality that leaves out little, few samples read as a trend, and images
that keep their projects when their table came with a `parent_image`."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import (  # noqa: E402
    agentsteps, assistant, autogates, gatestep, images, notebooks, panelcheck, registry, runner, store)
from plexora.plugins.scimap.tests import demo_assistant, demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import World, kinds, made, world  # noqa: E402,F401

BY = {"kind": "assistant"}


@pytest.fixture(autouse=True)
def fresh():
    autogates._ROUTES.clear()  # noqa: SLF001


def _paid(monkeypatch, credits=12, by_value=()):
    """Gating on the images possible, at a price, without images: what would run is recorded."""
    runs = []
    monkeypatch.setattr(autogates, "_on_images", lambda session, per, names=None: {
        "credits": credits, "by_value": list(by_value), "runs": [{"project": p, "markers": m} for p, m in per.items()]})
    monkeypatch.setattr(autogates, "_look", lambda call, session, way, on_look=None: runs.append(way) or {"credits": 7.0, "why": None})
    return runs


# -- the panel --------------------------------------------------------------------------------


def test_a_small_mouse_panel_is_gated_and_says_what_is_missing():
    said = panelcheck.check(["MHCII", "GL7", "CD11C", "Ly6G"], ["neutrophils", "dendritic cells"])
    neutrophil, dendritic = said["cell_types"]
    assert said["name_by"] == "gating" and "too few" in said["why"]
    assert neutrophil["known_by"] == ["Ly6G"] and dendritic["known_by"] == ["CD11C"]
    assert "Macrophage" in dendritic["also_on"] and dendritic["would_help"] and not dendritic["sure"]
    assert said["rules"] == [{"name": "neutrophils", "rule": "Ly6G+"}, {"name": "dendritic cells", "rule": "CD11C+"}]


def test_a_kind_of_a_type_sits_inside_it():
    said = panelcheck.check(["CD3", "CD8", "CD20", "CD68"], ["T cells", "CD8 T cells"])
    assert said["rules"][1]["parent"] == "T cells" and "CD8+" in said["rules"][1]["rule"]


def test_a_type_the_panel_cannot_name_gets_no_rule():
    said = panelcheck.check(["CD3", "CD20"], ["neutrophils"])
    assert said["rules"] == [] and "No marker" in said["cell_types"][0]["note"]


# -- the gates --------------------------------------------------------------------------------


def test_gates_are_fitted_where_there_is_no_image_and_used_again(world):  # noqa: F811
    heard = []
    first = autogates.gate(world.id, ["cd3", "CD20"], by=BY, on_step=lambda c, s: heard.append(s))
    assert first["status"] == "done" and first["set_on"] in ("the values", "already set")
    assert [g["marker"] for g in first["gates"]] == ["CD3", "CD20"] and "above both gates" in first["both"]
    again = autogates.gate(world.id, ["CD3", "CD20"], by=BY)
    assert again["reused"] and again["cell_id"] == first["cell_id"] and heard[0] == "started"
    assert [c["tool"] for c in world.cells()].count("gate") == 1


def test_a_gate_a_person_set_is_never_replaced(world):  # noqa: F811
    autogates.gate(world.id, ["CD4"], by=BY)
    cell = next(c for c in world.cells() if c["tool"] == "gate")
    held = gatestep.setup(world.id, cell_id=cell["id"])
    image = held["images"][0]["name"]
    notebooks.apply_ops(world.id, [{"op": "set_params", "id": cell["id"], "params": {
        "marker": "CD4", "drafts": {"CD4": {image: {"value": held["stored"]["CD4"][image] + 0.5}}}}}])
    assert runner.wait(notebooks.run_cell(world.id, cell["id"])["job_id"], 120)["status"] == "done"
    by_hand = gatestep.setup(world.id, cell_id=cell["id"])["stored"]["CD4"][image]
    said = autogates.gate(world.id, ["CD4"], by=BY, again=True)
    after = gatestep.setup(world.id, cell_id=said["cell_id"])
    assert after["stored"]["CD4"][image] == pytest.approx(by_hand) and image not in after["by"]["CD4"]
    assert "set by the person" in said["gates"][0]["gate"]


def test_an_unknown_marker_is_refused_with_the_panel(world):  # noqa: F811
    with pytest.raises(Exception, match="Ly6G is not a marker.*CD20"):
        autogates.gate(world.id, ["Ly6G"], by=BY)


def test_what_the_images_left_open_is_fitted(world, monkeypatch):  # noqa: F811
    runs = _paid(monkeypatch)
    said = autogates.gate(world.id, ["CD68"], by=BY)
    assert len(runs) == 1 and said["status"] == "done" and said["credits"] == 7.0
    assert said["gates"][0]["positive"]


def test_a_price_above_what_the_message_may_spend_goes_to_the_values(world, monkeypatch):  # noqa: F811
    _paid(monkeypatch, credits=50)
    way = autogates.route(world.id, ["SMA"], credits_left=10)
    assert way["method"] == "values" and "50 credits" in way["why"]
    assert autogates.route(world.id, ["SMA"], credits_left=None)["method"] == "images"


def test_gates_that_are_there_are_used_however_they_were_set(world, monkeypatch):  # noqa: F811
    """Fitted by another step or notebook: used as they are, and said to be fitted, with what checking them on the
    images would cost. Only the person's word sets them again, and that is asked about in every mode (owner,
    2026-12-28: the AI had replaced gates the person had already built cell types on, unasked)."""
    autogates.gate(world.id, ["CD8"], by=BY)
    assert autogates.route(world.id, ["CD8"])["method"] is None    # this notebook's own Gate step settled it
    world.clear()
    monkeypatch.setattr(autogates, "_on_images", lambda session, per, names=None: {"why": autogates.NOT_HERE})
    said = autogates.gate(world.id, ["CD8"], by=BY)
    assert (said["set_on"], said["why_not_images"]) in (("already set", autogates.NOT_HERE), ("the values", autogates.NOT_HERE))
    cell = next(c for c in world.cells() if c["id"] == said["cell_id"])
    assert cell["not_on_images"] == {"why": autogates.NOT_HERE, "add": True}
    world.clear()
    autogates._ROUTES.clear()  # noqa: SLF001
    runs = _paid(monkeypatch)
    assert autogates.request(world.id, {"markers": ["CD8"]}) is None
    held = _stored(world, "CD8")
    said = autogates.gate(world.id, ["CD8"], by=BY)
    assert not runs and said["set_on"] == "already set" and _stored(world, "CD8") == held
    assert said["check_on_images"] == {"markers": ["CD8"], "credits": 12} and "why_not_images" not in said
    assert "check_on_images" not in autogates.gate(world.id, ["CD8"], by=BY)    # said once
    asked = {"markers": ["CD8"], "again": True}
    assert autogates.request(world.id, asked) == {"markers": ["CD8"], "credits": 12, "replaces": ["CD8"]}
    said = autogates.gate(world.id, ["CD8"], by=BY, again=True)
    assert len(runs) == 1 and said["status"] == "done" and "check_on_images" not in said


def _stored(world, marker):  # noqa: F811
    from plexora.plugins.scimap.server import gates

    document, work = autogates._data(world.id)  # noqa: SLF001
    return {p: float(gates._gates_of(p)["active"][marker][0])  # noqa: SLF001
            for p in gates.sources(document, work)["projects"].values()}


def test_replacing_gates_is_asked_about_in_every_mode(world, monkeypatch):  # noqa: F811
    autogates.gate(world.id, ["CD8"], by=BY)
    autogates._ROUTES.clear()  # noqa: SLF001
    _paid(monkeypatch)
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    backend = assistant.service(world.id)._backend_of(conversation)
    asked = {"markers": ["CD8"], "again": True}
    from spatialagents.policy import ASKS

    assert backend.permission("scimap_gate", asked) in ASKS["auto"]
    said = backend.asking("scimap_gate", asked)
    assert "up to 12 credits" in said and "Replaces the automatic gates of CD8" in said and "keep them" in said
    assert backend.declined("scimap_gate", asked) == {"markers": ["CD8"], "method": "values"}    # nothing is fitted again
    assert backend.permission("scimap_gate", {"markers": ["CD8"]}) == "reversible_write"


# -- what the person is asked ----------------------------------------------------------------


def _gate(marker):
    return [(r"gate", lambda body, state: demo_assistant.call("", ("scimap_gate", {"markers": [marker]}))
             if state == 0 else "Gated.")]


def _finish(world, cid):  # noqa: F811
    import time

    end = time.monotonic() + 90
    while "turn_finished" not in kinds(world.events(cid)) and time.monotonic() < end:
        time.sleep(0.05)
    return world.events(cid)


@pytest.fixture
def scripts(monkeypatch):
    def use(given):
        monkeypatch.setattr(demo_assistant.Brain, "__call__", _scripted(given), raising=True)
    return use


def _scripted(given):
    original = demo_assistant.Brain.__call__

    def answer(self, packet, body):
        held, self.scripts = self.scripts, given
        try:
            return original(self, packet, body)
        finally:
            self.scripts = held
    return answer


@pytest.mark.parametrize("agrees", [True, False])
def test_credits_are_asked_about_and_a_no_fits_the_gates(world, monkeypatch, scripts, agrees):  # noqa: F811
    marker = "PanCK" if agrees else "FOXP3"
    runs = _paid(monkeypatch)
    scripts(_gate(marker))
    cid = world.ask("gate it", )
    said = world.settled(cid)
    asked = next(e for e in said["events"] if e["event"] == "approval_requested")
    # Both ways are named: the page's two buttons are read off these words (scimapAssistant.js, `approval`).
    assert "up to 12 credits" in asked["purpose"] and "Fitted to the data" in asked["purpose"] and marker in asked["purpose"]
    assert not runs and "gate" not in [c["tool"] for c in world.cells()]
    world.post("/assistant/approve", conversation=cid, approval=asked["approval_id"],
               decision="approve" if agrees else "deny")
    said = _finish(world, cid)
    assert len(runs) == (1 if agrees else 0)
    assert [c["state"] for c in world.cells() if c["tool"] == "gate"] == ["done"]
    assert next(e for e in said["events"] if e["event"] == "tool_result" and e["tool"] == "scimap_gate")["ok"]


def test_automatic_mode_asks_which_way_too(world, monkeypatch, scripts):  # noqa: F811
    """Credits or the free fit is the person's choice in every mode (owner, 2026-12-29)."""
    runs = _paid(monkeypatch)
    world.client.patch(world.base + "/assistant", json={"mode": "auto"})
    autogates.gate(world.id, ["CD8"], "values", by=BY)
    scripts(_gate("PanCK"))
    monkeypatch.setattr(autogates, "_open", lambda document, work, markers, again, _was=autogates._open: (  # noqa: SLF001
        {m: list(work["images"]) for m in markers} if not runs else _was(document, work, markers, again)))
    cid = world.ask("gate it")
    said = world.settled(cid)
    asked = next(e for e in said["events"] if e["event"] == "approval_requested")
    assert not runs and "Fitted to the data" in asked["purpose"]
    world.post("/assistant/approve", conversation=cid, approval=asked["approval_id"], decision="approve")
    assert "approval_requested" in kinds(_finish(world, cid)) and len(runs) == 1


def test_automatic_mode_asks_nothing_where_there_is_nothing_to_pay(world, scripts):  # noqa: F811
    world.client.patch(world.base + "/assistant", json={"mode": "auto"})
    scripts(_gate("PanCK"))
    assert "approval_requested" not in kinds(_finish(world, world.ask("gate it")))


# -- the whole of it ---------------------------------------------------------------------------


def test_quality_gates_types_and_a_trend(world):  # noqa: F811
    checked = agentsteps.analyze(world.id, "quality", {}, confirm=True, by=BY)
    passed = checked["passed_quality"]
    step = next(c for c in world.cells() if c["tool"] == "quality")
    assert step["params"]["strict"] == "lenient" and step["params"]["edge"] is False
    assert 0 <= passed["left_out"] < 0.05 * passed["of"] and bool(passed["left_out"]) == ("go_on" in passed)
    gated = autogates.gate(world.id, ["CD3", "CD20"], by=BY)
    typed = agentsteps.analyze(world.id, "celltypes", {"rules": [{"name": "T cells", "rule": "CD3+, CD20-"},
                                                                {"name": "B cells", "rule": "CD20+, CD3-"}]},
                               confirm=True, by=BY)
    assert typed["status"] == "done" and {"T cells", "B cells"} <= {r[0] for r in typed["table"]["rows"]}
    states = {c["id"]: c["state"] for c in world.cells()}
    # Cell types reads the gates back from the viewer: the Gate step it read them from stays done.
    assert states[gated["cell_id"]] == "done"
    # Every step after quality reads the cells that passed, when some were left out.
    document = store.load(world.id)
    if passed["left_out"]:
        assert notebooks.data_id_of(document, typed["cell_id"]) == notebooks.data_id_of(document, gated["cell_id"]) \
            != notebooks.MAIN


def test_few_images_are_told_with_what_they_show():
    pairs = [{"from": "a", "to": "b", "log_ratio": -1.5, "above": 0, "n_images": 4, "p_adjusted": 0.125}]
    few = {"unit": {"unit": "image", "n": 4}, "pairs": pairs}
    # The count, and no word on what a test over them can show: a paired design or a large effect can show a lot.
    assert agentsteps._few(few) == "4 images behind this."  # noqa: SLF001
    assert agentsteps._pair_rows(few)["rows"][0][-1] == 0.125, "nothing is kept from whoever weighs it"  # noqa: SLF001
    many = {"unit": {"unit": "image", "n": 12}, "pairs": pairs}
    assert agentsteps._few(many) is None and agentsteps.PAIR_P in agentsteps._pair_rows(many)["columns"]  # noqa: SLF001


def test_the_gate_tool_is_offered_and_its_form_is_not_filled(world):  # noqa: F811
    assert "scimap.gate" in assistant.OWN and "gate" not in registry.BY_HAND
    assert "Run it with scimap_gate." in registry.index()
    with pytest.raises(Exception, match="scimap_gate"):
        agentsteps.analyze(world.id, "gate", {}, confirm=True, by=BY)


# -- the images keep their projects ----------------------------------------------------------


def _images(monkeypatch, tables, **work):
    from plexora.plugins.scimap.server import context

    monkeypatch.setattr(context, "_info", lambda name: {"subset": {"column": "imageid", "value": tables[name]}})
    return images.build({"context": {"projects": list(tables)}}, {"image_column": "imageid", **work})


def test_an_image_named_as_its_projects_table_names_it_is_that_project(monkeypatch):
    found = _images(monkeypatch, {"set A_s1": "A_s1", "set A_s2": "A_s2"}, images=["A_s1", "A_s2"],
                    image_pieces={"A_s1": "A", "A_s2": "A"})
    assert [(e["value"], e["project"], e["status"]) for e in found["entries"]] == [
        ("A_s1", "set A_s1", "matched"), ("A_s2", "set A_s2", "matched")]
    assert not found["unresolved"] and {p["status"] for p in found["projects"].values()} == {"one"}


def test_a_value_two_projects_take_is_neithers(monkeypatch):
    found = _images(monkeypatch, {"one": "A", "two": "A"}, images=["A"])
    assert found["entries"][0]["project"] is None


def test_images_keep_their_names_when_their_table_came_with_a_parent_image(tmp_path):
    """Four images cut from two slides, each a project: the pieces are looked for in each image, not in the slide."""
    import anndata

    from plexora.plugins.scimap.server import pieces

    path = demo_cohort.write(tmp_path / "cut.h5ad", patients=4, cells=200)
    table = anndata.read_h5ad(path)
    table.obs["parent_image"] = table.obs["imageid"].astype(str).str.slice(0, -1)
    table.write_h5ad(path)
    for joined, source in ((True, "imageid"), (False, "parent_image")):
        found = pieces.detect(path, "imageid", "X_centroid", "Y_centroid", joined=joined)["pieces_found"]
        assert found["image"] == source, found
    # Answers given about the slides say nothing about these images.
    found = pieces.detect(path, "imageid", "X_centroid", "Y_centroid", joined=True)["pieces_found"]
    assert pieces.reapply(path, {"answers": {"image_0": pieces.SEPARATE}}, "imageid", found=found) == {}


def test_a_price_nobody_was_told_is_never_spent(world, monkeypatch):  # noqa: F811
    """The route is read before the person is asked and again when the call runs: a wallet topped up, or a price that
    rose, in between must not turn a free or cheaper call into this one."""
    seen = []
    monkeypatch.setattr(autogates, "gate", lambda notebook, markers, method=None, **kw: seen.append(
        (method, kw["credits_left"])) or {"status": "done"})
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    backend = assistant.service(world.id)._backend_of(conversation)
    policy = assistant.service(world.id).policy()
    monkeypatch.setattr(autogates, "request", lambda *a, **k: None)
    assert backend.permission("scimap_gate", {"markers": ["CD3"]}) == "reversible_write"
    monkeypatch.setattr(autogates, "request", lambda *a, **k: {"markers": ["CD3"], "credits": 30})
    assert backend.invoke("scimap_gate", {"markers": ["CD3"]}, policy=policy)["ok"]
    assert seen == [(None, 0)]    # no credits to spend: a paid way is not open to it
    assert backend.permission("scimap_gate", {"markers": ["CD3"]}) == "destructive"
    assert backend.invoke("scimap_gate", {"markers": ["CD3"]}, policy=policy, approved=True)["ok"]
    assert seen[-1] == (None, 30)


def test_quality_comes_first_without_being_asked_for(world):  # noqa: F811
    said = autogates.gate(world.id, ["CD3", "CD20"], by=BY)
    tools = [c["tool"] for c in world.cells()]
    assert tools.index("quality") < tools.index("gate") and tools[-1] == "gate"
    assert said["quality_first"]["step"] == tools.index("quality") + 1 and "left_out" in said["quality_first"]
    # Once: the next step that names cells reads what was checked.
    typed = agentsteps.analyze(world.id, "celltypes", {"rules": [{"name": "T cells", "rule": "CD3+, CD20-"}]},
                               confirm=True, by=BY)
    assert typed["status"] == "done" and "quality_first" not in typed


def test_quality_is_left_out_when_the_person_said_so_or_gated_without_it(world):  # noqa: F811
    assert agentsteps.quality_due(world.id, BY) and not agentsteps.quality_due(world.id, {"kind": "agent"})
    said = autogates.gate(world.id, ["CD3"], by=BY, clean=False)
    assert said["status"] == "done" and "quality_first" not in said
    assert "quality" not in [c["tool"] for c in world.cells()] and not agentsteps.quality_due(world.id, BY)


def test_its_own_clustering_does_not_stand_for_a_quality_check(world):  # noqa: F811
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "cluster", "params": {}, "by": BY}])
    assert agentsteps.quality_due(world.id, BY)
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "cluster", "params": {}}])
    assert not agentsteps.quality_due(world.id, BY)


# -- clustering as the second look -------------------------------------------------------------


def test_the_share_above_a_gate_is_told_with_the_images_at_its_two_ends_and_no_cutoff_judges_it():
    """A marker on nearly every cell, or on one in a thousand, is what some markers are: the shares are said, not doubted."""
    def rows(*shares):
        return [{"marker": "A", "imageid": f"i{k}", "fraction": f, "cells": 100} for k, f in enumerate(shares)]

    assert autogates._share(rows(0.99, 0.3, 0.0004), "fraction", "imageid") == "43.0% of cells (median image 30.0%, from 0.0% in i2 to 99.0% in i0)"  # noqa: SLF001
    assert autogates._share(rows(0.2), "fraction", "imageid") == "20.0% of cells"  # noqa: SLF001
    assert not hasattr(autogates, "_doubts") and not hasattr(autogates, "doubted")


def test_a_panel_check_gives_no_advice_on_clustering():
    small, large = ["CD3", "CD20", "CD68"], ["CD3", "CD20", "CD68", "CD8", "CD4", "PanCK", "SMA", "CD31", "Ki67", "MPO", "CD45"]
    assert "too few for clusters" in panelcheck.check(small, ["T cells"])["why"]
    said = panelcheck.check(large, ["T cells"])
    assert said["name_by"] == "gating" and "second_look" not in said and said["panel"].startswith("11 markers")


def test_clustering_after_the_types_sets_the_two_side_by_side(world):  # noqa: F811
    rules = {"rules": [{"name": "T cells", "rule": "CD3+, CD20-"}, {"name": "B cells", "rule": "CD20+, CD3-"}]}
    autogates.gate(world.id, ["CD3", "CD20"], by=BY, clean=False)
    agentsteps.analyze(world.id, "celltypes", rules, confirm=True, by=BY)
    said = agentsteps.analyze(world.id, "cluster", {}, confirm=True, by=BY)
    against = said["against_cell_types"]
    # Every label alike, the cells no rule named among them, in counts: no verdict on a type, and no step made for it.
    assert {"T cells", "B cells"} <= {t["type"] for t in against["types"]} and all(t["cells"] for t in against["types"])
    assert set(against) == {"types"} and all(set(t) == {"type", "cells", "found_in"} for t in against["types"])
    assert sum(t["cells"] for t in against["types"]) == sum(r[1] for r in said["table"]["rows"])
    assert world.cells()[-1]["tool"] == "cluster" and "not_supported" not in said


def test_naming_cells_by_fitted_gates_starts_no_analysis_of_its_own(world, monkeypatch):  # noqa: F811
    """A cluster run nobody asked for costs time and adds steps: the shares are in the gate step's reply, to be read."""
    rules = {"rules": [{"name": "T cells", "rule": "CD3+, CD20-"}, {"name": "B cells", "rule": "CD20+, CD3-"}]}
    gated = autogates.gate(world.id, ["CD3", "CD20"], by=BY, clean=False)
    assert "doubt" not in gated and all(" of cells" in g["positive"] for g in gated["gates"])
    monkeypatch.setattr(panelcheck, "FEW", 2)
    before = len(world.cells())
    said = agentsteps.analyze(world.id, "celltypes", rules, confirm=True, by=BY)
    assert "in_doubt" not in said and said["saved_as"] and said["tool"] == "celltypes"
    assert [c["tool"] for c in world.cells()[before:]] == ["celltypes"]


def test_the_page_is_told_what_was_found_and_what_comes_next(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import narration

    checked = agentsteps.analyze(world.id, "quality", {}, confirm=True, by=BY)["cell_id"]
    gated = autogates.gate(world.id, ["CD3", "CD20"], by=BY)["cell_id"]
    typed = agentsteps.analyze(world.id, "celltypes", {"rules": [{"name": "T cells", "rule": "CD3+, CD20-"},
                                                                {"name": "B cells", "rule": "CD20+, CD3-"}]},
                               confirm=True, by=BY)["cell_id"]
    assert narration.between(world.id, checked) == "First, I'll check the quality of the cells."
    assert "cells are flagged" in narration.between(world.id, gated, checked)
    line = narration.between(world.id, typed, gated)
    monkeypatch.setattr("plexora.plugins.scimap.server.notebooks.summary",
                        lambda *a, **k: {"flagged": 0, "n_cells": 100})
    assert narration.between(world.id, gated, checked).startswith("No cell is flagged. Every cell stays.")
    assert "CD3" in line and line.endswith("Next, I'll name the cells by those gates: T cells and B cells.")


def test_the_transcript_carries_the_lines(world, scripts):  # noqa: F811
    scripts(_gate("CD3"))
    said = world.settled(world.ask("gate"))
    notes = [e["text"] for e in said["events"] if e["event"] == "note"]
    assert notes and notes[0].startswith("First, I'll")


def test_a_second_notebook_on_the_same_data_still_starts_in_automatic(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import assistant

    document = store.load(world.id)
    for shared, mode, own in ((True, "copy", True), (False, "copy", True), (False, "in_place", False)):
        document["working"] = {**(document.get("working") or {}), "shared": shared, "mode": mode}
        monkeypatch.setattr(store, "load", lambda _id: document)
        assert assistant.service(world.id).own_copy() is own


def test_what_a_supporting_step_made_is_not_read_by_default():
    from plexora.plugins.scimap.server import tools

    def cell(label, role):
        return {"by": {"kind": "assistant", "role": role}, "run": {"effective": {"label": label}}}

    document = {"cells": [cell("celltypes", "answer"), cell("clusters", "check")]}
    assert tools._latest(["celltypes", "clusters"], document) == "celltypes"
    assert tools._latest(["clusters"], document) == "clusters"
