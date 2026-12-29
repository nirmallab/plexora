"""Regions from the viewer: the calls the step makes, the regions it uses, and
how a change in the viewer reaches it.

Unit tests over the plan and the bookkeeping, with the ROI store stubbed; the
labelling itself is SCIMAP Pro's (its own tests cover hl.addExternalROI)."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import install, notebooks, regions, regionstep, tools

DOCUMENT = {"id": "nb_test", "context": {"kind": "dataset", "projects": ["imgA", "imgB"]}, "cells": []}
WORK = {"images": ["imgA", "imgB"], "image_column": "imageid", "coordinates": "px",
        "columns": [{"name": "phenotype", "kind": "category", "n": 4}], "exists": True}

STORE = {
    "imgA": {"revision": 3, "categories": [
        {"id": "tumor", "label": "Tumor", "color": "#f00", "qc": False},
        {"id": "tls", "label": "TLS", "color": "#0f0", "qc": False},
        {"id": "qc_blur_focus", "label": "Blur", "color": "#888", "qc": True}],
        "features": [{"id": "a1", "name": "", "category_id": "tumor", "hash": "h1"},
                     {"id": "a2", "name": "Bed", "category_id": "tls", "hash": "h2"},
                     {"id": "a3", "name": "", "category_id": "qc_blur_focus", "hash": "h3"}]},
    "imgB": {"revision": 1, "categories": [{"id": "tumor", "label": "Tumor", "color": "#f00", "qc": False}],
             "features": [{"id": "b1", "name": "", "category_id": "tumor", "hash": "h4"}]},
}


@pytest.fixture(autouse=True)
def _store(monkeypatch):
    monkeypatch.setattr(regions, "_inventory_of", lambda project: STORE.get(project, {
        "revision": None, "categories": [], "features": []}))
    monkeypatch.setattr(regions, "_correction_scales", lambda project: {})
    monkeypatch.setattr(regions, "digest", lambda document: "digest")
    # One call a project, whatever SCIMAP Pro is here (test_regions_every_image.py has the one-call plan).
    monkeypatch.setattr(install, "many_projects", lambda: False)


def test_the_run_is_one_sync_per_project_with_the_steps_choices():
    made = regionstep.plan(DOCUMENT, WORK, {"categories": ["Tumor", "TLS"], "overlap": "smallest"}, "imageid")
    calls = [*made["before"], {"key": made["key"], "kwargs": made["kwargs"]}]
    assert [c["key"] for c in calls] == ["hl.syncFromViewer"] * 2
    first = calls[0]["kwargs"]
    assert first["project"] == "imgA" and first["subset"] == ["imgA"] and first["what"] == ["regions"]
    assert first["regionsLabel"] == "ROI" and first["regionsBy"] == "category" and first["peer"] == "inprocess"
    options = first["regionOptions"]
    assert options["nameLabel"] == "ROI_name" and options["overlap"] == "smallest"
    assert options["outsideLabel"] == "Outside" and options["noRegionsLabel"] == "No regions"
    assert options["categories"] == ["Tumor", "TLS"]
    assert options["transform"] == {"imgA": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]}
    assert made["label"] == "ROI"
    assert made["writes_columns"] == ["obs:ROI", "obs:ROI_name"]
    assert len(made["regions"]["features"]) == 3, "Tumor and TLS regions, QC left out"


def test_qc_regions_go_to_their_own_column():
    made = regionstep.plan(DOCUMENT, WORK, {"categories": ["Tumor"], "qc": ["Blur"]}, "imageid")
    calls = [*made["before"], {"key": made["key"], "kwargs": made["kwargs"]}]
    qc = [c["kwargs"] for c in calls if c["kwargs"]["regionsLabel"] == "ROI_qc"]
    # One per project, so every image's cells have a value in the column.
    assert [q["project"] for q in qc] == ["imgA", "imgB"]
    assert all(q["regionOptions"]["categories"] == ["Blur"] for q in qc)
    assert "nameLabel" not in qc[0]["regionOptions"]
    assert "obs:ROI_qc" in made["writes_columns"]


def test_nothing_chosen_means_every_plain_category():
    plain, qc = regions.selected({}, regions.inventory(DOCUMENT, WORK))
    assert plain == ["Tumor", "TLS"] and qc == []


def test_a_column_the_step_did_not_make_is_never_overwritten():
    work = {**WORK, "columns": WORK["columns"] + [{"name": "ROI", "kind": "category", "n": 2}]}
    assert regions.free_label("ROI", work) == "ROI_viewer"
    made = regionstep.plan(DOCUMENT, work, {}, "imageid")
    assert made["label"] == "ROI_viewer"
    with pytest.raises(ValueError, match="did not make"):
        regionstep.plan(DOCUMENT, work, {"label": "ROI"}, "imageid")


def test_microns_are_placed_on_the_image_through_the_pixel_size():
    work = {**WORK, "coordinates": "um", "pixel_size": {"imgA": 0.5, "imgB": None}}
    made = regions.frames(DOCUMENT, work)
    assert made["imgA"]["xy"] == [[2.0, 0.0, 0.0], [0.0, 2.0, 0.0]]
    assert "pixel size" in made["imgB"]["error"]
    with pytest.raises(ValueError, match="pixel size"):
        regionstep.plan(DOCUMENT, work, {}, "imageid")


def test_no_regions_drawn_is_said_plainly(monkeypatch):
    monkeypatch.setattr(regions, "_inventory_of", lambda project: {"revision": 0, "categories": [], "features": []})
    with pytest.raises(ValueError, match="no ROIs yet"):
        regionstep.plan(DOCUMENT, WORK, {}, "imageid")


def test_a_change_is_seen_only_in_the_categories_the_step_uses(monkeypatch):
    made = regionstep.plan(DOCUMENT, WORK, {"categories": ["Tumor"]}, "imageid")
    cell = {"id": "c1", "tool": "regions", "run": {"status": "done", "effective": made}}
    assert regionstep.current(DOCUMENT, WORK, cell) is None
    # A TLS region reshaped: not this step's business.
    STORE["imgA"]["features"][1]["hash"] = "h2b"
    assert regionstep.current(DOCUMENT, WORK, cell) is None
    # A Tumor region reshaped and one added on imgB.
    STORE["imgA"]["features"][0]["hash"] = "h1b"
    STORE["imgB"]["features"].append({"id": "b2", "name": "", "category_id": "tumor", "hash": "h5"})
    try:
        change = regionstep.current(DOCUMENT, WORK, cell)
        assert change["diff"] == {"added": 1, "reshaped": 1, "renamed": 0, "moved": 0, "deleted": 0}
        assert regions.describe_diff(change["diff"]) == "1 added · 1 reshaped"
    finally:
        STORE["imgA"]["features"][0]["hash"] = "h1"
        STORE["imgA"]["features"][1]["hash"] = "h2"
        STORE["imgB"]["features"].pop()


def test_regions_already_in_the_file_are_found():
    work = {**WORK, "columns": [{"name": "rois_category", "kind": "category", "n": 3},
                                {"name": "rois_name", "kind": "category", "n": 5},
                                {"name": "plexora_qc_region", "kind": "category", "n": 2},
                                {"name": "Region_manual", "kind": "category", "n": 2},
                                {"name": "phenotype", "kind": "category", "n": 4}]}
    found = {c["name"]: c["kind"] for c in regions.existing(DOCUMENT, work)}
    assert found == {"rois_category": "viewer", "rois_name": "viewer", "plexora_qc_region": "qc",
                     "Region_manual": "named"}


def test_region_columns_group_and_compare_but_are_never_the_default_labels():
    document = {**DOCUMENT, "cells": [{"id": "r", "tool": "regions", "run": {
        "status": "done", "outputs": ["obs:ROI", "obs:ROI_name"], "effective": {"label": "ROI"}}}]}
    work = {**WORK, "columns": WORK["columns"] + [{"name": "ROI", "kind": "category", "n": 3},
                                                  {"name": "ROI_name", "kind": "category", "n": 6}]}
    roles = tools.column_roles(document, work)
    assert roles["ROI"] == "regions" and roles["ROI_name"] == "regions" and roles["phenotype"] == "labels"
    labels = tools.columns_for("labels", roles)
    assert labels[0] == "phenotype" and "ROI" in labels
    assert tools.default_choice("labels", labels, roles, document) == "phenotype"


def test_a_step_reading_regions_that_changed_runs_the_regions_first(monkeypatch):
    """The Regions step whose regions changed is named, to be queued as its
    own run first: its calls are never made inside the reader's run
    (ARCHITECTURE-08)."""
    made = regionstep.plan(DOCUMENT, WORK, {"categories": ["Tumor"]}, "imageid")
    regions_cell = {"id": "r", "tool": "regions", "params": {"categories": ["Tumor"]},
                    "run": {"status": "done", "tool": "regions", "outputs": ["obs:ROI", "obs:ROI_name"],
                            "effective": made}}
    document = {**DOCUMENT, "cells": [regions_cell]}
    effective = {"inputs": {"source": "ROI"}, "before": []}
    assert notebooks._stale_regions(document, WORK, effective, "other") == []
    STORE["imgB"]["features"].append({"id": "b2", "name": "", "category_id": "tumor", "hash": "h5"})
    try:
        assert notebooks._stale_regions(document, WORK, effective, "other") == ["r"]
        assert notebooks._stale_regions(document, WORK, {"inputs": {"source": "phenotype"}}, "other") == []
    finally:
        STORE["imgB"]["features"].pop()


def test_region_enrichment_reads_the_regions_and_the_cell_labels():
    document = {**DOCUMENT, "cells": [{"id": "r", "tool": "regions", "run": {
        "status": "done", "outputs": ["obs:ROI", "obs:ROI_name"], "effective": {"label": "ROI"}}}]}
    work = {**WORK, "columns": WORK["columns"] + [{"name": "ROI", "kind": "category", "n": 3},
                                                  {"name": "ROI_name", "kind": "category", "n": 6}]}
    eff = tools.effective("region_enrichment", {}, work, document, "e")
    assert eff["key"] == "sp.roiEnrichment"
    assert eff["kwargs"]["roi"] == "ROI" and eff["kwargs"]["feature"] == "phenotype"
    assert eff["kwargs"]["exclude"] == ["Outside", "No regions"]
    assert set(eff["inputs"].values()) == {"ROI", "phenotype"}


def test_the_outcome_is_read_from_the_data_the_step_ran_on(monkeypatch):
    """Run on the cells that passed quality, the labels are in that file: read from the main data, the step's card
    was empty."""
    from plexora.plugins.scimap.server import notebooks, regions, regionstep, results, store

    cell = {"id": "c1", "tool": "regions", "data_id": "d_s",
            "run": {"status": "done", "finished_at": 1, "effective": {"label": "ROI", "regions": {}}}}
    document = {"id": "nb", "cells": [cell], "data": [{"id": "main"}, {"id": "d_s"}]}
    monkeypatch.setattr(store, "load", lambda _id: document)
    monkeypatch.setattr(notebooks, "work_of", lambda _doc, data="main": {
        "path": f"/{data}.h5ad", "exists": True, "mtime": 1, "n_cells": 3,
        "columns": [{"name": "ROI"}] if data == "d_s" else []})
    monkeypatch.setattr(regions, "inventory", lambda *_a: {"categories": []})
    monkeypatch.setattr(results, "obs_column", lambda path, _name: ["Tumor", "Tumor", regions.OUTSIDE])
    out = regionstep.outcome("nb", "c1")
    assert out["columns"][0]["groups"] == [{"label": "Tumor", "cells": 2, "color": None}]
    assert out["columns"][0]["outside"] == 1 and out["written"] == ["ROI"]


def test_an_roi_name_two_images_share_is_counted_per_image(monkeypatch):
    """2026-12-27: "Lumen 1" of one image and "Lumen 1" of the next were one entry, their cells summed."""
    from plexora.plugins.scimap.server import notebooks, regions, regionstep, results, store

    features = [["imgA", "a1", "h", "Lumen 1", "Lumen"], ["imgA", "a2", "h", "Lumen 2", "Lumen"],
                ["imgB", "b1", "h", "Lumen 1", "Lumen"]]
    values = {"ROI": ["Lumen"] * 5 + ["Outside"], "ROI_name": ["Lumen 1"] * 4 + ["Lumen 2", "Outside"],
              "ROI_id": ["a1", "a1", "a1", "b1", "a2", "Outside"]}
    monkeypatch.setattr(store, "load", lambda _id: {"id": "nb2", "cells": [cell]})
    monkeypatch.setattr(notebooks, "work_of", lambda _doc, data="main": {
        "path": "/shared.h5ad", "exists": True, "mtime": 1, "n_cells": 6, "columns": [{"name": c} for c in values]})
    monkeypatch.setattr(regions, "inventory", lambda *_a: {"categories": []})
    monkeypatch.setattr(results, "obs_column", lambda path, name: values[name])

    def names(rows, at):
        nonlocal cell
        cell = {"id": "c1", "tool": "regions", "run": {"status": "done", "finished_at": at, "effective": {
            "label": "ROI", "regions": {"features": rows}}}}
        return [(r["label"], r.get("image"), r["cells"]) for r in regionstep.outcome("nb2", "c1")["names"]]

    cell = None
    assert names(features, 1) == [("Lumen 1", "imgA", 3), ("Lumen 2", None, 1), ("Lumen 1", "imgB", 1)]
    # A cell in two ROIs has an id of both: counted by name, as before.
    values["ROI_id"] = ["a1", "a1", "a1", "b1", "a1_a2", "Outside"]
    assert names(features, 2) == [("Lumen 1", None, 4), ("Lumen 2", None, 1)]


def test_every_bar_of_the_card_is_on_one_scale():
    """2026-12-27: 1% inside and 93% on images with no ROI had bars of the same length."""
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "static" / "scimapRegions.js").read_text(encoding="utf-8")
    assert "Math.max(1, col.outside || 0, col.none || 0, col.kept || 0, ...col.groups.map((g) => g.cells))" in js


def test_the_roi_column_wears_the_colors_the_rois_were_drawn_in(monkeypatch):
    """2026-12-27: a pink ROI category was purple in Subsets and in every plot."""
    from plexora.plugins.scimap.server import notebooks, palette

    made = regionstep.plan(DOCUMENT, WORK, {"categories": ["Tumor"]}, "imageid")
    tumor = next(c["color"] for c in regions.inventory(DOCUMENT, WORK)["categories"] if c["label"] == "Tumor")
    assert made["regions"]["colors"] == {"Tumor": tumor}
    document = {**DOCUMENT, "cells": [{"id": "r", "tool": "regions", "run": {"status": "done", "effective": made}}]}
    work = {"path": "/roi-colors.h5ad", "columns": [{"name": made["label"], "kind": "category",
            "categories": ["Tumor", "Outside", "Tumor_Stroma"], "colors": {"Tumor": "#111111", "Tumor_Stroma": "#222222"}}]}
    monkeypatch.setattr(palette, "picked", lambda _nb: {})
    colors = notebooks._inherit_colors(document, work)["columns"][0]["colors"]
    assert colors["Tumor"] == tumor and colors["Tumor_Stroma"] == "#222222" and colors["Outside"] == "#AEB6C2"
    assert work["columns"][0]["colors"]["Tumor"] == "#111111", "the record it was read from is left as it was"
    # A color picked in the notebook stands.
    monkeypatch.setattr(palette, "picked", lambda _nb: {made["label"]: {"Tumor": "#abcdef"}})
    assert notebooks._inherit_colors(document, work)["columns"][0]["colors"]["Tumor"] == "#111111"
