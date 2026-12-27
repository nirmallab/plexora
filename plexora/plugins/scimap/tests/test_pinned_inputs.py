"""Pinned inputs and defaults (proposal A5, RC-5), clustering on the log layer (D7),
the seedless UMAP warning (D10) and the agent API's fields (A11).

A step's inputs are resolved once, at its first run, and stored in its settings
marked default; a later column never moves it, a vanished one stops it with the
reason, and it never reads its own output. Each test names the finding it covers.
"""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import export, notebooks, tools
from plexora.plugins.scimap.server.adapter import RunError  # noqa: F401 -- the error the run path raises


def run(label, *, key="tl.cluster", inputs=None, kwargs=None, status="done", before=None):
    return {"status": status, "run_id": f"run_{label}", "finished_at": 1.0,
            "effective": {"key": key, "label": label, "inputs": inputs or {}, "kwargs": kwargs or {},
                          "before": before or []}}


def cell(cid, tool, the_run=None, params=None, **extra):
    return {"id": cid, "tool": tool, "params": dict(params or {}), "run": the_run, "stale": None, **extra}


@pytest.fixture
def roles(monkeypatch):
    """`tools.column_roles`, as a dict the test fills."""
    now = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    return now


WORK = {"exists": True, "markers": ["CD3", "CD8"], "images": ["a", "b"], "layers": ["raw", "X"],
        "columns": [], "uns": []}


# -- no drift, no self-input, no silent fallback -------------------------------------


def test_principles_02_a_finished_step_reads_what_it_ran_on_not_the_newest_column(roles):
    roles.update({"leiden_r1": "clusters", "neighborhoods": "neighborhoods", "celltypes": "labels"})
    comp = cell("c_c", "composition", run("composition", key="tl.summarize", inputs={"source": "leiden_r1"}))
    nbh = cell("c_n", "neighborhoods", run("neighborhoods", key="sp.spatialDomains", inputs={"source": "leiden_r1"}))
    document = {"cells": [comp, nbh], "context": {}}
    assert tools.ran_on(comp) == {"source": "leiden_r1"}
    view = notebooks._cell_view(comp, document, dict(WORK, exists=False), roles)
    assert view["choice_defaults"]["source"] == "leiden_r1"
    # Neighborhoods never offers (or defaults to) its own output.
    shown = notebooks._cell_view(nbh, document, dict(WORK, exists=False), roles)
    assert "neighborhoods" not in shown["choices"]["source"]
    assert shown["choice_defaults"]["source"] == "leiden_r1"


def test_principles_02_a_step_refuses_its_own_output_as_input(roles):
    roles.update({"leiden_r1": "clusters", "neighborhoods": "neighborhoods"})
    nbh = cell("c_n", "neighborhoods", run("neighborhoods", key="sp.spatialDomains", inputs={"source": "leiden_r1"}))
    document = {"cells": [nbh], "context": {}}
    with pytest.raises(ValueError, match="its own result"):
        tools.effective("neighborhoods", {"source": "neighborhoods"}, WORK, document, "c_n")
    assert tools.default_choice("labels", ["leiden_r1", "neighborhoods"], roles, document,
                                exclude={"leiden_r1"}) == "neighborhoods"


def test_qa_data_11_a_vanished_column_stops_the_step_instead_of_swapping_it(roles):
    roles.update({"leiden_r0p3": "clusters"})
    document = {"cells": [], "context": {}}
    with pytest.raises(ValueError, match="leiden_r1 is no longer in the data"):
        tools.effective("name_groups", {"source": "leiden_r1", "names": {"0": "T cells"}}, WORK, document, "c_1")
    with pytest.raises(ValueError, match="leiden_r1 is no longer in the data"):
        tools.effective("composition", {"source": "leiden_r1"}, WORK, document, "c_2")
    roles.update({"condition": "samples"})
    work = dict(WORK, columns=[{"name": "condition", "n": 2}])
    with pytest.raises(ValueError, match="timepoint is no longer in the data"):
        tools.effective("compare", {"by": "timepoint", "source": "leiden_r0p3"}, work, document, "c_3")
    with pytest.raises(ValueError, match="patient is no longer in the data"):
        tools.effective("compare", {"by": "condition", "replicate": "patient", "source": "leiden_r0p3"},
                        work, document, "c_3")


