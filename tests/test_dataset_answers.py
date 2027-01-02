"""A dataset's samples share what was said about them once (`dataset_answers`).

A cohort's tables come out of one pipeline and its images off one panel, so
the first sample's confirmed table answers and channel names are borrowed by
every sample in the dataset that fits -- same columns, same channel count --
and a sample that differs is asked as before.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

import plexora
from plexora.server.models.project import Project
from tests import dataset_fixtures as fx
from tests.helpers import use_data_root


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "root")
    (tmp_path / "root" / "config.json").write_text("{}", encoding="utf-8")
    return plexora.app.test_client()


def _cohort(tmp_path, names=("A", "B"), extra=None):
    specs = []
    for name in names:
        image = fx.image(tmp_path / "images" / f"{name}.ome.tiff")
        table = fx.csv(tmp_path / "tables" / f"{name}.csv",
                       extra=(extra or {}).get(name))
        specs.append({"image": str(image), "data": str(table), "name": name})
    return plexora.create_dataset("Cohort", projects=specs)


ANSWER = {
    "roles": {"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid"},
    "markers": ["CD3"], "metadata": ["CellID", "X_centroid", "Y_centroid", "Area"],
    "confirm": ["role:cell_id", "role:x", "role:y", "markers"],
}


def test_a_sample_with_the_same_columns_takes_the_first_ones_answers(client, tmp_path):
    _cohort(tmp_path)
    assert client.post("/A/requirements", json=ANSWER).status_code == 200
    before = Project.load("B")
    assert "role:cell_id" not in before.confirmed

    response = client.get("/B/requirements?keys=role:cell_id,role:x,role:y,markers")
    assert response.status_code == 200
    assert response.get_json()["missing"] == []
    after = Project.load("B")
    assert {"role:cell_id", "role:x", "role:y", "markers"} <= set(after.confirmed)
    assert after.roles.cell_id == "CellID" and after.roles.x == "X_centroid"
    assert list(after.dataset.columns.markers) == ["CD3"]


def test_a_column_only_one_sample_has_does_not_bring_the_questions_back(client, tmp_path):
    """The columns chosen on A are in B too: they are not asked again, and only how to sort B's own
    column is (owner, 2027-01-02)."""
    _cohort(tmp_path, extra={"B": ["Phenotype"]})
    client.post("/A/requirements", json=ANSWER)
    missing = client.get("/B/requirements?keys=role:cell_id,role:x,role:y").get_json()["missing"]
    assert missing == []
    after = Project.load("B")
    assert (after.roles.cell_id, after.roles.x, after.roles.y) == ("CellID", "X_centroid", "Y_centroid")
    assert {"role:cell_id", "role:x", "role:y"} <= set(after.confirmed)
    assert "markers" not in after.confirmed


def test_a_sample_with_fewer_columns_takes_the_sorting_of_those_it_has(client, tmp_path):
    _cohort(tmp_path, extra={"A": ["Phenotype"]})
    client.post("/A/requirements", json={**ANSWER, "metadata": [*ANSWER["metadata"], "Phenotype"]})
    client.get("/B/requirements")
    after = Project.load("B")
    assert "markers" in after.confirmed
    assert list(after.columns.markers) == ["CD3"] and "Phenotype" not in after.columns.metadata


def test_a_sample_without_the_chosen_columns_is_asked(client, tmp_path):
    """X is there and Y is named otherwise: neither is taken, the cell id is."""
    _cohort(tmp_path)
    table = tmp_path / "tables" / "C.csv"
    table.write_text("CellID,X_centroid,Row,CD3\n1,10,20,5\n2,11,21,5\n", encoding="utf-8")
    plexora.create_project(image=str(fx.image(tmp_path / "images" / "C.ome.tiff")), data=str(table), name="C")
    from plexora.server.models import datasets

    held = next(iter(datasets.membership().values()))
    plexora.api.update_dataset(held.id, projects=[*held.projects, "C"])
    client.post("/A/requirements", json=ANSWER)
    client.get("/C/requirements")
    after = Project.load("C")
    assert "role:cell_id" in after.confirmed
    assert not {"role:x", "role:y"} & set(after.confirmed)


def _h5ad(path, *, obsm=("spatial",), extra=()):
    import anndata
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(0)
    obs = pd.DataFrame({"CellID": np.arange(1, 9), "col": rng.uniform(0, 50, 8), "row": rng.uniform(0, 50, 8),
                        **{c: ["a"] * 8 for c in extra}}, index=[str(i) for i in range(8)])
    path.parent.mkdir(parents=True, exist_ok=True)
    anndata.AnnData(X=rng.random((8, 2)).astype("float32"), obs=obs, var=pd.DataFrame(index=["CD3", "CD8"]),
                    obsm={k: rng.random((8, 2)) * 50 for k in obsm}).write_h5ad(path)
    return path


@pytest.mark.parametrize("chosen", [{"source": "obs", "x_column": "col", "y_column": "row"},
                                    {"source": "obsm", "obsm_key": "spatial"}])
def test_the_coordinates_of_an_anndata_are_asked_once_for_the_dataset(client, tmp_path, chosen):
    """B has a cluster label and a UMAP that A has not: gating opens on it with A's coordinates."""
    specs = [{"name": name, "image": str(fx.image(tmp_path / "images" / f"{name}.ome.tiff")), "data": str(table)}
             for name, table in (("A", _h5ad(tmp_path / "t" / "A.h5ad")),
                                 ("B", _h5ad(tmp_path / "t" / "B.h5ad", obsm=("spatial", "X_umap"), extra=["leiden"])))]
    plexora.create_dataset("Cohort", projects=specs)
    saved = client.post("/A/requirements", json={"coordinates": chosen, "confirm": ["coordinates"]})
    assert saved.status_code == 200, saved.get_json()
    client.get("/B/tools/gating/requirements")
    after = Project.load("B")
    assert "coordinates" in after.confirmed
    assert {k: v for k, v in after.dataset.coordinates.items() if k in chosen} == chosen


