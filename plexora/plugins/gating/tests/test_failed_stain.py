"""Thresholding's "failed stain" switch (the panel's More menu).

On: the gate the panel saved at the column's maximum is recorded as a failed
stain -- the method automatic gating writes for one -- and excluded, so an
automatic run leaves it alone. Off: the record goes.
"""

import json

import pytest


@pytest.fixture
def client(tmp_path):
    import plexora
    from tests.autogate_fixtures import make_gating_project

    make_gating_project(tmp_path, grid=8, size=384)
    return plexora.app.test_client()


def _save(client, gates):
    return client.post("/plugins/gating/save_gating_list", data=json.dumps({
        "datasource": "gsynth", "filter": {},
        "channels": {name: list(value) for name, value in gates.items()}}))


def _mark(client, marker, failed=True):
    return client.post("/plugins/gating/mark_failed_stain", data=json.dumps({
        "datasource": "gsynth", "marker": marker, "failed": failed}))


def test_a_failed_stain_is_recorded_at_the_saved_empty_gate(client):
    from plexora.plugins.gating.server import provenance

    assert _save(client, {"CD8": (5000.0, 5000.0)}).status_code == 200
    answer = _mark(client, "CD8")
    assert answer.status_code == 200
    assert answer.get_json()["failed"] is True
    row = provenance.read("gsynth")["CD8"]
    assert row["method"] == "failed_marker"
    assert row["state"] == "technically_failed"
    assert row["status"] == "excluded"
    assert (row["written_low"], row["written_high"]) == (5000.0, 5000.0)
    assert "CD8" in provenance.excluded("gsynth")
    # Not taken for a gate moved since: the value on screen is the one written.
    assert provenance.edited_since(row, {"low": 5000.0, "high": 5000.0}) is False


def test_marking_replaces_what_an_earlier_run_recorded(client):
    from plexora.plugins.gating.server import provenance

    provenance.record("gsynth", "CD8", method="gmm", status="accepted", confidence="high",
                      detail={"reason": "an automatic fit"})
    _save(client, {"CD8": (5000.0, 5000.0)})
    assert _mark(client, "CD8").get_json()["previous"] == "gmm"
    row = provenance.read("gsynth")["CD8"]
    assert row["confidence"] is None
    assert row["detail"] == {"reason": "Marked by hand"}


def test_unmarking_drops_the_record(client):
    from plexora.plugins.gating.server import provenance

    _save(client, {"CD8": (5000.0, 5000.0)})
    _mark(client, "CD8")
    answer = _mark(client, "CD8", failed=False)
    assert answer.get_json() == {"marker": "CD8", "failed": False, "previous": "failed_marker"}
    assert "CD8" not in provenance.read("gsynth")


def test_a_marker_with_no_saved_gate_is_refused(client):
    from plexora.plugins.gating.server import provenance

    answer = _mark(client, "CD3")
    assert answer.status_code == 400
    assert "CD3" not in provenance.read("gsynth")


def test_the_provenance_route_shows_it(client):
    _save(client, {"CD8": (5000.0, 5000.0)})
    _mark(client, "CD8")
    rows = client.get("/plugins/gating/get_gate_provenance?datasource=gsynth").get_json()
    row = rows["provenance"]["CD8"]
    assert (row["method"], row["status"], row["reason"]) == ("failed_marker", "excluded",
                                                             "Marked by hand")
