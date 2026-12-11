"""Notebooks as the owner asked on 2026-12-05.

* Data no one saved (a Subset step's cells, Prepare's Measured cells) is
  written to Plexora's own cache, never the results folder, and made again
  from its record when the file is gone.
* The Samples page's Single-cell analysis tab lists every saved notebook.
* Deleting a notebook asks whether its data goes too, and offers the other
  notebooks on the same data; a file a remaining notebook uses is kept.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora.plugins.scimap.server import notebooks, store, subsetstep
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

STATIC = Path(__file__).resolve().parents[1] / "static"


def _write(path, n=120, seed=0):
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                          "Y_centroid": rng.uniform(0, 500, n), "CD3": rng.lognormal(6, 0.6, n)})
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "library")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return plexora.app.test_client()


def _notebook(client, tmp_path, name):
    path = _write(tmp_path / "in" / f"{name}.csv")
    body = client.post("/plugins/scimap/api/tables", json={"path": str(path)}).get_json()
    return body["notebook_id"]


def _give_working(notebook_id, path, mode="copy"):
    def change(doc):
        doc["working"] = {"path": str(path), "file": Path(path).name, "mode": mode}
    store.mutate(notebook_id, change)


def test_unsaved_subsets_go_to_plexoras_cache_not_the_results_folder(client, tmp_path):
    nb = _notebook(client, tmp_path, "tonsil")
    document = store.load(nb)
    target = Path(subsetstep.target(document, "c_00000001", "Passed quality"))
    assert target.parent == store.cache_dir(nb) / "data"
    assert not str(target).startswith(document["results_dir"])


def test_a_missing_unsaved_subset_is_made_again_without_asking(client, tmp_path, monkeypatch):
    nb = _notebook(client, tmp_path, "tonsil")

    def change(doc):
        doc["data"] = [{"id": "d_c_1", "name": "Passed quality", "kind": "subset", "saved": False,
                        "path": str(tmp_path / "gone.h5ad"), "cell_id": "c_1", "source": "main"},
                       {"id": "d_c_2", "name": "Kept", "kind": "subset", "saved": True,
                        "path": str(tmp_path / "also-gone.h5ad"), "cell_id": "c_2", "source": "main"}]
    store.mutate(nb, change)
    made = []
    monkeypatch.setattr(notebooks, "remake_data", lambda notebook_id, obj: made.append(obj["id"]))
    out = notebooks.check_files(nb)
    assert made == ["d_c_1"] and out["remade"] == ["Passed quality"]
    # A subset someone saved is theirs: its missing file is asked about, never made behind their back.
    assert [m["id"] for m in out["missing"]] == ["d_c_2"]


def test_delete_offers_the_data_and_the_other_notebooks_on_it(client, tmp_path):
    first = _notebook(client, tmp_path, "a")
    second = _notebook(client, tmp_path, "b")
    shared = tmp_path / "results" / "joined.h5ad"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"0" * 2048)
    _give_working(first, shared)
    _give_working(second, shared)
    plan = client.get(f"/plugins/scimap/api/notebooks/{first}/delete_plan").get_json()
    assert [f["name"] for f in plan["files"]] == ["joined.h5ad"] and plan["files"][0]["size"] == 2048
    assert [s["id"] for s in plan["shared"]] == [second]
    # Deleting one with its data: the file stays, the other notebook still works on it.
    out = client.delete(f"/plugins/scimap/api/notebooks/{first}", json={"data": True}).get_json()
    assert out["deleted"] == [first] and out["removed"] == [] and out["kept"][0]["by"]
    assert shared.is_file() and store.exists(second)


def test_deleting_every_notebook_on_the_data_deletes_the_data(client, tmp_path):
    first = _notebook(client, tmp_path, "a")
    second = _notebook(client, tmp_path, "b")
    shared = tmp_path / "results" / "joined.h5ad"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"x")
    _give_working(first, shared)
    _give_working(second, shared)
    (store.cache_dir(first) / "data").mkdir(parents=True)
    out = client.delete(f"/plugins/scimap/api/notebooks/{first}", json={"data": True, "also": [second]}).get_json()
    assert sorted(out["deleted"]) == sorted([first, second]) and out["removed"] == [str(shared)]
    assert not shared.exists() and not store.cache_dir(first).exists()


def test_a_table_read_in_place_is_never_offered_for_deletion(client, tmp_path):
    nb = _notebook(client, tmp_path, "a")
    own = tmp_path / "mine.h5ad"
    own.write_bytes(b"x")
    _give_working(nb, own, mode="in_place")
    assert notebooks.delete_plan(nb)["files"] == []
    notebooks.delete_notebooks([nb], data=True)
    assert own.is_file()


def test_deleting_without_data_keeps_the_files(client, tmp_path):
    nb = _notebook(client, tmp_path, "a")
    made = tmp_path / "results" / "a.h5ad"
    made.parent.mkdir(parents=True)
    made.write_bytes(b"x")
    _give_working(nb, made)
    out = client.delete(f"/plugins/scimap/api/notebooks/{nb}").get_json()
    assert out["deleted"] == [nb] and made.is_file()


def test_the_samples_tab_lists_every_notebook(client):
    from plexora.plugins.scimap import PLUGIN

    tab = next(i for i in PLUGIN.nav_items if i.menu == "open_project")
    assert tab.path == "/notebooks" and tab.panel == "notebooks"
    # Drawn inside the Samples page (core views/samplesTabs.js); the old page leads there.
    page = client.get("/plugins/scimap/notebooks")
    assert page.status_code == 302 and page.headers["Location"].endswith("/open_project?tab=notebooks")
    assert "scimapLibrary.js" in PLUGIN.scripts
    ws = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert "ScimapLibrary.confirmDelete(this, nb" in ws
    lib = (STATIC / "scimapLibrary.js").read_text(encoding="utf-8")
    # One notebook or several chosen in the list: one plan each, one delete for all of them.
    assert "many.map((x) => API.deletePlan(x.id))" in lib and "...many.slice(1).map((x) => x.id), ...also]" in lib
    # On the Samples page the dialog is core's, as every tab's delete is.
    assert "window.PlexoraConfirm.choose({" in lib
    assert "window.PlexoraSamplesTabs.notebooks = { mount };" in lib


def test_new_notebook_opens_the_data_page_not_the_open_projects_notebook(client, tmp_path, monkeypatch):
    """Samples > Single-cell analysis > New notebook opened the latest notebook of the project the viewer had
    loaded (owner, 2026-12-11). `?new=1` alone is the page where the data is chosen or added."""
    from plexora.plugins.scimap.server import routes

    nb = _notebook(client, tmp_path, "tonsil")
    project = store.load(nb)["context"]["id"]
    monkeypatch.setattr(routes, "_loaded_datasource", lambda: project)
    # Bare: still the open project's notebook, as before.
    bare = client.get("/plugins/scimap/notebook")
    assert bare.status_code == 302 and nb in bare.headers["Location"]
    # New notebook: the data page itself, no redirect into a notebook.
    new = client.get("/plugins/scimap/notebook?new=1")
    assert new.status_code == 200
    js = (Path(__file__).resolve().parents[1] / "static" / "scimapLibrary.js").read_text(encoding="utf-8")
    assert 'ws.base + "/notebook?new=1"' in js
