"""Tissue pieces in Check quality (pieces.py): SCIMAP Pro's sp.detectSections finds the pieces of tissue in each
image, the QC review asks what they are (separate samples, pieces of one sample, not separate), the answer is
written into the data and kept through a new Prepare, and fragments are removed by the one Passed quality step."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (gates, images, install, notebooks, pieces, qcreview, regions, results,
                                           runner, samples, store, subsetstep, tools, working)
from plexora.plugins.scimap.server.adapter import RunError

sm = pytest.importorskip("scimappro")
anndata = pytest.importorskip("anndata")
if not hasattr(sm.sp, "detectSections"):  # pragma: no cover - an older SCIMAP Pro
    pytest.skip("this SCIMAP Pro has no sp.detectSections", allow_module_level=True)

L = "quality_r30"
PIECE, PART = pieces.columns(L)
FRAGMENT = 30


def _blob(rng, image, cx, cy, n, r):
    a = rng.uniform(0, 2 * np.pi, n)
    d = r * np.sqrt(rng.uniform(0, 1, n))
    return pd.DataFrame({"imageid": image, "X_centroid": cx + d * np.cos(a), "Y_centroid": cy + d * np.sin(a)})


def cells(tmp_path, name="w.h5ad", detect=True):
    """Image A: two pieces far apart and a fragment of 30 cells; image B: one piece."""
    rng = np.random.default_rng(3)
    obs = pd.concat([_blob(rng, "A", 0, 0, 800, 200), _blob(rng, "A", 2000, 0, 700, 200),
                     _blob(rng, "A", 1000, 3000, FRAGMENT, 20), _blob(rng, "B", 0, 0, 900, 250)], ignore_index=True)
    obs.index = [str(i) for i in range(len(obs))]
    obs["imageid"] = obs["imageid"].astype("category")
    obs["patient"] = pd.Categorical(np.where(obs["imageid"] == "A", "p1", "p2"))
    adata = anndata.AnnData(rng.gamma(2, 30, (len(obs), 2)).astype("float32"), obs=obs,
                            var=pd.DataFrame(index=["CD3", "CD8"]))
    path = tmp_path / name
    adata.write_h5ad(path)
    if detect:
        for label, extra in ((PIECE, {}), (PART, {"minCells": 1, "minFraction": 0.0})):
            sm.sp.detectSections(str(path), label=label, streamData=False, outputDir=str(path), verbose=False,
                                 progress=False, **extra)
    return path, obs


def _obs(path):
    return anndata.read_h5ad(path).obs


CHECKS = {"pieces": {"piece": PIECE, "part": PART, "image": "imageid"}}


def _eff():
    return {"label": L, "key": "sp.filterSpatialOutliers", "checks": dict(CHECKS),
            "kwargs": {"metrics": f"{L}_qc", "imageId": "imageid", "dropEdge": False}}


@pytest.fixture
def nb(tmp_path, monkeypatch):
    path, obs = cells(tmp_path)
    columns = [{"name": c, "kind": "number"} for c in ("X_centroid", "Y_centroid")]
    base = {"path": str(path), "image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid",
            "markers": ["CD3", "CD8"], "exists": True, "mtime": 1.0}
    quality = {"id": "q", "tool": "quality", "params": {},
               "run": {"status": "done", "run_id": "rq", "version": 1, "effective": _eff()}}
    doc = {"id": "nb_p", "working": {"path": str(path), "image_column": "imageid"},
           "context": {"kind": "dataset", "id": "d1", "projects": ["A", "B"]},
           "cells": [{"id": "p", "tool": "prepare", "params": {}}, quality], "revision": 1}
    stamp = {"mtime": 1.0}

    def work_for(document, cell):
        # The working file as the notebook describes it now: its record, its images and columns.
        found = _obs(path)
        record = document.get("working") or {}
        cols = columns + [{"name": c, "kind": "category"} for c in found.columns if c not in ("X_centroid", "Y_centroid")]
        return {**base, **{k: record[k] for k in ("pieces", "image_pieces") if k in record},
                "images": sorted(found["imageid"].astype(str).unique()), "columns": cols,
                "image_counts": found["imageid"].astype(str).value_counts().to_dict(), "mtime": stamp["mtime"],
                "n_cells": len(found)}

    results_, ran, sheet = {}, [], {"columns": ["patient"], "rows": {"A": {"patient": "p1"}, "B": {"patient": "p2"}}}
    monkeypatch.setattr(store, "load", lambda notebook_id: doc)
    monkeypatch.setattr(store, "mutate", lambda notebook_id, change, *a: change(doc))
    monkeypatch.setattr(store, "notebook_dir", lambda notebook_id: tmp_path)
    monkeypatch.setattr(store, "get_result", lambda notebook_id, key: results_.get(key))
    monkeypatch.setattr(store, "put_result", lambda notebook_id, key, body: results_.__setitem__(key, body))
    monkeypatch.setattr(notebooks, "work_for", work_for)
    monkeypatch.setattr(notebooks, "view", lambda notebook_id, **k: {"view": True})
    monkeypatch.setattr(notebooks, "summary", lambda notebook_id, cell_id, refresh=False: {})
    monkeypatch.setattr(notebooks, "run_cell", lambda notebook_id, cell_id, **k: ran.append(cell_id))
    monkeypatch.setattr(notebooks, "_await_write", lambda job, timeout: {"status": "done"})

    def submit(job, front=False):
        job.result = job.work(job)
        job.status = "done"
        # A write moves the file on: every ledger after it is counted again.
        stamp["mtime"] += 1
        return job

    monkeypatch.setattr(runner, "submit", submit)
    monkeypatch.setattr(samples, "get", lambda context: sheet)
    monkeypatch.setattr(samples, "put", lambda context, table: sheet.update(table))
    monkeypatch.setattr(subsetstep, "with_leave_out", lambda document, w, where: where)
    monkeypatch.setattr(subsetstep, "target", lambda document, cell_id, name: str(tmp_path / "subset.h5ad"))
    real = sm.tl.subset
    monkeypatch.setattr(sm.tl, "subset", lambda *a, **k: real(*a, **{**k, "streamData": False}))
    return {"doc": doc, "quality": quality, "obs": obs, "ran": ran, "path": path, "sheet": sheet,
            "work": lambda: work_for(doc, "q")}


def _answer(nb, answer, decisions=None):
    notebooks._apply(nb["doc"], {"op": "set_review", "id": "q", "run_id": "rq",
                                 "decisions": {**(decisions or {}), pieces.KEY: {"answers": {"A": answer}}}})


# -- what Check quality calls, and what it found ----------------------------------------------------------------


def test_check_quality_finds_the_pieces_first_with_scimap_pros_detector():
    work = {"image_column": "imageid", "images": ["A", "B"], "markers": ["CD3"], "exists": True,
            "columns": [{"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}]}
    eff = tools.effective("quality", {"image_qc": False, "cells": False}, work,
                          {"cells": [{"id": "q", "tool": "quality", "params": {}}], "context": {"projects": ["A"]}}, "q")
    label = eff["label"]
    first, second = eff["before"][:2]
    assert first["key"] == second["key"] == "sp.detectSections"
    assert first["kwargs"] == {"imageId": "imageid", "xCoordinate": "X_centroid", "yCoordinate": "Y_centroid",
                               "label": f"{label}_piece"}
    # Every connected part on its own: their sizes say which are fragments.
    assert second["kwargs"]["minCells"] == 1 and second["kwargs"]["minFraction"] == 0.0
    assert eff["checks"]["pieces"] == {"piece": f"{label}_piece", "part": f"{label}_part", "image": "imageid"}
    # Nothing else moved: the spatial checks follow, on the image.
    assert [b["key"] for b in eff["before"][2:]] == ["sp.spatialQcMetrics", "sp.filterSpatialOutliers"]
    assert eff["before"][2]["kwargs"]["imageId"] == "imageid"


def test_what_was_found_per_image_and_the_fragments(tmp_path):
    path, _obs_ = cells(tmp_path)
    found = pieces.found(str(path), CHECKS)
    assert found["multi"] == ["A"] and found["physical"] == "imageid"
    a, b = found["images"]
    assert a["image"] == "A" and [p["name"] for p in a["pieces"]] == ["A_s1", "A_s2"]
    # The fragment is attached to its nearest piece by SCIMAP Pro; counted apart as a part of its own.
    assert sum(p["n"] for p in a["pieces"]) == 1530 and a["parts"][0] == FRAGMENT
    assert b["pieces"] == [{"name": "B_s1", "n": 900}]
    finding = pieces.fragment_finding(str(path), CHECKS, 200)
    from plexora.plugins.scimap.server import qcledger
    from scimappro.tl import _where

    assert finding["id"] == pieces.FRAGMENTS and finding["suggest"] == "exclude"
    assert int(_where.mask(qcledger.ObsTable(str(path)), finding["test"]).sum()) == FRAGMENT
    # Under 20 cells there is no fragment: the test flags nothing.
    none = pieces.fragment_finding(str(path), CHECKS, 20)
    assert int(_where.mask(qcledger.ObsTable(str(path)), none["test"]).sum()) == 0


def test_no_positions_no_pieces_said_plainly(monkeypatch):
    calls, said = pieces.plan({"columns": [{"name": "Area", "kind": "number"}]}, L, {})
    assert calls == [] and said == {"pieces_skipped": pieces.NO_COORDS}
    assert results._skipped_checks({"checks": said}) == [pieces.NO_COORDS]
    monkeypatch.setattr(install, "has_function", lambda key: False)
    work = {"columns": [{"name": "X_centroid"}, {"name": "Y_centroid"}]}
    assert pieces.plan(work, L, {})[1] == {"pieces_skipped": pieces.NO_FUNCTION}


# -- the review asks -------------------------------------------------------------------------------------------


def test_the_review_asks_what_the_pieces_are_before_it_applies(nb):
    state = qcreview.state("nb_p", "q")
    assert state["pieces"]["multi"] == ["A"] and state["pieces"]["applied"] == {}
    ledger = state["ledger"]
    fragments = next(f for f in ledger["findings"] if f["id"] == pieces.FRAGMENTS)
    # Decided on the Tissue pieces page, not in the rail's groups.
    assert fragments["group"] == "pieces" and "pieces" not in [g["key"] for g in state["groups"]]
    with pytest.raises(RunError, match="Say what the tissue pieces are in 1 image"):
        qcreview.apply("nb_p", "q", {}, use_suggestions=True)
    # Answers are kept for the images that hold more than one piece, and only the three answers.
    _answer(nb, "same")
    nb["quality"]["review"]["decisions"][pieces.KEY]["answers"].update(B="separate", C="maybe")
    assert qcreview.state("nb_p", "q")["decisions"][pieces.KEY] == {"answers": {"A": "same"}}
    with pytest.raises(RunError, match="not applied yet"):
        qcreview.apply("nb_p", "q", {pieces.KEY: {"answers": {"A": "same"}}}, use_suggestions=True)


def test_separate_samples_give_each_piece_its_own_image(nb):
    path = nb["path"]
    _answer(nb, "separate", {pieces.FRAGMENTS: {"choice": "keep"}, "small": {"choice": "exclude", "except": ["A"]}})
    made = pieces.apply("nb_p", "q", {"A": "separate"})
    assert made["changed"] is True and nb["ran"] == ["q"]
    obs = _obs(path)
    assert set(obs["imageid"].astype(str)) == {"A_s1", "A_s2", "B"}
    assert (obs["parent_image"].astype(str) == np.where(obs["imageid"].astype(str) == "B", "B", "A")).all()
    assert set(obs["section"].astype(str)) == {"A_s1", "A_s2", "B"}
    working_ = nb["doc"]["working"]
    assert working_["pieces"]["answers"] == {"A": "separate"} and working_["pieces"]["column"] == PIECE
    assert working_["image_pieces"] == {"A_s1": "A", "A_s2": "A"}
    # The file's own record says so too (a copied notebook keeps it).
    assert working.read_record(str(path))["image_pieces"] == {"A_s1": "A", "A_s2": "A"}
    # The sample details: each piece starts with its image's, editable after.
    assert nb["sheet"]["rows"]["A_s1"] == nb["sheet"]["rows"]["A_s2"] == {"patient": "p1"}
    # The review's per-image choices follow the names.
    assert nb["quality"]["review"]["decisions"]["small"]["except"] == ["A_s1", "A_s2"]
    # Each piece is still its image's project: the viewer, gating and the overlay find its cells there.
    work = nb["work"]()
    mapping = images.build(nb["doc"], work)
    assert {e["value"]: e["project"] for e in mapping["entries"]} == {"A_s1": "A", "A_s2": "A", "B": "B"}
    assert mapping["projects"]["A"]["status"] == "pieces" and mapping["unresolved"] == []
    assert images.shows(nb["doc"], work, "A") == ["A_s1", "A_s2"]
    assert [i["name"] for i in images.image_scope(nb["doc"], work, strict=True)] == ["A_s1", "A_s2", "B"]
    # Check quality runs again on the pieces: the detection reads the image each cell was imaged in.
    assert pieces.physical(work) == "parent_image" and pieces.spatial_key(work) == "imageid"


def test_a_split_image_brings_its_qc_and_regions_to_every_piece(nb, monkeypatch):
    pieces.apply("nb_p", "q", {"A": "separate"})
    work = nb["work"]()
    qc_results = pytest.importorskip("plexora.plugins.qc.server.results")
    monkeypatch.setattr(qc_results, "load", lambda project: {"project": project})
    monkeypatch.setattr(qc_results, "active", lambda found: {"id": found["project"]})
    source, _revision = gates.qc_images(nb["doc"], work)
    assert source == {"A_s1": "A", "A_s2": "A", "B": "B"}
    monkeypatch.setattr(regions, "_inventory_of", lambda project: {
        "revision": 1, "categories": [{"id": "c", "label": "Tumor", "color": "#f00", "qc": False}],
        "features": [{"id": "r1", "category_id": "c", "hash": "h", "name": "x"}]})
    inv = regions.inventory(nb["doc"], work)
    shown = {i["name"]: (i["shown"], i["regions"]) for i in inv["images"]}
    assert shown == {"A_s1": (True, 1), "A_s2": (True, 1), "B": (True, 1)} and inv["unresolved"] == []


def test_separate_samples_is_refused_once_steps_keep_choices_per_image(nb):
    nb["doc"]["cells"].append({"id": "g", "tool": "gate", "params": {"drafts": {"CD3": {"A": 1.0}}}})
    with pytest.raises(RunError, match="keep choices per image"):
        pieces.apply("nb_p", "q", {"A": "separate"})
    assert set(_obs(nb["path"])["imageid"].astype(str)) == {"A", "B"}
    # Pieces of one sample keeps the names: it goes ahead.
    assert pieces.apply("nb_p", "q", {"A": "same"})["changed"] is True


def test_pieces_of_one_sample_label_each_cell_and_key_the_spatial_steps(nb):
    pieces.apply("nb_p", "q", {"A": "same"})
    obs = _obs(nb["path"])
    assert set(obs["imageid"].astype(str)) == {"A", "B"}
    assert set(obs.loc[obs["imageid"] == "A", "section"].astype(str)) == {"A_s1", "A_s2"}
    assert set(obs.loc[obs["imageid"] == "B", "section"].astype(str)) == {"B"}
    work = nb["work"]()
    assert nb["doc"]["working"]["image_pieces"] == {} and pieces.spatial_key(work) == "section"
    # The steps that build neighbor graphs key on the piece; a per-image summary keeps the image.
    document = {"cells": [{"id": "q", "tool": "quality", "params": {}}], "context": {"projects": ["A", "B"]},
                "working": nb["doc"]["working"]}
    eff = tools.effective("quality", {"image_qc": False, "cells": False}, work, document, "q")
    keyed = {b["key"]: b["kwargs"]["imageId"] for b in eff["before"]}
    assert keyed == {"sp.detectSections": "imageid", "sp.spatialQcMetrics": "section",
                     "sp.filterSpatialOutliers": "section"}
    assert eff["kwargs"]["imageId"] == "section"
    # The image is still one project, one sample.
    assert images.build(nb["doc"], work)["projects"]["A"]["status"] == "one"
    # The review applies now: the answers are in the data.
    assert pieces.blocked(work, {pieces.KEY: {"answers": {"A": "same"}}}, {"multi": ["A"]}) is None


def test_not_separate_changes_nothing(nb):
    before = Path(nb["path"]).stat().st_mtime_ns
    made = pieces.apply("nb_p", "q", {"A": "one"})
    assert made == {"changed": False, "queued": None, "view": {"view": True}}
    assert Path(nb["path"]).stat().st_mtime_ns == before and nb["ran"] == []
    obs = _obs(nb["path"])
    assert "section" not in obs.columns and "parent_image" not in obs.columns
    assert nb["quality"]["review"]["decisions"][pieces.KEY] == {"answers": {"A": "one"}}
    assert pieces.blocked(nb["work"](), nb["quality"]["review"]["decisions"], {"multi": ["A"]}) is None


def test_fragments_are_removed_by_passed_quality(nb):
    _answer(nb, "one", {pieces.FRAGMENTS: {"choice": "exclude"}})
    made = qcreview.apply("nb_p", "q", nb["quality"]["review"]["decisions"])
    assert made["impact"]["excluded"] == FRAGMENT
    step = next(c for c in nb["doc"]["cells"] if c["id"] == made["subset"])
    assert step["params"]["name"] == "Passed quality" and "Tissue fragments" in step["params"]["review"]["words"]
    kept = sm.tl.subset(str(nb["path"]), where=step["params"]["where"], countOnly=True, streamData=False, verbose=False)
    assert kept == len(nb["obs"]) - FRAGMENT == made["impact"]["kept"]


def test_the_fragment_size_moves_with_the_review(nb):
    def flagged():
        ledger = qcreview.state("nb_p", "q")["ledger"]
        bit = next(f for f in ledger["findings"] if f["id"] == pieces.FRAGMENTS)["bit"]
        return sum(r[3] for r in ledger["rows"] if (r[1] >> bit) & 1)

    assert flagged() == FRAGMENT
    notebooks._apply(nb["doc"], {"op": "set_review", "id": "q", "run_id": "rq", "decisions": {}, "fragments_under": 20})
    assert nb["quality"]["review"]["fragments_under"] == 20 and flagged() == 0
    assert qcreview.state("nb_p", "q")["pieces"]["under"] == 20
    with pytest.raises(RunError, match="between"):
        notebooks._apply(nb["doc"], {"op": "set_review", "id": "q", "run_id": "rq", "decisions": {},
                                     "fragments_under": 0})


def test_the_pieces_map_colours_each_piece(nb):
    png = pieces.map_png("nb_p", "q", "A", under=200, drop=True, size=200)
    from io import BytesIO

    from PIL import Image

    picture = np.asarray(Image.open(BytesIO(png)))
    colours = {tuple(c) for c in picture.reshape(-1, 4)[picture.reshape(-1, 4)[:, 3] > 0][:, :3]}
    # Two pieces in two colours, and the fragment in light grey.
    assert (209, 213, 219) in colours and len(colours) == 3
    with pytest.raises(RunError):
        pieces.map_png("nb_p", "q", "Z")


def test_a_new_prepare_keeps_the_split(tmp_path, nb):
    pieces.apply("nb_p", "q", {"A": "separate"})
    previous = nb["doc"]["working"]
    nb["sheet"]["rows"]["A_s2"] = {"patient": "p9"}  # edited after the split
    # What a new Prepare writes: the images as they come from the tables, no split.
    fresh, _ = cells(tmp_path, "fresh.h5ad", detect=False)
    made = working._pieces_again(str(fresh), previous, "imageid", lambda m: None,
                                 metadata={"columns": ["patient"], "rows": dict(nb["sheet"]["rows"])})
    assert made["image_pieces"] == {"A_s1": "A", "A_s2": "A"}
    assert made["pieces"]["answers"] == {"A": "separate"}
    obs = _obs(fresh)
    assert set(obs["imageid"].astype(str)) == {"A_s1", "A_s2", "B"}
    # The same pieces, the same names: the cells of each piece are those of before.
    before = _obs(nb["path"])
    assert (obs["imageid"].astype(str).values == before["imageid"].astype(str).values).all()
    assert set(obs.loc[obs["imageid"] == "A_s2", "patient"].astype(str)) == {"p9"}
    # Nothing carried, nothing done.
    assert working._pieces_again(str(fresh), {}, "imageid", lambda m: None) == {}


def test_prepare_applies_the_pieces_again_on_both_of_its_paths():
    import inspect

    source = inspect.getsource(working.prepare)
    assert source.count("_pieces_again(") == 2
