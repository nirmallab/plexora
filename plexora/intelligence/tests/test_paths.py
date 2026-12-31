"""Where the engine keeps what belongs to the person: Plexora's data folder unless a setting says elsewhere."""

from __future__ import annotations

from plexora import paths as plexora_paths
from plexora.intelligence import paths


def test_the_engines_folder_is_in_plexoras_data_unless_it_is_set(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV, str(tmp_path / "mine"))
    assert paths.home() == tmp_path / "mine"
    for unset in ("", "  "):
        monkeypatch.setenv(paths.ENV, unset)
        assert paths.home() == plexora_paths.data_root() / "intelligence"
    monkeypatch.delenv(paths.ENV)
    assert paths.home() == plexora_paths.data_root() / "intelligence"


def test_offline_is_said_by_one_setting(monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_OFFLINE", "1")
    assert paths.offline() is True
    monkeypatch.delenv("BIOCOGNIA_OFFLINE")
    assert paths.offline() is False
