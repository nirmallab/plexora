"""ROI labels added to a column that came with the data, with the real SCIMAP Pro: the cells inside get their category,
every other cell keeps what it had, and the column goes back as it came whenever the labels do."""

from __future__ import annotations

import numpy as np
import pytest

from tests.helpers import use_data_root

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import adapter, export, install, notebooks, regionstep, regionwrite, results, runner, store
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.tests import demo_cohort

BACKUP = "phenotype_before_ROIs"


@pytest.fixture
def nb(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path)
    return demo_cohort.notebook(tmp_path, patients=2, cells=300)


def _work(nb):
    return notebooks.work_of(store.load(nb))


def _obs(nb, column):
    return np.asarray(results.obs_column(_work(nb)["path"], column)).astype(str)


def _names(nb):
    return {c["name"] for c in _work(nb)["columns"]}


def _square(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def _step(nb):
    return regionstep.step_of(notebooks.view(nb)["notebook"])


def _save(nb, *made, wait=True, **step):
    images = _work(nb)["images"]
    body = {"create": [{"key": f"d{i}", "image": images[0], "name": "", "category": category, "geometry": shape}
                       for i, (category, shape) in enumerate(made)], "change": [], "delete": [], "step": step}
    out = regionwrite.save(nb, body)
    assert "job_id" in out["ran"], out["ran"]
    job = runner.wait(out["ran"]["job_id"], 300)
    assert not wait or job["status"] == "done", job
    return job


def _inside(nb, x1):
    first = _obs(nb, "imageid") == _work(nb)["images"][0]
    return first & (_obs(nb, "X_centroid").astype(float) < x1)


INTO = {"columns": {"Bed": "phenotype"}, "added": ["phenotype"]}


def test_cells_outside_keep_their_label_and_a_rerun_starts_from_the_data(nb):
    came = _obs(nb, "phenotype")
    offered = {c["name"]: c for c in regionstep.setup(nb)["data_columns"]}
    assert set(offered) == {"phenotype"}, "not the image, nor the samples' own columns"
    assert offered["phenotype"]["n"] == 7 and len(offered["phenotype"]["values"]) == 4

    _save(nb, ("Bed", _square(-10, -10, 400, 1010)), **INTO)
    inside = _inside(nb, 400)
    now = _obs(nb, "phenotype")
    assert inside.sum() > 20 and (now[inside] == "Bed").all() and (now[~inside] == came[~inside]).all()
    assert (_obs(nb, BACKUP) == came).all() and set(_obs(nb, "phenotype_ROI")) >= {"Bed"}
    cell = _step(nb)
    assert cell["state"] == "done"

    # What the page says: the counts are the ROIs', the column is still the data's and still cell labels.
    out = regionstep.outcome(nb, cell["id"])
    assert out["columns"][0]["name"] == "phenotype" and out["columns"][0]["kept"] == int((~inside).sum())
    assert out["columns"][0]["groups"][0]["cells"] == int(inside.sum())
    view = notebooks.view(nb)
    assert view["roles"]["phenotype"] == "labels" and BACKUP not in view["roles"]
    setup = regionstep.setup(nb, cell["id"])
    assert "phenotype" in setup["taken"] and [c["name"] for c in setup["data_columns"]] == ["phenotype"]

    # The ROI smaller: the cells it left have what came with the data, not the old ROI's label.
    row = setup["regions"][0]
    regionwrite.save(nb, {"create": [], "delete": [], "step": {},
                          "change": [{"image": row["image"], "id": row["id"], "geometry": _square(-10, -10, 200, 1010)}]})
    runner.wait(runner.find(nb, cell["id"]).id, 300)
    inside = _inside(nb, 200)
    now = _obs(nb, "phenotype")
    assert (now[inside] == "Bed").all() and (now[~inside] == came[~inside]).all()


def test_another_column_undo_and_a_kept_version_put_the_data_back(nb):
    came = _obs(nb, "phenotype")
    _save(nb, ("Bed", _square(-10, -10, 400, 1010)))
    assert (_obs(nb, "phenotype") == came).all()
    _save(nb, **INTO)
    assert (_obs(nb, "phenotype") == "Bed").any()
    cell = _step(nb)["id"]

    notebooks.make_current(nb, cell, 1)
    assert (_obs(nb, "phenotype") == came).all() and BACKUP not in _names(nb)
    notebooks.make_current(nb, cell, 2)
    assert (_obs(nb, "phenotype") == "Bed").any() and (_obs(nb, BACKUP) == came).all()

    _save(nb, columns={}, added=[])
    assert (_obs(nb, "phenotype") == came).all() and BACKUP not in _names(nb)
    assert (_obs(nb, "ROI") == "Bed").any(), "back in the ROI column it moved out of"

    # A save's undo: the ROI it drew and the column it chose.
    _save(nb, ("Edge", _square(600, -10, 1010, 1010)), columns={"Bed": "phenotype", "Edge": "phenotype"}, added=["phenotype"])
    assert {"Bed", "Edge"} <= set(_obs(nb, "phenotype"))
    regionwrite.undo(nb)
    for job in runner.active(nb):
        runner.wait(job["id"], 300)
    assert (_obs(nb, "phenotype") == came).all() and (_obs(nb, "ROI") == "Bed").any()


def test_every_roi_deleted_leaves_the_data_as_it_came(nb, monkeypatch):
    came = _obs(nb, "phenotype")
    _save(nb, ("Bed", _square(-10, -10, 400, 1010)), **INTO)
    cell = _step(nb)["id"]
    row = regionstep.setup(nb, cell)["regions"][0]
    regionwrite.save(nb, {"create": [], "change": [], "delete": [{"image": row["image"], "id": row["id"]}], "step": {},
                          "run": False})
    monkeypatch.setattr(notebooks, "SETTLE_SECONDS", 0)
    notebooks.sync_regions(nb)
    notebooks.sync_regions(nb)   # the page's poll: held still, so the step follows
    for job in runner.active(nb):
        runner.wait(job["id"], 300)
    assert (_obs(nb, "phenotype") == came).all()


def test_what_another_step_made_is_not_offered(nb):
    demo_cohort.step(nb, "boundary", {"source": "phenotype", "region": "Tumor"})
    made = {c["name"] for c in _work(nb)["columns"] if c["kind"] == "category" and c["name"].startswith("boundary")}
    assert made and {c["name"] for c in regionstep.setup(nb)["data_columns"]} == {"phenotype"}


def test_a_run_that_fails_leaves_the_data_as_it_came(nb, monkeypatch):
    came, real = _obs(nb, "phenotype"), adapter.execute

    def breaks(path, key, *a, **kw):
        out = real(path, key, *a, **kw)
        if key == "tl.labelCells":
            raise RunError("failed", "stopped")
        return out

    monkeypatch.setattr(adapter, "execute", breaks)
    assert _save(nb, ("Bed", _square(-10, -10, 400, 1010)), wait=False, **INTO)["status"] != "done"
    assert (_obs(nb, "phenotype") == came).all() and BACKUP not in _names(nb)


def test_deleting_the_step_with_its_column_puts_the_data_back(nb):
    came = _obs(nb, "phenotype")
    _save(nb, ("Bed", _square(-10, -10, 400, 1010)), **INTO)
    notebooks.apply_ops(nb, [{"op": "remove_cell", "id": _step(nb)["id"], "drop_column": True}])
    for job in runner.active(nb):
        runner.wait(job["id"] if isinstance(job, dict) else job.id, 60)
    assert "phenotype" in _names(nb) and (_obs(nb, "phenotype") == came).all()


def test_only_a_column_chosen_from_the_data_is_written(nb):
    with pytest.raises(RunError, match="phenotype"):
        _save(nb, ("Bed", _square(-10, -10, 400, 1010)), columns={"Bed": "phenotype"})
    with pytest.raises(RunError, match="cannot be added to patient"):
        _save(nb, ("Bed", _square(-10, -10, 400, 1010)), columns={"Bed": "patient"}, added=["patient"])


def test_the_script_keeps_a_copy_and_adds_the_labels(nb):
    _save(nb, ("Bed", _square(-10, -10, 400, 1010)), **INTO)
    run = _step(nb)["run"]
    lines = "\n".join(export._call_lines(_step(nb), run, _work(nb)))  # noqa: SLF001
    assert f"adata.obs['{BACKUP}'] = adata.obs['phenotype'].copy()" in lines and "sm.tl.labelCells(" in lines


def test_the_roi_codes_stay_in_the_data_and_out_of_every_list(nb):
    from plexora.plugins.scimap.server import dataview

    _save(nb, ("Bed", _square(-10, -10, 400, 1010)))
    if not install.supports("region_ids"):
        pytest.skip("the installed SCIMAP Pro writes no ROI ids")
    assert len(set(_obs(nb, "ROI_id"))) == 2, "in the data: the ROI's code, and nothing outside it"

    def lists():
        shown = dataview.structure(store.load(nb))
        fields = notebooks.subset_fields(nb)["columns"]
        return [{c["name"] for c in shown["structure"]["obs"]["columns"]}, set(shown["labels"]),
                set(notebooks.view(nb)["roles"]), {c["name"] for c in fields if c["kind"] in ("category", "number")}]

    for names in lists():
        assert {"ROI", "ROI_name"} <= names and "ROI_id" not in names
    out = regionstep.outcome(nb, _step(nb)["id"])
    assert out["written"] == ["ROI", "ROI_name"] and out["names"][0]["cells"] == int(_inside(nb, 400).sum())

    # The step deleted, its columns stay in the data: the code is still not offered.
    notebooks.apply_ops(nb, [{"op": "remove_cell", "id": _step(nb)["id"]}])
    assert all("ROI_id" not in names for names in lists())


def test_a_column_of_the_data_that_ends_in_id_is_shown():
    document = {"cells": [{"id": "r", "tool": "regions", "run": {"status": "done", "tool": "regions", "outputs": [
        "obs:ROI", "obs:ROI_name", "obs:ROI_id", "obs:slide_id"], "effective": {"label": "ROI"}}}]}
    assert regionstep.id_columns(document) == {"ROI_id"}
    document["cells"].append({"id": "c", "tool": "composition", "run": {"status": "done", "effective": {
        "inputs": {"source": "ROI_id"}}}})
    assert regionstep.id_columns(document) == set(), "a step already run on it keeps it"


def test_a_page_read_waits_its_turn_and_never_stands_beside_a_write(nb):
    """A page asking for the sample columns held the file open as a step began to write, and the write was refused
    ("already open for read-only"): the read holds the file's lock, and answers from its last reading during a write."""
    import threading

    from plexora.plugins.scimap.server import tools, working

    document, path = store.load(nb), _work(nb)["path"]
    first, held, real = tools.image_level_columns(document), [], working.obs_columns

    def spy(*a):
        held.append(working._file_lock(path)._is_owned())  # noqa: SLF001
        return real(*a)

    working.obs_columns = spy
    try:
        tools._IMAGE_LEVEL.clear()  # noqa: SLF001
        assert tools.image_level_columns(document) == first and held == [True]
        tools._IMAGE_LEVEL.clear()  # noqa: SLF001
        seen = []
        with working.writing(path):
            asked = threading.Thread(target=lambda: seen.append(tools.image_level_columns(document)))
            asked.start()
            asked.join(20)
        assert seen == [first] and held == [True], "during a write: the last reading, the file left alone"
    finally:
        working.obs_columns = real
