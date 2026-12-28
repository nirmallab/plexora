"""Which mode is in force, and why. Stdlib-only, never raises.

The levels, least first: `off`, `anonymous`, `diagnostics`, `standard`
(schema.py says which field each may send). Every rule that can only *reduce*
what is sent is applied whatever chose the level, so the stricter one wins:

1. the test suite (pytest, or `PLEXORA_TESTING`)                -> off
2. `DO_NOT_TRACK` set to anything but `0`                       -> off
3. `PLEXORA_TELEMETRY=off`                                      -> off
4. an administrator's policy file (policy.py)                   -> at most its level
5. the server has paused this version (`disabled_until`)        -> off
6. the person paused it (`paused_until`)                        -> off
7. the organisation's ceiling and the account's preference      -> at most theirs
8. `PLEXORA_TELEMETRY`, else `telemetry.mode` in settings.json  -> as given
9. nothing chosen                                               -> standard, once the
   notice that describes it has been seen here and the service has said this
   is not a country where it must be chosen; anonymous until then

and then the server's `level_max`. A ceiling cannot be raised from this
machine: an environment variable in somebody's job script goes through the
same rules.

`standard` is the only level that may be linked to an account (link.py), and
the only one that carries `algorithm.decision` and marker reports, each of
which has a switch of its own (`feedback`, `markers`).

The settings block holds only what the user decided: the mode, the switches,
a pause, the install id, and which notice was shown. What the uploader learns from the
server (token, backoff, ceiling) lives in the queue's `state` table, so a
routine upload never rewrites the user's settings file.

On the website the settings file is in the worker's memory and goes with the
tab, so the block is a file of its own there (`set_prefs_file`), which the
worker keeps in the site's IndexedDB with the queue (plexora/browser/
telemetry.py): the install id is the browser's, kept across visits.
"""

from __future__ import annotations

import os
import sys
import time
from typing import NamedTuple

from plexora.telemetry.schema import ANONYMOUS, DIAGNOSTICS, MODES, OFF, STANDARD

DEFAULT_MODE = STANDARD
#: The notice that describes `standard`. An install that saw only the earlier
#: one (`notice_shown`) agreed to anonymous counts, and stays there until this
#: one has been answered.
NOTICE_VERSION = 2
STREAMS = ("feedback", "markers", "contribution")
#: `paused_until` for "until I turn it back on" (2100-01-01).
PAUSED_FOR_GOOD = 4102444800.0

ENV_MODE = "PLEXORA_TELEMETRY"
ENV_DO_NOT_TRACK = "DO_NOT_TRACK"
ENV_TESTING = "PLEXORA_TESTING"
ENV_ENDPOINT = "PLEXORA_TELEMETRY_ENDPOINT"
ENV_DEBUG = "PLEXORA_TELEMETRY_DEBUG"

SETTINGS_KEY = "telemetry"

#: Where uploads go when `PLEXORA_TELEMETRY_ENDPOINT` does not say: the
#: deployed Worker (backend/wrangler.toml's custom domain). With no endpoint
#: at all the queue still fills -- bounded, and visible in `plexora telemetry
#: preview` -- but no uploader thread starts and nothing leaves the machine.
#: The suite empties this (conftest.py), so no test can reach it.
DEFAULT_ENDPOINT = "https://analytics.plexoraapp.com"

_OFF_WORDS = {"0", "false", "no", "off", "none", "disable", "disabled"}
_ON_WORDS = {"1", "true", "yes", "on", "enable", "enabled"}

#: Set by the test fixture that exercises telemetry end to end, and by
#: nothing else: the whole suite otherwise runs with telemetry pinned off.
_testing_override: bool | None = None

#: Where the block is kept when it is not settings.json's (the website's
#: `prefs.json`, plexora/browser/telemetry.py), or None.
_prefs_file = None


def set_prefs_file(path) -> None:
    """Keep the block in `path` (a JSON object of its own) instead of in
    settings.json; None goes back to settings.json."""
    global _prefs_file
    from pathlib import Path

    _prefs_file = Path(path) if path else None


class Resolved(NamedTuple):
    mode: str
    #: Which rule chose it: `testing`, `do_not_track`, `env`, `policy`,
    #: `server`, `paused`, `organization`, `account`, `ceiling`, `settings`,
    #: `default`, or `notice` (the default, waiting for the notice).
    source: str
    #: The server's ceiling, when it has set one.
    ceiling: str | None


def under_pytest() -> bool:
    if _testing_override is not None:
        return _testing_override
    flag = os.environ.get(ENV_TESTING, "").strip()
    if flag == "0":
        # Said explicitly: the suite's own subprocess tests, whose children
        # inherit PYTEST_CURRENT_TEST but are exercising telemetry on purpose.
        return False
    if flag:
        return True
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) or "pytest" in sys.modules


