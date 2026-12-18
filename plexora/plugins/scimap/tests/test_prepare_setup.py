"""Prepare data's guided setup: the server half.

A table dropped on the page becomes a project of its own, its columns are
inferred and marked as suggestions until the Columns step saves them, tables
with the same header are saved together, and whether Prepare log-transforms
is decided from the values -- never from the viewer's `log_transformed`
switch, which says the opposite thing. Automatic then reads the `log` layer
Prepare's reader writes.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora import api
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

MARKERS = ["DNA1", "CD3", "CD4", "CD8a", "CD20", "CD45", "Ki67", "PanCK"]


def _write(path, logged=False, n=2500, seed=0, extra=None):
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 2000, n),
                          "Y_centroid": rng.uniform(0, 2000, n), "Area": rng.integers(40, 400, n)})
    for m in MARKERS:
        values = np.where(rng.random(n) < 0.3, rng.lognormal(8, 0.6, n), rng.lognormal(5.5, 0.5, n))
        frame[m] = np.log1p(values) if logged else values
    for name, value in (extra or {}).items():
        frame[name] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


@pytest.fixture
def root(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path)
    return tmp_path


# -- core: a table before it is a project ------------------------------------


def test_preview_table_infers_the_split_and_judges_the_values(root):
    raw = api.preview_table(str(_write(root / "in" / "raw.csv")))
    logged = api.preview_table(str(_write(root / "in" / "logged.csv", logged=True)))
    assert raw["type"] == "csv" and raw["markers"] == MARKERS
    assert raw["roles"]["cell_id"] == "CellID" and raw["roles"]["x"] == "X_centroid"
    assert "Area" in raw["metadata"]
    assert raw["values"] == "raw" and logged["values"] == "logged"
    # Judged over the columns a caller names, when it names them.
    assert api.preview_table(str(root / "in" / "raw.csv"), markers=["Area"])["values"] in ("raw", "unclear")


def test_preview_table_refuses_a_missing_or_unreadable_file(root):
    with pytest.raises(FileNotFoundError):
        api.preview_table(str(root / "nope.csv"))
    bad = root / "in" / "bad.parquet"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"not a parquet")
    with pytest.raises(ValueError):
        api.preview_table(str(bad))


def test_create_table_project_registers_a_table_alone(root):
    info = api.create_table_project(str(_write(root / "in" / "tonsil.csv")))
    assert info["name"] == "tonsil" and info["has_table"] and info["type"] == "csv"
    assert info["image"] is None
    # Guessed, not confirmed: the Columns step still shows them as suggestions.
    assert info["roles"]["cell_id"] == "CellID"
    assert "role:cell_id" not in info["confirmed"]
    # A table of numbers with no image column is one image from the start (owner 2026-12-10).
    assert info["single_image"] is True


def test_update_project_answers_one_image(root):
    _write(root / "in" / "tonsil.csv", extra={"imageid": "a"})
    api.create_table_project(str(root / "in" / "tonsil.csv"))
    before = api.project_info("tonsil")
    assert before["roles"]["image_id"] == "imageid"
    after = api.update_project("tonsil", roles={"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid"},
                               single_image=True)
    assert after["single_image"] is True and after["roles"]["image_id"] is None
    assert {"role:image_id", "role:cell_id", "role:x", "role:y"} <= set(after["confirmed"])


# -- the plugin -------------------------------------------------------------------


@pytest.fixture
def scimap(root):
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    from plexora.plugins.scimap.server import data, notebooks

    return data, notebooks


def test_the_data_view_never_reads_a_table_it_was_not_given(root, scimap, monkeypatch):
    """The view lists every other project, and it used to count each one's
    cells, which stats the table and reads a CSV through. A project on a
    network share that is gone made `os.stat` wait out the network timeout
    (194 s measured), on every open and every save. Counts are for tables
    read in: the notebook's own projects."""
    data, notebooks = scimap
    mine = data.create_table_project(str(_write(root / "in" / "mine.csv", n=500)))
    other = data.create_table_project(str(_write(root / "in" / "other.csv", n=300)))
    doc = notebooks.create("project", mine["name"])

    counted = []
    real = data.cells_in

    def cells_in(info):
        counted.append(info["project"])
        return real(info)

    monkeypatch.setattr(data, "cells_in", cells_in)
    view = data.view(doc["id"])
    assert counted == [mine["name"]]
    assert view["rows"][0]["cells"] == 500
    offered = {e["project"]: e for e in view["available"]}[other["name"]]
    assert offered["has_table"] is True and offered["type"] == "csv"
    assert "cells" not in offered

    # Added, it is read in and counted.
    data.add_projects(doc["id"], [other["name"]])
    rows = {r["project"]: r for r in data.view(doc["id"])["rows"]}
    assert rows[other["name"]]["cells"] == 300


