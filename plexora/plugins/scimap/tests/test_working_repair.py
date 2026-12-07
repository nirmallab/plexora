"""A working file whose obs lists a column SCIMAP Pro was still writing.

With anndata 0.14, SCIMAP Pro up to 0.1.36 left `<name>.scimappro-writing` in
obs' `column-order` on every new column, and anndata then refuses the whole
file: the notebook's Data view and every later step failed on it. Plexora
asks SCIMAP Pro to repair the file before it describes or reads it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

h5py = pytest.importorskip("h5py")
ad = pytest.importorskip("anndata")
_h5ad = pytest.importorskip("scimappro._store._h5ad")
if not hasattr(_h5ad, "repairStaging"):  # pragma: no cover
    pytest.skip("this SCIMAP Pro cannot repair a scratch column", allow_module_level=True)


def _damaged(path):
    adata = ad.AnnData(np.ones((30, 2), dtype="float32"),
                       obs=pd.DataFrame({"imageid": ["a"] * 30}, index=[f"c{i}" for i in range(30)]))
    adata.write_h5ad(path)
    with h5py.File(path, "r+") as handle:
        handle["obs"].attrs["column-order"] = np.asarray(["imageid", "q.scimappro-writing"], dtype=object)
    return str(path)


def test_describe_and_obs_columns_repair_a_scratch_column(tmp_path):
    from plexora.plugins.scimap.server import working

    path = _damaged(tmp_path / "work.h5ad")
    with pytest.raises(KeyError):
        ad.read_h5ad(path)
    info = working.describe(path, refresh=True)
    assert info["n_cells"] == 30
    assert [c["name"] for c in info["columns"]] == ["imageid"]
    ad.read_h5ad(path)

    path = _damaged(tmp_path / "again.h5ad")
    assert list(working.obs_columns(path, ["imageid"]).columns) == ["imageid"]
    assert working.repair(path) is False  # already repaired, nothing to do
