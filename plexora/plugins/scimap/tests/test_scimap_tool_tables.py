"""Another tool's export added from the notebook's start page."""

import numpy as np
import polars as pl

from plexora.plugins.scimap.server import table_inspect
from plexora.server.models.project import Project
from plexora.server.utils.pixel_scale import pixel_size


def _halo(folder, images=("A.tif", "B.tif")):
    n = 40
    rows = [pl.DataFrame({
        "Image Location": [f"D:\\study\\{image}"] * n, "Analysis Region": ["Layer 1"] * n, "Object Id": range(n),
        "XMin": np.arange(n) * 10, "XMax": np.arange(n) * 10 + 8, "YMin": np.arange(n) * 5, "YMax": np.arange(n) * 5 + 8,
        "CD8 Positive Classification": [0, 1] * (n // 2), "CD8 Cell Intensity": np.arange(n) * 1.5,
        "CD8 Nucleus Intensity": np.arange(n) * 1.0, "PanCK Cell Intensity": np.arange(n) * 2.5}) for image in images]
    path = folder / "study.csv"
    pl.concat(rows).write_csv(path)
    return path


def test_the_page_says_which_tool_and_offers_its_images(tmp_path):
    table = table_inspect.inspect(str(_halo(tmp_path)))["tables"][0]
    assert table["tool"] == "HALO" and table["markers"] == 2 and table["cells"] == 80 and not table["error"]
    assert table["image_column"] == "Image Location" and table["image_count"] == 2


def test_each_image_is_a_project_with_plain_markers(tmp_path):
    from plexora.api import records

    path = _halo(tmp_path)
    made = records.create_table_project(str(path), split_by="Image Location")
    assert made["projects"] == ["study A", "study B"]
    for name in made["projects"]:
        spec = Project.find(name).dataset
        assert list(spec.columns.markers) == ["CD8", "PanCK"] and spec.roles.cell_id == "CellID"
        frame = pl.read_parquet(spec.src)
        assert frame.height == 40 and frame["X_centroid"][1] == 14.0


def test_microns_with_no_image_are_their_own_scale(tmp_path):
    from plexora.api import records

    n = 30
    path = tmp_path / "measurements.tsv"
    pl.DataFrame({"Image": ["S1.tif"] * n, "Object ID": [f"a-{i}" for i in range(n)],
                  "Centroid X µm": np.arange(n) * 5.0, "Centroid Y µm": np.arange(n) * 7.0,
                  "CD8: Cell: Mean": np.arange(n) * 1.0}).write_csv(path, separator="\t")
    name = records.create_table_project(str(path))["projects"][0]
    assert pixel_size(Project.find(name))["value"] == 1.0
    assert pl.read_parquet(Project.find(name).dataset.src)["X_centroid"][1] == 5.0


def test_a_sample_sheet_beside_the_tables_is_no_cell_table(tmp_path):
    _halo(tmp_path)
    pl.DataFrame({"core": ["A", "B"], "patient": ["P1", "P2"], "age": [60, 71]}).write_csv(tmp_path / "samples.csv")
    found = table_inspect.inspect(str(tmp_path))
    assert [t["name"] for t in found["tables"]] == ["study"] and found["other"]["examples"] == ["samples.csv"]
    assert not found["plan"]["warnings"]
