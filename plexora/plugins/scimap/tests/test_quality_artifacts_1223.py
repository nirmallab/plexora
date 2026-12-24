"""Check quality's folds and bright artifacts: SCIMAP Pro's `pp.imageQcMetrics(artifacts=True)` planned with the
stains and background channels Prepare moved into obs, and its calls as findings of the QC review."""

from __future__ import annotations

import anndata
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import install, pieces, qcfindings, qcledger, qcreview, results, tools

MARKERS = [f"M{i}" for i in range(10)]
WORK = {"markers": MARKERS, "image_column": "imageid", "images": ["a"], "raw": True, "x_logged": False, "exists": True,
        "columns": [{"name": n, "kind": "number"} for n in ("Area", "DNA1", "AF1")]}
DOC = {"cells": [{"id": "q", "tool": "quality", "params": {}}], "context": {"projects": ["a"]}}
CALL = "pp.imageQcMetrics"


@pytest.fixture
def can(monkeypatch):
    """The installed SCIMAP Pro has the artifact calls (`can(False)`: it does not)."""
    real = install.has_param

    def set_to(answer):
        monkeypatch.setattr(install, "has_param",
                            lambda key, name: answer if (key, name) == (CALL, "artifacts") else real(key, name))
    monkeypatch.setattr(install, "supports", lambda feature: True)
    set_to(True)
    return set_to


def _plan(params=None, work=None):
    before, after, checks = tools._quality_checks({"image_qc": False, "cells": False, **(params or {})},
                                                  {**WORK, **(work or {})}, DOC, "quality", "imageid",
                                                  {"xCoordinate": "X", "yCoordinate": "Y"})
    return [b for b in before if b["key"] == CALL], after, checks


def test_the_call_reads_raw_values_and_names_the_stains_kept_in_obs(can):
    (call,), after, checks = _plan()
    kwargs = call["kwargs"]
    assert kwargs["layer"] == "raw" and kwargs["artifacts"] is True and kwargs["artifactShare"] == 0.4
    assert kwargs["nuclearMarkers"] == ["DNA1"] and kwargs["xCoordinate"] == "X"
    assert [a["kwargs"]["value"] for a in after] == ["tissue fold", "bright artifact", "saturated"]
    assert checks["artifacts"] == {"column": "quality_panel", "share": 0.4}
    assert tools.quality_check_of(call, "quality") == "artifacts"
    assert {tools.quality_category(a["kwargs"]["value"]) for a in after} == {"artifacts"}
    assert "folds" in results._quality_checks_note({"checks": checks})


@pytest.mark.parametrize("strict, share", [("lenient", 0.5), ("standard", 0.4), ("strict", 0.35)])
def test_strictness_moves_the_share(can, strict, share):
    assert _plan({"strict": strict})[0][0]["kwargs"]["artifactShare"] == share


def test_when_it_cannot_run_it_says_why_or_stays_quiet(can):
    assert _plan({"artifacts": False}) == ([], [], {})
    assert _plan(work={"markers": MARKERS[:4]}) == ([], [], {})  # a small panel: nothing to judge, nothing to say
    calls, _, checks = _plan(work={"raw": False, "x_logged": True})
    assert not calls and "only logged" in checks["artifact_note"]
    can(False)
    calls, _, checks = _plan()
    assert not calls and any("newer SCIMAP Pro" in line for line in results._skipped_checks({"checks": checks}))


EFF = {"label": "quality", "kwargs": {"imageId": "imageid"},
       "checks": {"artifacts": {"column": "quality_panel", "share": 0.4}}}


def test_the_findings_count_the_calls_and_only_folds_are_suggested_out(tmp_path):
    kinds = ["none"] * 90 + ["fold"] * 6 + ["bright"] * 4
    obs = pd.DataFrame({"imageid": pd.Categorical(["a"] * 100), "quality_panel_artifact": pd.Categorical(kinds),
                        "quality_panel_brightShare": np.linspace(0, 1, 100, dtype=np.float32),
                        "quality_panel_saturated": np.r_[np.zeros(97), [1, 2, 1]].astype(np.int16)},
                       index=[f"c{i}" for i in range(100)])
    path = tmp_path / "w.h5ad"
    anndata.AnnData(np.zeros((100, 1), np.float32), obs=obs).write_h5ad(path)
    ledger = qcledger.build(path, EFF, WORK)
    found = {f["id"]: f for f in ledger["findings"]}
    assert list(found) == ["fold", "bright", "saturated"]
    counted = qcledger.impact(ledger, {})["findings"]
    assert {k: counted[k]["flagged"] for k in found} == {"fold": 6, "bright": 4, "saturated": 3}
    assert {k: f["suggest"] for k, f in found.items()} == {"fold": "exclude", "bright": "keep", "saturated": "keep"}
    assert [s["key"] for s in qcfindings.checks(ledger["findings"])] == ["artifacts"]


