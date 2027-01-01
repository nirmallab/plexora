"""A number each image holds once is a sample's: an age to adjust for, a follow-up time, an event as 0 and 1
(tools.image_level_columns). Until 2027-01-01 only columns of words were read: "adjust for age" was refused as "does
not hold a sample column", and Survival answered "this data has 0" follow-up times."""
import anndata as ad
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import samples, tools, working


@pytest.fixture
def doc(tmp_path, monkeypatch):
    images, per = [f"img{i}" for i in range(8)], 20
    once = lambda values: np.repeat(values, per)  # noqa: E731
    obs = pd.DataFrame({
        "imageid": pd.Categorical(once(images)),
        "response": pd.Categorical(once(["yes"] * 4 + ["no"] * 4)),
        "age": once([61, 47, 70, 55, 66, 59, 73, 50]),
        "os_months": once([26.6, 4.0, 4.4, 19.8, 30.5, 12.25, 8.0, 41.0]),
        "deceased": once([1, 1, 1, 0, 0, 1, 0, 0]),
        "Area": np.linspace(20, 90, 8 * per),                    # differs inside an image: a measure of each cell
        "site": once([3] * 8),                                   # the same everywhere: nothing to adjust for
        "phenotype": pd.Categorical(np.tile(["T", "B"], 4 * per)),
    }, index=[f"c{i}" for i in range(8 * per)])
    path = tmp_path / "work.h5ad"
    ad.AnnData(np.ones((8 * per, 2), dtype=np.float32), obs=obs, var=pd.DataFrame(index=["CD3", "CD20"])).write_h5ad(path)
    monkeypatch.setattr(samples, "get", lambda context: {})
    tools._IMAGE_LEVEL.clear()  # noqa: SLF001
    document = {"working": {"path": str(path), "image_column": "imageid"}, "context": {}, "cells": []}
    info = working.describe(str(path), image_column="imageid")
    work = {"exists": True, "path": str(path), "image_column": "imageid", "images": images, "columns": info["columns"]}
    return document, work


def test_a_number_held_once_per_image_is_read_and_written_as_the_data_has_it(doc):
    level = tools.image_level_columns(doc[0])
    assert {"response", "age", "os_months"} <= set(level) and not {"Area", "site"} & set(level), level
    assert level["age"]["img0"] == "61" and level["os_months"]["img5"] == "12.25"
    assert set(level["deceased"].values()) == {"0", "1"}, "1, never 1.0: the event is read by its value"


def test_it_can_be_adjusted_for_and_is_no_grouping(doc):
    document, work = doc
    roles = tools.column_roles(document, work)
    assert roles["age"] == roles["os_months"] == tools.SAMPLE_NUMBER
    assert "age" in tools.columns_for("covariates", roles, work)
    assert "age" not in tools.columns_for("samples", roles, work) + tools.columns_for("replicates", roles, work)
    held = tools._held_equal({"adjust": ["age"]}, roles, work, ("response", "imageid", None), None)  # noqa: SLF001
    assert held == ["age"]


def test_survival_reads_its_time_and_event_from_numbers(doc):
    document, work = doc
    roles = tools.column_roles(document, work)
    assert tools.columns_for("time", roles, work)[0] == "os_months" and "deceased" in tools.columns_for("event", roles, work)
    values = tools.unit_values(document, work, "imageid", "deceased")
    read = tools.event_values(tools._category_info(work).get("deceased")) or {}  # noqa: SLF001 -- as `_survival` reads it
    assert sorted(read[v] for v in values.values()) == [0, 0, 0, 0, 1, 1, 1, 1]
