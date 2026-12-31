from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def nobodys_notes(tmp_path_factory, monkeypatch):
    """The notes about a person (server/notes.py), the lookup cache and the search preference are the engine's own
    files on this computer (`plexora.intelligence.paths.home`): no test reads the ones of whoever runs it, nor writes
    there."""
    from plexora.intelligence import memory as _memory
    from plexora.intelligence import paths as _paths

    monkeypatch.setenv(_paths.ENV, str(tmp_path_factory.mktemp("intelligence")))
    folder = tmp_path_factory.mktemp("notes")
    monkeypatch.setattr(_memory, "directory", lambda: folder)


@pytest.fixture(autouse=True)
def notebook_ai_granted(monkeypatch):
    """The notebook's AI is held back from licences until it is released (credits.ENTITLEMENT): tests run as a licence
    that has it. test_notebook_ai_switch.py takes it away."""
    from plexora.plugins.scimap.server import credits

    monkeypatch.setattr(credits, "entitled", lambda: True)
