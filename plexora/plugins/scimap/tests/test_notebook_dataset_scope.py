"""SCIMAP Pro opened from an image of a dataset analyses the dataset (2026-12-22).

The viewer's Tools row (Single-cell analysis) links `/plugins/scimap/notebook?project=<the image on
screen>`, and `/<project>/tools/scimap` redirects there too. The page made that a notebook of the one
image, so a dataset of two images walked in the viewer got a notebook whose setup checked one image for
tissue pieces. An image in a dataset of several now opens the dataset's notebook, as segquant's Next card
already did (owner, 2026-12-13); a project picked for itself in the notebook (`&only=1`) stays alone.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora import api
from plexora.plugins.scimap.server import store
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
    use_data_root(monkeypatch, tmp_path / "root")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    for i, name in enumerate(("a", "b", "c")):
        api.create_table_project(str(_write(tmp_path / "in" / f"{name}.csv", seed=i)))
    client = plexora.app.test_client()
    client.dataset = api.create_dataset("pair", ["a", "b"])
    return client


def _context(client, response):
    """The context of the notebook a `/notebook?...` redirect lands on."""
    assert response.status_code == 302, response.data[:400]
    notebook_id = response.headers["Location"].split("/notebook/")[1].split("?")[0]
    assert store.exists(notebook_id)
    return store.load(notebook_id)["context"]


def test_the_tools_row_on_an_image_of_a_dataset_opens_the_datasets_notebook(client):
    # The Tools row's own link (base.html): the image on screen, as `?project=`.
    context = _context(client, client.get("/plugins/scimap/notebook?project=a"))
    assert context["kind"] == "dataset" and context["id"] == client.dataset["id"]
    assert context["projects"] == ["a", "b"]
    # The other image of the dataset lands on the same notebook, not a second one.
    again = _context(client, client.get("/plugins/scimap/notebook?project=b"))
    assert again == context


def test_the_tools_route_of_an_image_of_a_dataset_opens_the_datasets_notebook(client):
    hop = client.get("/b/tools/scimap")
    assert hop.status_code == 302 and "project=b" in hop.headers["Location"]
    context = _context(client, client.get(hop.headers["Location"]))
    assert context["kind"] == "dataset" and context["projects"] == ["a", "b"]


def test_the_viewers_loaded_image_opens_its_datasets_notebook(client, monkeypatch):
    from plexora.plugins.scimap.server import routes

    monkeypatch.setattr(routes, "_loaded_datasource", lambda: "b")
    context = _context(client, client.get("/plugins/scimap/notebook"))
    assert context["kind"] == "dataset" and context["projects"] == ["a", "b"]


def test_a_project_in_no_dataset_stays_alone(client):
    context = _context(client, client.get("/plugins/scimap/notebook?project=c"))
    assert context == {"kind": "project", "id": "c", "name": "c", "projects": ["c"]}


def test_a_project_picked_for_itself_stays_alone(client):
    context = _context(client, client.get("/plugins/scimap/notebook?project=a&only=1"))
    assert context["kind"] == "project" and context["projects"] == ["a"]
    # The notebook's own pickers say so: Open project… and New notebook on this data.
    ws = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert '(kind === "project" ? "&only=1" : "")' in ws
    assert '"&new=1&only=1"' in ws