def env_mode(env=None) -> str | None:
    """What `PLEXORA_TELEMETRY` asks for, or None when it asks for nothing
    this module understands (a typo is ignored, not read as consent)."""
    env = os.environ if env is None else env
    value = (env.get(ENV_MODE) or "").strip().lower()
    if not value:
        return None
    if value in MODES:
        return value
    if value in _OFF_WORDS:
        return OFF
    if value in _ON_WORDS:
        return ANONYMOUS  # what it has always meant; `standard` is said by name
    return None


def do_not_track(env=None) -> bool:
    env = os.environ if env is None else env
    return (env.get(ENV_DO_NOT_TRACK) or "").strip() not in ("", "0")


def clamp(mode: str, ceiling) -> str:
    """The stricter of `mode` and `ceiling`.

    `standard` under a `diagnostics` ceiling is `anonymous`: `diagnostics` is
    a level people chose by name, never one to be put on.
    """
    if ceiling not in MODES or mode not in MODES:
        return mode
    if mode == STANDARD and ceiling == DIAGNOSTICS:
        return ANONYMOUS
    return min(mode, ceiling, key=MODES.index)


def resolve(env=None, prefs=None, server=None, *, testing=None, now=None, policy=None,
            organization=None) -> Resolved:
    """The mode in force. Every argument defaults to the live source.

    `server`: what the telemetry service last said, with `account_level` and
    `organization_level` from the platform's last answer (link.py) beside it.
    `organization`: the ceiling the licence certificate carries.
    """
    try:
        return _resolve(env, prefs, server, testing, now, policy, organization)
    except Exception:  # pragma: no cover - a resolver that raised would be worse
        return Resolved(OFF, "error", None)


def _resolve(env, prefs, server, testing, now, policy, organization):
    env = os.environ if env is None else env
    now = time.time() if now is None else now
    testing = under_pytest() if testing is None else testing
    server = server if isinstance(server, dict) else {}
    ceiling = server.get("level_max") if server.get("level_max") in MODES else None
    if testing:
        return Resolved(OFF, "testing", ceiling)
    if do_not_track(env):
        return Resolved(OFF, "do_not_track", ceiling)
    asked = env_mode(env)
    if asked == OFF:
        return Resolved(OFF, "env", ceiling)
    policy = managed_policy() if policy is None else policy
    if policy.get("max") == OFF:
        return Resolved(OFF, "policy", ceiling)
    if _later(server.get("disabled_until"), now):
        return Resolved(OFF, "server", ceiling)
    live = prefs is None
    prefs = read_prefs() if live else prefs
    if _later(prefs.get("paused_until"), now):
        return Resolved(OFF, "paused", ceiling)

    source = "env"
    if asked is None:
        stored = (_shared_choice(prefs) if live else None) or prefs.get("mode")
        if stored in MODES:
            asked, source = stored, "settings"
        elif notice_seen(prefs) and server.get("consent_required") is False:
            asked, source = DEFAULT_MODE, "default"
        else:
            # Not chosen, and either not yet told or in a country where it has
            # to be chosen (or the service has not said which): what this
            # install would have sent before there was a `standard`.
            asked, source = ANONYMOUS, "notice"
    if asked == OFF:
        return Resolved(OFF, source, ceiling)
    organization = organization_ceiling() if organization is None else organization
    for limit, name in ((policy.get("max"), "policy"),
                        (organization, "organization"),
                        (server.get("organization_level"), "organization"),
                        (server.get("account_level"), "account"),
                        (ceiling, "ceiling")):
        clamped = clamp(asked, limit)
        if clamped != asked:
            asked, source = clamped, name
    return Resolved(asked, source, ceiling)


def _later(until, now) -> bool:
    try:
        return bool(until) and now < float(until)
    except (TypeError, ValueError):
        return False


def notice_seen(prefs=None) -> bool:
    prefs = read_prefs() if prefs is None else prefs
    try:
        return int(prefs.get("notice_version") or 0) >= NOTICE_VERSION
    except (TypeError, ValueError):
        return False


def explicit(env=None, prefs=None) -> bool:
    """Whether a person or their environment named the level, rather than
    being told of the default."""
    prefs = read_prefs() if prefs is None else prefs
    return env_mode(env) is not None or prefs.get("mode") in MODES


# -- rules set by somebody else ------------------------------------------------


def managed_policy() -> dict:
    """An administrator's rules for this machine: `{max, feedback, markers,
    contribution}`, or {}. The file is the BioCognia library's to find and
    read (biocognia.usage_policy), so one file covers SCIMAP Pro too."""
    if os.environ.get("PLEXORA_BACKEND") == "browser":
        return {}
    try:
        from biocognia import usage_policy
    except Exception:
        return {}
    try:
        found = usage_policy.managed_policy()
    except Exception:
        return {"max": OFF}  # a policy exists and could not be read: the stricter reading
    rules = {}
    for name in ("max", *STREAMS):
        value = getattr(found, name, None)
        if value is not None:
            rules[name] = value
    return rules


