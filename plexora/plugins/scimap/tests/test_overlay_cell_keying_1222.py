"""The Image overlay keys each cell to the mask by its CellID, and checks that against the mask (owner, 2026-12-22).

An .h5ad image whose project names no cell-id role (S&Q's own output) left Prepare recording no cell column, and
every cell was keyed by its place among its image's rows. Right until Check quality dropped cells or the image was
split into pieces: the overlay then coloured each cell by another's type, block by block, and the frame was fitted
on the wrong cells (193 px off). The working file's own CellID is used now. And since no table says whether its ids
are the mask's labels (S&Q's CellID is 1, 2, 3... in row order, exactly a row number, and right; the same numbers
in a table filtered since are not), the frame reads the mask under sampled centroids: too few matching, or ids
repeated, and the cells are drawn as dots, which are always right, with the reason said.
"""

from __future__ import annotations

import numpy as np
import pytest

from plexora.plugins.scimap.server import embedding, tissue


def _working(tmp_path, cell_ids=None, images=("a",) * 3 + ("b",) * 2):
    import anndata as ad
    import pandas as pd

    obs = pd.DataFrame({"imageid": pd.Categorical(list(images))}, index=[f"c{i}" for i in range(len(images))])
    if cell_ids is not None:
        obs["CellID"] = np.asarray(cell_ids, dtype=np.int64)
    path = tmp_path / "w.h5ad"
    ad.AnnData(X=np.zeros((len(images), 1), np.float32), obs=obs).write_h5ad(path)
    return path


def test_the_files_own_cellid_keys_the_cells_when_none_was_recorded(monkeypatch, tmp_path):
    from plexora import api

    # Two pieces of one image after Check quality: their CellIDs are the mask's labels, with gaps.
    path = _working(tmp_path, [4, 9, 15, 2, 30], images=["a_s1", "a_s1", "a_s2", "a_s2", "a_s2"])
    monkeypatch.setattr(api, "project_info", lambda name: {"roles": {"cell_id": None}})
    work = {"path": str(path), "image_column": "imageid", "image_pieces": {"a_s1": "a", "a_s2": "a"}}
    codes, labels = embedding._identity(work, ["a"])  # noqa: SLF001
    assert codes.tolist() == [0] * 5
    assert labels.tolist() == [4, 9, 15, 2, 30]                       # never 0, 1, 2, 3, 4


def test_a_recorded_column_keys_the_cells_with_or_without_the_projects_role(monkeypatch, tmp_path):
    from plexora import api

    # A new notebook's Prepare records CellID for an .h5ad image whose project names no role (the review of
    # 2026-12-22: read by row, every cell sat on another's label and the overlay fell back to dots).
    path = _working(tmp_path, [7, 8, 9, 7, 8])
    monkeypatch.setattr(api, "project_info", lambda name: {"roles": {"cell_id": None}})
    codes, labels = embedding._identity({"path": str(path), "image_column": "imageid", "cell_column": "CellID"},  # noqa: SLF001
                                        ["a", "b"])
    assert labels.tolist() == [7, 8, 9, 7, 8]


class _Provider:
    def __init__(self, mask):
        self.mask = mask
        self.reads = 0

    def read_region(self, level, box):
        self.reads += 1
        x0, y0, x1, y1 = box
        return self.mask[y0:y1, x0:x1]


def _mask():
    mask = np.zeros((1024, 1024), np.uint32)
    mask[10:20, 10:20] = 5
    mask[600:610, 700:710] = 6
    mask[100:110, 900:910] = 7
    return mask


