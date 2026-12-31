"""Recorded reads and content-stamp tokens (proposal A2), inside the lineage seam.

A finished run stores what SCIMAP Pro reports it read and wrote, each with the
spatialbridge content stamp of that section and the step that made it. The
state of every step is derived from these on each view: Done, Out of date or
Needs fixing, with a cause. Each test names the finding it covers.
"""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import lineage, notebooks, store, tools
from plexora.plugins.scimap.server.adapter import RunError


# -- hand-built notebooks --------------------------------------------------------------


def tok(slot, name, stamp, producer=None):
    out = {"slot": slot, "name": name, "stamp": stamp}
    if producer:
        out["producer"] = producer
    return out


def run(label=None, *, reads=(), writes=(), auto=False, finished=1_700_000_000.0, file="ws-1", data="main",
        key="tl.cluster", inputs=None, status="done", recorded=True, result_of=None):
    out = {"status": status, "run_id": f"run_{label}_{finished}", "result_of": result_of or f"run_{label}_{finished}",
           "finished_at": finished, "effective": {"key": key, "label": label, "inputs": inputs or {}, "kwargs": {}}}
    if auto:
        out["auto"] = True
    out["lineage"] = ({"recorded": True, "file": file, "data": data, "reads": list(reads), "writes": list(writes)}
                      if recorded else dict(lineage.LEGACY))
    return out


def cell(cid, tool, the_run=None, **extra):
    return {"id": cid, "tool": tool, "params": {}, "run": the_run, "stale": None, **extra}


WORK = {"exists": False, "columns": [{"name": "leiden_r1"}, {"name": "leiden_r0p5"}, {"name": "ROI"},
                                     {"name": "groups"}],
        "layers": ["raw", "X", "log"], "obsm": ["X_pca"], "uns": []}


@pytest.fixture
def sections(monkeypatch):
    """The bridge workspace's sections, as a dict the test edits."""
    now = {}
    monkeypatch.setattr(lineage, "workspace_sections", lambda file: now if file else None)
    return now


def view_of(document, cid, work=WORK):
    target = next(c for c in document["cells"] if c["id"] == cid)
    return notebooks._cell_view(target, document, work, {})


# -- derived state ---------------------------------------------------------------------


def test_architect_r4_02_a_regions_auto_rerun_outdates_a_reader_and_a_reused_rerun_does_not(sections):
    sections.update({"obs:ROI": {"stamp": "s1"}})
    regions = cell("c_r", "regions", run("ROI", key="hl.syncFromViewer", writes=[tok("obs", "ROI", "s1")]))
    reader = cell("c_e", "region_enrichment",
                  run("roiEnrichment", key="sp.roiEnrichment", reads=[tok("obs", "ROI", "s1", "c_r")],
                      inputs={"roi": "ROI"}))
    document = {"cells": [regions, reader]}
    assert view_of(document, "c_e")["state"] == "done"

    # Reused (or rerun identically): a new run id, the same content stamp. Nothing is outdated.
    regions["run"] = run("ROI", key="hl.syncFromViewer", writes=[tok("obs", "ROI", "s1")], finished=1_700_000_100.0)
    assert view_of(document, "c_e")["derived"] == {"state": "done", "cause": None}

    # The viewer's regions changed: the auto rerun keeps its run id but rewrites the column.
    regions["run"] = run("ROI", key="hl.syncFromViewer", auto=True, writes=[tok("obs", "ROI", "s2")])
    sections["obs:ROI"] = {"stamp": "s2"}
    shown = view_of(document, "c_e")
    assert shown["state"] == "outdated"
    assert shown["stale"]["reason"] == "The ROIs changed in the viewer."
    assert shown["derived"]["state"] == "outdated"


