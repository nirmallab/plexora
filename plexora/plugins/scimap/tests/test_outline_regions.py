"""Outline regions (server/outlinestep.py): structures found by cell type or by a marker's gates, kept as ROIs that are
ROIs like any other, and what a second keeping leaves alone."""

from __future__ import annotations

import json

import numpy as np
import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.roi.server import service  # noqa: E402
from plexora.plugins.scimap.server import (  # noqa: E402
    agentsteps, autogates, install, notebooks, outlinestep, regions, regionwrite, results, store)
from plexora.plugins.scimap.server.adapter import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402

pytestmark = pytest.mark.skipif(not install.has_function(outlinestep.KEY), reason="this SCIMAP Pro has no sp.spatialRegions")

BY = {"kind": "assistant"}
#: Follicles planted in each image: x, y, radius.
PLANTED = {0: [(250, 250, 110), (700, 650, 140)], 1: [(500, 500, 160)], 2: []}


def _write(path, patients=3, cells=2500, seed=3):
    import anndata as ad
    import pandas as pd

    rng = np.random.default_rng(seed)
    frames, values = [], []
    for p in range(patients):
        xy = rng.uniform(0, 1000, size=(cells, 2))
        inside = np.zeros(cells, dtype=bool)
        for x, y, r in PLANTED[p]:
            inside |= ((xy - [x, y]) ** 2).sum(axis=1) < r * r
        b = rng.random(cells) < np.where(inside, .85, .04)
        kinds = np.where(b, "B cell", np.where(rng.random(cells) < .5, "Tumor", "Stroma"))
        level = rng.lognormal(3.0, .3, size=(cells, 3))
        level[np.arange(cells), pd.Categorical(kinds, categories=["B cell", "Tumor", "Stroma"]).codes] *= 12
        values.append(level)
        frames.append(pd.DataFrame({"CellID": range(1, cells + 1), "X_centroid": xy[:, 0], "Y_centroid": xy[:, 1],
                                    "Area": 90.0, "imageid": f"image_{p + 1:02d}", "phenotype": kinds, "planted": inside}))
    table = pd.concat(frames, ignore_index=True)
    table.index = [f"{i}_{c}" for i, c in zip(table["imageid"], table["CellID"])]
    table["imageid"], table["phenotype"] = table["imageid"].astype("category"), table["phenotype"].astype("category")
    data = ad.AnnData(np.vstack(values).astype("float32"), obs=table, var=pd.DataFrame(index=["CD20", "PanCK", "SMA"]))
    data.raw = data.copy()
    data.write_h5ad(path)
    return path


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    import plexora

    root = tmp_path_factory.mktemp("outline")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        patch.setattr(demo_cohort, "write", _write)
        with plexora.app.app_context():
            yield demo_cohort.notebook(root, patients=3), root


@pytest.fixture
def nb(made, monkeypatch):
    use_data_root(monkeypatch, made[1])
    for project in ("demo image_01", "demo image_02", "demo image_03"):
        ids = [f["id"] for f in service.outlines(project)["features"]]
        if ids:
            service.save_regions(project, delete=ids)
    return made[0]


def _outline(nb, **params):
    said = agentsteps.analyze(nb, "outline", {"source": "phenotype", "celltype": ["B cell"], "name": "Follicle", **params}, confirm=True)
    assert said["status"] == "done", said
    return said


def _work(nb):
    return notebooks.work_of(store.load(nb))


def _rois(image):
    return service.outlines(f"demo {image}", budget=0)["features"]


def test_each_structure_is_a_region_and_nothing_is_drawn_where_there_is_none(nb):
    said = _outline(nb)
    assert said["result"].startswith("3 regions in 2 of 3 images"), said
    work = _work(nb)
    inside = np.asarray(results.obs_column(work["path"], said["saved_as"])).astype(str) != "Outside"
    planted = np.asarray(results.obs_column(work["path"], "planted")).astype(bool)
    assert 2 * (inside & planted).sum() / (inside.sum() + planted.sum()) > 0.93
    assert "reach" not in json.dumps(said.get("notes") or [])
    for view in ("tissue", "perimage"):
        assert not notebooks.view_for(nb, said["cell_id"], view, {}).get("error")


def test_a_marker_is_read_with_each_images_own_gate(nb):
    with pytest.raises(RunError, match="scimap_gate|Gate it first"):
        agentsteps.telling(nb, lambda: agentsteps.analyze(nb, "outline", {"what": "marker", "marker": "SMA"}, confirm=True), "outline")
    autogates.gate(nb, ["CD20"], by=BY)
    said = _outline(nb, what="marker", marker="CD20", source=None, celltype=None)
    assert said["result"].startswith("3 regions in 2 of 3 images")
    cell = next(c for c in notebooks.view(nb)["notebook"]["cells"] if c["id"] == said["cell_id"])
    call = cell["run"]["effective"]["kwargs"]
    assert len(call["threshold"]) == 3 and len(set(call["threshold"].values())) == 3 and "radius" not in call
    # The same cells as the gate counts positive.
    gate = next(c for c in notebooks.view(nb)["notebook"]["cells"] if c["tool"] == "gate")
    rows = autogates._table(nb, gate["id"], "gateSummary")  # noqa: SLF001
    import anndata as ad

    data = ad.read_h5ad(_work(nb)["path"])
    level = np.asarray(data.raw[:, "CD20"].X).ravel()
    for image, value in call["threshold"].items():
        here = (data.obs["imageid"].astype(str) == image).to_numpy()
        row = next(r for r in rows if r["imageid"] == image)
        assert (level[here] > np.float32(value)).mean() == pytest.approx(float(row["fraction"]), abs=1e-3)


