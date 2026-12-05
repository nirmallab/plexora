"""The start page's tables: a path is identified before anything is made.

`POST /api/tables/inspect` says what a path is (one table, a folder of tables,
something else, nothing) and what adding it would make, without writing; a
folder's tables then become one dataset, a project each, through
`POST /api/tables {paths, dataset}`, a bad table skipped rather than fatal.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora import api
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

MARKERS = ["DNA1", "CD3", "CD8a", "PanCK"]


def _write(path, n=300, seed=0, extra=None):
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                          "Y_centroid": rng.uniform(0, 500, n)})
    for m in MARKERS:
        frame[m] = rng.lognormal(6, 0.6, n)
    for name, value in (extra or {}).items():
        frame[name] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "library")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return plexora.app.test_client()


def _inspect(client, path):
    response = client.post("/plugins/scimap/api/tables/inspect", json={"path": str(path)})
    body = response.get_json()
    assert response.status_code == 200, body
    return body


def test_inspect_one_csv_counts_cells_and_columns(client, tmp_path):
    path = _write(tmp_path / "in" / "tonsil.csv", n=321)
    body = _inspect(client, path)
    assert body["kind"] == "table" and body["name"] == "tonsil"
    [table] = body["tables"]
    assert table["format"] == "csv" and table["cells"] == 321 and table["columns"] == 3 + len(MARKERS)
    assert table["size"] == path.stat().st_size and table["error"] is None
    assert table["image_column"] is None and table["images"] == []
    assert body["plan"] == {"makes": "project", "count": 1, "warnings": []}
    assert api.list_projects() == []  # read-only


def test_inspect_a_folder_of_three_tables_plans_a_dataset(client, tmp_path):
    folder = tmp_path / "run"
    for i, name in enumerate(("c", "a", "b")):
        _write(folder / f"{name}.csv", seed=i)
    (folder / "overview.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (folder / "README.txt").write_text("These are my tables.\n")
    body = _inspect(client, folder)
    assert body["kind"] == "folder" and body["name"] == "run"
    assert [t["name"] for t in body["tables"]] == ["a", "b", "c"]
    assert body["other"]["count"] == 2 and "overview.png" in body["other"]["examples"]
    assert body["plan"]["makes"] == "dataset" and body["plan"]["count"] == 3
    assert body["importable"] is False


def test_inspect_warns_of_a_table_of_two_images(client, tmp_path):
    n = 300
    path = _write(tmp_path / "in" / "cohort.csv", n=n, extra={"imageid": ["s1"] * 150 + ["s2"] * 150})
    body = _inspect(client, path)
    [table] = body["tables"]
    assert table["image_column"] == "imageid" and table["images"] == ["s1", "s2"]
    assert body["plan"]["makes"] == "project"
    assert body["plan"]["warnings"] == ["cohort holds 2 images in imageid; it opens as one project."]


def test_inspect_a_missing_path_and_a_text_file_that_is_no_table(client, tmp_path):
    missing = _inspect(client, tmp_path / "nowhere.csv")
    assert missing["kind"] == "missing" and missing["tables"] == []
    assert missing["plan"]["makes"] == "none"
    notes = tmp_path / "notes.txt"
    notes.write_text("hello\nthis is not a table\n")
    body = _inspect(client, notes)
    assert body["kind"] == "table" and body["tables"][0]["error"]
    assert body["plan"]["makes"] == "none" and body["plan"]["count"] == 0
    assert body["plan"]["warnings"]


def test_inspect_refuses_bad_input_and_says_what_other_files_are(client, tmp_path):
    for bad in ("", "https://example.org/a.csv"):
        response = client.post("/plugins/scimap/api/tables/inspect", json={"path": bad})
        assert response.status_code == 400 and response.get_json()["error"] == "invalid_input"
    other = tmp_path / "slide.png"
    other.write_bytes(b"\x89PNG\r\n\x1a\n")
    body = _inspect(client, other)
    assert body["kind"] == "other" and body["tables"] == [] and body["importable"] in (True, False)


def test_tables_from_paths_make_one_dataset_and_a_dataset_notebook(client, tmp_path):
    folder = tmp_path / "run"
    paths = [str(_write(folder / f"{name}.csv", seed=i)) for i, name in enumerate(("a", "b", "c"))]
    bad = folder / "broken.parquet"
    bad.write_bytes(b"not a parquet")
    api.create_dataset("Run")  # taken: the new one is "Run 2"
    response = client.post("/plugins/scimap/api/tables",
                           json={"paths": paths + [str(bad)], "dataset": "Run"})
    body = response.get_json()
    assert response.status_code == 200, body
    assert sorted(body["projects"]) == ["a", "b", "c"]
    assert [s["name"] for s in body["skipped"]] == ["broken"] and body["skipped"][0]["reason"]
    dataset = next(d for d in api.list_datasets() if d["id"] == body["dataset_id"])
    assert sorted(dataset["projects"]) == ["a", "b", "c"]
    assert dataset["name"] == "Run 2"
    assert body["view"]["notebook"]["context"]["kind"] == "dataset"
    assert body["view"]["notebook"]["context"]["id"] == body["dataset_id"]


def test_tables_from_paths_refuse_when_every_table_fails_and_keep_one_path_simple(client, tmp_path):
    bad = tmp_path / "in" / "broken.parquet"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"not a parquet")
    worse = tmp_path / "in" / "gone.csv"
    response = client.post("/plugins/scimap/api/tables", json={"paths": [str(bad), str(worse)], "dataset": "X"})
    body = response.get_json()
    assert response.status_code == 400 and body["error"] == "invalid_input"
    assert "broken" in body["message"] and "gone" in body["message"]
    one = client.post("/plugins/scimap/api/tables",
                      json={"paths": [str(_write(tmp_path / "in" / "solo.csv"))], "dataset": "Y"}).get_json()
    assert one["project"] == "solo" and one["view"]["notebook"]["context"]["kind"] == "project"
    # The single-path body still refuses a bare folder (the page inspects first).
    folder = client.post("/plugins/scimap/api/tables", json={"path": str(tmp_path / "in")})
    assert folder.status_code == 400 and folder.get_json()["error"] == "invalid_input"
