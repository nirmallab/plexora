"""Renaming a cell table's markers: what each becomes, and the write.

`plexora.server.models.marker_names` is shared by the viewer's channel-names
dialog (the table stage, /rename_table_markers) and the SCIMAP notebook's
Rename markers. The matching is tiered because a table often holds fewer
markers than the image has channels, and a rename by position would then put
every name after the first left-out marker on the wrong one.
"""

import io
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest
import tifffile

import plexora
from plexora import datasource
from plexora.server.models import marker_names
from plexora.server.models.project import Project
from tests.helpers import use_data_root


# -- parse ---------------------------------------------------------------------


@pytest.mark.parametrize("text, kind, value", [
    ("", "empty", None),
    ("CD3\nCD4\nCD8", "list", ["CD3", "CD4", "CD8"]),
    ("CD3, CD4, CD8", "list", ["CD3", "CD4", "CD8"]),
    ('["CD3", "CD4"]', "list", ["CD3", "CD4"]),
    ("CD3_570 -> CD3\nKi67_488 -> Ki67", "mapping", [["CD3_570", "CD3"], ["Ki67_488", "Ki67"]]),
    ("CD3_570: CD3\nKi67_488: Ki67", "mapping", [["CD3_570", "CD3"], ["Ki67_488", "Ki67"]]),
    ("CD3_570,CD3\nKi67_488,Ki67", "mapping", [["CD3_570", "CD3"], ["Ki67_488", "Ki67"]]),
    ('{"CD3_570": "CD3", "Ki67_488": "Ki67"}', "mapping", [["CD3_570", "CD3"], ["Ki67_488", "Ki67"]]),
    ("{'CD3_570': 'CD3'}", "mapping", [["CD3_570", "CD3"]]),
    ("CD3_570 -> CD3", "mapping", [["CD3_570", "CD3"]]),
])
def test_parse_reads_lists_and_mappings(text, kind, value):
    parsed = marker_names.parse(text)
    assert parsed["kind"] == kind
    if kind == "list":
        assert parsed["names"] == value
    elif kind == "mapping":
        assert parsed["pairs"] == value


def test_a_table_of_three_columns_is_not_a_mapping():
    parsed = marker_names.parse("1,CD3,FITC\n1,CD4,Cy3")
    assert parsed["kind"] == "list"


def test_from_grid_reads_a_panel_file_by_its_marker_name_column():
    grid = [["cycle", "marker_name", "filter"], ["1", "DNA", "DAPI"], ["1", "CD3", "FITC"]]
    assert marker_names.from_grid(grid) == {"kind": "list", "names": ["DNA", "CD3"]}
    assert marker_names.from_grid([["marker"], ["CD3"], ["CD4"]])["names"] == ["CD3", "CD4"]
    assert marker_names.from_grid([["a", "A"], ["b", "B"]])["pairs"] == [["a", "A"], ["b", "B"]]
    with pytest.raises(marker_names.RenameError):
        marker_names.from_grid([["x", "y", "z"], ["1", "2", "3"]])


# -- plan_from_channels (the viewer) --------------------------------------------


def _new(plan):
    return {row["marker"]: row["new"] for row in plan["rows"]}


def test_channels_match_by_name_even_with_markers_left_out():
    # The table left out DNA2: a rename by position would shift CD8 onto CD4.
    before = ["DNA1", "c2", "DNA2", "c4", "c5"]
    after = ["DNA", "CD3", "DNA2", "CD4", "CD8"]
    plan = marker_names.plan_from_channels(["c2", "c4", "c5"], before, after)
    assert _new(plan) == {"c2": "CD3", "c4": "CD4", "c5": "CD8"}
    assert plan["mapping"] == {"c2": "CD3", "c4": "CD4", "c5": "CD8"}
    assert {row["how"] for row in plan["rows"]} == {"same name"}


def test_channels_match_through_the_full_panel():
    # Image channels were named generically; the table keeps the full panel.
    before = ["Channel 1", "Channel 2", "Channel 3"]
    after = ["DAPI", "CD3e", "CD45"]
    plan = marker_names.plan_from_channels(["CD3", "CD45RO"], before, after,
                                           all_markers=["DNA", "CD3", "CD45RO"])
    assert _new(plan) == {"CD3": "CD3e", "CD45RO": "CD45"}
    assert {row["how"] for row in plan["rows"]} == {"position in the full panel"}


def test_channel_index_wins_over_everything():
    plan = marker_names.plan_from_channels(["x", "y"], ["x", "y", "z"], ["A", "B", "C"],
                                           channel_index=[2, 0])
    assert _new(plan) == {"x": "C", "y": "A"}


