"""Preprocess leaves markers out of an AnnData or SpatialData table too, not only a flat one (owner 2026-12-16).

A flat table's reader is given the chosen markers and `removeDna`; a table read as it is (`io.init`) has the
left-out markers moved to obs and dropped by `pp.dropFeatures` (server/working.py `markers_left_out`). Such a
table is copied, never changed in place, and keeps every marker unless the person leaves some out: DNA, AF and
background are left out by default only for a flat table (`drop_dna_default`).
"""

from __future__ import annotations

from pathlib import Path

import anndata as ad
import numpy as np
import pytest

from plexora.plugins.scimap.server import working
from plexora.plugins.scimap.tests.test_crc_flow import MARKERS, PROJECT, _make, _ok, _run

API = "/plugins/scimap/api/notebooks"
SETUP = Path(__file__).resolve().parents[1] / "static" / "scimapSetup.js"


def test_markers_left_out_follows_the_choice_then_the_dna_switch():
    names = ["DNA1", "CD3", "CD8", "PANCK"]
    assert working.markers_left_out(names, {}) == []
    assert working.markers_left_out(names, {"drop_dna": True}) == ["DNA1"]
    assert working.markers_left_out(names, {"drop_dna": False, "markers": ["CD3", "PANCK"]}) == ["DNA1", "CD8"]
    assert working.markers_left_out(names, {"drop_dna": True, "markers": ["DNA1", "CD3"]}) == ["DNA1", "CD8", "PANCK"]
    # A choice that would leave no marker leaves none out, as the flat-table reader does.
    assert working.markers_left_out(names, {"drop_dna": True, "markers": ["DNA1"]}) == ["CD3", "CD8", "PANCK"]
    assert working.markers_left_out(names, {"markers": ["not there"]}) == []


@pytest.fixture
def made(tmp_path, monkeypatch):
    client = _make(tmp_path, monkeypatch)
    body = _ok(client.post(API, json={"kind": "project", "ref": PROJECT}))
    nb = body["notebook_id"]
    _ok(client.post(f"{API}/{nb}/workflow", json={"ops": [{"op": "choose_mode", "mode": "custom"}]}))
    prepare = body["view"]["notebook"]["cells"][0]["id"]
    return client, nb, prepare, tmp_path / "crc" / "cells.h5ad"


def test_an_h5ad_keeps_every_marker_and_its_place_unless_some_are_left_out(made):
    client, nb, _, _ = made
    data = _ok(client.get(f"{API}/{nb}/data"))
    assert data["data"]["markers"]["drop_default"] is False
    assert _ok(client.get(f"{API}/{nb}/plan"))["plan"]["mode"] == "in_place"


def test_prepare_leaves_chosen_markers_out_of_a_copy_and_keeps_their_values(made):
    client, nb, prepare, source = made
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": prepare,
                                                   "params": {"markers": ["CD3", "PANCK", "CD68"]}}]}))
    assert _ok(client.get(f"{API}/{nb}/plan"))["plan"]["mode"] == "copy"
    view, _ = _run(client, nb, prepare)
    work = view["working"]
    assert work["mode"] == "copy" and work["path"] != str(source)
    made_file = ad.read_h5ad(work["path"])
    assert list(made_file.var_names) == ["CD3", "PANCK", "CD68"]
    original = ad.read_h5ad(source)
    assert list(original.var_names) == MARKERS  # the project's own file is untouched
    # The left-out markers' values stay in the table, as obs columns.
    for marker in ("CD8", "CD20"):
        kept = made_file.obs[marker].to_numpy()
        want = np.asarray(original[made_file.obs_names, marker].X).ravel()
        assert np.allclose(kept, want)
    call = next(c for c in working.read_record(work["path"])["calls"] if c["function"] == "io.init")
    assert call["markers_left_out"] == ["CD8", "CD20"]


def test_the_exported_script_names_the_markers_left_out():
    from plexora.plugins.scimap.server import export

    run = {"working": {"file": "cells.h5ad", "calls": [{"function": "io.init", "file": "cells.h5ad",
                                                         "markers_left_out": ["CD8", "CD20"]}]}}
    lines = export._call_lines({"tool": "prepare"}, run, {})
    assert any("Left out of the markers" in line and "'CD20', 'CD8'" in line for line in lines)


def test_the_setup_page_offers_markers_for_a_table_read_as_it_is():
    js = SETUP.read_text(encoding="utf-8")
    # The AnnData/SpatialData branch shows the Markers picker and the DNA switch, not only Rename.
    assert "list.append(...[this.markersRow(), across, this.renameRow(common), this.nuclearRow()].filter(Boolean));" in js
    # The DNA switch's unset state is the server's default for these tables.
    assert ".drop_default !== false : params.drop_dna !== false" in js


def test_a_table_measured_from_the_image_leaves_dna_out_like_a_flat_one(tmp_path, monkeypatch):
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import context as ctx

    def table(name, **uns):
        path = tmp_path / name
        made = ad.AnnData(np.ones((3, 2), "f4"), obs=pd.DataFrame(index=list("abc")),
                          var=pd.DataFrame(index=["Hoechst", "CD3"]))
        made.uns.update(uns)
        made.write_h5ad(path)
        return str(path)

    tables = {"own": {"type": "anndata", "src": table("own.h5ad")},
              "measured": {"type": "anndata", "src": table("measured.h5ad", quantification={"images": 1})}}
    monkeypatch.setattr(ctx, "table_of", lambda name: tables[name])
    assert working.drop_dna_default(["own"]) is False
    assert working.drop_dna_default(["measured"]) is True
    # Prepared before with everything kept: a re-Prepare keeps everything.
    monkeypatch.setattr(working, "read_record", lambda path: {"calls": [{"function": "io.init"}]})
    assert working.drop_dna_default(["measured"], {"path": tables["own"]["src"]}) is False
    monkeypatch.setattr(working, "read_record", lambda path: {"calls": [{"function": "io.init", "markers_left_out": ["Hoechst"]}]})
    assert working.drop_dna_default(["measured"], {"path": tables["own"]["src"]}) is True
