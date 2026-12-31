"""WP22: notebooks made before the rebuild, and what the working file holds.

(1) Legacy runs are judged once on first open: one another step wrote over
(or whose stored groups its column does not hold) Needs fixing, every other
shows "Made by an older Plexora", never plain Done, and "Re-run the notebook"
runs them. (2) An embedding, graph or layer that is gone is "no longer in
the data". (3) A summary step (no write tokens) has no Keep, refuses a new
drawing once its inputs moved, and is never named as a producer. (4) Writes
from outside Plexora are seen on open and focus, by one stat. (5) Outdating
follows data objects: a subset and the steps on it. Each test names the
finding it covers.
"""

from __future__ import annotations

import os
import time

import pytest

from plexora.plugins.scimap.server import commit, lineage, notebooks, store
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.tests.test_read_tokens import WORK, cell, run, tok, view_of
from plexora.plugins.scimap.tests.test_read_tokens import sections  # noqa: F401 -- fixture


def legacy_run(label, *, key="sp.spatialDistance", finished, source=None, outputs=None, run_id=None):
    out = {"status": "done", "run_id": run_id or f"run_{label}_{int(finished)}", "finished_at": finished,
           "effective": {"key": key, "label": label, "inputs": {"source": source} if source else {}, "kwargs": {}},
           "outputs": list(outputs or []), "lineage": dict(lineage.LEGACY)}
    return out


def _nb_71f0ffbb318d():
    """The shape of the cohort notebook of INTERPRETATION-23: two Spatial
    distance steps, made before WP05, both wrote uns['spatialDistance']; the
    first read cell types, the second (later) neighborhoods."""
    outs = ["uns:spatialDistance", "uns:spatialDistance_samples", "uns:spatialDistance_params"]
    first = cell("c_ca3a41dd", "distance", legacy_run("spatialDistance", finished=1795662301.2,
                                                      source="leiden_r0p6_annotated", outputs=outs,
                                                      run_id="run_199c52e8dd77"))
    second = cell("c_91ad14c7", "distance", legacy_run("spatialDistance", finished=1795663642.9,
                                                       source="neighborhoods", outputs=outs,
                                                       run_id="run_1c079b1a183d"))
    clus = cell("c_6b77b6df", "cluster", legacy_run("leiden_r0p6", key="tl.cluster", finished=1795662227.9,
                                                    outputs=["obs:leiden_r0p6"]))
    comp = cell("c_dc10df11", "composition", legacy_run("leiden_r0p6_annotated", key=None, finished=1795662300.2,
                                                        source="leiden_r0p6_annotated"))
    prep = cell("c_d190e8aa", "prepare", legacy_run(None, key="io.readIntensityTable", finished=1795662211.0))
    return {"cells": [prep, clus, comp, first, second]}


# -- (1) legacy runs ---------------------------------------------------------------------


def test_architecture_r5_06_interpretation_23_the_nb_71f0ffbb318d_shape_needs_fixing_not_done(sections):
    document = _nb_71f0ffbb318d()
    hit = lineage.recheck_legacy(document)
    assert hit == ["run_199c52e8dd77"]
    first = view_of(document, "c_ca3a41dd")
    # The wire: Needs fixing (outdated + derived needs_fixing), with the cause and no Keep.
    assert first["state"] == "outdated" and first["stale"]["derived"] == "needs_fixing"
    assert first["stale"]["reason"] == "Another step overwrote this result before Plexora tracked it."
    assert first["derived"]["keep"] is False
    with pytest.raises(RunError):
        notebooks._apply(document, {"op": "keep", "id": "c_ca3a41dd"})
    # The later writer, and every other legacy run: not plain Done.
    for cid in ("c_91ad14c7", "c_6b77b6df", "c_dc10df11"):
        shown = view_of(document, cid)
        assert shown["state"] == "done" and shown["derived"]["verified"] is False, cid
    # Prepare makes the data: no chip on it.
    assert view_of(document, "c_d190e8aa")["derived"] == {"state": "done", "cause": None}
    # Judged once: a second pass changes nothing.
    assert lineage.recheck_legacy(document) == []


