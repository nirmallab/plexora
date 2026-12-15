"""Deleting a project takes the files its segmentation runs wrote with it.

Against the stand-in worker (fake_worker.py): a finished run's masks, table
and job folder go; the person's image and other files beside it stay; a file
another project still reads stays; a planned file that was there before a run
that did not finish stays.
"""

import json
from dataclasses import replace
from pathlib import Path

from plexora.plugins.segquant.server import cleanup, jobs
from plexora.plugins.segquant.tests.test_segquant_edit import run_attached
from plexora.plugins.segquant.tests.test_segquant_routes import client  # noqa: F401 - fixture


def delete(c, name="synth"):
    reply = c.post(f"/project/{name}/delete")
    assert reply.status_code == 200, reply.get_json()
    return reply.get_json()


def test_deleting_the_project_removes_its_runs_files(client):  # noqa: F811
    c, made = client
    done = run_attached(c)
    folder = Path(made["image_path"]).parent
    neighbour = folder / "notes.txt"
    neighbour.write_text("the person's own")
    written = [done["files"][k] for k in ("cells", "nuclei", "table")]
    for path in written:
        assert Path(path).exists()
    assert (jobs.root() / done["id"]).exists()

    body = delete(c)
    for path in written:
        assert not Path(path).exists(), path
    assert set(written) <= set(body["removed"])
    assert body["kept"] == []
    assert not (jobs.root() / done["id"]).exists()
    assert neighbour.exists()


def test_a_file_another_project_reads_is_kept(client):  # noqa: F811
    c, made = client
    done = run_attached(c)
    from plexora.server.models.project import Project
    from tests.agent_fixtures import make_synthetic_project

    from plexora import paths

    make_synthetic_project(paths.data_root(), "other", mask=False, table=True, size=256, seed=1)
    other = Project.find("other")
    replace(other, dataset=replace(other.dataset, src=done["files"]["table"])).save()
    assert Project.find("other").dataset.src == done["files"]["table"]

    body = delete(c)
    assert Path(done["files"]["table"]).exists()
    assert {"path": str(Path(done["files"]["table"])), "why": "another project reads it"} in body["kept"]
    assert not Path(done["files"]["cells"]).exists()


def test_a_failed_runs_preexisting_file_is_kept(tmp_path):
    before = tmp_path / "img.h5ad"
    before.write_text("the person's table")
    fresh = tmp_path / "img_cells.ome.tif"
    spec = {"planned": {"files": {"table": str(before), "cells": str(fresh)}, "exists": [str(before)]}}
    files = cleanup.run_files({"state": "failed", "files": {}}, spec)
    assert str(before) not in files
    assert str(fresh) in files


def test_a_project_without_runs_answers_nothing(client):  # noqa: F811
    c, _ = client
    assert cleanup.on_project_deleted("synth") is None
    body = delete(c)
    assert body["removed"] == [] and body["kept"] == []


def test_a_training_run_is_not_the_projects(client):  # noqa: F811
    c, _ = client
    folder = jobs.root() / "train-1"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({"project": "synth", "kind": "train"}))
    delete(c)
    assert folder.exists()
