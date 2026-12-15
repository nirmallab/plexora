"""Preprocess's Rename markers: the names a scientist gives the notebook.

Kept on Prepare as `rename` ({table name: new name}) and applied to the
working file only. A project's own .h5ad, which Prepare otherwise uses in
place, is copied instead: the notebook's names are never written into the
scientist's table (server/working.py `plan`, `rename_markers`).
"""

from __future__ import annotations

import anndata as ad
import pytest

from plexora.plugins.scimap.tests.test_crc_flow import MARKERS, PROJECT, _make, _ok, _run

API = "/plugins/scimap/api/notebooks"


@pytest.fixture
def made(tmp_path, monkeypatch):
    client = _make(tmp_path, monkeypatch)
    body = _ok(client.post(API, json={"kind": "project", "ref": PROJECT}))
    nb = body["notebook_id"]
    _ok(client.post(f"{API}/{nb}/workflow", json={"ops": [{"op": "choose_mode", "mode": "custom"}]}))
    prepare = body["view"]["notebook"]["cells"][0]["id"]
    return client, nb, prepare, tmp_path / "crc" / "cells.h5ad"


def test_the_plan_route_reads_a_paste_and_a_file(made, tmp_path):
    client, nb, _, _ = made
    answer = _ok(client.post(f"{API}/{nb}/marker_names", json={"text": "CD3 -> CD3e\nPANCK: panCK"}))
    assert answer["kind"] == "mapping"
    assert answer["plan"]["mapping"] == {"CD3": "CD3e", "PANCK": "panCK"}
    listed = _ok(client.post(f"{API}/{nb}/marker_names", json={"text": "\n".join(m.lower() for m in MARKERS)}))
    assert listed["plan"]["mapping"] == {m: m.lower() for m in MARKERS}
    path = tmp_path / "markers.csv"
    path.write_text("cycle,marker_name\n1,a\n1,b\n1,c\n1,d\n1,e\n", encoding="utf-8")
    loaded = _ok(client.post(f"{API}/{nb}/marker_names", json={"path": str(path)}))
    assert loaded["plan"]["mapping"] == dict(zip(MARKERS, "abcde"))
    short = _ok(client.post(f"{API}/{nb}/marker_names", json={"text": "A\nB"}))
    assert short["plan"]["problems"]


def test_prepare_renames_a_copy_and_leaves_the_project_file_alone(made):
    client, nb, prepare, source = made
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": prepare,
                                                   "params": {"rename": {"CD3": "CD3e", "CD8": "CD8a"}}}]}))
    view, _ = _run(client, nb, prepare)
    work = view["working"]
    assert work["mode"] == "copy"
    assert work["path"] != str(source)
    assert list(ad.read_h5ad(work["path"], backed="r").var_names) == ["CD3e", "CD8a", "PANCK", "CD20", "CD68"]
    assert list(ad.read_h5ad(source, backed="r").var_names) == MARKERS


def test_renaming_writes_the_h5ad_and_moves_the_viewer_gates(made):
    from plexora.plugins.gating.server import model
    from plexora.server.models.project import Project

    client, nb, prepare, source = made
    _run(client, nb, prepare)
    model.save_gating_list(PROJECT, {"CD3": (500.0, 9000.0)},
                           {m: (0.0, 9000.0) for m in MARKERS})
    targets = _ok(client.post(f"{API}/{nb}/marker_names", json={"text": ""}))
    assert targets["files"] == ["cells.h5ad"] and targets["working_only"] == []

    answer = _ok(client.post(f"{API}/{nb}/marker_names/apply", json={"mapping": {"CD3": "CD3e"}}))
    assert answer["written"] == ["cells.h5ad"] and answer["kept"] is None
    assert list(ad.read_h5ad(source, backed="r").var_names) == ["CD3e", "CD8", "PANCK", "CD20", "CD68"]
    rows = {r["channel"]: r for r in model.gate_rows(Project.find(PROJECT))}
    assert "CD3" not in rows and rows["CD3e"]["gate_active"] is True
    step = next(c for c in answer["view"]["notebook"]["cells"] if c["id"] == prepare)
    assert step["state"] != "done"  # out of date: the file it made has the old names
    assert "rename" not in (step.get("params") or {})

    view, _ = _run(client, nb, prepare)
    assert list(ad.read_h5ad(view["working"]["path"], backed="r").var_names)[0] == "CD3e"


def test_a_rename_that_would_clash_is_refused_and_writes_nothing(made):
    client, nb, _, source = made
    response = client.post(f"{API}/{nb}/marker_names/apply", json={"mapping": {"CD3": "CD8"}})
    assert response.status_code >= 400
    assert list(ad.read_h5ad(source, backed="r").var_names) == MARKERS
