"""Another tool's cell table, a study's table of many images, and cells given their mask's labels."""

import numpy as np
import polars as pl
import pytest
import tifffile

import plexora
from plexora.server.models import table_tidy
from plexora.server.models.project import Project
from plexora.server.routes import import_routes

SIDE = 240


@pytest.fixture
def slide(tmp_path):
    """A slide whose mask numbers its cells in no order a table would: `(folder, centers, labels)`."""
    rng = np.random.default_rng(3)
    centers = np.array([(12 + 24 * c, 12 + 24 * r) for r in range(10) for c in range(10)], dtype=float)
    labels = rng.permutation(np.arange(1, 101)) + 500
    mask = np.zeros((SIDE, SIDE), dtype=np.uint32)
    for (x, y), label in zip(centers.astype(int), labels):
        mask[y - 7:y + 8, x - 7:x + 8] = label
    folder = tmp_path / "in"
    folder.mkdir()
    image = np.stack([(mask > 0).astype(np.uint16) * 900 + 50, rng.integers(0, 500, mask.shape, dtype=np.uint16)])
    for name in ("S1", "S2"):
        tifffile.imwrite(folder / f"{name}.ome.tif", image, tile=(64, 64), metadata={
            "axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "µm",
            "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "µm", "Channel": {"Name": ["DAPI", "CD8"]}})
        tifffile.imwrite(folder / f"{name}_mask.tif", mask)
    return folder, centers, labels


def _qupath(folder, centers, images=("S1.ome.tif",), name="measurements.tsv", scale=0.5):
    n = len(centers)
    frames = [pl.DataFrame({
        "Image": [image] * n, "Object ID": [f"{image}-{i}" for i in range(n)], "Classification": ["CD8"] * n,
        "Centroid X µm": centers[:, 0] * scale, "Centroid Y µm": centers[:, 1] * scale,
        "Cell: Area µm^2": [50.0] * n, "DAPI: Cell: Mean": np.arange(n) + 1.5, "CD8: Cell: Mean": np.arange(n) + 0.5,
        "CD8: Nucleus: Mean": np.arange(n) * 2.0}) for image in images]
    path = folder / name
    pl.concat(frames).write_csv(path, separator="\t")
    return path


def _table(name):
    spec = Project.find(name).dataset
    return spec, pl.read_parquet(spec.src)


def test_a_qupath_table_opens_with_plain_markers_pixels_and_the_masks_labels(slide):
    folder, centers, labels = slide
    table = _qupath(folder, centers)
    before = table.read_bytes()
    plexora.create_project(folder / "S1.ome.tif", name="qp", data=table, segmentation=folder / "S1_mask.tif")
    spec, frame = _table("qp")
    assert list(spec.columns.markers) == ["DAPI", "CD8"]
    assert (spec.roles.cell_id, spec.roles.x, spec.roles.y) == ("CellID", "X_centroid", "Y_centroid")
    assert np.allclose(frame["X_centroid"], centers[:, 0])
    assert frame["CellID"].to_list() == labels.tolist()
    record = spec.derived["tidy"]
    assert record["tool"] == "qupath" and record["cell_id"] == {
        "mask": "S1_mask.tif", "from": "mask", "cells": 100, "on_label": 100}
    assert table.read_bytes() == before


def test_the_mask_can_come_after_the_table(slide):
    folder, centers, labels = slide
    plexora.create_project(folder / "S1.ome.tif", name="later")
    import_routes.replace_project_data("later", str(_qupath(folder, centers)))
    spec, frame = _table("later")
    assert frame["CellID"].to_list() == list(range(1, 101)) and spec.derived["tidy"]["cell_id"] == {"numbered": True}
    import_routes.attach_segmentation("later", str(folder / "S1_mask.tif"))
    assert _table("later")[1]["CellID"].to_list() == labels.tolist()


def test_one_table_of_two_images_gives_each_project_its_own_cells(slide):
    folder, centers, _ = slide
    table = _qupath(folder, centers, images=("S1.ome.tif", "S2.ome.tif"))
    assert table_tidy.images_in(table, "csv") == {"column": "Image", "values": ["S1.ome.tif", "S2.ome.tif"]}
    plexora.create_project(folder / "S2.ome.tif", name="two", data=table,
                           subset={"column": "Image", "value": "S2.ome.tif"})
    spec, frame = _table("two")
    assert frame.height == 100 and set(frame["Object ID"].str.slice(0, 2)) == {"S2"}
    assert spec.derived["tidy"]["rows"] == {"column": "Image", "value": "S2.ome.tif"}


def test_a_plain_table_of_two_images_keeps_its_columns(slide):
    folder, centers, _ = slide
    path = folder / "cohort.csv"
    pl.DataFrame({"CellID": list(range(1, 101)) * 2, "CD8": [1.0] * 200, "X_centroid": [*centers[:, 0]] * 2,
                  "Y_centroid": [*centers[:, 1]] * 2, "sample": ["007"] * 100 + ["7"] * 100}).write_csv(path)
    plexora.create_project(folder / "S1.ome.tif", name="plain", data=path, subset="sample=007")
    spec, frame = _table("plain")
    assert frame.columns == ["CellID", "CD8", "X_centroid", "Y_centroid", "sample"] and frame.height == 100
    assert set(frame["sample"]) == {"007"} and spec.roles.cell_id == "CellID"


def test_an_ordinary_table_is_copied_as_it_is(slide):
    folder, centers, _ = slide
    path = folder / "cells.csv"
    pl.DataFrame({"CellID": range(1, 101), "CD8": [1.0] * 100, "X_centroid": centers[:, 0],
                  "Y_centroid": centers[:, 1], "Area": [9] * 100}).write_csv(path)
    assert table_tidy.prepare(path, folder, "csv", image="S1") is None
    plexora.create_project(folder / "S1.ome.tif", name="ordinary", data=path, segmentation=folder / "S1_mask.tif")
    spec = Project.find("ordinary").dataset
    # It has a cell id of its own, which is the user's to correct (table_correction).
    assert spec.type == "csv" and "tidy" not in spec.derived


def test_an_ordinary_table_without_a_cell_id_gets_the_masks(slide):
    folder, centers, labels = slide
    path = folder / "cells.csv"
    pl.DataFrame({"CD8": [1.0] * 100, "X_centroid": centers[:, 0], "Y_centroid": centers[:, 1]}).write_csv(path)
    before = path.read_bytes()
    plexora.create_project(folder / "S1.ome.tif", name="noid", data=path, segmentation=folder / "S1_mask.tif")
    spec, frame = _table("noid")
    assert spec.roles.cell_id == "CellID" and frame["CellID"].to_list() == labels.tolist()
    assert "CellID" in spec.columns.metadata and list(spec.columns.markers) == ["CD8"]
    assert path.read_bytes() == before


def test_cells_of_another_segmentation_are_not_forced_onto_the_mask(slide):
    folder, _, _ = slide
    scattered = np.random.default_rng(1).uniform(0, SIDE, (100, 2))
    plexora.create_project(folder / "S1.ome.tif", name="other", data=_qupath(folder, scattered),
                           segmentation=folder / "S1_mask.tif")
    spec, frame = _table("other")
    assert frame["CellID"].to_list() == list(range(1, 101)) and spec.derived["tidy"]["cell_id"] == {"numbered": True}


def test_halo_ids_that_are_not_the_masks_make_way_for_the_masks(slide):
    folder, centers, labels = slide
    path = folder / "halo.csv"
    pl.DataFrame({"Image Location": ["\\\\srv\\S1.ome.tif"] * 100, "Analysis Region": ["a"] * 100,
                  "Object Id": range(100), "XMin": centers[:, 0] - 7, "XMax": centers[:, 0] + 7,
                  "YMin": centers[:, 1] - 7, "YMax": centers[:, 1] + 7,
                  "CD8 Cell Intensity": [1.0] * 100}).write_csv(path)
    plexora.create_project(folder / "S1.ome.tif", name="halo", data=path, segmentation=folder / "S1_mask.tif")
    _, frame = _table("halo")
    assert frame["CellID"].to_list() == labels.tolist() and frame["Object Id"].to_list() == list(range(100))


def test_positions_in_an_unstated_unit_are_scaled_when_only_one_scale_fits(slide):
    folder, centers, labels = slide
    path = folder / "inform.txt"
    pl.DataFrame({"Sample Name": ["S1"] * 100, "Cell ID": range(1, 101), "Cell X Position": centers[:, 0] * 0.5,
                  "Cell Y Position": centers[:, 1] * 0.5, "Phenotype": ["#N/A"] * 100,
                  "Entire Cell CD8 (Opal 520) Mean (Normalized Counts, Total Weighting)": [1.0] * 100},
                 ).write_csv(path, separator="\t")
    plexora.create_project(folder / "S1.ome.tif", name="inform", data=path, segmentation=folder / "S1_mask.tif")
    spec, frame = _table("inform")
    assert np.allclose(frame["X_centroid"], centers[:, 0]) and frame["CellID"].to_list() == labels.tolist()
    assert frame["Cell ID"].to_list() == list(range(1, 101)) and spec.derived["tidy"]["unit"] == "px"


def test_columns_named_in_the_files_own_words_are_found(slide):
    folder, centers, _ = slide
    plexora.create_project(folder / "S1.ome.tif", name="named", data=_qupath(folder, centers),
                           x="Centroid X µm", y="Centroid Y µm", markers=["CD8: Cell: Mean"])
    spec = Project.find("named").dataset
    assert spec.roles.x == "X_centroid" and list(spec.columns.markers) == ["CD8"]


def test_no_two_cells_share_a_label_and_the_rest_are_numbered_after_the_masks_last():
    labels = np.array([5, 5, 0, 9])
    assert table_tidy.own_labels(labels).tolist() == [True, False, False, True]
    assert table_tidy.ids_from(labels).tolist() == [5, 10, 11, 9]


def test_a_middle_just_outside_its_own_cell_still_finds_it():
    plane = np.zeros((50, 50), dtype=np.uint16)
    plane[10:20, 10:20] = 4
    assert table_tidy.labels_at(plane, [15, 21, 30, -1, np.nan], [15, 15, 30, 5, 5]).tolist() == [4, 4, 0, 0, 0]


def test_one_images_rows_are_typed_right_when_a_fraction_comes_late(tmp_path):
    from plexora.server.models.adapters.flat_table import read_flat_rows

    n = 12_000
    path = tmp_path / "late.csv"
    path.write_text("sample,CD8\n" + "".join(f"{'007' if i % 2 else '7'},{i}\n" for i in range(n)) + "007,0.5\n")
    frame = read_flat_rows(path, "csv", "sample", "007")
    assert frame.height == n // 2 + 1 and frame["CD8"][-1] == 0.5 and set(frame["sample"]) == {"007"}


def test_cells_with_labels_and_no_positions_are_placed_by_the_mask(slide):
    folder, centers, labels = slide
    path = folder / "intensities.csv"
    pl.DataFrame({"Object": labels, "CD8": np.arange(100) * 1.0, "PanCK": np.arange(100) * 2.0}).write_csv(path)
    plexora.create_project(folder / "S1.ome.tif", name="placed", data=path)
    spec = Project.find("placed").dataset
    assert spec.roles.x is None and spec.roles.cell_id == "Object"
    import_routes.attach_segmentation("placed", str(folder / "S1_mask.tif"))
    spec, frame = _table("placed")
    assert (spec.roles.x, spec.roles.y, spec.roles.cell_id) == ("X_centroid", "Y_centroid", "Object")
    assert np.allclose(frame["X_centroid"], centers[:, 0]) and np.allclose(frame["Y_centroid"], centers[:, 1])
    assert set(spec.columns.markers) == {"CD8", "PanCK"}


def test_the_middles_of_labels_that_cross_squares(monkeypatch):
    monkeypatch.setattr(table_tidy, "_BLOCK", 16)
    mask = np.zeros((50, 70), dtype=np.uint32)
    mask[10:30, 12:41] = 7
    mask[40:45, 60:70] = 9
    x, y = table_tidy.label_middles(mask)
    assert (x[7], y[7], x[9], y[9]) == (26.0, 19.5, 64.5, 42.0) and np.isnan(x[8])


@pytest.mark.parametrize("name", ["Object", "mask_label", "Nr_7", "id"])
def test_the_tables_own_cell_id_is_found_without_a_mask(slide, name):
    folder, centers, labels = slide
    order = np.argsort(labels)
    path = folder / "cells.csv"
    pl.DataFrame({name: labels[order], "CD8": np.arange(100) % 7, "X_centroid": centers[order, 0],
                  "Y_centroid": centers[order, 1], "label": ["Tumor", "Stroma"] * 50}).write_csv(path)
    plexora.create_project(folder / "S1.ome.tif", name="own", data=path)
    spec = Project.find("own").dataset
    assert spec.roles.cell_id == ("CellID" if name == "id" else name) and list(spec.columns.markers) == ["CD8"]
    frame = pl.read_parquet(spec.src) if name == "id" else pl.read_csv(spec.src)
    assert frame[spec.roles.cell_id].to_list() == labels[order].tolist()


def test_an_index_called_id_numbers_rows_not_cells(slide):
    folder, centers, _ = slide
    path = folder / "indexed.csv"
    pl.DataFrame({"id": range(100), "CD8": [1.0] * 100, "X_centroid": centers[:, 0],
                  "Y_centroid": centers[:, 1]}).write_csv(path)
    assert table_tidy.prepare(path, folder, "csv", image="S1") is None


def test_import_samples_gives_each_image_picked_its_cells_of_a_shared_table(slide):
    """The home page's Import sample and Import samples: two images, their
    masks and one QuPath table of both, picked together."""
    folder, centers, labels = slide
    table = _qupath(folder, centers, images=("S1.ome.tif", "S2.ome.tif"))
    picks = [str(folder / name) for name in ("S1.ome.tif", "S1_mask.tif", "S2.ome.tif", "S2_mask.tif")]
    client = plexora.app.test_client()
    found = client.post("/import/inspect", json={"paths": [*picks, str(table)]})
    assert found.status_code == 200, found.data[:400]
    for index, image in enumerate(("S1", "S2")):
        made = client.post("/import/sample", json={"paths": [*picks, str(table)], "index": index, "name": f"pick{image}"})
        assert made.status_code == 200, made.data[:400]
        spec, frame = _table(f"pick{image}")
        assert set(frame["Object ID"].str.slice(0, 2)) == {image}
        assert frame["CellID"].to_list() == labels.tolist() and list(spec.columns.markers) == ["DAPI", "CD8"]


def test_a_table_dropped_on_an_open_image_is_read_the_same_way(slide):
    folder, centers, labels = slide
    plexora.create_project(folder / "S2.ome.tif", name="open", segmentation=folder / "S2_mask.tif")
    table = _qupath(folder, centers, images=("S1.ome.tif", "S2.ome.tif"))
    added = plexora.app.test_client().post("/import/layers", json={"sample": "open", "paths": [str(table)]})
    assert added.status_code == 200, added.data[:400]
    _, frame = _table("open")
    assert frame.height == 100 and frame["CellID"].to_list() == labels.tolist()
