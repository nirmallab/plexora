"""Segment & Quantify's routes, against a stand-in worker.

The real worker needs SCIMAP Pro's sm.im and torch in another Python; these
tests swap in `fake_worker.py`, which speaks the same protocol, so what is
tested is Plexora's half: reading the project, naming and placing outputs,
the pixel fallback, previews, runs, cancel, and attaching the result.
"""

import json
import sys
import time
from pathlib import Path

import pytest

import plexora
from plexora import paths
from plexora.server import plugins as plugin_registry
from plexora.plugins.segquant.server import jobs, project, runtime
from plexora.plugins.roi.tests.test_roi_routes import isolate_data_model
from tests.agent_fixtures import make_synthetic_project

FAKE = Path(__file__).resolve().parent / "fake_worker.py"


@pytest.fixture
def client(monkeypatch):
    if plugin_registry.find(plexora.app, "segquant") is None:  # pragma: no cover
        pytest.skip("segquant is not installed")
    isolate_data_model(monkeypatch)
    monkeypatch.setenv("PLEXORA_SEGMENT_PYTHON", sys.executable)
    monkeypatch.setattr(runtime, "WORKER", FAKE)
    runtime.worker().stop()
    runtime.forget_models()
    root = paths.data_root()
    made = make_synthetic_project(root, "synth", mask=False, table=False, size=256)
    yield plexora.app.test_client(), made
    runtime.worker().stop()
    runtime.forget_models()


def post(client, path, **body):
    return client.post(f"/plugins/segquant/api/{path}", json={"datasource": "synth", **body})


def wait(client, job_id, until=("done", "failed", "cancelled", "interrupted"), seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        state = client.get(f"/plugins/segquant/api/jobs/{job_id}").get_json()
        if state["state"] in until:
            return state
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} still {state['state']}")


def test_status_reports_the_worker(client):
    c, _ = client
    body = c.get("/plugins/segquant/api/status").get_json()
    assert body["ready"] is True
    assert body["origin"] == "PLEXORA_SEGMENT_PYTHON"
    assert body["settings"] == {"maskFormat": "ome-tiff", "tableFormat": "h5ad"}


def test_not_set_up_names_the_install_line(client, monkeypatch):
    c, _ = client
    monkeypatch.delenv("PLEXORA_SEGMENT_PYTHON")
    monkeypatch.setattr(runtime, "_imports_here", lambda: False)
    body = c.get("/plugins/segquant/api/status").get_json()
    assert body["ready"] is False and body["origin"] == "none"
    assert "scimappro[segment]" in body["install"]
    reply = post(c, "run")
    assert reply.status_code == 409 and reply.get_json()["kind"] == "NotSetUp"


def test_project_outputs_sit_beside_the_image_named_after_it(client):
    c, made = client
    body = c.get("/plugins/segquant/api/project?datasource=synth").get_json()
    folder = Path(made["image_path"]).parent
    assert body["image"] == made["image_path"]
    assert body["pixelSize"] == pytest.approx(0.5)
    files = body["outputs"]["files"]
    assert files == {"cells": str(folder / "image_cells.ome.tif"),
                     "nuclei": str(folder / "image_nuclei.ome.tif"),
                     "table": str(folder / "image.h5ad")}


def test_settings_choose_zarr_and_csv(client):
    c, made = client
    assert c.post("/settings/segquant", json={"maskFormat": "zarr", "tableFormat": "csv"}).status_code == 200
    assert c.post("/settings/segquant", json={"maskFormat": "png"}).status_code == 400
    files = post(c, "outputs").get_json()["files"]
    folder = Path(made["image_path"]).parent
    assert files == {"masks": str(folder / "image.masks.zarr"), "table": str(folder / "image.csv")}
    assert c.get("/settings/segquant").get_json()["tableFormat"] == "csv"