def test_qa_data_11_the_page_shows_the_vanished_column_on_its_field(roles, monkeypatch):
    roles.update({"leiden_r0p3": "clusters"})
    monkeypatch.setattr(notebooks.lineage, "derive", lambda *a, **k: None)
    monkeypatch.setattr(notebooks.lineage, "done_state", lambda *a, **k: ("done", None))
    step = cell("c_g", "name_groups", run("leiden_r1_named", key="tl.rename", inputs={"source": "leiden_r1"}),
                params={"source": "leiden_r1"})
    document = {"cells": [step], "context": {}}
    view = notebooks._cell_view(step, document, WORK, roles)
    assert view["invalid"] == [{"field": "source", "value": "leiden_r1",
                                "reason": tools.gone("leiden_r1", "clusters_first")}]


def test_biologist_18_cell_labels_default_to_clusters_not_to_later_neighborhoods(roles):
    roles.update({"leiden_r1": "clusters", "neighborhoods": "neighborhoods", "ROI": "regions"})
    clus = cell("c_1", "cluster", run("leiden_r1"))
    nbh = cell("c_2", "neighborhoods", run("neighborhoods", key="sp.spatialDomains"))
    document = {"cells": [clus, nbh]}
    choices = tools.columns_for("labels", roles)
    assert tools.default_choice("labels", choices, roles, document) == "leiden_r1"
    # Neighborhoods alone: still offered and used.
    assert tools.default_choice("labels", ["neighborhoods", "ROI"], roles, document) == "neighborhoods"


# -- pinning ------------------------------------------------------------------------


def test_rc_5_a_run_pins_what_it_resolved_and_marks_it_default():
    eff = {"inputs": {"source": "leiden_r1", "by": "condition"}, "kwargs": {"replicateBy": "patient"}}
    assert tools.pins("compare", {}, eff) == {"source": "leiden_r1", "by": "condition", "replicate": "patient"}
    # A value the person set is theirs, not a pin.
    assert tools.pins("compare", {"by": "timepoint"}, eff) == {"source": "leiden_r1", "replicate": "patient"}
    # A display field (UMAP's colour) is not an input; the marker values it read are its Use.
    assert tools.pins("umap", {}, {"inputs": {"source": "x"}}) == {"use": tools.MARKER_VALUES}


def test_rc_5_setting_a_pinned_field_by_hand_unpins_it():
    step = cell("c_1", "composition", params={"source": "leiden_r1"}, pinned=["source"])
    document = {"cells": [step], "data": []}
    notebooks._apply(document, {"op": "set_params", "id": "c_1", "params": {"source": "celltypes"}})
    assert step["pinned"] == []


def test_principles_25_reset_keeps_the_new_step_defaults_and_drops_the_pins():
    quality = cell("c_q", "quality", params={"edge": False, "strict": "strict"})
    clus = cell("c_c", "cluster", params={"source": "x", "k": 3}, pinned=["source"])
    document = {"cells": [quality, clus], "data": []}
    notebooks._apply(document, {"op": "reset_params", "id": "c_q"})
    notebooks._apply(document, {"op": "reset_params", "id": "c_c"})
    assert quality["params"] == {"edge": True}
    assert clus["params"] == {"on_log": True} and "pinned" not in clus


def test_principles_02_pinning_end_to_end_a_later_column_never_moves_a_finished_step(client):
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    first = _add(client, nb, "cluster", {"method": "kmeans", "k": 4, "label": "groups"})
    _run(client, nb, first)
    comp = _add(client, nb, "composition", {})
    _, step = _run(client, nb, comp)
    assert step["params"]["source"] == "groups" and step["pinned"] == ["source"]
    second = _add(client, nb, "cluster", {"method": "kmeans", "k": 3, "label": "groups_b"})
    _run(client, nb, second)
    shown = _cells(client, nb)[comp]
    assert shown["choice_defaults"]["source"] == "groups" and shown["params"]["source"] == "groups"
    _, again = _run(client, nb, comp)
    assert again["run"]["effective"]["inputs"]["source"] == "groups"


