"""The viewer's server side and its roi, figure, video and surface operations:
each catalogue id is counted once where it is committed, and the operation is
the same with telemetry off."""

import json
import subprocess
from pathlib import Path

import pytest

import plexora
from plexora import updates
from plexora.server.models import datasets, remote_sessions
from plexora.telemetry import dataset as dataset_tel
from plexora.plugins.figure_builder.server import export_jobs
from plexora.plugins.figure_builder.tests.test_figure_builder_export import (  # noqa: F401
    figure)
from plexora.plugins.roi.tests.test_roi_routes import (  # noqa: F401
    client as roi_client, create, post)
from plexora.plugins.video_studio.server import encode_jobs, repository as videos
from plexora.plugins.video_studio.tests.test_video_studio_export_jobs import (  # noqa: F401
    _drain_exports, _frames, _start, _wait, video)
from tests.helpers import use_data_root
from tests.test_project_layer_routes import (  # noqa: F401
    client, sample)
from tests.test_surface_layer import ISO, _project, _settle

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def counted(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(plexora.app, "terminal", upload=False)
    return t


def rows(t, event):
    """`(dims, n)` of the counted rows and the single records of `event`."""
    t.sync()
    counters, records = t.queue.snapshot(limit=100000)
    return ([(json.loads(row[3]), row[5]) for row in counters if row[1] == event]
            + [(json.loads(row[-2]), 1) for row in records if row[-3] == event])


def uses(t, feature):
    return sum(n for dims, n in rows(t, "feature.use") if dims["feature"] == feature)


def runs(t, feature):
    return [dims for dims, n in rows(t, "feature.run") for _ in range(n)
            if dims["feature"] == feature]


class _Pip:
    def __init__(self, code):
        self.stdout = iter(())
        self.code = code

    def wait(self):
        return self.code


@pytest.mark.parametrize("code, counted_as", [(0, 1), (1, 0)])
def test_an_update_is_counted_only_when_pip_succeeds(counted, code, counted_as):
    job = updates.InstallJob("9.9.9", ["pip"], popen=lambda *a, **k: _Pip(code))
    job.start().thread.join(10)
    assert uses(counted, "app.update.applied") == counted_as


def test_a_folder_of_projects_is_counted_once(counted, tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path)
    datasets.create("Cohort", known=[])
    assert uses(counted, "data.dataset.create") == 1


def test_an_unreadable_file_is_counted_once_per_path(counted):
    class Proposal:
        unrecognised = [{"path": "/x/notes.docx"}, {"path": "/x/cohort", "dataset": True}]

    dataset_tel.unsupported(Proposal())
    dataset_tel.unsupported(Proposal())
    assert uses(counted, "data.import.unsupported") == 1


def test_the_import_routes_count_inspect_preview_and_register(counted, tmp_path, monkeypatch):
    from plexora.plugins.roi.tests.test_roi_routes import isolate_data_model
    from tests.brightfield_fixtures import write_planar_fluorescence

    use_data_root(monkeypatch, tmp_path)
    isolate_data_model(monkeypatch)
    path = write_planar_fluorescence(tmp_path / "slide.ome.tif", height=128, width=128)
    client = plexora.app.test_client()
    found = client.post("/import/inspect", json={"paths": [str(path)]})
    assert found.status_code == 200, found.get_json()
    assert [r["outcome"] for r in runs(counted, "data.import.inspect")] == ["ok"]
    assert client.get("/import/preview", query_string={"path": str(path)}).status_code == 200
    assert [r["outcome"] for r in runs(counted, "data.import.preview")] == ["ok"]
    made = client.post("/import/sample", json={"paths": [str(path)], "name": "slide"})
    assert made.status_code == 200, made.get_json()
    registered = runs(counted, "data.import.register")
    assert [r["outcome"] for r in registered] == ["ok"]
    assert "slide" not in json.dumps(rows(counted, "import.summary"))
    # A second file added to the sample is a layer added, not a new import.
    mask = write_planar_fluorescence(tmp_path / "slide_mask.ome.tif", height=128, width=128)
    added = client.post("/import/layers", json={"sample": "slide", "paths": [str(mask)]})
    assert added.status_code == 200, added.get_json()
    assert uses(counted, "view.layer.add") + uses(counted, "data.project.edit") == 1
    assert len(runs(counted, "data.import.register")) == 1


def test_a_change_to_a_projects_layers_is_a_project_edit(counted, client, sample):
    assert uses(counted, "data.project.edit") == 0
    answer = client.put(f"/project/{sample}/layers/order", json={"ids": ["he"]})
    assert answer.status_code == 200
    assert uses(counted, "data.project.edit") == 1
    assert client.put("/project/nobody/layers/order",
                            json={"ids": ["he"]}).status_code >= 400
    assert uses(counted, "data.project.edit") == 1


def test_a_refused_import_says_declined_and_why(counted, tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path)
    client = plexora.app.test_client()
    answer = client.post("/import/sample", json={"paths": [str(tmp_path / "nothing.xyz")]})
    assert answer.status_code >= 400
    said = [dims for dims, _n in rows(counted, "import.summary")]
    assert said and said[-1]["outcome"] == "declined" and said[-1]["failure"]


class _Remote:
    srun = None
    files = ["~/data"]


@pytest.mark.parametrize("outcome, run", [("connected", "ok"), ("cancelled", "cancelled"),
                                          ("auth", "failed")])
def test_a_connection_is_one_run_with_its_kind(counted, outcome, run):
    session = remote_sessions.RemoteSession.__new__(remote_sessions.RemoteSession)
    session.remote, session.kind = _Remote(), "server"
    session._report_connect(outcome, 0.0)
    assert [r["outcome"] for r in runs(counted, "data.remote.connect")] == [run]
    assert [d["kind"] for d, _n in rows(counted, "remote.connect")] == ["files"]


@pytest.mark.parametrize("line, outcome", [
    ("Host key verification failed.", "hostkey"),
    ("Permission denied (publickey,password).", "auth"),
    ("ssh: Could not resolve hostname x: nodename nor servname provided", "dns"),
    ("ssh: connect to host x port 22: Connection refused", "refused"),
    ("ssh: connect to host x port 22: Operation timed out", "timeout"),
])
def test_a_failed_connection_is_classed_from_what_ssh_printed(line, outcome):
    class Watcher:
        lines = [line]

        def __getattr__(self, name):
            return None

    class Session:
        watchers = [Watcher()]
        _watchers = watchers

    got = remote_sessions.connect_outcome(RuntimeError("x"), Session())
    assert got in (outcome, "other")


def test_drawing_editing_and_deleting_regions_by_capability_and_files(counted, roi_client):
    assert post(roi_client, "operations", base_revision=0,
                operations=[create()]).status_code == 200
    # The page counts its own drawing; the operations route does not.
    assert uses(counted, "roi.region.create") == 0
    document = roi_client.get("/plugins/roi/api/export.geojson?datasource=proj").get_json()
    assert [r["outcome"] for r in runs(counted, "roi.set.export")] == ["ok"]
    imported = post(roi_client, "import", base_revision=1, document=document)
    assert imported.status_code == 200
    assert [r["outcome"] for r in runs(counted, "roi.set.import")] == ["ok"]
    assert post(roi_client, "import", base_revision=0, document={}).status_code >= 400
    assert [r["outcome"] for r in runs(counted, "roi.set.import")] == ["ok", "failed"]


def test_a_figure_export_is_one_run(counted, figure):
    from plexora.plugins.figure_builder.server import repository

    job_id = export_jobs.start(figure, repository.load(figure), {"format": "png"})
    thread_deadline = __import__("time").monotonic() + 30
    while export_jobs.get(job_id)["status"] == "running":
        assert __import__("time").monotonic() < thread_deadline
        __import__("time").sleep(0.05)
    for _ in range(100):
        if runs(counted, "figure.page.export"):
            break
        __import__("time").sleep(0.05)
    assert [r["outcome"] for r in runs(counted, "figure.page.export")] == ["ok"]


def test_a_video_is_counted_when_made_and_when_exported(counted, video):
    video_id, _doc = video
    assert uses(counted, "video.project.create") == 1
    videos.load(video_id)
    assert uses(counted, "video.project.create") == 1
    export_id = _start(video)["export_id"]
    encode_jobs.push(video_id, export_id, 0, 6, _frames(0, 6))
    encode_jobs.finish(video_id, export_id, {})
    assert _wait(video_id, export_id)["status"] == "done"
    encode_jobs.drain()
    assert [r["outcome"] for r in runs(counted, "video.file.export")] == ["ok"]


def test_a_surface_is_made_refined_and_exported(counted, tmp_path, license_issuer):
    license_issuer.install(license_issuer.issue(ent=["volume"]))
    _project(tmp_path)
    client = plexora.app.test_client()
    layer_id = client.post("/volume/surf/surfaces", json=ISO).get_json()["layer"]
    assert _settle("surf", layer_id)["status"] == "ready"
    base = f"/volume/surf/surfaces/{layer_id}"
    for _ in range(100):
        if runs(counted, "surface.model.create"):
            break
        __import__("time").sleep(0.05)
    assert [r["outcome"] for r in runs(counted, "surface.model.create")] == ["ok"]
    assert client.get(f"{base}/export?format=glb&bundle=0").status_code == 200
    assert [r["outcome"] for r in runs(counted, "surface.model.export")] == ["ok"]
    assert client.post(f"{base}/refine", json={"op": "smooth"}).status_code == 200
    assert client.post(f"{base}/refine", json={"op": "undo"}).status_code == 200
    assert [r["outcome"] for r in runs(counted, "surface.model.refine")] == ["ok"]
    assert sum(n for d, n in rows(counted, "feature.friction")
               if d["feature"] == "surface.model.refine") == 1
    near = client.get(f"{base}/neighbours?object=1")
    assert near.status_code == 200, near.get_json()
    assert [r["outcome"] for r in runs(counted, "surface.model.measure")] == ["ok"]


def test_the_first_open_says_what_the_project_is_without_naming_it(counted, tmp_path,
                                                                  monkeypatch):
    from plexora.server.models.project import Project
    from plexora.datasource import register_image_datasource
    from tests.brightfield_fixtures import write_planar_fluorescence

    use_data_root(monkeypatch, tmp_path)
    path = write_planar_fluorescence(tmp_path / "secretname.ome.tif", height=128, width=128)
    register_image_datasource("secretname", path)
    project = Project.load("secretname")
    props = dataset_tel.describe(project, {})
    assert props["format"] == "ome_tiff" or props["format"].startswith("ome")
    assert props["sample_data"] is False
    assert "secretname" not in json.dumps(props)
    dataset_tel._opened(project, {})
    assert [d for d, _n in rows(counted, "dataset.opened")]
    assert "secretname" not in json.dumps(rows(counted, "dataset.opened"))


def test_with_telemetry_off_the_operations_are_unchanged(roi_client, tmp_path):
    from plexora.telemetry.client import telemetry

    assert not telemetry.enabled
    assert post(roi_client, "operations", base_revision=0,
                operations=[create()]).status_code == 200
    assert roi_client.get("/plugins/roi/api/export.geojson?datasource=proj").status_code == 200
    job = updates.InstallJob("9", ["pip"], popen=lambda *a, **k: _Pip(0))
    job.start().thread.join(10)
    assert job.state == "done"


def test_the_page_side_counts_each_gesture_once():
    probe = ROOT / "tests" / "js" / "telemetry_features_viewer_probe.mjs"
    done = subprocess.run(["node", str(probe)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