def test_both_keeps_the_tiffs_and_the_zarr(client):
    c, made = client
    assert c.post("/settings/segquant", json={"maskFormat": "both"}).status_code == 200
    files = post(c, "outputs").get_json()["files"]
    folder = Path(made["image_path"]).parent
    assert files == {"cells": str(folder / "image_cells.ome.tif"),
                     "nuclei": str(folder / "image_nuclei.ome.tif"),
                     "masks": str(folder / "image.masks.zarr"),
                     "table": str(folder / "image.h5ad")}


def test_a_read_only_folder_falls_back_to_plexoras(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(project, "writable", lambda folder: False)
    body = post(c, "outputs").get_json()
    assert body["readOnly"]
    assert body["folder"] == str(paths.data_root() / "segquant" / "synth")


def test_unnamed_channels_are_channel_n():
    assert project.channel_names(["DNA", "", None, "CD8"]) == ["DNA", "channel_2", "channel_3", "CD8"]


def test_image_stem_drops_compound_suffixes():
    assert project.image_stem("/x/C04.ome.tif") == "C04"
    assert project.image_stem("/x/orion-crc_C04.ome.tiff") == "orion-crc_C04"
    assert project.image_stem("/x/slide.svs") == "slide"


def test_models_and_recommendation(client):
    c, _ = client
    models = c.get("/plugins/segquant/api/models").get_json()["models"]
    assert [m["id"] for m in models] == ["instanseg-fluorescence", "mesmer"]
    rec = post(c, "recommend", model="instanseg-fluorescence").get_json()
    assert rec["channels"] == ["DNA", "CD8"]


def test_acknowledging_needs_the_terms_id(client):
    c, _ = client
    assert post(c, "models/acknowledge", model="mesmer").status_code == 400
    assert post(c, "models/acknowledge", model="mesmer", termsId="wrong").status_code == 403
    assert post(c, "models/acknowledge", model="mesmer", termsId="t-1").status_code == 200


def test_preview_draws_outlines_and_is_cached(client):
    c, _ = client
    body = post(c, "preview", region=[10, 10, 140, 120], target="both").get_json()
    assert body["region"] == [10, 10, 140, 120]
    assert body["stats"]["cells"]["count"] > 10
    assert body["pixelUnits"] is False
    png = c.get(f"/plugins/segquant/api/preview/{body['key']}/outlines.png?datasource=synth")
    assert png.status_code == 200 and png.data[:4] == b"\x89PNG"
    again = post(c, "preview", region=[10, 10, 140, 120], target="both").get_json()
    assert again["cached"] is True and again["key"] == body["key"]
    changed = post(c, "preview", region=[10, 10, 140, 120], target="both",
                   modelParams={"seedThreshold": 0.5}).get_json()
    assert changed["key"] != body["key"]


def test_preview_is_clipped_to_the_image_and_its_cap(client):
    c, _ = client
    body = post(c, "preview", region=[-50, -50, 10_000, 10_000]).get_json()
    assert body["region"] == [0, 0, 256, 256]
    assert post(c, "preview", region=[0, 0, 10, 10]).status_code == 400


def test_no_pixel_size_is_left_to_scimappro(client, monkeypatch):
    """Owner, 2026-12-12: never blocks. SCIMAP Pro estimates the size from the
    nuclei, or works in pixels; Plexora passes none and reports which."""
    c, _ = client
    monkeypatch.setattr("plexora.server.utils.pixel_scale.pixel_size", lambda project: None)
    body = post(c, "preview", region=[0, 0, 128, 128], target="nuclei", cellExpansion=6).get_json()
    assert body["pixelUnits"] is True and body["pixel"]["source"] == "none"
    assert body["stats"]["cells"].get("medianAreaUm2") is None
    sent = json.loads((Path(paths.data_root()) / ".cache" / "segquant" / "previews" / "synth"
                       / body["key"] / "args.json").read_text())
    assert "pixelSize" not in sent
    assert sent["cellExpansion"] == "6px"


def test_an_estimated_pixel_size_gives_micrometres(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr("plexora.server.utils.pixel_scale.pixel_size", lambda project: None)
    monkeypatch.setenv("FAKE_ESTIMATE", "0.4")
    runtime.worker().stop()   # the next call starts one that sees FAKE_ESTIMATE
    body = post(c, "preview", region=[0, 0, 128, 128], target="both").get_json()
    assert body["pixelUnits"] is False
    assert body["pixel"] == {"value": 0.4, "source": "estimated", "units": "um"}
    assert body["stats"]["cells"]["medianAreaUm2"] == pytest.approx(body["stats"]["cells"]["medianAreaPx"] * 0.16, abs=0.5)


def test_a_failed_preview_says_why(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("FAKE_PREVIEW_FAIL", "1")
    runtime.worker().stop()
    reply = post(c, "preview", region=[0, 0, 128, 128])
    assert reply.status_code == 422 and "planned failure" in reply.get_json()["error"]


def wait_attached(client, job_id, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        state = client.get(f"/plugins/segquant/api/jobs/{job_id}").get_json()
        if state.get("attached"):
            return state
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} was never attached: {state}")


def test_a_finished_run_joins_its_project_by_itself(client):
    """Owner, 2026-12-12: segmented and quantified images go into a project
    without anyone pressing a button."""
    c, made = client
    c.post("/settings/segquant", json={"tableFormat": "csv"})
    job = post(c, "run", target="both", channels=["DNA"]).get_json()
    done = wait_attached(c, job["id"])
    assert done["state"] == "done", done
    assert done["attached"]["state"] == "attached", done["attached"]
    folder = Path(made["image_path"]).parent
    assert done["files"]["cells"] == str(folder / "image_cells.ome.tif")
    assert done["files"]["table"] == str(folder / "image.csv")
    seen = json.loads((jobs.root() / job["id"] / "job.seen.json").read_text())
    assert seen["quantPixelSize"] == pytest.approx(0.5) and seen["pixelSize"] == pytest.approx(0.5)
    assert done["files"]["pixel"]["source"] == "given"
    assert seen["storeDir"].startswith(str(paths.data_root()))
    info = c.get("/plugins/segquant/api/project?datasource=synth").get_json()
    assert info["hasMask"] and info["hasTable"]


def test_a_new_run_replaces_the_projects_mask_and_table(client):
    """Owner, 2026-12-12: a project that already has a mask or a table gets
    the new run's pair automatically; the old files stay on disk."""
    c, made = client
    c.post("/settings/segquant", json={"tableFormat": "csv"})
    first = wait_attached(c, post(c, "run").get_json()["id"])
    assert first["attached"]["state"] == "attached" and not first["attached"]["replaced"]
    second = wait_attached(c, post(c, "run").get_json()["id"])
    assert second["attached"]["state"] == "attached" and second["attached"]["replaced"]
    folder = Path(made["image_path"]).parent
    assert second["files"]["cells"] == str(folder / "image_cells_2.ome.tif")
    assert second["attached"]["mask"] == second["files"]["cells"]
    assert Path(first["files"]["cells"]).exists() and Path(first["files"]["table"]).exists()
    # The manual route still works (the Review page's "Try again").
    used = post(c, f"jobs/{first['id']}/use")
    assert used.status_code == 200, used.get_json()


def test_a_run_in_pixels_measures_in_pixels(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr("plexora.server.utils.pixel_scale.pixel_size", lambda project: None)
    job = post(c, "run", target="nuclei", cellExpansion=8).get_json()
    done = wait(c, job["id"])
    seen = json.loads((jobs.root() / job["id"] / "job.seen.json").read_text())
    assert seen["quantPixelSize"] is None and "pixelSize" not in seen
    assert done["files"]["pixel"]["units"] == "px"
    assert seen["cellExpansion"] == "8px"


def test_cancel_stops_a_run(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("FAKE_RUN_SECONDS", "20")
    job = post(c, "run").get_json()
    time.sleep(0.5)
    c.post(f"/plugins/segquant/api/jobs/{job['id']}/cancel", json={})
    assert wait(c, job["id"], seconds=10)["state"] == "cancelled"


def test_an_unknown_job_is_404(client):
    c, _ = client
    assert c.get("/plugins/segquant/api/jobs/nope").status_code == 404
    assert c.get("/plugins/segquant/api/jobs/..%2Fx").status_code == 404