def test_the_cut_off_is_the_same_share_in_every_image():
    measure = qcfindings._artifacts(EFF["checks"], lambda c: True)[0]["measure"]
    cuts = qcreview._cuts(measure, None, np.zeros(4), np.array([0, 0, 1, 1]), np.array(["a", "b"]))
    assert cuts == {"a": (None, 0.4), "b": (None, 0.4)}


@pytest.mark.skipif(not install.has_param(CALL, "artifacts"), reason="this SCIMAP Pro has no artifact calls")
def test_the_planned_call_runs_as_written(can, tmp_path):
    import scimappro as sm

    rng = np.random.default_rng(0)
    side = 50
    gx, gy = (g.ravel() for g in np.meshgrid(np.arange(side), np.arange(side)))
    values = rng.lognormal(6, 0.3, (side * side, 12))
    values[rng.random(values.shape) < 0.1] *= 10
    fold = (gx < 5) & (gy < 5)
    values[fold] = 6000
    adata = anndata.AnnData(np.log1p(values[:, :10]).astype(np.float32), var=pd.DataFrame(index=MARKERS),
                            obs=pd.DataFrame({"imageid": pd.Categorical(["a"] * len(values)), "X": gx * 10.0,
                                              "Y": gy * 10.0, "DNA1": values[:, 10], "AF1": values[:, 11]},
                                             index=[f"c{i}" for i in range(len(values))]))
    adata.raw = anndata.AnnData(values[:, :10].astype(np.float32), obs=adata.obs, var=adata.var)
    (call,), _, _ = _plan()
    sm.pp.imageQcMetrics(adata, verbose=False, progress=False, **call["kwargs"])
    assert (adata.obs["quality_panel_artifact"].to_numpy()[fold] == "fold").all()
    assert (adata.obs["quality_panel_artifact"].to_numpy()[~fold] == "none").mean() > 0.99
    for spec in call["writes"]:
        kind, _, key = spec.partition(":")
        assert key in getattr(adata, kind), spec


def test_the_reviews_saved_arrays_are_never_half_written(tmp_path, monkeypatch):
    """The page asks for several things of a new review at once: a request that arrives while the arrays are being
    written finds no file or the whole one ("File is not a zip file" before)."""
    path = tmp_path / "w.h5ad"
    obs = pd.DataFrame({"imageid": pd.Categorical(["a", "a"])}, index=["1", "2"])
    anndata.AnnData(np.zeros((2, 1), np.float32), obs=obs).write_h5ad(path)
    kept, seen = {}, []
    monkeypatch.setattr(qcreview.store, "notebook_dir", lambda notebook_id: tmp_path)
    monkeypatch.setattr(qcreview.store, "get_result", lambda notebook_id, key: kept.get(key))
    monkeypatch.setattr(qcreview.store, "put_result", lambda notebook_id, key, body: kept.__setitem__(key, body))
    real, saved = np.savez_compressed, qcreview._arrays_path("nb", "r1", pieces.under_of(None))

    def watched(file, **arrays):
        seen.append(saved.exists())
        real(file, **arrays)
        seen.append(saved.exists())
    monkeypatch.setattr(np, "savez_compressed", watched)
    run = {"run_id": "r1", "effective": {"label": "quality", "kwargs": {}, "checks": {}}}
    call = ("nb", {"cells": []}, {"review": None}, run, {**WORK, "path": str(path), "mtime": 1.0})
    monkeypatch.setattr(qcreview, "_base", lambda document, work: None)
    qcreview.ledger_for(*call, arrays=True)
    assert seen == [False, False] and saved.is_file()
    assert [p.name for p in tmp_path.glob("*.npz")] == [saved.name]
    assert set(qcreview.ledger_for(*call, arrays=True)[1]) == {"masks", "codes", "last", "rows"}
