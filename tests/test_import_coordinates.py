"""Where each cell is: found from the file's own names, asked when it says none.

A SCIMAP Pro table (Segment & Quantify's output) keeps positions in
`obs['X_centroid']`/`obs['Y_centroid']` and has an empty `obsm`. A folder of
such samples went through New Dataset -> `register_anndata_datasource`, which
consulted nothing and left the read spec's coordinates empty, so every sample
failed in the adapter with "No coordinate source specified and
adata.obsm['spatial'] is absent" and no project was saved.

Pinned here:

- registration finds obs X/Y the way the import page always has;
- a folder of samples (`datasets.create_dataset`) imports and loads;
- a file whose columns are named like nothing is saved as its image with the
  coordinate question recorded, not refused, and answering it -- through the
  data field, the requirements modal or the edit page -- makes it readable;
- an answer naming a column the file lacks is refused.
"""

import anndata as ad
import numpy as np
import pandas as pd
import pytest
import tifffile

import plexora
from plexora import datasets, datasource
from plexora.server.models import data_model, manifest
from plexora.server.models.project import Project
from plexora.server.routes import import_routes

from tests.helpers import use_data_root


def _image(path, size=256, channels=3):
    tifffile.imwrite(path, np.random.default_rng(0).integers(
        0, 3000, (channels, size, size)).astype(np.uint16))
    return path


def _table(path, x="X_centroid", y="Y_centroid", n=60):
    """A SCIMAP-shaped table: positions in obs, nothing in obsm."""
    rng = np.random.default_rng(1)
    obs = pd.DataFrame({
        "CellID": np.arange(1, n + 1),
        x: rng.uniform(0, 250, n),
        y: rng.uniform(0, 250, n),
        "Area": rng.uniform(10, 50, n),
    }, index=[str(i) for i in range(n)])
    adata = ad.AnnData(X=rng.gamma(2, 100, (n, 3)).astype(np.float32), obs=obs,
                       var=pd.DataFrame(index=["DNA", "CD45", "CD3"]))
    adata.write_h5ad(path)
    return path


@pytest.fixture
def root(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "root")
    (tmp_path / "root" / "config.json").write_text("{}", encoding="utf-8")
    return tmp_path


def test_registration_reads_obs_centroids_without_being_told(root):
    datasource.register_anndata_datasource(
        "scimap", image=_image(root / "s.ome.tif"), features=_table(root / "s.h5ad"),
        pyramidize=False)
    dataset = Project.load("scimap").dataset
    assert dataset.coordinates == {"source": "obs", "x_column": "X_centroid",
                                   "y_column": "Y_centroid"}
    assert dataset.is_resolved


def test_a_folder_of_scimap_samples_becomes_a_dataset(root):
    specs = []
    for name in ("8176", "8177"):
        (root / name).mkdir()
        specs.append({"name": name, "image": str(_image(root / name / f"{name}.ome.tif")),
                      "data": str(_table(root / name / f"{name}.h5ad"))})
    datasets.create_dataset("trial", projects=specs)
    for name in ("8176", "8177"):
        assert Project.load(name).has_table
    data_model.load_datasource("8177", reload=True, wait_for_table=True)
    assert len(data_model.datasource) == 60


def _unnamed(root):
    """Positions in columns no heuristic would call positions."""
    datasource.register_anndata_datasource(
        "odd", image=_image(root / "o.ome.tif"),
        features=_table(root / "o.h5ad", x="posA", y="posB"), pyramidize=False)
    return root / "o.h5ad"


def test_no_named_positions_is_asked_not_refused(root):
    table = _unnamed(root)
    project = Project.load("odd")
    assert project.dataset.unresolved == ("coordinates",)
    assert not project.has_table and project.has_data_source
    assert manifest.needs_setup(project)
    # It opens, as its image.
    data_model.load_datasource("odd", reload=True)

    answer = plexora.app.test_client().post(
        "/inspect_data", json={"path": str(table)}).get_json()
    assert answer["coordinates"] == {}
    assert {"posA", "posB"} <= set(answer["obs_columns"])


def test_answering_the_coordinates_makes_the_table_readable(root):
    table = _unnamed(root)
    import_routes.replace_project_data("odd", str(table), {"coordinates": {
        "source": "obs", "x_column": "posA", "y_column": "posB"}})
    project = Project.load("odd")
    assert project.has_table
    assert project.dataset.coordinates["x_column"] == "posA"


def test_the_requirements_modal_answers_with_the_stored_path(root):
    """Posting only the X/Y: the modal's data field was handed the path."""
    _unnamed(root)
    reply = plexora.app.test_client().post("/odd/requirements", json={
        "coordinates": {"source": "obs", "x_column": "posA", "y_column": "posB"},
        "keys": ["table"]}).get_json()
    assert reply["success"], reply
    assert Project.load("odd").has_table


def _run(root):
    """A Segment & Quantify run: one folder per sample, a markers.csv beside."""
    run = root / "trial"
    run.mkdir()
    for name in ("8176", "8177"):
        (run / name).mkdir()
        _image(run / name / f"{name}.ome.tif")
        _table(run / name / f"{name}.h5ad")
    (run / "markers.csv").write_text("marker_name\nDNA\nCD45\nCD3\n", encoding="utf-8")
    return run


def test_import_samples_reads_one_sample_with_the_runs_markers(root):
    from plexora.server.models import import_sample

    run = _run(root)
    result = import_sample.import_sample([str(run / "8177"), str(run / "markers.csv")],
                                         name="one")
    project = Project.load(result["name"])
    assert project.dataset.coordinates["x_column"] == "X_centroid"
    assert project.has_table


def test_import_samples_hands_a_run_with_markers_to_new_dataset(root):
    """The channel list beside the sample folders used to be read as the
    folder's one file and refused ("markers.csv lists channel names")."""
    from plexora.server.models import import_sample

    with pytest.raises(import_sample.FolderOfSamples):
        import_sample.import_sample([str(_run(root))])


def test_a_column_the_file_lacks_is_refused(root):
    table = _unnamed(root)
    with pytest.raises(ValueError, match="no obs column named 'nope'"):
        import_routes.replace_project_data("odd", str(table), {"coordinates": {
            "source": "obs", "x_column": "nope", "y_column": "posB"}})
    assert not Project.load("odd").has_table
