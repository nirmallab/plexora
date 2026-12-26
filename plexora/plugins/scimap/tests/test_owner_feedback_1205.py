"""The owner's notes of 2026-12-05 on a dataset of four CSVs.

* A notebook's every view asked whether any project has gates, and that read
  loaded each project's whole table (and built its spatial index) even with
  no gate stored: Guided analysis stalled for seconds before Prepare.
* A result's own offers (Merge 3 and 4) were refused in a guided analysis.
* Leiden opens at resolution 0.6, the notebook's own default.
* Projects made from a table alone have no image: no "cells land on its
  image" share is measured for them.
* The page answers a slow request with a bar, a pressed Run at once, and Next
  stands outside the step's card.
"""

from __future__ import annotations

from pathlib import Path

from plexora.plugins.scimap.server import gates, modes, tools

STATIC = Path(__file__).resolve().parents[1] / "static"
SERVER = Path(__file__).resolve().parents[1] / "server"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_no_stored_gates_answers_without_loading_the_table(monkeypatch):
    from plexora import api
    from plexora.plugins.gating.server import model

    class Table:
        markers = ["CD3", "CD8"]

    class Ds:
        table = Table()

    monkeypatch.setattr(gates, "_table_of", lambda project: None)
    monkeypatch.setattr(api, "project_data", lambda project: Ds())
    monkeypatch.setattr(model, "gate_rows", lambda ds: [])
    monkeypatch.setattr(model, "revision", lambda ds: "0")

    def loads(ds):
        raise AssertionError("active_gates reads every marker's range: the whole table")

    monkeypatch.setattr(model, "active_gates", loads)
    gates._seen.clear()
    gates._kept.clear()
    found = gates._gates_of("p1")
    assert found["active"] == {} and found["markers"] == ["CD3", "CD8"]
    assert gates.any_set({"context": {"projects": ["p1"]}}) is False


def test_a_result_offer_passes_the_guided_lock():
    source = (SERVER / "notebooks.py").read_text(encoding="utf-8")
    at = source.index('if not op.get("offer"):')
    assert "workflow.check_add(document, tool_id)" in source[at:at + 400]
    cells = _js("scimapCells.js")
    assert cells.count("{ offer: true }") >= 3 and "offer: true });" in cells
    assert "if (opts && opts.offer) op.offer = true;" in _js("scimapWorkspace.js")


def test_leiden_opens_at_0_6_and_the_imaging_workflow_does_not_override_it():
    assert tools.LEIDEN_RESOLUTION == 0.6
    assert tools.defaults("cluster")["resolution"] == 0.6
    assert "cluster" not in modes.FIELD_ARGS


def test_no_share_on_the_image_for_a_project_with_no_image():
    source = (SERVER / "settings.py").read_text(encoding="utf-8")
    measure = source[source.index("def _measure("):source.index("#: The most cells one positions preview draws.")]
    assert 'if not (api.project_info(image["project"]) or {}).get("image"):' in measure


def test_the_page_shows_a_slow_request_a_pressed_run_and_next_outside_the_step():
    api_js = _js("scimapApi.js")
    assert "const BUSY_AFTER = 400;" in api_js and "busy(true)" in api_js and "busy(false)" in api_js
    ws = _js("scimapWorkspace.js")
    assert "startingRun(cellId)" in ws and '"Starting…"' in ws
    assert "anchor.after(node.smAfter)" in ws
    # A changed results folder is what Prepare's setup shows from then on.
    assert "setup.data.results_dir = this.view.notebook.results_dir;" in ws
    setup = _js("scimapSetup.js")
    fold = setup[setup.index("folderFold() {"):setup.index("// -- 4. Tissue pieces")]
    assert 'Kit.fold(' not in fold and "folderBlock(" in fold
    prepare = _js("scimapPrepare.js")
    block = prepare[prepare.index("function folderBlock("):prepare.index("// -- done:")]
    assert 'title: "Results folder"' in block


def test_prepare_offers_no_cell_type_role():
    columns = _js("scimapColumns.js")
    roles = columns[columns.index("const ROLES = ["):columns.index("const WORDS =")]
    assert 'key: "celltype"' not in roles
    assert '["celltype", "Cell type", "None"]' not in _js("scimapSetup.js")


def test_an_image_list_of_several_gets_a_search_box():
    ui = _js("scimapUi.js")
    assert 'o.noun === "images" ? items.length > 1 : items.length > 8' in ui
