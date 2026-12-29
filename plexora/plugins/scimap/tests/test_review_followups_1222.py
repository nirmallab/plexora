"""What the 2026-12-22 notebook review found and left open, fixed.

- The viewer tile counted Auto GMM's gates as gated ("5 of 5 markers gated" with two set by hand), and the
  viewer called gates the person set "Set by agent": the Gate step wrote every gate through the agent tool.
- New notebook... on the Samples page opened the data's existing notebook.
- Back to analysis from the viewer, nothing changed, left "Gate in the image viewer" as the route in use.
- The "Gates unchanged" reuse message was replaced on the progress line at once.
- The cell-type editor nested every next type under the one just added.
- Samples cards of a slide split into pieces were black (the middle of a wide strip).
- PCA & neighbors, the stability check and the log layer ran again on every run.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from plexora.plugins.scimap.server import gatestep, gates, tools

STATIC = Path(__file__).resolve().parents[1] / "static"
GATING_STATIC = Path(__file__).resolve().parents[2] / "gating" / "static"
MARKERS = ["CD3", "CD4", "CD8", "CD20", "MHCII"]


def _progress(status):
    work = {"markers": MARKERS}
    return gates.progress({"cells": [], "working": work}, work, status=status)


def test_gates_auto_gmm_filled_are_counted_apart():
    status = {m: {"gated": ["img"], "missing": [], "auto": [] if m in ("CD3", "CD4") else ["img"]}
              for m in MARKERS}
    made = _progress(status)
    assert made["text"] == "2 of 5 markers gated · 3 by GMM"
    assert made["done"] and made["auto"] == 3


def test_without_gmm_gates_the_count_reads_as_before():
    made = _progress({m: {"gated": ["img"], "missing": [], "auto": []} for m in MARKERS})
    assert made["text"] == "5 of 5 markers gated" and made["auto"] == 0


def test_a_marker_gmm_fitted_on_one_image_and_set_by_hand_on_another_is_not_auto():
    status = {m: {"gated": ["a", "b"], "missing": [], "auto": ["a"]} for m in MARKERS}
    assert _progress(status)["auto"] == 0


def test_the_gate_steps_old_agent_rows_read_as_gmm_from_its_drafts(monkeypatch):
    from plexora.plugins.gating.server import provenance

    monkeypatch.setattr(gates, "_projects", lambda document, work: ["p1"])
    monkeypatch.setattr(gates, "_gates_of", lambda project: {"active": {m: [1.0, 9.0] for m in MARKERS},
                                                             "markers": MARKERS})
    monkeypatch.setattr(provenance, "read", lambda project: {m: {"method": "agent_set"} for m in MARKERS})
    drafts = {"CD8": {"img": {"value": 2.0, "gmm": True}}, "CD3": {"img": {"value": 3.0}}}
    document = {"cells": [{"tool": "gate", "params": {"drafts": drafts}, "run": {"status": "done"}}]}
    status = gates.marker_status(document, {"markers": MARKERS})
    assert status["CD8"]["auto"] == ["p1"] and status["CD3"]["auto"] == []


def test_the_viewer_write_carries_which_gates_auto_gmm_filled(monkeypatch):
    monkeypatch.setattr(gatestep, "_images", lambda document, work: [{"name": "img", "project": "p1"}])
    monkeypatch.setattr(gatestep, "_savable", lambda work, layer: (True, ""))
    monkeypatch.setattr(gatestep, "scale_data", lambda document, work: None)
    work = {"markers": MARKERS, "layers": ["X"]}
    p = {"drafts": {"CD3": {"img": {"value": 2.0}}, "CD8": {"img": {"value": 4.0, "gmm": True}}}}
    planned = gatestep.plan({"cells": []}, work, p, "imageid")
    write = next(b for b in planned["before"] if b["key"] == "hl.syncToViewer")
    assert write["fitted"] == [["img", "CD8"]]


def test_written_gates_are_recorded_as_set_by_hand_or_by_gmm(monkeypatch):
    from plexora import api
    from plexora.plugins.gating.server import provenance

    class _Ds:
        name = "p1"

    monkeypatch.setattr(api, "project_data", lambda project: _Ds())
    made = []
    monkeypatch.setattr(provenance, "record", lambda name, marker, **f: made.append((name, marker, f)))
    receipts = [{"marker": "CD3", "image": "img", "project": "p1", "status": "written", "thresholdViewer": 2.0},
                {"marker": "CD8", "image": "img", "project": "p1", "status": "written", "thresholdViewer": 4.0},
                {"marker": "CD4", "image": "img", "project": "p1", "status": "unchanged", "thresholdViewer": 1.0},
                {"marker": "CD20", "image": "img", "project": "p1", "status": "locked", "thresholdViewer": 1.0}]
    gatestep.record_written(receipts, [["img", "CD8"]])
    assert [(m, f["method"], f["principal"], f["written_low"]) for _n, m, f in made] == [
        ("CD3", "manual", "user", 2.0), ("CD8", "gmm", "user", 4.0)]


def test_the_viewer_calls_a_gate_moved_since_an_agent_wrote_it_set_by_hand():
    text = (GATING_STATIC / "gatingSidebarController.js").read_text(encoding="utf-8")
    assert "shownProvenance(name) {" in text
    assert "const row = fullName ? this.shownProvenance(this.gateMarker) : null;" in text
    assert "const row = this.shownProvenance(name);" in text
    assert 'method: "manual"' in text


def test_new_notebook_carries_new_through_the_start_page():
    text = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    start = text.index("openContext(kind, ref) {")
    body = text[start:text.index("}", text.index("window.location.href", start))]
    assert 'get("new") === "1"' in body and '"&new=1"' in body


def test_new_1_with_a_dataset_makes_a_notebook_on_the_server():
    routes = (STATIC.parent / "server" / "routes.py").read_text(encoding="utf-8")
    assert 'new != "1"' in routes or "new != '1'" in routes or '!= "1"' in routes


def test_back_to_analysis_with_no_gate_changed_puts_the_route_back():
    flow = (STATIC / "scimapWorkflow.js").read_text(encoding="utf-8")
    back = (STATIC / "scimapViewerReturn.js").read_text(encoding="utf-8")
    assert flow.count("await rememberRoute(ws, st)") == 3
    assert 'const ROUTE_UNDO = "plexora:scimap-route-undo";' in flow and \
        'const ROUTE_UNDO = "plexora:scimap-route-undo";' in back
    assert "await undoRoute(overlay);" in back
    undo = back[back.index("async function undoRoute"):back.index("async function gatingDone")]
    assert ").gates !== note.gates) return;" in undo
    assert '{ op: "choose", stage: note.stage, option: note.was }' in undo
    # Done keeps the route: its note goes.
    done = back[back.index("async function gatingDone"):]
    assert "removeItem(ROUTE_UNDO)" in done[:600]


def test_the_reuse_note_stays_on_the_result():
    from plexora.plugins.scimap.server import notebooks

    source = (STATIC.parent / "server" / "notebooks.py").read_text(encoding="utf-8")
    assert "job.say(REUSED_NOTE)" in source
    assert '{"kind": "reused", "text": REUSED_NOTE}' in source
    assert notebooks.REUSED_NOTE.startswith("Gates unchanged since the last run")
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert 'else if (note.kind === "reused") alerts.push(' in cells


def test_the_next_cell_type_typed_is_a_sibling():
    text = (STATIC / "scimapBuilder.js").read_text(encoding="utf-8")
    assert 'const at = C.mode === "next" && C.target ? find(C.target) : null;' in text
    assert "const parent = at ? (at.p ? at.p.uid : null) : C.target;" in text
    # and the tree shows it there while it is typed (test_cell_type_builder)
    assert 'if (C.mode === "next") return t && typed ? { p: t.p ? t.p.uid : "root" } : null;' in text


def test_a_split_slide_is_pictured_by_its_pieces(monkeypatch):
    from plexora.plugins.scimap.server import pieceprojects, routes

    monkeypatch.setattr(pieceprojects, "split_of", lambda project: {"pieces": [
        {"project": project + "_s1"}, {"project": project + "_s2"}]} if project == "slide" else None)
    items = [{"id": "nb1", "context": {"kind": "dataset", "projects": ["slide", "whole"]}}, {"id": "nb2"}]
    out = routes._with_thumbs(items)
    assert out[0]["context"]["thumbs"] == ["slide_s1", "slide_s2", "whole"]
    assert out[0]["context"]["projects"] == ["slide", "whole"] and "thumbs" not in items[0]["context"]
    assert out[1] == {"id": "nb2"}
    lib = (STATIC / "scimapLibrary.js").read_text(encoding="utf-8")
    assert "(ctxOf.thumbs || ctxOf.projects || [])" in lib


@pytest.fixture
def imaging(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "has_function", lambda name: True)
    return {"markers": MARKERS, "layers": ["X", "raw"], "x_logged": False, "image_column": "imageid",
            "images": ["a"], "columns": [], "raw": True}


def _pca(work):
    plan = tools.effective("pca", {"layer": "raw"}, work, {"context": {"projects": ["a"]}, "cells": []}, "c1")
    return {b["key"]: b["kwargs"] for b in plan["before"]}, plan["kwargs"]


def test_pca_and_neighbors_let_the_ledger_decide(imaging):
    before, neighbors = _pca({**imaging, "n_cells": 40_000})
    assert "recompute" not in before["pp.scale"] and "recompute" not in before["pp.pca"]
    assert "recompute" not in neighbors
    assert "recompute" not in before["pp.transform"]    # the log layer made on the way


def test_pca_is_still_forced_on_a_large_or_unknown_cell_count(imaging):
    assert _pca({**imaging, "n_cells": 2_000_000})[0]["pp.pca"]["recompute"] is True
    assert _pca(imaging)[0]["pp.pca"]["recompute"] is True


def test_a_reused_clustering_keeps_its_stability_check():
    source = (STATIC.parent / "server" / "notebooks.py").read_text(encoding="utf-8")
    start = source.index('if tool_id == "cluster":\n        # QA-R5-08')
    block = source[start:start + 1800]
    assert 'if done["result_of"] != run_id or done.get("adopted"):' in block
    assert 'kept.get("verdict") != "failed"' in block
