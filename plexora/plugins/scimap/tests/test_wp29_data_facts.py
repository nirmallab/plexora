"""WP29: data facts -- units, positions, missing values, control probes.

- A radius is in the coordinates' recorded unit, never the field's static "px" (BEGINNER-R5-02, BIOLOGIST-02).
- Images in pixels of different sizes are converted to µm image by image through SCIMAP Pro
  (`pp.micronCoordinates`); images whose units differ with no pixel size are refused with a plain reason, and an
  image with no pixel size is asked for once (QA-DATA-16, owner D12).
- Missing or infinite values in X name their columns and offer "Leave the N cells out"; cells without a position
  are counted on the card and left out of spatial steps (QA-R5-09).
- Control probes still in the matrix are counted from the file's names with SCIMAP Pro's rule, said on the card
  with "Prepare again", and kept out of the views' features (INTERPRETATION-R5-03, UX-R5-08, BEGINNER-06).
- The stain rule matches whole names on imaging only (BEGINNER-R5-07); the Nuclear stain field reads a stain kept
  in obs (BIOLOGIST-R5-13, PRINCIPLES-07).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import datacard, facts, results, tools, units, validate, views, working
from plexora.plugins.scimap.server.adapter import RunError

ROOT = Path(__file__).resolve().parents[1]
CELLS = ROOT / "static/scimapCells.js"


def _doc(*projects):
    return {"context": {"kind": "dataset", "projects": list(projects)}, "cells": []}


def _imaging(**extra):
    return {"exists": True, "coordinates": "px", "image_column": "imageid", "x_column": "X_centroid",
            "y_column": "Y_centroid", "data_mode": "imaging", "markers": ["CD3", "CD20"], **extra}


# -- units: the radius field, per-image µm, the refusal, the ask ------------------------------------------------

def test_beginner_r5_02_the_radius_field_reads_the_recorded_unit_not_px():
    """The page's unit text: µm data shows "µm" with no conversion; px data of a known pixel size is shown in µm too."""
    source = CELLS.read_text(encoding="utf-8")
    body = source[source.index("function unitText"):source.index("const stainsOf")]
    assert 'work.coordinate_unit || work.coordinates) === "um"' in source and 'isUm(' in body
    assert 'umPerPx(ctx) ? "µm" : "px"' in body
    # The server's field note says the same unit.
    work = _imaging(coordinates="um", coordinate_unit="um", spacing={"median": 7.0})
    note = tools.field_notes("interaction", {"radius": 14}, work)["radius"]
    assert "7 µm apart" in note and "14 µm reaches" in note


def test_qa_data_16_images_in_pixels_of_different_sizes_are_converted_per_image():
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    document = _doc("pA", "pB")
    work = _imaging(images=["pA", "pB"], pixel_size={"pA": 0.5, "pB": 0.25},
                    spacing={"median": 20.0, "per_image": {"pA": 14.0, "pB": 28.0}},
                    columns=[{"name": "phenotype", "kind": "category"}])
    found = units.scale(document, work)
    assert found["unit"] == "um" and found["convert"] == {"pA": 0.5, "pB": 0.25}
    assert found["spacing"] == pytest.approx(7.0) and not found["refuse"] and not found["ask"]
    work["spatial_scale"] = found
    assert views.unit_of(work) == "µm"
    eff = tools.effective("distance", {"source": "phenotype"}, work, {**document, "cells": [{"id": "c1", "tool": "distance"}]}, "c1")
    first = eff["before"][0]
    assert first["key"] == "pp.micronCoordinates"
    assert first["kwargs"]["micronsPerUnit"] == {"pA": 0.5, "pB": 0.25}
    assert eff["kwargs"]["xCoordinate"] == units.X_UM and eff["kwargs"]["yCoordinate"] == units.Y_UM
    # The radius a new step starts from is in µm too: about twice the median spacing in µm, as a round number.
    assert tools.derived_radius(work) == 15


def test_qa_data_16_one_pixel_size_keeps_pixels_and_needs_no_conversion():
    work = _imaging(images=["pA", "pB"], pixel_size={"pA": 0.5, "pB": 0.5})
    found = units.scale(_doc("pA", "pB"), work)
    assert found["unit"] == "px" and found["microns_per_unit"] == 0.5 and not found["convert"]


