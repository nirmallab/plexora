"""Segment & Quantify's routes, against a stand-in worker.

The real worker needs SCIMAP Pro's sm.im and torch in another Python; these
tests swap in `fake_worker.py`, which speaks the same protocol, so what is
tested is Plexora's half: reading the project, naming and placing outputs,
the pixel fallback, previews, runs, cancel, and attaching the result.
"""

import json
import os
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


# -- SCIMAP Pro's licence (owner, 2026-12-13) -----------------------------------


@pytest.fixture
def unlicensed(monkeypatch):
    """SCIMAP Pro installed here and readable, but not licensed."""
    from plexora.plugins.scimap.server import licence

    monkeypatch.setattr(licence, "gate_open", lambda: False)
    monkeypatch.setattr(licence, "_licensing", lambda: object())
    monkeypatch.setattr(licence, "state", lambda: {
        "tier": "starter", "licensed": False, "limits": {}, "features": [],
        "purchase_url": "https://example.test/buy", "trial_url": "https://example.test/trial"})


@pytest.mark.scimappro_gate
@pytest.mark.parametrize("path", ["preview", "run", "recommend", "models/install"])
def test_without_a_scimappro_licence_nothing_runs(client, unlicensed, path):
    c, _ = client
    reply = post(c, path, region=[0, 0, 64, 64], model="instanseg-fluorescence")
    assert reply.status_code == 402
    body = reply.get_json()
    assert body["kind"] == "licence"
    assert "Segment & Quantify runs SCIMAP Pro" in body["error"]
    assert body["licence"]["licensed"] is False


@pytest.mark.scimappro_gate
def test_the_status_carries_the_licence(client, unlicensed):
    c, _ = client
    lic = c.get("/plugins/segquant/api/status").get_json()["licence"]
    assert lic["licensed"] is False and lic["known"] is True


@pytest.mark.scimappro_gate
def test_setup_asks_for_the_licence_before_downloading(client, unlicensed, monkeypatch):
    c, _ = client
    monkeypatch.delenv("PLEXORA_SEGMENT_PYTHON")
    reply = c.post("/plugins/segquant/api/setup", json={})
    assert reply.status_code == 402 and reply.get_json()["kind"] == "licence"


@pytest.mark.scimappro_gate
def test_with_no_scimappro_here_the_segmenting_one_says_whether_it_is_licensed(client, monkeypatch):
    """A pip-installed Plexora cannot read SCIMAP Pro's licence; the SCIMAP Pro
    in the segmentation Python can."""
    from plexora.plugins.scimap.server import licence

    c, _ = client
    monkeypatch.setattr(licence, "gate_open", lambda: False)
    monkeypatch.setattr(licence, "_licensing", lambda: None)
    monkeypatch.setenv("FAKE_LICENSED", "0")
    runtime.worker().stop()
    assert post(c, "recommend", model="instanseg-fluorescence").status_code == 402
    monkeypatch.setenv("FAKE_LICENSED", "1")
    runtime.worker().stop()
    assert post(c, "recommend", model="instanseg-fluorescence").status_code != 402


# -- Set up segmentation ----------------------------------------------------------

FAKE_PIP = '''
import sys, time, os
from pathlib import Path
target, specs = Path(sys.argv[1]), sys.argv[2:]
print("Collecting " + specs[0], flush=True)
if os.environ.get("FAKE_PIP") == "fail":
    print("ERROR: No matching distribution found for " + specs[0], flush=True)
    sys.exit(1)
if os.environ.get("FAKE_PIP") == "slow":
    time.sleep(30)
target.mkdir(parents=True, exist_ok=True)
(target / "fakepkg").mkdir()
(target / "fakepkg" / "__init__.py").write_text("")
print("Downloading torch-2.10.0-cp313-none-macosx_11_0_arm64.whl (75.2 MB)", flush=True)
print("Successfully installed torch-2.10.0", flush=True)
'''