def test_ux_r5_20_stored_groups_that_are_not_values_of_the_source_column_need_fixing(sections):
    document = _nb_71f0ffbb318d()
    document["cells"] = [c for c in document["cells"] if c["id"] != "c_91ad14c7"]  # no collision left
    stored = {"run_199c52e8dd77": {"categories": ["domain_0", "domain_1", "B cells"]}}
    held = {"leiden_r0p6_annotated": ["5", "6", "B cells", "CD4 T cells"]}
    lineage.recheck_legacy(document, stored.get, lambda _cell, column: held.get(column))
    shown = view_of(document, "c_ca3a41dd")
    assert shown["stale"]["derived"] == "needs_fixing"
    assert shown["stale"]["reason"] == lineage.OVERWRITTEN
    tag = document["cells"][-1]["run"]["lineage"]["overwritten"]
    assert tag["name"] == "leiden_r0p6_annotated" and tag["mixed"] == ["domain_0", "domain_1"]


def test_architecture_r5_06_a_legacy_run_whose_groups_match_its_column_is_only_unverified(sections):
    document = _nb_71f0ffbb318d()
    document["cells"] = [c for c in document["cells"] if c["id"] != "c_91ad14c7"]
    stored = {"run_199c52e8dd77": {"categories": ["B cells", "5"]}}
    lineage.recheck_legacy(document, stored.get, lambda _cell, column: ["5", "6", "B cells"])
    shown = view_of(document, "c_ca3a41dd")
    assert shown["state"] == "done" and shown["derived"]["verified"] is False


def test_architecture_r5_06_unverified_steps_are_what_re_run_the_notebook_adds(sections):
    document = _nb_71f0ffbb318d()
    lineage.recheck_legacy(document)
    again = [c["id"] for c in document["cells"] if notebooks._unverified(c, document)]
    # Every legacy result but Prepare and the one already Needs fixing (Run all takes that).
    assert again == ["c_6b77b6df", "c_dc10df11", "c_91ad14c7"]


# -- (2) embeddings, graphs and layers that are gone ---------------------------------------


def test_qa_r5_06_an_embedding_or_graph_that_is_gone_needs_fixing(sections):
    sections.update({"obsm:X_pca": {"stamp": "P"}, "obsp:connectivities": {"stamp": "G"},
                     "obsm:umap": {"stamp": "U"}})
    pca = cell("c_p", "pca", run(None, key="pp.pca", writes=[tok("obsm", "X_pca", "P"),
                                                            tok("obsp", "connectivities", "G")]))
    umap = cell("c_u", "umap", run("umap", key="tl.umap", reads=[tok("obsp", "connectivities", "G", "c_p")],
                                   writes=[tok("obsm", "umap", "U")]))
    umap["run"]["effective"]["kwargs"] = {"nNeighbors": 15, "minDist": 0.1}
    document = {"cells": [pca, umap]}
    assert view_of(document, "c_p", {**WORK, "obsm": ["X_pca", "umap"], "obsp": ["connectivities"]})["state"] == "done"
    # Another notebook prepared the shared file again: no embeddings, no graph.
    after = {**WORK, "obsm": [], "obsp": []}
    shown = view_of(document, "c_p", after)
    assert shown["stale"]["derived"] == "needs_fixing"
    assert shown["stale"]["reason"] == "Its result X_pca is no longer in the data."
    shown = view_of(document, "c_u", after)
    assert shown["stale"]["derived"] == "needs_fixing"
    assert shown["stale"]["reason"] == "Its result umap is no longer in the data."


def test_qa_r5_06_views_and_exports_refuse_a_result_whose_graph_is_gone(sections):
    sections.update({"obsm:X_pca": {"stamp": "P"}})
    pca = run(None, key="pp.pca", writes=[tok("obsm", "X_pca", "P"), tok("obsp", "connectivities", "G")])
    # The bridge observed the graph gone: its record stays, with no stamp.
    sections["obsp:connectivities"] = {"stamp": None, "writer": "external"}
    why = lineage.not_in_file(pca, {"cells": []})
    assert why and "connectivities is no longer in the data" in why
    sections["obsp:connectivities"] = {"stamp": "G"}
    assert lineage.not_in_file(pca, {"cells": []}) is None


