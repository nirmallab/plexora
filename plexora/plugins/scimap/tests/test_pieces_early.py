"""Tissue pieces before the first Prepare (piecesearly.py): found in the background from the table's positions,
the same pieces under the same names as Prepare finds in the file it makes, answered on the setup's step, and
written into the data by the first Prepare."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import context, notebooks, pieces, piecesearly, runner, store, working

sm = pytest.importorskip("scimappro")
anndata = pytest.importorskip("anndata")
if not hasattr(sm.sp, "detectSections"):  # pragma: no cover - an older SCIMAP Pro
    pytest.skip("this SCIMAP Pro has no sp.detectSections", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]


def _blob(rng, image, cx, cy, n, r):
    a = rng.uniform(0, 2 * np.pi, n)
    d = r * np.sqrt(rng.uniform(0, 1, n))
    return pd.DataFrame({"sample": image, "X_centroid": cx + d * np.cos(a), "Y_centroid": cy + d * np.sin(a)})


@pytest.fixture
def nb(tmp_path, monkeypatch):
    """One CSV of two images: A holds two pieces far apart, B one."""
    rng = np.random.default_rng(5)
    table = pd.concat([_blob(rng, "A", 0, 0, 700, 200), _blob(rng, "A", 2500, 0, 600, 200),
                       _blob(rng, "B", 0, 0, 800, 250)], ignore_index=True)
    table.insert(0, "CellID", np.arange(1, len(table) + 1))
    table["CD3"] = rng.gamma(2, 30, len(table))
    table["CD8"] = rng.gamma(2, 30, len(table))
    src = tmp_path / "cells.csv"
    table.to_csv(src, index=False)
    info = {"project": "P", "has_table": True, "type": "csv", "src": str(src), "file": src.name, "subset": {},
            "on_node": False, "markers": ["CD3", "CD8"], "single_image": False,
            "roles": {"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid", "image_id": "sample",
                      "celltype": None}}
    doc = {"id": "nb_e", "working": {}, "context": {"kind": "project", "name": "P", "projects": ["P"]},
           "cells": [{"id": "p", "tool": "prepare", "params": {}}], "revision": 1}
    monkeypatch.setattr(context, "table_of", lambda name: dict(info))
    monkeypatch.setattr(store, "load", lambda notebook_id: doc)
    monkeypatch.setattr(store, "mutate", lambda notebook_id, change, *a: change(doc))
    monkeypatch.setattr(store, "notebook_dir", lambda notebook_id: tmp_path)
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: {"exists": False})
    monkeypatch.setattr(notebooks, "view", lambda notebook_id, **k: {"view": True})

    def submit(job, front=False):
        job.result = job.work(job)
        job.status = "done"
        return job

    monkeypatch.setattr(runner, "submit", submit)
    piecesearly._STATE.clear()  # noqa: SLF001
    return {"doc": doc, "info": info, "tmp": tmp_path}


def _prepared(nb):
    """The file Prepare makes of the table: its own reader, its own image names."""
    info = {**nb["info"], **{"image_name": working.image_names([nb["info"]]).get("P", "P")}}
    adata, _cell, _call = working._read_project(sm, info, options={"log": False})  # noqa: SLF001
    path = nb["tmp"] / "work.h5ad"
    adata.obs[working.IMAGE_COLUMN] = adata.obs[working.IMAGE_COLUMN].astype(str).astype("category")
    adata.write_h5ad(path)
    return path


def test_the_look_runs_in_the_background_and_finds_what_prepare_finds(nb):
    first = piecesearly.status("nb_e")
    assert first["status"] in ("queued", "running", "done")
    got = piecesearly.status("nb_e")
    assert got["status"] == "done"
    P = got["pieces"]
    # Preselected: Pieces of one sample, nothing left to answer.
    assert P["early"] and P["multi"] == ["A"] and P["missing"] == [] and P["stamp"]
    assert P["answers"] == {"A": pieces.DEFAULT}
    early = {i["image"]: sorted((p["name"], p["n"]) for p in i["pieces"]) for i in P["images"]}
    # Prepare's own look, in the file it makes from the same table.
    path = _prepared(nb)
    found = pieces.detect(path, "imageid", "X_centroid", "Y_centroid")["pieces_found"]
    after = pieces.found(path, {"pieces": found})
    assert {i["image"]: sorted((p["name"], p["n"]) for p in i["pieces"]) for i in after["images"]} == early
    assert early["A"][0][0] == "A_s1" and len(early["A"]) == 2
    # Asked again with nothing changed: the kept answer, no new look.
    assert piecesearly.status("nb_e", start=False)["status"] == "done"


def _quantified(path, imageid):
    """A Segment & Quantify table: one image, its pieces far apart, its own `imageid`."""
    rng = np.random.default_rng(7)
    obs = pd.concat([_blob(rng, "x", 0, 0, 500, 200), _blob(rng, "x", 3000, 0, 500, 200)],
                    ignore_index=True).drop(columns="sample")
    obs["imageid"] = pd.Categorical([imageid] * len(obs))
    obs.index = obs.index.astype(str)
    anndata.AnnData(X=rng.gamma(2, 30, (len(obs), 2)).astype(np.float32), obs=obs).write_h5ad(path)
    return path


def _h5ad_info(src):
    return {"project": "P", "has_table": True, "type": "anndata", "src": str(src), "file": src.name,
            "subset": {}, "on_node": False, "single_image": False, "image_name": "P",
            "roles": {"x": "X_centroid", "y": "Y_centroid", "image_id": None}}


def test_an_h5ad_naming_its_one_image_as_prepare_does_is_looked_at(tmp_path, monkeypatch):
    """Its pieces are on the setup's step before Prepare: the look used to skip any .h5ad with
    an `imageid`, so a Segment & Quantify sample's pieces were never asked about."""
    info = _h5ad_info(_quantified(tmp_path / "q.h5ad", "P"))
    monkeypatch.setattr(context, "anndata_path", lambda i: i["src"])
    image, x, y = piecesearly._read(info, working.obs_columns(info["src"], piecesearly._columns(info)))  # noqa: SLF001
    assert len(x) == 1000 and image == "P"


