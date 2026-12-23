"""The notebook's data foundations: image identity, errors, numerics, facets.

The case these were written for: an AnnData used in place whose image column
is `section_id` (value `s04_cycif_LSP35766A`) in a project called
`lsp35766_p193_2`. The notebook read a hard-coded `imageid`, held no images,
and every step that placed cells on an image fell back to the project's name.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import errors, facets, images, notebooks, settings, subsetstep, tools
from plexora.plugins.scimap.server.adapter import RunError

ad = pytest.importorskip("anndata")

PROJECT = "lsp35766_p193_2"
VALUE = "s04_cycif_LSP35766A"


def _doc(projects=(PROJECT,), links=None, cells=()):
    doc = {"id": "nb_t", "context": {"kind": "project" if len(projects) == 1 else "dataset",
                                     "id": projects[0], "name": projects[0], "projects": list(projects)},
           "working": {"path": "/tmp/w.h5ad"}, "cells": list(cells)}
    if links:
        doc["image_links"] = links
    return doc


def _work(values=(VALUE,), column="section_id", **extra):
    return {"exists": True, "path": "/tmp/w.h5ad", "image_column": column, "images": list(values),
            "image_counts": {v: 10 for v in values}, "n_cells": 10 * len(values), **extra}


# -- the image registry ------------------------------------------------------------


def test_one_project_whose_value_is_not_its_name_is_assumed_and_shown_as_the_project():
    mapping = images.build(_doc(), _work())
    entry = mapping["entries"][0]
    assert entry["project"] == PROJECT and entry["status"] == images.ASSUMED
    assert entry["display"] == PROJECT and entry["value"] == VALUE
    assert mapping["projects"][PROJECT] == {"values": [VALUE], "primary": VALUE, "status": "one"}
    assert images.image_scope(_doc(), _work()) == [{"name": VALUE, "project": PROJECT, "display": PROJECT}]
    assert mapping["unresolved"] == []


def test_a_dataset_whose_values_are_its_project_names_matches_them():
    doc, work = _doc(("a", "b")), _work(("a", "b"), column="imageid")
    mapping = images.build(doc, work)
    assert [e["status"] for e in mapping["entries"]] == [images.MATCHED, images.MATCHED]
    assert images.table_scope(doc, work) == {"a": "a", "b": "b"}


def test_several_values_in_one_project_refuse_the_image_scope_until_one_is_chosen():
    doc, work = _doc(), _work(("s1", "s2"))
    mapping = images.build(doc, work)
    assert mapping["projects"][PROJECT]["status"] == "unresolved"
    assert images.image_scope(doc, work) == []
    with pytest.raises(RunError) as caught:
        images.image_scope(doc, work, strict=True)
    assert caught.value.code == "image_unresolved"
    assert caught.value.detail["values"] == ["s1", "s2"]
    # Table scope is unaffected: gates still read every cell of the project.
    assert images.table_scope(doc, work) == {"s1": PROJECT, "s2": PROJECT}
    images.link(doc, value="s2", primary_of=PROJECT)
    assert images.primary(doc, work, PROJECT) == "s2"
    assert images.build(doc, work)["fingerprint"] != mapping["fingerprint"]


def test_a_value_no_project_claims_in_a_dataset_is_unresolved_until_linked():
    doc, work = _doc(("a", "b")), _work(("a", "slide_7"), column="imageid")
    assert "slide_7" in images.build(doc, work)["unresolved"]
    images.link(doc, value="slide_7", project="b")
    mapping = images.build(doc, work)
    assert mapping["unresolved"] == []
    assert images.project_of(doc, work, "slide_7") == "b"


def test_check_subset_names_the_values_that_are_not_images():
    with pytest.raises(RunError) as caught:
        images.check_subset(_doc(), _work(), [PROJECT])
    assert caught.value.code == "unknown_image"
    assert caught.value.detail["known"] == [VALUE]
    assert images.check_subset(_doc(), _work(), [VALUE]) == [VALUE]


def _in_place_file(path, values):
    rng = np.random.default_rng(0)
    obs = pd.DataFrame({"section_id": pd.Categorical(values),
                        "X_centroid": rng.uniform(0, 100, len(values)),
                        "Y_centroid": rng.uniform(0, 100, len(values)),
                        "reg_cycif_centroid_x_whole_px": rng.uniform(0, 900, len(values)),
                        "reg_cycif_centroid_y_whole_px": rng.uniform(0, 900, len(values))},
                       index=[f"c{i}" for i in range(len(values))])
    ad.AnnData(rng.gamma(2.0, 30.0, (len(values), 3)).astype("float32"), obs=obs).write_h5ad(path)


def test_describe_reads_the_records_image_column(tmp_path):
    from plexora.plugins.scimap.server import working

    path = tmp_path / "w.h5ad"
    _in_place_file(path, [VALUE] * 5 + ["other"] * 2)
    assert working.describe(path)["images"] == []  # no imageid column
    info = working.describe(path, image_column="section_id")
    assert info["images"] == ["other", VALUE]
    assert info["image_counts"] == {VALUE: 5, "other": 2}


def test_regions_place_a_projects_regions_on_its_primary_value(monkeypatch):
    from plexora.plugins.scimap.server import regions

    monkeypatch.setattr(regions, "_inventory_of", lambda project: {
        "revision": 1, "categories": [{"id": "k1", "label": "Tumor", "qc": False}],
        "features": [{"id": "f1", "category_id": "k1", "hash": "h", "name": "T1"}]})
    inv = regions.inventory(_doc(), _work())
    assert inv["images"] == [{"name": VALUE, "project": PROJECT, "regions": 1, "shown": True}]
    assert inv["unresolved"] == []
    assert regions.features(_doc(), _work(), ["Tumor"]) == [[VALUE, "f1", "h", "T1", "Tumor"]]
    # Two values, neither chosen: listed, placed on no cells, and said.
    inv = regions.inventory(_doc(), _work(("s1", "s2")))
    assert inv["unresolved"] == [PROJECT]
    assert all(not i["shown"] for i in inv["images"])
    assert regions.features(_doc(), _work(("s1", "s2")), ["Tumor"]) == []


# -- errors ----------------------------------------------------------------------


@pytest.mark.parametrize("exc, code", [
    (ValueError("Cannot specify integer `bins` when input data contains infinity"), "non_finite_values"),
    (ValueError("Input contains NaN"), "non_finite_values"),
    (KeyError("CD99"), "invalid_input"),
    (TimeoutError("A step is writing the working file."), "busy"),
    (FileNotFoundError("no such file: /gone.h5ad"), "file_unavailable"),
    (MemoryError(), "not_enough_memory"),
    (ValueError("Subset names image(s) ['p'] not in obs['section_id']"), "unknown_image"),
])
def test_translate_names_what_went_wrong(exc, code):
    err = errors.translate(exc)
    assert err.code == code
    assert err.title == errors.TITLES[code]


def test_an_unexpected_failure_has_a_reference_and_no_traceback_on_the_page():
    err = errors.translate(RuntimeError("boom\nsecond line"), log=False)
    assert err.code == "internal_error"
    assert err.message.startswith("boom (reference ")
    assert "traceback" not in err.detail and len(err.detail["reference"]) == 8
    body = errors.answer(err)
    assert body["success"] is False and body["error"] == "internal_error"


def test_a_named_scimappro_refusal_keeps_its_own_words():
    class NonFiniteError(ValueError):
        pass

    err = errors.translate(NonFiniteError("X holds -1 in 147 cells"))
    assert err.code == "non_finite_values" and err.message == "X holds -1 in 147 cells"
    assert err.action["kind"] == "data_settings"


@pytest.fixture
def client():
    import plexora
    from plexora.server import plugins as plugin_registry

    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return plexora.app.test_client()


def test_no_route_answers_an_html_500(client, monkeypatch):
    from plexora.plugins.scimap.server import routes

    def boom(*a, **k):
        raise RuntimeError("kaput")

    # Guarded route.
    monkeypatch.setattr(notebooks, "subset_count", boom)
    response = client.post("/plugins/scimap/api/notebooks/nb_x/subset/count", json={"where": {}})
    assert response.status_code == 500 and response.is_json
    assert response.get_json()["error"] == "internal_error"
    # Unguarded route: the blueprint's backstop.
    monkeypatch.setattr(routes, "status_payload", boom)
    response = client.get("/plugins/scimap/api/status")
    assert response.status_code == 500 and response.is_json
    assert response.get_json()["error"] == "internal_error"


# -- subset --------------------------------------------------------------------------


def test_subset_conditions_keep_numbers_as_numbers():
    work = {"columns": [{"name": "area", "kind": "number"}, {"name": "type", "kind": "category"}]}
    where = subsetstep.clean_where({"area": ["3", 4.5], "type": [1, "B"]}, work)
    assert where == {"area": [3.0, 4.5], "type": ["1", "B"]}
    with pytest.raises(ValueError, match="holds numbers"):
        subsetstep.clean_where({"area": ["big"]}, work)
    with pytest.raises(ValueError, match="above the highest"):
        subsetstep.clean_where({"area": {"min": 5, "max": 1}}, work)
    assert subsetstep.describe({"area": [3.0, 4.5]}) == ["area: 3, 4.5"]


def test_subset_count_without_tl_subset_is_a_plain_refusal(monkeypatch):
    from plexora.plugins.scimap.server import install, store

    monkeypatch.setattr(install, "supports", lambda feature: feature != "subset")
    monkeypatch.setattr(store, "load", lambda nb: _doc())
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: _work())
    with pytest.raises(RunError) as caught:
        notebooks.subset_count("nb_t", None, {"section_id": [VALUE]})
    assert caught.value.code == "not_available"


# -- numerics -------------------------------------------------------------------------


def _imaging(**extra):
    return {"exists": True, "path": "/tmp/w.h5ad", "image_column": "imageid", "images": ["a"],
            "raw": False, "x_logged": False, "layers": ["X", "mean_raw"],
            "markers": ["CD3", "CD8", "PANCK", "CD20"], "columns": [], "n_cells": 100, **extra}


def test_pca_on_imaging_logs_and_scales_and_never_selects_variable_genes():
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    made = tools.effective("pca", {}, _imaging(), _doc(("a",)), "c1")
    keys = [step["key"] for step in made["before"]]
    assert "pp.highlyVariableGenes" not in keys
    assert keys == ["pp.transform", "pp.scale", "pp.pca"]
    transform, scale, pca = made["before"]
    # No `recompute` (2026-12-22): SCIMAP Pro's ledger keeps an unchanged log layer, scaling and graph.
    assert transform["kwargs"] == {"method": "log1p", "layer": None, "targetLayer": "log"}
    assert scale["kwargs"]["layer"] == "log" and scale["kwargs"]["targetLayer"] == tools.SCALED_LAYER
    assert "recompute" not in scale["kwargs"] and "recompute" not in made["kwargs"]
    assert pca["kwargs"]["layer"] == tools.SCALED_LAYER
    assert pca["kwargs"]["useHighlyVariable"] is False
    assert pca["kwargs"]["nComps"] == 3  # four markers: at most three components
    assert made["key"] == "pp.neighbors"


def test_pca_reads_the_log_layer_when_there_is_one_and_scales_only_when_asked():
    made = tools.effective("pca", {"scale": False}, _imaging(layers=["X", "log"]), _doc(("a",)), "c1")
    assert [s["key"] for s in made["before"]] == ["pp.pca"]
    assert made["before"][0]["kwargs"]["layer"] == "log"


def test_a_ranking_never_reads_unlogged_intensities():
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    made = tools.effective("markers", {"source": "type"}, _imaging(
        columns=[{"name": "type", "kind": "category", "n": 2, "categories": ["a", "b"]}]),
        {**_doc(("a",)), "cells": []}, "c1")
    assert made["kwargs"]["layer"] == "log"
    assert made["before"][0]["key"] == "pp.transform"
    logged = tools.effective("markers", {"source": "type"}, _imaging(
        x_logged=True, columns=[{"name": "type", "kind": "category", "n": 2, "categories": ["a", "b"]}]),
        _doc(("a",)), "c1")
    assert logged["kwargs"]["layer"] is None and logged["before"] == []


def test_counts_data_still_asks_to_normalize_first():
    with pytest.raises(ValueError, match="Normalize"):
        tools.matrix_for({"data_mode": "st-cells", "layers": ["X"]}, takes_log=False)


def test_imaging_hides_the_counts_only_fields():
    from plexora.plugins.scimap.server import modes

    pca = next(t for c in tools.describe() for t in c["tools"] if t["id"] == "pca")
    imaging = [f["name"] for f in modes._for_mode(pca, None)["fields"]]
    counts = [f["name"] for f in modes._for_mode(pca, "st-cells")["fields"]]
    assert "variable" not in imaging and "scale" in imaging
    assert "variable" in counts and "scale" not in counts


def test_a_new_check_quality_step_flags_edge_cells():
    assert notebooks._new_cell("quality")["params"]["edge"] is True
    assert notebooks._new_cell("quality", {"edge": False})["params"]["edge"] is False
    assert "edge" not in notebooks._new_cell("cluster")["params"]


# -- facets and data settings ------------------------------------------------------------


def test_a_coordinate_change_marks_only_the_spatial_steps_and_reverting_clears_it():
    work = _work(x_column="X_centroid", y_column="Y_centroid", coordinates="px")
    doc = _doc()
    before = facets.current(doc, work)
    spatial = {"id": "q", "tool": "quality", "run": {"status": "done",
                                                    "facets": facets.for_run(doc, work, "quality")}}
    other = {"id": "k", "tool": "cluster", "run": {"status": "done",
                                                  "facets": facets.for_run(doc, work, "cluster")}}
    old = {"id": "o", "tool": "distance", "run": {"status": "done"}}  # before facets
    moved = {**work, "x_column": "reg_x_px", "y_column": "reg_y_px"}
    after = facets.current(doc, moved)
    assert facets.changed(spatial, after) == "coords"
    assert facets.changed(other, after) is None
    assert facets.changed(old, after) is None
    assert facets.changed(spatial, before) is None
    doc["cells"] = [spatial, other, old]
    assert facets.affected(doc, before, after) == [{"id": "q", "tool": "quality", "facet": "coords"}]
    assert facets.stale_of("coords")["kind"] == "data"


def test_coordinate_pairs_find_the_registered_pixel_columns():
    numbers = ["X_centroid", "Y_centroid", "reg_cycif_centroid_x_whole_px", "reg_cycif_centroid_y_whole_px",
               "x_centroid_px", "y_centroid_px", "area_px"]
    work = {"x_column": "X_centroid", "y_column": "Y_centroid",
            "columns": [{"name": n, "kind": "number"} for n in numbers]}
    pairs = settings.coordinate_pairs(work)
    assert pairs[0] == {"x_column": "X_centroid", "y_column": "Y_centroid", "unit": None, "current": True}
    found = {(p["x_column"], p["y_column"]): p["unit"] for p in pairs}
    assert found[("reg_cycif_centroid_x_whole_px", "reg_cycif_centroid_y_whole_px")] == "px"
    assert found[("x_centroid_px", "y_centroid_px")] == "px"
    assert ("area_px", "area_px") not in found


def test_settings_refuse_what_the_data_cannot_hold():
    work = {**_work(), "columns": [{"name": "a", "kind": "number"}, {"name": "b", "kind": "number"},
                                   {"name": "t", "kind": "category"}]}
    doc = _doc()
    with pytest.raises(RunError, match="no number column"):
        settings._apply(doc, work, {"coords": {"x_column": "t", "y_column": "b"}})
    with pytest.raises(RunError, match="two different"):
        settings._apply(doc, work, {"coords": {"x_column": "a", "y_column": "a"}})
    with pytest.raises(RunError, match="not an image value"):
        settings._apply(doc, work, {"images": {"primary": {PROJECT: "nope"}}})
    settings._apply(doc, work, {"coords": {"x_column": "a", "y_column": "b", "unit": "px"},
                                "images": {"primary": {PROJECT: VALUE}}})
    assert doc["working"]["x_column"] == "a" and doc["image_links"]["primary"] == {PROJECT: VALUE}


# -- Prepare's checks ------------------------------------------------------------------------


def test_checks_block_only_the_tools_that_need_the_missing_thing():
    from plexora.plugins.scimap.server import validate

    work = _work(("s1", "s2"), columns=[{"name": "X_centroid", "kind": "number"},
                                        {"name": "Y_centroid", "kind": "number"}],
                 x_column="X_centroid", y_column="Y_centroid", markers=["CD3"])
    found = validate.report(_doc(), work)
    assert [i["id"] for i in found["issues"] if i["level"] == "error"] == [f"images.unresolved.{PROJECT}"]
    assert found["tools"] == {"regions": {"blocked": True, "issues": [f"images.unresolved.{PROJECT}"]}}
    assert validate.blocked(_doc(), work, "regions").startswith("Which image")
    assert validate.blocked(_doc(), work, "cluster") == ""
    with pytest.raises(RunError) as caught:
        validate.check_run(_doc(), work, "regions")
    assert caught.value.code == "validation_blocked"


def test_the_crc_case_is_a_note_not_an_error():
    from plexora.plugins.scimap.server import validate

    work = _work(columns=[{"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}],
                 x_column="X_centroid", y_column="Y_centroid", markers=["CD3"])
    found = validate.report(_doc(), work)
    assert [(i["level"], i["id"]) for i in found["issues"]] == [("info", f"images.assumed.{VALUE}")]
    moved = {**work, "x_column": "nope"}
    assert validate.blocked(_doc(), moved, "distance") == "No columns hold the cell positions"


def test_deep_checks_report_sentinels_and_shapes():
    from plexora.plugins.scimap.server import validate

    work = _work(markers=["CD3", "CD8"])
    doc = _doc()
    doc["working"]["checks"] = {"n_obs": 10, "n_vars": 2, "ids": {"duplicates": 3},
                                "matrices": {"X": {"negative": 5586, "sentinel": {"value": -1, "entries": 5586,
                                                                                  "cells": 147}}},
                                "on_image": {VALUE: 0.12}}
    found = validate.report(doc, work)
    ids = {i["id"]: i["level"] for i in found["issues"]}
    assert ids["matrix.sentinel.X"] == "warning" and "matrix.negative.X" not in ids
    assert ids["ids.duplicates"] == "warning" and ids[f"coords.off_image.{VALUE}"] == "warning"
    assert found["outdated"] is False
    assert validate.report(doc, {**work, "n_cells": 11})["outdated"] is True


# -- progress -------------------------------------------------------------------------------------


def test_progress_reports_counts_and_an_eta_only_once_steady():
    from plexora.plugins.scimap.server import runner

    job = runner.Job("run", lambda j: None, label="x")
    job.started_at, job.stage = 100.0, "Running"
    tasks = lambda c: [{"key": "tl.cluster", "step": {"index": 2, "total": 3}},  # noqa: E731
                       {"stage": "Reading sample 3 of 8", "count": c, "total": 1000, "unit": "cells"}]
    first = runner.progress_of(job, tasks(10), now=101.0)
    assert first["fraction"] == 0.01 and first["eta_seconds"] is None and first["step"]["index"] == 2
    assert first["stage"] == "Reading sample 3 of 8" and first["unit"] == "cells"
    shown = None
    for i, c in enumerate(range(100, 600, 100)):
        shown = runner.progress_of(job, tasks(c), now=102.0 + i)
    assert shown["stable"] and shown["eta_seconds"] == 5  # 10% a second, half done
    slower = runner.progress_of(job, tasks(510), now=107.0)
    assert slower["eta_seconds"] is None or slower["eta_seconds"] <= 5  # never grows
    plain = runner.progress_of(runner.Job("run", lambda j: None), [], now=1.0)
    assert plain["fraction"] is None and plain["eta_seconds"] is None


# -- flag and leave out -------------------------------------------------------------------------


def test_measured_cells_become_the_data_new_steps_start_on_and_expression_waits_for_it():
    from plexora.plugins.scimap.server import validate

    doc = _doc()
    doc["working"].update(left_out={"cells": 147, "column": "prepare_check", "policy": "leave_out"})
    notebooks._register_valid(doc, {"id": validate.VALID_ID, "name": validate.VALID_NAME, "kind": "subset",
                                    "path": "/tmp/m.h5ad", "source": "main", "where": {"prepare_check": ["keep"]}})
    assert doc["data_current"] == validate.VALID_ID
    main = _work(markers=["CD3"])
    clean = {**main, "data_id": validate.VALID_ID}
    assert "Measured cells" in validate.blocked(doc, main, "cluster")
    assert validate.blocked(doc, main, "distance") == ""  # spatial-only: not blocked
    assert validate.blocked(doc, clean, "cluster") == ""
    # A subset made from Measured cells is clean too; one made from all cells is not.
    doc["data"] += [{"id": "d_a", "name": "Tumor", "kind": "subset", "source": validate.VALID_ID, "where": {}},
                    {"id": "d_b", "name": "Other", "kind": "subset", "source": "main", "where": {}}]
    assert validate.is_clean(doc, "d_a") and not validate.is_clean(doc, "d_b")
    assert validate.left_out_for(doc, "d_a") == [doc["working"]["left_out"]]
    assert validate.left_out_for(doc, "main") == []
    with pytest.raises(RunError) as caught:
        validate.check_run(doc, main, "umap")
    assert caught.value.action == {"label": "Use Measured cells", "kind": "data", "target": validate.VALID_ID}
    # Keeping them instead: nothing is blocked, nothing deleted.
    doc["working"]["invalid_policy"] = "keep"
    assert validate.blocked(doc, main, "cluster") == ""
    notebooks._register_valid(doc, None)
    assert doc["data_current"] == "main"
