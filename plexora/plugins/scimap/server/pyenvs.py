"""Python packages a Python step names and Plexora does not have, installed for that step alone.

`site(packages)` answers the folder that holds them, making it the first time: a virtual environment of its own under
Plexora's data folder, one for each set of packages, which sees what Plexora already has, so only what is missing is
downloaded. Neither the Python Plexora runs in nor any environment of the person's is ever changed.

Only what a package index serves ready to use is installed (`--only-binary`): a name and a version, never an address,
a path or an option, and no package's own setup code runs. The folder is put on the path of the step's process
(`pyworker.py`), whose lock holds for these packages as for the step's code.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from plexora._subprocess import popen_kwargs

SECONDS = 900
MOST = 20
_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?(?:\[[A-Za-z0-9_, -]+\])?"
                   r"(?:\s*(?:==|>=|<=|~=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+(?:\s*,\s*(?:==|>=|<=|~=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+)*)?$")
_SHOWN = re.compile(r"^\s*(Collecting|Downloading|Installing)\s+(\S+)", re.I)
_lock = threading.Lock()


def named(packages) -> list:
    """The packages as they are asked for, each once; a ValueError names the one that is not a name and a version."""
    if isinstance(packages, str):
        # Commas separate names, and stay inside a version range: "numpy>=2,<3 scvelo".
        packages = re.split(r"[\s;]+|,(?=\s*[A-Za-z])", packages)
    out = []
    for one in packages or ():
        one = str(one).strip()
        if not one:
            continue
        if not _NAME.match(one):
            raise ValueError(f"{one[:60]} is not a package name. Give names as pip takes them, with a version if it matters: "
                             "scvelo or scvelo==0.3.3.")
        out.append(re.sub(r"\s+", "", one))
    out = list(dict.fromkeys(out))
    if len(out) > MOST:
        raise ValueError(f"A step installs {MOST} packages at most.")
    return out


def folder(packages) -> Path:
    from plexora import paths

    tag = f"cp{sys.version_info.major}{sys.version_info.minor}-{sys.platform}-{platform.machine().lower()}"
    asked = json.dumps([sorted(p.lower() for p in packages), os.path.realpath(sys.prefix)])
    return paths.runtimes_root() / "python" / tag / hashlib.sha256(asked.encode()).hexdigest()[:16]


def cache() -> Path:
    """Where compiled code of the steps' libraries is kept between runs."""
    from plexora import paths

    held = paths.runtimes_root() / "python" / "cache"
    held.mkdir(parents=True, exist_ok=True)
    return held


def _site(env) -> str | None:
    found = glob.glob(str(Path(env) / "lib" / "python*" / "site-packages")) + glob.glob(str(Path(env) / "Lib" / "site-packages"))
    return found[0] if found else None


def site(packages, job=None) -> str | None:
    """The folder with these packages, installed now if it is not there. None without any."""
    if not packages:
        return None
    env = folder(packages)
    with _lock:
        if not (env / "plexora.json").is_file():
            _make(env, packages, job)
    return _site(env)


def _make(env, packages, job) -> None:
    said = ", ".join(packages)
    partial = env.with_name(f"{env.name}.partial-{os.getpid()}")
    shutil.rmtree(partial, ignore_errors=True)
    partial.parent.mkdir(parents=True, exist_ok=True)
    try:
        if job is not None:
            job.say(f"Installing {said}")
        _run([sys.executable, "-m", "venv", str(partial)], job,
             lambda log: "This Python cannot make a virtual environment, so no package can be installed for a step.")
        held = _site(partial)
        # What Plexora has counts as installed.
        Path(held, "plexora.pth").write_text("\n".join(p for p in sys.path if p and os.path.isdir(p)
                                                       and Path(p).name in ("site-packages", "dist-packages")), encoding="utf-8")
        python = next(p for p in (partial / "bin" / "python", partial / "Scripts" / "python.exe") if p.exists())
        _run([str(python), "-m", "pip", "install", "--only-binary", ":all:", "--disable-pip-version-check", "--no-input",
              "--progress-bar", "off", *packages], job, lambda log: _why(log, said))
        shutil.rmtree(env, ignore_errors=True)
        (partial / "plexora.json").write_text(json.dumps({"packages": packages, "made": time.time()}), encoding="utf-8")
        partial.rename(env)
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def _why(log, said) -> str:
    text = "\n".join(log)
    if re.search(r"no matching distribution|could not find a version", text, re.I):
        if re.search(r"connection|resolve|network|timed out|SSL", text, re.I):
            return f"{said} could not be downloaded: the package index was not reached. Check the internet connection."
        asked = re.search(r"No matching distribution found for (\S+)", text, re.I)
        return (f"No ready-made {asked.group(1) if asked else said} exists for this computer and Python "
                f"{sys.version_info.major}.{sys.version_info.minor}. Check the name, or use another package.")
    last = next((line.split(":", 1)[-1].strip() for line in reversed(log) if line.strip().lower().startswith("error")), "")
    return f"{said} could not be installed" + (f": {last[:300]}" if last else ".")


def _run(argv, job, why) -> None:
    from plexora.plugins.scimap.server import runner

    env = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|SECRET|PASSWORD|LICEN[CS]E|API_KEY", k)
           and k not in ("PYTHONPATH", "PYTHONHOME", "PIP_TARGET", "PIP_PREFIX", "PIP_USER")}
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", env={**env, "PIP_NO_INPUT": "1", "PYTHONUNBUFFERED": "1"},
                               **popen_kwargs())
    log = []

    def follow():
        for line in process.stdout:
            log.append(line.rstrip())
            shown = _SHOWN.match(line)
            if shown and job is not None and shown.group(1).lower() != "installing":
                job.say(f"Installing {re.split(r'[=<>~!;(]', shown.group(2))[0][:60]}")

    reader = threading.Thread(target=follow, daemon=True)
    reader.start()
    until = time.monotonic() + SECONDS
    try:
        while process.poll() is None:
            if job is not None and job.cancel_requested:
                raise runner.Cancelled()
            if time.monotonic() > until:
                raise ValueError(f"Installing took more than {SECONDS // 60} minutes and was stopped.")
            time.sleep(0.1)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        reader.join(5)
    if process.returncode:
        raise ValueError(why(log))


def versions(held, packages) -> dict:
    """The version of each package a step names, as installed: `{name: version}`."""
    from importlib import metadata

    out = {}
    for one in packages:
        name = re.split(r"[\[=<>~!]", one)[0]
        found = next(iter(metadata.distributions(name=name, path=[held, *sys.path])), None)
        if found is not None:
            out[name] = found.version
    return out
