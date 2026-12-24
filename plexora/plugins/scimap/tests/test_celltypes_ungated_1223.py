"""Cell types from gates with images nobody has gated (2026-12-23).

Automatic with GMM gates and no gate set by hand failed with "The viewer had nothing to bring back for gates";
so did gating one image of a dataset and leaving the rest to GMM, since each project is read on its own. The
reads now take that answer as empty. A gate removed in the viewer stayed in the working file (SCIMAP Pro's sync
never takes one out) and went on naming cells where the page said GMM fits it: it is passed on blank.
"""

from __future__ import annotations

import warnings

import anndata as ad
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import adapter, gates, gatestep, notebooks, phenostep, tools

WORK = {"markers": ["CD45", "CD3", "CD4"], "image_column": "imageid", "images": ["a", "b"], "columns": [],
        "raw": True, "x_logged": False}
EMPTY = "The viewer had nothing to bring back for gates."


@pytest.fixture
def planned(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    stored = {"a": ([{"channel": "CD3"}], True, "ra"), "b": ([], True, "rb")}
    monkeypatch.setattr(gates, "_rows_of", lambda project: stored[project])
    monkeypatch.setattr(gates, "thresholds", lambda document, markers=None: {})
    monkeypatch.setattr(phenostep, "auto_reads", lambda work, p: ["CD3", "CD4"])
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    return doc, tools.effective("celltypes", {"engine": "strict", "route": "auto", "ungated": "gmm"}, WORK, doc, "c1")


class _Job:
    cancel_requested = False
    quality_check = None

    def say(self, text):
        pass


def _file(path, provenance=True):
    n = 60
    obs = pd.DataFrame({"imageid": np.where(np.arange(n) % 2, "a", "b")}, index=[f"c{i}" for i in range(n)])
    raw = np.random.default_rng(0).lognormal(5, 1, size=(n, 3)).astype(np.float32)
    adata = ad.AnnData(X=np.log1p(raw), obs=obs, var=pd.DataFrame(index=WORK["markers"]), layers={"raw": raw})
    adata.uns["gates"] = pd.DataFrame({"a": [5.0, 4.0, 3.0], "b": [5.1, 4.1, 3.1]}, index=["CD45", "CD3", "CD4"])
    if provenance:
        adata.uns["gates_provenance"] = pd.DataFrame(
            {"marker": ["CD3", "CD45"], "image_id": ["a", "b"], "value": [4.0, 5.1]}, index=["a:CD3", "b:CD45"])
    adata.write_h5ad(path)
    return str(path)


def test_an_image_with_no_gates_is_left_to_gmm(planned, monkeypatch, tmp_path):
    doc, eff = planned
    ran = []

    def execute(path, key, kwargs, **_kw):
        ran.append((key, kwargs.get("project")))
        if key == "hl.syncFromViewer" and kwargs["project"] == "b":
            raise ValueError(EMPTY)
        return {"returned": [], "outputs": [], "warnings": []}

    monkeypatch.setattr(adapter, "execute", execute)
    monkeypatch.setattr(notebooks, "_gated_stamp", lambda path: "s")
    notebooks._calls({"path": _file(tmp_path / "w.h5ad")}, eff, doc, "r", _Job(), [])  # noqa: SLF001
    assert [k for k, _p in ran] == ["hl.syncFromViewer", "hl.syncFromViewer", "pp.rescale", "sc.phenotype"]


def test_another_refusal_still_stops_the_run(planned, monkeypatch, tmp_path):
    doc, eff = planned

    def execute(path, key, kwargs, **_kw):
        raise ValueError(EMPTY[:-1] + ": gates for 'b': these values were rescaled.")

    monkeypatch.setattr(adapter, "execute", execute)
    with pytest.raises(ValueError, match="rescaled"):
        notebooks._calls({"path": _file(tmp_path / "w.h5ad")}, eff, doc, "r", _Job(), [])  # noqa: SLF001


def test_a_gate_removed_in_the_viewer_is_passed_on_blank(tmp_path):
    path = _file(tmp_path / "w.h5ad")
    # The viewer still holds CD3 in a; it no longer holds CD45 in b. CD4 was fitted, never the viewer's.
    held = gatestep.without_removed(path, {"CD45": ["a", "b"], "CD4": ["a", "b"], "CD3": ["b"]})
    table = adapter.as_frame(held).set_index("markers")
    assert np.isnan(table.loc["CD45", "b"])
    assert table.loc["CD45", "a"] == 5.0 and table.loc["CD3", "a"] == 4.0 and table.loc["CD4", "b"] == 3.1
    assert gatestep.without_removed(path, {"CD4": ["a", "b"]}) is None
    assert gatestep.without_removed(_file(tmp_path / "n.h5ad", provenance=False), {"CD45": ["b"]}) is None


def test_scimap_pro_fits_the_blank_gate_and_keeps_the_others(tmp_path):
    import scimappro as sm

    path = _file(tmp_path / "w.h5ad")
    held = adapter.as_frame(gatestep.without_removed(path, {"CD45": ["b"]}))
    data = ad.read_h5ad(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out = sm.pp.rescale(data, gate=held, log=True, layer="raw", targetLayer="gated", imageId="imageid",
                            randomState=0, recompute=True, verbose=False)
    table = (out if isinstance(out, ad.AnnData) else data).uns["gates"]
    table = table.set_index("markers") if "markers" in table.columns else table
    assert float(table.loc["CD45", "a"]) == 5.0 and float(table.loc["CD3", "b"]) == 4.1
    assert np.isfinite(float(table.loc["CD45", "b"])) and float(table.loc["CD45", "b"]) != 5.1


def test_a_cell_types_papers_are_the_ones_behind_its_markers_here():
    found = phenostep.papers(["CD45", "CD3e", "CD4", "FOXP3", "SOX10", "MART1", "PD1", "TIM3", "CD8a"], "melanoma")
    if not found:
        pytest.skip("this SCIMAP Pro has no marker graph to read")
    treg = found["Treg"]
    assert treg["n"] >= 1 and any("FOXP3" in title for title, _year, _link in treg["top"])
    for listed in found.values():
        assert len(listed["top"]) <= phenostep.PAPERS_SHOWN and listed["n"] >= len(listed["top"])
        for title, _year, link in listed["top"]:
            assert "<sup" not in title and "&lt;" not in title
            assert link.startswith(("https://pubmed.ncbi.nlm.nih.gov/", "https://pmc.ncbi.nlm.nih.gov/"))


def test_the_gate_step_opens_on_an_image_with_a_picture(monkeypatch):
    """With only Sample_5's image linked, "Gate on the image" asked for Sample_1's (2026-12-23)."""
    import contextlib
    import json
    import re
    import shutil
    import subprocess
    from pathlib import Path

    from plexora.plugins.scimap.server import context

    listed = [{"name": "Sample_1", "project": "p1"}, {"name": "Sample_5", "project": "p5"}]
    work = {"path": "unused.h5ad", "markers": ["CD3"], "layers": ["raw"], "images": ["Sample_1", "Sample_5"],
            "image_column": "imageid"}
    monkeypatch.setattr(notebooks, "_embedding_work", lambda nb, *_a: ({"cells": []}, dict(work)))
    monkeypatch.setattr(notebooks, "_reading", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(gatestep, "_images", lambda d, w: listed)
    monkeypatch.setattr(gatestep, "_viewer_state", lambda project: {"status": {}, "revision": "r1"})
    monkeypatch.setattr(gatestep, "_copy", lambda path, *a: None)
    monkeypatch.setattr(gatestep, "_stored", lambda *a: ({}, ""))
    monkeypatch.setattr(context, "has_image", lambda project: project == "p5")
    sent = gatestep.setup("nb")["images"]
    assert [i["picture"] for i in sent] == [False, True]

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    source = (Path(__file__).resolve().parents[1] / "static" / "scimapGate.js").read_text(encoding="utf-8")
    first = re.search(r"    function firstOf\(list\) \{.*?\n    \}\n", source, re.S).group(0)
    said = subprocess.run([node, "-e", first + f"console.log(JSON.stringify([firstOf({json.dumps(sent)}), "
                           f"firstOf({json.dumps(sent[:1])}), firstOf([])]))"], capture_output=True, text=True, check=True)
    assert json.loads(said.stdout) == [["Sample_5"], ["Sample_1"], []]


def test_likely_calls_counted_as_their_type_is_another_run(planned):
    """"Combine with their types" and the builder's "Merge likely calls into their type" send an empty word. It
    was dropped with the empty fields, so the same call was planned and the old result handed back."""
    doc, before = planned
    params = {"engine": "strict", "route": "auto", "ungated": "gmm"}
    merged = tools.effective("celltypes", {**params, "likely": ""}, WORK, doc, "c1")
    assert "likely" not in before["kwargs"]
    assert "likely" in merged["kwargs"] and merged["kwargs"]["likely"] is None
    assert merged["kwargs"] != before["kwargs"]
    assert "likely" not in tools.effective("celltypes", {**params, "likely": None}, WORK, doc, "c1")["kwargs"]