# -- Compare groups: pre-filled, confirmed once -------------------------------------------


def test_principles_24_compare_never_proposes_a_patient_id_and_finds_the_replicate(monkeypatch, roles):
    rows = {"a": {"patient": "P1", "condition": "ctrl", "timepoint": "t0"},
            "b": {"patient": "P2", "condition": "ctrl", "timepoint": "t1"},
            "c": {"patient": "P3", "condition": "treated", "timepoint": "t0"}}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    roles.update({"patient": "samples", "condition": "samples", "timepoint": "samples"})
    work = {"image_column": "imageid", "columns": [{"name": c, "n": 3 if c == "patient" else 2}
                                                   for c in ("patient", "condition", "timepoint")]}
    said = tools.compare_prefill({}, work, roles)
    assert said["by"] in ("condition", "timepoint") and said["replicate"] == "imageid"
    # Two images per patient, each patient in one arm: the patient is the unit.
    rows = {f"i{k}": {"patient": f"P{k // 2}", "condition": "ctrl" if k < 4 else "treated"} for k in range(8)}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    roles.pop("timepoint")
    work["columns"] = [{"name": "patient", "n": 4}, {"name": "condition", "n": 2}]
    assert tools.compare_prefill({}, work, roles) == {"by": "condition", "replicate": "patient", "why": None}


def test_rc_5_compare_asks_to_confirm_once_then_runs_on_what_was_confirmed(monkeypatch, roles):
    # Three patients per arm (WP33 refuses fewer before calling SCIMAP Pro; test_wp33 covers that).
    rows = {f"i{k}": {"patient": f"P{k // 2}", "condition": "ctrl" if k < 6 else "treated"} for k in range(12)}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    roles.update({"patient": "samples", "condition": "samples", "leiden": "clusters"})
    work = dict(WORK, columns=[{"name": "patient", "n": 4}, {"name": "condition", "n": 2}])
    step = cell("c_s", "compare")
    document = {"cells": [step], "context": {}, "data": []}
    asked = notebooks.compare_confirm(document, step, work, roles)
    assert asked["by"] == "condition" and asked["replicate"] == "patient"
    assert "Compare condition, counting each patient once" in asked["text"]
    notebooks._apply(document, {"op": "set_params", "id": "c_s",
                                "params": {"by": "condition", "replicate": "patient", "confirmed": True}})
    assert notebooks.compare_confirm(document, step, work, roles) is None
    eff = tools.effective("compare", step["params"], work, document, "c_s")
    assert eff["kwargs"]["groupBy"] == "condition" and eff["kwargs"]["replicateBy"] == "patient"
    # A step that already ran (before confirmation existed) is not asked again.
    old = cell("c_o", "compare", run("cmp", key="tl.compareGroups", inputs={"by": "condition", "source": "leiden"}))
    assert notebooks.compare_confirm(document, old, work, roles) is None


# -- data scope (BEGINNER-02 / 03) ----------------------------------------------------------


def _scoped_document():
    subset = cell("c_s", "subset", {"status": "done", "run_id": "r_s", "effective": {
        "key": "tl.subset", "label": None, "inputs": {},
        "data": {"id": "d_c_s", "source": "main", "name": "Passed quality"}}})
    clus = cell("c_k", "cluster", run("leiden_r1"), data_id="d_c_s")
    return {"cells": [cell("c_p", "prepare"), subset, clus], "context": {},
            "working": {"n_cells": 60000},
            "data": [{"id": "d_c_s", "name": "Passed quality", "kind": "subset", "source": "main",
                      "n_cells": 56984, "cell_id": "c_s"}]}