def test_architecture_01_a_layer_rerun_outdates_the_steps_that_read_the_layer(sections):
    sections.update({"layers:log": {"stamp": "L1"}})
    norm = cell("c_n", "normalize", run("log", key="pp.transform", writes=[tok("layers", "log", "L1")]))
    clus = cell("c_c", "cluster", run("leiden_r1", reads=[tok("layers", "log", "L1", "c_n")],
                                      writes=[tok("obs", "leiden_r1", "C1")]))
    document = {"cells": [norm, clus]}
    assert view_of(document, "c_c")["state"] == "done"
    norm["run"] = run("log", key="pp.transform", writes=[tok("layers", "log", "L2")], finished=1_700_000_600.0)
    sections["layers:log"] = {"stamp": "L2"}
    shown = view_of(document, "c_c")
    assert shown["state"] == "outdated" and shown["stale"]["input"] == "log"
    assert shown["stale"]["reason"].startswith("Normalize was rerun at ")
    # Reverting the change clears the mark: nothing was stored.
    sections["layers:log"] = {"stamp": "L1"}
    assert view_of(document, "c_c")["state"] == "done"


def test_advqa_r4_09_a_rebuilt_graph_outdates_the_umap_that_read_it(sections):
    sections.update({"obsp:connectivities": {"stamp": "G1"}})
    pca = cell("c_p", "pca", run(None, key="pp.neighbors", writes=[tok("obsp", "connectivities", "G1")]))
    umap = cell("c_u", "umap", run("umap", key="tl.umap", reads=[tok("obsp", "connectivities", "G1", "c_p")]))
    umap["run"]["effective"]["kwargs"] = {"nNeighbors": 15, "minDist": 0.1}
    clus = cell("c_c", "cluster", run("leiden_r1", writes=[tok("obs", "leiden_r1", "C1"),
                                                          tok("obsp", "connectivities", "G2")],
                                      finished=1_700_000_900.0))
    document = {"cells": [pca, umap, clus]}
    sections["obsp:connectivities"] = {"stamp": "G2"}
    shown = view_of(document, "c_u")
    assert shown["state"] == "outdated"
    assert shown["stale"]["reason"].startswith("Clustering rewrote connectivities at ")


def test_a_comparison_says_its_spatial_step_now_writes_another_result(sections, monkeypatch):
    """An interaction rerun at another radius writes another stored result. The comparison pointed at the old one says
    so and can be switched; a step that only happens to read a shared record is left alone."""
    monkeypatch.setitem(WORK, "uns", ["interaction_r40", "interaction_r300"])
    sections.update({"uns:interaction_r40": {"stamp": "A"}, "uns:interaction_r300": {"stamp": "B"}})
    near = cell("c_i", "interaction", run("interaction_r300", writes=[tok("uns", "interaction_r300", "B")]))
    comp = cell("c_g", "compare", run("compare_result", reads=[tok("uns", "interaction_r40", "A", "c_i")],
                                      inputs={"result": "interaction_r40", "by": "arm"}))
    comp["params"] = {"what": "result", "result": "interaction_r40", "by": "arm"}
    document = {"cells": [near, comp]}
    shown = view_of(document, "c_g")
    assert shown["state"] == "outdated"
    assert shown["derived"]["switch"] == {"from": "interaction_r40", "to": "interaction_r300", "producer": "c_i"}
    notebooks._apply(document, {"op": "switch", "id": "c_g", "from": "interaction_r40", "to": "interaction_r300"})
    assert comp["params"]["result"] == "interaction_r300"

    other = cell("c_o", "composition", run("comp", key=None, reads=[tok("uns", "interaction_r40", "A", "c_i")]))
    assert view_of({"cells": [near, other]}, "c_o")["state"] == "done"