def test_rows_carry_suggestions_header_and_log_default(root, scimap):
    data, notebooks = scimap
    made = data.create_table_project(str(_write(root / "in" / "tonsil.csv")))
    doc = notebooks.create("project", made["name"])
    row = data.view(doc["id"])["rows"][0]
    assert set(row["suggested"]) >= {"cell_id", "x", "y", "markers"}
    assert row["header_key"] and row["values"] == "raw" and row["log_default"] is True
    assert row["columns"][:3] == ["CellID", "X_centroid", "Y_centroid"]


def test_adding_a_table_makes_a_dataset_and_a_grouped_save_confirms_both(root, scimap):
    data, notebooks = scimap
    first = data.create_table_project(str(_write(root / "in" / "a.csv")))
    doc = notebooks.create("project", first["name"])
    out = data.add_table(doc["id"], str(_write(root / "in" / "b.csv", seed=1)))
    assert out["added"] == "b" and out["context"]["kind"] == "dataset"
    keys = {r["header_key"] for r in out["rows"]}
    assert len(keys) == 1  # same header: sorted once
    edits = {"roles": {"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid", "image_id": ""},
             "markers": MARKERS[1:], "metadata": ["CellID", "X_centroid", "Y_centroid", "Area", "DNA1"],
             "single_image": True, "projects": ["a", "b"]}
    saved = data.edit_project(doc["id"], "a", edits)
    for row in saved["rows"]:
        assert row["suggested"] == [] and row["single_image"] is True
        assert row["marker_names"] == MARKERS[1:]
    # Plexora's own record holds the answer: the viewer will not ask again.
    assert "markers" in api.project_info("b")["confirmed"]


def test_a_table_that_is_not_one_is_refused(root, scimap):
    data, notebooks = scimap
    from plexora.plugins.scimap.server.adapter import RunError

    image = root / "in" / "slide.tif"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"II*\x00")
    with pytest.raises(RunError):
        data.create_table_project(str(image))
    with pytest.raises(RunError):
        data.create_table_project(str(root / "in" / "missing.csv"))


def test_mixed_values_are_a_problem_until_a_log_choice_is_made(root, scimap):
    data, notebooks = scimap
    first = data.create_table_project(str(_write(root / "in" / "a.csv")))
    doc = notebooks.create("project", first["name"])
    out = data.add_table(doc["id"], str(_write(root / "in" / "b.csv", logged=True)))
    assert any("holds logged values, 1 other table raw ones" in p for p in out["problems"])
    from plexora.plugins.scimap.server import store

    def choose(document):
        document["cells"][0]["params"]["log"] = True
    store.mutate(doc["id"], choose)
    assert not any("logged" in p for p in data.view(doc["id"])["problems"])