def test_a_sample_answered_by_hand_keeps_its_own_answers(client, tmp_path):
    _cohort(tmp_path)
    swapped = {**ANSWER, "roles": {"cell_id": "CellID", "x": "Y_centroid", "y": "X_centroid"}}
    client.post("/B/requirements", json=swapped)
    client.post("/A/requirements", json=ANSWER)
    client.get("/B/requirements")
    assert Project.load("B").roles.x == "Y_centroid"


def test_a_sample_outside_the_dataset_borrows_nothing(client, tmp_path):
    _cohort(tmp_path)
    image = fx.image(tmp_path / "images" / "C.ome.tiff")
    plexora.create_project(image=str(image), data=str(fx.csv(tmp_path / "tables" / "C.csv")),
                           name="C")
    client.post("/A/requirements", json=ANSWER)
    client.get("/C/requirements")
    assert "role:cell_id" not in Project.load("C").confirmed


def _names(name):
    return [c["name"] for c in plexora.get_config()[name]["imageData"] if c["name"] != "Area"]


def test_an_image_on_default_names_takes_its_datasets_channel_names(client, tmp_path):
    _cohort(tmp_path, names=("A", "B", "C"))
    from plexora.datasource import rename_channels

    rename_channels("A", ["DNA", "CD3", "CD8"])
    rename_channels("C", ["Hoechst", "Ki67", "CD45"])   # named by hand: left alone
    # What registration names them when nothing does: the file's name and an
    # index (the first one guessed from the table's markers).
    assert _names("B")[1:] == ["B.ome.tiff_1", "B.ome.tiff_2"], _names("B")

    assert client.get("/B").status_code == 200
    assert _names("B") == ["DNA", "CD3", "CD8"]
    assert _names("C") == ["Hoechst", "Ki67", "CD45"]


def test_a_different_channel_count_keeps_its_own_names(client, tmp_path):
    _cohort(tmp_path)
    image = fx.image(tmp_path / "images" / "D.ome.tiff", channels=2)
    plexora.create_project(image=str(image), name="D")
    from plexora.server.models import datasets as registry

    registry.assign(["D"], registry.find_by_name("Cohort").id)
    from plexora.datasource import rename_channels

    rename_channels("A", ["DNA", "CD3", "CD8"])
    before = _names("D")
    client.get("/D")
    assert _names("D") == before


def test_the_panel_says_whose_answers_it_used(client, tmp_path):
    _cohort(tmp_path)
    client.post("/A/requirements", json=ANSWER)
    body = client.get("/B/tools/gating/panel").get_json()
    assert body.get("answered_from") == "A"


# -- answer by answer (2026-12-15) ---------------------------------------------
#
# One image of a dataset set up (its matrix, its log switch), the next one opened
# from the dataset strip read its own values unlogged and was not asked: it had
# confirmed its cell id, and a sample that had answered anything borrowed nothing.


def test_a_sample_that_gave_some_answers_borrows_the_ones_it_never_gave(client, tmp_path):
    _cohort(tmp_path)
    client.post("/B/requirements", json={"roles": {"cell_id": "Area"}, "confirm": ["role:cell_id"]})
    client.post("/A/requirements", json=ANSWER)

    client.get("/B/requirements")
    after = Project.load("B")
    assert after.roles.cell_id == "Area"                      # its own, kept
    assert after.roles.x == "X_centroid" and after.roles.y == "Y_centroid"
    assert list(after.dataset.columns.markers) == ["CD3"]
    assert {"role:x", "role:y", "markers"} <= set(after.confirmed)


