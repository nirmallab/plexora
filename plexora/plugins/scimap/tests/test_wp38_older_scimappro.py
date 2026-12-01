"""WP38: the notebook degrades cleanly on an older SCIMAP Pro (the installed 0.1.34).

Each test stubs a release that lacks the name or the argument: cells per mm² (`tl.cellDensity`, BIOLOGIST-10)
falls back to the ask, a dot plot's download (`pl.dotplot(pitch=)`, OWNER-01) is sized without the pitch, and
the stability check (`tl.clusterQuality(rerun=, nullRuns=)`, INTERPRETATION-R5-02) says it needs a newer
SCIMAP Pro instead of "could not recluster".
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, headlines, install, results, tools, views

pytest.importorskip("scimappro")

TONSIL = {"tonsil_LSP1": {"patient": "P01", "condition": "reactive"},
          "tonsil_LSP2": {"patient": "P02", "condition": "reactive"},
          "tonsil_LSP3": {"patient": "P03", "condition": "hyperplasia"}}


def _older(monkeypatch, *missing):
    """A SCIMAP Pro without the named features (or `(fn, param)` arguments)."""
    real_supports, real_param = install.supports, install.has_param
    monkeypatch.setattr(install, "supports", lambda f: f not in missing and real_supports(f))
    monkeypatch.setattr(install, "has_param", lambda key, name: (key, name) not in missing and real_param(key, name))


@pytest.fixture
def roles(monkeypatch):
    now = {"celltypes": "labels", "patient": "samples", "condition": "samples"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: TONSIL)
    return now


@pytest.fixture(scope="module")
def tonsil(tmp_path_factory):
    import anndata as ad

    rng = np.random.default_rng(3)
    obs = pd.concat([pd.DataFrame({"imageid": img, "patient": meta["patient"], "condition": meta["condition"],
                                   "celltypes": rng.choice(["B cell", "T cell"], 300),
                                   "X_centroid": rng.uniform(0, 1000, 300), "Y_centroid": rng.uniform(0, 1000, 300)})
                     for img, meta in TONSIL.items()]).reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "patient", "condition", "celltypes"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("wp38") / "tonsil.h5ad"
    ad.AnnData(X=np.ones((len(obs), 1), dtype="float32"), obs=obs, var=pd.DataFrame(index=["m0"])).write_h5ad(path)
    return str(path)


def _work(path):
    return {"exists": True, "path": path, "images": list(TONSIL), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["m0"], "data_mode": "imaging", "coordinate_unit": "um",
            "columns": [{"name": n, "kind": "category", "n": k}
                        for n, k in (("celltypes", 2), ("patient", 3), ("condition", 2))]}


# -- (1) tl.cellDensity -------------------------------------------------------------------------------------


def test_wp38_biologist_10_without_cell_density_a_micron_image_asks_for_a_newer_scimappro(monkeypatch, roles,
                                                                                          tonsil):
    _older(monkeypatch, "cell_density")
    monkeypatch.setattr(results, "cell_density", lambda *a, **k: pytest.fail("tl.cellDensity was called"))
    work = _work(tonsil)
    eff = tools.effective("composition", {}, work, {"cells": []}, "c1")
    assert "density" not in eff["display"]
    assert eff["display"]["density_ask"] == "Cells per mm² needs a newer SCIMAP Pro (tl.cellDensity)."
    body = results.summarize("composition", eff, tonsil, work)
    assert "density" not in body and body["notes"][0]["text"] == eff["display"]["density_ask"]
    assert "density" not in {v.id for v in views.offered("composition", views.context("composition", eff, work))}


def test_wp38_biologist_10_a_run_made_with_cell_density_opens_on_an_older_scimappro(monkeypatch, roles, tonsil):
    work = _work(tonsil)
    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: f == "cell_density" or real(f))  # the newer release
    eff = tools.effective("composition", {}, work, {"cells": []}, "c1")
    assert eff["display"]["density"] == {"microns": 1.0, "bin": 50.0}
    # The same stored run, opened where tl.cellDensity is missing: the ask, never an AttributeError.
    monkeypatch.setattr(install, "supports", real)
    _older(monkeypatch, "cell_density")
    monkeypatch.setattr(results, "cell_density", lambda *a, **k: pytest.fail("tl.cellDensity was called"))
    body = results.summarize("composition", eff, tonsil, work)
    assert "density" not in body and body["notes"][0]["text"].endswith("needs a newer SCIMAP Pro (tl.cellDensity).")
    assert "density" not in {v.id for v in views.offered("composition", views.context("composition", eff, work))}


# -- (2) pl.dotplot(pitch=) ---------------------------------------------------------------------------------


def test_wp38_owner_01_a_dot_plot_download_sets_pitch_only_when_the_dot_plot_takes_it(monkeypatch):
    spec = {"fn": "dotplot", "kwargs": {"markers": ["G0", "G1", "G2"]}, "resolved": {"order": ["a", "b"]}}
    newer = figures.export_layout(spec, {"markers": []}, {})
    _older(monkeypatch, ("pl.dotplot", "pitch"))
    older = figures.export_layout(spec, {"markers": []}, {})
    assert "pitch" not in older
    # The dot size still follows the pitch it would have had (pl.dotplot has taken maxDotSize all along).
    assert older["maxDotSize"] == newer["maxDotSize"]


# -- (3) tl.clusterQuality(rerun=, nullRuns=) ----------------------------------------------------------------


@pytest.mark.parametrize("missing", ["stability", ("tl.clusterQuality", "nullRuns")])
def test_wp38_interpretation_r5_02_stability_check_says_it_needs_a_newer_scimappro(monkeypatch, missing):
    _older(monkeypatch, missing)
    monkeypatch.setattr(results, "_stability", lambda *a: pytest.fail("tl.clusterQuality was called"))
    monkeypatch.setattr(results, "_stability_domains", lambda *a: pytest.fail("tl.clusterQuality was called"))
    found = results.stability_check("x.h5ad", {"label": "leiden_r1", "kwargs": {}}, {})
    assert found["verdict"] == "failed" and found["needs_newer"]
    assert found["text"].startswith("The stability check needs a newer SCIMAP Pro (tl.clusterQuality with rerun).")
    assert "could not recluster" not in found["text"]
    assert headlines.stability_words(found) is None
    domains = results.stability_check("x.h5ad", {"key": "sp.spatialDomains", "label": "nbh"}, {})
    assert domains["text"].endswith("The neighborhoods themselves are unchanged.")
