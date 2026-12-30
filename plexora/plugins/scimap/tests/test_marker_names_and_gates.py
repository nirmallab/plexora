"""A marker keeps its gates when the notebook calls it something else than the project's own table: renamed on a CSV
(which is not rewritten), or matched across tables that spell it differently ("cd3" and "CD3"). Until 2026-12-30 the
gates were kept under the table's name only: renaming was refused, and a cohort's second spelling had no gates."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

import plexora  # noqa: E402
from plexora import api  # noqa: E402
from plexora.plugins.gating.server import model, provenance  # noqa: E402
from plexora.plugins.scimap.server import abundance, autogates, gates, gatestep, handson, notebooks, runner, store  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402

N = 300
SPELLED = {"img_a": ["CD3", "CD8a", "PanCK"], "img_b": ["cd3", "CD8a", "PanCK"]}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("names")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root / "library")
        patch.setenv("PLEXORA_TELEMETRY", "off")
        with plexora.app.app_context():
            for k, (name, markers) in enumerate(SPELLED.items()):
                rng = np.random.default_rng(k)
                frame = pd.DataFrame({"CellID": np.arange(1, N + 1), "X_centroid": rng.uniform(0, 500, N),
                                      "Y_centroid": rng.uniform(0, 500, N)})
                for m in markers:   # a third of the cells carry each marker, far above the rest
                    frame[m] = np.where(rng.random(N) < .33, rng.lognormal(8, .2, N), rng.lognormal(5, .2, N))
                path = root / "in" / f"{name}.csv"
                path.parent.mkdir(parents=True, exist_ok=True)
                frame.to_csv(path, index=False)
                api.create_table_project(str(path), name=name)
                ds = api.project_data(name)
                own = markers[0]
                model.set_gate(ds, own, 1000.0, 1e9)
                provenance.record(ds.name, own, method="manual", principal="user")
            ref = api.create_dataset("two", list(SPELLED))["id"]
            made = notebooks.create("dataset", ref, "Names", workflow_mode="custom")["id"]
            _prepare(made)
    return made, root / "library"


@pytest.fixture
def cohort(built, monkeypatch):
    use_data_root(monkeypatch, built[1])
    with plexora.app.app_context():
        yield built[0]


def _prepare(notebook_id):
    cell = next(c for c in notebooks.view(notebook_id)["notebook"]["cells"] if c["tool"] == "prepare")
    job = runner.wait(notebooks.run_cell(notebook_id, cell["id"])["job_id"], 300)
    assert job["status"] == "done", job


def _now(notebook_id):
    document = store.load(notebook_id)
    return document, notebooks.work_of(document)


def test_two_spellings_are_one_gated_marker(cohort):
    document, work = _now(cohort)
    assert work["marker_names"] == {"img_b": {"cd3": "CD3"}}
    assert {k: v & {"CD3"} for k, v in gates.sources(document, work)["gated"].items()} == {"img_a": {"CD3"}, "img_b": {"CD3"}}
    status = gates.marker_status(document, work)
    assert sorted(status["CD3"]["gated"]) == ["img_a", "img_b"] and "cd3" not in status and status["CD3"]["by"] == "set by hand"
    assert set(gates.thresholds(document)["img_b"]) == {"CD3"}


def test_the_gate_step_reads_them_and_saves_back_under_the_tables_name(cohort):
    now = gatestep.setup(cohort)
    assert set(now["stored"]["CD3"]) == {"img_a", "img_b"}, now
    at = now["stored"]["CD3"]["img_b"]
    said = handson.set_gates(cohort, [{"marker": "CD3", "value": at * 1.05, "image": "img_b"}])
    assert said["status"] == "done", said
    low = model.get_gate(api.project_data("img_b"), "cd3")["low"]
    assert low > 1000.0 and "CD3" not in provenance.read("img_b") and provenance.read("img_b")["cd3"]["method"] == "manual"
    assert model.get_gate(api.project_data("img_a"), "CD3")["low"] == 1000.0


def test_a_marker_renamed_on_a_csv_keeps_its_gates(cohort):
    said = handson.rename_markers(cohort, {"CD3": "CD3e"})
    assert said["renamed"] == {"CD3": "CD3e"} and "in_the_viewer" in said
    assert handson.update_steps(cohort)["updated"]
    document, work = _now(cohort)
    assert work["marker_names"] == {"img_a": {"CD3": "CD3e"}, "img_b": {"cd3": "CD3e"}}
    assert sorted(gates.marker_status(document, work)["CD3e"]["gated"]) == ["img_a", "img_b"]
    ran = notebooks.apply_ops(cohort, [{"op": "add_cell", "tool": "celltypes", "params": {
        "rules": [{"name": "T cell", "pos": ["CD3e"]}]}}])
    typed = ran["notebook"]["cells"][-1]["id"] if "notebook" in ran else notebooks.view(cohort)["notebook"]["cells"][-1]["id"]
    job = runner.wait(notebooks.run_cell(cohort, typed, confirm=True)["job_id"], 300)
    assert job["status"] == "done", job
    from plexora.plugins.scimap.server import results

    cell = next(c for c in notebooks.view(cohort)["notebook"]["cells"] if c["id"] == typed)
    label = notebooks._shown_run(cell)["effective"]["label"]  # noqa: SLF001
    assert .2 < np.mean([v == "T cell" for v in results.obs_column(_now(cohort)[1]["path"], label)]) < .45
    back = handson.rename_markers(cohort, said["undo"])
    assert back["renamed"] == {"CD3e": "CD3"} and handson.update_steps(cohort)["updated"]
    assert _now(cohort)[1]["marker_names"] == {"img_b": {"cd3": "CD3"}}
    handson.rename_markers(cohort, {"CD3": "CD3e"})
    handson.update_steps(cohort)


def test_a_fitted_gate_is_written_under_the_tables_name(cohort):
    images = [i["name"] for i in gatestep._images(*_now(cohort))]  # noqa: SLF001
    said = abundance.gmm(store.load(cohort), None, {"CD3e": images})
    assert sorted(said["CD3e"]["done"]) == images, said
    assert provenance.read("img_b")["cd3"]["method"] == "gmm"
    document, work = _now(cohort)
    assert set(autogates._fitted(document, work, ["CD3e"], gates.sources(document, work)["gated"])["CD3e"]) == set(images)  # noqa: SLF001