def test_an_h5ad_naming_other_images_still_waits_for_prepare(tmp_path, monkeypatch):
    info = _h5ad_info(_quantified(tmp_path / "q.h5ad", "slide_7"))
    monkeypatch.setattr(context, "anndata_path", lambda i: i["src"])
    with pytest.raises(LookupError, match="names its own images"):
        piecesearly._read(info, working.obs_columns(info["src"], piecesearly._columns(info)))  # noqa: SLF001


def test_a_file_split_into_a_project_per_image_is_read_once(nb, monkeypatch):
    """Each project's look read the whole file again: 40 images of one table, 40 reads (2027-01-02)."""
    import polars as pl

    infos = [{**nb["info"], "project": i, "image_name": i, "subset": {"column": "sample", "value": i}} for i in "AB"]
    whole = [{**nb["info"], "image_name": "P"}]
    reads, real = [], pl.read_csv
    monkeypatch.setattr(pl, "read_csv", lambda *a, **k: reads.append(a) or real(*a, **k))

    def look(of):
        piecesearly._STATE["nb_e"] = {"sig": "s"}  # noqa: SLF001
        piecesearly._look("nb_e", of, "s", None)  # noqa: SLF001
        with np.load(nb["tmp"] / "pieces_early.npz") as kept:
            return piecesearly._cached("nb_e", "s"), {k: kept[k] for k in kept.files}  # noqa: SLF001

    split, cells = look(infos)
    assert len(reads) == 1
    one, same = look(whole)
    assert split == one and split["multi"] == ["A"]
    assert all(np.array_equal(cells[k], same[k]) for k in cells)
    # Cut into batches of one image, the answer is the same.
    monkeypatch.setattr(piecesearly, "BATCH", 1)
    small, each = look(whole)
    assert small == one and all(np.array_equal(each[k], same[k]) for k in each)


def test_a_change_to_the_columns_looks_again(nb):
    piecesearly.status("nb_e")
    sig = piecesearly.status("nb_e")["pieces"]["stamp"]
    nb["info"]["roles"]["image_id"] = None
    assert piecesearly.status("nb_e", start=False)["status"] == "idle"
    piecesearly.status("nb_e")
    again = piecesearly.status("nb_e")
    assert again["status"] == "done" and again["pieces"]["stamp"] != sig


