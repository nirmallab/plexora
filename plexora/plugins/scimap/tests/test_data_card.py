"""A1 data facts and the "Here is your data" card (WP04).

The coordinates' unit comes from a record (the SCIMAP Pro reader's, kept by Prepare), never from a ratio;
it is checked against the cells' spacing on every position (3-30 µm), and asked about with a picture when
it is out of that band. What each matrix holds and the control probes come from the reader record too. A
QC flag column is never the image column. One card says all of it and is confirmed once; results already
in the file are used only when the person says so, and then take their role.
"""

from __future__ import annotations

import gzip
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import datacard, facts, tools, working

XENIUM_INFO = {"type": "parquet", "bundles": [{"format": "xenium", "root": "/runs/x"}], "pixel_size_effective": 0.2125}


def _grid(n_side, step, jitter=0.0, seed=0):
    rng = np.random.default_rng(seed)
    xs, ys = np.meshgrid(np.arange(n_side) * step, np.arange(n_side) * step)
    xy = np.column_stack([xs.ravel(), ys.ravel()]).astype(float)
    return xy + rng.uniform(-jitter, jitter, xy.shape)


# -- the unit, from a record ---------------------------------------------------------------------------------------

def test_biologist_02_a_xenium_project_is_in_micrometres_not_the_images_pixels():
    context = facts.context_for(XENIUM_INFO)
    assert context["coordinate_unit"] == "um" and context["microns_per_unit"] == 1.0
    # A segmentation table of an image stays in that image's pixels.
    table = facts.context_for({"type": "csv", "pixel_size_effective": 0.65})
    assert table["coordinate_unit"] == "px" and table["microns_per_unit"] == 0.65
    # After Prepare the working record decides, and a person's change is marked as theirs.
    prepared = facts.context_for(XENIUM_INFO, working={"path": "/w.h5ad", "coordinates": "um"})
    assert prepared["coordinate_unit"] == "um" and prepared["by"]["coordinate_unit"] == "decision"
    changed = facts.context_for(XENIUM_INFO, working={"path": "/w.h5ad", "coordinates": "px",
                                                     "coordinates_by": "user"})
    assert changed["coordinate_unit"] == "px" and changed["by"]["coordinate_unit"] == "user"
    assert changed["microns_per_unit"] == 0.2125


def test_computational_r4_02_the_check_converts_with_the_recorded_scale_not_a_ratio():
    # BIOLOGIST-02's cells: 6.8 units apart. As µm they are cell-sized; as 0.2125 µm pixels they are not.
    ok = facts.plausibility(6.8, "um", 1.0, pixel_size=0.2125)
    assert ok["state"] == "ok" and ok["spacing_um"] == pytest.approx(6.8)
    wrong = facts.plausibility(6.8, "px", 0.2125, pixel_size=0.2125)
    assert wrong["state"] == "check" and wrong["spacing_um"] == pytest.approx(1.445, abs=1e-3)
    assert wrong["suggest"] == "um" and "Check" not in wrong["why"]
    assert {r["unit"]: r["plausible"] for r in wrong["readings"]} == {"um": True, "px": False}


def test_beginner_r4_04_the_band_is_3_to_30_micrometres():
    assert facts.SPACING_BAND_UM == (3.0, 30.0)
    # 32 px at 0.2125 µm/px is 6.8 µm: in the band.
    assert facts.plausibility(32, "px", 0.2125)["state"] == "ok"
    assert facts.plausibility(2.5, "um", 1.0)["state"] == "check"
    assert facts.plausibility(45, "um", 1.0)["state"] == "check"
    # Pixels with no pixel size cannot be checked, and nothing is guessed from the numbers.
    unknown = facts.plausibility(14, "px", None)
    assert unknown["state"] == "unknown" and unknown["suggest"] is None