# -- (3) summary steps --------------------------------------------------------------------


def _summary_doc():
    clus = cell("c_c", "cluster", run("groups", writes=[tok("obs", "groups", "g2")]))
    comp = cell("c_m", "composition", run("groups", key=None, reads=[tok("obs", "groups", "g1", "c_c")],
                                          inputs={"source": "groups"}))
    reader = cell("c_r", "distance", run("spatialDistance", key="sp.spatialDistance",
                                         reads=[tok("obs", "groups", "g1", "c_c")], inputs={"source": "groups"}))
    return {"cells": [clus, comp, reader]}


def test_architecture_r5_03_a_summary_step_whose_input_moved_has_no_keep_and_refuses_a_new_draw(sections):
    sections.update({"obs:groups": {"stamp": "g1"}})
    document = _summary_doc()
    assert lineage.keepable(document["cells"][1], document)
    assert lineage.redraw_refused(document["cells"][1], document) is None
    sections["obs:groups"] = {"stamp": "g2"}  # Clustering rerun
    shown = view_of(document, "c_m")
    assert shown["state"] == "outdated" and shown["derived"]["keep"] is False
    assert lineage.redraw_refused(document["cells"][1], document) == \
        "This view would show the new clusters: run the step again."
    with pytest.raises(RunError, match="run the step again"):
        notebooks._apply(document, {"op": "keep", "id": "c_m"})
    with pytest.raises(RunError) as refused:
        notebooks._redraw_ok(document, document["cells"][1])
    assert refused.value.detail == {"reason": "inputs_changed"}
    # A step with a stored result of its own still offers Keep.
    assert "keep" not in view_of(document, "c_r")["derived"]


def test_architecture_r5_08_qa_state_10_a_summary_step_is_never_a_producer(sections):
    sections.update({"obs:groups": {"stamp": "g2"}})
    document = _summary_doc()
    # Composition first in the notebook: before, producer() named it for "groups".
    document["cells"] = [document["cells"][1], document["cells"][0], document["cells"][2]]
    found, _run = lineage.producer(document, "groups")
    assert found["id"] == "c_c"
    assert lineage.columns_made(document["cells"][0]["run"]) == set()
    assert "c_m" not in lineage.dependents(document)
    assert lineage.label_of(document["cells"][0]["run"]) is None


# -- (4) writes from outside Plexora -------------------------------------------------------


class _FakeWorkspace:
    def __init__(self, path, found):
        self.path, self.found, self.calls = path, found, 0

    def observe(self, path=None):
        self.calls += 1
        return list(self.found)

    def read(self):
        return {}


def test_architecture_r5_05_qa_r5_05_one_stat_and_observe_only_when_the_file_moved_outside_a_commit(
        tmp_path, monkeypatch):
    data = tmp_path / "cells.h5ad"
    data.write_bytes(b"x")
    ws_json = tmp_path / "workspace.json"
    ws_json.write_text("{}")
    past = time.time() - 100
    os.utime(data, (past, past))
    fake = _FakeWorkspace(ws_json, ["obs:groups"])
    monkeypatch.setattr(commit, "_workspace_mtime", lambda ws_id, path: (fake, ws_json.stat().st_mtime_ns))
    commit._SEEN.pop(str(data), None)
    # Last written before the bridge's last commit: nothing to observe.
    assert commit.outside(data) == [] and fake.calls == 0
    # Written after it (a script): observed once, then remembered by its stat.
    later = time.time() + 100
    os.utime(data, (later, later))
    assert commit.outside(data) == ["obs:groups"] and fake.calls == 1
    assert commit.outside(data) == [] and fake.calls == 1


