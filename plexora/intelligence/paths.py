"""Where the engine keeps what belongs to the person and not to one study."""

from __future__ import annotations

import os
from pathlib import Path

ENV = "PLEXORA_INTELLIGENCE_DIR"


def home() -> Path:
    """The engine's own folder: notes about the person, the lookup cache, preferences. `PLEXORA_INTELLIGENCE_DIR`
    puts it elsewhere; otherwise it sits in Plexora's data folder."""
    found = os.environ.get(ENV)
    if found and found.strip():
        return Path(found).expanduser()
    from plexora import paths

    return paths.data_root() / "intelligence"


def offline() -> bool:
    """Whether `BIOCOGNIA_OFFLINE` forbids every network call."""
    from biocognia import store

    return bool(store.offline_only())