def _shared_choice(prefs) -> str | None:
    """A level chosen in SCIMAP Pro after anything chosen here, or None. The
    two keep one answer between them (biocognia.usage_policy); only a choice
    that somebody made by name counts."""
    if _prefs_file is not None or not _shared_file_is_ours():
        return None
    try:
        from biocognia import usage_policy

        shared = usage_policy.read_preference()
        if shared.get("explicit") is True and shared.get("level") in MODES and \
                float(shared.get("changed_at") or 0) > float(prefs.get("chosen_at") or 0):
            return shared["level"]
    except Exception:
        pass
    return None


def share_choice(**changes) -> None:
    """Write a choice where SCIMAP Pro reads it too."""
    if _prefs_file is not None or not _shared_file_is_ours():
        return
    try:
        from biocognia import usage_policy

        usage_policy.write_preference(**changes)
    except Exception:
        debug("the choice could not be shared with SCIMAP Pro")


def _shared_file_is_ours() -> bool:
    """The suite may touch the shared file only in a folder of its own."""
    return bool(os.environ.get("BIOCOGNIA_DIR")) or "pytest" not in sys.modules


def organization_ceiling() -> str | None:
    """The level the licence certificate caps this machine at, if it does."""
    try:
        from plexora import licensing

        level = getattr(licensing.peek(), "telemetry_ceiling", None)
    except Exception:
        return None
    return level if level in MODES else None


def _stream_allowed(name, mode=None) -> bool:
    """Whether the `feedback` or `markers` stream may run: standard, its own
    switch on (the default), and no policy against it."""
    try:
        if mode is None:
            from plexora.telemetry.client import telemetry

            mode = telemetry.mode if telemetry.enabled else OFF
        return (mode == STANDARD and read_prefs().get(name) is not False
                and managed_policy().get(name) is not False)
    except Exception:
        return False


def feedback_allowed(mode=None) -> bool:
    """May `algorithm.decision` be recorded? Asked once per flush, not per
    decision (Telemetry.decision)."""
    return _stream_allowed("feedback", mode)


def marker_reports_allowed(mode=None) -> bool:
    """May names the knowledge base does not recognise be reported?"""
    return _stream_allowed("markers", mode)


# -- the settings block -------------------------------------------------------


def read_prefs() -> dict:
    """The `telemetry` block of settings.json, or {} -- never raises."""
    if _prefs_file is not None:
        try:
            import json

            block = json.loads(_prefs_file.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return dict(block) if isinstance(block, dict) else {}
    try:
        from plexora import paths

        block = paths.read_settings().get(SETTINGS_KEY)
    except Exception:
        return {}
    return dict(block) if isinstance(block, dict) else {}


def write_prefs(**changes) -> dict | None:
    """Merge `changes` into the block (None removes a key). Returns the new
    block, or None when the file could not be written. Never raises."""
    if _prefs_file is not None:
        try:
            import json

            block = read_prefs()
            for key, value in changes.items():
                if value is None:
                    block.pop(key, None)
                else:
                    block[key] = value
            _prefs_file.parent.mkdir(parents=True, exist_ok=True)
            _prefs_file.write_text(json.dumps(block, indent=1, sort_keys=True), encoding="utf-8",
                                   newline="\n")
            return block
        except Exception:
            return None
    try:
        from plexora import paths

        with paths.settings_lock():
            data = paths.read_settings()
            block = data.get(SETTINGS_KEY)
            block = dict(block) if isinstance(block, dict) else {}
            for key, value in changes.items():
                if value is None:
                    block.pop(key, None)
                else:
                    block[key] = value
            data[SETTINGS_KEY] = block
            paths.write_settings(data)
        return block
    except Exception:
        return None


def endpoint(env=None) -> str:
    """The Worker's base URL, without a trailing slash, or "" for none."""
    env = os.environ if env is None else env
    value = (env.get(ENV_ENDPOINT) or DEFAULT_ENDPOINT or "").strip()
    return value.rstrip("/")


def debug(message: str) -> None:
    """One line on stderr, only under `PLEXORA_TELEMETRY_DEBUG=1`."""
    if os.environ.get(ENV_DEBUG, "").strip() not in ("", "0"):
        try:
            print(f"plexora telemetry: {message}", file=sys.stderr)
        except Exception:
            pass


__all__ = ["ANONYMOUS", "DIAGNOSTICS", "OFF", "STANDARD", "MODES", "DEFAULT_MODE", "Resolved",
           "resolve", "clamp", "read_prefs", "write_prefs", "endpoint", "under_pytest",
           "env_mode", "do_not_track", "debug"]
