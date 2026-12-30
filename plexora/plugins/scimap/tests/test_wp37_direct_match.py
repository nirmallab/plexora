"""WP37 (owner decision D17, BIOLOGIST-R5-08): automatic cell types, a direct marker match before a "(likely)" fill.

The rule is SCIMAP Pro's (`tl.autoPhenotype`, assignment version 6). Plexora adds only the version guard: a Cell
types run's identity carries the version of the assignment rules (`hl.markerGraph.engine`), so a result an older
engine made is computed again instead of being put back as "Same settings". The step's headline and "Check these"
list read the labels as SCIMAP Pro writes them.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import install, lineage, notebooks, results

LABEL = "ct"


@pytest.fixture
def fresh_engine():
    install.engine_version.cache_clear()
    yield
    install.engine_version.cache_clear()


def test_biologist_r5_08_the_engine_version_is_read_from_scimap_pro(fresh_engine):
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.hl.markerGraph, "engine"):
        pytest.skip("this SCIMAP Pro predates the direct match")
    assert install.supports("engine")
    assert install.engine_version() == str(sm.hl.markerGraph.engine()["version"])
    assert int(install.engine_version()) >= 6


def test_biologist_r5_08_an_older_scimap_pro_gives_no_version(monkeypatch, fresh_engine):
    monkeypatch.setattr(install, "supports", lambda feature: False if feature == "engine" else True)
    assert install.engine_version() is None


def test_biologist_r5_08_cell_types_identity_carries_the_engine_version(monkeypatch):
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    other = {"key": "tl.cluster", "kwargs": {"label": "kmeans"}}
    plain = {kind: lineage.identity(document, eff, prepared=None, facets={}) for kind, eff in
             (("auto", auto), ("other", other))}

    monkeypatch.setattr(install, "engine_version", lambda: None)
    # An older SCIMAP Pro: every identity is the one it always was.
    assert notebooks._identity(document, auto) == plain["auto"]
    assert notebooks._identity(document, other) == plain["other"]

    monkeypatch.setattr(install, "engine_version", lambda: "5")
    old = notebooks._identity(document, auto)
    monkeypatch.setattr(install, "engine_version", lambda: "6")
    new = notebooks._identity(document, auto)
    # A result kept from the older rules is not the same run: it is computed again, not reused.
    assert old != new and new != plain["auto"]
    assert notebooks._identity(document, auto) == new
    # Other steps never carry it.
    assert notebooks._identity(document, other) == plain["other"]


def test_biologist_r5_08_kept_runs_from_older_rules_are_not_reused(monkeypatch):
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    monkeypatch.setattr(install, "engine_version", lambda: "5")
    kept = {"run_id": "r1", "status": "done", "identity": notebooks._identity(document, auto)}
    monkeypatch.setattr(install, "engine_version", lambda: "6")
    record = {"run_id": "r2", "identity": notebooks._identity(document, auto)}
    assert lineage.same_identity([kept], record) == []
    monkeypatch.setattr(install, "engine_version", lambda: "5")
    assert lineage.same_identity([kept], {"run_id": "r3", "identity": notebooks._identity(document, auto)}) == [kept]


def test_biologist_r5_08_wp37b_a_cell_types_run_from_the_wp37_rules_is_computed_again(monkeypatch):
    """WP37b (owner D19, D20) moved SCIMAP Pro's assignment to version 7: CD68 alone reads "Macrophage (likely)"
    again and a failed parent marker reads as unmeasured. A Cell types run kept from WP37's rules (version 6) is
    not put back as "Same settings"."""
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.hl.markerGraph, "engine"):
        pytest.skip("this SCIMAP Pro predates the direct match")
    if int(sm.hl.markerGraph.engine()["version"]) < 7:
        pytest.skip("this SCIMAP Pro predates WP37b")
    install.engine_version.cache_clear()
    assert int(install.engine_version()) >= 7
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    current = notebooks._identity(document, auto)
    monkeypatch.setattr(install, "engine_version", lambda: "6")
    kept = {"run_id": "r1", "status": "done", "identity": notebooks._identity(document, auto)}
    assert lineage.same_identity([kept], {"run_id": "r2", "identity": current}) == []


def test_biologist_r5_08_wp37c_a_run_made_with_the_direct_match_off_is_computed_again_once_it_is_on(monkeypatch):
    """plexora-2a (WP37c): on a machine whose marker graph is too old for the direct match, SCIMAP Pro runs Cell
    types with it off (`engine()["off"]`). That result is not put back as "Same settings" once biocognia-markers
    is updated; every other identity is unchanged."""
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    other = {"key": "tl.cluster", "kwargs": {"label": "kmeans"}}
    monkeypatch.setattr(install, "engine_version", lambda: "7")
    monkeypatch.setattr(install, "engine_rules_off", lambda: ())
    current, cluster = notebooks._identity(document, auto), notebooks._identity(document, other)
    monkeypatch.setattr(install, "engine_rules_off", lambda: ("direct_match",))
    stale = notebooks._identity(document, auto)
    assert stale != current
    assert notebooks._identity(document, other) == cluster
    kept = {"run_id": "r1", "status": "done", "identity": stale}
    assert lineage.same_identity([kept], {"run_id": "r2", "identity": current}) == []


def test_biologist_r5_08_wp37c_engine_rules_off_reads_scimap_pro(monkeypatch):
    monkeypatch.setattr(install, "_engine", lambda: {"version": "7", "rules": ["direct_match"], "off": ["direct_match"]})
    install.engine_rules_off.cache_clear()
    try:
        assert install.engine_rules_off() == ("direct_match",)
        install.engine_rules_off.cache_clear()
        monkeypatch.setattr(install, "_engine", lambda: {"version": "6", "rules": ["direct_match"]})  # no "off"
        assert install.engine_rules_off() == ()
        install.engine_rules_off.cache_clear()
        monkeypatch.setattr(install, "_engine", lambda: None)  # an older SCIMAP Pro
        assert install.engine_rules_off() == ()
    finally:
        install.engine_rules_off.cache_clear()


def test_biologist_r5_08_the_cell_types_headline_and_check_these_read_the_new_labels(tmp_path):
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.hl.markerGraph, "engine"):
        pytest.skip("this SCIMAP Pro predates the direct match")
    found = Path(sm.__file__).resolve().parents[1] / "tests" / "_data" / "scimapExampleData.h5ad"
    if not found.is_file():
        pytest.skip("SCIMAP Pro's example data is not in this checkout")
    import anndata as ad

    warnings.filterwarnings("ignore")
    out = sm.sc.phenotype(ad.read_h5ad(found), verbose=False, progress=False, label=LABEL)
    path = str(tmp_path / "labelled.h5ad")
    out.write_h5ad(path)
    work = {"exists": True, "path": path, "images": list(out.obs["imageid"].astype(str).unique()),
            "image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid", "uns": [],
            "layers": ["X", "log"], "raw": True, "markers": list(out.var_names), "data_mode": "imaging",
            "n_cells": int(out.n_obs), "data_id": "main", "columns": [{"name": LABEL, "kind": "category"}]}
    body = results.summarize("celltypes", {"key": "tl.autoPhenotype", "label": LABEL, "inputs": {}}, path, work)
    groups = {g["id"]: g["count"] for g in body["groups"]}
    # SMA alone is a Smooth muscle cell, named plainly (it was "Smooth muscle cell (likely)" by rank).
    alone = (out.obs[f"{LABEL}_rationale"].astype(str).str.startswith("SMA+ →")).values
    assert alone.sum() > 400
    assert set(out.obs.loc[alone, LABEL].astype(str)) == {"Smooth muscle cell"}
    assert groups["Smooth muscle cell"] == int((out.obs[LABEL].astype(str) == "Smooth muscle cell").sum())
    named = [g for g in groups if g != "Unknown"]    # the cells with no type are not a type
    assert body["headline"]["strong"] == f"{len(named)} cell types"
    # The "(likely)" types with no own marker on the panel are the ones SCIMAP Pro still writes.
    lone = next(line["text"] for line in body["check_these"] if "none of" in line["text"])
    assert "Smooth muscle" not in lone and "Fibroblast" not in lone


def test_biologist_r5_08_wp37d_a_cell_types_run_from_the_wp37c_rules_is_computed_again(monkeypatch):
    """WP37d (owner D21, and the failed-parent rule's signal test) moved SCIMAP Pro's assignment to version 8: a
    direct match whose parent marker reads negative shows "(likely)" (CD138 alone with a working CD45 is "Plasma
    cell (likely)"). A Cell types run kept from WP37c's rules (version 7) is not put back as "Same settings"."""
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.hl.markerGraph, "engine"):
        pytest.skip("this SCIMAP Pro predates the direct match")
    info = sm.hl.markerGraph.engine()
    if int(info["version"]) < 8:
        pytest.skip("this SCIMAP Pro predates WP37d")
    assert "parent_negative_likely" in info["rules"]
    install.engine_version.cache_clear()
    assert int(install.engine_version()) >= 8
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    current = notebooks._identity(document, auto)
    monkeypatch.setattr(install, "engine_version", lambda: "7")
    kept = {"run_id": "r1", "status": "done", "identity": notebooks._identity(document, auto)}
    assert lineage.same_identity([kept], {"run_id": "r2", "identity": current}) == []
