"""Cell types from gates reuses its rescaled layer when the gates have not changed (owner, 2026-12-22).

Every run read each project's gates out of the viewer (`hl.syncFromViewer`) and rescaled the raw values onto them
(`pp.rescale`, GMM for the markers left ungated), both with `recompute`, even when only a rule changed. The plan
now keys the layer on every gate in every project, the reads and the rescale as called and the GMM choices
(`gated_key`); a run whose key matches a done run's, with that run's layer still the file's (SCIMAP Pro's ledger
stamp, nothing since rewriting the raw values or the image column), skips both and names the cells on it.
"""

from __future__ import annotations

import json
import warnings

import anndata as ad
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import gates, notebooks, tools

WORK = {"markers": ["CD45", "CD3", "CD4"], "image_column": "imageid", "images": ["a", "b"], "columns": [],
        "raw": True, "x_logged": False}
ROWS = [{"name": "T cell", "pos": ["CD3"]}]


@pytest.fixture
def planning(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": m} for m in WORK["markers"]], True, "r"))
    held = {"a": {"CD3": [5.0, 9.0], "CD45": [4.0, 9.0], "CD4": [3.0, 9.0]},
            "b": {"CD3": [5.0, 9.0], "CD45": [4.0, 9.0], "CD4": [3.0, 9.0]}}
    monkeypatch.setattr(gates, "thresholds", lambda document, markers=None: json.loads(json.dumps(held)))
    return held


def _plan(params):
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    return tools.effective("celltypes", {"engine": "strict", "rules": ROWS, "states": [], **params}, WORK, doc, "c1")


def test_the_key_follows_the_gates_not_the_rules(planning):
    first = _plan({})
    assert first["gated_key"]
    # Another mode names the cells otherwise; the rescaled layer is the same.
    assert _plan({"mode": "conservative"})["gated_key"] == first["gated_key"]
    # A gate the rules do not read still moves the layer pp.rescale makes.
    planning["b"]["CD4"] = [3.5, 9.0]
    assert _plan({})["gated_key"] != first["gated_key"]


def _rescaled(path):
    """A working file with SCIMAP Pro's own rescaled layer and ledger, as a Cell types run leaves it."""
    import scimappro as sm

    rng = np.random.default_rng(0)
    n = 400
    obs = pd.DataFrame({"imageid": np.where(np.arange(n) % 2, "a", "b")}, index=[f"c{i}" for i in range(n)])
    raw = rng.lognormal(5, 1, size=(n, 3)).astype(np.float32)
    adata = ad.AnnData(X=np.log1p(raw), obs=obs, var=pd.DataFrame(index=WORK["markers"]),
                       layers={"raw": raw.copy()})
    adata.uns["gates"] = pd.DataFrame({"a": [5.0, 4.0, 3.0], "b": [5.0, 4.0, 3.0]}, index=["CD3", "CD45", "CD4"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out = sm.pp.rescale(adata, log=True, layer="raw", targetLayer=tools.GATED_LAYER, imageId="imageid",
                            randomState=0, recompute=True, verbose=False)
    (out if isinstance(out, ad.AnnData) else adata).write_h5ad(path)
    return path


def _ledger_add(path, name, products, when="2999-01-01T00:00:00+00:00"):
    import h5py
    from anndata.io import read_elem, write_elem

    with h5py.File(path, "r+") as root:
        ledger = json.loads(read_elem(root["uns/scimappro/results"]))
        ledger[name] = {"function": "pp.transform", "when": when, "products": json.dumps({"x": products}),
                        "stamps": "{}"}
        del root["uns/scimappro/results"]
        write_elem(root["uns/scimappro"], "results", json.dumps(ledger))


def test_the_layers_stamp_is_read_and_goes_stale_when_its_reads_are_rewritten(tmp_path):
    path = str(_rescaled(tmp_path / "w.h5ad"))
    stamp = notebooks._gated_stamp(path)  # noqa: SLF001
    assert stamp
    _ledger_add(path, "elsewhere", ["obs:other"])                      # a later call on something else: kept
    assert notebooks._gated_stamp(path) == stamp  # noqa: SLF001
    _ledger_add(path, "relogged", ["layer:raw"])                       # the raw values rewritten: stale
    assert notebooks._gated_stamp(path) is None  # noqa: SLF001
    assert notebooks._gated_stamp(str(tmp_path / "none.h5ad")) is None  # noqa: SLF001


class _Job:
    cancel_requested = False
    quality_check = None

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def _run(monkeypatch, effective, document, stamp="s1"):
    from plexora.plugins.scimap.server import adapter

    ran = []

    def execute(path, key, kwargs, **_kw):
        ran.append(key)
        return {"returned": [], "outputs": [], "warnings": []}

    monkeypatch.setattr(adapter, "execute", execute)
    monkeypatch.setattr(notebooks, "_gated_stamp", lambda path: stamp)
    job = _Job()
    notebooks._calls({"path": "w.h5ad"}, effective, document, "run_x", job, [])  # noqa: SLF001
    return ran, job


BEFORE = [{"key": "hl.syncFromViewer", "kwargs": {"project": "a"}}, {"key": "hl.syncFromViewer", "kwargs": {"project": "b"}},
          {"key": "pp.rescale", "kwargs": {}, "writes": ["layers:gated"]}]


def _effective():
    return {"key": "sc.phenotype", "kwargs": {}, "label": "celltypes", "before": [dict(b) for b in BEFORE],
            "gated_key": "k1"}


def test_a_first_run_reads_and_rescales_and_keeps_the_layers_stamp(monkeypatch):
    eff = _effective()
    ran, _job = _run(monkeypatch, eff, {"cells": []})
    assert ran == ["hl.syncFromViewer", "hl.syncFromViewer", "pp.rescale", "sc.phenotype"]
    assert eff["gated_stamp"] == "s1" and not eff.get("gated_reused")


def test_the_same_gates_with_the_layer_still_there_skip_the_reads_and_the_rescale(monkeypatch):
    done = {"cells": [{"id": "c1", "run": {"status": "done", "effective": {"gated_key": "k1", "gated_stamp": "s1"}}}]}
    eff = _effective()
    ran, job = _run(monkeypatch, eff, done)
    assert ran == ["sc.phenotype"]
    assert eff["gated_reused"] and eff["gated_stamp"] == "s1"
    assert any("Gates unchanged" in s for s in job.said)


@pytest.mark.parametrize("prior", [
    {"status": "done", "effective": {"gated_key": "k0", "gated_stamp": "s1"}},     # the gates moved
    {"status": "done", "effective": {"gated_key": "k1", "gated_stamp": "s0"}},     # the layer is another run's
    {"status": "failed", "effective": {"gated_key": "k1", "gated_stamp": "s1"}},   # never finished
])
def test_anything_else_reads_and_rescales_again(monkeypatch, prior):
    ran, _job = _run(monkeypatch, _effective(), {"cells": [{"id": "c1", "run": prior}]})
    assert ran[-2:] == ["pp.rescale", "sc.phenotype"] and ran.count("hl.syncFromViewer") == 2


def test_no_layer_in_the_file_rescales(monkeypatch):
    done = {"cells": [{"id": "c1", "run": {"status": "done", "effective": {"gated_key": "k1", "gated_stamp": "s1"}}}]}
    ran, _job = _run(monkeypatch, _effective(), done, stamp=None)
    assert "pp.rescale" in ran


def test_a_step_without_the_key_is_untouched(monkeypatch):
    eff = {k: v for k, v in _effective().items() if k != "gated_key"}
    done = {"cells": [{"id": "c1", "run": {"status": "done", "effective": {"gated_key": "k1", "gated_stamp": "s1"}}}]}
    ran, _job = _run(monkeypatch, eff, done)
    assert ran == ["hl.syncFromViewer", "hl.syncFromViewer", "pp.rescale", "sc.phenotype"]
    assert "gated_stamp" not in eff


