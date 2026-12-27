"""The ROIs step labels every image it was given (2026-12-26).

The step makes one sync call per project where SCIMAP Pro reads one at a time.
In memory, only what a call added, or what the step's own record named, was
written back: the calls between the first and the last rewrote the same column
in place and were lost, and the card still said every image was labelled.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import adapter, install, regions, regionstep

ad = pytest.importorskip("anndata")
pytest.importorskip("scimappro")

IMAGES = ["A", "B", "C", "D"]


def _roi(image):
    return {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"name": "r", "classification": {"name": "Tumor"}, "imageid": image},
        "geometry": {"type": "Polygon", "coordinates": [[[-1, 0], [49.5, 0], [49.5, 10], [-1, 10], [-1, 0]]]}}]}


@pytest.mark.parametrize("memory", ["memory", "auto"])
def test_calls_made_one_image_at_a_time_all_reach_the_file(tmp_path, memory):
    n = 100
    path = tmp_path / "cells.h5ad"
    ad.AnnData(np.random.default_rng(0).random((n * 4, 2)).astype("float32"), obs=pd.DataFrame({
        "imageid": np.repeat(IMAGES, n), "X_centroid": np.tile(np.arange(float(n)), 4), "Y_centroid": 5.0},
        index=[str(i) for i in range(n * 4)])).write_h5ad(path)
    for image in IMAGES:
        # As `notebooks._calls` runs them: only the last call carries the step's label.
        adapter.execute(path, "hl.addExternalROI", {
            "roi": _roi(image), "tool": "qupath", "subset": [image], "label": "ROI", "nameLabel": "ROI_name",
            "outsideLabel": "Outside", "recompute": True}, label="ROI" if image == "D" else None, memory=memory)
    obs = ad.read_h5ad(path).obs
    for column in ("ROI", "ROI_name"):
        inside = obs[obs[column].astype(str) != "Outside"].groupby("imageid", observed=True).size().to_dict()
        assert inside == {image: 50 for image in IMAGES}, column


DOCUMENT = {"id": "nb", "context": {"kind": "dataset", "projects": ["pA", "pB"]}, "cells": []}
WORK = {"images": ["pA", "pB"], "image_column": "imageid", "coordinates": "px", "columns": [], "exists": True}


def _store(monkeypatch, ids):
    made = {p: {"revision": 1, "categories": [{"id": "t", "label": "Tumor", "color": "#f00", "qc": False}],
                "features": [{"id": i, "name": "", "category_id": "t", "hash": f"{p}{i}"} for i in ids[p]]}
            for p in ids}
    monkeypatch.setattr(regions, "_inventory_of", lambda project: made[project])
    monkeypatch.setattr(regions, "_correction_scales", lambda project: {})
    monkeypatch.setattr(regions, "digest", lambda document: "digest")
    monkeypatch.setattr(install, "supports", lambda feature: True)


def _calls(made):
    return [*made["before"], {"key": made["key"], "kwargs": made["kwargs"]}]


def test_one_call_reads_every_project_where_scimap_pro_can(monkeypatch):
    _store(monkeypatch, {"pA": ["a1", "a2"], "pB": ["b1", "b2"]})
    monkeypatch.setattr(install, "many_projects", lambda: True)
    made = regionstep.plan(DOCUMENT, WORK, {"skip": {"pA": ["a2"], "pB": ["b2"]}}, "imageid")
    calls = _calls(made)
    assert len(calls) == 1
    kwargs = calls[0]["kwargs"]
    assert kwargs["project"] == {"pA": "pA", "pB": "pB"} and kwargs["subset"] == ["pA", "pB"]
    assert set(kwargs["regionOptions"]["transform"]) == {"pA", "pB"}
    assert kwargs["regionOptions"]["excludeRegions"] == ["a2", "b2"]
    monkeypatch.setattr(install, "many_projects", lambda: False)
    assert [c["kwargs"]["project"] for c in _calls(regionstep.plan(DOCUMENT, WORK, {}, "imageid"))] == ["pA", "pB"]


def test_an_roi_left_out_of_one_image_stays_in_its_copy(monkeypatch):
    """Two projects holding the same ROI id: left out by id, one call would drop both."""
    _store(monkeypatch, {"pA": ["r1", "r2"], "pB": ["r1", "r2"]})
    monkeypatch.setattr(install, "many_projects", lambda: True)
    calls = _calls(regionstep.plan(DOCUMENT, WORK, {"skip": {"pA": ["r1"]}}, "imageid"))
    assert [c["kwargs"]["project"] for c in calls] == ["pA", "pB"]
    assert "excludeRegions" not in calls[1]["kwargs"]["regionOptions"]


def test_a_result_read_before_the_first_run_draws_without_a_window():
    """A summary from an older version is made again when the page asks for it, on a request's thread: matplotlib's
    macOS backend raises there, and every such step answered 500 until something had run."""
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k != "MPLBACKEND"}
    out = subprocess.run([sys.executable, "-c",
                          "from plexora.plugins.scimap.server.adapter import scimappro; scimappro(); "
                          "import matplotlib; print(matplotlib.get_backend())"],
                         env=env, capture_output=True, text=True, timeout=300)
    assert out.stdout.strip().splitlines()[-1].lower() == "agg", out.stderr[-2000:]
