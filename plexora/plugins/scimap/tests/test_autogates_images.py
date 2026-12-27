"""The assistant's gating on the images, through the viewer's real Auto Gating session and a scripted model: the
price is read before anything runs, the gates are the session's, and where the images cannot be used the reason is a
sentence a person can read."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

import plexora  # noqa: E402
from plexora.agent import jobs, registry  # noqa: E402
from plexora.plugins.scimap.server import autogates, notebooks, runner  # noqa: E402
from tests.ai_harness_fixtures import FakeGateway  # noqa: E402

pytestmark = pytest.mark.pro
BY = {"kind": "assistant"}


@pytest.fixture
def scene(tmp_path, monkeypatch):
    from tests.autogate_fixtures import make_gating_project
    from tests.test_gating_session import Oracle

    registry.discover(["gating"])
    autogates._ROUTES.clear()  # noqa: SLF001
    info = make_gating_project(tmp_path, markers=("CD3", "CD8"))
    oracle = Oracle(info)
    with plexora.app.app_context(), FakeGateway(lambda packet, body: oracle.answer(packet)) as fake:
        monkeypatch.setenv("BIOCOGNIA_AI_GATEWAY", fake.url)
        monkeypatch.setenv("BIOCOGNIA_AI_TOKEN", "BIOCAI1.test")
        made = notebooks.create("project", "gsynth", "Synthetic", workflow_mode="custom")["id"]
        prepare = next(c for c in notebooks.view(made)["notebook"]["cells"] if c["tool"] == "prepare")
        job = runner.wait(notebooks.run_cell(made, prepare["id"])["job_id"], 120)
        assert job["status"] == "done", job
        yield made, fake
        jobs.drain(60)


def test_the_images_set_the_gates_for_the_price_that_was_said(scene):
    notebook, fake = scene
    way = autogates.route(notebook, ["CD3", "CD8"])
    assert way["method"] == "images" and way["credits"] == 50, way
    assert autogates.request(notebook, {"markers": ["CD3", "CD8"]}) == {"markers": ["CD3", "CD8"], "credits": 50}
    looks = []
    said = autogates.gate(notebook, ["CD3", "CD8"], by=BY, on_look=lambda *told: looks.append(told))
    # The page is told which image to show, and when there is nothing more to watch.
    assert [look[1:] for look in (looks[0], looks[-1])] == [("started", ["gsynth"]), ("done", [])], looks
    assert (said["status"], said["set_on"], said.get("why_not_images")) == ("done", "the images", None), str(said)
    assert [g["gate"] for g in said["gates"]] == ["set on the image"] * 2 and said["credits"] <= 50
    assert fake.runs["run_1"]["feature"] == "gating" and fake.runs["run_1"]["units"] == 2
    # They are there now: nothing is asked and nothing is spent a second time.
    assert autogates.request(notebook, {"markers": ["CD3", "CD8"]}) is None
    assert autogates.gate(notebook, ["CD3", "CD8"], by=BY)["reused"] and len(fake.runs) == 1


def test_without_credits_the_gates_are_fitted_and_it_says_why(scene):
    notebook, fake = scene
    fake.credits = 0
    said = autogates.gate(notebook, ["CD3"], by=BY)
    assert said["status"] == "done" and said["set_on"] == "the values" and "credits" in said["why_not_images"]
    assert not fake.runs and said["gates"][0]["gate"] == "fitted to the values"