def test_beginner_02_a_step_reads_a_column_on_the_data_its_producer_wrote_it_to():
    document = _scoped_document()
    op = {"op": "add_cell", "tool": "name_groups", "params": {"source": "leiden_r1"}, "data_id": "main"}
    notebooks._apply(document, op)
    added = next(c for c in document["cells"] if c["id"] == op["_created"])
    assert added["data_id"] == "d_c_s"
    # Choosing the column later moves the step too.
    op = {"op": "add_cell", "tool": "composition", "params": {}, "data_id": "main"}
    notebooks._apply(document, op)
    later = next(c for c in document["cells"] if c["id"] == op["_created"])
    assert later.get("data_id") in (None, "main")
    notebooks._apply(document, {"op": "set_params", "id": later["id"], "params": {"source": "leiden_r1"}})
    assert later["data_id"] == "d_c_s"
    # A column made on all cells is in the subset cut from them: the step stays on the subset.
    document["cells"].insert(1, cell("c_a", "cluster", run("leiden_all")))
    op = {"op": "add_cell", "tool": "composition", "params": {"source": "leiden_all"}, "data_id": "d_c_s"}
    notebooks._apply(document, op)
    assert next(c for c in document["cells"] if c["id"] == op["_created"])["data_id"] == "d_c_s"


def test_beginner_03_a_step_on_wider_data_than_the_filter_says_how_many_cells_it_puts_back():
    document = _scoped_document()
    wide = cell("c_w", "composition")
    document["cells"].append(wide)
    note = notebooks.scope_note(document, wide)
    assert note["text"] == "Includes 3,016 cells you left out in step 02."
    assert note["data_id"] == "d_c_s" and note["left_out"] == 3016
    assert notebooks.scope_note(document, document["cells"][2]) is None  # on the filtered data
    # A group picked to look at (under half of the cells) left nothing out (Subsets tutorial, 2026-12-27).
    made = next(d for d in notebooks.data_list(document) if d["id"] == "d_c_s")
    made["n_cells"] = made["n_cells"] // 10
    assert notebooks.scope_note(document, wide) is None


# -- D7: clustering on the log layer -------------------------------------------------------


def test_d7_new_clustering_makes_a_log_layer_from_confirmed_raw_values_and_reads_it():
    pytest.importorskip("scimappro")
    assert notebooks._new_cell("cluster")["params"] == {"on_log": True}
    work = dict(WORK, matrix={"raw": "intensity", "X": "intensity"})
    unconfirmed = {"cells": [], "context": {}}
    plain = tools.effective("cluster", {"on_log": True}, work, unconfirmed, "c_1")
    assert plain["kwargs"]["layer"] == "raw" and plain["kwargs"]["log"] is True and not plain["before"]
    confirmed = {"cells": [], "context": {},
                 "data_card": {"signature": "s", "kinds": {"raw": "intensity", "X": "intensity"}}}
    eff = tools.effective("cluster", {"on_log": True}, work, confirmed, "c_1")
    assert eff["kwargs"]["layer"] == "log" and eff["kwargs"]["log"] is False
    made = eff["before"][0]
    assert made["key"] in ("pp.transform", "pp.log1p") and made["kwargs"]["targetLayer"] == "log"
    assert "Matrix log, logged from raw" in tools.chips("cluster", eff, work)
    # A step made before D7 (no on_log) is unchanged; so is a file that has a log layer.
    assert not tools.effective("cluster", {}, work, confirmed, "c_1")["before"]
    logged = tools.effective("cluster", {"on_log": True}, dict(work, layers=["raw", "X", "log"]), confirmed, "c_1")
    assert logged["kwargs"]["layer"] == "log" and not logged["before"]
    # The card changed since it was confirmed: no layer is made.
    changed = dict(work, matrix={"raw": "log", "X": "log"})
    assert not tools.effective("cluster", {"on_log": True}, changed, confirmed, "c_1")["before"]


def test_d7_the_export_calls_clustering_with_its_own_arguments_after_the_log_layer():
    eff = {"key": "tl.cluster", "label": "leiden", "kwargs": {"method": "leiden", "layer": "log", "label": "leiden"},
           "before": [{"key": "pp.transform", "kwargs": {"method": "log1p", "layer": "raw", "targetLayer": "log"}}]}
    lines = export._call_lines(cell("c", "cluster"), {"effective": eff}, {})
    assert lines[0].startswith("sm.pp.transform(") and lines[-1].startswith("sm.tl.cluster(")
    assert "method='leiden'" in lines[-1] and "targetLayer" not in lines[-1]