def test_advqa_r4_08_a_rerun_at_another_resolution_offers_switch_or_keep(sections):
    sections.update({"obs:leiden_r1": {"stamp": "A"}, "obs:leiden_r0p5": {"stamp": "B"}})
    clus = cell("c_c", "cluster", run("leiden_r0p5", writes=[tok("obs", "leiden_r0p5", "B")]))
    comp = cell("c_m", "composition", run("leiden_r1", key=None, reads=[tok("obs", "leiden_r1", "A", "c_c")],
                                          inputs={"source": "leiden_r1"}))
    document = {"cells": [clus, comp]}
    shown = view_of(document, "c_m")
    assert shown["state"] == "outdated"
    assert shown["stale"]["reason"] == "Clustering now writes leiden_r0p5."
    assert shown["derived"]["switch"] == {"from": "leiden_r1", "to": "leiden_r0p5", "producer": "c_c"}

    # Keep: pinned to leiden_r1, recorded as accepted tokens.
    notebooks._apply(document, {"op": "keep", "id": "c_m"})
    assert comp["accepted"]["pin:ws-1|main|obs:leiden_r1"] is True
    assert view_of(document, "c_m")["state"] == "done"

    # Switch: the step reads the new name, and says to run it.
    comp.pop("accepted")
    notebooks._apply(document, {"op": "switch", "id": "c_m", "from": "leiden_r1", "to": "leiden_r0p5"})
    assert comp["params"]["source"] == "leiden_r0p5"
    assert comp["stale"]["reason"] == "Switched to leiden_r0p5: run it to update."
    shown = view_of(document, "c_m")
    assert shown["state"] == "outdated" and "switch" not in shown["derived"]  # Run again, not Switch twice
    with pytest.raises(RunError):
        notebooks._apply(document, {"op": "switch", "id": "c_m", "from": "nothing", "to": "x"})


def test_architect_r4_03_keep_is_stored_as_accepted_tokens_and_a_later_change_still_counts(sections):
    # A step with a stored result of its own (a summary step has nothing to
    # keep, ARCHITECTURE-R5-03).
    sections.update({"obs:groups": {"stamp": "g1"}, "uns:spatialDistance": {"stamp": "d1"}})
    clus = cell("c_c", "cluster", run("groups", writes=[tok("obs", "groups", "g2")]))
    comp = cell("c_m", "distance", run("spatialDistance", key="sp.spatialDistance",
                                       reads=[tok("obs", "groups", "g1", "c_c")],
                                       writes=[tok("uns", "spatialDistance", "d1")], inputs={"source": "groups"}))
    document = {"cells": [clus, comp]}
    sections["obs:groups"] = {"stamp": "g2"}
    assert view_of(document, "c_m")["state"] == "outdated"
    notebooks._apply(document, {"op": "keep", "id": "c_m"})
    assert comp["accepted"]["ws-1|main|obs:groups"] == "g2"
    assert view_of(document, "c_m")["state"] == "done"
    sections["obs:groups"] = {"stamp": "g3"}
    assert view_of(document, "c_m")["state"] == "outdated"


def test_architect_r4_03_a_run_made_before_tokens_says_not_verified(sections):
    old = cell("c_c", "cluster", run("leiden_r1", recorded=False))
    shown = view_of({"cells": [old]}, "c_c")
    assert shown["state"] == "done"
    assert shown["derived"]["state"] == "not_verified" and shown["derived"]["verified"] is False


def test_architect_r4_02_an_input_that_is_gone_needs_fixing_and_names_its_producer(sections):
    sections.update({"obs:gone": {"stamp": "x"}})
    clus = cell("c_c", "cluster", run("gone", writes=[tok("obs", "gone", "x")]))
    comp = cell("c_m", "composition", run("gone", key=None, reads=[tok("obs", "gone", "x", "c_c")],
                                          inputs={"source": "gone"}))
    shown = view_of({"cells": [clus, comp]}, "c_m", {**WORK, "columns": [{"name": "leiden_r1"}]})
    assert shown["state"] == "outdated"
    assert shown["derived"]["state"] == "needs_fixing" and shown["derived"]["fix"] == "c_c"
    assert shown["stale"]["reason"] == "It reads gone, which is no longer in the data."


def test_qa_state_01_a_failed_rerun_is_judged_on_the_result_it_kept(sections):
    sections.update({"layers:log": {"stamp": "L2"}})
    norm = cell("c_n", "normalize", run("log", key="pp.transform", writes=[tok("layers", "log", "L2")]))
    kept = run("leiden_r1", reads=[tok("layers", "log", "L1", "c_n")])
    clus = cell("c_c", "cluster", {"status": "failed", "error": {"message": "x"}, "previous": kept})
    shown = view_of({"cells": [norm, clus]}, "c_c")
    assert shown["state"] == "failed"
    assert shown["derived"]["state"] == "outdated"


