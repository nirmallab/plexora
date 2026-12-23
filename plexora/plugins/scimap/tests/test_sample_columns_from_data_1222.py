"""Compare groups and the other sample steps take a per-image column the data already holds (2026-12-22).

Before, a column was a sample column only once typed into the sample details at Prepare: a condition the person
brought in their own table left Compare groups switched off.
"""
import anndata as ad
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import samples, tools


@pytest.fixture
def doc(tmp_path, monkeypatch):
    images = [f"img{i}" for i in range(6)]
    per = 20
    obs = pd.DataFrame({
        "imageid": pd.Categorical(np.repeat(images, per)),
        # one value per image, three images each: a sample column
        "condition": pd.Categorical(np.repeat(["ctrl", "ctrl", "ctrl", "treat", "treat", "treat"], per)),
        # one value per image but the same everywhere: not a grouping
        "batch": pd.Categorical(["b1"] * (6 * per)),
        # varies within an image: cell labels, not a sample column
        "phenotype": pd.Categorical(np.tile(["T", "B"], 3 * per)),
        # written by a step: never a sample column
        "leiden": pd.Categorical(np.repeat(["0", "1", "0", "1", "0", "1"], per)),
    }, index=[f"c{i}" for i in range(6 * per)])
    path = tmp_path / "work.h5ad"
    ad.AnnData(np.ones((6 * per, 2), dtype=np.float32), obs=obs,
               var=pd.DataFrame(index=["CD3", "CD20"])).write_h5ad(path)
    monkeypatch.setattr(samples, "get", lambda context: {})
    tools._IMAGE_LEVEL.clear()
    return {"working": {"path": str(path), "image_column": "imageid"}, "context": {},
            "cells": [{"id": "k", "tool": "cluster",
                       "run": {"status": "done", "effective": {"label": "leiden"}, "outputs": ["obs:leiden"]}}]}


def test_a_per_image_column_of_the_data_is_a_sample_column(doc):
    level = tools.image_level_columns(doc)
    assert set(level) == {"condition"}
    assert level["condition"]["img0"] == "ctrl" and level["condition"]["img5"] == "treat"
    assert tools.sample_columns(doc) == ["condition"]


def test_it_counts_its_samples_per_group(doc):
    assert tools.too_few_samples(doc, ["condition"]) == ""
    work = {"image_column": "imageid", "images": [f"img{i}" for i in range(6)]}
    assert tools.group_tally(doc, work, "condition", None) == {"ctrl": 3, "treat": 3}


def test_the_sample_details_still_come_first(doc, monkeypatch):
    rows = {f"img{i}": {"arm": "a" if i < 3 else "b"} for i in range(6)}
    monkeypatch.setattr(samples, "get", lambda context: {"columns": ["arm"], "rows": rows})
    assert tools.sample_columns(doc) == ["arm", "condition"]
    merged = tools._sample_rows(doc)
    assert merged["img0"] == {"arm": "a", "condition": "ctrl"}