# -- D10: seedless UMAP ------------------------------------------------------------------


def test_d10_umap_stays_seedless_says_so_on_the_step_and_in_the_export():
    seed = next(f for f in tools.TOOLS["umap"]["fields"] if f["name"] == "seed")
    assert seed["default"] is None
    assert seed["warn_empty"] == "No seed: the layout will differ each run. Add a seed for a reproducible layout."
    eff = {"key": "tl.umap", "label": "umap", "kwargs": {"nNeighbors": 15, "randomState": None, "label": "umap"}}
    lines = export._call_lines(cell("c", "umap"), {"effective": eff}, {})
    assert any(line.startswith("# No seed was set") for line in lines)
    eff["kwargs"]["randomState"] = 0
    assert not any("No seed" in line for line in export._call_lines(cell("c", "umap"), {"effective": eff}, {}))


# -- A11: the agent API ---------------------------------------------------------------------


def _handlers():
    from plexora.plugins.scimap.server import capabilities

    return {spec["tool_name"]: spec for spec in capabilities.notebook_specs()}


def test_a11_agent_steps_carry_state_cause_invalid_and_pins(client):
    specs = _handlers()
    made = specs["scimap_create_notebook"]["handler"](None, {"kind": "project", "ref": "tonsil", "data": "copy"})
    nb = made["notebook_id"]
    prepare = notebooks.store.load(nb)["cells"][0]
    assert prepare["params"]["file"] == "copy"
    _run(client, nb, prepare["id"])
    clus = specs["scimap_add_step"]["handler"](None, {"notebook_id": nb, "tool": "cluster",
                                                      "params": {"method": "kmeans", "k": 3, "label": "groups"}})
    specs["scimap_run_step"]["handler"](None, {"notebook_id": nb, "cell_id": clus["cell_id"]})
    comp = specs["scimap_add_step"]["handler"](None, {"notebook_id": nb, "tool": "composition",
                                                      "params": {"source": "missing_column"}})
    got = specs["scimap_get_notebook"]["handler"](None, {"notebook_id": nb})
    steps = {s["cell_id"]: s for s in got["steps"]}
    assert steps[clus["cell_id"]]["state"] == "done" and steps[clus["cell_id"]]["cause"] is None
    bad = steps[comp["cell_id"]]
    assert bad["invalid"][0]["value"] == "missing_column" and set(bad) >= {"state", "cause", "pinned", "data_id"}
    run_model = specs["scimap_run_step"]["input_model"]
    assert "confirm" in run_model.model_fields and "pre-filled" in run_model.model_fields["confirm"].description
    assert "data" in specs["scimap_create_notebook"]["input_model"].model_fields


def test_a11_scimappro_functions_say_they_write_the_projects_file():
    from plexora.plugins.scimap.server import capabilities, catalog

    if catalog.registryPath() is None:
        pytest.skip("no SCIMAP Pro registry here")
    specs = capabilities.function_specs()
    writers = [s for s in specs if s.get("source_file_write")]
    assert writers and all("project's own file" in s["purpose"] for s in writers)
    assert not any("project's own file" in s["purpose"] for s in specs if not s.get("source_file_write"))


def test_a11_copy_never_works_in_place(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import working

    src = tmp_path / "cells.h5ad"
    src.write_bytes(b"")
    monkeypatch.setattr(working.ctx, "table_of", lambda name: {"has_table": True, "type": "anndata",
                                                                "src": str(src), "subset": None})
    monkeypatch.setattr(working.ctx, "ANNDATA", {"anndata"})
    context = {"kind": "project", "projects": ["p"], "name": "p"}
    assert working.target(context, str(tmp_path))[1] == "in_place"
    assert working.target(context, str(tmp_path), "same")[1] == "in_place"
    assert working.target(context, str(tmp_path), "copy")[1] == "copy"


pytest.importorskip("scimappro")

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, client  # noqa: E402,F401


def _cells(client, nb):
    return {c["id"]: c for c in _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]["notebook"]["cells"]}
