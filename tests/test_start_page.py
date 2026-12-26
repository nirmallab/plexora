"""`plexora --start TOOL`: a tool's own page as the home page."""

import pytest

import plexora
from plexora import cli
from plexora.server import plugins


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(plexora.app.config, "PLEXORA_START", None)
    return plexora.app.test_client()


def test_home_is_home_unless_told_otherwise(client):
    assert client.get("/").status_code == 200


def test_the_named_tools_page_is_home(client, monkeypatch):
    if plugins.find(plexora.app, "scimap") is None:
        pytest.skip("scimap is not installed")
    assert cli._set_start(plexora.app, "scimap") is None
    monkeypatch.setattr(plugins, "unlocked", lambda plugin: True)
    went = client.get("/")
    assert went.status_code == 302 and went.headers["Location"].endswith("/plugins/scimap/notebook?start=1")
    # Without the licence for it: Home, where a licence is entered.
    monkeypatch.setattr(plugins, "unlocked", lambda plugin: False)
    assert client.get("/").status_code == 200


def test_a_name_with_no_page_is_refused_with_the_ones_there_are(client):
    said = cli._set_start(plexora.app, "rotate")
    assert said.startswith("--start rotate: no such tool here.")
    assert plexora.app.config["PLEXORA_START"] is None
    assert cli._set_start(plexora.app, None) is None


def test_the_notebook_opens_where_the_person_left_off(client, monkeypatch):
    if plugins.find(plexora.app, "scimap") is None:
        pytest.skip("scimap is not installed")
    from plexora.plugins.scimap.server import store

    monkeypatch.setattr("plexora.licensing.allows", lambda *a, **k: True)
    monkeypatch.setattr(store, "list_all", lambda: [{"id": "nb_last"}, {"id": "nb_older"}])
    assert client.get("/plugins/scimap/notebook?start=1").headers["Location"].endswith("/notebook/nb_last")
    monkeypatch.setattr(store, "list_all", lambda: [])
    assert client.get("/plugins/scimap/notebook?start=1").headers["Location"].endswith("/notebook?new=1")