def test_unmatched_markers_keep_their_names_and_are_listed():
    plan = marker_names.plan_from_channels(["c1", "area"], ["c1", "c2"], ["CD3", "CD4"])
    assert plan["unmatched"] == ["area"]
    assert plan["mapping"] == {"c1": "CD3"}


def test_a_clash_with_an_unrenamed_marker_stops_the_rename():
    plan = marker_names.plan_from_channels(["c1", "CD3"], ["c1", "c2"], ["CD3", "CD4"])
    assert not plan["ok"]
    assert "same name" in plan["problems"][0]


# -- plan_from_input (the notebook) --------------------------------------------


def test_a_list_goes_by_position_over_the_markers():
    plan = marker_names.plan_from_input(["a", "b"], marker_names.parse("A\nB"))
    assert plan["mapping"] == {"a": "A", "b": "B"}


def test_a_list_as_long_as_the_analysed_markers_skips_the_left_out_ones():
    plan = marker_names.plan_from_input(["DNA", "a", "b"], marker_names.parse("A\nB"), orders=[["a", "b"]])
    assert plan["mapping"] == {"a": "A", "b": "B"}


def test_a_list_as_long_as_the_full_panel_goes_through_it():
    plan = marker_names.plan_from_input(["b", "d"], marker_names.parse("A\nB\nC\nD"),
                                        all_markers=["a", "b", "c", "d"])
    assert plan["mapping"] == {"b": "B", "d": "D"}


def test_a_list_of_the_wrong_length_is_refused_with_the_counts():
    plan = marker_names.plan_from_input(["a", "b"], marker_names.parse("A\nB\nC"))
    assert not plan["ok"]
    assert "3 names" in plan["problems"][0] and "2 markers" in plan["problems"][0]


def test_a_mapping_finds_markers_by_name_alias_and_spelling():
    parsed = marker_names.parse("CD3 -> CD3e\ncd45-ro -> CD45RO\nnope -> X")
    plan = marker_names.plan_from_input(["CD3_cellMask", "CD45_RO"], parsed,
                                        aliases={"CD3": "CD3_cellMask"})
    assert plan["mapping"] == {"CD3_cellMask": "CD3e", "CD45_RO": "CD45RO"}
    assert plan["ok"]
    assert "nope" in plan["notes"][0]


# -- applying it -----------------------------------------------------------------


def _adata():
    adata = ad.AnnData(X=np.ones((3, 3), dtype=np.float32),
                       obs=pd.DataFrame(index=["c0", "c1", "c2"]),
                       var=pd.DataFrame(index=["a", "b", "c"]))
    adata.raw = adata.copy()
    adata.uns["all_markers"] = np.array(["DNA", "a", "b", "c"], dtype=object)
    gates = pd.DataFrame({"img": [1.0, 2.0, 3.0]}, index=pd.Index(["a", "b", "c"], name="var_names"))
    adata.uns["gates"] = gates
    return adata


def test_rename_anndata_moves_every_place_a_marker_is_named():
    adata = _adata()
    done = marker_names.rename_anndata(adata, {"a": "CD3", "c": "CD8"})
    assert list(adata.var_names) == ["CD3", "b", "CD8"]
    assert list(adata.raw.var_names) == ["CD3", "b", "CD8"]
    assert list(adata.uns["all_markers"]) == ["DNA", "CD3", "b", "CD8"]
    assert list(adata.uns["gates"].index) == ["CD3", "b", "CD8"]
    assert done["renamed"] == 2


def test_rename_h5ad_writes_names_without_touching_the_values(tmp_path):
    path = tmp_path / "cells.h5ad"
    _adata().write_h5ad(path)
    marker_names.rename_h5ad(str(path), {"a": "CD3"})
    back = ad.read_h5ad(path)
    assert list(back.var_names) == ["CD3", "b", "c"]
    assert list(back.raw.var_names) == ["CD3", "b", "c"]
    assert list(back.uns["all_markers"]) == ["DNA", "CD3", "b", "c"]
    assert list(back.uns["gates"].index) == ["CD3", "b", "c"]
    assert back.uns["gates"].index.name == "var_names"
    np.testing.assert_array_equal(back.X, np.ones((3, 3), dtype=np.float32))


def test_rename_h5ad_refuses_a_clash_and_writes_nothing(tmp_path):
    path = tmp_path / "cells.h5ad"
    _adata().write_h5ad(path)
    with pytest.raises(marker_names.RenameError):
        marker_names.rename_h5ad(str(path), {"a": "b"})
    assert list(ad.read_h5ad(path).var_names) == ["a", "b", "c"]


