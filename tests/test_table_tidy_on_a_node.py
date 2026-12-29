"""Another tool's cell table held by a data node: the node makes the tidy copy, on its own disk."""

import numpy as np
import polars as pl
import pytest
from tests.node_harness import node_process, register  # noqa: F401
from tests.test_table_tidy import _qupath, slide  # noqa: F401

import plexora
from plexora import nodes
from plexora.server.models import data_model
from plexora.server.models.project import Project
from plexora.server.routes import import_routes


def _cells(name):
    """The project's table as the viewer has it."""
    data_model.load_datasource(name, reload=True)
    return Project.find(name).dataset, data_model.datasource


@pytest.fixture
def served(slide, node_process):  # noqa: F811
    folder, centers, labels = slide
    table = _qupath(folder, centers, images=("S1.ome.tif", "S2.ome.tif"))
    node = node_process(f"table:cells={table}", f"segmentation:mask={folder / 'S2_mask.tif'}")
    register("testnode", node)
    plexora.create_project(folder / "S2.ome.tif", name="far")
    return folder, centers, labels, table


def _choose(name):
    return import_routes.replace_project_data(
        name, "node://testnode/cells", {"subset_column": "Image", "subset_value": "S2.ome.tif"})


def test_a_nodes_table_of_two_images_opens_as_one_images_cells(served):
    _, centers, labels, table = served
    before = table.read_bytes()
    assert nodes.inspect_table("testnode", "cells")["images"]["values"] == ["S1.ome.tif", "S2.ome.tif"]
    _choose("far")
    spec, frame = _cells("far")
    assert list(spec.columns.markers) == ["DAPI", "CD8"] and frame.height == 100
    assert (spec.roles.cell_id, spec.roles.x, spec.roles.y) == ("CellID", "X_centroid", "Y_centroid")
    assert np.allclose(frame["X_centroid"], centers[:, 0]) and frame["CellID"].to_list() == list(range(1, 101))
    assert set(frame["imageid"]) == {"S2"} and "Object ID" in spec.columns.metadata
    # The mask, served by the same node: the cells take its labels.
    import_routes.attach_segmentation("far", "node://testnode/mask")
    spec, frame = _cells("far")
    assert frame["CellID"].to_list() == labels.tolist()
    assert spec.derived["tidy"]["cell_id"]["mask"] == "S2_mask.tif"
    assert table.read_bytes() == before


def test_the_mask_can_be_there_first(served):
    _, _, labels, _ = served
    import_routes.attach_segmentation("far", "node://testnode/mask")
    _choose("far")
    assert _cells("far")[1]["CellID"].to_list() == labels.tolist()


def test_a_tables_answers_survive_the_way_to_a_node_and_back(slide, node_process):  # noqa: F811
    folder, centers, _ = slide
    table = _qupath(folder, centers)
    plexora.create_project(folder / "S1.ome.tif", name="moves", data=table)
    here = _cells("moves")[1]
    register("testnode", node_process(f"table:cells={table}"))
    nodes.attach_table("moves", "testnode", "cells")
    spec, there = _cells("moves")
    assert spec.src == "node://testnode/cells" and list(spec.columns.markers) == ["DAPI", "CD8"]
    assert there["X_centroid"].to_list() == here["X_centroid"].to_list()
    nodes.detach("moves", "table", str(table))
    spec, back = _cells("moves")
    assert spec.src.endswith(".parquet") and back["CellID"].to_list() == here["CellID"].to_list()


def test_a_node_from_before_this_reads_the_file_as_written(served, monkeypatch):
    real = nodes.http.json_request

    def old(*args, **kwargs):
        answer = real(*args, **kwargs)
        answer.pop("tidy", None)
        return answer

    monkeypatch.setattr(nodes.http, "json_request", old)
    with pytest.raises(ValueError, match="Update Plexora on data node 'testnode'"):
        _choose("far")
    nodes.attach_table("far", "testnode", "cells", reload=False)
    spec = Project.find("far").dataset
    assert spec.roles.x == "Centroid X µm" and "tidy" not in spec.derived


def test_an_ordinary_table_on_a_node_is_read_where_it_is(slide, node_process):  # noqa: F811
    folder, centers, labels = slide
    path = folder / "cells.csv"
    pl.DataFrame({"CD8": [1.0] * 100, "X_centroid": centers[:, 0], "Y_centroid": centers[:, 1],
                  "Area": [9] * 100}).write_csv(path)
    register("testnode", node_process(f"table:cells={path}", f"segmentation:mask={folder / 'S1_mask.tif'}"))
    plexora.create_project(folder / "S1.ome.tif", name="as-is")
    import_routes.replace_project_data("as-is", "node://testnode/cells")
    spec, _ = _cells("as-is")
    assert spec.type == "csv" and "tidy" not in spec.derived and spec.roles.cell_id is None
    import_routes.attach_segmentation("as-is", "node://testnode/mask")
    spec, frame = _cells("as-is")
    assert spec.roles.cell_id == "CellID" and frame["CellID"].to_list() == labels.tolist()