def test_architecture_r2_02_a_stored_mark_still_wins_over_matching_tokens(sections):
    sections.update({"obs:groups": {"stamp": "g1"}})
    comp = cell("c_m", "composition", run("groups", key=None, reads=[tok("obs", "groups", "g1")]),
                stale={"reason": "The data was prepared again.", "at": 1})
    shown = view_of({"cells": [comp]}, "c_m")
    assert shown["state"] == "outdated"
    assert shown["derived"] == {"state": "outdated", "cause": "The data was prepared again."}


def test_architect_r4_02_a_rerun_leaves_tracked_readers_to_their_tokens():
    """after_run stores no mark on a reader that carries tokens (derivation shows
    it, and a revert clears it); an untracked reader is marked as before."""
    clus = cell("c_c", "cluster", run("groups", writes=[tok("obs", "groups", "g2")]))
    tracked = cell("c_t", "composition", run("groups", key=None, reads=[tok("obs", "groups", "g1", "c_c")],
                                             inputs={"source": "groups"}))
    legacy = cell("c_l", "composition", run("groups", key=None, recorded=False, inputs={"source": "groups"}))
    document = {"cells": [clus, tracked, legacy]}
    previous = run("groups", finished=1_699_000_000.0)
    lineage.after_run(document, clus, clus["run"], previous, "Clustering")
    assert tracked["stale"] is None
    assert legacy["stale"]["reason"].startswith("Clustering was rerun at ")
    # A reused older version goes back through the bridge with its own stamps
    # (WP07): the tokens say it, so a reader is not marked (ARCHITECTURE-R5-04).
    legacy["stale"] = None
    lineage.after_run(document, clus, {**clus["run"], "cache": {"kind": "reused", "from": 1}}, previous, "Clustering")
    assert tracked["stale"] is None
    assert legacy["stale"]["reason"].startswith("Clustering was rerun at ")


# -- keys and identity -------------------------------------------------------------------


def test_architecture_r2_01_keys_name_the_file_the_data_and_the_slot():
    assert lineage.key("ws-1", "d_s", "obs", "leiden_r1") == "ws-1|d_s|obs:leiden_r1"
    assert lineage.key(None, None, "layers", "log") == "-|main|layers:log"
    main = cell("c_a", "cluster", run("leiden_r1"))
    sub = cell("c_b", "cluster", run("leiden_r1", data="d_s"), data_id="d_s")
    document = {"cells": [main, sub]}
    assert lineage.producer(document, "leiden_r1", "d_s")[0] is sub
    assert lineage.producer(document, "leiden_r1", "main")[0] is main
    assert lineage.producer(document, "leiden_r1", "d_other")[0] is main  # the file it was cut from
    effective = {"key": "tl.cluster", "kwargs": {}, "inputs": {"source": "leiden_r1"}}
    on_main = lineage.identity(document, effective, prepared={}, facets={})
    assert lineage.identity(document, effective, prepared={}, facets={}, data_id="main") == on_main
    assert lineage.identity(document, effective, prepared={}, facets={}, data_id="d_s") != on_main


def test_interpretation_23_two_distance_steps_write_their_own_uns_keys():
    work = {"exists": True, "columns": [{"name": "celltypes", "kind": "category", "n": 3}],
            "uns": ["spatialDistance", "spatialDistance_params"], "images": ["a"], "markers": ["CD3"]}
    first = cell("c_1", "distance", run("spatialDistance", key="sp.spatialDistance"))
    document = {"cells": [first, cell("c_2", "distance")], "context": {}}
    roles = {"celltypes": "labels"}
    original = tools.column_roles
    try:
        tools.column_roles = lambda document, work: roles
        second = tools.effective("distance", {}, work, document, "c_2")
        again = tools.effective("distance", {}, work, document, "c_1")
    finally:
        tools.column_roles = original
    # The first ran under the older rule's name: a rerun with the same settings keeps it; the second gets a
    # name of its own.
    assert second["label"] == "distance"
    assert again["label"] == "spatialDistance"  # a rerun keeps its own key
    # Both named by today's rule: still one key each.
    first = cell("c_1", "distance", run("distance", key="sp.spatialDistance"))
    document = {"cells": [first, cell("c_2", "distance")], "context": {}}
    work = {**work, "uns": ["distance", "distance_params"]}
    try:
        tools.column_roles = lambda document, work: roles
        second = tools.effective("distance", {}, work, document, "c_2")
        again = tools.effective("distance", {}, work, document, "c_1")
    finally:
        tools.column_roles = original
    assert second["label"] == "distance_2" and again["label"] == "distance"


