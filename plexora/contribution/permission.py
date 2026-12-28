"""Whether a project may be contributed, and if not, why. Every rule can only refuse."""

from __future__ import annotations

import hashlib
import re
import sys


class NotAllowed(Exception):
    """A contribution that was refused; the text is the reason, as it is shown."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def terms() -> str | None:
    """The version of the terms the organisation accepted, as this device's own
    licence says, while the licence is in force; else None."""
    from plexora.licensing import LICENSING

    try:
        state = LICENSING.peek()
        version = state.contribution_terms
        # A job's or a CI run's certificate, and a file handed over for offline
        # use, cannot be asked about again before something is sent.
        if not state.licensed or state.certificate_type != "env" or state.source not in ("cache", "token"):
            return None
    except Exception:  # noqa: BLE001 - a licence that cannot be read has accepted nothing
        return None
    version = str(version) if version is not None else ""
    return version if re.fullmatch(r"[\w.-]{1,24}", version) else None


def policy_allows() -> bool:
    """Whether this machine's managed policy leaves contributions open. A policy
    that cannot be read closes them (`usage_policy._read_policy`)."""
    try:
        from biocognia.usage_policy import managed_policy

        return bool(managed_policy().allows("contribution"))
    except Exception:  # noqa: BLE001 - includes a biocognia too old to know the question
        return False


def offered() -> str | None:
    """The terms version when the card may be shown at all, else None. The
    website's licence belongs to a browser and is never asked again from Python:
    nothing is offered there."""
    if sys.platform == "emscripten" or not policy_allows():
        return None
    return terms()


def device() -> str:
    """This device, for remembering who turned a project on: a copy of the
    project opened elsewhere is off again."""
    from biocognia import environment

    return hashlib.sha256(f"plexora-contribution|{environment.binding()}".encode()).hexdigest()[:24]


def require_offered() -> str:
    version = offered()
    if version is None:
        raise NotAllowed("not_offered", "Research contribution is not available.")
    return version


def require_project(project) -> None:
    """Refuse a project that must never be contributed, whoever asks."""
    from plexora.contribution import names, record

    if project.is_shared:
        raise NotAllowed("shared", "This project is on a shared data directory and is not yours to contribute.")
    if record.clinical(project):
        raise NotAllowed("clinical", "This project is marked as containing clinical or identifiable data.")
    found = names.identifying(project)
    if found:
        raise NotAllowed("identifying", found)


def require_enabled(project) -> str:
    """Both keys, the project's own refusals last. The one door to the network."""
    from plexora.contribution import record

    version = require_offered()
    if not record.enabled(project.name, version):
        raise NotAllowed("not_enabled", "Contribution is off for this project.")
    require_project(project)
    return version
