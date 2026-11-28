"""A slider save is news to every other reader of the gates.

The viewer's other tabs and the Analyze notebook reload the stored gates when
they hear a gating event. A slider save (`/save_gating_list`) used to say
nothing, so a gate moved in one place stayed old in the others until a reload.
It now sends `gating.saved` with the revision it wrote; the writing tab knows
that revision (gatingApi.written) and skips its own echo.
"""

import json

import pytest


@pytest.fixture
def client(tmp_path):
    import plexora
    from tests.autogate_fixtures import make_gating_project

    make_gating_project(tmp_path, name="gbroadcast", grid=8, size=384)
    return plexora.app.test_client()


def test_a_slider_save_is_broadcast_with_its_revision(client, monkeypatch):
    from plexora import api
    from plexora.plugins.gating.server import model

    heard = []
    monkeypatch.setattr(api, "notify_viewers",
                        lambda project, plugin, kind, body: heard.append((project, plugin, kind, body)))

    full = model.default_ranges(api.project_data("gbroadcast"))
    answer = client.post("/plugins/gating/save_gating_list", data=json.dumps({
        "datasource": "gbroadcast", "filter": {},
        "channels": {"CD3": [95.0, full["CD3"][1]]}}))
    assert answer.status_code == 200
    revision = answer.get_json()["revision"]

    saved = [h for h in heard if h[2] == "gating.saved"]
    assert saved == [("gbroadcast", "gating", "gating.saved", {"revision": revision})]