def test_the_mask_agrees_with_cells_keyed_right_and_not_with_cells_keyed_wrong(monkeypatch):
    import threading

    provider = _Provider(_mask())
    monkeypatch.setattr(tissue, "_mask", lambda project: (provider, threading.Lock()))
    right = [(15, 15, 5), (705, 605, 6), (905, 105, 7)]
    wrong = [(15, 15, 6), (705, 605, 7), (905, 105, 5)]               # every cell keyed to its neighbour
    assert tissue._mask_agreement("p", right, 1024, 1024) == 1.0  # noqa: SLF001
    assert tissue._mask_agreement("p", wrong, 1024, 1024) == 0.0  # noqa: SLF001
    assert provider.reads == 6                                         # one block per block, per call
    # Outside the image: not counted. Nothing to check: no verdict.
    assert tissue._mask_agreement("p", [(5000, 5, 5)], 1024, 1024) is None  # noqa: SLF001
    assert tissue._mask_agreement("p", [], 1024, 1024) is None  # noqa: SLF001


def test_a_mask_that_cannot_be_read_is_no_verdict(monkeypatch):
    def broken(project):
        raise RuntimeError("no mask")

    monkeypatch.setattr(tissue, "_mask", broken)
    assert tissue._mask_agreement("p", [(1, 1, 1)], 10, 10) is None  # noqa: SLF001


def test_the_frame_checks_its_keying_and_falls_back_to_dots():
    src = (tissue.__file__ and open(tissue.__file__, encoding="utf-8").read())
    fit = src[src.index("def _fit("):src.index("#: The share of sampled cells")]
    # Too few cells with their own label under them, or ids repeated within the image: dots, said why.
    assert "agree < MASK_AGREE" in fit and "repeated > 0.01" in fit
    assert fit.count('out["mask"] = False') == 2 and fit.count('out["keying_note"]') == 2
    # A frame kept from before the check is fitted again.
    assert 'IDS = "cellid-v6"' in src and '.get("ids") == IDS' in src


@pytest.mark.parametrize("shift", [0, 1])
def test_a_project_that_counts_from_zero_does_not_lose_its_outlines(monkeypatch, shift):
    """The project names no cell-id role, so its cells are 0, 1, 2...; the working file's CellID starts at 1 and is
    the mask's label. Every pair of the fit is then one cell off (shift 0). The positions are the image's pixels:
    the mask agrees with them as they are, and the outlines stay. Labels that are truly another's still go to dots."""
    import threading
    from contextlib import nullcontext
    from types import SimpleNamespace

    rng = np.random.default_rng(1)
    at = rng.permutation(64)[:40]
    x, y = 60.0 + 120 * (at % 8), 60.0 + 120 * (at // 8)
    mask = np.zeros((1024, 1024), np.uint32)
    for k in range(40):
        mask[int(y[k]) - 5:int(y[k]) + 5, int(x[k]) - 5:int(x[k]) + 5] = k + 1
    labels = np.arange(1, 41) if not shift else np.roll(np.arange(1, 41), 3)
    monkeypatch.setattr(tissue, "_mask", lambda project: (_Provider(mask), threading.Lock()))
    monkeypatch.setattr(tissue, "_microns", lambda record: None)
    record = SimpleNamespace(image=SimpleNamespace(src="here.tif", real_channels=[{"name": "DNA"}], width=1024, height=1024),
                             segmentation=SimpleNamespace(available=True), resources=None)
    monkeypatch.setattr(tissue, "_session", lambda: SimpleNamespace(project=lambda p: record, data=lambda p: None))
    monkeypatch.setattr("plexora.agent.cell_gallery.table_cells", lambda data: (np.arange(40), x, y, None))
    embedding = SimpleNamespace(positions=lambda work, image: (np.stack([x, y], 1).reshape(-1), None),
                                identity=lambda work, projects, cache: (["p"], np.zeros(40, np.uint16), labels))
    out = tissue._fit({}, {"path": "w"}, "p", "p", ["p"], None, embedding,  # noqa: SLF001
                      SimpleNamespace(_reading=lambda path: nullcontext()))
    assert out["transform"] == [1.0, 0.0, 1.0, 0.0] and "warn" not in out
    assert out["mask"] is (shift == 0) and ("keying_note" in out) is (shift == 1)
