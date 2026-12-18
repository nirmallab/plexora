"""The onboarding audit's open issues, carried out (2026-12-18).

A table without positions is prepared for expression-only steps, the spatial steps off (owner). Tables on
different scales, AnnData among them, are not joined until log1p is chosen, and then only the raw ones are
logged. A marker with one value in every cell is named on the data card and can be left out. The stains
Prepare sets aside are recorded. A SpatialData table's region key is not an image column. An AnnData's cell
count comes from its matrix. Cell IDs that repeat offer the column that splits them as the image column.
"""

from __future__ import annotations

import anndata as ad
import h5py
import numpy as np
import pandas as pd
import pytest
import scipy.sparse as sparse

from plexora.plugins.scimap.server import context as ctx
from plexora.plugins.scimap.server import data, datacard, export, modes, working
from plexora.plugins.scimap.tests.test_crc_flow import _ok, _run
from plexora.plugins.scimap.tests.test_start_tables import client  # noqa: F401 -- the fixture

API = "/plugins/scimap/api"


# -- no positions ---------------------------------------------------------------------------------------------


def test_only_half_a_position_pair_is_missing():
    assert working.half_position({"x": None, "y": None}) == []
    assert working.half_position({"x": "X", "y": None}) == ["y"]
    assert working.half_position({"x": "X", "y": "Y"}) == []
    assert working.no_positions({"type": "csv", "roles": {}})
    assert not working.no_positions({"type": "csv", "roles": {"x": "X"}})
    assert not working.no_positions({"type": "anndata", "roles": {}, "coordinates": {"source": "obsm"}})


def test_without_positions_every_tool_that_reads_them_is_off():
    placed = {"columns": [{"name": n} for n in ("X_centroid", "Y_centroid", "imageid")]}
    unplaced = {"columns": [{"name": "imageid"}], "positions": False}  # as Prepare records it (working._placed)
    assert modes.hidden({}, unplaced) - modes.hidden({}, placed) == modes.NEEDS_POSITIONS - modes.COUNTS_ONLY
    assert modes.NEEDS_POSITIONS <= modes.hidden({}, unplaced)
    # A record that does not say so hides nothing for want of positions.
    assert modes.hidden({}, {"columns": [{"name": "imageid"}]}) == modes.hidden({}, placed)
    assert working._placed({"columns": [{"name": "imageid"}]})["positions"] is False
    assert "positions" not in working._placed(dict(placed))


def _no_xy(path, n=300):
    rng = np.random.default_rng(1)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), **{m: rng.lognormal(6, 0.6, n) for m in ("CD3", "CD8a", "PanCK")},
                          "Area": rng.integers(50, 300, n)})
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


def test_a_table_without_positions_is_prepared_and_its_card_says_spatial_steps_are_off(client, tmp_path):
    made = _ok(client.post(f"{API}/tables", json={"path": str(_no_xy(tmp_path / "t" / "noxy.csv"))}))
    nb = made["notebook_id"]
    setup = _ok(client.get(f"{API}/notebooks/{nb}/data"))["data"]
    row = setup["rows"][0]
    assert row["missing"] == [] and row["no_positions"] and row["status"] == "No positions: expression only"
    assert not setup["problems"]
    prepare = made["view"]["notebook"]["cells"][0]["id"]
    _ok(client.patch(f"{API}/notebooks/{nb}", json={"ops": [{"op": "set_results_dir", "path": str(tmp_path / "out")}]}))
    view, _ = _run(client, nb, prepare)
    rows = {r["key"]: r for r in view["data_card"]["rows"]}
    assert rows["positions"]["value"] == "none" and rows["positions"]["note"] == datacard.NO_POSITIONS
    assert "action" not in rows["positions"] and "pieces" not in rows
    listed = {t["id"] for c in view["catalog"] for t in c["tools"]}
    assert not listed & modes.NEEDS_POSITIONS
    assert {"cluster", "umap", "expression"} <= listed


# -- tables on different scales --------------------------------------------------------------------------------


def test_logged_beside_raw_tables_is_a_problem_naming_the_logged_ones():
    rows = [{"type": "anndata", "file": "b.h5ad", "values": "logged"},
            {"type": "anndata", "file": "a.h5ad", "values": "raw"},
            {"type": "csv", "file": "c.csv", "values": "raw"}]
    said = working.mixed_scales(rows)
    assert said.startswith("b.h5ad holds logged values, 2 other tables raw ones")
    assert working.mixed_scales(rows[1:]) is None
    # An AnnData whose values cannot be told is not counted.
    assert working.mixed_scales([{**rows[0], "values": "unclear"}, rows[1]]) is None