def test_qa_data_16_two_scales_with_no_pixel_size_is_refused_with_a_plain_reason():
    """two_scales: one tissue model, image A in µm and image B x20, no unit recorded. The spatial steps
    are refused until each image has its pixel size; nothing is pooled. (Built here: the review's
    two_scales.h5ad was a gitignored scratch input.)"""
    rng = np.random.default_rng(16)
    side = 40
    grid = np.stack(np.meshgrid(np.arange(side), np.arange(side)), -1).reshape(-1, 2) * 10.0
    tissue = grid + rng.normal(0, 1.5, grid.shape)              # cells about 10 µm apart
    xy = np.vstack([tissue, tissue * 20.0])                       # image B: the same tissue, x20
    images = np.array(["scaleA_um"] * len(tissue) + ["scaleB_px"] * len(tissue))
    spaced = facts.spacing(xy, images)
    document = _doc("two_scales")
    work = _imaging(images=["scaleA_um", "scaleB_px"], pixel_size={"two_scales": None}, spacing=spaced)
    found = units.scale(document, work)
    assert found["refuse"].startswith("The images seem to be in different units")
    assert "scaleA_um" in found["refuse"] and "scaleB_px" in found["refuse"]
    for tool in ("distance", "interaction", "neighborhoods"):
        assert validate.blocked(document, work, tool) == "The images seem to be in different units"
        with pytest.raises(RunError) as refused:
            tools.effective(tool, {}, work, {**document, "cells": [{"id": "c1", "tool": tool}]}, "c1")
        assert "different units" in refused.value.message
    # Expression steps are untouched.
    assert validate.blocked(document, work, "cluster") == ""


def test_owner_d12_an_image_without_a_pixel_size_is_asked_for_and_not_blocked():
    document = _doc("pA", "pB")
    work = _imaging(images=["pA", "pB"], pixel_size={"pA": 0.5, "pB": None},
                    spacing={"median": 14.0, "per_image": {"pA": 14.0, "pB": 15.0}})
    found = units.scale(document, work)
    assert found["ask"] == ["pB"] and not found["refuse"] and found["unit"] == "px"
    assert units.ask_text(found) == "No pixel size for pB: distances are in pixels. Set it to read them in µm."
    assert validate.blocked(document, work, "distance") == ""
    # Asked once (the card's positions row and the step), not again as a check.
    assert not [i for i in validate.cheap(document, work) if i["id"].startswith("coords.") and "pixel" in i["id"]]
    # Micrometre data is never asked.
    assert not units.scale(document, {**work, "coordinates": "um"})["ask"]


def test_qa_data_16_a_converted_step_is_drawn_and_computed_on_the_micrometre_columns():
    from plexora.plugins.scimap.server import figures

    work = _imaging(images=["pA", "pB"], spatial_scale={"unit": "um", "convert": {"pA": 0.5, "pB": 0.25}})
    eff = {"inputs": {"source": "kmeans"}, "kwargs": {"xCoordinate": units.X_UM, "yCoordinate": units.Y_UM}}
    c = views.context("interaction", eff, work)
    assert (c.x, c.y) == (units.X_UM, units.Y_UM)
    call = figures.compute_call("interaction", eff, work)
    assert call["kwargs"]["xCoordinate"] == units.X_UM and call["unit"] == "µm"


# -- missing values and missing positions ---------------------------------------------------------------------

def test_qa_r5_09_nan_in_x_names_the_columns_and_offers_to_leave_the_cells_out(tmp_path):
    rng = np.random.default_rng(0)
    n = 200
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                          "Y_centroid": rng.uniform(0, 500, n), "CD3": rng.gamma(2, 30, n),
                          "NANM": rng.gamma(2, 30, n)})
    frame.loc[:29, "NANM"] = np.nan
    frame.loc[5, "CD3"] = np.inf
    path = tmp_path / "edge.csv"
    frame.to_csv(path, index=False)
    found = working.nonfinite_counts(path, ["CD3", "NANM"])
    assert found == {"columns": {"NANM": 30, "CD3": 1}, "cells": 30}
    offer = working.nonfinite_offer(path, {"markers": ["CD3", "NANM"]})
    assert offer.code == "non_finite_values"
    assert offer.message.startswith("30 cells have missing or infinite values: NANM (30), CD3 (1).")
    assert "sm." not in offer.message and "flagInvalid" not in offer.message
    assert offer.action == {"label": "Leave the 30 cells out", "kind": "prepare_params", "params": {"log": False}}