def test_computational_03_chosen_markers_never_partition_the_stored_graph():
    work = {"exists": True, "markers": ["CD3", "CD8", "CD20"], "columns": [], "layers": ["raw", "X", "log"],
            "images": ["a"]}
    # The graph PCA & neighbors built on this data (QA-R5-03: only such a graph is partitioned).
    pca = cell("c_p", "pca", run(None, key="pp.neighbors"))
    pca["run"]["effective"]["kwargs"] = {"nNeighbors": 15}
    document = {"cells": [pca], "context": {}}
    plain = tools.effective("cluster", {}, work, document, "c_1")
    assert plain["kwargs"]["useGraph"] is True
    chosen = tools.effective("cluster", {"markers": ["CD3", "CD8"]}, work, document, "c_1")
    assert chosen["kwargs"]["useGraph"] is False and chosen["kwargs"]["subsetMarkers"] == ["CD3", "CD8"]
    layer = tools.effective("cluster", {"layer": "raw"}, work, document, "c_1")
    assert layer["kwargs"]["useGraph"] is False
    # The chip says what SCIMAP Pro reports it read, not what the form asked.
    ran = {"reads": [tok("obsp", "connectivities", "G")]}
    assert any(c.startswith("On the PCA & neighbors graph") for c in tools.chips("cluster", plain, work, ran=ran))
    assert "2 of 3 markers" in tools.chips("cluster", chosen, work, ran={"reads": [tok("layers", "log", "L")]})


def test_computational_r4_01_umap_never_rewrites_the_graph_clustering_read():
    work = {"exists": True, "markers": ["CD3", "CD8"], "columns": [], "layers": ["raw", "X", "log"], "images": ["a"]}
    pca = cell("c_p", "pca", run(None, key="pp.neighbors"))
    pca["run"]["effective"]["kwargs"] = {"nNeighbors": 15}
    document = {"cells": [pca], "context": {}}
    same = tools.effective("umap", {"neighbors": 15}, work, document, "c_u")
    assert "graphKey" not in same["kwargs"]
    other = tools.effective("umap", {"neighbors": 30}, work, document, "c_u")
    assert other["kwargs"]["graphKey"] == f"connectivities_{other['label']}"
    alone = tools.effective("umap", {}, work, {"cells": [], "context": {}}, "c_u")
    assert alone["kwargs"]["graphKey"] == f"connectivities_{alone['label']}"  # imaging, no PCA step
    matrix = tools.effective("umap", {"layer": "raw"}, work, document, "c_u")
    assert matrix["kwargs"]["useRep"] is None and matrix["kwargs"]["useGraph"] is False


# -- recording --------------------------------------------------------------------------


def test_qa_state_10_a_tool_with_no_output_key_writes_nothing(monkeypatch):
    monkeypatch.setattr(lineage, "workspace_sections", lambda file: {"obs:groups": {"stamp": "g"}})
    clus = cell("c_c", "cluster", run("groups", writes=[tok("obs", "groups", "g")]))
    comp = cell("c_m", "composition")
    document = {"cells": [clus, comp]}
    made = lineage.record(document, comp, {"key": None, "label": "groups", "inputs": {"source": "groups"}},
                          {"path": None}, [], file="ws-1")
    assert made["writes"] == []
    assert made["reads"] == [{"slot": "obs", "name": "groups", "stamp": "g", "producer": "c_c",
                              "result_of": clus["run"]["result_of"]}]


