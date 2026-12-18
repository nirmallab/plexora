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


def test_inspect_reads_every_image_of_a_table_of_several(client, tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import table_inspect

    # A table sorted by image: its second image starts past any sample.
    monkeypatch.setattr(table_inspect, "SAMPLE_ROWS", 10)
    path = _write(tmp_path / "in" / "cohort.csv", n=300, extra={"imageid": ["s1"] * 150 + ["s2"] * 150})
    body = _inspect(client, path)
    [table] = body["tables"]
    assert table["image_column"] == "imageid" and table["images"] == ["s1", "s2"] and table["image_count"] == 2
    assert body["plan"]["makes"] == "project"
    assert body["plan"]["warnings"] == []  # the page offers a project per image instead


def test_a_csv_of_several_images_becomes_a_project_per_image(client, tmp_path):
    images = ["core_A"] * 100 + ["core_B"] * 120 + ["core_C"] * 80
    path = _write(tmp_path / "in" / "cohort.csv", n=300, extra={"imageid": images})
    body = client.post("/plugins/scimap/api/tables", json={"path": str(path), "split_by": "imageid"}).get_json()
    assert body["projects"] == ["cohort core_A", "cohort core_B", "cohort core_C"], body
    assert body["view"]["notebook"]["context"]["kind"] == "dataset"
    cells = {}
    for name in body["projects"]:
        frame = pd.read_csv(api.project_info(name)["src"])
        assert frame["imageid"].nunique() == 1
        cells[frame["imageid"].iloc[0]] = len(frame)
    assert cells == {"core_A": 100, "core_B": 120, "core_C": 80}
    # Every cell is copied as written, and the person's file is untouched.
    assert len(pd.read_csv(path)) == 300
    # Results default beside the person's file, not beside Plexora's copies.
    assert body["view"]["notebook"]["results_dir"] == str(path.parent / "scimap_analysis")


def test_a_csv_of_several_images_can_stay_one_project(client, tmp_path):
    path = _write(tmp_path / "in" / "cohort.csv", n=300, extra={"imageid": ["s1"] * 150 + ["s2"] * 150})
    body = client.post("/plugins/scimap/api/tables", json={"path": str(path)}).get_json()
    assert body["project"] == "cohort" and body["projects"] == ["cohort"]


def test_a_folder_splits_the_tables_it_is_told_to(client, tmp_path):
    folder = tmp_path / "run"
    plain = _write(folder / "a.csv", seed=1)
    many = _write(folder / "b.csv", n=200, seed=2, extra={"imageid": ["x"] * 100 + ["y"] * 100})
    body = client.post("/plugins/scimap/api/tables", json={"paths": [str(plain), str(many)], "dataset": "Run",
                                                            "split_by": {str(many): "imageid"}}).get_json()
    assert sorted(body["projects"]) == ["a", "b x", "b y"], body
    dataset = next(d for d in api.list_datasets() if d["id"] == body["dataset_id"])
    assert sorted(dataset["projects"]) == ["a", "b x", "b y"]


def test_inspect_says_which_columns_a_join_would_lose(client, tmp_path):
    folder = tmp_path / "run"
    _write(folder / "a.csv", seed=1, extra={"Ki67": 1.0})
    b = _write(folder / "b.csv", seed=2)
    frame = pd.read_csv(b).rename(columns={"CD3": "cd3"})
    frame.to_csv(b, index=False)
    warnings = _inspect(client, folder)["plan"]["warnings"]
    # Written differently is matched when the data is prepared; the column one table lacks is still lost.
    assert warnings[0] == "1 spelling matched (cd3 → CD3)."
    assert warnings[1].startswith("1 column not in every table, left out (Ki67).")


def test_inspect_a_missing_path_and_a_text_file_that_is_no_table(client, tmp_path):
    missing = _inspect(client, tmp_path / "nowhere.csv")
    assert missing["kind"] == "missing" and missing["tables"] == []
    assert missing["plan"]["makes"] == "none"
    notes = tmp_path / "notes.txt"
    notes.write_text("hello\nthis is not a table\n")
    body = _inspect(client, notes)
    assert body["kind"] == "table" and body["tables"][0]["error"]
    assert body["plan"]["makes"] == "none" and body["plan"]["count"] == 0
    # The table's own error says it; the plan does not say it again.
    assert body["plan"]["warnings"] == []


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
    # Taken by a dataset that holds a project: the new one is "Run 2" (an empty "Run" would be filed into).
    api.create_dataset("Run", [api.create_table_project(str(_write(tmp_path / "other" / "held.csv")))["name"]])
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


def _plexora_made(path, sources):
    """An .h5ad carrying a Plexora working file's record (`uns["plexora_analysis"]`), made from `sources`."""
    import json

    import h5py

    with h5py.File(path, "w") as handle:
        handle.create_group("uns").create_dataset(
            "plexora_analysis", data=json.dumps({"sources": [{"file": s, "type": "csv"} for s in sources]}))
    return path


def test_a_working_file_made_from_the_tables_beside_it_is_left_out(client, tmp_path):
    """A folder holding CSVs and the .h5ad Plexora prepared from them: the
    .h5ad is their cells again, so it is left out, and said (owner, 2026-12-05)."""
    folder = tmp_path / "run"
    a, b = _write(folder / "a.csv", seed=1), _write(folder / "b.csv", seed=2)
    made = _plexora_made(folder / "joined.h5ad", ["a.csv", "b.csv"])
    body = _inspect(client, folder)
    flagged = {t["name"]: t.get("duplicate_of") for t in body["tables"]}
    assert flagged["joined"] == ["a.csv", "b.csv"] and not flagged["a"] and not flagged["b"]
    assert body["plan"]["count"] == 2
    assert any("joined.h5ad was made by Plexora" in w for w in body["plan"]["warnings"])
    # Given anyway, the server leaves it out too.
    out = client.post("/plugins/scimap/api/tables",
                      json={"paths": [str(a), str(b), str(made)], "dataset": "Run"}).get_json()
    assert sorted(out["projects"]) == ["a", "b"]
    assert [s["name"] for s in out["skipped"]] == ["joined"] and "added twice" in out["skipped"][0]["reason"]


def test_a_working_file_on_its_own_still_opens(client, tmp_path):
    made = _plexora_made(tmp_path / "joined.h5ad", ["a.csv"])
    body = _inspect(client, made)
    assert not body["tables"][0].get("duplicate_of")