@pytest.mark.parametrize("make", [np.asarray, sparse.csr_matrix])
def test_on_the_log_scale_raw_is_logged_and_logged_gets_its_intensities_back(make):
    values = np.array([[0.0, 9.0], [99.0, 3.0]], dtype=np.float32)
    raw = ad.AnnData(X=make(values))
    working._on_log_scale(raw, "raw")
    dense = lambda m: m.toarray() if hasattr(m, "toarray") else np.asarray(m)  # noqa: E731
    assert np.allclose(dense(raw.X), np.log1p(values)) and np.allclose(dense(raw.raw.X), values)
    assert np.allclose(dense(raw.layers["log"]), np.log1p(values))
    logged = ad.AnnData(X=make(np.log1p(values)))
    working._on_log_scale(logged, "logged")
    assert np.allclose(dense(logged.X), np.log1p(values)) and np.allclose(dense(logged.raw.X), values, atol=1e-3)
    scaled = ad.AnnData(X=make(values - 5))
    working._on_log_scale(scaled, "scaled")
    assert scaled.raw is None


def test_an_anndatas_values_are_read_from_its_first_rows(tmp_path):
    rng = np.random.default_rng(2)
    intensities = rng.lognormal(6, 0.8, (500, 6)).astype(np.float32)
    ad.AnnData(X=intensities).write_h5ad(tmp_path / "raw.h5ad")
    ad.AnnData(X=sparse.csr_matrix(np.log1p(intensities))).write_h5ad(tmp_path / "logged.h5ad")
    assert ctx._anndata_values(str(tmp_path / "raw.h5ad")) == "raw"
    assert ctx._anndata_values(str(tmp_path / "logged.h5ad")) == "logged"
    assert ctx._anndata_values(str(tmp_path / "store.zarr")) is None


def test_a_logged_table_joined_with_raw_ones_says_so_in_the_script():
    calls = [{"function": "io.readIntensityTable", "file": f, "kwargs": {"log": log}, **extra}
             for f, log, extra in (("a.csv", True, {}), ("b.csv", False, {"on_log_scale": "logged"}))]
    lines = export._call_lines({"tool": "prepare"}, {"working": {"calls": calls}}, {})
    at = next(i for i, line in enumerate(lines) if "b.csv" in line)
    assert "np.expm1(parts[-1].X)" in lines[at + 2] and 'layers["log"]' in lines[at + 3]


# -- markers with one value; stains set aside --------------------------------------------------------------------


def test_a_marker_with_one_value_in_every_cell_is_found():
    X = np.array([[0.0, 1.0, 5.0], [0.0, 2.0, 5.0], [0.0, 3.0, 5.0]])
    adata = ad.AnnData(X=X)
    adata.var_names = ["CD20", "CD3", "flat"]
    assert working.constant_markers(adata) == ["CD20", "flat"]
    assert working.constant_markers(ad.AnnData(X=sparse.csr_matrix(X), var=adata.var)) == ["CD20", "flat"]


def test_the_script_leaves_out_the_markers_left_out_from_the_card():
    run = {"working": {"calls": [{"function": "io.readIntensityTable", "file": "a.csv", "kwargs": {}}],
                       "markers_left_out": ["CD20"]}}
    lines = export._call_lines({"tool": "prepare"}, run, {})
    assert "adata = sm.pp.dropFeatures(adata, dropMarkers=['CD20'])" in lines


def test_names_in_a_run():
    assert datacard._names_run(["CD20"]) == "CD20"
    assert datacard._names_run(["CD20", "CD4"]) == "CD20 and CD4"
    assert datacard._names_run(list("abcde")) == "a, b, c and 2 more"


# -- cell counts and image columns ------------------------------------------------------------------------------


def test_an_anndatas_cell_count_comes_from_its_matrix(tmp_path):
    adata = ad.AnnData(X=np.ones((7, 2), dtype=np.float32))
    adata.obs_names = [f"cell{i}" for i in range(7)]
    adata.write_h5ad(tmp_path / "t.h5ad")
    with h5py.File(tmp_path / "t.h5ad", "r") as root:
        assert root["X"].shape[0] == 7
    assert data.cells_in({"type": "anndata", "src": str(tmp_path / "t.h5ad")}) == 7


def test_repeating_cell_ids_offer_the_column_that_splits_them(tmp_path):
    n = 50
    frame = pd.concat([pd.DataFrame({"CellID": np.arange(1, n + 1), "CD3": np.ones(n), "Patient_core": core,
                                     "batch": "B1"}) for core in ("P1_c3", "P2_c7")])
    path = tmp_path / "cores.csv"
    frame.to_csv(path, index=False)
    info = {"type": "csv", "src": str(path), "roles": {"cell_id": "CellID"}, "markers": ["CD3"]}
    assert data.image_column_offer(info) == "Patient_core"
    frame.assign(CellID=np.arange(2 * n)).to_csv(path, index=False)
    assert data.image_column_offer(info) is None  # unique IDs: nothing to split
