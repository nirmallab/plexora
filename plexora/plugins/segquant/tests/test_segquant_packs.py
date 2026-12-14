"""One-click installs of models SCIMAP Pro does not download (packs.py).

pip and the downloads are replaced here; what is tested is Plexora's half:
the tick and the token are required, Mesmer stays manual, the weights go into
the model's own folder and are registered and acknowledged, the worker's path
holds one Cellpose at a time, and a token never reaches the log.
"""

import json
import time

import pytest

from plexora.plugins.segquant.server import packs, runtime
from plexora.plugins.segquant.tests.test_segquant_routes import client, post  # noqa: F401 - the fixture


@pytest.fixture(autouse=True)
def _reset():
    packs.reset_for_tests()
    yield
    packs.reset_for_tests()


def _fake_pack(name):
    folder = packs.pack_dir(name)
    (folder / "site").mkdir(parents=True, exist_ok=True)
    (folder / "pack.json").write_text(json.dumps({"pack": name}))
    return str(folder / "site")


def test_a_worker_holds_one_cellpose(client):
    four, three, star = _fake_pack("cellpose4"), _fake_pack("cellpose3"), _fake_pack("stardist")
    assert packs.paths_for(None) == [four, star]
    assert packs.paths_for("cellpose3-cyto3") == [three, star]
    assert packs.paths_for("cellpose") == [four, star]
    # A request naming no Cellpose keeps the one the worker already holds.
    assert packs.paths_for("instanseg-fluorescence", holding=[three, star]) == [three, star]
    env = runtime.child_env("cellpose3-cyto3")
    assert three in env["PYTHONPATH"] and four not in env["PYTHONPATH"]


def test_the_page_learns_which_models_install_with_one_click(client):
    c, _ = client
    listed = {m["id"]: m["get"] for m in c.get("/plugins/segquant/api/models").get_json()["models"]}
    assert listed["cellpose"]["oneClick"] and listed["cellpose"]["packTitle"] == "Cellpose 4"
    assert listed["cellsam"]["token"]["where"] == "https://users.deepcell.org"
    assert not listed["mesmer"]["oneClick"] and "Python 3.10" in listed["mesmer"]["manual"]
    assert listed["instanseg-fluorescence"] == {"oneClick": False}


def test_one_click_needs_the_tick_a_token_where_asked_and_not_mesmer(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("FAKE_LICENSED", "1")
    assert "licence" in post(c, "models/get", model="cellpose").get_json()["error"]
    assert "Python 3.10" in post(c, "models/get", model="mesmer", haveLicence=True).get_json()["error"]
    assert "token" in post(c, "models/get", model="cellsam", haveLicence=True).get_json()["error"]
    assert post(c, "models/get", model="nope", haveLicence=True).status_code == 404


def wait_got(c, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        state = c.get("/plugins/segquant/api/models/get").get_json()["getting"]
        if state and state["state"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError(state)


def test_one_click_installs_the_pack_downloads_and_registers(client, monkeypatch, tmp_path):
    c, _ = client
    monkeypatch.setenv("FAKE_LICENSED", "1")
    log = tmp_path / "register.log"
    monkeypatch.setenv("FAKE_REGISTER_LOG", str(log))
    runtime.worker().stop()
    seen = {}

    def packages(self):
        seen["pack"] = self.pack
        _fake_pack(self.pack)

    def download(self, url, target):
        seen["url"] = url
        target.write_bytes(b"weights")

    monkeypatch.setattr(packs.GetJob, "_packages", packages)
    monkeypatch.setattr(packs.GetJob, "_download", download)
    started = post(c, "models/get", model="cellpose", haveLicence=True).get_json()["getting"]
    assert started["model"] == "cellpose"
    done = wait_got(c)
    assert done["state"] == "done", done
    assert seen == {"pack": "cellpose4", "url": "https://huggingface.co/mouseland/cellpose-sam/resolve/main/cpsam"}
    weights = packs.pack_dir("cellpose4") / "weights" / "cpsam"
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert calls[0] == {"op": "register", "model": "cellpose", "path": str(weights)}
    assert calls[1] == {"op": "acknowledge", "model": "cellpose", "termsId": "t-1"}
    # Not the bytes SCIMAP Pro's review pinned: said, not refused.
    assert "differ" in done["note"]
    listed = {m["id"]: m["get"] for m in c.get("/plugins/segquant/api/models").get_json()["models"]}
    assert listed["cellpose"]["packInstalled"]


def test_a_failed_download_says_why_and_hides_the_token(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("FAKE_LICENSED", "1")
    monkeypatch.setattr(packs.GetJob, "_packages", lambda self: _fake_pack(self.pack))

    def refused(self, folder, spec):
        raise ValueError(f"API token {self._token} is not valid.")

    monkeypatch.setattr(packs.GetJob, "_cellsam", refused)
    post(c, "models/get", model="cellsam", haveLicence=True, token="secret-123")
    done = wait_got(c)
    assert done["state"] == "failed"
    assert "secret-123" not in json.dumps(done) and "<token>" in done["error"]
