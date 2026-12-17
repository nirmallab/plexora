"""The guided flow's Next block, Cell types routes, last card and image link (proposal C3, D6; WP15).

A finished step stays on its result and announces the next one with a check
line computed from the result (OWNER-02/03, BEGINNER-R2-05); the Cell types
stage offers three route cards, the gating ones locked without an image
(OWNER-REQ-01, D6, BEGINNER-R4-11); the guide ends on a summary card
(BEGINNER-13); a table-only project can have its image linked (D6); and a
Subset file keeps `.raw` and every layer (BEGINNER-R4-10). Each test names
the finding it covers.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from plexora.plugins.scimap.server import context, data, notebooks, store, subsetstep, workflow
from plexora.plugins.scimap.server.adapter import RunError

PLUGIN = Path(__file__).resolve().parents[1]
STATIC = PLUGIN / "static"

WORK = {"exists": True, "images": ["a"], "n_cells": 100, "markers": ["CD3", "CD8"], "columns": [],
        "data_mode": "imaging"}


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _cell(cid, tool, state="done", run_id=None):
    run = {"status": state, "run_id": run_id or f"r_{cid}"} if state in ("done", "failed") else None
    return {"id": cid, "tool": tool, "params": {}, "run": run, "state": state, "created_at": 1}


def _doc(cells=(), **wf):
    base = {"mode": "guided", "guide": "imaging-first-analysis", "status": "active", "choices": {},
            "skipped": [], "reached": 0, "started_at": 1}
    return {"id": "nb", "context": {"kind": "project", "id": "a", "name": "a", "projects": ["a"]},
            "working": {"path": "/tmp/x.h5ad"}, "cells": list(cells) or [_cell("p", "prepare")],
            "workflow": {**base, **wf}}


def _bits(doc, missing=(), roles=None):
    return {"availability": {}, "roles": roles or {}, "data_type": {"mode": "imaging"}, "cells": doc["cells"],
            "images_missing": list(missing)}


def _identity(doc, missing=()):
    return next(s for s in workflow.stages(doc, WORK, _bits(doc, missing)) if s["id"] == "identity")


# -- BEGINNER-R4-10: the Subset file keeps .raw and the layers ----------------------------------


def test_beginner_r4_10_subset_carries_raw_and_every_named_layer():
    assert subsetstep.carried_layers({"layers": ["raw", "X", "log"]}) == ["raw", "log"]
    assert subsetstep.carried_layers({"layers": ["X"]}) is None
    assert subsetstep.carried_layers({}) is True


def test_beginner_r4_10_quality_filtered_cells_keep_raw_for_cell_types(tmp_path, monkeypatch):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    anndata = pytest.importorskip("anndata")
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import install, working
    from plexora.plugins.scimap.server.adapter import scimappro

    rng = np.random.default_rng(0)
    raw = rng.random((40, 3)).astype("float32") * 1000
    obs = pd.DataFrame({"imageid": ["a"] * 40, "prepare_check": ["keep"] * 30 + ["artifact"] * 10,
                        "X_centroid": rng.random(40), "Y_centroid": rng.random(40)},
                       index=[str(i) for i in range(40)])
    adata = anndata.AnnData(X=np.log1p(raw), obs=obs, var=pd.DataFrame(index=["CD3", "CD8", "CD20"]))
    adata.raw = anndata.AnnData(X=raw, var=adata.var.copy())
    adata.layers["log"] = np.log1p(raw)
    path = tmp_path / "main.h5ad"
    adata.write_h5ad(path)
    backed = anndata.read_h5ad(path, backed="r")
    try:
        facts = working._matrix_facts(backed)
    finally:
        backed.file.close()
    work = {"columns": [{"name": "prepare_check", "kind": "category"}], "data_id": "main", **facts}
    monkeypatch.setattr(install, "supports", lambda what: True)
    monkeypatch.setattr(subsetstep, "target", lambda document, cell_id, name: str(tmp_path / "sub.h5ad"))
    planned = subsetstep.plan({"id": "nb", "working": {}}, work, {"where": {"prepare_check": ["keep"]}}, "c1")
    assert "raw" in planned["kwargs"]["layers"] and "log" in planned["kwargs"]["layers"]
    scimappro().tl.subset(str(path), **{k: v for k, v in planned["kwargs"].items()}, verbose=False, progress=False)
    sub = anndata.read_h5ad(tmp_path / "sub.h5ad")
    assert sub.n_obs == 30
    assert sub.raw is not None and float(sub.raw.X.max()) > 30  # the original values, for the gated rescale
    assert "log" in sub.layers


# -- BEGINNER-R2-05: the post-run check line ----------------------------------------------------------


def _groups(*pcts):
    return {"groups": [{"id": str(i + 1), "pct": p} for i, p in enumerate(pcts)]}


def test_beginner_r2_05_tiny_clusters_ask_for_a_look_before_naming():
    found = workflow.check_line("cluster", _groups(60, 39.9, 0.05, 0.05))
    assert found["tone"] == "warn"
    assert found["text"] == ("Check this first: clusters 3 and 4 each hold under 0.1% of cells. "
                             "Look at them on the tissue before naming.")


def test_beginner_r2_05_even_groups_look_fine_and_odd_ones_are_named():
    assert workflow.check_line("cluster", _groups(50, 30, 20)) == {
        "tone": "ok", "text": "Looks fine: 3 clusters, each with at least 0.1% of cells."}
    assert workflow.check_line("celltypes", _groups(95, 5))["text"].startswith(
        "Check this first: cell type 1 holds 95% of cells")
    assert "only one cluster" in workflow.check_line("cluster", _groups(100))["text"]
    assert workflow.check_line("quality", {"flagged": 40, "n_cells": 100})["tone"] == "warn"
    assert workflow.check_line("quality", {"flagged": 2, "n_cells": 100}) == {
        "tone": "ok", "text": "Looks fine: 2.0% of cells flagged."}
    # Nothing to check: no line, never an invented one.
    assert workflow.check_line("distance", {"headline": {"strong": "x"}}) is None
    assert workflow.check_line("cluster", {}) is None


def test_beginner_r2_05_a_result_carries_its_check_line(monkeypatch):
    monkeypatch.setattr(notebooks, "_summary", lambda nb, cid, refresh=False: _groups(99.9, 0.05, 0.05))
    monkeypatch.setattr(store, "load", lambda nb: {"cells": [_cell("c", "cluster")]})
    body = notebooks.summary("nb", "c")
    assert body["check"]["tone"] == "warn" and "clusters 2 and 3" in body["check"]["text"]
    monkeypatch.setattr(notebooks, "_summary", lambda nb, cid, refresh=False: {"headline": {}})
    assert "check" not in notebooks.summary("nb", "c")


def test_beginner_r2_05_a_done_stage_carries_the_check_from_its_cached_result(monkeypatch):
    doc = _doc([_cell("p", "prepare"), _cell("q", "quality")])
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: {"flagged": 30, "n_cells": 100}
                        if run_id == "r_q" else None)
    listed = {s["id"]: s for s in workflow.stages(doc, WORK, _bits(doc, roles={"quality_flag": "flags"}))}
    assert listed["quality"]["status"] == "done"
    assert listed["quality"]["check"]["text"].startswith("Check this first: 30.0% of cells are flagged")


# -- OWNER-REQ-01, D6, BEGINNER-R4-11: the Cell types route cards ------------------------------------


def test_owner_req_01_three_route_cards_in_order_with_what_follows():
    options = _identity(_doc())["choose"]["options"]
    routes = sorted((o for o in options if o["route"]), key=lambda o: o["route"]["order"])
    assert [o["id"] for o in routes] == ["viewer", "gating", "clustering"]
    assert [o["route"]["card_title"] for o in routes] == ["Gate in the image viewer", "Gate on the data", "Cluster"]
    for o in routes:
        assert o["route"]["what"] and o["route"]["next"].startswith("Next: ")  # BEGINNER-R4-11


def test_d6_preferred_only_with_an_image_and_the_viewer_locked_without_one():
    shown = {o["id"]: o for o in _identity(_doc())["choose"]["options"]}
    assert shown["viewer"]["route"]["tag"] == "Most precise · takes longer"
    # Owner 2026-12-06: Clustering is the suggestion for first-timers, with or without an image.
    assert shown["clustering"]["recommended"] and not shown["viewer"]["recommended"]
    assert "background and signal" in shown["viewer"]["route"]["what"]
    assert "Cell types are then assigned from these gates" in shown["gating"]["route"]["what"]
    assert not any(o["route"].get("locked") for o in shown.values())
    table_only = {o["id"]: o for o in _identity(_doc(), missing=["a"])["choose"]["options"]}
    assert table_only["viewer"]["route"]["locked"] and table_only["viewer"]["route"]["tag"] == "Needs an image"
    assert "only a cell table" in table_only["viewer"]["route"]["reason"]
    assert not any("Preferred" in o["route"]["tag"] for o in table_only.values())
    # Owner 2026-12-05: gating on the data reads histograms, not the image -- open. 2026-12-06: Clustering
    # is the suggestion.
    assert not table_only["gating"]["route"].get("locked") and not table_only["gating"]["recommended"]
    assert not table_only["clustering"]["route"].get("locked") and table_only["clustering"]["recommended"]


def test_d6_choosing_a_gating_route_without_an_image_is_refused_with_the_link(monkeypatch):
    doc = _doc()
    monkeypatch.setattr(context, "has_image", lambda name: False)
    with pytest.raises(RunError) as caught:
        workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "viewer"})
    assert caught.value.code == "precondition_missing"
    assert caught.value.action["kind"] == "link_image" and caught.value.action["target"] == "a"
    workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "clustering"})
    assert doc["workflow"]["choices"]["identity"] == "clustering"
    workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "gating"})
    assert doc["workflow"]["choices"]["identity"] == "gating"
    monkeypatch.setattr(context, "has_image", lambda name: True)
    workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "viewer"})
    assert doc["workflow"]["choices"]["identity"] == "viewer"


def test_d6_images_missing_reads_the_project_record(monkeypatch):
    infos = {"img": {"image": {"src": "/x.tif"}}, "table": {"image": None}}
    monkeypatch.setattr(context, "_info", lambda name: infos[name])
    assert context.images_missing(["img", "table"]) == ["table"]


# -- OWNER-02/03: the Next block on the page -------------------------------------------------------------


def test_owner_02_03_next_is_announced_and_opens_inline_from_the_click():
    flow = _js("scimapWorkflow.js")
    open_fn = flow[flow.index("async function open(ws, stageId"):flow.index("/** Add the step of `tool`")]
    # Nothing opens over the page: no intro dialog on the way to a step.
    assert "ScimapIntro.maybe" not in open_fn and "markSeen" in open_fn
    assert "function nextBlock(" in flow and '"Open next step"' in flow
    assert "open(ws, next.id, { from: e.currentTarget })" in flow
    # It grows from the clicked box, and not at all with reduced motion.
    grow = flow[flow.index("function grow(ws, id, from)"):flow.index("function routeCards(")]
    assert "reduced()" in grow and "translate(" in grow and "scale(" in grow
    # The check line: from the view, else from the result summary.
    assert "st.check" in flow and "r.check" in flow
    assert '"Looks fine' not in flow and '"Check this first' not in flow  # the words come from the server
    assert "routeCards(ws, next," in flow  # M4 inside the Next block


def test_a_route_card_only_selects_and_continue_opens_the_step():
    """Owner, 2026-12-06: picking between routes (Gate on the data vs Clustering) never opens a step by
    itself; the card is selected and a Continue click confirms. The suggested route starts selected."""
    flow = _js("scimapWorkflow.js")
    cards = flow[flow.index("function routeCards("):flow.index("function chooseOption(")]
    click = cards[cards.index("onclick: (e) => { if (!r.locked)"):]
    assert click.startswith("onclick: (e) => { if (!r.locked) select(o, e.currentTarget); }")
    assert "ondblclick" not in cards
    assert 'button("Continue"' in cards and "onPick(chosen" in cards
    assert "go.disabled = !chosen" in cards and 'role: "radio"' in cards and "is-selected" in cards
    css = (STATIC / "scimap.css").read_text(encoding="utf-8") if "STATIC" in globals() else ""
    if css:
        assert ".sm-wf-route.is-selected" in css


def test_owner_02_a_finished_step_never_moves_on_by_itself():
    flow = _js("scimapWorkflow.js")
    assert "function advance" not in flow
    work = _js("scimapWorkspace.js")
    assert "Flow.advance" not in work and "ScimapWorkflow.advance" not in work


# -- BEGINNER-13: the last card ---------------------------------------------------------------------


def test_beginner_13_the_last_card_reads_computed_results_and_the_caveat(monkeypatch):
    results = {
        "r_k": {"groups": [{"id": "1", "pct": 70.0}, {"id": "2", "pct": 29.95}, {"id": "3", "pct": 0.05}],
                "headline": {"strong": "3 clusters", "rest": " across 100 cells."}},
        "r_c": {"headline": {"strong": "3 groups", "rest": " in 1 image, 100 cells."}},
    }
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: results.get(run_id))
    doc = _doc([_cell("p", "prepare"), _cell("c", "composition"), _cell("k", "cluster")])
    listed = [{"id": "cluster", "status": "done", "cells": ["k"]}, {"id": "composition", "status": "done", "cells": ["c"]}]
    card = workflow.final_summary(doc, WORK, listed)
    texts = [(s["kind"], s["text"]) for s in card["sentences"]]
    assert texts[0] == ("computed", "3 clusters across 100 cells.")
    assert texts[1][0] == "check" and texts[1][1].startswith("Cluster 3 holds under 0.1% of cells")
    assert texts[2] == ("computed", "3 groups in 1 image, 100 cells.")
    assert len(card["sentences"]) <= 6
    assert "describe this tissue" in card["caveat"] and "at least 3 samples" in card["caveat"]
    assert [a["label"] for a in card["actions"]] == ["Export report", "Compare groups"]  # no Make a figure (owner 2026-12-07)
    three = workflow.final_summary(doc, {**WORK, "images": ["a", "b", "c"]}, listed)
    assert "cells are not replicates" in three["caveat"]


def test_beginner_13_a_completed_guide_carries_the_card_and_the_page_draws_it(monkeypatch):
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: None)
    doc = _doc()
    doc["workflow"]["status"] = "completed"
    shown = workflow.view(doc, WORK, _bits(doc))
    assert shown["final"]["title"] == "What this analysis found"
    assert shown["images_missing"] == []
    assert "paintFinal(anchor)" in _js("scimapWorkspace.js") and "function finalCard(ws)" in _js("scimapWorkflow.js")


# -- D6: link an image and mask -----------------------------------------------------------------------


class _Importer:
    def __init__(self):
        self.calls = []

    def import_sample(self, paths, answers=None, name=None, replace=None):
        assert name == replace  # a re-import of this project, never a new one named after the image
        self.calls.append((list(paths), dict(answers or {}), replace))
        return {"name": replace}


def _linkable(monkeypatch, tmp_path):
    from plexora import api

    updates = []
    doc = {"id": "nb", "context": {"kind": "project", "projects": ["tab"]}}
    monkeypatch.setattr(data, "sync", lambda document: document)
    monkeypatch.setattr(data.store, "load", lambda nb: doc)
    monkeypatch.setattr(data, "view", lambda nb: {"rows": []})
    monkeypatch.setattr(data.ctx, "table_of", lambda name: {"has_table": True, "src": str(tmp_path / "cells.csv")})
    monkeypatch.setattr(api, "project_info", lambda name: {"roles": {"x": "X", "y": "Y", "celltype": None},
                                                           "markers": ["CD3"]})
    monkeypatch.setattr(api, "update_project", lambda name, **kw: updates.append((name, kw)))
    return updates


def test_d6_link_image_uses_the_core_reimport_and_keeps_the_column_answers(monkeypatch, tmp_path):
    updates = _linkable(monkeypatch, tmp_path)
    image, mask = tmp_path / "img.ome.tif", tmp_path / "mask.tif"
    image.write_bytes(b"x")
    mask.write_bytes(b"x")
    importer = _Importer()
    out = data.link_image("nb", "tab", str(image), str(mask), importer=importer)
    assert out["linked"] == "tab"
    paths, answers, replace = importer.calls[0]
    assert paths == [str(image), str(mask), str(tmp_path / "cells.csv")] and replace == "tab"
    assert answers == {f"mask-or-image:{mask}": "mask"}
    assert updates == [("tab", {"roles": {"x": "X", "y": "Y"}, "markers": ["CD3"]})]


def test_d6_link_image_refuses_what_it_cannot_link(monkeypatch, tmp_path):
    _linkable(monkeypatch, tmp_path)
    importer = _Importer()
    with pytest.raises(RunError, match="Choose one of this notebook's projects"):
        data.link_image("nb", "other", str(tmp_path / "img.tif"), importer=importer)
    with pytest.raises(RunError, match="Choose the image file"):
        data.link_image("nb", "tab", "", importer=importer)
    with pytest.raises(RunError, match="No such file"):
        data.link_image("nb", "tab", str(tmp_path / "missing.tif"), importer=importer)
    assert importer.calls == []


def test_d6_view_in_tissue_on_a_table_only_project_asks_for_the_image():
    work = _js("scimapWorkspace.js")
    # View in tissue, a map's share button (openMapInViewer), and Open viewer / gating: one gate, askImageFirst.
    assert work.count("window.ScimapWorkflow.linkImage(this,") == 1
    assert work.count("this.askImageFirst(") == 3
    flow = _js("scimapWorkflow.js")
    assert '"Link an image and mask"' in flow and "PlexoraPathPicker" in flow and "API().linkImage(" in flow
    assert 'kind === "link_image"' in _js("scimapError.js")
    assert '"/api/notebooks/<notebook_id>/data/image"' in (PLUGIN / "server" / "routes.py").read_text(encoding="utf-8")


# -- Gate in the image viewer: Done (owner, 2026-12-15) ---------------------------------------------------


def _some_gates(monkeypatch):
    from plexora.plugins.scimap.server import gates

    status = {"CD3": {"gated": ["a"], "missing": [], "low": 1.0, "by": "user", "status": None},
              "CD8": {"gated": [], "missing": ["a"], "low": None, "by": None, "status": None}}
    monkeypatch.setattr(gates, "marker_status", lambda doc, work=None: status)
    monkeypatch.setattr(gates, "state", lambda doc: {"CD3": ["a"]})
    monkeypatch.setattr(context, "has_image", lambda name: True)


def _statuses(doc):
    return {s["id"]: s["status"] for s in workflow.stages(doc, WORK, _bits(doc))}


def test_gating_in_the_viewer_is_done_when_the_person_says_so(monkeypatch):
    """The route has no step of the notebook to run: with one marker of two gated it stayed the current step,
    and opening it only went back to the viewer. Done (the viewer's card, the Next block's Done gating) ends
    it, and Cell types comes next, where ungated markers can take GMM gates."""
    _some_gates(monkeypatch)
    doc = _doc([_cell("p", "prepare")])
    workflow.apply(doc, {"op": "skip", "stage": "quality"})
    workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "viewer"})
    shown = _statuses(doc)
    assert shown["identity"] == "current" and shown["celltypes"] == "locked"
    workflow.apply(doc, {"op": "done", "stage": "identity"})
    shown = _statuses(doc)
    assert shown["identity"] == "done" and shown["celltypes"] == "current"
    # Undone, and another route, put it back.
    workflow.apply(doc, {"op": "undone", "stage": "identity"})
    assert _statuses(doc)["identity"] == "current"
    workflow.apply(doc, {"op": "done", "stage": "identity"})
    workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "clustering"})
    assert doc["workflow"]["done"] == [] and _statuses(doc)["identity"] == "current"
    # A route with a step of its own is never done by saying so: its step's run is.
    workflow.apply(doc, {"op": "done", "stage": "identity"})
    assert _statuses(doc)["identity"] == "current"
    with pytest.raises(RunError):
        workflow.apply(doc, {"op": "done"})


def test_gating_in_the_viewer_has_a_way_back_and_a_way_on():
    flow = _js("scimapWorkflow.js")
    block = flow[flow.index("function gatingBlock("):flow.index("/** Under the last step to do")]
    assert 'button("Done gating"' in block and '{ op: "done", stage: next.id }' in block
    assert 'ws.pickTool("gating")' in block and "made.text" in block
    assert "if (gatingRoute(next)) return" in flow
    work = _js("scimapWorkspace.js")
    assert 'if (o.tool === "gating") this.noteGating(projects, Object.assign({}, o, { project }));' in work
    leave = work[work.index("leaveReturn() {"):work.index("restoreReturn() {")]
    assert "removeItem(GATING_KEY)" in leave
    back = _js("scimapViewerReturn.js")
    assert 'kind: "gating"' in back and '"<span>Done</span>"' in back
    done = back[back.index("async function gatingDone("):]
    assert '"/workflow"' in done and 'op: "done"' in done and "removeItem(GATING_KEY)" in done
