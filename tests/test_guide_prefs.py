"""`/guide_prefs`: whether a guided analysis is offered by itself
(services/guide.js `prefs`). Stored once for the user in the settings file,
like /viewer_prefs, and merged over what is there."""

import pytest

import plexora


@pytest.fixture()
def client():
    return plexora.app.test_client()


def test_guide_prefs_default_to_offering_a_guide(client):
    from plexora import paths

    paths.write_settings({"data_dir": "/somewhere"})
    assert client.get("/guide_prefs").get_json() == {"auto": True}


def test_guide_prefs_are_merged_and_leave_the_rest_alone(client):
    from plexora import paths

    paths.write_settings({"data_dir": "/somewhere", "viewer": {"motion": "off"}})
    stored = client.put("/guide_prefs", json={"auto": False}).get_json()
    assert stored == {"success": True, "prefs": {"auto": False}}
    assert client.get("/guide_prefs").get_json() == {"auto": False}
    # A body without a usable value keeps what is stored.
    assert client.put("/guide_prefs", json={"auto": "yes"}).get_json()["prefs"] == {"auto": False}
    assert client.put("/guide_prefs", json={}).get_json()["prefs"] == {"auto": False}
    assert client.put("/guide_prefs", json={"auto": True}).get_json()["prefs"] == {"auto": True}
    settings = paths.read_settings()
    assert settings["guide"] == {"auto": True}
    assert settings["data_dir"] == "/somewhere"
    assert settings["viewer"] == {"motion": "off"}


def test_a_stored_value_that_does_not_parse_reads_as_the_default(client):
    from plexora import paths

    paths.write_settings({"guide": {"auto": "sometimes"}})
    assert client.get("/guide_prefs").get_json() == {"auto": True}
    paths.write_settings({"guide": "nonsense"})
    assert client.get("/guide_prefs").get_json() == {"auto": True}


def test_a_body_that_is_not_an_object_is_refused(client):
    for body in ("nope", "[1, 2]", "true"):
        response = client.put("/guide_prefs", data=body, content_type="application/json")
        assert response.status_code == 400