def test_answers_before_prepare_are_the_draft_and_the_map_draws(nb):
    piecesearly.status("nb_e")
    piecesearly.status("nb_e")
    out = pieces.answer("nb_e", {"A": "separate", "B": "same"})
    assert out["pieces"]["answers"] == {"A": "separate"}  # B holds one piece: nothing to ask
    assert out["pieces"]["missing"] == [] and nb["doc"][pieces.DRAFT]["answers"] == {"A": "separate"}
    with pytest.raises(Exception, match="Prepare data writes"):
        pieces.answer("nb_e", {"A": "separate"}, apply=True)
    png = pieces.map_png("nb_e", "A", size=120)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_the_first_prepare_writes_the_answers_given_before_it(nb):
    path = _prepared(nb)
    record = {"image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid"}
    out = working._pieces(str(path), None, record, None, draft={"A": "separate"})  # noqa: SLF001
    assert sorted(out["image_pieces"]) == ["A_s1", "A_s2"]
    images = set(anndata.read_h5ad(path).obs["imageid"].astype(str))
    assert images == {"A_s1", "A_s2", "B"}
    # Nobody answered: the preselected answer is written, so the data is what the step showed.
    plain = _prepared(nb)
    same = working._pieces(str(plain), None, record, None)  # noqa: SLF001
    assert same["pieces"]["answers"] == {"A": pieces.DEFAULT} and same["image_pieces"] == {}
    obs = anndata.read_h5ad(plain).obs
    assert set(obs["imageid"].astype(str)) == {"A", "B"} and set(obs["section"].astype(str)) == {"A_s1", "A_s2", "B"}
    # A notebook prepared before keeps what it applied: a draft alone never renames its images.
    again = _prepared(nb)
    kept = working._pieces(str(again), {"images": ["A", "B"]}, record, None, draft={"A": "separate"})  # noqa: SLF001
    assert "image_pieces" not in kept
    assert set(anndata.read_h5ad(again).obs["imageid"].astype(str)) == {"A", "B"}


def test_the_setup_shows_the_step_with_its_progress_until_the_look_lands():
    setup = (ROOT / "static" / "scimapSetup.js").read_text(encoding="utf-8")
    assert "this.earlyBusy() || this.state.step === \"pieces\"" in setup
    assert "earlyProgress()" in setup and "sm-progress-bar" in setup
    assert 'return "Still looking for tissue pieces"' in setup
    api = (ROOT / "static" / "scimapApi.js").read_text(encoding="utf-8")
    assert "piecesEarly:" in api and "pieces\\/early" in api


def test_making_piece_projects_does_not_mark_prepare_out_of_date(monkeypatch):
    """A piece project is a copy that lands in its image's dataset before it is moved to the pieces' own:
    the notebook does not read its dataset in that window, or Prepare goes Out of date (owner, 2026-12-11)."""
    from plexora.plugins.scimap.server import data, pieceprojects

    seen = {}

    def fake_make(document, work, renamed, todo, out, have, parents, say):
        seen["making"] = pieceprojects.making(document["id"])
        # What a view polled now would do: it must not read the dataset.
        monkeypatch.setattr(data.ctx, "dataset", lambda _id: (_ for _ in ()).throw(AssertionError("read")))
        assert data.sync(document) is document
        return {p: p for p in todo}

    monkeypatch.setattr(pieceprojects, "_make", fake_make)
    monkeypatch.setattr(pieceprojects, "parents_of", lambda *a: {})
    import plexora.api as api
    monkeypatch.setattr(api, "list_projects", lambda: [])
    document = {"id": "nb_test", "context": {"kind": "dataset", "id": "d1", "projects": ["A"]}, "cells": []}
    assert pieceprojects.make(document, {}, {"A_s1": "A"}) == {"A_s1": "A_s1"}
    assert seen["making"] is True
    assert pieceprojects.making("nb_test") is False


def test_the_run_screen_names_the_pieces_stages_and_stays_up():
    """Prepare's run screen lists the pieces' stages (an unnamed stage once sent it back to the first file) and
    stays up while the piece projects are made after the run (Review flashed by before the notebook opened)."""
    js = (Path(__file__).resolve().parents[1] / "static" / "scimapSetup.js").read_text(encoding="utf-8")
    run = js[js.index("stepRunning(node) {"):]
    for stage in ("Looking for separate pieces of tissue", "Writing the tissue pieces",
                  "Making a viewer project for each piece"):
        assert stage in run
    assert "never back to the first file" in run and "this.runAt" in run
    assert 'this.running || this.finishing ? "running"' in js
    assert "this.finishPieces({ quiet: true })" in js