def test_architecture_r5_05_an_outside_change_reads_changed_outside_plexora_never_a_notebook(sections):
    sections.update({"obs:groups": {"stamp": "g2", "writer": "external", "execution_id": None}})
    clus = cell("c_c", "cluster", run("groups", writes=[tok("obs", "groups", "g1")]))
    comp = cell("c_m", "distance", run("spatialDistance", key="sp.spatialDistance",
                                       reads=[tok("obs", "groups", "g1", "c_c")], inputs={"source": "groups"}))
    document = {"cells": [clus, comp]}
    shown = view_of(document, "c_m")
    assert shown["stale"]["reason"] == "groups was changed outside Plexora."
    assert "elsewhere" not in shown["derived"]
    assert "a program outside Plexora" in view_of(document, "c_c")["stale"]["reason"]


# -- (5) outdating follows data objects ---------------------------------------------------


def _subset_doc():
    clus = cell("c_c", "cluster", run("leiden_r1", writes=[tok("obs", "leiden_r1", "L1")]))
    named = cell("c_n", "name_groups", run("leiden_r1_named", key="tl.rename",
                                           reads=[tok("obs", "leiden_r1", "L1", "c_c")],
                                           writes=[tok("obs", "leiden_r1_named", "N1")],
                                           inputs={"source": "leiden_r1"}))
    sub = cell("c_s", "subset", run(None, key="tl.subset", reads=[tok("obs", "leiden_r1_named", "N1", "c_n")],
                                    inputs={"where:leiden_r1_named": "leiden_r1_named"}))
    inner = cell("c_k", "cluster", run("leiden_sub", file="ws-2", data="d_c_s",
                                       writes=[tok("obs", "leiden_sub", "K1")]), data_id="d_c_s")
    return {"cells": [clus, named, sub, inner],
            "data": [{"id": "d_c_s", "name": "CD8 T", "kind": "subset", "cell_id": "c_s"}]}


#: Both data objects list every column the steps made.
SUB_WORK = {**WORK, "columns": [{"name": n} for n in ("leiden_r1", "leiden_r1_named", "leiden_sub")]}


def test_power_user_r5_08_a_subset_whose_condition_column_changed_outdates_the_steps_on_it(sections):
    sections.update({"obs:leiden_r1": {"stamp": "L1"}, "obs:leiden_r1_named": {"stamp": "N1"},
                     "obs:leiden_sub": {"stamp": "K1"}})
    document = _subset_doc()
    assert view_of(document, "c_k", SUB_WORK)["state"] == "done"
    sections["obs:leiden_r1_named"] = {"stamp": "N2"}  # Name groups rerun
    assert view_of(document, "c_s", SUB_WORK)["state"] == "outdated"
    shown = view_of(document, "c_k", SUB_WORK)
    assert shown["state"] == "outdated"
    assert shown["stale"]["reason"] == "The subset CD8 T is out of date: its cells may change."


def test_power_user_r5_08_qa_data_07_outdating_goes_through_the_producer_of_a_subset_condition(sections):
    sections.update({"obs:leiden_r1": {"stamp": "L1"}, "obs:leiden_r1_named": {"stamp": "N1"},
                     "obs:leiden_sub": {"stamp": "K1"}})
    document = _subset_doc()
    sections["obs:leiden_r1"] = {"stamp": "L2"}  # Clustering rerun; Name groups not yet
    assert view_of(document, "c_n", SUB_WORK)["state"] == "outdated"
    sub = view_of(document, "c_s", SUB_WORK)
    assert sub["state"] == "outdated"
    assert sub["stale"]["reason"] == "Name groups is out of date, and this subset keeps cells by its leiden_r1_named."
    assert view_of(document, "c_k", SUB_WORK)["state"] == "outdated"


# -- end to end, with the real SCIMAP Pro ---------------------------------------------------

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, _wait, client  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_two_phase_commit import API, _cells, _idle, _scramble, _setup  # noqa: E402


