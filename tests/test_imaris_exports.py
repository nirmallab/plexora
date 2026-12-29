"""An Imaris export -- one CSV per measurement, three lines above each header
-- is one cell table everywhere a table can come in."""

from pathlib import Path

import numpy as np
import pytest
import tifffile

from plexora.server.models import dataset_scan, import_proposal, table_tidy
from plexora.server.models.adapters import inspection
from plexora.server.models.adapters.flat_table import read_flat_rows, read_flat_table, readable

N = 40


def _write(folder, name, title, header, rows):
    lines = ["", title, " ==================== ", header + ",", *(row + "," for row in rows), ""]
    (folder / f"{name}_{title.replace(' ', '_')}.csv").write_bytes("\r\n".join(lines).encode())


@pytest.fixture
def study(tmp_path):
    """One image of three named channels at 0.5 microns a pixel, its mask, and its Imaris export."""
    root = tmp_path / "study"
    out = root / "S1_Statistics"
    out.mkdir(parents=True)
    side = 256
    mask = np.zeros((side, side), np.uint16)
    centers = [(16 + 32 * (i % 7), 16 + 32 * (i // 7)) for i in range(N)]
    for i, (x, y) in enumerate(centers):
        mask[y - 5:y + 6, x - 5:x + 6] = i + 11
    image = np.random.default_rng(0).integers(0, 4000, (3, side, side), dtype=np.uint16)
    tifffile.imwrite(root / "S1.ome.tif", image, metadata={
        "axes": "CYX", "Channel": {"Name": ["DAPI", "CD8", "CD3"]}, "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5,
        "PhysicalSizeXUnit": "um", "PhysicalSizeYUnit": "um"})
    tifffile.imwrite(root / "S1_mask.tif", mask)
    _write(out, "S1", "Position", "Position X,Position Y,Position Z,Unit,Category,Collection,Time,ID",
           [f"{x * .5},{y * .5},0,um,Surface,Position,1,{i}" for i, (x, y) in enumerate(centers)])
    for channel in (1, 2, 3):
        _write(out, "S1", f"Intensity Mean Ch={channel} Img=1", "Intensity Mean,Unit,Category,Channel,Image,Time,ID",
               [f"{channel * 100 + i}.5,,Surface,{channel},Image 1,1,{i}" for i in range(N)])
    _write(out, "S1", "Volume", "Volume,Unit,Category,Time,ID", [f"{i}.5,um^3,Surface,1,{i}" for i in range(N)])
    return root


def test_every_reader_sees_one_table(study):
    path = study / "S1_Statistics" / "S1_Volume.csv"
    frame = read_flat_table(path)
    assert frame.height == N and "Intensity Mean Ch=2 Img=1" in frame.columns
    assert read_flat_table(path, n_rows=3).columns == frame.columns
    assert read_flat_rows(path, "csv", "Category", "Surface").height == N
    layout = table_tidy.layout_of(path, "csv")
    assert layout.label == "Imaris" and len(layout.markers) == 3
    assert "Position X [um]" in [c["name"] for c in inspection.inspect_flat_table(path)["columns"]]
    assert import_proposal._table_size(path)[:2] == (N, len(frame.columns))
    plain = study / "plain.csv"
    plain.write_text("CellID,CD3\n1,2\n")
    assert readable(plain) == plain


def test_a_scan_lists_the_export_once_and_pairs_it_with_its_image(study):
    from plexora.server.models import dataset_plan

    inventory = dataset_scan.scan([str(study)])
    tables = [entry for entry in inventory.ordered() if entry.role == "table"]
    assert [entry.name for entry in tables] == ["S1_Position.csv"]
    assert "Intensity Mean Ch=1 Img=1" in tables[0].columns
    plan = dataset_plan.plan(inventory, config={})
    project, = plan["projects"]
    assert (project["mask"]["name"], project["table"]["name"]) == ("S1_mask.tif", "S1_Position.csv")


def test_a_folder_picked_by_itself_is_one_table(study):
    proposal = import_proposal.inspect_paths([str(study / "S1_Statistics")])
    tables = [layer for sample in proposal.samples for layer in sample.layers if layer.kind == "table"] \
        if hasattr(proposal, "samples") else [layer for layer in proposal.layers if layer.kind == "table"]
    assert [Path(layer.src).name for layer in tables] == ["S1_Position.csv"]


def test_a_project_made_of_it_has_the_images_names_and_the_masks_labels(study):
    import plexora
    from plexora.server.models.project import Project

    plexora.register_datasource("S1", image=str(study / "S1.ome.tif"),
                                features=str(study / "S1_Statistics" / "S1_Position.csv"),
                                segmentation=str(study / "S1_mask.tif"))
    spec = Project.find("S1").dataset
    assert list(spec.columns.markers) == ["DAPI", "CD8", "CD3"]
    frame = read_flat_table(spec.src, spec.type)
    assert frame["CD8"].to_list() == [200.5 + i for i in range(N)]
    assert frame["X_centroid"][1] == 48
    assert frame["CellID"].to_list() == [i + 11 for i in range(N)]
    assert (study / "S1_Statistics" / "S1_Position.csv").read_bytes().startswith(b"\r\nPosition")


def test_the_notebooks_start_lists_it_once(study):
    from plexora.plugins.scimap.server import table_inspect

    found = table_inspect.inspect(str(study / "S1_Statistics"))
    table, = found["tables"]
    assert (table["tool"], table["markers"], table["cells"], table["error"]) == ("Imaris", 3, N, None)


def test_the_page_leaves_an_export_to_python(study):
    from types import SimpleNamespace

    from plexora.browser import columns

    spec = SimpleNamespace(type="csv", src=str(study / "S1_Statistics" / "S1_Position.csv"))
    assert columns.from_page(spec, lambda *_: pytest.fail("the page was asked")) is None