def test_the_matrix_and_its_log_switch_are_borrowed_together(client, tmp_path):
    _cohort(tmp_path)
    client.post("/A/requirements", json={**ANSWER, "features_log": True,
                                         "confirm": [*ANSWER["confirm"], "features"]})
    assert Project.load("A").log_transformed
    assert not Project.load("B").log_transformed

    client.get("/B/requirements")
    after = Project.load("B")
    assert after.log_transformed
    assert "features" in after.confirmed


def test_a_borrowed_log_switch_is_told_to_the_plugins(client, tmp_path, monkeypatch):
    from plexora.api import features

    told = []
    monkeypatch.setattr(features, "tell_plugins", lambda name, before, after: told.append((name, before, after)))
    _cohort(tmp_path)
    client.post("/A/requirements", json={**ANSWER, "features_log": True,
                                         "confirm": [*ANSWER["confirm"], "features"]})
    told.clear()
    client.get("/B/requirements")
    assert told and told[-1][0] == "B"
    assert told[-1][1]["features_log"] is False and told[-1][2]["features_log"] is True


def test_the_position_answers_are_borrowed_together_or_not_at_all(client, tmp_path):
    _cohort(tmp_path)
    client.post("/B/requirements", json={"roles": {"x": "Y_centroid"}, "confirm": ["role:x"]})
    client.post("/A/requirements", json=ANSWER)

    client.get("/B/requirements")
    after = Project.load("B")
    assert after.roles.x == "Y_centroid"
    assert "role:y" not in after.confirmed                     # never half of A's pair
    assert "markers" in after.confirmed                        # the rest still borrowed


def test_a_sample_that_gave_every_answer_borrows_nothing(client, tmp_path):
    _cohort(tmp_path)
    client.post("/B/requirements", json=ANSWER)
    client.post("/A/requirements", json=ANSWER)
    body = client.get("/B/tools/gating/panel").get_json()
    assert body.get("answered_from") is None


# -- a page opened on a tool asks first ----------------------------------------


def _page_data(client, path):
    import json
    import re

    html = client.get(path).get_data(as_text=True)
    found = re.search(r"passVariablesToFrontend\((\{.*?\})\);", html, re.S)
    assert found, "no page data"
    return json.loads(found.group(1))


def test_a_tool_in_the_address_with_a_guess_open_is_opened_by_the_page(client, tmp_path):
    _cohort(tmp_path)
    data = _page_data(client, "/A?tool=gating")
    assert data["active_tool"] == ""
    assert data["ask_tool"] == "gating"


def test_a_tool_in_the_address_with_nothing_open_is_drawn_by_the_server(client, tmp_path):
    _cohort(tmp_path)
    confirm = [r["key"] for r in client.get("/A/tools/gating/requirements").get_json()["confirm"]]
    client.post("/A/requirements", json={"confirm": confirm})
    data = _page_data(client, "/A?tool=gating")
    assert data["active_tool"] == "gating"
    assert data["ask_tool"] == ""


def test_the_page_borrows_before_it_reads_a_value(client, tmp_path):
    """A sibling's log1p switch is on the sample before its page asks for a column's range, so a gate carried
    from that sibling is not drawn on raw values; the panel still says whose answers they are."""
    _cohort(tmp_path)
    confirm = [r["key"] for r in client.get("/A/tools/gating/requirements").get_json()["confirm"]]
    client.post("/A/requirements", json={"confirm": confirm, "features_layer": "X", "features_log": True})
    assert Project.load("A").log_transformed and not Project.load("B").log_transformed

    data = _page_data(client, "/B?tool=gating")
    assert Project.load("B").log_transformed
    assert data["ask_tool"] == "gating"
    assert client.get("/B/tools/gating/panel").get_json()["answered_from"] == "A"
    assert client.get("/B/tools/gating/panel").get_json()["answered_from"] is None
    assert _page_data(client, "/B?tool=gating")["active_tool"] == "gating"


def test_a_mask_left_empty_on_one_sample_is_not_offered_on_the_next(client, tmp_path):
    """The optional mask alone opened gating's popup on every image (owner, 2027-01-02)."""
    _cohort(tmp_path)
    offered = lambda name: [r["key"] for r in client.get(f"/{name}/tools/gating/requirements").get_json()["optional"]]  # noqa: E731
    assert "segmentation" in offered("A") and "segmentation" in offered("B")
    client.post("/A/requirements", json={"confirm": ["segmentation"]})
    assert "segmentation" not in offered("B")


def test_a_dataset_with_a_mask_still_offers_one(client, tmp_path):
    _cohort(tmp_path)
    client.post("/A/requirements", json={"confirm": ["segmentation"]})
    Project.mutate("A", lambda p: p.patch(segmentation=replace(p.segmentation, source=str(fx.mask(tmp_path / "A.tif")))))
    assert Project.load("A").segmentation.requested
    client.get("/B/tools/gating/requirements")
    assert "segmentation" not in Project.load("B").confirmed
