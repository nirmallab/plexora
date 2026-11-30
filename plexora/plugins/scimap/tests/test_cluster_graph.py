"""WP24: which neighbor graph Clustering reads, and over-splitting (P0).

Clustering partitions a graph only when this notebook's PCA & neighbors step
built it on the same data; a graph the file came with is used only when asked
(Advanced), after a check, and the chip names what was read. The stability
check runs on every modality and after every clustering, and its verdict and
the over-splitting warnings go in the headline. PCA and UMAP refuse fewer than
two features. Each test names the finding it covers."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import advanced, headlines, notebooks, results, tools

MARKERS = ["CD3", "CD8", "CD20", "CD68"]


def _work(**extra):
    return {"exists": True, "markers": list(MARKERS), "columns": [], "layers": ["raw", "X", "log"],
            "images": ["a"], "n_cells": 600, **extra}


def _pca_cell(data_id=None, k=15):
    cell = {"id": "c_p", "tool": "pca", "params": {},
            "run": {"status": "done", "run_id": "r_p",
                    "effective": {"key": "pp.neighbors", "kwargs": {"nNeighbors": k},
                                  "before": [{"key": "pp.pca", "kwargs": {"layer": "scaled", "nComps": 3}}]}}}
    if data_id:
        cell["data_id"] = data_id
    return cell


def _tok(slot, name):
    return {"slot": slot, "name": name, "stamp": "s"}


# -- QA-R5-03: the graph it reads -------------------------------------------------------


def test_qa_r5_03_a_graph_the_file_came_with_is_not_partitioned_by_default():
    # An adopted file holds obsp['connectivities'], and no step of this notebook made it.
    work = _work(obsp=["connectivities"])
    eff = tools.effective("cluster", {}, work, {"cells": [], "context": {}}, "c_1")
    k = eff["kwargs"]
    assert k["useGraph"] is False and k["leidenNearestNeighbors"] == tools.CLUSTER_NEIGHBORS
    assert "graphKey" not in k and "useRep" not in k
    assert eff["graph"] == {"from": "built", "neighbors": 15, "features": 4, "layer": "log"}
    chips = tools.chips("cluster", eff, work, ran={"reads": [_tok("layers", "log")]})
    assert "On the PCA & neighbors graph" not in " ".join(chips)
    assert "4 of 4 markers" in chips and "Graph of 15 neighbors" in chips and "Matrix log" in chips


def test_qa_r5_03_rebuilds_on_the_d7_log_layer(monkeypatch):
    # D7: no log layer, raw values confirmed: SCIMAP Pro logs them first, and the graph is built on that layer.
    monkeypatch.setattr(tools, "raw_confirmed", lambda document, work: True)
    monkeypatch.setattr(tools, "logged_matrix", lambda work, chosen=None: (
        {"layer": "log"}, [{"key": "pp.transform", "kwargs": {"layer": "raw", "targetLayer": "log"}}]))
    work = _work(layers=["raw", "X"], obsp=["connectivities"])
    eff = tools.effective("cluster", {"on_log": True}, work, {"cells": [], "context": {}}, "c_1")
    assert [b["key"] for b in eff["before"]] == ["pp.transform"]
    assert eff["kwargs"]["layer"] == "log" and eff["kwargs"]["useGraph"] is False
    assert eff["graph"]["layer"] == "log"
    assert "Matrix log, logged from raw" in tools.chips("cluster", eff, work, ran={"reads": []})


def test_qa_r5_03_the_notebooks_own_graph_is_partitioned_and_named(monkeypatch):
    monkeypatch.setattr(tools, "raw_confirmed", lambda document, work: True)
    work = _work(layers=["raw", "X"], obsp=["connectivities"])
    document = {"cells": [_pca_cell()], "context": {}}
    eff = tools.effective("cluster", {"on_log": True}, work, document, "c_1")
    assert eff["kwargs"]["useGraph"] is True and eff["graph"]["from"] == "step"
    # COMPUTATIONAL-R5-09: no log layer is made for a matrix the partition does not read, and no matrix chip.
    assert not eff["before"]
    chips = tools.chips("cluster", eff, work, ran={"reads": [_tok("obsp", "connectivities")]})
    assert "On the PCA & neighbors graph (15 neighbors, 4 markers, layer scaled)" in chips
    assert not any(c.startswith("Matrix") for c in chips)


def test_qa_r5_03_a_pca_step_on_other_data_does_not_count():
    # The graph was built on a subset's file; Clustering on the main data builds its own.
    work = _work(obsp=["connectivities"])
    document = {"cells": [_pca_cell(data_id="d_subset")], "context": {}}
    eff = tools.effective("cluster", {}, work, document, "c_1")
    assert eff["kwargs"]["useGraph"] is False and eff["graph"]["from"] == "built"
    # Nor a PCA step whose graph is no longer in the file.
    gone = tools.effective("cluster", {}, _work(obsp=[]), {"cells": [_pca_cell()], "context": {}}, "c_1")
    assert gone["kwargs"]["useGraph"] is False


def _adopted(tmp_path, rows=None, isolated=0):
    import anndata
    from scipy import sparse

    rng = np.random.default_rng(0)
    n = 600
    kinds = rng.integers(0, 3, n)
    X = rng.normal(0, 1, (n, 4))
    X[np.arange(n), kinds] += 6
    adata = anndata.AnnData(X.astype("float32"), obs=pd.DataFrame({"imageid": "a"}, index=[str(i) for i in range(n)]),
                            var=pd.DataFrame(index=MARKERS))
    m = rows or n
    graph = sparse.random(m, m, density=0.02, random_state=0, format="csr")
    graph = graph + graph.T
    if isolated:
        graph = graph.tolil()
        graph[:isolated, :] = 0
        graph[:, :isolated] = 0
        graph = graph.tocsr()
        graph.eliminate_zeros()
    if m == n:
        adata.obsp["connectivities"] = graph
    path = tmp_path / "adopted.h5ad"
    adata.write_h5ad(path)
    if m != n:
        import h5py

        with h5py.File(path, "a") as f:  # a graph cut for other cells (adata[mask] without the graph)
            group = f.require_group("obsp").create_group("connectivities")
            group.attrs["encoding-type"] = "csr_matrix"
            group.attrs["encoding-version"] = "0.1.0"
            group.attrs["shape"] = np.array([m, m])
            for key in ("data", "indices", "indptr"):
                group.create_dataset(key, data=getattr(graph, key))
    return path, kinds


def test_qa_r5_03_the_files_graph_when_asked_is_checked_and_named(tmp_path):
    path, _ = _adopted(tmp_path, isolated=5)
    work = _work(obsp=["connectivities"], path=str(path))
    asked = {"advanced": {"tl.cluster": "useGraph = True"}}
    eff = tools.effective("cluster", asked, work, {"cells": [], "context": {}}, "c_1")
    assert eff["kwargs"]["useGraph"] is True
    assert eff["graph"] == {"from": "file", "rows": 600, "isolated": 5}
    chips = tools.chips("cluster", eff, work, ran={"reads": [_tok("obsp", "connectivities")]})
    assert "On the neighbor graph that came with the file, 5 cells without neighbors" in chips
    assert "On the PCA & neighbors graph" not in " ".join(chips)


def test_qa_r5_03_a_graph_made_for_other_cells_is_refused(tmp_path):
    path, _ = _adopted(tmp_path, rows=550)
    work = _work(obsp=["connectivities"], path=str(path))
    with pytest.raises(ValueError, match="550 rows for 600 cells"):
        tools.effective("cluster", {"advanced": {"tl.cluster": "useGraph = True"}}, work,
                        {"cells": [], "context": {}}, "c_1")
    with pytest.raises(ValueError, match="no neighbor graph"):
        tools.effective("cluster", {"advanced": {"tl.cluster": "useGraph = True"}}, _work(obsp=[]),
                        {"cells": [], "context": {}}, "c_1")


def test_qa_r5_03_rebuilt_clusters_follow_the_cells_not_the_foreign_graph(tmp_path):
    sm = pytest.importorskip("scimappro")
    import anndata

    path, kinds = _adopted(tmp_path)
    work = _work(obsp=["connectivities"], path=str(path), layers=["X"], raw=False)
    eff = tools.effective("cluster", {}, work, {"cells": [], "context": {}}, "c_1")
    adata = anndata.read_h5ad(path)
    sm.tl.cluster(adata, **{**eff["kwargs"], "log": False, "fitSample": None}, verbose=False)
    found = adata.obs[eff["label"]].astype(str)
    # The random graph would give hundreds of fragments; the markers give a handful of groups.
    assert found.nunique() < 20
    agree = pd.crosstab(found, kinds).max(axis=1).sum() / len(kinds)
    assert agree > 0.9


# -- POWER-USER-R2-04: useGraph in Advanced ------------------------------------------------


def test_power_user_r2_04_advanced_accepts_use_graph_when_no_field_holds_it():
    work = _work(obsp=["connectivities"])
    document = {"cells": [_pca_cell()], "context": {}}
    form = tools.effective("cluster", {}, work, document, "c_1")["kwargs"]
    assert form["useGraph"] is True
    checked = advanced.check("cluster", "tl.cluster", "useGraph = False", form)
    assert checked["ok"] and checked["params"] == {"useGraph": False}
    eff = tools.effective("cluster", {"advanced": {"tl.cluster": "useGraph = False"}}, work, document, "c_1")
    assert eff["kwargs"]["useGraph"] is False and eff["graph"]["from"] == "built"
    # A field still holds what it holds.
    assert not advanced.check("cluster", "tl.cluster", "leidenResolution = 2", form)["ok"]
    with pytest.raises(ValueError, match="ignores the chosen"):
        tools.effective("cluster", {"markers": ["CD3", "CD8"], "advanced": {"tl.cluster": "useGraph = True"}},
                        work, document, "c_1")


def test_power_user_r5_04_the_exported_call_names_the_neighbor_count():
    eff = tools.effective("cluster", {"markers": ["CD3", "CD8"]}, _work(), {"cells": [], "context": {}}, "c_1")
    assert eff["kwargs"]["leidenNearestNeighbors"] == 15 and eff["kwargs"]["useGraph"] is False
    counts = _work(data_mode="st-xenium", markers=[f"g{i}" for i in range(80)], layers=["X", "log"])
    rna = tools.effective("cluster", {}, counts, {"cells": [], "context": {}}, "c_1")
    assert rna["kwargs"]["nPcs"] == 50 and rna["kwargs"]["layer"] == "log"
    assert "Graph of 15 neighbors over 50 PCs" in tools.chips("cluster", rna, counts, ran={"reads": []})


# -- QA-R5-13: PCA and UMAP on few features ---------------------------------------------------


def test_qa_r5_13_pca_caps_components_and_refuses_one_feature():
    three = _work(markers=["CD3", "CD8", "CD20"])
    eff = tools.effective("pca", {"components": 30}, three, {"cells": [], "context": {}}, "c_p")
    pca = next(b for b in eff["before"] if b["key"] == "pp.pca")
    assert pca["kwargs"]["nComps"] == 2
    one = _work(markers=["CD8"])
    with pytest.raises(ValueError, match="PCA & neighbors needs at least 2 markers; this data has 1"):
        tools.effective("pca", {}, one, {"cells": [], "context": {}}, "c_p")
    with pytest.raises(ValueError, match="UMAP needs at least 2 markers"):
        tools.effective("umap", {}, one, {"cells": [], "context": {}}, "c_u")
    genes = _work(data_mode="st-xenium", markers=["g1", "g2", "g3", "g4", "g5"], layers=["X", "log"])
    eff = tools.effective("pca", {"components": 30}, genes, {"cells": [], "context": {}}, "c_p")
    assert next(b for b in eff["before"] if b["key"] == "pp.pca")["kwargs"]["nComps"] == 4


# -- QA-R5-08: over-splitting in the headline --------------------------------------------------


def test_qa_r5_08_over_split_clusters_warn_in_the_headline():
    groups = [{"id": str(i), "count": 300} for i in range(3)] + [{"id": f"s{i}", "count": 4} for i in range(13)]
    warned = headlines.cluster_warnings(groups, 912, 6)
    assert warned == ["13 of 16 clusters hold under 10 cells: likely over-split; try a lower resolution."]
    assert headlines.cluster_warnings(groups[:3], 900, 6) == []
    few = headlines.cluster_warnings(groups[:3], 64, 1)
    assert "Clustered on 1 marker: too few to tell cell types apart." in few
    assert "Only 64 cells: too few for stable clusters." in few
    head = headlines.with_cluster_checks({"strong": "16 clusters", "rest": " across 912 cells."}, warned,
                                         {"verdict": "unstable", "seed_ari": 0.33})
    assert head["rest"] == (" across 912 cells. Not reproducible: a reseed regroups many cells (ARI 0.33). "
                            + warned[0])


def test_qa_r5_08_three_simulated_populations_warn_in_the_summary(tmp_path):
    sm = pytest.importorskip("scimappro")
    import anndata

    rng = np.random.default_rng(1)
    n = 150
    kinds = rng.integers(0, 3, n)
    X = rng.normal(0, 1, (n, 2))
    X[kinds == 1, 0] += 5
    X[kinds == 2, 1] += 5
    adata = anndata.AnnData(X.astype("float32"), obs=pd.DataFrame({"imageid": "a"}, index=[str(i) for i in range(n)]),
                            var=pd.DataFrame(index=["CD3", "CD20"]))
    kwargs = {"method": "leiden", "leidenResolution": 3.0, "layer": None, "log": False, "useGraph": False,
              "leidenNearestNeighbors": 5, "label": "leiden_r3"}
    sm.tl.cluster(adata, **kwargs, verbose=False)
    path = tmp_path / "three.h5ad"
    adata.write_h5ad(path)
    work = {"markers": ["CD3", "CD20"], "image_column": "imageid", "images": ["a"], "columns": [], "exists": True}
    body = results.summarize("cluster", {"label": "leiden_r3", "kwargs": kwargs}, path, work)
    text = headlines.text(body["headline"])
    assert "Clustered on 2 markers: too few to tell cell types apart." in text
    assert "Only 150 cells: too few for stable clusters." in text
    assert body["warnings"]


def test_qa_r5_08_the_kept_stability_verdict_reaches_the_headline_and_the_line(monkeypatch):
    body = {"run_id": "r1", "groups": [{"id": "0", "count": 50}, {"id": "1", "count": 50}],
            "headline": {"strong": "2 clusters", "rest": " across 100 cells."}, "warnings": []}
    cell = {"id": "k", "tool": "cluster"}
    monkeypatch.setattr(notebooks, "_summary", lambda nb, cid, refresh=False: dict(body))
    monkeypatch.setattr(notebooks.store, "load", lambda nb: {"cells": [cell]})
    monkeypatch.setattr(notebooks, "work_for", lambda document, cid: {"data_mode": "imaging"})
    kept = {"r1:stability:1": {"verdict": "continuum", "separation": 0.4, "seed_ari": 0.8, "text": "t"}}
    monkeypatch.setattr(notebooks.store, "get_result", lambda nb, key: kept.get(key))
    out = notebooks.summary("nb", "k")
    assert out["headline"]["rest"].endswith("Separation is 0.4x shuffled markers: possibly a continuum or one "
                                            "population cut into pieces.")
    assert out["stability"]["verdict"] == "continuum"
    if out.get("interpretation"):
        assert "may not be distinct cell types" in out["interpretation"]["text"]


# -- INTERPRETATION-R5-02: Check stability on every modality ----------------------------------


def _cohort(tmp_path):
    """A cohort file as SCIMAP Pro's readers leave it: no raw layer, X holds the values."""
    sm = pytest.importorskip("scimappro")
    import anndata

    rng = np.random.default_rng(0)
    n = 1200
    kinds = rng.integers(0, 3, n)
    X = rng.normal(0, 1, (n, 6))
    X[np.arange(n), kinds * 2] += 6
    obs = pd.DataFrame({"imageid": rng.choice(["a", "b"], n)}, index=[str(i) for i in range(n)])
    adata = anndata.AnnData(np.exp(X).astype("float32"), obs=obs, var=pd.DataFrame(index=[f"m{i}" for i in range(6)]))
    work = {"markers": list(adata.var_names), "image_column": "imageid", "n_cells": n, "raw": False,
            "layers": ["X"], "images": ["a", "b"]}
    eff = tools.effective("cluster", {}, {**work, "exists": True, "columns": []}, {"cells": [], "context": {}}, "c")
    sm.tl.cluster(adata, **eff["kwargs"], verbose=False)
    path = tmp_path / "cohort.h5ad"
    adata.write_h5ad(path)
    return path, eff, work


