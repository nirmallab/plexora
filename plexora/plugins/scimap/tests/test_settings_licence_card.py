"""SCIMAP Pro's licence card on Settings comes from the plugin, not from core.

Core's Settings names no plugin (tests/test_datalayer_requests.py
`test_core_javascript_calls_no_plugin_routes`): it leaves an empty slot,
#settings_license_products, and loads each plugin's `settings_scripts`. This
plugin's script draws the card there and calls its own licence routes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import plexora
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

STATIC = Path(__file__).resolve().parents[1] / "static"
CORE = Path(plexora.__file__).resolve().parent / "client"


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path)
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return plexora.app.test_client()


def test_settings_loads_the_plugin_card_into_the_core_slot(client):
    page = client.get("/settings").get_data(as_text=True)
    assert 'id="settings_license_products"' in page
    assert "/plugins/scimap/static/scimapSettingsLicence.js?v=" in page
    # Routed in by the client router too: the fragment layout carries the same script.
    fragment = client.get("/settings", headers={"X-Plexora-Fragment": "1"}).get_data(as_text=True)
    assert "/plugins/scimap/static/scimapSettingsLicence.js?v=" in fragment


def test_the_card_script_is_served(client):
    plugin = plugin_registry.find(plexora.app, "scimap")
    url = plugin.asset_urls("settings_scripts")[0]
    answer = client.get(url)
    assert answer.status_code == 200
    assert b"plexora:license-drawn" in answer.data


def test_core_settings_no_longer_carries_the_card():
    template = (CORE / "templates" / "settings.html").read_text(encoding="utf-8")
    script = (CORE / "src" / "js" / "views" / "settingsPage.js").read_text(encoding="utf-8")
    for source in (template, script):
        assert "settings_scimap" not in source
        assert "ScimapLicence" not in source


def test_the_card_uses_the_plugin_routes_and_core_classes():
    source = (STATIC / "scimapSettingsLicence.js").read_text(encoding="utf-8")
    for route in ("api/status", "api/licence/activate", "api/licence/check",
                  "api/licence/remove", "api/licence/install"):
        assert f"plugins/scimap/{route}" in source
    assert "license-plan license-product" in source
    assert "settings_license_products" in source
