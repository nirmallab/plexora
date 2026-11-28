"""A region saved in the ROI panel is news to every other reader of the regions.

The viewer's other tabs and the Analyze notebook (whose Regions from the
viewer step follows the regions) hear ROI events. The panel's own saves used
to say nothing. They now send `roi.saved` with the revision written; the
writing tab knows it (RoiApi.written) and skips its own echo.
"""

import json

import pytest


@pytest.fixture
def client(tmp_path):
    import plexora
    from tests.autogate_fixtures import make_gating_project

    make_gating_project(tmp_path, name="rbroadcast", grid=8, size=384)
    return plexora.app.test_client()


def test_a_panel_save_is_broadcast_with_its_revision(client, monkeypatch):
    from plexora import api

    heard = []
    monkeypatch.setattr(api, "notify_viewers",
                        lambda project, plugin, kind, body: heard.append((project, plugin, kind, body)))
    state = client.get("/plugins/roi/api/state?datasource=rbroadcast").get_json()
    answer = client.post("/plugins/roi/api/operations", data=json.dumps({
        "datasource": "rbroadcast", "base_revision": state["revision"],
        "operations": [{"op": "category.create", "category": {"id": "tumor", "label": "Tumor", "color": "#ff0000"}}]}),
        content_type="application/json")
    body = answer.get_json()
    assert answer.status_code == 200, body
    assert [h for h in heard if h[2] == "roi.saved"] == [
        ("rbroadcast", "roi", "roi.saved", {"revision": body["revision"]})]


def test_the_digest_follows_the_store_and_the_inventory_names_no_geometry(client):
    from plexora.plugins.roi.server import service

    before = service.digest("rbroadcast")
    state = client.get("/plugins/roi/api/state?datasource=rbroadcast").get_json()
    client.post("/plugins/roi/api/operations", data=json.dumps({
        "datasource": "rbroadcast", "base_revision": state["revision"],
        "operations": [{"op": "category.create", "category": {"id": "tumor", "label": "Tumor", "color": "#ff0000"}}]}),
        content_type="application/json")
    assert service.digest("rbroadcast") != before
    inventory = service.inventory("rbroadcast")
    assert any(c["label"] == "Tumor" and c["qc"] is False for c in inventory["categories"])
    assert all("geometry" not in f for f in inventory["features"])