def test_qa_r5_09_prepare_turns_the_readers_refusal_into_the_offer(tmp_path):
    """The real reader (log=True) refuses NaN; Prepare's flat-table read answers with the offer."""
    sm = pytest.importorskip("scimappro")
    rng = np.random.default_rng(1)
    n = 120
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                          "Y_centroid": rng.uniform(0, 500, n), "CD3": rng.gamma(2, 30, n),
                          "NANM": rng.gamma(2, 30, n)})
    frame.loc[:9, "NANM"] = np.nan
    path = tmp_path / "edge.csv"
    frame.to_csv(path, index=False)
    kwargs = {"markers": ["CD3", "NANM"], "log": True, "verbose": False, "progress": False}
    with pytest.raises(Exception) as raised:
        sm.io.readIntensityTable(str(path), **kwargs)
    assert type(raised.value).__name__ == "NonFiniteError"
    assert working.nonfinite_offer(path, kwargs).action["label"] == "Leave the 10 cells out"
    # The offer's setting reads them unlogged, which the reader accepts; Prepare then flags and subsets.
    adata = sm.io.readIntensityTable(str(path), **{**kwargs, "log": False})
    assert int(np.isnan(adata.X).any(axis=1).sum()) == 10


def test_qa_r5_09_cells_without_a_position_are_counted_and_left_out_of_spatial_steps(monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    document = {"cells": [], "working": {"checks": {"n_obs": 3000, "coordinates": [
        {"source": "obs", "x": "X_centroid", "y": "Y_centroid", "finite": 2937}]}}}
    work = _imaging(n_cells=3000, images=["a"])
    assert units.unplaced(document, work) == 63
    assert units.unplaced_text(63) == "63 cells without a position are left out of spatial steps"
    issues = {i["id"]: i for i in validate.cheap(document, work)}
    assert issues["coords.unplaced"]["counts"] == {"cells": 63} and not issues["coords.unplaced"]["blocks"]


def test_qa_r5_09_the_card_counts_cells_without_a_position(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _card_work(tmp_path)
    document = {"cells": [], "working": {"checks": {"n_obs": 200, "coordinates": [
        {"source": "obs", "x": "X_centroid", "y": "Y_centroid", "finite": 190}]}}}
    positions = _row(datacard.build(document, work, "imaging"), "positions")
    assert positions["unplaced"] == 10
    assert "10 cells without a position are left out of spatial steps" in positions["note"]


# -- the PR-6.5 rule (D12): asked once, only when an image has no pixel size -----------------------------------

def test_owner_d12_the_card_asks_for_a_pixel_size_only_when_an_image_has_none(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _card_work(tmp_path, images=["a"], pixel_size={"a": None})
    document = {"context": {"projects": ["a"]}, "cells": []}
    card = datacard.build(document, work, "imaging")
    positions = _row(card, "positions")
    assert positions["ask"]["kind"] == "pixel_size" and positions["ask"]["images"] == ["a"]
    assert card["positions"]["ask"]["images"] == ["a"]
    # With a pixel size, nothing is asked.
    known = datacard.build(document, {**work, "pixel_size": {"a": 0.65}}, "imaging")
    assert "ask" not in _row(known, "positions") and "ask" not in known["positions"]


# -- control probes ------------------------------------------------------------------------------------------

def test_interpretation_r5_03_controls_still_in_the_matrix_are_counted_from_the_files_names(tmp_path, monkeypatch):
    """A Xenium file prepared before the readers set controls aside: its var holds NegControl probes and the
    record has none. The card counts them with SCIMAP Pro's rule and offers to prepare again."""
    pytest.importorskip("scimappro")
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _card_work(tmp_path, markers=["EPCAM", "CD3E", "NegControlProbe_00034", "NegControlCodeword_0511",
                                          "BLANK_0001"], data_mode="st-cell", coordinates="um")
    features = _row(datacard.build({"cells": []}, work, "st-cell"), "features")
    assert features["value"] == "2 genes" and features["state"] == "check"
    assert features["note"] == "3 control probes are still analysed as genes · Prepare again to set them aside"
    assert features["action"] == {"kind": "prepare_again", "label": "Prepare again"}
    assert features["lists"][0]["names"] == ["NegControlProbe_00034", "NegControlCodeword_0511", "BLANK_0001"]
    # UX-R5-08: they stay out of the views' features, so out of the top-N picker, meanwhile.
    assert views._view_markers(work) == ["EPCAM", "CD3E"]


def test_beginner_06_controls_set_aside_by_prepare_are_said_as_before(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    work = _card_work(tmp_path, markers=["EPCAM", "CD3E"], data_mode="st-cell", coordinates="um",
                      controls={"n": 61, "names": ["NegControlProbe_1"]})
    features = _row(datacard.build({"cells": []}, work, "st-cell"), "features")
    assert features["note"] == "61 control probes set aside for quality checks" and features["state"] == "ok"


# -- the stain rule and the Nuclear stain field ---------------------------------------------------------------

def test_beginner_r5_07_a_gene_named_like_a_stain_stays_a_gene():
    for name in ("DNA1", "DNA_2", "DAPI", "Hoechst33342", "H3"):
        assert tools.is_stain(name), name
    for name in ("DNAAF1", "DNAJB1", "DAPK1", "H3F3A"):
        assert not tools.is_stain(name), name
    rna = {"data_mode": "st-cell", "markers": ["DNAAF1", "DNA1", "EPCAM"]}
    assert not tools.is_stain("DNA1", rna)
    assert tools._markers(None, rna) is None  # every gene, DNAAF1 included
    imaging = _imaging(markers=["DNA1", "DNAAF1", "CD3"])
    assert tools._markers(None, imaging) == ["DNAAF1", "CD3"]
    # The page reads the server's list, not a pattern of its own.
    source = CELLS.read_text(encoding="utf-8")
    assert "const NUCLEAR" not in source and "stainsOf(ctx)" in source


def test_biologist_r5_13_the_nuclear_field_reads_a_stain_kept_in_obs():
    """Tonsil-shaped: Prepare left DNA1 out of the markers and kept it in obs. The field offers it, Automatic
    picks it, the faint-nucleus check runs on it as an obs column, and the headline names it."""
    work = _imaging(markers=["CD3", "CD20", "CD68"], markers_dropped=["DNA1"],
                    columns=[{"name": "DNA1", "kind": "number"}, {"name": "Area", "kind": "number"},
                             {"name": "imageid", "kind": "category"}])
    assert tools.nuclear_choices(work) == ["DNA1"]
    assert tools.nuclear_marker(None, work) == "DNA1"
    assert tools.nuclear_left_out(work) == []
    before, folds, checks = [], [], {}
    tools._cell_checks({}, work, "qc", "imageid", before, lambda where, reason: folds.append(reason), checks, 1.0)
    assert checks["dna"] == "DNA1" and "no_stain" not in checks
    dna = next(b for b in before if b["label"] == "qc_dna")
    assert "DNA1" in (dna["kwargs"].get("ranges") or {}) and "markers" not in dna["kwargs"]
    assert "faint nucleus" in folds
    note = results._quality_checks_note({"checks": checks})
    assert "DNA1 stain" in note and "no faint-nucleus check" not in note


def test_principles_07_the_empty_message_shows_only_when_no_stain_exists():
    work = _imaging(markers=["CD3"], columns=[{"name": "Area", "kind": "number"}])
    assert tools.nuclear_choices(work) == []
    field = next(f for f in tools.TOOLS["quality"]["fields"] if f["name"] == "nuclear")
    assert field["empty"].startswith("No channel is named like a nuclear stain")


# -- helpers --------------------------------------------------------------------------------------------------

def _card_work(tmp_path, **extra):
    import anndata as ad

    rng = np.random.default_rng(0)
    markers = extra.pop("markers", ["CD3", "CD20", "CD68", "PANCK"])
    n = 200
    obs = pd.DataFrame({"imageid": ["a"] * n, "X_centroid": rng.uniform(0, 300, n),
                        "Y_centroid": rng.uniform(0, 300, n)}, index=[str(i) for i in range(n)])
    path = tmp_path / "w.h5ad"
    ad.AnnData(rng.random((n, len(markers))).astype(np.float32), obs=obs,
               var=pd.DataFrame(index=markers)).write_h5ad(path)
    work = {"exists": True, "path": str(path), "n_cells": n, "images": ["a"], "markers": markers,
            "coordinates": "px", "pixel_size": {"a": 0.65}, "image_column": "imageid",
            "x_column": "X_centroid", "y_column": "Y_centroid", "x_logged": True,
            "spacing": {"median": 15.0, "per_image": {"a": 15.0}, "cells": n, "measured": "every position"}}
    work.update(extra)
    return work


def _row(card, key):
    return next(r for r in card["rows"] if r["key"] == key)