def test_architecture_r5_06_first_open_saves_the_verdicts_and_re_run_the_notebook_runs_them(client):
    nb, clus, comp, _v1, _path = _setup(client)
    d1 = _add(client, nb, "distance", {"source": "groups"})
    _run(client, nb, d1)
    d2 = _add(client, nb, "distance", {"source": "groups"})
    _run(client, nb, d2)
    _idle()
    # As an older Plexora left it: no lineage, one uns key for both distances.
    doc = store.load(nb)
    for c in doc["cells"]:
        c["run"]["lineage"] = dict(lineage.LEGACY)
        if c["id"] in (d1, d2):
            c["run"]["effective"]["label"] = "spatialDistance"
            c["run"]["outputs"] = ["uns:spatialDistance", "uns:spatialDistance_samples"]
    doc["schema"] = 1
    store.save(doc)

    cells = _cells(client, nb)
    assert cells[d1]["stale"]["derived"] == "needs_fixing"
    assert cells[d1]["stale"]["reason"] == lineage.OVERWRITTEN
    assert all(cells[c]["state"] == "done" and cells[c]["derived"]["verified"] is False for c in (clus, comp, d2))
    prep = next(c for c in cells.values() if c["tool"] == "prepare")
    assert prep["derived"].get("verified") is not False
    # Judged once, and saved with the notebook.
    saved = store.load(nb)
    assert all(c["run"]["lineage"].get("checked") for c in saved["cells"])
    assert saved["schema"] == store.SCHEMA_VERSION

    # "Re-run the notebook": every step but Prepare runs again.
    queued = _ok(client.post(f"{API}/{nb}/run_all", json={"unverified": True}))["queued"]
    assert len(queued) == 4 and all(q.get("job_id") and not q.get("error") for q in queued)
    for cid in (clus, comp, d1, d2):
        _wait(client, nb, cid)
    _idle()
    cells = _cells(client, nb)
    for cid in (clus, comp, d1, d2):
        assert cells[cid]["state"] == "done", cells[cid].get("stale")
        assert cells[cid]["derived"]["state"] == "done" and "verified" not in cells[cid]["derived"]


def test_architecture_r5_05_qa_r5_05_opening_or_focusing_the_page_sees_an_outside_write(client):
    nb, clus, comp, _v1, path = _setup(client)
    _ok(client.get(f"{API}/{nb}?check=1"))  # opened: nothing moved
    _scramble(path)
    # Any read of the notebook sees it, a poll included: one stat, then the file is observed.
    assert _cells(client, nb)[clus]["stale"]["derived"] == "needs_fixing"
    # The page coming back into focus says the same.
    cells = {c["id"]: c for c in _ok(client.get(f"{API}/{nb}?check=1"))["view"]["notebook"]["cells"]}
    assert cells[clus]["stale"]["derived"] == "needs_fixing"
    assert cells[clus]["stale"]["reason"] == "Its result groups was changed by a program outside Plexora."
    assert cells[comp]["state"] == "outdated"
    assert cells[comp]["stale"]["reason"] == "groups was changed outside Plexora."
    assert "elsewhere" not in cells[comp]["derived"]


def test_architecture_r5_03_r5_08_a_composition_after_a_recluster_has_no_keep_and_draws_nothing_new(client):
    nb, clus, comp, _v1, _path = _setup(client)
    step = store.load(nb)
    made = next(c for c in step["cells"] if c["id"] == comp)
    assert made["run"]["effective"]["label"] is None  # a summary makes no column
    found, _run_of = lineage.producer(step, "groups")
    assert found["id"] == clus
    _ok(client.get(f"{API}/{nb}/cells/{comp}/figures"))  # its default view, drawn while current
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 6}}]}))
    _run(client, nb, clus)
    _idle()
    shown = _cells(client, nb)[comp]
    assert shown["state"] == "outdated" and shown["derived"]["keep"] is False
    # What was drawn before is still served; anything new is refused.
    _ok(client.get(f"{API}/{nb}/cells/{comp}/figures"))
    drawn = client.post(f"{API}/{nb}/cells/{comp}/draw", json={"view": "counts", "opts": {}})
    assert drawn.status_code != 200
    assert drawn.get_json()["message"] == "This view would show the new clusters: run the step again."
    exported = client.get(f"{API}/{nb}/cells/{comp}/figures/composition.png?view=counts")
    assert exported.status_code != 200
    assert "run the step again" in exported.get_json()["message"]
    refused = client.patch(f"{API}/{nb}", json={"ops": [{"op": "keep", "id": comp}]})
    assert refused.status_code != 200