def test_interpretation_r5_02_stability_runs_on_a_cohort_without_a_raw_layer(tmp_path):
    path, eff, work = _cohort(tmp_path)
    found = results.stability_check(path, eff, work)
    assert found["verdict"] != "failed" and found["n"] > 1000
    # A run stored before the step named its matrix (kwargs without layer) reads the matrix the file has.
    old = {**eff, "kwargs": {k: v for k, v in eff["kwargs"].items() if k not in ("layer", "log")}}
    assert results.stability_check(path, old, work)["verdict"] != "failed"


def test_interpretation_r5_02_stability_runs_on_sparse_counts_with_the_steps_graph(tmp_path):
    sm = pytest.importorskip("scimappro")
    import anndata
    from scipy import sparse

    rng = np.random.default_rng(0)
    n, g = 1500, 12
    kinds = rng.integers(0, 3, n)
    rate = np.ones((n, g))
    rate[np.arange(n), kinds * 4] = 30
    counts = sparse.csr_matrix(rng.poisson(rate).astype("float32"))
    obs = pd.DataFrame({"imageid": rng.choice(["a", "b"], n)}, index=[str(i) for i in range(n)])
    adata = anndata.AnnData(counts, obs=obs, var=pd.DataFrame(index=[f"g{i}" for i in range(g)]))
    adata.layers["log"] = sparse.csr_matrix(np.log1p(counts.toarray()))
    sm.pp.pca(adata, layer="log", nComps=5, verbose=False)
    sm.pp.neighbors(adata, nNeighbors=15, verbose=False)
    work = {"markers": list(adata.var_names), "image_column": "imageid", "n_cells": n, "data_mode": "st-xenium",
            "layers": ["X", "log"], "obsp": ["connectivities"], "images": ["a", "b"], "exists": True, "columns": []}
    pca = {"id": "c_p", "tool": "pca", "run": {"status": "done", "effective": {
        "kwargs": {"nNeighbors": 15}, "before": [{"key": "pp.pca", "kwargs": {"layer": "log", "nComps": 5}}]}}}
    eff = tools.effective("cluster", {}, work, {"cells": [pca], "context": {}}, "c")
    assert eff["kwargs"]["useGraph"] is True
    sm.tl.cluster(adata, **eff["kwargs"], verbose=False)
    path = tmp_path / "xenium.h5ad"
    adata.write_h5ad(path)
    found = results.stability_check(path, eff, work)
    assert found["verdict"] != "failed" and found["n"] > 1000
    # Rebuilt on the matrix (no step graph): reduced first, as the step was.
    built = tools.effective("cluster", {}, work, {"cells": [], "context": {}}, "c")
    assert built["kwargs"]["nPcs"] == 11
    assert results.stability_check(path, {**built, "label": eff["label"]}, work)["verdict"] != "failed"


