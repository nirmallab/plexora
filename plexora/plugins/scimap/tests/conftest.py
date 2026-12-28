from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def nobodys_notes(tmp_path_factory, monkeypatch):
    """The notes about a person (server/notes.py) are SCIMAP Pro's own files on this computer: no test reads the ones of
    whoever runs it, nor writes there."""
    try:
        from scimappro.ai._mcp import _memory
    except ImportError:
        return
    folder = tmp_path_factory.mktemp("notes")
    monkeypatch.setattr(_memory, "directory", lambda: folder)