def test_kept_outlines_are_rois_like_any_other(nb):
    said = _outline(nb)
    kept = outlinestep.keep(nb, said["cell_id"])
    assert kept["kept"] == {"demo image_01": 2, "demo image_02": 1} and kept["category"] == "Follicle"
    assert [f["name"] for f in _rois("image_01")] == ["Follicle 1", "Follicle 2"] and not _rois("image_03")
    from plexora.plugins.scimap.server import runner

    if kept["ran"] and kept["ran"].get("job_id"):
        assert runner.wait(kept["ran"]["job_id"], 120)["status"] == "done"
    work = _work(nb)
    roi = np.asarray(results.obs_column(work["path"], kept["column"] or "ROI")).astype(str)
    outlined = np.asarray(results.obs_column(work["path"], said["saved_as"])).astype(str)
    assert ((roi == "Follicle") == (outlined == "Follicle")).mean() > 0.999
    back = regionwrite.undo(nb)
    assert set(back["undone"]) == {"demo image_01", "demo image_02"} and not _rois("image_01")


def test_a_second_keeping_replaces_its_own_and_leaves_what_a_person_touched(nb):
    said = _outline(nb)
    first = outlinestep.keep(nb, said["cell_id"], leave_out=[{"image": "demo image_01", "region": 2}])
    step = next(c for c in first["view"]["notebook"]["cells"] if c["id"] == said["cell_id"])
    assert step["kept_rois"] == step["run"]["run_id"]    # the step's button says they are kept
    assert [f["name"] for f in _rois("image_01")] == ["Follicle 1"] and len(_rois("image_02")) == 1
    mine = _rois("image_02")[0]
    service.save_regions("demo image_02", change=[{"id": mine["id"], "name": "Checked"}])
    again = outlinestep.keep(nb, said["cell_id"])
    assert again["already"] == 1 and again["kept"] == {"demo image_01": 2}
    assert [f["name"] for f in _rois("image_02")] == ["Checked"] and len(_rois("image_01")) == 2
    with pytest.raises(RunError, match="no region 9"):
        outlinestep.keep(nb, said["cell_id"], leave_out=[{"image": "demo image_01", "region": 9}])


def test_an_roi_somebody_drew_there_is_not_drawn_again(nb):
    said = _outline(nb)
    document, work, _eff, held = outlinestep._outlines(nb, said["cell_id"])  # noqa: SLF001
    first = next(f for f in held if f["image"] == "demo image_01")
    pixels = regions.to_pixels(regions.frames(document, work)["demo image_01"], first["geometry"])
    service.save_regions("demo image_01", create=[{"category": "Follicle", "name": "By hand", "geometry": pixels}])
    kept = outlinestep.keep(nb, said["cell_id"])
    assert kept["already"] == 1 and {f["name"] for f in _rois("image_01")} == {"By hand", "Follicle 2"}


@pytest.mark.parametrize("params, says", [
    ({"celltype": []}, "made of"), ({"celltype": ["Neutrophil"]}, "not a value"), ({"what": "marker"}, "marker"),
    ({"what": "marker", "marker": "CD99"}, "CD99"), ({"share": 140}, "between")])
def test_what_is_missing_is_said(nb, params, says):
    import re

    try:
        said = agentsteps.analyze(nb, "outline", {"source": "phenotype", "celltype": ["B cell"], **params}, confirm=True)["error"]
    except (RunError, ValueError) as exc:
        said = str(exc)
    assert re.search(says, said), said


def test_a_script_reads_the_same_positive_cells_and_is_told_when_it_draws_its_own_line(nb):
    autogates.gate(nb, ["CD20"], by=BY)
    said = agentsteps.analyze(nb, "python", {"code": (
        'numbers = positive("CD20").groupby(cells["image"], observed=True).mean().rename("share").reset_index()')}, confirm=True)
    assert said["status"] == "done", said
    gate = next(c for c in notebooks.view(nb)["notebook"]["cells"] if c["tool"] == "gate")
    wanted = {r["imageid"]: float(r["fraction"]) for r in autogates._table(nb, gate["id"], "gateSummary")}  # noqa: SLF001
    assert {r[0]: float(r[1]) for r in said["table"]["rows"]} == pytest.approx(wanted, abs=1e-3)
    assert not any("does not use" in n for n in said.get("notes") or [])
    own = agentsteps.analyze(nb, "python", {"code": 'v = adata.to_df()["CD20"]\nnumbers = pd.DataFrame({"n": [(v > v.quantile(.9)).sum()]})'},
                             confirm=True)
    assert any('positive("CD20")' in n for n in own["notes"]), own
    none = agentsteps.analyze(nb, "python", {"code": 'print(positive("SMA").sum())'}, confirm=True)
    assert none["status"] == "failed" and "no gates" in none["error"]