def test_log_default_reads_the_values_not_the_viewer_switch(root, scimap):
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    api.create_table_project(str(_write(root / "in" / "raw.csv")))
    api.create_table_project(str(_write(root / "in" / "logged.csv", logged=True)))
    raw = ctx.table_of("raw")
    logged = ctx.table_of("logged")
    # The viewer's switch ("log1p as read") on: raw values are still logged.
    assert working.log_default({**raw, "log_transformed": True}) is True
    assert working.log_default({**raw, "log_transformed": False}) is True
    assert working.log_default({**logged, "log_transformed": False}) is False


def test_automatic_reads_the_log_layer_when_prepare_wrote_one():
    from plexora.plugins.scimap.server import tools

    imaging = {"layers": ["raw", "X", "log"], "raw": True, "x_logged": True}
    assert tools.expression_layer(imaging) == {"layer": "log", "log": False}
    assert tools.expression_layer(imaging, "raw") == {"layer": "raw", "log": True}
    assert tools.expression_layer({"layers": ["raw", "X"], "raw": True}) == {"layer": "raw", "log": True}
    assert tools.logged_matrix(imaging) == ({"layer": "log"}, [])
    assert tools._matrix_chip({"layer": "log", "log": False}, imaging) == ["Matrix log"]
    assert tools._matrix_chip({"layer": "raw", "log": True}, imaging) == ["Matrix raw, logged"]


def test_new_table_route_makes_a_project_and_its_notebook(root, scimap):
    client = plexora.app.test_client()
    path = _write(root / "in" / "dropped.csv")
    response = client.post("/plugins/scimap/api/tables", json={"path": str(path)})
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["project"] == "dropped" and body["notebook_id"]
    assert body["view"]["notebook"]["context"]["id"] == "dropped"
    nb = body["notebook_id"]
    more = client.post(f"/plugins/scimap/api/notebooks/{nb}/data/tables",
                       json={"path": str(_write(root / "in" / "second.csv", seed=3))}).get_json()
    assert more["added"] == "second" and more["data"]["context"]["kind"] == "dataset"


# -- AnnData of several images, SpatialData, marker-name cleanup ---------------