def test_interpretation_r5_02_a_failed_check_is_a_plain_sentence(monkeypatch):
    def broken(path, eff, work):
        raise ValueError("Leiden on a sparse matrix (5,000 x 480) needs a reduced space. Pass nPcs=50")

    monkeypatch.setattr(results, "_stability", broken)
    found = results.stability_check("x.h5ad", {"label": "leiden_r1", "kwargs": {}}, {})
    assert found == {"verdict": "failed", "text": results.STABILITY_FAILED, "n": 0}
    assert "nPcs" not in found["text"] and "=" not in found["text"]
    assert headlines.stability_words(found) is None


# -- QA-R5-08 end to end: the check runs after every clustering ---------------------------------

from plexora.plugins.scimap.tests.test_scimap_flow import client  # noqa: E402,F401


def test_qa_r5_08_the_quick_stability_check_runs_after_each_clustering(client):  # noqa: F811
    pytest.importorskip("scimappro")
    from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _result, _run

    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    cluster = _add(client, nb, "cluster", {})
    view, step = _run(client, nb, cluster)
    # A file Prepare wrote holds no graph of this notebook: Clustering builds its own and says so.
    assert step["run"]["effective"]["kwargs"]["useGraph"] is False
    assert not any("PCA & neighbors" in c for c in step["chips"])
    kept = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}/cells/{cluster}/stability"))["stability"]
    assert kept and kept["verdict"] != "failed" and 0 < kept["n"] <= results.STABILITY_CELLS
    body = _result(client, nb, cluster)
    assert headlines.stability_words(kept) in headlines.text(body["headline"])
