"""Who is reporting: a random install id, a per-process session id, and the
names of other people's plugins turned into something that is not their name.

Nothing here is derived from the machine, the account or the network. The
install id is `uuid4().hex`, minted the first time telemetry is on and kept in
settings.json; `plexora telemetry reset` throws it away. There is no hardware
fingerprint: two machines that copy a settings file are, as far as analytics
go, one install, and that is an acceptable price for not having one.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import threading
import uuid
from pathlib import Path

from plexora.telemetry import config
from plexora.telemetry.schema import FIRST_PARTY

_ID = re.compile(r"[0-9a-f]{32}")
_lock = threading.Lock()
_session_id = uuid.uuid4().hex
#: Used when settings.json cannot be written: telemetry still works for this
#: process, and the next one is a stranger, which is the honest outcome.
_ephemeral: str | None = None


#: Set to 1 by scripted runs of Plexora (test rigs, video capture, demos).
ENV_AUTOMATION = "PLEXORA_AUTOMATION"
_CI_VARIABLES = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "JENKINS_URL", "TF_BUILD")


def _in_temp_home() -> bool:
    """Whether the settings file is under the system's temporary folder: a
    throwaway home, which a script made and will delete. Nobody's install."""
    try:
        from plexora import paths

        where = Path(paths.settings_path()).resolve()
        return any(where.is_relative_to(Path(folder).resolve())
                   for folder in (tempfile.gettempdir(), "/tmp"))
    except Exception:
        return False


def run_class() -> str:
    """`ci`, `automation` or `interactive`: whether a person started this."""
    if os.environ.get("PLEXORA_BACKEND") == "browser":
        return "interactive"
    if os.environ.get(ENV_AUTOMATION, "").strip().lower() in ("1", "true", "yes"):
        return "automation"
    if any(os.environ.get(name, "").strip().lower() not in ("", "0", "false")
           for name in _CI_VARIABLES):
        return "ci"
    return "automation" if _in_temp_home() else "interactive"


def internal() -> bool:
    """Whether this machine is marked as BioCognia's own (`plexora telemetry
    class internal`)."""
    return config.read_prefs().get("internal") is True


def _automation_id() -> str:
    """One id for every scripted run on this machine, whatever home the
    script made for it, so a hundred runs are not a hundred installs."""
    path = Path(tempfile.gettempdir()) / "plexora-automation-id"
    try:
        kept = path.read_text(encoding="ascii").strip()
        if _ID.fullmatch(kept):
            return kept
    except OSError:
        pass
    fresh = uuid.uuid4().hex
    try:
        path.write_text(fresh, encoding="ascii", newline="\n")
    except OSError:
        pass
    return fresh


def session_id() -> str:
    return _session_id


def install_id(*, mint=True) -> str | None:
    """This installation's id, minting (and saving) one when `mint` is set."""
    global _ephemeral
    with _lock:
        stored = config.read_prefs().get("install_id")
        if isinstance(stored, str) and _ID.fullmatch(stored):
            return stored
        if _ephemeral is not None:
            return _ephemeral
        if not mint:
            return None
        fresh = _automation_id() if run_class() != "interactive" else uuid.uuid4().hex
        if config.write_prefs(install_id=fresh) is None:
            _ephemeral = fresh
        return fresh


def reset_install_id() -> str:
    """Forget the id and mint a new one. Returns the new id. The process's
    session id is renewed too: a session id seen under both install ids
    would link them."""
    global _ephemeral, _session_id
    with _lock:
        _ephemeral = None
        _session_id = uuid.uuid4().hex
        fresh = uuid.uuid4().hex
        if config.write_prefs(install_id=fresh) is None:
            _ephemeral = fresh
        return fresh


def owner_label(name) -> str:
    """A plugin/tool id as telemetry may say it: ours verbatim, anyone
    else's as `ext:<first 8 hex of sha256(name)>`."""
    text = str(name or "").strip()
    if text in FIRST_PARTY:
        return text
    return "ext:" + hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:8]


def _reset_for_tests():
    global _ephemeral, _session_id
    _ephemeral = None
    _session_id = uuid.uuid4().hex