def test_comp_r4_01_record_takes_ledger_reads_and_drops_what_was_not_there(monkeypatch):
    from scimappro.catalog import dataset as _dataset

    monkeypatch.setattr(_dataset, "lineage", lambda path, label: {
        "function": "tl.umap", "readsRecorded": True,
        "reads": ["layers:log", "obsm:auto", "obsp:connectivities", "uns:scimappro"],
        "writes": [{"spec": "obsm:umap"}], "alsoWrote": [{"spec": "obsp:connectivities"}]})
    monkeypatch.setattr(lineage, "workspace_sections", lambda file: {
        "layers:log": {"stamp": "L"}, "obsp:connectivities": {"stamp": "G"}, "obsm:umap": {"stamp": "U"}})
    me = cell("c_u", "umap")
    made = lineage.record({"cells": [me]}, me, {"key": "tl.umap", "label": "umap", "inputs": {}},
                          {"path": "/x.h5ad"}, [({"key": "tl.umap", "kwargs": {}, "label": "umap"},
                                                 {"workspace": "ws-9", "written": ["obsm:umap"]})])
    assert made["source"] == "ledger" and made["file"] == "ws-9"
    assert [(t["slot"], t["name"], t["stamp"]) for t in made["reads"]] == [
        ("layers", "log", "L"), ("obsp", "connectivities", "G")]
    assert {(t["slot"], t["name"]) for t in made["writes"]} == {("obsm", "umap"), ("obsp", "connectivities")}


# -- end to end ---------------------------------------------------------------------------

pytest.importorskip("scimappro")

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, client  # noqa: E402,F401


def _cells(client, nb):
    return {c["id"]: c for c in _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]["notebook"]["cells"]}


def test_comp_r4_01_a_real_rerun_outdates_its_reader_through_the_tokens(client):
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    clus = _add(client, nb, "cluster", {"method": "kmeans", "k": 4, "label": "groups"})
    _, step = _run(client, nb, clus)
    recorded = step["run"]["lineage"]
    assert recorded["recorded"] and recorded["file"] and recorded["source"] == "ledger"
    assert any(t["slot"] == "obs" and t["name"] == "groups" and t["stamp"] for t in recorded["writes"])
    comp = _add(client, nb, "composition", {"source": "groups"})
    _, step = _run(client, nb, comp)
    assert any(t["name"] == "groups" and t["producer"] == clus for t in step["run"]["lineage"]["reads"])
    assert step["derived"]["state"] == "done"

    # The same label, other content: the reader goes out of date from its token alone.
    _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                     json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 6}}]}))
    _run(client, nb, clus)
    shown = _cells(client, nb)[comp]
    assert shown["state"] == "outdated" and shown["stale"]["reason"].startswith("Clustering was rerun at ")
    assert next(c for c in store.load(nb)["cells"] if c["id"] == comp)["stale"] is None  # derived, not stored

    # Keep as is is not offered on a summary step whose input moved: it stores
    # no result, so there is nothing to keep (ARCHITECTURE-R5-03). Run it again.
    assert shown["derived"]["keep"] is False
    refused = client.patch(f"/plugins/scimap/api/notebooks/{nb}", json={"ops": [{"op": "keep", "id": comp}]})
    assert refused.status_code == 400 and "run the step again" in refused.get_json()["message"]
    _run(client, nb, comp)
    assert _cells(client, nb)[comp]["state"] == "done"

    # A new name from the producer: Switch / Keep. Keep pins the name it read,
    # whose content did not move, so it is still allowed.
    _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                     json={"ops": [{"op": "set_params", "id": clus, "params": {"label": "groups_b"}}]}))
    _run(client, nb, clus)
    assert _cells(client, nb)[comp]["derived"]["switch"]["to"] == "groups_b"
    _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}", json={"ops": [{"op": "keep", "id": comp}]}))
    shown = _cells(client, nb)[comp]
    assert shown["state"] == "done"  # kept: pinned to groups
    _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                     json={"ops": [{"op": "set_params", "id": comp, "params": {}}]}))
    doc = store.load(nb)
    target = next(c for c in doc["cells"] if c["id"] == comp)
    target.pop("accepted", None)
    store.save(doc)
    shown = _cells(client, nb)[comp]
    assert shown["derived"]["switch"] == {"from": "groups", "to": "groups_b", "producer": clus}