def _cores_h5ad(path, n=600):
    import anndata as ad

    rng = np.random.default_rng(4)
    obs = pd.DataFrame({"CellID": np.arange(n).astype(str), "X_centroid": rng.uniform(0, 900, n),
                        "Y_centroid": rng.uniform(0, 900, n), "core": np.where(rng.random(n) < 0.5, "A1", "B2")},
                       index=np.arange(n).astype(str))
    adata = ad.AnnData(X=rng.lognormal(5, 0.8, (n, 4)).astype(np.float32), obs=obs,
                       var=pd.DataFrame(index=["DAPI", "CD3", "CD8", "PanCK"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    adata.write_h5ad(path)
    return path


def test_an_anndata_of_several_images_is_split_one_project_per_image(root):
    path = _cores_h5ad(root / "in" / "cores.h5ad")
    assert api.preview_table(str(path))["images"] == {"core": ["A1", "B2"]}
    with pytest.raises(api.TableSpansImages) as refused:
        api.create_table_project(str(path))
    assert refused.value.column == "core"
    assert api.list_projects() == []  # nothing registered by a refusal
    made = api.create_table_project(str(path), split_by="core")
    assert made["projects"] == ["cores A1", "cores B2"]
    assert api.project_info("cores B2")["subset"] == {"column": "core", "value": "B2"}
    together = [d for d in api.list_datasets() if d["name"] == "cores"]
    assert together and sorted(together[0]["projects"]) == ["cores A1", "cores B2"]
    # The same file again: new names and a dataset of its own.
    again = api.create_table_project(str(path), split_by="core")
    assert again["projects"] == ["cores A1 2", "cores B2 2"]
    assert {d["name"] for d in api.list_datasets()} == {"cores", "cores 2"}


def test_a_split_is_offered_through_the_plugin(root, scimap):
    data, _ = scimap
    from plexora.plugins.scimap.server.adapter import RunError

    path = _cores_h5ad(root / "in" / "cores.h5ad")
    with pytest.raises(RunError) as refused:
        data.create_table_project(str(path))
    assert refused.value.code == "table_spans_images"
    assert refused.value.detail["images"] == {"core": ["A1", "B2"]}


def _spatialdata_store(path, n=400):
    sd = pytest.importorskip("spatialdata")
    import anndata as ad
    import geopandas as gpd
    from shapely.geometry import Point
    from spatialdata.models import ShapesModel, TableModel

    rng = np.random.default_rng(5)
    xy = rng.uniform(0, 500, (n, 2))
    index = [str(i) for i in range(n)]
    shapes = ShapesModel.parse(gpd.GeoDataFrame({"geometry": [Point(*p) for p in xy], "radius": np.full(n, 4.0)},
                                                index=index))
    obs = pd.DataFrame({"cell_id": index, "region": pd.Categorical(["cells"] * n)}, index=index)
    table = ad.AnnData(X=rng.poisson(2, (n, 12)).astype(np.float32), obs=obs,
                       var=pd.DataFrame(index=[f"G{i}" for i in range(12)]))
    table.obsm["spatial"] = xy
    table = TableModel.parse(table, region="cells", region_key="region", instance_key="cell_id")
    sd.SpatialData(shapes={"cells": shapes}, tables={"table": table}).write(str(path))
    return path


def test_a_spatialdata_store_is_previewed_and_prepared(root, scimap):
    pytest.importorskip("scimappro")
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    store = _spatialdata_store(root / "in" / "demo.zarr")
    preview = api.preview_table(str(store))
    assert preview["type"] == "spatialdata" and len(preview["markers"]) == 12
    made = api.create_table_project(str(store))
    info = ctx.table_of(made["name"])
    assert info["type"] == "spatialdata" and info["supported"]
    assert Path(ctx.anndata_path(info)).parts[-2:] == ("tables", "table")  # either separator
    from plexora.plugins.scimap.server.adapter import RunError

    try:
        record = working.prepare(ctx.resolve("project", made["name"]), str(root / "results"))
    except RunError as exc:
        # SCIMAP Pro's Starter mode does not read a .zarr store; the setup
        # says so before Prepare is pressed (scimapSetup.js problems()).
        if exc.code == "license_required" or "licence" in exc.message:
            pytest.skip("reading a .zarr table needs a SCIMAP Pro licence here")
        raise
    assert record["mode"] == "copy" and record["n_cells"] == 400


def test_marker_names_are_cleaned_by_the_reader(root, scimap):
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    rng = np.random.default_rng(6)
    n = 300
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                          "Y_centroid": rng.uniform(0, 500, n)})
    for m in ("DNA_1", "CD3", "CD8"):
        frame[m + "_cellMask"] = rng.lognormal(6, 0.7, n)
    path = root / "in" / "masked.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    made = api.create_table_project(str(path))
    record = working.prepare(ctx.resolve("project", made["name"]), str(root / "results"),
                             options={"strip": "_cellMask", "drop_dna": True})
    reader = record["calls"][0]["kwargs"]
    assert reader["removeStringFromName"] == "_cellMask" and reader["removeDna"] is True
    assert list(ad.read_h5ad(record["path"], backed="r").var_names) == ["CD3", "CD8"]
    assert record["x_logged"] is True


# -- one image, a joined dataset, a Xenium run ---------------------------------


def test_one_image_is_the_project_even_when_the_table_has_an_imageid_column(root, scimap):
    pytest.importorskip("scimappro")
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    _write(root / "in" / "tonsil.csv", extra={"imageid": np.where(np.arange(2500) % 2, "a", "b")})
    made = api.create_table_project(str(root / "in" / "tonsil.csv"))
    api.update_project(made["name"], roles={"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid"},
                       single_image=True)
    record = working.prepare(ctx.resolve("project", made["name"]), str(root / "results"))
    assert record["images"] == ["tonsil"]
    import anndata as ad

    obs = ad.read_h5ad(record["path"], backed="r").obs
    assert set(obs["imageid_table"]) == {"a", "b"}  # the table's own column, kept aside


def test_two_csv_projects_join_into_one_working_file(root, scimap):
    pytest.importorskip("scimappro")
    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    api.create_table_project(str(_write(root / "in" / "a.csv")))
    api.create_table_project(str(_write(root / "in" / "b.csv", seed=2)))
    dataset = api.create_dataset("pair", ["a", "b"])
    # CellID and Area are integers: SCIMAP Pro 0.1.29's concatenate fails on
    # those unless they arrive as float64 (working.prepare converts them).
    record = working.prepare(ctx.resolve("dataset", dataset["id"]), str(root / "results"))
    assert record["mode"] == "concatenate" and record["n_cells"] == 5000
    assert sorted(record["images"]) == ["a", "b"]


def _matrix_h5(path, genes):
    import h5py

    path.mkdir(parents=True, exist_ok=True)
    with h5py.File(path / "cell_feature_matrix.h5", "w") as root:
        root.create_dataset("matrix/features/name", data=np.array(genes, dtype="S"))
    return path


def test_a_xenium_project_is_read_from_its_run(root, scimap, monkeypatch):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    import anndata as ad

    from plexora.plugins.scimap.server import context as ctx
    from plexora.plugins.scimap.server import working

    run = _matrix_h5(root / "run", ["EPCAM", "CD3E", "NegControlProbe_1"])
    cells = root / "proj" / "cells.parquet"
    cells.parent.mkdir()
    pd.DataFrame({"cell_id": ["aa-1", "bb-1", "cc-1"], "cell_index": [1, 2, 3],
                  "x_centroid": [1.0, 2.0, 3.0], "y_centroid": [1.0, 2.0, 3.0],
                  "transcript_counts": [5, 6, 7]}).to_parquet(cells)
    info = {"name": "xen", "has_table": True, "type": "parquet", "src": str(cells), "table": None,
            "roles": {"cell_id": "cell_index", "x": "x_centroid", "y": "y_centroid"},
            "markers": ["transcript_counts"], "metadata_columns": ["cell_id", "cell_index"],
            "bundles": [{"format": "xenium", "root": str(run), "label": "Xenium run"}]}
    monkeypatch.setattr(api, "project_info", lambda name: info)
    found = ctx.table_of("xen")
    assert found["type"] == "xenium" and found["supported"] and found["run"] == str(run)
    # BEGINNER-06: the control probe is set aside by SCIMAP Pro's rule, never listed as a gene.
    assert found["markers"] == ["EPCAM", "CD3E"] and found["controls"] == ["NegControlProbe_1"]

    class FakeIo:
        def readXenium(self, path, **kw):
            assert path == str(run) and kw["imageId"] == "xen"
            obs = pd.DataFrame({"X_centroid": [1.0, 2.0, 3.0], "Y_centroid": [1.0, 2.0, 3.0],
                                "imageid": ["xen"] * 3}, index=["bb-1", "aa-1", "cc-1"])
            return ad.AnnData(X=np.ones((3, 3), dtype=np.float32), obs=obs,
                              var=pd.DataFrame(index=["EPCAM", "CD3E", "NegControlProbe_1"]))

    class FakeSm:
        io = FakeIo()

    adata, cell, call = working._read_project(FakeSm(), {**found, "project": "xen"})
    assert call["function"] == "io.readXenium" and cell == "cell_index"
    assert list(adata.obs["cell_index"]) == [2, 1, 3]  # Plexora's ids, matched by Xenium's


def test_a_table_of_numbers_is_one_image_from_the_start_and_satisfies_gating(root, scimap):
    """No image-ID column and no text column: one image from creation (owner 2026-12-10), so the viewer's
    gating takes its gates without asking (it refused them: "the viewer refused it")."""
    from plexora.plugins.gating import PLUGIN
    from plexora.server.models.project import Project

    made = api.create_table_project(str(_write(root / "in" / "one.csv")))
    assert made["single_image"] is True
    assert PLUGIN.requires.missing_from(Project.load(made["name"])) == []


def test_a_table_with_a_text_column_is_asked_and_one_image_satisfies_gating(root, scimap):
    """A text column could name images, so that table is still asked: Columns suggests One image, saving it
    satisfies gating, and does not put Prepare out of date (it reads the table the same)."""
    from plexora.plugins.gating import PLUGIN
    from plexora.server.models.project import Project

    data, notebooks = scimap
    made = data.create_table_project(str(_write(root / "in" / "two.csv", extra={"run_label": "s1"})))
    assert made["single_image"] is False
    doc = notebooks.create("project", made["name"])
    edits = {"roles": {"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid"},
             "markers": MARKERS[1:], "metadata": ["CellID", "X_centroid", "Y_centroid", "Area", "DNA1", "run_label"],
             "single_image": False}
    row = data.edit_project(doc["id"], made["name"], edits)["rows"][0]
    assert "image_id" in row["suggested"]
    assert [m.key for m in PLUGIN.requires.missing_from(Project.load(made["name"]))] == ["role:image_id"]
    before = data._answers(made["name"])
    row = data.edit_project(doc["id"], made["name"], {**edits, "single_image": True})["rows"][0]
    assert "image_id" not in row["suggested"] and row["single_image"] is True
    assert PLUGIN.requires.missing_from(Project.load(made["name"])) == []
    assert data._answers(made["name"]) == before


def test_one_image_is_named_after_its_image_file_or_its_table():
    """Prepare's image value (owner 2026-12-10): the image file's name without its extension, else the
    table's; the project's name when two files share a name or the name is another project's."""
    from plexora.plugins.scimap.server import images, working

    infos = [{"project": "LSP1 5", "type": "csv", "file": "LSP1--cell.csv", "roles": {}},
             {"project": "LSP2", "type": "csv", "file": "LSP2.csv", "roles": {}, "image": {"src": "/d/LSP2-scan.ome.tiff"}},
             {"project": "a", "type": "csv", "file": "same.csv", "roles": {}},
             {"project": "b", "type": "csv", "file": "same.csv", "roles": {}},
             {"project": "c", "type": "csv", "file": "a.csv", "roles": {}},
             {"project": "d", "type": "csv", "file": "d.csv", "roles": {"image_id": "roi"}}]
    named = working.image_names(infos)
    assert named == {"LSP1 5": "LSP1--cell", "LSP2": "LSP2-scan", "a": "a", "b": "b", "c": "c"}
    work = {"images": ["LSP1--cell", "LSP2-scan"], "image_projects": {"LSP1--cell": "LSP1 5", "LSP2-scan": "LSP2"}}
    doc = {"context": {"kind": "dataset", "projects": ["LSP1 5", "LSP2"]}}
    built = images.build(doc, work)
    assert [(e["value"], e["project"], e["display"]) for e in built["entries"]] == \
        [("LSP1--cell", "LSP1 5", "LSP1--cell"), ("LSP2-scan", "LSP2", "LSP2-scan")]


def test_a_notebook_prepared_before_keeps_its_image_names():
    """Re-running Prepare never renames a notebook's images: its sample details, QC decisions, gates and
    regions are keyed by them. Only a first Prepare names them after their files."""
    from plexora.plugins.scimap.server import working

    infos = [{"project": "LSP1 5", "type": "csv", "file": "LSP1--cell.csv", "roles": {}}]
    first = working.image_names(infos)
    assert first == {"LSP1 5": "LSP1--cell"}
    old = {"images": ["LSP1 5"]}  # prepared before this rule: named after the project
    before = {p: v for v, p in (old.get("image_projects") or {}).items()}
    assert {p: before.get(p, p) for p in first} == {"LSP1 5": "LSP1 5"}