def test_advqa_r4_15_spacing_is_read_on_every_position_and_skipped_for_spots():
    xy = _grid(120, 10.0, jitter=0.5)
    every = facts.spacing(xy, probes=500)
    assert every["median"] == pytest.approx(10.0, rel=0.08) and every["cells"] == len(xy)
    # A sample of the positions puts the cells further apart: the check must not run on one.
    rng = np.random.default_rng(1)
    scattered = rng.uniform(0, 1200, (14_400, 2))
    whole = facts.spacing(scattered, probes=2_000)["median"]
    sampled = facts.spacing(scattered[rng.choice(len(scattered), len(scattered) // 3, replace=False)])["median"]
    assert sampled > whole * 1.5
    # Images in one plane are measured apart.
    two = facts.spacing(np.vstack([xy, xy + 0.1]), groups=["a"] * len(xy) + ["b"] * len(xy))
    assert set(two["per_image"]) == {"a", "b"} and two["median"] == pytest.approx(10.0, rel=0.08)
    assert facts.plausibility(55.0, "um", 1.0, mode="st-spot")["state"] == "skip"
    assert facts.plausibility(8.0, "um", 1.0, mode="st-bin")["state"] == "skip"


def test_advqa_r4_15_a_sampled_prepare_records_the_spacing_of_every_cell(tmp_path):
    n = 2500
    rng = np.random.default_rng(3)
    xy = _grid(50, 20.0, jitter=1.0)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": xy[:, 0], "Y_centroid": xy[:, 1]})
    path = tmp_path / "cells.csv"
    frame.assign(CD3=rng.lognormal(5, 1, n)).to_csv(path, index=False)
    info = {"project": "p", "type": "csv", "src": str(path),
            "roles": {"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid"}}
    found = working._table_spacing(info)
    assert found["cells"] == n and found["median"] == pytest.approx(20.0, rel=0.1)
    joined = working._joined_spacing([{"spacing": working._named(found, "p")}])
    assert list(joined["per_image"]) == ["p"] and joined["measured"].startswith("every position")


# -- matrix kinds and feature roles, from the reader -----------------------------------------------------------------

def test_architect_r4_10_the_working_record_keeps_the_readers_own_record():
    fields = working._reader_fields({
        "reader": "readXenium", "coordinate_unit": "um", "microns_per_unit": 1.0, "matrix": {"X": "counts"},
        "controls": {"names": ["NegControlProbe_1", "BLANK_0001"], "types": ["Negative Control Probe",
                                                                             "Blank Codeword"],
                     "where": "obsm", "obsm": "controls"}})
    assert fields["coordinates"] == "um" and fields["coordinates_from"] == "reader"
    assert fields["matrix"] == {"X": "counts"} and fields["controls"]["n"] == 2
    assert working._reader_fields({"reader": "readIntensityTable", "controls": None}) == {"reader": "readIntensityTable"}
    # The matrix kind falls back to what Prepare knows when the reader recorded none.
    assert datacard.matrix_kinds({"x_logged": True}) == {"X": "log"}
    assert datacard.matrix_kinds({"matrix": {"X": "counts"}, "x_logged": False}) == {"X": "counts"}


def _xenium_run(root):
    folder = root / "run" / "cell_feature_matrix"
    folder.mkdir(parents=True)
    rows = [("ENSG1", "CD3E", "Gene Expression"), ("ENSG2", "NEGR1", "Gene Expression"),
            ("N1", "NegControlProbe_00042", "Negative Control Probe"), ("B1", "BLANK_0006", "Blank Codeword"),
            ("U1", "UnassignedCodeword_0001", "Unassigned Codeword")]
    with gzip.open(folder / "features.tsv.gz", "wt") as handle:
        handle.write("".join("\t".join(r) + "\n" for r in rows))
    return root / "run"


def test_beginner_06_a_xenium_runs_control_probes_are_not_genes(tmp_path):
    from plexora.plugins.scimap.server import context as ctx

    pytest.importorskip("scimappro._controls")
    roles = ctx.run_feature_roles(_xenium_run(tmp_path))
    assert roles["genes"] == ["CD3E", "NEGR1"]
    assert roles["controls"] == ["NegControlProbe_00042", "BLANK_0006", "UnassignedCodeword_0001"]
    assert ctx.run_features(tmp_path / "run") == ["CD3E", "NEGR1"]


# -- the image column ----------------------------------------------------------------------------------------------

def test_qa_data_10_a_qc_flag_column_is_never_the_image_column(tmp_path):
    from plexora import api
    from plexora.server.models.adapters.anndata_adapter import is_multi_image_identifier, looks_like_result

    verdicts = ["background", "background_review", "review"]
    assert looks_like_result("spatialOutlier_2_image_region", verdicts)
    assert looks_like_result("my_image_flag", ["keep", "review"])
    assert not is_multi_image_identifier("spatialOutlier_2_image_region", 3, values=verdicts)
    assert is_multi_image_identifier("imageid", 2, values=["s1", "s2"])
    n = 60
    obs = pd.DataFrame({"section_id": ["b015"] * n,
                        "spatialOutlier_2_image_region": pd.Categorical(np.array(verdicts * 20)),
                        "spatialOutlier_3_image_region": pd.Categorical(np.array(["keep", "review"] * 30))},
                       index=[str(i) for i in range(n)])
    adata = ad.AnnData(np.ones((n, 3), dtype=np.float32), obs=obs)
    adata.obsm["spatial"] = np.random.default_rng(0).uniform(0, 100, (n, 2))
    adata.write_h5ad(tmp_path / "crc.h5ad")
    # One image: no split is asked for, and none is offered by a QC column.
    assert api.preview_table(str(tmp_path / "crc.h5ad"))["images"] == {}


# -- adoption ------------------------------------------------------------------------------------------------------

def _analysed(path, n=200):
    rng = np.random.default_rng(0)
    obs = pd.DataFrame({"imageid": pd.Categorical(["a"] * n),
                        "leiden": pd.Categorical(rng.integers(0, 4, n).astype(str)),
                        "notes": pd.Categorical(rng.choice(["x", "y"], n)),
                        "X_centroid": rng.uniform(0, 1000, n), "Y_centroid": rng.uniform(0, 1000, n)},
                       index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(rng.random((n, 4)).astype(np.float32), obs=obs)
    adata.obsm["X_umap"] = rng.random((n, 2))
    adata.obsm["controls"] = rng.random((n, 3))  # the reader's set-aside probes: data, not a result
    adata.obsm["spatial"] = rng.random((n, 2))
    adata.write_h5ad(path)
    columns = [{"name": "imageid", "kind": "category", "n": 1}, {"name": "leiden", "kind": "category", "n": 4},
               {"name": "notes", "kind": "category", "n": 2}]
    return {"exists": True, "path": str(path), "columns": columns, "image_column": "imageid",
            "x_column": "X_centroid", "y_column": "Y_centroid", "n_cells": n, "images": ["a"],
            "markers": ["CD3", "CD4", "CD8", "CD20"], "coordinates": "px", "pixel_size": {"a": 0.65},
            "x_logged": True, "mode": "copy", "prepared_at": 1.0}


def test_owner_plan_4_5_results_in_the_file_are_offered_and_take_their_role_once_adopted(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _analysed(tmp_path / "w.h5ad")
    document = {"cells": []}
    found = {c["slot"]: c for c in datacard.adoptable(document, work)}
    assert found["obs:leiden"]["role"] == "clusters" and found["obsm:X_umap"]["role"] == "embedding"
    assert "obs:notes" not in found and "obs:imageid" not in found
    assert "obsm:controls" not in found and "obsm:spatial" not in found
    # Not used until confirmed: the column reads as plain labels.
    assert tools.column_roles(document, work)["leiden"] == "labels"
    document["adopted"] = {"main": {"obs:leiden": {"role": "clusters", "name": "leiden", "label": "clusters (leiden)",
                                                   "from": datacard.FROM_FILE}}}
    assert tools.column_roles(document, work)["leiden"] == "clusters"
    # A step's own result wins over an adoption of the same column.
    document["cells"] = [{"id": "c1", "tool": "neighborhoods",
                          "run": {"status": "done", "effective": {"label": "leiden"}}}]
    assert tools.column_roles(document, work)["leiden"] == "neighborhoods"
    # Run details and the export say where an adopted input came from.
    reader = {"id": "c2", "tool": "markers", "run": {"status": "done", "effective": {"inputs": {"groups": "leiden"}}}}
    assert datacard.adopted_inputs(document, reader) == {"leiden": "the imported file"}
    from plexora.plugins.scimap.server import export

    monkeypatch.setattr(export, "_done_cells", lambda doc: [])
    intro = export._program({"title": "t", "adopted": document["adopted"]}, work)[0][0]
    assert "Used from the imported file" in intro and "leiden (clusters (leiden))" in intro


# -- the card ------------------------------------------------------------------------------------------------------

def test_beginner_r4_05_one_card_says_what_was_read_and_is_confirmed_once(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _analysed(tmp_path / "w.h5ad")
    work["spacing"] = {"median": 15.0, "per_image": {"a": 15.0}, "cells": 200, "measured": "every position"}
    document = {"cells": []}
    card = datacard.build(document, work, "imaging")
    rows = {r["key"]: r for r in card["rows"]}
    assert list(rows) == ["cells", "positions", "values", "features", "existing", "samples"]
    assert rows["cells"]["value"] == "200" and rows["cells"]["note"] == "in 1 image"
    assert rows["positions"]["value"] == "pixels" and rows["positions"]["state"] == "ok"
    assert "9.75 µm at 0.65 µm/px" in rows["positions"]["note"]
    assert rows["values"]["value"] == "log values"
    assert rows["existing"]["action"]["kind"] == "adopt" and "clusters" in rows["existing"]["value"]
    assert rows["samples"]["value"] == "none declared" and rows["samples"]["action"]["label"] == "Add"
    assert card["confirmed"] is False and card["checks"] == 0
    # Confirmed: the same facts stay confirmed; a change to one asks again.
    document["data_card"] = {"signature": card["signature"], "at": 1.0}
    assert datacard.build(document, work, "imaging")["confirmed"] is True
    assert datacard.build(document, {**work, "coordinates": "um"}, "imaging")["confirmed"] is False


def test_biologist_02_out_of_band_positions_are_asked_with_a_picture_never_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _analysed(tmp_path / "w.h5ad")
    # Micrometres recorded as pixels of 0.2125 µm: cells would be 1.4 µm apart.
    work.update(pixel_size={"a": 0.2125}, spacing={"median": 6.8, "per_image": {"a": 6.8}, "cells": 200})
    card = datacard.build({"cells": []}, work, "st-cell")
    positions = next(r for r in card["rows"] if r["key"] == "positions")
    assert positions["state"] == "check" and positions["note"].startswith("Cells would sit 1.4")
    assert card["positions"]["suggest"] == "um" and card["checks"] == 1
    picture = card["positions"]["picture"]
    assert len(picture["x"]) == len(picture["y"]) == 160 and min(picture["x"]) == 0
    features = next(r for r in card["rows"] if r["key"] == "features")
    assert features["value"] == "4 genes" and features["note"] == "no control probes"
    work["controls"] = {"n": 61, "names": ["NegControlProbe_1"]}
    features = next(r for r in datacard.build({"cells": []}, work, "st-cell")["rows"] if r["key"] == "features")
    assert features["note"] == "61 control probes set aside for quality checks"


def test_beginner_r4_05_the_card_end_to_end_confirm_change_unit_and_adopt(client):  # noqa: F811
    from plexora.plugins.scimap.tests.test_scimap_flow import _ok, _run

    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    assert made["view"]["data_card"] is None
    prepare = made["view"]["notebook"]["cells"][0]["id"]
    view, _ = _run(client, nb, prepare)
    card = view["data_card"]
    rows = {r["key"]: r for r in card["rows"]}
    assert rows["cells"]["value"] == "3,000" and rows["values"]["kinds"]["X"] == "log"
    working_record = view["working"]
    assert working_record["coordinates"] == "px" and working_record["matrix"]["raw"] == "intensity"
    assert working_record["spacing"]["cells"] == 3000
    assert rows["positions"]["state"] == "ok" and "no pixel size" in rows["positions"]["note"]
    url = f"/plugins/scimap/api/notebooks/{nb}/data-card"
    confirmed = _ok(client.post(url, json={"action": "confirm"}))["view"]["data_card"]
    assert confirmed["confirmed"] is True
    changed = _ok(client.post(url, json={"action": "unit", "unit": "um"}))["view"]
    assert changed["working"]["coordinates"] == "um" and changed["working"]["coordinates_by"] == "user"
    assert changed["data_type"]["coordinate_unit"] == "um"
    assert changed["data_card"]["confirmed"] is False
    refused = client.post(url, json={"action": "unit", "unit": "mm"})
    assert refused.status_code == 400
    assert client.post(url, json={"action": "adopt", "slots": ["obs:nothing"]}).status_code == 400


from plexora.plugins.scimap.tests.test_scimap_flow import client  # noqa: E402,F401


def test_the_card_is_plain_json(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _analysed(tmp_path / "w.h5ad")
    json.dumps(datacard.build({"cells": []}, work, "imaging"))