@pytest.fixture
def setting_up(client, monkeypatch, tmp_path):
    from plexora.plugins.segquant.server import setup

    script = tmp_path / "fake_pip.py"
    script.write_text(FAKE_PIP)
    monkeypatch.delenv("PLEXORA_SEGMENT_PYTHON")
    monkeypatch.setattr(runtime, "_imports_here", lambda: False)
    monkeypatch.setattr(setup, "pip_command", lambda target, specs: [sys.executable, str(script), str(target), *specs])
    log = tmp_path / "installs.txt"
    monkeypatch.setenv("FAKE_INSTALL_LOG", str(log))
    runtime.worker().stop()
    setup.reset_for_tests()
    yield client[0], setup, log
    setup.reset_for_tests()


def wait_setup(c, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        job = c.get("/plugins/segquant/api/setup").get_json()["setup"]
        if job and job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("setup still running")


def test_set_up_installs_checks_and_downloads_instanseg(setting_up):
    c, setup, log = setting_up
    before = c.get("/plugins/segquant/api/status").get_json()
    assert before["ready"] is False and before["canSetUp"] is True
    started = c.post("/plugins/segquant/api/setup", json={}).get_json()["setup"]
    assert [s["key"] for s in started["stages"]] == ["install", "check", "model"]
    job = wait_setup(c)
    assert job["state"] == "done", job
    assert [s["state"] for s in job["stages"]] == ["done", "done", "done"]
    assert job["line"].startswith("Successfully installed")
    assert (setup.site_dir() / "fakepkg" / "__init__.py").is_file()
    assert log.read_text().split() == ["instanseg-fluorescence"]
    after = c.get("/plugins/segquant/api/status").get_json()
    assert after["ready"] is True and after["origin"] == "setup"
    assert str(setup.site_dir()) in runtime.child_env()["PYTHONPATH"].split(os.pathsep)
    assert not [p for p in setup.runtime_dir().iterdir() if p.name != "site"]


def test_a_failed_install_keeps_the_last_good_one(setting_up, monkeypatch):
    c, setup, _ = setting_up
    c.post("/plugins/segquant/api/setup", json={})
    assert wait_setup(c)["state"] == "done"
    monkeypatch.setenv("FAKE_PIP", "fail")
    c.post("/plugins/segquant/api/setup", json={})
    job = wait_setup(c)
    assert job["state"] == "failed"
    assert job["error"].startswith("ERROR: No matching distribution")
    assert [s["state"] for s in job["stages"]] == ["failed", "waiting", "waiting"]
    assert setup.installed() and (setup.site_dir() / "fakepkg").is_dir()
    assert not [p for p in setup.runtime_dir().iterdir() if p.name != "site"]


def test_a_cancelled_install_changes_nothing(setting_up, monkeypatch):
    c, setup, _ = setting_up
    monkeypatch.setenv("FAKE_PIP", "slow")
    c.post("/plugins/segquant/api/setup", json={})
    time.sleep(0.5)
    c.post("/plugins/segquant/api/setup/cancel", json={})
    job = wait_setup(c, seconds=15)
    assert job["state"] == "cancelled"
    assert not setup.installed()
    assert not list(setup.runtime_dir().iterdir())


def test_setup_is_refused_from_another_computer(setting_up):
    c, _, _ = setting_up
    reply = c.post("/plugins/segquant/api/setup", json={}, environ_base={"REMOTE_ADDR": "10.0.0.7"})
    assert reply.status_code == 403


def test_what_pip_is_asked_for(monkeypatch):
    from plexora.plugins.segquant.server import setup

    monkeypatch.setattr(setup, "_has_im_here", lambda: False)
    assert setup.requirements() == [f"scimappro[segment]>={setup.MIN_SCIMAPPRO}"]
    monkeypatch.setattr(setup, "_has_im_here", lambda: True)
    monkeypatch.setattr(setup, "_segment_extra", lambda: ["torch>=2.10"])
    assert setup.requirements() == ["torch>=2.10"]
    argv = setup.pip_command(Path("/x/site.partial"), ["torch>=2.10"])
    assert "--target" in argv and argv[-1] == "torch>=2.10"