# -- the viewer's routes ------------------------------------------------------------


def _register(tmp_path, monkeypatch, var=("MarkerA", "MarkerB"), channels=2, all_markers=None):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    use_data_root(monkeypatch, data_dir)
    image_path = tmp_path / "image.tif"
    h5ad_path = tmp_path / "cells.h5ad"
    tifffile.imwrite(image_path, np.zeros((channels, 64, 64), dtype=np.uint8))
    n = 10
    adata = ad.AnnData(X=np.random.default_rng(0).random((n, len(var))).astype(np.float32),
                       obs=pd.DataFrame(index=[f"cell_{i}" for i in range(n)]),
                       var=pd.DataFrame(index=list(var)))
    adata.obsm["spatial"] = np.stack([np.linspace(10, 50, n), np.linspace(10, 50, n)], axis=1)
    if all_markers is not None:
        adata.uns["all_markers"] = np.array(all_markers, dtype=object)
    adata.write_h5ad(h5ad_path)
    datasource.register_anndata_datasource(name="sample", image=image_path, features=h5ad_path,
                                           coordinate_source="obsm", obsm_key="spatial",
                                           data_dir=data_dir)
    return data_dir, h5ad_path


def _upload(client, text):
    return client.post("/upload_channels", data={
        "datasource": "sample", "file": (io.BytesIO(text.encode()), "channels.csv")},
        content_type="multipart/form-data")


def test_upload_channels_offers_the_table_rename(tmp_path, monkeypatch):
    _, h5ad_path = _register(tmp_path, monkeypatch)
    client = plexora.app.test_client()
    body = _upload(client, "CD3\nCD8\n").get_json()
    assert body["success"] is True
    table = body["table"]
    assert table["mapping"] == {"MarkerA": "CD3", "MarkerB": "CD8"}
    assert table["writable"] is True and table["file"] == "cells.h5ad"
    # Offered, not done: the file is written only when asked.
    assert list(ad.read_h5ad(h5ad_path).var_names) == ["MarkerA", "MarkerB"]


def test_no_offer_when_the_table_already_has_the_names(tmp_path, monkeypatch):
    _register(tmp_path, monkeypatch, var=("CD3", "CD8"))
    client = plexora.app.test_client()
    # Channels were named from var_names; renaming them back to the same.
    body = _upload(client, "CD3\nCD8\n").get_json()
    assert body["success"] is True
    assert "table" not in body


def test_rename_table_markers_renames_the_file_the_record_and_the_gates(tmp_path, monkeypatch):
    from plexora.plugins.gating.server import model

    _, h5ad_path = _register(tmp_path, monkeypatch)
    model.save_gating_list("sample", {"MarkerA": (0.2, 1.0)},
                           {"MarkerA": (0.0, 1.0), "MarkerB": (0.0, 1.0)})
    client = plexora.app.test_client()
    response = client.post("/rename_table_markers", json={
        "datasource": "sample", "mapping": {"MarkerA": "CD3", "MarkerB": "CD8"}})
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"] is True and body["projects"] == ["sample"]
    assert list(ad.read_h5ad(h5ad_path).var_names) == ["CD3", "CD8"]
    project = Project.find("sample")
    if project.columns.markers:
        assert list(project.columns.markers) == ["CD3", "CD8"]
    rows = {row["channel"]: row for row in model.gate_rows(project)}
    assert set(rows) == {"CD3", "CD8"}
    assert rows["CD3"]["gate_active"] is True


def test_rename_table_markers_refuses_a_name_the_table_does_not_have(tmp_path, monkeypatch):
    _, h5ad_path = _register(tmp_path, monkeypatch)
    client = plexora.app.test_client()
    response = client.post("/rename_table_markers", json={
        "datasource": "sample", "mapping": {"Nope": "CD3"}})
    assert response.status_code == 400
    assert "no longer has Nope" in response.get_json()["error"]
    assert list(ad.read_h5ad(h5ad_path).var_names) == ["MarkerA", "MarkerB"]


def test_offer_through_the_full_panel_when_markers_were_left_out(tmp_path, monkeypatch):
    # Three channels, a table of two (DNA left out), names only in all_markers.
    _register(tmp_path, monkeypatch, var=("CD3", "CD8"), channels=3,
              all_markers=["DNA", "CD3", "CD8"])
    client = plexora.app.test_client()
    body = _upload(client, "Hoechst\nCD3e\nCD8a\n").get_json()
    assert body["table"]["mapping"] == {"CD3": "CD3e", "CD8": "CD8a"}
    assert json.dumps(body["table"])  # what the page is handed is plain JSON
