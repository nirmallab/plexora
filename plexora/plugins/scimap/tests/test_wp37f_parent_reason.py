"""WP37f (owner D22, BIOLOGIST-R5-08): the calls labelled "(likely)" under a working, negative parent marker get
SCIMAP Pro's reason LIKELY_PARENT_NEGATIVE and the outcome likely (assignment version 10).

Plexora reads them through `hl.markerGraph.checks` ("Check these") and the label column; the labels do not change,
so the Cell types headline and its groups are as before. A Cell types run kept from version 9 is computed again.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import install, labelbasis, lineage, notebooks, results

LABEL = "ct"


def _example():
    sm = pytest.importorskip("scimappro")
    found = Path(sm.__file__).resolve().parents[1] / "tests" / "_data" / "scimapExampleData.h5ad"
    if not found.is_file():
        pytest.skip("SCIMAP Pro's example data is not in this checkout")
    if int((sm.hl.markerGraph.engine() if hasattr(sm.hl.markerGraph, "engine") else {}).get("version", 0)) < 10:
        pytest.skip("this SCIMAP Pro predates WP37f")
    from biocognia_markers import inference as I

    if "LIKELY_PARENT_NEGATIVE" not in I.REASON:
        pytest.skip("this biocognia-markers predates the reason LIKELY_PARENT_NEGATIVE")
    import anndata as ad

    return sm, I, ad.read_h5ad(found)


def _summarize(out, tmp_path, name):
    path = str(tmp_path / f"{name}.h5ad")
    out.write_h5ad(path)
    work = {"exists": True, "path": path, "images": list(out.obs["imageid"].astype(str).unique()),
            "image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid", "uns": [],
            "layers": ["X"], "raw": True, "markers": list(out.var_names), "data_mode": "imaging",
            "n_cells": int(out.n_obs), "data_id": "main",
            "columns": [{"name": LABEL, "kind": "category"}, {"name": f"{LABEL}_reason", "kind": "category"}]}
    body = results.summarize("celltypes", {"key": "tl.autoPhenotype", "label": LABEL, "inputs": {}}, path, work)
    return body, labelbasis.read(path, LABEL)


def test_biologist_r5_08_wp37f_check_these_counts_the_cells_given_the_new_reason(tmp_path, monkeypatch):
    """On SCIMAP Pro's example image: the cells moved to LIKELY_PARENT_NEGATIVE (outcome likely) are still in the
    "Check these" line, which reads the same as with a biocognia-markers that lacks the reason (suffix only); the
    labels and the Cell types groups are identical."""
    sm, I, adata = _example()
    warnings.filterwarnings("ignore")
    out = sm.tl.autoPhenotype(adata.copy(), verbose=False, progress=False, label=LABEL)
    reason = out.obs[f"{LABEL}_reason"].astype(str)
    moved = (reason == "LIKELY_PARENT_NEGATIVE").values
    assert moved.any(), "the example image has lineage-inferred calls under a negative CD45"
    assert set(out.obs.loc[moved, f"{LABEL}_outcome"].astype(str)) == {"likely"}
    assert out.obs.loc[moved, LABEL].astype(str).str.endswith(" (likely)").all()
    body, found = _summarize(out, tmp_path, "new")
    record = json.loads(out.uns[f"{LABEL}_params"]["record"])
    assert sum(r["cells"] for r in found["parentNegativeTypes"]) == record["parent_negative_likely"]["cells"]
    [line] = [x for x in body["check_these"] if "reads negative" in x["text"]]

    monkeypatch.setattr(I, "REASON", {k: v for k, v in I.REASON.items() if k != "LIKELY_PARENT_NEGATIVE"})
    stale = sm.tl.autoPhenotype(adata.copy(), verbose=False, progress=False, label=LABEL)
    monkeypatch.undo()
    assert "LIKELY_PARENT_NEGATIVE" not in set(stale.obs[f"{LABEL}_reason"].astype(str))
    assert (stale.obs[LABEL].astype(str) == out.obs[LABEL].astype(str)).all()
    bodyStale, _ = _summarize(stale, tmp_path, "stale")
    [lineStale] = [x for x in bodyStale["check_these"] if "reads negative" in x["text"]]
    assert line == lineStale
    assert body["groups"] == bodyStale["groups"] and body["headline"] == bodyStale["headline"]


def test_biologist_r5_08_wp37f_a_cell_types_run_from_the_wp37e_rules_is_computed_again(monkeypatch):
    """WP37f moved SCIMAP Pro's assignment to version 10: a Cell types run kept from WP37e's rules (version 9,
    the suffix without the reason) is not put back as "Same settings"."""
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.hl.markerGraph, "engine") or int(sm.hl.markerGraph.engine()["version"]) < 10:
        pytest.skip("this SCIMAP Pro predates WP37f")
    install.engine_version.cache_clear()
    assert int(install.engine_version()) >= 10
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    current = notebooks._identity(document, auto)
    monkeypatch.setattr(install, "engine_version", lambda: "9")
    kept = {"run_id": "r1", "status": "done", "identity": notebooks._identity(document, auto)}
    assert lineage.same_identity([kept], {"run_id": "r2", "identity": current}) == []
    monkeypatch.undo()
    install.engine_version.cache_clear()
