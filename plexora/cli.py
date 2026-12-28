"""Friendly command-line entry point for launching Plexora.

`plexora-server` remains the low-level sidecar command used by Jupyter proxy
integrations. This module backs the end-user `plexora` command: it starts the
same Waitress server, prints the URL, and opens a browser only when doing so
looks appropriate for the current environment.
"""

from __future__ import annotations

import argparse
import getpass
import os
import platform
import secrets
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import quote


HEADLESS_ENV_VARS = (
    "CI",
    "SLURM_JOB_ID",
    "PBS_JOBID",
    "LSB_JOBID",
    "SSH_CONNECTION",
    "SSH_CLIENT",
)

DEFAULT_PORT = 8000

#: Where the desktop app's server listens when it can. Not DEFAULT_PORT, so a
#: `plexora` in a terminal and the app never contend for one port; and a fixed
#: number rather than a fresh one per launch, because a WebView keeps
#: `localStorage` per origin and a new port every launch would forget every
#: view preference the page stores there. Taken, it falls back to any free one.
DESKTOP_PORT = 8420

#: Version of the one-line JSON handshake `--desktop` prints. The shell refuses
#: a ready line whose protocol it does not know, which turns a mismatched
#: runtime into a sentence instead of a window that never loads.
DESKTOP_PROTOCOL = 1

#: Same default as connect.DEFAULT_REMOTE_COMMAND, and duplicated for the same
#: reason `_clean_base_url` is: this module has to parse arguments without the
#: plexora package being importable. tests/test_cli.py pins the two together.
DEFAULT_REMOTE_COMMAND = "plexora"

#: The page `--pair` links to when it names none. connect.DEFAULT_PAIR_ORIGIN's
#: twin, for the reason above; tests/test_node_pairing.py pins the two together.
DEFAULT_PAIR_ORIGIN = "https://viewer.plexoraapp.com"

#: Set on the child of the one re-exec `python -m plexora --plugins` may need,
#: so a mistake in that logic loops zero times instead of forever.
REEXEC_ENV_VAR = "PLEXORA_CLI_REEXEC"


# A deliberate duplicate of plexora._url.clean_prefix, kept in sync by
# tests/test_url_helpers.py's parity test. This module must stay importable
# WITHOUT the plexora package: tests/test_cli.py loads it straight off disk via
# spec_from_file_location. Six lines is a cheaper price than a test harness
# that has to install the package first.
def _clean_base_url(base_url):
    if not base_url:
        return ""
    base_url = str(base_url).strip()
    if base_url == "/":
        return ""
    return "/" + base_url.strip("/")


def _spawn_flags():
    """`plexora._subprocess.popen_kwargs()`, or `{}` when this module was
    loaded without the package (see `_clean_base_url` for why it can be)."""
    try:
        from plexora._subprocess import popen_kwargs
    except ImportError:
        return {}
    return popen_kwargs()


def _public_host(host):
    return "127.0.0.1" if host in ("0.0.0.0", "::") else host


def browser_url(host, port, base_url="", datasource=None):
    path = _clean_base_url(base_url)
    if datasource:
        path = f"{path}/{quote(datasource.strip('/'), safe='')}"
    return f"http://{_public_host(host)}:{int(port)}{path or '/'}"


def with_token(url, token):
    """`url` with `token` appended to its query, or `url` itself when none."""
    if not token:
        return url
    joiner = "&" if "?" in url else "?"
    return f"{url}{joiner}token={quote(token, safe='')}"


#: Where `plexora` keeps the access token it reuses across launches, inside
#: the data root and owner-readable only (the nodes.json discipline).
SERVER_TOKEN_FILE = "server_token.json"

#: How long a browser keeps the reused token's cookie: a pinned tab survives
#: the server restarting, and a month later the printed link is needed again.
SERVER_TOKEN_COOKIE_SECONDS = 30 * 24 * 3600


def server_token(data_root):
    """This account's reusable viewer token, made on first use.

    One token across launches rather than one per launch, so a tab the user
    left open -- or pinned -- keeps working when the server restarts. The
    file is owner-only; a copy anyone else could have read is replaced, not
    trusted. Returns None when the data root cannot hold it, and the caller
    mints a token for this launch only.
    """
    import json
    import stat

    from plexora.server.models.secret_store import write_private_json

    path = Path(data_root) / SERVER_TOKEN_FILE
    try:
        info = path.stat()
        private = os.name == "nt" or not (info.st_mode & (stat.S_IRWXG | stat.S_IRWXO))
        owned = os.name == "nt" or info.st_uid == os.getuid()
        if private and owned:
            token = json.loads(path.read_text(encoding="utf-8")).get("token")
            if isinstance(token, str) and len(token) >= 16:
                return token
    except (OSError, ValueError, AttributeError):
        pass
    token = secrets.token_urlsafe(24)
    try:
        write_private_json(path, {"token": token})
    except OSError:
        return None
    return token


def should_open_browser(env=None, system=None, preference="auto"):
    """Whether the friendly CLI should open a browser.

    `preference` is one of:
    - "yes": explicit --browser
    - "no": explicit --no-browser
    - "auto": desktop when likely interactive, quiet on HPC/CI/SSH/headless
    """
    if preference == "yes":
        return True
    if preference == "no":
        return False

    env = os.environ if env is None else env
    system = platform.system() if system is None else system

    if any(env.get(name) for name in HEADLESS_ENV_VARS):
        return False
    if system in ("Windows", "Darwin"):
        return True
    return bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


def _wait_until_ready(url, timeout=30, token=None):
    """Poll until the server answers. `token` is not optional where one exists:
    a guarded server answers 403, urllib raises, and this would poll to the
    deadline and quietly never open the browser."""
    health_url = url.rstrip("/") + "/health"
    if token:
        health_url = f"{health_url}?token={quote(token)}"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1) as response:
                if response.status < 500:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _open_browser_when_ready(open_url, health_url, *, token=None,
                             wait_fn=_wait_until_ready, open_fn=webbrowser.open):
    if wait_fn(health_url, token=token):
        open_fn(open_url)


def _schedule_browser_open(open_url, health_url, token=None):
    thread = threading.Thread(
        target=_open_browser_when_ready,
        args=(open_url, health_url),
        kwargs={"token": token},
        daemon=True,
    )
    thread.start()
    return thread


def version_string():
    """The installed version, or an honest admission that there isn't one.

    A source checkout that was never `pip install`ed has no distribution
    metadata, and `--version` blowing up with PackageNotFoundError would be a
    worse answer than saying so.
    """
    try:
        from plexora.updates import current_version
    except ImportError:  # loaded without the package; see _spawn_flags
        return "unknown"
    return current_version() or "unknown (source checkout)"


# -- port selection ------------------------------------------------------


def _probe_bind(host, port):
    """Bind exactly as Waitress will and report the port, or None if taken.

    SO_REUSEADDR is set off Windows because Waitress sets it too, and the probe
    has to ask the same question the real bind will: without it, a port left in
    TIME_WAIT by a Plexora that exited seconds ago reads as busy even though
    Waitress would take it happily. On Windows that option means something else
    entirely -- it lets a second socket steal a port that is actively bound --
    so setting it there would make every probe answer "free".
    """
    host = host or "127.0.0.1"
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return None
        return sock.getsockname()[1]


def _resolve_port(host, requested, *, explicit, log=print):
    """Which port to serve on, given what the user asked for.

    The interesting case is the one nobody asks for: a second `plexora` in
    another terminal. Waitress's own failure there is an OSError traceback from
    inside serve(), after the URL has already been printed -- so the user is
    told to open a page that belongs to the FIRST server. Moving to another
    port is both recoverable and what they meant, so an unrequested 8000 gives
    way; an explicitly requested port does not, because "--port 9000" is a
    statement about something else on the network expecting 9000.

    There is a small TOCTOU window between this probe and Waitress's bind. It
    is accepted: losing that race puts us back at today's behaviour, which is
    the OSError this function exists to make rare rather than impossible.
    """
    if requested == 0:
        chosen = _probe_bind(host, 0)
        if chosen is None:
            raise SystemExit(f"Could not obtain any free port on {host}.")
        return chosen

    if _probe_bind(host, requested) is not None:
        return requested

    if explicit:
        raise SystemExit(
            f"Port {requested} on {host} is already in use.\n"
            f"Another Plexora may already be running there -- try opening "
            f"http://{_public_host(host)}:{requested}/ first.\n"
            f"Otherwise pass a different --port, or --port 0 to pick a free one."
        )

    chosen = _probe_bind(host, 0)
    if chosen is None:
        raise SystemExit(f"Could not obtain any free port on {host}.")
    log(f"Port {requested} is in use; using {chosen} instead.")
    return chosen


# -- `python -m plexora` and the one thing it cannot do late -------------


def _plugins_argument(argv):
    """The value of --plugins in `argv`, or None if it isn't there.

    Hand-scanned rather than run through build_parser(), because this has to
    answer the question BEFORE argparse could reject an unrelated argv (a
    subcommand, a typo) -- and because a parse error at this point would be
    reported from the wrong place entirely.
    """
    for index, item in enumerate(argv):
        if item == "--plugins":
            return argv[index + 1] if index + 1 < len(argv) else None
        if item.startswith("--plugins="):
            return item.split("=", 1)[1]
    return None


def bootstrap_program(plugins):
    """A `python -c` program that pins PLEXORA_PLUGINS before any import.

    The env write has to happen in a program that runs BEFORE `plexora` is in
    sys.modules, and there is no entry point that qualifies: `plexora` is
    generated as `from plexora.cli import main`, which imports the package to
    reach the submodule, and `-m plexora` imports it to find `__main__`. Both
    therefore register Blueprints before main() has seen a single argument. A
    `-c` string is the one shape that can get in front of that.

    The value is embedded as a literal rather than passed in the child's
    environment because the environment cannot carry it: `--plugins ""` is a
    deliberate core-only build, and on Windows setting a variable to "" DELETES
    it, so the child would read "unset" -- which means activate everything, the
    exact opposite. `repr` of a str is always a valid, fully escaped Python
    literal, so a plugin list cannot break out of it.
    """
    return (
        "import os, sys; "
        f"os.environ['PLEXORA_PLUGINS'] = {str(plugins)!r}; "
        "from plexora.cli import main; "
        "raise SystemExit(main())"
    )


def _relaunch(command):  # pragma: no cover - exercised through injection
    """Replace this process with `command`, or the nearest thing available.

    os.execv is the honest call on POSIX: same pid, same terminal, no orphan.
    Windows has no real exec -- the CRT emulation starts a NEW process and
    exits this one, at which point cmd.exe decides the command finished and
    prints a fresh prompt while a server is still running and still writing to
    that console. So Windows waits on a child and passes its exit code up
    instead; one extra process is a better outcome than a terminal that lies.
    """
    if os.name == "nt":
        import subprocess

        raise SystemExit(subprocess.run(command, **_spawn_flags()).returncode)
    os.execv(command[0], command)


#: Set on the process an in-app update restarts, so its first act is to wait
#: for the port the old one is still letting go of.
RESTART_ENV_VAR = "PLEXORA_UPDATE_RESTART"

#: How long a restarted server waits for its port before giving up on it.
RESTART_PORT_WAIT = 15.0


def restart_command(rest, port, *, python=None, module="plexora"):
    """argv that starts this server again after an in-app update.

    The same arguments, with two changes: the port is pinned to the one the
    page is already polling -- an unrequested 8000 that had moved to 8001 must
    not move again -- and no browser opens, since the tab that asked for the
    update is still there and reloads itself. `-m` rather than sys.argv[0],
    because the console script's shim is exactly the file pip just rewrote.
    """
    kept, skip = [], False
    for arg in rest:
        if skip:
            skip = False
            continue
        if arg in ("--port", "--browser", "--no-browser"):
            skip = arg == "--port"
            continue
        if arg.startswith("--port="):
            continue
        kept.append(arg)
    return [python or sys.executable, "-m", module, *kept,
            "--port", str(int(port)), "--no-browser"]


def restart_after_update(command, *, environ=None, relaunch=None, log=print):
    """Start the new version in place of this one. Not reached on POSIX."""
    from plexora._lifetime import cancel_backstop, flush_std as flush

    environ = os.environ if environ is None else environ
    environ[RESTART_ENV_VAR] = "1"
    # A POSIX exec never runs atexit, and those handlers are the teardown that
    # Quit exists to reach: ssh tunnels, the remote-store index, nodes.json and
    # this server's own record. Run them now, once -- `_run_exitfuncs` clears
    # the list, so Windows, which waits on the child and then exits, does not
    # run them a second time over the new server's records. The backstop timer
    # has nothing left to guard.
    import atexit

    cancel_backstop()
    try:
        atexit._run_exitfuncs()
    except Exception:
        pass
    try:
        log("Restarting Plexora to finish the update...")
    except Exception:
        pass
    flush()
    (relaunch or _relaunch)(command)
    return 0


def wait_for_port(host, port, *, timeout=RESTART_PORT_WAIT, probe=None,
                  sleep=time.sleep, clock=time.monotonic):
    """Block until `port` can be bound, or `timeout` passes. Returns bool."""
    probe = probe or _probe_bind
    deadline = clock() + timeout
    while True:
        if probe(host, port) is not None:
            return True
        if clock() >= deadline:
            return False
        sleep(0.25)


def maybe_reexec_for_plugins(argv=None, *, modules=None, environ=None, relaunch=_relaunch):
    """Re-launch once so that `--plugins` means anything at all.

    Blueprint registration happens inside the first `import plexora`, and every
    entry point has already done that import by the time main() runs -- the
    console script because it reaches `main` through `plexora.cli`, and
    `python -m plexora` because `-m` imports the package to find `__main__`.
    So writing PLEXORA_PLUGINS in main() is always too late: it lands after the
    decision it is supposed to make. `--plugins` silently did nothing from
    either command. Everything else the CLI sets (the data path, the base URL,
    the host and port) is resolved on demand or overridden on app.config
    afterwards, so this flag is the whole of the problem.

    The cure is one re-exec into a `-c` program that sets the variable first
    (`bootstrap_program`). It costs a second interpreter startup, which is why
    it is conditional: nothing happens unless `--plugins` was actually passed
    AND the environment does not already say the same thing.

    Returns False -- meaning "carry on in this process" -- when the package is
    genuinely not imported yet, for an argv without --plugins, for an
    environment that already agrees, and for the child of a re-exec that has
    already happened.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    modules = sys.modules if modules is None else modules
    environ = os.environ if environ is None else environ

    if environ.get(REEXEC_ENV_VAR):
        return False
    if "plexora" not in modules:
        return False
    requested = _plugins_argument(argv)
    if requested is None:
        return False
    if environ.get("PLEXORA_PLUGINS") == requested:
        return False

    environ[REEXEC_ENV_VAR] = "1"
    relaunch([sys.executable, "-c", bootstrap_program(requested), *argv])
    return True


# -- remote / SSH ---------------------------------------------------------


def remote_host(fqdn=None, hostname=None):
    """The name a user on their laptop should ssh to.

    getfqdn() is preferred because a bare hostname off a cluster node is rarely
    resolvable from outside, but it is not trusted blindly: on a machine with
    an unhelpful /etc/hosts it returns "localhost", which would print a tunnel
    command that connects to the user's own laptop.
    """
    fqdn = socket.getfqdn() if fqdn is None else fqdn
    if fqdn and "." in fqdn and not fqdn.lower().startswith("localhost"):
        return fqdn
    return hostname or socket.gethostname()


def scheduler_topology(env=None, hostname=None):
    """`(scheduler, node, login_host)` for the batch job we are inside.

    All three are None off a cluster. `node` is where Plexora is actually
    running and `login_host` is the only machine on the way to it that accepts
    connections from the outside world -- which is why a single -L forward is
    the wrong instruction to print here, and knowing this is what lets the CLI
    print the right one instead of a paragraph of caveats.

    `login_host` may still come back None: the variable that carries it is a
    convention, not a guarantee, and some sites submit from a host that isn't
    the one you ssh into. Callers print a placeholder rather than guessing.
    """
    env = os.environ if env is None else env
    hostname = hostname or socket.gethostname()

    if env.get("SLURM_JOB_ID"):
        return ("slurm", env.get("SLURMD_NODENAME") or hostname,
                env.get("SLURM_SUBMIT_HOST") or None)
    if env.get("PBS_JOBID"):
        return ("pbs", hostname, env.get("PBS_O_HOST") or None)
    if env.get("LSB_JOBID"):
        hosts = (env.get("LSB_HOSTS") or "").split()
        return ("lsf", hosts[0] if hosts else hostname,
                env.get("LSB_SUB_HOST") or None)
    return (None, None, None)


#: Emitted on its own line so `plexora connect --srun` can learn which compute
#: node the scheduler actually granted. Nothing else can tell it: the job is
#: submitted from the login node and the allocation is not known until the job
#: starts.
ANNOUNCE_PREFIX = "[plexora-remote]"


def remote_instructions(user, host, port, base_url="", *, login_host=None,
                        node=None, bind_node=False, token=None):
    """The lines `plexora --remote` prints, as a pure function.

    `node` is the switch between the two shapes: set means we are on a compute
    node behind a login node and the user needs two hops, unset means the host
    they ssh to is the host Plexora is on.
    """
    prefix = _clean_base_url(base_url)
    local_url = with_token(f"http://localhost:{port}{prefix or '/'}", token)
    login = login_host or "<login-host>"
    # The token rides the announce, after the port: `plexora connect` reads it
    # off the ssh pipe, and an older one, which matches only node and port,
    # still parses the line.
    announce = f"{ANNOUNCE_PREFIX} node={node or host} port={port}"
    if token:
        announce += f" token={token}"
    lines = [announce, ""]

    if node and bind_node:
        lines += [
            f"Plexora is running on compute node {node}, bound to 0.0.0.0:{port}.",
            "From your own machine, run:",
            f"  ssh -N -L {port}:{node}:{port} {user}@{login}",
            f"then open  {local_url}",
            "",
            "Note: --bind-node makes this port reachable from anywhere on the",
            "cluster's internal network for as long as Plexora runs.",
        ]
    elif node:
        lines += [
            f"Plexora is running on compute node {node}, bound to 127.0.0.1:{port}.",
            "From your own machine, run:",
            f"  ssh -N -J {user}@{login} {user}@{node} -L {port}:127.0.0.1:{port}",
            f"then open  {local_url}",
            "",
            "If your cluster refuses ssh into a compute node, restart Plexora",
            "with --bind-node for a login-node forward instead.",
        ]
    else:
        lines += [
            f"Plexora is running on {host}, bound to 127.0.0.1:{port}.",
            "From your own machine, run:",
            f"  ssh -N -L {port}:127.0.0.1:{port} {user}@{host}",
            f"then open  {local_url}",
        ]

    if node and login_host is None:
        lines += ["", f"Replace {login} with the cluster login node you ssh into "
                      "(or restart with --login-host)."]
    return lines


#: What Open OnDemand calls the proxy door that STRIPS the prefix before
#: forwarding -- the one a root-serving app like this needs. Its sibling
#: `/node/` passes the path through untouched, which is right for Jupyter (it
#: mounts under a matching base_url) and a guaranteed 404 for Plexora.
OOD_MOUNT = "/rnode"


def ood_mount(node, port):
    return f"{OOD_MOUNT}/{node}/{int(port)}"


def ood_instructions(node, port, token, base_url, datasource=None,
                     portal="<your-OnDemand-host>"):
    """The lines `plexora --ood` prints, as a pure function.

    The portal's own address is a placeholder and cannot be anything else: a
    compute node knows the cluster's name for itself, but nothing on it records
    which public hostname the OnDemand web front end is served under, and
    guessing one would print a link that fails in a way nobody could debug. The
    user has it in their address bar.
    """
    prefix = _clean_base_url(base_url) or ood_mount(node, port)
    path = f"{prefix}/{quote(datasource.strip('/'), safe='')}" if datasource else f"{prefix}/"
    return [
        f"Plexora is running on {node}, bound to 0.0.0.0:{port} so Open OnDemand "
        f"can proxy it.",
        "Open this in the browser your OnDemand session is already in:",
        f"  https://{portal}{path}?token={token}",
        "",
        f"Replace {portal} with the host the OnDemand portal itself is open at.",
        "",
        "While it runs, the port is reachable from the cluster's internal "
        "network. The token in that URL is what keeps other accounts out, so "
        "treat the link as a password.",
    ]


# -- working out where we are ---------------------------------------------
#
# `plexora.view()` in a notebook has always asked plexora/notebook_env.py which
# kind of environment it is in and produced a URL that works there. The bare
# `plexora` command never did, so the same user in the same JupyterHub had to
# know to type `--base-url /user/me/` -- and the failure mode for not knowing
# was a printed localhost URL that is simply a lie, pointing at the laptop
# rather than the machine the server is on. Everything below wires that same
# ladder into the plain command. It only ever fills in flags the user did not
# type: every one of them still wins.


#: Same list as notebook_env.REMOTE_ENV_VARS, duplicated for the same reason
#: `_clean_base_url` is -- this module has to load without the plexora package.
#: tests/test_cli.py pins the two copies together.
REMOTE_ENV_VARS = (
    "SSH_CONNECTION",
    "SSH_CLIENT",
    "SSH_TTY",
    "SLURM_JOB_ID",
    "PBS_JOBID",
    "LSB_JOBID",
)

#: Same spelling as notebook_env.PORT_PLACEHOLDER, and duplicated for the same
#: reason. `resolve_display` is asked its question before a port exists, so the
#: mount it returns carries this until one does.
PORT_PLACEHOLDER = "{port}"

#: Flags that are themselves an answer to "how will this be reached?". Any one
#: of them means the user has already decided and detection would be
#: second-guessing them.
DETECTION_OVERRIDES = (
    "--desktop",
    "--ood",
    "--remote",
    "-r",
    "--bind-node",
    "--base-url",
    "--host",
    "--login-host",
)

DETECTION_LABELS = {
    "ood": "an Open OnDemand session",
    "proxy": "a Jupyter server that can proxy this port",
    "colab": "Google Colab",
    "origin": "a configured public origin",
    "remote": "a machine reached over SSH",
}


def looks_remote(env=None):
    env = os.environ if env is None else env
    return any(env.get(name) for name in REMOTE_ENV_VARS)


def should_detect(argv, env=None, *, disabled=False):
    """Whether a bare `plexora` should work out its own environment.

    Only when nothing else has already said. The environment variable counts
    as much as the flags do: the Docker image sets `PLEXORA_HOST=0.0.0.0` and
    means it, and a container that started proxying itself under a Jupyter
    prefix because one happened to be discoverable inside it would be a
    genuinely mystifying regression.
    """
    if disabled:
        return False
    env = os.environ if env is None else env
    if env.get("PLEXORA_HOST"):
        return False
    return not any(
        str(item).split("=", 1)[0] in DETECTION_OVERRIDES for item in argv or ()
    )


def detect_environment(resolver=None, echo=print):
    """A `notebook_env.Resolved`, or None if this machine cannot say.

    Lazy and defensive on purpose. This runs on the startup path of the plain
    `plexora` command, which has to keep working on a machine with no Jupyter,
    no network, and a half-installed environment -- so every failure in here
    means "we learned nothing" and never a traceback in front of somebody who
    only wanted a local viewer.
    """
    if resolver is None:
        try:
            from plexora.notebook_env import resolve_display as resolver
        except Exception:
            return None
    try:
        return resolver(echo=echo)
    except Exception:
        return None


def apply_detection(args, resolved, *, remote_env=False):
    """Set the flags the user did not type. Returns the route's name, or None.

    Only the decisions that have to be made BEFORE a port exists are made
    here, because one of them is the bind address and the port probe needs
    that. The proxy mount names its own port, so it is finished off by
    `detected_base_url` once `_resolve_port` has answered.
    """
    kind = getattr(resolved, "kind", None)
    if kind == "ood":
        args.ood = True
        return "ood"
    if kind in ("proxy", "explicit"):
        return "proxy"
    if kind == "origin":
        args.base_url = str(resolved.display)
        return "origin"
    if kind == "colab":
        return "colab"
    # "direct" on a machine the user ssh'd into. The URL is not wrong, it is
    # just unreachable from where they are sitting, which is what --remote
    # exists to explain.
    if remote_env:
        args.remote = True
        # Remembered, because an explicit --remote goes tokenless for an older
        # `plexora connect` and a detected one has no such caller.
        args.remote_detected = True
        return "remote"
    return None


def detected_base_url(resolved, port):
    """The proxy mount with the port that was actually taken written into it."""
    return str(resolved.server_base).replace(PORT_PLACEHOLDER, str(int(port)))


def jupyter_prefix_from_mount(mount):
    """The notebook's own base_url, back out of `<prefix>proxy/<port>`.

    rpartition rather than a split: a hub prefix may legitimately contain the
    word `proxy` (a named server called that is allowed), and only the last
    occurrence is the one we appended.
    """
    head, separator, _tail = str(mount).rpartition("proxy/")
    return head if separator else None


def ood_node_from_mount(mount):
    """The node name out of `/rnode/<host>/<port>`.

    Preferred over the scheduler's answer because it is the spelling the
    portal itself routes: OOD put that host into the notebook's prefix, and a
    node whose `$SLURMD_NODENAME` differs from it (short name versus FQDN, a
    site with two naming schemes) would produce a URL the portal cannot map.
    """
    parts = str(mount or "").strip("/").split("/")
    if len(parts) >= 2 and parts[0] == OOD_MOUNT.strip("/"):
        return parts[1]
    return None


def hub_instructions(mount, datasource=None, origin=None):
    """The lines a Jupyter-proxied `plexora` prints, as a pure function.

    The path is the whole answer and the origin deliberately is not. A hub
    sets no variable naming the address a browser reaches it at
    (JUPYTERHUB_API_URL is the internal one, routinely a different host), so
    printing a guess would send the user to a URL that fails for a reason
    nothing on this machine could explain. They have the right origin in their
    address bar already.
    """
    base = str(mount).rstrip("/")
    path = f"{base}/{quote(datasource.strip('/'), safe='')}" if datasource else f"{base}/"
    lines = [
        "This kernel is not on the machine holding your screen, so Plexora is "
        "reached through your Jupyter server rather than at localhost.",
        "",
        "Open this in the browser tab your notebook is already in:",
    ]
    if origin:
        lines.append(f"  {str(origin).rstrip('/')}{path}")
    else:
        lines += [
            f"  {path}",
            "",
            "That is a path, not a whole address: put it after the host your "
            "notebook is already open at, e.g.",
            f"  https://jupyter.your-institution.edu{path}",
        ]
    lines += [
        "",
        "This route needs jupyter-server-proxy installed in the environment "
        "running the JUPYTER SERVER -- not necessarily this kernel's. A 404 is "
        "what its absence looks like.",
    ]
    return lines


def colab_instructions():
    """Why the CLI cannot finish the job in Colab, and what does.

    Colab's proxy hands back a whole `…googleusercontent.com` origin, and the
    only way to learn it is `google.colab.kernel.proxyPort()`, which runs
    Javascript in the notebook FRONTEND and waits for an answer. A shell has no
    frontend to ask, so this is one place where the CLI genuinely cannot
    configure itself and says so instead of printing a URL that cannot work.
    """
    return [
        "This looks like Google Colab, where a server on 127.0.0.1 is not "
        "reachable from the notebook and only the frontend knows the address "
        "that is.",
        "",
        "Run this in a cell instead:",
        "  import plexora",
        "  plexora.view()",
    ]


#: Words that mean "do this instead of starting a server". Recognised only as
#: the FIRST argument, which is how anyone types them -- so a project may still
#: be called "config" as long as it is opened from the picker rather than as
#: `plexora config`.
#:
#: The cost of adding one is that a PROJECT of that name can no longer be
#: opened by the bare `plexora <name>` form -- it is still reachable from the
#: picker, and `plexora dataset show <name>` still finds it. Worth saying
#: because "dataset" and "project" are likelier project names than "config".
SUBCOMMANDS = ("where", "config", "connect", "node", "dataset", "project", "mcp", "ai",
               "telemetry", "license")


def split_command(argv):
    """`(subcommand, remaining_argv)`, or `(None, argv)` for a plain launch."""
    if argv and argv[0] in SUBCOMMANDS:
        return argv[0], list(argv[1:])
    return None, list(argv)


#: Every way a project can be described on a command line, and the help for
#: each. Kept as data because the same options appear on `project create` and
#: `project set`, and two hand-written copies of twelve flags is two copies
#: that drift. The names match `plexora.datasets.PROJECT_SPEC_KEYS` exactly,
#: dashes for underscores -- one vocabulary for the API, the CLI and a spec
#: file.
_PROJECT_OPTIONS = (
    ("--name", {"help": "What to call the project. Defaults to the image's filename."}),
    ("--segmentation", {"help": "A segmentation mask to attach."}),
    ("--data", {"help": "A feature table: CSV, Parquet, AnnData (.h5ad) or "
                        "SpatialData (.zarr)."}),
    ("--table", {"help": "Which table inside a .zarr store holds the cells. "
                         "Optional -- Plexora asks when something needs it."}),
    ("--subset", {"metavar": "COLUMN=VALUE",
                  "help": "Which image, for a table that spans several."}),
    ("--cell-id", {"help": "The column holding the cell identifier."}),
    ("--x", {"help": "The column holding the X coordinate."}),
    ("--y", {"help": "The column holding the Y coordinate."}),
    ("--z", {"help": "The column holding the Z coordinate (each cell's plane), "
                     "for a table over a z-stack."}),
    ("--sample", {"help": "The column holding the image or sample id."}),
    ("--celltype", {"help": "The column holding a phenotype or cell type."}),
    ("--markers", {"nargs": "+", "metavar": "COLUMN",
                   "help": "Columns holding marker intensities. Naming one of "
                           "the two lists is enough -- the columns left over "
                           "become the other."}),
    ("--metadata", {"nargs": "+", "metavar": "COLUMN",
                    "help": "Columns describing the cells rather than "
                            "measuring them. Naming one of the two lists is "
                            "enough -- the columns left over become the "
                            "other."}),
    ("--layer", {"help": "Which matrix to read intensities from, for AnnData."}),
    ("--log1p", {"action": "store_true", "default": None,
                 "help": "Log-transform the intensities as they are read."}),
    ("--single-image", {"action": "store_true", "default": None,
                        "help": "This table covers exactly one image."}),
    ("--row-number-ids", {"action": "store_true", "default": None,
                          "help": "Number the rows instead of reading an id column."}),
    ("--channel-names", {"nargs": "+", "metavar": "NAME",
                         "help": "One per image channel, in order."}),
    ("--image-type", {"choices": ("brightfield", "fluorescence"),
                      "help": "Override how the image is read."}),
    ("--copy", {"action": "store_true",
                "help": "Copy the files into the project directory."}),
    ("--node", {"metavar": "NAME",
                "help": "The data node the files are on, for any path that "
                        "does not say for itself. In a spec file, "
                        '{"path": ..., "node": null} keeps one file on this '
                        "machine."}),
)


def _add_project_options(parser):
    for flag, kwargs in _PROJECT_OPTIONS:
        parser.add_argument(flag, **kwargs)


def _build_dataset_parser():
    """`plexora dataset ...` -- folders for projects that belong together.

    Nested subparsers like `config`, which is the one shape argparse handles
    without the positional ambiguity documented on `build_parser`.
    """
    parser = argparse.ArgumentParser(
        prog="plexora dataset",
        description="Group projects into datasets -- a cohort, a TMA series, "
                    "one imaging run.",
    )
    subs = parser.add_subparsers(dest="dataset_command")

    create = subs.add_parser(
        "create", help="Make a dataset, registering its images if needed.")
    create.add_argument("name")
    create.add_argument("--images", nargs="+", metavar="PATH",
                        help="Images to register as projects and put in it. "
                             "An image is all a project needs.")
    create.add_argument("--from", dest="spec_file", metavar="SPEC.json",
                        help="A JSON file: {name, description, projects: [...]} "
                             "or a bare list of project specs. Command-line "
                             "arguments win over what is in it.")
    create.add_argument("--scan", nargs="+", metavar="DIR",
                        help="Folders to scan. Every image under them becomes "
                             "a project, with the segmentation mask, cell "
                             "table and channel names matched to it by name "
                             "and folder. Files that cannot be matched with "
                             "confidence are listed and left out. With --node, "
                             "folders on that data node.")
    create.add_argument("--dry-run", action="store_true",
                        help="With --scan: show what would be created and "
                             "register nothing. With --json, print it as a "
                             "spec file that --from reads, to edit and rerun.")
    create.add_argument("--description", default="")
    create.add_argument("--node", metavar="NAME",
                        help="The data node these files are on. Every path "
                             "that does not say otherwise is a path over "
                             "there, and the projects address it rather than "
                             "copying anything here.")
    create.add_argument("--exist-ok", action="store_true",
                        help="Add to the dataset if it already exists.")
    create.add_argument("--json", action="store_true",
                        help="Print the result as JSON.")

    listing = subs.add_parser("list", help="Every dataset on this machine.")
    listing.add_argument("--json", action="store_true")

    show = subs.add_parser("show", help="One dataset and what is in it.")
    show.add_argument("name")
    show.add_argument("--json", action="store_true")

    add = subs.add_parser("add", help="Put existing projects in a dataset.")
    add.add_argument("name")
    add.add_argument("projects", nargs="+")

    remove = subs.add_parser(
        "remove", help="Take projects out of a dataset. They are NOT deleted.")
    remove.add_argument("name")
    remove.add_argument("projects", nargs="+")

    rename = subs.add_parser("rename", help="Rename a dataset.")
    rename.add_argument("name")
    rename.add_argument("new_name", metavar="NEW-NAME")

    delete = subs.add_parser(
        "delete", help="Delete a dataset. The projects in it stay.")
    delete.add_argument("name")
    delete.add_argument("--yes", action="store_true",
                        help="Do not ask for confirmation.")
    return parser


def _build_project_parser():
    """`plexora project ...` -- register one project, or answer a question
    about one that already exists."""
    parser = argparse.ArgumentParser(
        prog="plexora project",
        description="Register a project from an image, and fill in what it "
                    "needs as you find out.",
        epilog="An image is the only thing a project must have. Everything "
               "else can be added later, and Plexora asks for what it needs "
               "when something needs it.",
    )
    subs = parser.add_subparsers(dest="project_command")

    create = subs.add_parser(
        "create", help="Register a project from an image, files, or a run folder.")
    # Several paths, or one. `plexora project create slide.ome.tif --data
    # cells.csv` is unchanged; `plexora project create /data/xenium/run_0042`
    # and `plexora project create slide.ome.tif slide_mask.tif cells.csv` now
    # work too, with Plexora working out what each one is. Which route a
    # command takes is decided by what the paths ARE (see `_wants_detection`),
    # not by a flag -- a flag would be a second workflow with a switch on it.
    create.add_argument("paths", nargs="+", metavar="PATH")
    _add_project_options(create)
    create.add_argument("--dataset", help="A dataset to put it in, by name. "
                                          "Made if it does not exist.")
    create.add_argument("--from", dest="spec_file", metavar="SPEC.json",
                        help="A JSON file of the same options. Command-line "
                             "arguments win over what is in it.")
    create.add_argument("--exist-ok", action="store_true",
                        help="Reuse a project already registered for this image.")
    create.add_argument("--json", action="store_true")

    show = subs.add_parser(
        "show", help="What a project has, and what is still open.")
    show.add_argument("name")
    show.add_argument("--json", action="store_true")

    export = subs.add_parser(
        "export", help="Write projects to one .plexora file: their own work, their tables, "
                       "bookmarks and figures; their images only when asked.")
    export.add_argument("names", nargs="*", metavar="NAME", help="Projects, by name or id.")
    export.add_argument("--dataset", help="Every project of this dataset (by name or id), "
                                          "with the dataset itself.")
    export.add_argument("--include", default="", metavar="PARTS",
                        help="Also carry, comma-separated: images (the images, masks and tables the "
                             "projects read), derived (files Plexora made that save rebuilding them), "
                             "approximate (with images: each 16-bit fluorescence image about 85%% "
                             "smaller, every pixel within its own noise; masks and tables stay exact). "
                             "Tables, captures and figures always go.")
    export.add_argument("-o", "--out", metavar="FILE",
                        help="Where to write it (default: <name>.plexora here).")

    bring = subs.add_parser(
        "import", help="Add the projects in a .plexora file to this computer's projects.")
    bring.add_argument("file")
    bring.add_argument("--into", metavar="LOCATION",
                       help="The location to put them in, by its id (Settings > Data lists them); "
                            "default: where new projects go.")
    how = bring.add_mutually_exclusive_group()
    how.add_argument("--keep-both", action="store_true",
                     help="A project already here is imported beside it, under the next free name.")
    how.add_argument("--replace", action="store_true",
                     help="A project already here is replaced; its state is kept in .replaced/.")
    bring.add_argument("--name", help="A name for it, if not the one it has (a file of one project).")

    settings = subs.add_parser(
        "set", help="Answer a question about a registered project.")
    settings.add_argument("name")
    _add_project_options(settings)
    settings.add_argument("--dataset", help="Move it into this dataset.")
    settings.add_argument("--from", dest="spec_file", metavar="SPEC.json")
    settings.add_argument("--json", action="store_true")
    return parser


def build_parser(command=None):
    """The parser for ONE invocation shape.

    Subcommands and the bare `plexora [datasource]` form cannot share a parser.
    An argparse subparsers action is itself a positional, so with an optional
    positional beside it argparse gives the subparsers action first refusal on
    the only argument -- `plexora tonsil` dies with "invalid choice: 'tonsil'"
    -- and when a subcommand IS matched, the trailing `datasource` action then
    runs with nothing left to consume and quietly resets it to None, throwing
    away what `plexora connect host tonsil` just parsed. Splitting on argv[0]
    in `split_command` costs three lines and has neither failure.
    """
    if command == "where":
        parser = argparse.ArgumentParser(
            prog="plexora where",
            description="Print the resolved data directory and how it was chosen.",
        )
        parser.add_argument(
            "--data-dir-only",
            action="store_true",
            help="Print only the data directory, for scripting.",
        )
        return parser

    if command == "config":
        parser = argparse.ArgumentParser(
            prog="plexora config",
            description="Show or change where Plexora keeps its data.",
        )
        config_subs = parser.add_subparsers(dest="config_command")
        config_subs.add_parser("show", help="Print the current settings file.")
        config_set = config_subs.add_parser("set", help="Change a setting.")
        config_set.add_argument(
            "key", choices=("data-dir", "shared-dirs", "mask-output",
                            "remote-cache-gb", "segment-model-dir", "compress-pyramids"))
        config_set.add_argument(
            "value",
            help="A path for data-dir; a comma-separated list for shared-dirs "
                 "(pass an empty string to clear); `beside` or `project` for "
                 "mask-output, which is where a converted segmentation mask is "
                 "written -- next to the mask it came from (the default, so a "
                 "second project and a data node reuse one conversion), or "
                 "under the project's own directory; a number of gigabytes for "
                 "remote-cache-gb, the disk the cache of images read from web "
                 "addresses may use (at least 1); a directory for "
                 "segment-model-dir, where magic select's model files are read "
                 "from and downloaded to (pass an empty string for the default); "
                 "`on` or `off` for compress-pyramids, whether the copy Plexora "
                 "makes of a large image written without a pyramid is compressed "
                 "(about 75%% smaller than an exact copy, every pixel within its noise; "
                 "on by default).",
        )
        return parser

    if command == "connect":
        return _build_connect_parser()

    if command == "node":
        return _build_node_parser()

    if command == "dataset":
        return _build_dataset_parser()

    if command == "project":
        return _build_project_parser()

    if command == "mcp":
        return _build_mcp_parser()

    if command == "ai":
        return _build_ai_parser()

    parser = argparse.ArgumentParser(
        prog="plexora",
        description="Start the Plexora local image viewer server.",
        epilog="Other commands: " + ", ".join(f"plexora {name}" for name in SUBCOMMANDS)
               + ".  Run one with --help for its own options.",
    )
    parser.add_argument(
        "datasource",
        nargs="?",
        help="Optional datasource/project name to open directly.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"plexora {version_string()}",
    )
    # Honours the same override the Docker image and run.py already use, so
    # every entry point answers to one variable.
    parser.add_argument("--host", default=os.environ.get("PLEXORA_HOST", "127.0.0.1"))
    # default=None rather than 8000 so main() can tell "the user wants 8000"
    # from "the user did not say", which is the difference between failing on a
    # busy port and quietly moving off it.
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"Port to serve on (default {DEFAULT_PORT}, or the next free one "
             f"if that is taken). Pass 0 to always pick a free port.",
    )
    parser.add_argument("--data-dir", default=None)
    parser.add_argument(
        "--data-dir-default",
        default=None,
        help="Data directory to adopt if this account has not chosen one yet. "
             "A recorded setting always wins over it. This is what "
             "`plexora connect` sends, so a saved profile cannot silently "
             "point the viewer somewhere the account's own commands do not "
             "write.",
    )
    parser.add_argument("--base-url", default=None)
    parser.add_argument(
        "--plugins",
        default=None,
        help=(
            "Comma-separated plugins to activate. Omit for all installed; pass "
            "an empty string for a core-only build."
        ),
    )
    parser.add_argument(
        "-r",
        "--remote",
        action="store_true",
        help="Serving on a machine you reached over SSH: print the exact "
             "tunnel command to run from your own computer.",
    )
    parser.add_argument(
        "--login-host",
        default=None,
        help="With --remote on a cluster, the login node to tunnel through "
             "when the scheduler does not say.",
    )
    parser.add_argument(
        "--bind-node",
        action="store_true",
        help="With --remote on a cluster, bind all interfaces so the login "
             "node can forward to this one. For sites that refuse ssh into a "
             "compute node; the port becomes visible cluster-internally.",
    )
    parser.add_argument(
        "--ood",
        action="store_true",
        help="Serving from inside an Open OnDemand session: bind all "
             "interfaces, mount under the portal's /rnode/ proxy and print a "
             "token-protected URL to open through the portal.",
    )
    parser.add_argument(
        "--no-token",
        action="store_true",
        help="Serve without the per-user access token (the URL then needs no "
             "?token=). Pages from other sites are still refused writes.",
    )
    parser.add_argument(
        "--allowed-host",
        action="append",
        default=[],
        metavar="NAME",
        help="A host name, besides localhost and IP addresses, this viewer "
             "answers to -- e.g. an /etc/hosts alias for 127.0.0.1. Repeat "
             "for each.",
    )
    parser.add_argument(
        "--also-serve",
        action="append",
        default=[],
        metavar="KIND:ID=PATH",
        help="Also run a data node beside this viewer, serving one resource, "
             "e.g. --also-serve table:cells=/scratch/cells.h5ad. Repeat for "
             "each. Started as a second process and stopped with this one; "
             "`plexora connect --also-serve` sets it up from the other end and "
             "registers it for you.",
    )
    parser.add_argument(
        "--start",
        metavar="TOOL",
        default=os.environ.get("PLEXORA_START"),
        help="Open on a tool's own page instead of Home, e.g. --start scimap "
             "for the SCIMAP Pro notebook: the last one, or a new one.",
    )
    parser.add_argument(
        "--node-port", type=int, default=8642,
        help="Port for the data node started by --also-serve.",
    )
    parser.add_argument(
        "--node-allow-origin",
        action="append",
        default=None,
        metavar="ORIGIN",
        help="A viewer origin the data node will accept browser requests "
             "from, so tiles can be fetched directly rather than relayed. "
             "Repeat for each.",
    )
    parser.add_argument(
        "--no-detect",
        action="store_true",
        help="Do not work out the environment. Plexora otherwise recognises "
             "JupyterHub, Open OnDemand, Colab and an SSH session on its own "
             "and configures the URL to match; pass this to serve plain "
             "localhost regardless.",
    )
    parser.add_argument(
        "--allow-source-writes",
        action="store_true",
        help="Let a token with admin scope (`plexora ai token create --scope admin`) "
             "write gates, QC flags and ROI columns into source files through "
             "/agent/v1/capabilities -- still only with confirm=true per call. Off by "
             "default: plain loopback and bridge calls never may.",
    )
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Run as the Plexora desktop app's server: loopback only, a "
             "per-launch token, one JSON ready line on stdout, and exit when "
             "stdin closes. Started by the app; not meant to be typed.",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Show what Plexora is doing as it loads and serves (debug messages, on "
             "stderr). PLEXORA_LOG_LEVEL=info is a quieter middle ground.",
    )
    browser_group = parser.add_mutually_exclusive_group()
    browser_group.add_argument(
        "--browser",
        action="store_true",
        help="Open the Plexora URL in a browser even if the environment looks headless.",
    )
    browser_group.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open a browser; only print the URL and serve.",
    )
    return parser


def _build_node_parser():
    """Define `plexora node`, without importing the server that runs it.

    Same split as `connect` below and for the same reason: build_parser() runs
    in a standalone-loaded cli.py, and the node app pulls in Flask, tifffile
    and the adapters.
    """
    node = argparse.ArgumentParser(
        prog="plexora node",
        description="Serve data files to a Plexora viewer running elsewhere. "
                    "A node has no viewer and no project registry of its own -- "
                    "it hands out bytes from the files it is pointed at.",
    )
    subs = node.add_subparsers(dest="node_command")
    serve = subs.add_parser(
        "serve",
        help="Serve one or more files to a Plexora viewer.",
        description="Serve one or more files to a Plexora viewer. Every "
                    "--serve names one resource as kind:id=path, where kind is "
                    "image, segmentation or table, and id is the name a project "
                    "will point at.",
    )
    serve.add_argument(
        "--serve",
        action="append",
        default=[],
        metavar="KIND:ID=PATH",
        help="A resource to serve, e.g. --serve table:cells=/data/cells.h5ad. "
             "Repeat for each one.",
    )
    serve.add_argument("--host", default=os.environ.get("PLEXORA_NODE_HOST", "127.0.0.1"),
                       help="Address to bind. 127.0.0.1 by default; pass "
                            "0.0.0.0 to accept connections from other machines.")
    serve.add_argument("--port", type=int, default=8642)
    serve.add_argument(
        "--token",
        default=os.environ.get("PLEXORA_NODE_TOKEN"),
        help="Shared secret the viewer authenticates with. One is generated "
             "and printed if you do not supply one.",
    )
    serve.add_argument("--node-id", default=None,
                       help="Stable name for this node, used in cache keys. "
                            "Generated per launch if unset.")
    serve.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        metavar="ORIGIN",
        help="A viewer origin allowed to read this node from a browser, e.g. "
             "http://127.0.0.1:8000. Repeat for each. Needed only when the "
             "browser talks to this node directly rather than through the "
             "viewer. Origins in PLEXORA_NODE_ORIGINS (separated by commas or "
             "spaces) are allowed as well.",
    )
    serve.add_argument(
        "--pair",
        nargs="?",
        const=DEFAULT_PAIR_ORIGIN,
        default=None,
        metavar="ORIGIN",
        help="Once listening, print a link that pairs this node with the "
             f"Plexora page at ORIGIN (default {DEFAULT_PAIR_ORIGIN}), and "
             "allow that origin. The token rides in the link's #fragment, "
             "which the browser never sends to a server; the link is printed "
             "here and nowhere else.",
    )
    serve.add_argument(
        "--browser-endpoint",
        default=None,
        metavar="URL",
        help="With --pair: the address the browser should use for this node, "
             "when it is not this machine's own address and port (127.0.0.1) -- a "
             "lab gateway's hostname, or the local end of a tunnel on "
             "another port.",
    )
    serve.add_argument(
        "--app",
        action="store_true",
        help="Also serve the Plexora web app at /app/, from the static build "
             "shipped with this install (when it has one). The app is public "
             "code and is served without the token; every data route still "
             "needs it.",
    )
    serve.add_argument(
        "--tls",
        choices=("self-signed",),
        default=None,
        help="Serve HTTPS with a certificate this node makes once and keeps "
             "(in the data root's node-tls folder), for a browser that opens "
             "the node at its own address -- a cloud VM the website started. "
             "The browser warns once; the certificate's SHA-256 fingerprint "
             "is printed to check the warning against.",
    )
    serve.add_argument(
        "--url-prefix",
        default=None,
        metavar="PATH",
        help="The path this node is reached under behind a reverse proxy, "
             "e.g. /rnode/<host>/<port>, for the app's redirects. Without "
             "it, an X-Forwarded-Prefix header is used, and otherwise the "
             "redirects are relative.",
    )
    serve.add_argument("--plugins", default=None,
                       help="Comma-separated plugin names whose file-side work "
                            "this node should be able to run. Defaults to every "
                            "installed plugin.")
    serve.add_argument(
        "--dynamic",
        action="store_true",
        help="Let the viewer add and remove resources while this node runs, "
             "instead of only serving what --serve names. Needed for picking "
             "files from the viewer's data forms; whoever holds the token can "
             "then read any file this account can, so use it on your own "
             "machine rather than a shared one.",
    )
    serve.add_argument(
        "--manifest",
        default=None,
        metavar="PATH",
        help="A file recording what this node ends up serving, re-read at "
             "startup so a project reopened in a later session finds its files "
             "again. Holds paths on this machine and nothing about any project.",
    )
    serve.add_argument(
        "--exit-on-stdin-close",
        action="store_true",
        help="Stop when whatever started this node closes its input. For a "
             "node launched over SSH without a terminal -- a Windows "
             "workstation, where asking for one folds the startup line this "
             "node prints -- it is what makes the node end with the "
             "connection instead of being left running and holding a port.",
    )
    serve.add_argument(
        "--relay-file",
        default=None,
        metavar="PATH",
        help="Join a room on the Plexora website's relay, as the JSON file at "
             "PATH describes (written by the page's start script, which runs "
             "this). The file is read and deleted at startup; the node then "
             "answers the page through the relay, reconnecting on its own, "
             "until the page stops it or none has been open for the file's "
             "idle_exit seconds.",
    )

    node_connect = subs.add_parser(
        "connect",
        help="Start a data node on another machine and register it here.",
        description="Run `plexora node serve` on a remote host over SSH, "
                    "forward it to this machine, and register it -- so a "
                    "project opened in the Plexora running HERE can read an "
                    "image that never leaves the cluster. Run this on your own "
                    "computer.",
    )
    node_connect.add_argument("target", help="[user@]host to ssh into.")
    node_connect.add_argument(
        "--serve",
        action="append",
        default=[],
        metavar="KIND:ID=PATH",
        help="A resource on the REMOTE host to serve, e.g. "
             "--serve image:tonsil=/scratch/tonsil.ome.tif. Repeat for each.",
    )
    node_connect.add_argument(
        "--name", default=None,
        help="What to call this node here. Defaults to the host's name.",
    )
    node_connect.add_argument(
        "--remote-command", default=None,
        help="How to invoke Plexora on the remote host. An environment "
             "prefix is enough, e.g. \"/home/you/miniconda3/envs/plexora\".",
    )
    node_connect.add_argument("-J", "--jump", default=None,
                              help="ssh -J jump host to reach the target through.")
    node_connect.add_argument("--ssh-opt", action="append", default=[],
                              metavar="KEY=VALUE", help="Extra ssh -o option.")
    node_connect.add_argument("--port", type=int, default=None,
                              help="Local port for the tunnel (default: free).")
    node_connect.add_argument("--remote-port", type=int, default=None,
                              help="Port to use on the remote host.")
    node_connect.add_argument(
        "--timeout", type=float, default=None,
        help="Seconds to wait for the node to answer. Raise it when a "
             "segmentation mask has to be converted first.",
    )
    node_connect.add_argument(
        "--install", action="store_true",
        help="Install or update Plexora on that host first: `pip install "
             "--upgrade plexora`, in the environment --remote-command names.")
    node_connect.add_argument("--plugins", default=None,
                              help="Plugins the node should be able to run.")
    node_connect.add_argument(
        "--pair", nargs="?", const=DEFAULT_PAIR_ORIGIN, default=None,
        metavar="ORIGIN",
        help="Also print a link that pairs the node with the Plexora page at "
             f"ORIGIN (default {DEFAULT_PAIR_ORIGIN}), and allow that origin "
             "on it. Put it after the host.")

    prepare = subs.add_parser(
        "prepare",
        help="Convert a label mask into something a node can serve.",
        description="Convert a label mask into a tiled, pyramidal label image. "
                    "Masks out of a segmentation pipeline are usually one "
                    "full-resolution plane, which no tile route can serve at a "
                    "zoomed-out level. This is the same conversion an import "
                    "runs, on a machine that has no viewer. `node serve` does "
                    "it for you when it has to -- run this first to get the "
                    "wait over with, to convert somewhere other than beside "
                    "the mask, or to choose outlines.",
    )
    prepare.add_argument("source", help="The mask to convert.")
    prepare.add_argument("output", nargs="?", default=None,
                         help="Where to write it. Defaults to beside the "
                              "original, under the name `node serve` looks for "
                              "-- so preparing ahead of time needs no path "
                              "here and none in the --serve that follows. Name "
                              "one when the mask's own directory is read-only.")
    prepare.add_argument(
        "--outlines",
        action="store_true",
        help="Bake cell boundaries into the file instead of serving filled "
             "labels. Rarely wanted -- the viewer derives outlines at tile-load "
             "time from a filled mask, which is faster and smaller.",
    )
    return node


def _run_node_connect(args):
    """Bring a remote data node here, and write it into this machine's registry."""
    from plexora.connect import connect_node

    def register(name, endpoint, token):
        from plexora import nodes as node_api

        node_api.register_node(name, endpoint, token=token)

    return connect_node(
        args.target,
        args.serve,
        name=args.name,
        remote_command=args.remote_command or DEFAULT_REMOTE_COMMAND,
        jump=args.jump,
        ssh_opts=args.ssh_opt,
        local_port=args.port,
        remote_port=args.remote_port,
        timeout=args.timeout,
        plugins=args.plugins,
        install=bool(getattr(args, "install", False)),
        register=register,
        pair=getattr(args, "pair", None),
    )


def _run_node(args):
    from plexora.server.node.app import NodeStartupError, prepare_mask, serve_node

    command = getattr(args, "node_command", None)
    if command == "prepare":
        try:
            prepare_mask(args.source, args.output, outline=args.outlines)
        except NodeStartupError as exc:
            raise SystemExit(str(exc))
        return 0
    if command == "connect":
        if not args.serve:
            raise SystemExit(
                "Name at least one resource to serve, e.g.\n"
                "  plexora node connect me@hpc --serve image:tonsil=/scratch/t.ome.tif")
        return _run_node_connect(args)
    if command != "serve":
        # argparse cannot make a subcommand required without also making the
        # error unreadable, so this says the one thing that is actionable.
        print("Usage: plexora node serve --serve kind:id=path [...]")
        print("       plexora node connect <host> --serve kind:id=path [...]")
        print("       plexora node prepare <mask> [<output>]")
        return 2
    plugins = None
    if args.plugins is not None:
        plugins = [name.strip() for name in args.plugins.split(",") if name.strip()]
    try:
        serve_node(
            args.serve,
            token=args.token,
            host=args.host,
            port=args.port,
            node_id=args.node_id,
            allow_origins=args.allow_origin,
            plugins=plugins,
            dynamic=args.dynamic,
            manifest=args.manifest,
            exit_on_stdin_close=args.exit_on_stdin_close,
            pair=args.pair,
            browser_endpoint=args.browser_endpoint,
            serve_app=args.app,
            url_prefix=args.url_prefix,
            tls=getattr(args, "tls", None),
            relay_file=getattr(args, "relay_file", None),
        )
    except NodeStartupError as exc:
        raise SystemExit(str(exc))
    return 0


def _build_mcp_parser():
    """Define `plexora mcp`, without importing the SDK or the agent layer.

    The same split as `node` and `connect`: build_parser() runs in a
    standalone-loaded cli.py, and the MCP SDK is an optional extra.
    """
    mcp = argparse.ArgumentParser(
        prog="plexora mcp",
        description="Plexora for external agents (Claude Code, Codex, Cursor) over the "
                    "Model Context Protocol. Needs `pip install 'plexora[ai]'`.",
    )
    subs = mcp.add_subparsers(dest="mcp_command")
    serve = subs.add_parser(
        "serve",
        help="Run the MCP server over stdio (what an agent's client launches).",
        description="Run Plexora's MCP server. The agent's client starts this over "
                    "stdio; it needs no Plexora window open, and attaches to a running "
                    "one when it can find it, so open viewers see what the agent changed.",
    )
    serve.add_argument("--server", metavar="URL",
                       help="A running Plexora server to attach to (default: found "
                            "automatically, or none).")
    serve.add_argument("--token", help="That server's access token.")
    serve.add_argument("--no-attach", action="store_true",
                       help="Never attach to a running Plexora server.")
    serve.add_argument("--transport", choices=("stdio", "http"), default="stdio",
                       help="stdio (the client launches the server; the default) or http "
                            "(streamable HTTP, for an agent on another machine; every "
                            "request needs a token from `plexora ai token create`).")
    serve.add_argument("--host", default="127.0.0.1",
                       help="With --transport http: the address to listen on (default "
                            "127.0.0.1; reach it from elsewhere through an SSH tunnel).")
    serve.add_argument("--port", type=int, default=8321,
                       help="With --transport http: the port (default 8321).")
    serve.add_argument("--path", default="/mcp",
                       help="With --transport http: the endpoint path (default /mcp).")
    serve.add_argument("--no-auth", action="store_true",
                       help="With --transport http on 127.0.0.1 only: accept requests "
                            "without a token.")
    serve.add_argument("--allowed-host", action="append", default=[], metavar="HOST",
                       help="With --transport http: also accept this Host header (a "
                            "reverse proxy's name). Repeatable.")
    serve.add_argument("--plugins", metavar="A,B",
                       help="Only these plugins' capabilities (default: every plugin).")
    serve.add_argument("--profile", default="full", metavar="NAME",
                       help="Offer only the tools one kind of work needs: gating, qc, analysis "
                            "(an analysis plugin's tools and the bridge), analysis-lite, or full (the "
                            "default, every tool). Every tool's schema is sent on every turn; a "
                            "focused profile is a much smaller prompt for a gating or QC agent.")
    serve.add_argument("--allow-source-writes", action="store_true",
                       help="Let the agent write into source files (e.g. gates into an "
                            ".h5ad's uns) -- still only with confirm=true per call.")
    serve.add_argument("--allow-destructive", action="store_true",
                       help="Let the agent delete things (e.g. ROIs) -- still only with "
                            "confirm=true per call.")
    serve.add_argument("--egress", metavar="LIST",
                       help="Extra data classes results may carry, comma-separated: "
                            "row_level, raw_pixels (default: metadata, aggregates, "
                            "rendered_pixels).")
    serve.add_argument("--data-dir", metavar="PATH",
                       help="Use this Plexora data directory instead of the usual one.")
    serve.add_argument("--origin", choices=("mcp", "bridge"), default="mcp",
                       help="How calls on this server are marked. bridge: started by another "
                            "application (SCIMAP Pro) through spatialbridge, which also passes "
                            "--bridge-nonce; it takes effect only when that nonce matches "
                            "$SPATIALBRIDGE_NONCE, and otherwise this is an ordinary (mcp) "
                            "server. Not for typing into a client config.")
    serve.add_argument("--bridge-nonce", default=None, metavar="N", help=argparse.SUPPRESS)
    _gating_limit_arguments(serve, "--gating-on-limit", "--gating-max-extensions")
    smoke = subs.add_parser("smoke", help="Check the server works against this data "
                                          "directory (read-only).")
    smoke.add_argument("--project", help="Inspect this project (default: the first).")
    smoke.add_argument("--plugins", metavar="A,B")
    smoke.add_argument("--data-dir", metavar="PATH")
    caps = subs.add_parser("capabilities", help="List every capability an agent gets.")
    caps.add_argument("--json", action="store_true")
    caps.add_argument("--plugins", metavar="A,B")
    caps.add_argument("--profile", default="full", metavar="NAME",
                      help="Only the tools this profile offers (gating, qc, analysis, "
                           "analysis-lite, full).")
    return mcp


#: Set by `plexora --allow-source-writes` and `plexora-server
#: --allow-source-writes`; read by the agent capability route.
ALLOW_SOURCE_WRITES_ENV = "PLEXORA_ALLOW_SOURCE_WRITES"


def _build_ai_parser():
    """Define `plexora ai`: connecting agent clients to Plexora."""
    ai = argparse.ArgumentParser(
        prog="plexora ai",
        description="Connect an AI coding agent (Claude Code, Codex, Cursor) to Plexora.",
    )
    subs = ai.add_subparsers(dest="ai_command")
    init = subs.add_parser("init", help="Check this install is ready for agents.")
    init.add_argument("--check", action="store_true",
                      help="Only report; change nothing (the default does nothing else "
                           "either -- setup is where files are written).")
    setup = subs.add_parser("setup", help="Register Plexora's MCP server with a client.")
    setup.add_argument("client", choices=("claude", "codex", "cursor"))
    where = setup.add_mutually_exclusive_group()
    where.add_argument("--global", dest="scope", action="store_const", const="global",
                       help="For every project on this machine (the client's user config).")
    where.add_argument("--project", dest="project_dir", metavar="DIR",
                       help="For one working directory (default: the current one).")
    setup.add_argument("--dry-run", action="store_true",
                       help="Print what would be written; write nothing.")
    setup.add_argument("--install-skills", action="store_true",
                       help="Also copy Plexora's scientific skills into the client's "
                            "skills directory, and its delegated workers into the "
                            "agents directory (Claude Code).")
    setup.add_argument("--allow-source-writes", action="store_true",
                       help="Register the server with --allow-source-writes.")
    setup.add_argument("--profile", metavar="NAME",
                       help="Register the server with only one kind of work's tools: gating or "
                            "qc (default: every tool). Every tool's schema is in the agent's "
                            "prompt on every turn; a gating-only agent needs about 40%% of them.")
    setup.add_argument("--http", metavar="URL", default=None,
                       help="Register an HTTP server at this URL (e.g. "
                            "http://127.0.0.1:8321/mcp) instead of launching one over "
                            "stdio. The token is read from $PLEXORA_MCP_TOKEN.")
    token = subs.add_parser("token", help="Tokens for the HTTP transport.")
    token_subs = token.add_subparsers(dest="token_command")
    create = token_subs.add_parser("create", help="Make a token (shown once).")
    create.add_argument("--scope", choices=("read", "write", "admin", "bridge"),
                        default="read",
                        help="read: reads only; write: also gates and regions; admin: "
                             "whatever the server allows; bridge: another application "
                             "(SCIMAP Pro) calling /agent/v1/capabilities -- write's "
                             "policy, origin bridge (default read).")
    create.add_argument("--label", default="", help="Who or what it is for.")
    create.add_argument("--expires-days", type=float, default=None,
                        help="Expire after this many days (default: never).")
    token_subs.add_parser("list", help="The tokens (never their secrets).")
    revoke = token_subs.add_parser("revoke", help="Stop accepting a token.")
    revoke.add_argument("token_id", help="The id `plexora ai token list` shows.")
    tiers = subs.add_parser("tiers", help="Which of your client's models each model tier "
                                          "runs on (routine, judgement).")
    tiers.add_argument("pairs", nargs="*", metavar="TIER=MODEL",
                       help="Set a tier's model, e.g. routine=<your client's cheaper "
                            "model>; an empty MODEL clears it.")
    models = subs.add_parser("models", help="Which model answers each AI task when an agent "
                                            "drives Plexora over MCP (your models file).")
    models.add_argument("action", nargs="?", choices=("show", "init", "path"), default="show",
                        help="show (default): each task's model and the file's problems; "
                             "init: write a starting file listing every task; path: where "
                             "the file is read from.")
    models.add_argument("--force", action="store_true",
                        help="With init: overwrite an existing file.")
    skills = subs.add_parser("skills", help="List the scientific skills, or check them.")
    skills.add_argument("--check", action="store_true",
                        help="Validate every skill against the live capabilities.")
    vocab = subs.add_parser("vocabulary", help="The markers Plexora learned: what a model or "
                                               "you said about markers the BioCognia marker "
                                               "graph does not let it gate.")
    vocab.add_argument("action", nargs="?", choices=("list", "path", "forget"), default="list",
                       help="list (default): every learned marker and who said so; path: "
                            "where the overlay is (shared with SCIMAP Pro; "
                            "BIOCOGNIA_MARKER_GRAPH moves it, e.g. to a lab's shared "
                            "folder); forget: take MARKER off, so the next session asks "
                            "about it again.")
    vocab.add_argument("marker", nargs="?", default=None, help="With forget: the marker.")
    audit = subs.add_parser("audit", help="What agents did: the audit log, or a report.")
    audit.add_argument("--since", default=None, metavar="ISO",
                       help="Only from this timestamp or date (e.g. 2026-09-26).")
    audit.add_argument("--project", dest="audit_project", default=None,
                       help="Only this project's operations.")
    audit.add_argument("--limit", type=int, default=50,
                       help="Show at most this many of the latest lines (0: all).")
    audit.add_argument("--report", default=None, metavar="PATH",
                       help="Write a session report (.md or .html) instead of printing.")
    audit.add_argument("--format", dest="audit_format", choices=("md", "html"), default=None,
                       help="Report format (default: from the file's extension).")
    audit.add_argument("--json", dest="audit_json", action="store_true",
                       help="Print the raw lines as JSON, one per line.")
    bench = subs.add_parser("bench", help="Benchmark automatic gating or QC against known "
                                          "truth.")
    bench.add_argument("bench_target", choices=("gating", "qc", "experience"),
                       help="experience: what finished gating sessions and the corrections "
                            "after them say, as ledger lines (reads, changes nothing).")
    from plexora.ai import bench as bench_module, bench_data

    bench.add_argument("--synthetic", default=None, metavar="SCENARIOS",
                       help="Comma-separated synthetic scenarios ("
                            + ", ".join(bench_data.SCENARIOS) + "; with per-cell causes: "
                            + ", ".join(bench_data.SPATIAL_SCENARIOS) + "), 'spatial' for "
                            "the ones with causes, or 'all' for the others. Built in a "
                            "temporary data directory; your projects are not touched.")
    bench.add_argument("--project", dest="bench_projects", action="append", default=None,
                       help="A project whose AnnData carries an expert's gates (repeatable).")
    bench.add_argument("--dataset", dest="bench_dataset", default=None,
                       help="Every project of a dataset.")
    bench.add_argument("--truth", default=bench_module.TRUTH_DEFAULT,
                       help="Where the expert gates are: uns:<table> (default "
                            f"{bench_module.TRUTH_DEFAULT}), json:<path>, a reference "
                            "run's gates (its accepted markers are the truth), or "
                            "csv:<path>, hand-written marker,value lines.")
    bench.add_argument("--agent", default=bench_module.AGENT_STYLES[0],
                       help="The scripted agent: " + ", ".join(bench_module.AGENT_STYLES)
                            + ":P (default " + bench_module.AGENT_STYLES[0] + ").")
    bench.add_argument("--arms", default=",".join(bench_module.ARMS),
                       help="Which arms to run (default " + ",".join(bench_module.ARMS)
                            + ").")
    bench.add_argument("--markers", default=None, help="Comma-separated markers (default all).")
    bench.add_argument("--score-session", dest="score_session", default=None, metavar="ID",
                       help="Score an existing gating session (a real agent's) against the "
                            "expert gates instead of running one.")
    bench.add_argument("--replay-session", dest="replay_session", default=None, metavar="ID",
                       help="Ask the scripted agent every packet an existing gating session "
                            "issued, and report how often the session's answers agree.")
    bench.add_argument("--rerender", action="store_true",
                       help="With --replay-session: draw each collage again from its manifest "
                            "and report whether the bytes match the stored picture.")
    bench.add_argument("--out", default=None, help="Where results.json and summary.md go.")
    bench.add_argument("--seed", type=int, default=0)
    bench.add_argument("--stability", type=int, default=None, metavar="RUNS",
                       help="With --synthetic: gate each scenario RUNS times with differently "
                            "seeded agents, then replay the first run's answers, and report "
                            "how far each marker's gate moves.")
    bench.add_argument("--variants", default="baseline",
                       help="Gating: the ablation's variants, comma-separated -- "
                            "baseline, tiles (every look drawn as the 2 x 2 multi-view "
                            "block), absence (the absence check on), check (the classifier "
                            "check on), no_classifier (no classifier layer), observed (what "
                            "the contrast check saw, used by gating: experimental); each runs "
                            "its own session (default baseline).")
    bench.add_argument("--truth-column", dest="truth_column", default=None, metavar="NAME",
                       help="With --truth csv:<path>: the header column holding the gates "
                            "(\"Human gate\"); the markers are the first column.")
    bench.add_argument("--exclude-version", dest="exclude_version", action="append",
                       default=None, metavar="TAG",
                       help="With experience: leave out decisions made on a version whose "
                            "tag contains TAG (repeatable).")
    bench.add_argument("--json", dest="bench_json", action="store_true",
                       help="With experience: print the summary as JSON.")
    _gating_limit_arguments(bench, "--on-limit", "--max-extensions")

    # Plexora's own harness: AI features with no external agent, billed to the
    # organisation's AI credits through the gateway (plexora/ai/harness).
    run = subs.add_parser("run", help="Run an AI feature inside Plexora (no external agent), "
                                      "billed to your organisation's AI credits.")
    run.add_argument("run_target", choices=("gating", "contrast", "qc"),
                     help="gating: Auto Gating of the markers; contrast: auto contrast -- how "
                          "bright each marker is drawn, no gating; qc: AutoQC of the image.")
    run.add_argument("projects", nargs="+", metavar="PROJECT",
                     help="Project(s) to gate or QC; several run in parallel (--parallel).")
    run.add_argument("--markers", default=None,
                     help="gating, contrast: comma-separated markers (default all).")
    run.add_argument("--channels", default=None,
                     help="qc: comma-separated channels (default all).")
    run.add_argument("--force", action="store_true",
                     help="gating: start even when only some markers match an image channel; "
                          "only those are gated and the rest skipped. Without it a partial "
                          "match refuses to start, and a run where no marker matches never "
                          "starts: every gate is judged on the image's pixels.")
    run.add_argument("--matrix", default=None, metavar="X|layer:NAME",
                     help="gating: the expression matrix to gate on, when nobody confirmed one "
                          "and its values do not say (the run fails and says so). With "
                          "--log1p; applied even over an earlier confirmed choice.")
    run.add_argument("--log1p", choices=("on", "off"), default=None,
                     help="gating: log1p the values as they are read: on for raw "
                          "intensities, off for values already logged. Alone, it is about X.")
    run.add_argument("--mode", choices=("apply", "propose"), default="apply")
    run.add_argument("--engine", default=None,
                     help="gating: the engine (v6 the default: v5, then the panel screen flags suspect "
                          "gates after the last marker closes).")
    run.add_argument("--capability", default="vision_judgement",
                     choices=("vision_judgement", "vision_routine"),
                     help="The model class that answers packets (default vision_judgement).")
    run.add_argument("--units-per-worker", dest="units_per_worker", type=int, default=None,
                     help="Units a worker answers before a fresh one starts (default: 1 marker; "
                          "4 QC units).")
    run.add_argument("--parallel", type=int, default=4,
                     help="With several projects: how many sessions at once (default 4).")
    run.add_argument("--parallel-markers", "--lanes", dest="parallel_markers", type=int,
                     default=None, metavar="N",
                     help="Packets of one image answered at once, by N workers on the one "
                          "session (default: the session's lanes -- gating's chosen from the "
                          "panel, QC's 8 or PLEXORA_QC_LANES; a decision still waits for every "
                          "answer it depends on). 1: one at a time.")
    run.add_argument("--resume", dest="resume_session", default=None, metavar="SESSION",
                     help="Continue a paused session instead of starting one.")
    run.add_argument("--no-quote", dest="declare_run", action="store_false",
                     help="Bill call by call instead of declaring a quoted run.")
    run.add_argument("--dev", action="store_true",
                     help="Use the gateway's dev route (internal testing accounts only; billed "
                          "at provider cost, no markup). Also BIOCOGNIA_AI_DEV=1.")
    run.add_argument("--model", default=None,
                     help="With --dev: the model to use instead of the class's own.")
    run.add_argument("--gateway", default=None, help="Gateway URL (default: the BioCognia AI gateway; "
                                                     "also BIOCOGNIA_AI_GATEWAY).")
    run.add_argument("--json", dest="run_json", action="store_true", help="Print the summary as JSON.")
    _gating_limit_arguments(run, "--on-limit", "--max-extensions")
    trace = subs.add_parser("trace", help="What the harness did: runs, calls, cache hits.")
    trace.add_argument("trace_run", nargs="?", default=None, metavar="RUN",
                       help="A run id (or prefix); default lists recent runs.")
    trace.add_argument("--cache", action="store_true", help="The run's prompt-cache report.")
    trace.add_argument("--json", dest="trace_json", action="store_true")
    chat = subs.add_parser("chat", help="Talk to Plexora AI in the terminal: it answers by calling "
                                        "Plexora's tools, billed to your organisation's AI credits.")
    chat.add_argument("--resume", default=None, metavar="ID", help="Continue a conversation.")
    chat.add_argument("--dev", action="store_true", help="Use the gateway's dev route (internal testing).")
    chat.add_argument("--model", default=None, help="With --dev: the model to use.")
    chat.add_argument("--gateway", default=None, help="Gateway URL (default: the BioCognia AI gateway).")
    credits = subs.add_parser("credits", help="Your organisation's AI credit balance and Plexora's recent usage.")
    credits.add_argument("--days", type=int, default=30)
    credits.add_argument("--dev", action="store_true")
    credits.add_argument("--gateway", default=None)
    route_bench = subs.add_parser("route-bench", help="Bench a candidate route (provider/model) for a "
                                                      "module on Plexora's reference set, through the dev "
                                                      "route, and optionally submit the evaluation.")
    route_bench.add_argument("route", metavar="PROVIDER/MODEL",
                             help="The candidate, e.g. openai/gpt-6.1-sol or orcarouter/claude-opus-5-5.")
    route_bench.add_argument("--feature", default="gating",
                             choices=("gating", "gating.marker_naming", "gating.display"),
                             help="The module, or a task with its own bench (gating.marker_naming, "
                                  "gating.display: the contrast check).")
    route_bench.add_argument("--capability", default="vision_judgement",
                             choices=("vision_judgement", "vision_routine"))
    route_bench.add_argument("--synthetic", default="easy,hard", metavar="SCENARIOS",
                             help="Comma-separated scenarios, or 'all' (default easy,hard).")
    route_bench.add_argument("--markers", default=None, help="Comma-separated markers.")
    route_bench.add_argument("--seed", type=int, default=0)
    route_bench.add_argument("--grid", type=int, default=24)
    route_bench.add_argument("--size", type=int, default=1024)
    route_bench.add_argument("--submit", action="store_true",
                             help="Record the result on the gateway (needs PLEXORA_ADMIN_TOKEN).")
    route_bench.add_argument("--gateway", default=None)
    route_bench.add_argument("--out", default=None, help="Write the evaluation JSON here.")
    naming = subs.add_parser("naming-bench", help="The marker-naming bench without the gateway: print its "
                                                  "question for any model, then score the answer.")
    naming.add_argument("--packet", action="store_true", help="Print the question (and the answer's shape).")
    naming.add_argument("--score", default=None, metavar="FILE",
                        help="Score a model's JSON answer ('-' reads it from standard input).")
    contrast = subs.add_parser("contrast-bench", help="The contrast-check bench without the gateway: "
                                                      "write its packets and pictures for any model, "
                                                      "then score the answers.")
    contrast.add_argument("--write", default=None, metavar="DIR",
                          help="Write <scene>/question.txt and its pictures under DIR.")
    contrast.add_argument("--score", default=None, metavar="DIR",
                          help="Score the <scene>/answer.json files under DIR.")
    stain = subs.add_parser("stain-bench", help="The stain-check bench on the owner's labelled images, "
                                                "without the gateway: write each channel's packet and "
                                                "picture, list the readings still due, score.")
    stain.add_argument("--write", default=None, metavar="DIR",
                       help="Write <project>/<channel>/question.txt and picture.webp under DIR (run in a "
                            "data root that holds the labelled projects).")
    stain.add_argument("--pending", default=None, metavar="DIR",
                       help="Print '<question> <answer file>' for each reading still due.")
    stain.add_argument("--score", default=None, metavar="DIR", help="Score the answers under DIR.")
    stain.add_argument("--labels", default=None, metavar="FILE",
                       help="The owner's labels (default docs/internal/bench/stain-1/labels.json).")
    visual = subs.add_parser("visual-bench", help="The visual-pass bench: synthetic scenes with painted "
                                                  "artifacts, outlined by a model over Plexora's MCP tools "
                                                  "or by the truth reader, then scored.")
    visual.add_argument("--prepare", default=None, metavar="ROOT",
                        help="Register the scenes in data root ROOT (PLEXORA_DATA_PATH).")
    visual.add_argument("--truth", default=None, metavar="ROOT", help="Run the truth reader: the ceiling.")
    visual.add_argument("--start", default=None, nargs=2, metavar=("ROOT", "SCENE"),
                        help="Start a visual-pass session on SCENE for a model; prints its id.")
    visual.add_argument("--score", default=None, metavar="ROOT", help="Score the sessions in --sessions.")
    visual.add_argument("--sessions", default=None, metavar="FILE", help="JSON {scene: session id}.")
    from plexora.vision import cli as segment_cli

    segment_cli.add_parser(subs)
    return ai


def _plugin_list(value):
    if value is None:
        return None
    return [name.strip() for name in value.split(",") if name.strip()]


def _mcp_missing():
    print("Plexora's MCP server needs the MCP SDK:  pip install 'plexora[ai]'",
          file=sys.stderr)
    return 2


#: Automatic gating's limit policy (autogate `schemas.LIMIT_POLICIES`,
#: `schemas.LIMIT_ENV`), spelled out here because this parser is built
#: without importing the plugin; a test keeps the two the same.
GATING_LIMIT_POLICIES = ("ask", "extend", "stop")
GATING_LIMIT_ENV = {"on_limit": "PLEXORA_GATING_ON_LIMIT",
                    "max_extensions": "PLEXORA_GATING_MAX_EXTENSIONS"}


def _gating_limit_arguments(parser, policy_flag, extensions_flag):
    parser.add_argument(policy_flag, dest="gating_on_limit", choices=GATING_LIMIT_POLICIES,
                        default=None,
                        help="Automatic gating, when a marker reaches its allowance of looks "
                             "while the evidence says to go on: ask (the user, in the viewer; "
                             "the default), extend (keep going without asking: for automated "
                             "runs), stop (flag it for manual review). A marker is never "
                             "accepted because it ran out.")
    parser.add_argument(extensions_flag, dest="gating_max_extensions", type=int, default=None,
                        metavar="N", help="Automatic gating: the extra allowances one marker "
                                          "may get before it is flagged for review (0-10).")


def _apply_gating_limits(args):
    """The limit flags become the session defaults of this process (and of
    anything it starts), read by the gating plugin's `SessionOptions`."""
    if getattr(args, "gating_on_limit", None):
        os.environ[GATING_LIMIT_ENV["on_limit"]] = args.gating_on_limit
    if getattr(args, "gating_max_extensions", None) is not None:
        os.environ[GATING_LIMIT_ENV["max_extensions"]] = str(args.gating_max_extensions)


def _run_mcp(args):
    command = getattr(args, "mcp_command", None)
    if getattr(args, "data_dir", None):
        os.environ["PLEXORA_DATA_PATH"] = str(Path(args.data_dir).expanduser().resolve())
    _apply_gating_limits(args)
    if command is None:
        print("Usage: plexora mcp serve [--server URL] [--allow-source-writes] ...")
        print("       plexora mcp smoke [--project NAME]")
        print("       plexora mcp capabilities [--json]")
        return 2
    try:
        from plexora.mcp import require_mcp

        require_mcp()
    except ImportError:
        return _mcp_missing()
    if command == "smoke":
        from plexora.mcp import smoke

        return smoke.run(project=args.project, names=_plugin_list(args.plugins))
    if command == "capabilities":
        import contextlib
        import json as _json

        from plexora.agent import registry

        from plexora.mcp import profiles

        profile = profiles.check(args.profile)
        with contextlib.redirect_stdout(sys.stderr):
            registry.discover(_plugin_list(args.plugins))
        described = [e for e in registry.describe()
                     if profiles.allows(profile, e["tool"], e["owner"])]
        if args.json:
            print(_json.dumps(described, indent=2, default=str))
        else:
            for entry in described:
                print(f"{entry['tool']:<32} {entry['permission']:<18} {entry['owner']}")
        return 0
    from plexora.agent.policy import Policy
    from plexora.mcp.server import serve

    policy = Policy.from_flags(
        allow_source_writes=args.allow_source_writes,
        allow_destructive=args.allow_destructive,
        egress=(args.egress or "").split(","))
    link = None
    if not args.no_attach:
        try:
            from plexora.agent.attach import find_server

            link = find_server(server=args.server, token=args.token)
        except Exception as exc:  # attaching is optional; say why and go on
            print(f"Not attached to a Plexora viewer: {exc}", file=sys.stderr)
    from plexora.agent.bridge_wire import mcp_origin

    origin = mcp_origin(getattr(args, "origin", None), getattr(args, "bridge_nonce", None))
    if getattr(args, "origin", None) == "bridge" and origin != "bridge":
        print("--origin bridge ignored: --bridge-nonce does not match $SPATIALBRIDGE_NONCE; "
              "serving as an ordinary MCP server.", file=sys.stderr)
    serve(transport=args.transport, policy=policy, link=link,
          names=_plugin_list(args.plugins), host=args.host, port=args.port,
          path=args.path, require_auth=not args.no_auth,
          allowed_hosts=tuple(args.allowed_host or ()),
          rediscover=not args.no_attach and not args.server
          and not os.environ.get("PLEXORA_SERVER_URL"), profile=args.profile, origin=origin)
    return 0


def _run_ai(args):
    command = getattr(args, "ai_command", None)
    if command is None:
        print("Usage: plexora ai init | plexora ai setup claude|codex|cursor | "
              "plexora ai skills | plexora ai tiers | plexora ai models | plexora ai audit | "
              "plexora ai token create|list|revoke | "
              "plexora ai bench gating|qc | plexora ai run gating|qc <project> | "
              "plexora ai trace | plexora ai credits | plexora ai chat | "
              "plexora ai route-bench <provider/model> | "
              "plexora ai segment install|status|remove")
        return 2
    if command == "segment":
        from plexora.vision import cli as segment_cli

        return segment_cli.segment_command(args)
    if command == "tiers":
        from plexora.ai.setup import tiers_command

        return tiers_command(getattr(args, "pairs", ()) or ())
    if command == "models":
        from plexora.ai.setup import models_command

        return models_command(args.action, force=args.force)
    if command in ("route-bench", "naming-bench", "contrast-bench", "stain-bench", "visual-bench"):
        from plexora.ai.harness import cli as harness_cli

        return getattr(harness_cli, f"{command.replace('-', '_')}_command")(args)
    if command in ("run", "trace", "credits", "chat"):
        from plexora.ai.harness import cli as harness_cli

        if command == "run":
            _apply_gating_limits(args)
        return getattr(harness_cli, f"{command}_command")(args)
    if command == "token":
        from plexora.ai.setup import token_command

        return token_command(getattr(args, "token_command", None),
                             scope=getattr(args, "scope", "read"),
                             label=getattr(args, "label", ""),
                             expires_days=getattr(args, "expires_days", None),
                             token_id=getattr(args, "token_id", None))
    if command == "bench" and args.bench_target == "experience":
        from plexora.ai import bench_experience

        return bench_experience.command(projects=args.bench_projects, out=args.out,
                                        exclude_version=tuple(args.exclude_version or ()),
                                        as_json=args.bench_json)
    if command == "bench" and args.bench_target == "qc":
        from plexora.ai import bench_qc

        scenarios = None
        if args.synthetic:
            scenarios = (list(bench_qc.SCENARIOS) if args.synthetic == "all"
                         else [s.strip() for s in args.synthetic.split(",") if s.strip()])
        from plexora.ai import bench as gating_bench

        # The --arms default is gating's; QC has arms of its own.
        given = [] if args.arms == ",".join(gating_bench.ARMS) else \
            [a.strip() for a in args.arms.split(",") if a.strip()]
        arms = tuple(a for a in given if a in bench_qc.ARMS) or bench_qc.ARMS
        agent = args.agent if args.agent.split(":", 1)[0] in bench_qc.AGENT_STYLES \
            else "oracle"
        return bench_qc.bench_command(synthetic=scenarios, agent=agent, arms=arms,
                                      out=args.out, seed=args.seed)
    if command == "bench":
        from plexora.ai import bench, bench_data

        scenarios = None
        known = tuple(bench_data.SCENARIOS) + tuple(bench_data.SPATIAL_SCENARIOS)
        if args.synthetic:
            scenarios = (list(bench_data.SCENARIOS) if args.synthetic == "all"
                         else list(bench_data.SPATIAL_SCENARIOS) if args.synthetic == "spatial"
                         else [s.strip() for s in args.synthetic.split(",") if s.strip()])
            unknown = [s for s in scenarios if s not in known]
            if unknown:
                print(f"Unknown scenarios: {', '.join(unknown)} "
                      f"(known: {', '.join(known)})", file=sys.stderr)
                return 2
        # A benchmark has nobody to ask: it keeps going unless told otherwise.
        if not getattr(args, "gating_on_limit", None):
            args.gating_on_limit = "extend"
        _apply_gating_limits(args)
        return bench.bench_command(
            synthetic=scenarios, projects=args.bench_projects, dataset=args.bench_dataset,
            truth=args.truth, agent=args.agent,
            arms=tuple(a.strip() for a in args.arms.split(",") if a.strip()),
            out=args.out, markers=_plugin_list(args.markers), seed=args.seed,
            score=args.score_session, stability=args.stability,
            replay=args.replay_session, rerender=args.rerender,
            variants=tuple(v.strip() for v in args.variants.split(",") if v.strip()),
            truth_column=args.truth_column)
    if command == "audit":
        from plexora.ai.audit import audit_command

        return audit_command(since=args.since, project=args.audit_project,
                             limit=args.limit, report=args.report, fmt=args.audit_format,
                             as_json=args.audit_json)
    from plexora.ai import setup as ai_setup

    if command == "init":
        return ai_setup.init(check=args.check)
    if command == "skills":
        return ai_setup.skills_command(check=args.check)
    if command == "vocabulary":
        return _vocabulary_command(args)
    return ai_setup.setup(args.client, scope=args.scope or "project",
                          project_dir=args.project_dir, dry_run=args.dry_run,
                          install_skills=args.install_skills,
                          allow_source_writes=args.allow_source_writes,
                          http_url=args.http, profile=args.profile)


def _vocabulary_command(args) -> int:
    """`plexora ai vocabulary`: the learned layer of the marker vocabulary."""
    from plexora.ai import vocabulary

    if args.action == "path":
        print(vocabulary.learned_path())
        return 0
    if args.action == "forget":
        if not args.marker:
            print("forget needs the marker's name.", file=sys.stderr)
            return 2
        if not vocabulary.forget(args.marker):
            print(f"{args.marker} is not a learned marker.", file=sys.stderr)
            return 1
        print(f"forgot {args.marker}: the next session asks about it again.")
        return 0
    entries = vocabulary.learned()
    if not entries:
        print(f"No learned markers yet ({vocabulary.learned_path()}).")
        return 0
    print(f"{len(entries)} learned marker(s), in {vocabulary.learned_path()}:")
    for entry in entries:
        said = entry.get("learned") or {}
        where = ", ".join(str(said[k]) for k in ("agent", "project") if said.get(k))
        print(f"  {entry['canonical']:<14} {entry.get('role') or '-':<16} "
              f"{entry.get('compartment') or '-':<20} {said.get('source', 'ai')}"
              + (f" ({where})" if where else "") + (f" {said['at']}" if said.get("at") else ""))
    return 0


def _build_connect_parser():
    """Define `plexora connect`, without importing the module that runs it.

    The flags live here and the logic lives in plexora/connect.py, imported
    lazily by _run_connect. That split is not tidiness: build_parser() runs in
    a standalone-loaded cli.py where `import plexora.connect` would fail, and
    argparse definitions are pure data anyway.
    """
    connect = argparse.ArgumentParser(
        prog="plexora connect",
        description="Start Plexora on a remote host, tunnel to it, and open a "
                    "browser here. Run this on your OWN computer, not on the "
                    "remote host.",
    )
    connect.add_argument(
        "target",
        help="[user@]host to ssh into, or the name of a server saved with "
             "--save (or in Settings > Remote servers).",
    )
    connect.add_argument(
        "datasource",
        nargs="?",
        help="Optional datasource/project name to open directly.",
    )
    connect.add_argument(
        "--remote-command",
        # None rather than "plexora" so a saved profile's own value can be
        # told apart from the default and is not silently overwritten by it.
        default=None,
        help="How to invoke Plexora on the remote host (default "
             f"\"{DEFAULT_REMOTE_COMMAND}\"). Use this when it is not on a "
             "non-interactive PATH. An environment prefix is enough -- "
             "\"/home/you/miniconda3/envs/plexora\" -- or give a full "
             "command, e.g. \"conda run --no-capture-output -n imaging plexora\".",
    )
    connect.add_argument(
        "--save",
        default=None,
        metavar="NAME",
        help="Remember this connection under NAME, so next time "
             "`plexora connect NAME` is the whole command. Saved servers are "
             "shared with Settings > Remote servers. No password is stored.",
    )
    connect.add_argument(
        "--srun",
        default=None,
        metavar="ARGS",
        help="Treat the target as a SLURM login node and run Plexora inside a "
             "job, e.g. --srun \"-p interactive -t 4:00:00 -c 16 --mem 128G\" "
             "-- which is what the Settings form fills in.",
    )
    connect.add_argument(
        "--bind-node",
        action="store_true",
        help="With --srun, forward from the login node instead of ssh-ing into "
             "the compute node. For sites that refuse the latter.",
    )
    connect.add_argument(
        "--forward",
        action="append",
        default=[],
        metavar="[LOCAL:]REMOTE",
        help="Forward another port from the remote host, e.g. --forward 8642 "
             "for a `plexora node serve` running beside the viewer. Repeat for "
             "each. Only needed when your BROWSER has to reach the node "
             "directly; the viewer reaches it over there without any of this.",
    )
    connect.add_argument(
        "-J",
        "--jump",
        default=None,
        help="ssh -J jump host to reach the target through.",
    )
    connect.add_argument(
        "--ssh-opt",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Extra ssh -o option; repeatable. Keys, ports and usernames are "
             "usually better placed in ~/.ssh/config.",
    )
    connect.add_argument(
        "--port", type=int, default=None,
        help="Local port to serve the tunnel on (default: a free one).",
    )
    connect.add_argument(
        "--remote-port", type=int, default=None,
        help="Port to use on the remote host (default: a free-looking high one).",
    )
    connect.add_argument(
        "--timeout", type=float, default=None,
        help="Seconds to wait for Plexora to answer (default 60, or 18000 "
             "with --srun, where the job may sit in a queue).",
    )
    connect.add_argument("--data-dir", default=None,
                         help="Plexora data directory on the remote host, "
                              "adopted if that account has not chosen one yet. "
                              "An account that has is left alone -- otherwise "
                              "the viewer reads one directory while that "
                              "account's own commands write to another.")
    connect.add_argument("--plugins", default=None,
                         help="Plugins to activate on the remote host.")
    connect.add_argument(
        "--no-browser", action="store_true",
        help="Set up the tunnel and print the URL, but do not open a browser.",
    )
    # -- data spread across two machines ---------------------------------
    connect.add_argument(
        "--also-serve",
        action="append",
        default=[],
        metavar="KIND:ID=PATH",
        help="A file on the REMOTE host to serve as a data node beside the "
             "viewer, e.g. --also-serve table:cells=/scratch/cells.h5ad. "
             "Started, forwarded and registered automatically. Repeat for each.",
    )
    connect.add_argument(
        "--local-serve",
        action="append",
        default=[],
        metavar="KIND:ID=PATH",
        help="A file on THIS machine to serve to the remote viewer, e.g. "
             "--local-serve table:cells=~/study/cells.h5ad. For the layout "
             "where the images are on the cluster and the cell table never "
             "left your laptop. Repeat for each.",
    )
    connect.add_argument(
        "--install",
        action="store_true",
        help="Install or update Plexora on the remote host before launching "
             "it: `pip install --upgrade plexora`, in the environment "
             "--remote-command names. Off by default, because it writes to "
             "that machine. Saved with --save, and the same switch the "
             "Settings form calls \"Install or update Plexora\".",
    )
    connect.add_argument(
        "--no-local-node",
        action="store_true",
        help="Do not run a data node on this computer. One is started for "
             "every connection by default, with nothing to serve until you "
             "pick something: it is what lets the viewer's data forms offer "
             "files from HERE, which they otherwise cannot reach at all.",
    )
    connect.add_argument(
        "--node-name",
        default=None,
        help="What to call the data nodes this connection registers. Defaults "
             "to the saved server's name, or the remote host's.",
    )
    connect.add_argument(
        "--node-port", type=int, default=None,
        help="Port for the remote data node (default: a free-looking high one).",
    )
    connect.add_argument(
        "--node-allow-origin",
        action="append",
        default=[],
        metavar="ORIGIN",
        help="Another browser origin the data nodes this connection starts "
             "should answer, besides this machine's own viewer address. "
             "Repeat for each.",
    )
    connect.add_argument(
        "--pair",
        nargs="?",
        const=DEFAULT_PAIR_ORIGIN,
        default=None,
        metavar="ORIGIN",
        help="Also print a link per data node that pairs it with the Plexora "
             f"page at ORIGIN (default {DEFAULT_PAIR_ORIGIN}), and allow that "
             "origin on every node. Put it after the server name.",
    )
    return connect


def _browser_preference(args):
    if args.browser:
        return "yes"
    if args.no_browser:
        return "no"
    return "auto"


#: Options that are not part of a project spec: they say how the command
#: behaves, not what the project is.
_NOT_SPEC_KEYS = frozenset({
    "dataset_command", "project_command", "spec_file", "json", "yes",
    "name", "new_name", "projects", "images", "description",
    # The positional paths of `project create`. The SPEC key is `image` and is
    # one path; this is what was typed on the line, which may be several files
    # or a run folder. `create` turns one into the other, which is the only
    # place that knows which of the two a given invocation meant.
    "paths",
    # `exist_ok` IS a spec key, but it is a policy rather than a fact about the
    # project, and `store_true` makes its unset value False rather than None --
    # so left in it would turn every `--from` file's `"exist_ok": true` into
    # false on the strength of a flag nobody typed. `create` sets it by hand.
    "exist_ok",
})


def _spec_from_args(args, *, image=None, name=None) -> dict:
    """The project spec a `project create`/`set` invocation describes.

    Flags the user did not type are absent rather than None, because absent and
    "explicitly none" are different answers here: `--cell-id` left off leaves
    the predictor's guess standing, and the whole contract is that an answer
    given is confirmed and a guess is not.
    """
    spec = {}
    for key, value in vars(args).items():
        if key in _NOT_SPEC_KEYS or value is None:
            continue
        if value is False and key in ("copy",):
            continue
        spec[key] = value
    if image is not None:
        spec["image"] = image
    if name is not None:
        spec["name"] = name
    return spec


def _wants_detection(paths, args) -> bool:
    """Whether this `project create` should detect rather than be told.

    Several paths, or one that is a bundle -- a Xenium run, a SpatialData
    store, a Visium output. Everything else keeps the path it always took, so
    every existing invocation behaves identically: `--data`, `--segmentation`
    and the column flags are a caller SAYING what each file is, and a caller
    who has said it should not have it re-detected.
    """
    from plexora.server.utils import spatial_scene

    if len(paths) > 1:
        return True
    if getattr(args, "spec_file", None):
        return False
    if any(getattr(args, key, None) for key in ("segmentation", "data")):
        return False
    from pathlib import Path

    candidate = Path(paths[0]).expanduser()
    if not candidate.is_dir():
        return False
    return (spatial_scene.is_xenium_run(candidate)
            or spatial_scene.is_visium_run(candidate)
            or spatial_scene.is_spatialdata_store(candidate))


def _create_from_scan(api, args):
    """`plexora dataset create NAME --scan DIR...`: plan, show, register."""
    import json

    from plexora.server.models import dataset_build

    if args.images or args.spec_file:
        print("Use --scan, --images or --from, not more than one.", file=sys.stderr)
        return 2
    plan = api.plan_dataset(*args.scan, node=args.node)
    if args.dry_run:
        if args.json:
            print(json.dumps(dataset_build.spec_document(
                plan, args.name, args.description), indent=2))
        else:
            _print_plan(plan, args.name)
            print("Nothing was registered (--dry-run).")
        return 0
    specs = [spec for _id, spec in dataset_build.specs_for(plan)]
    if not specs:
        print(f"No images to register were found under {', '.join(args.scan)}.",
              file=sys.stderr)
        return 1
    dataset = api.create_dataset(args.name, projects=specs,
                                 description=args.description,
                                 exist_ok=args.exist_ok)
    dataset_build.remember_plan(dataset.id, plan, dataset.projects)
    _finish_mask_conversions(dataset.projects)
    if args.json:
        _print_json({**_dataset_wire(dataset),
                     "unassigned": [u["path"] for u in plan["unassigned"]]})
    else:
        print(f"{dataset.name}: "
              f"{len(dataset)} project{'' if len(dataset) == 1 else 's'}")
        for name in dataset.projects:
            print(f"  {name}")
        if plan["unassigned"]:
            print(f"{len(plan['unassigned'])} file(s) were not matched to an image "
                  "and were left out; see them with --dry-run.")
        _say_what_is_converting(api, dataset.projects)
    return _said_where(args, mutating=True)


#: How the dry run shows each status.
_STATUS_WORDS = {"matched": "matched", "review": "review", "missing_mask": "no mask",
                 "missing_data": "no data", "image_only": "image only",
                 "existing": "already imported", "unavailable": "file missing",
                 "checking": "checking"}


def _print_plan(plan, name):
    """The dry run's table: one row per project, then what was not placed."""
    counts = plan["counts"]
    layout = plan["conventions"].get("layout")
    print(f"{name}: {counts['projects']} project"
          f"{'' if counts['projects'] == 1 else 's'} from {', '.join(plan['roots'])}"
          + (f" ({layout})" if layout else ""))

    def cell(slot):
        if not slot:
            return "-"
        text = slot.get("rel") or slot.get("label") or ""
        if slot.get("subset"):
            text += f" [{slot['subset']['column']}={slot['subset']['value']}]"
        if slot.get("confidence") == "medium":
            text += " ?"
        return text

    rows = [("PROJECT", "IMAGE", "SEGMENTATION", "DATA", "STATUS")]
    for project in plan["projects"]:
        rows.append((project["name"], cell(project["image"]), cell(project["mask"]),
                     cell(project["table"]),
                     _STATUS_WORDS.get(project["status"], project["status"])))
    widths = [min(max(len(row[i]) for row in rows), 48) for i in range(5)]
    for row in rows:
        print("  " + "  ".join(_fit(value, widths[i]).ljust(widths[i])
                               for i, value in enumerate(row)).rstrip())
    if plan["unassigned"]:
        print(f"Not matched ({len(plan['unassigned'])}):")
        for item in plan["unassigned"]:
            reason = "; ".join(item["reasons"][:2])
            best = item["suggestions"][0]["name"] if item["suggestions"] else None
            hint = f" (likely {best})" if best else ""
            print(f"  {item['rel']}  {item['kind']} -- {reason}{hint}")
    for warning in plan["warnings"]:
        print(f"Note: {warning}")


def _fit(text, width):
    text = str(text)
    return text if len(text) <= width else "…" + text[-(width - 1):]


def _load_spec_file(path):
    """`--from spec.json`, as `{name, description, projects}`.

    A bare list is read as the projects, which is what a file somebody wrote by
    hand tends to be.
    """
    import json

    document = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if isinstance(document, list):
        return {"projects": document}
    if not isinstance(document, dict):
        raise ValueError(f"{path}: expected an object or a list of projects")
    return document


def _print_json(payload):
    import json

    # A dict payload carries the data directory it came from. A list one is
    # left alone: `dataset list --json` is consumed as an array, and wrapping
    # it to make room for a key would break every caller to say something
    # `plexora where --data-dir-only` already answers.
    if isinstance(payload, dict) and "dataRoot" not in payload:
        from plexora import paths

        payload = {**payload, "dataRoot": str(paths.data_root())}
    print(json.dumps(payload, indent=2, default=str))


def _said_where(args, *, mutating):
    """Name the data directory the command just used, and return 0.

    `plexora dataset create` used to print the dataset's name and nothing else.
    An account whose viewer had been pointed at a sibling directory by a
    connection profile therefore saw a successful create, a registry written
    where it asked, and an empty app -- with no path on either screen to
    compare. Saying it every time costs one line and removes the whole class of
    "it worked but I cannot see it".

    Nothing is printed under `--json`, where the root travels as a key instead.
    """
    from plexora import paths

    if getattr(args, "json", False):
        return 0
    if mutating:
        # Only ahead of a write. Reading from a directory that was just created
        # is already obvious from the empty listing; writing into one is the
        # signal that nothing else is going to read it.
        notice = paths.first_run_notice()
        if notice:
            print(notice)
        for line in paths.data_root_notices():
            print(line)
    print(f"in {paths.data_root()}")
    return 0


def _run_dataset(args):
    """`plexora dataset ...`. Imports the API lazily, like every runner here --
    `cli.py` is loaded off disk by the test suite and must not pull in the
    package at module level."""
    from plexora import datasets as api, paths

    command = args.dataset_command
    if command is None:
        build_parser("dataset").print_help()
        return 0

    try:
        if command == "create" and getattr(args, "scan", None):
            return _create_from_scan(api, args)
        if command == "create" and getattr(args, "dry_run", False):
            print("--dry-run goes with --scan.", file=sys.stderr)
            return 2
        if command == "create":
            document = _load_spec_file(args.spec_file) if args.spec_file else {}
            projects = list(document.get("projects") or [])
            # Argv wins: a file is a starting point, and the flag beside it is
            # what the user typed just now.
            images = list(args.images or [])
            dataset = api.create_dataset(
                args.name,
                images=images or None,
                projects=projects or None if not images else None,
                description=args.description or document.get("description", ""),
                node=args.node,
                exist_ok=args.exist_ok,
            )
            _finish_mask_conversions(dataset.projects)
            if args.json:
                _print_json(_dataset_wire(dataset))
            else:
                print(f"{dataset.name}: "
                      f"{len(dataset)} project{'' if len(dataset) == 1 else 's'}")
                for name in dataset.projects:
                    print(f"  {name}")
                _say_what_is_converting(api, dataset.projects)
            return _said_where(args, mutating=True)

        if command == "list":
            listed = api.list_datasets()
            if args.json:
                _print_json([_dataset_wire(d) for d in listed])
            elif not listed:
                print("No datasets yet. Make one with `plexora dataset create NAME`.")
            else:
                width = max(len(d.name) for d in listed)
                for dataset in listed:
                    print(f"{dataset.name:<{width}}  {len(dataset)} "
                          f"project{'' if len(dataset) == 1 else 's'}")
            return _said_where(args, mutating=False)

        if command == "show":
            dataset = api.dataset(args.name)
            if args.json:
                _print_json(_dataset_wire(dataset))
                return _said_where(args, mutating=False)
            print(dataset.name)
            if dataset.description:
                print(f"  {dataset.description}")
            for name in dataset.projects:
                summary = api.project_manifest(name)["summary"]
                flags = [summary["imageKind"]]
                if summary["segmentation"] != "missing":
                    flags.append(f"mask {summary['segmentation']}")
                if summary["table"] != "missing":
                    flags.append(f"data {summary['table']}")
                if summary["needsSetup"]:
                    flags.append("NEEDS SETUP")
                print(f"  {name}  ({', '.join(flags)})")
            return _said_where(args, mutating=False)

        if command == "add":
            dataset = api.dataset(args.name).add(*args.projects)
            print(f"{dataset.name}: {len(dataset)} "
                  f"project{'' if len(dataset) == 1 else 's'}")
            return _said_where(args, mutating=True)

        if command == "remove":
            dataset = api.dataset(args.name).remove(*args.projects)
            # Said every time, because it is the one thing a folder metaphor
            # gets wrong by default.
            print(f"Removed from {dataset.name}. The projects themselves are "
                  f"untouched.")
            return _said_where(args, mutating=True)

        if command == "rename":
            dataset = api.dataset(args.name).rename(args.new_name)
            print(f"Renamed to {dataset.name}.")
            return _said_where(args, mutating=True)

        if command == "delete":
            dataset = api.dataset(args.name)
            if not args.yes:
                held = len(dataset)
                note = (f" Its {held} project{'' if held == 1 else 's'} stay "
                        "where they are." if held else "")
                print(f"Delete dataset {dataset.name!r}?{note}")
                print("Pass --yes to confirm.")
                return 2
            dataset.delete()
            print(f"Deleted {dataset.name}. Its projects are unchanged.")
            return _said_where(args, mutating=True)
    # Ahead of DatasetCreateError, which the suite stubs as a bare RuntimeError
    # and would otherwise swallow this and report it as a create failure.
    except paths.DataRootError as exc:
        print(exc)
        return 2
    except api.DatasetCreateError as exc:
        print(str(exc))
        if exc.created:
            print(f"Registered before this: {', '.join(exc.created)}")
            # Something did land. Which directory it landed in is the next
            # question, and the one the re-run depends on.
            print(f"in {paths.data_root()}")
        return 2
    except (ValueError, KeyError) as exc:
        print(_message(exc))
        return 2

    build_parser("dataset").print_help()
    return 0


def _run_project(args):
    """`plexora project ...`."""
    from plexora import datasets as api, paths

    command = args.project_command
    if command is None:
        build_parser("project").print_help()
        return 0

    try:
        if command == "create":
            # `given`, not `paths`: the module imported above answers
            # `paths.DataRootError` in the handler below, and rebinding the
            # name here made that an AttributeError on this one path.
            given = list(args.paths)
            if _wants_detection(given, args):
                name = api.import_sample(*given, name=args.name,
                                         dataset=args.dataset, node=args.node)
            else:
                spec = _spec_from_args(args, image=given[0], name=args.name)
                if args.spec_file:
                    spec = {**_load_spec_file(args.spec_file), **spec}
                # The flag only ever turns it on: store_true cannot tell "not
                # typed" from "no", and a file's `"exist_ok": true` is an answer.
                if args.exist_ok:
                    spec["exist_ok"] = True
                name = api.project_from_spec(spec)
            _finish_mask_conversions([name])
            if args.json:
                _print_json(api.project_manifest(name))
            else:
                print(name)
                _print_manifest(api.project_manifest(name))
                _say_what_is_converting(api, [name])
            return _said_where(args, mutating=True)

        if command == "export":
            from plexora.server.models import bundles

            include = {"tables": True, "captures": True, "figures": True, "images": False, "derived": False,
                       "approximate": False}
            for part in filter(None, (item.strip().lower() for item in args.include.split(","))):
                if part not in include:
                    print(f"Unknown part to include: {part}. Choose from images, derived, approximate.")
                    return 2
                include[part] = True
            names = bundles.resolve_projects(args.names, dataset=args.dataset)
            default = bundles.file_name(names, args.dataset)
            out = Path(args.out or default)
            if out.is_dir():
                out = out / default
            result = bundles.export(names, out, include=include, dataset=None)
            print(result["path"])
            for item in result["manifest"]["left_out"]:
                print(f"  left out: {item['path']} ({item['why']})")
            return 0

        if command == "import":
            from plexora.server.models import bundles

            if args.name:
                print(bundles.import_bundle(args.file, name=args.name, into=args.into))
                return _said_where(args, mutating=True)
            manifest = bundles.read_manifest(args.file)
            force = "keep_both" if args.keep_both else "replace" if args.replace else None
            choices = {project["id"]: force for project in manifest.get("projects") or ()} if force else None
            result = bundles.apply(args.file, choices, args.into)
            for item in result["projects"]:
                refs = item.get("refs") or {}
                missing = f", {refs['missing']} image(s) to find" if refs.get("missing") else ""
                where = f" (previous state kept in {item['backup']})" if item.get("backup") else ""
                print(f"{item['target']}: {item['action'].replace('_', ' ')}{missing}{where}")
            return _said_where(args, mutating=True)

        if command == "show":
            record = api.project_manifest(args.name)
            if args.json:
                _print_json(record)
            else:
                print(record["name"])
                _print_manifest(record)
            return _said_where(args, mutating=False)

        if command == "set":
            spec = _spec_from_args(args)
            if args.spec_file:
                spec = {**_load_spec_file(args.spec_file), **spec}
            spec.pop("image", None)
            # The positional names the project. A file written for `create`
            # names it too, and passing that as a keyword beside the positional
            # was a TypeError rather than a refusal.
            spec.pop("name", None)
            record = api.configure_project(args.name, **spec)
            if spec.get("segmentation"):
                _finish_mask_conversions([args.name])
                # What the project is now the mask is drawn, not while it was
                # still converting.
                record = api.project_manifest(args.name)
            if args.json:
                _print_json(record)
            else:
                _print_manifest(record)
            return _said_where(args, mutating=True)
    except paths.DataRootError as exc:
        print(exc)
        return 2
    except (ValueError, KeyError) as exc:
        print(_message(exc))
        return 2

    build_parser("project").print_help()
    return 0


def _message(exc):
    """The sentence inside an exception, without Python's punctuation.

    `str(KeyError("no dataset named 'x'"))` is `'"no dataset named 'x'"'`
    -- repr of the argument, and repr switches to double quotes when the text
    contains a single one. A user reading a terminal should see the sentence.
    """
    return str(exc.args[0]) if exc.args else str(exc)


def _finish_mask_conversions(names):
    """Wait for the mask conversions this command started, before it exits.

    A local mask is converted on a daemon thread after registration returns,
    which suits the viewer -- its server outlives the job -- but a command
    ends the moment it returns, and the job dies with it: the project's mask
    is then pending until something opens the project again. Only jobs
    running in this process: a mask at a web address is converted when its
    sample is first opened, and one on a node by the node.

    Said on stderr, so `--json` stays a payload other programs parse.
    """
    from plexora import _work
    from plexora.server.models import data_model

    for name in names:
        record = data_model._segmentation_jobs.get(name)
        if not record or record.get("status") != "pending":
            continue
        print(f"Converting {name}'s segmentation mask...", file=sys.stderr)
        while record and record.get("status") == "pending":
            _work.wait(0.25)
            record = data_model._segmentation_jobs.get(name)
        if record and record.get("status") == "error":
            print(f"Could not convert {name}'s segmentation mask: "
                  f"{record.get('error')}", file=sys.stderr)


def _say_what_is_converting(api, names):
    """Name anything a node is still preparing for these projects.

    A mask on a node has to be turned into a label pyramid before a tile can
    be served, and that happens after registration returns -- the project is
    valid and openable while it runs. Said here because a command line has no
    progress bar: the viewer shows one, and somebody who was not told to look
    sees an empty layer and assumes the import failed.

    Human output only. The JSON is a payload other programs parse, and a line
    about work in flight is not part of what was registered.

    A conversion that has already FAILED is said too, with the node's reason.
    The project is registered either way, but its mask cannot be drawn until
    whatever the node names is fixed -- and silence here is how a mask in a
    directory this account could not write went unnoticed until it drew wrong.
    """
    for row in api.pending_conversions(names):
        count = row["count"]
        what = row["kind"] + ("" if count == 1 else "s")
        print(f"{count} {what} {'is' if count == 1 else 'are'} converting on "
              f"{row['node']}; the viewer shows progress.")
    for row in api.failed_conversions(names):
        print(f"Could not prepare {row['kind']} {row['id']!r} on {row['node']}: "
              f"{row['error']}")
        print("  Opening the project in the viewer tries again; until then "
              "the unconverted mask is drawn, more slowly.")
    for row in api.conversion_warnings(names):
        print(f"Note: {row['warning']}")


def _print_manifest(record):
    """One line per question: what it is, where it stands, and the answer.

    Everything, not just what is missing: "which column is the cell id, and did
    anybody actually say so" is the question this command exists to answer, and
    a listing that showed only the gaps could not tell a confirmed answer from
    a guess that happens to be right.
    """
    from plexora.server.models import manifest as manifest_model

    width = max(len(key) for key in manifest_model.KEYS)
    for key, state in record["manifest"].items():
        if state["status"] == manifest_model.NOT_APPLICABLE:
            continue
        value = state["value"]
        if isinstance(value, dict):
            value = value.get("src") or ""
        note = "" if state["status"] != manifest_model.PRESENT else " (confirmed)"
        shown = f"  {value}" if value else ""
        print(f"  {key:<{width}}  {state['status']}{note}{shown}")


def _dataset_wire(dataset):
    return {"id": dataset.id, "name": dataset.name,
            "description": dataset.description, "createdAt": dataset.created_at,
            "projects": list(dataset.projects),
            "projectCount": len(dataset.projects)}


def _run_where(args):
    from plexora import paths

    if args.data_dir_only:
        print(paths.data_root())
        return 0
    for line in paths.describe():
        print(line)
    return 0


def _run_config(args):
    from plexora import paths

    if args.config_command == "set":
        settings = paths.read_settings()
        if args.key == "data-dir":
            settings["data_dir"] = str(Path(args.value).expanduser().resolve())
        elif args.key == "mask-output":
            choice = str(args.value).strip().lower()
            if choice not in paths.MASK_OUTPUT_CHOICES:
                # Refused before writing, so a typo cannot leave a settings file
                # holding a value that silently reads back as the default.
                print(f"mask-output is one of: "
                      f"{', '.join(paths.MASK_OUTPUT_CHOICES)}")
                return 2
            settings["mask_output"] = choice
        elif args.key == "remote-cache-gb":
            try:
                gigabytes = float(args.value)
            except ValueError:
                gigabytes = 0
            if gigabytes * 1024 ** 3 < paths.REMOTE_CACHE_MIN_BYTES:
                print("remote-cache-gb is a number of gigabytes, at least 1")
                return 2
            settings["remote_cache_bytes"] = int(gigabytes * 1024 ** 3)
        elif args.key == "segment-model-dir":
            raw = str(args.value).strip()
            if raw:
                settings["segment_model_dir"] = str(Path(raw).expanduser().resolve())
            else:
                settings.pop("segment_model_dir", None)
        elif args.key == "compress-pyramids":
            choice = str(args.value).strip().lower()
            if choice not in ("on", "off"):
                print("compress-pyramids is on or off")
                return 2
            settings["compress_pyramids"] = choice == "on"
        else:
            entries = [part.strip() for part in args.value.split(",")]
            settings["shared_dirs"] = [
                str(Path(part).expanduser().resolve()) for part in entries if part
            ]
        paths.write_settings(settings)
        # The resolution is cached per process, so a `set` immediately followed
        # by a read in the same process must not answer from before the write.
        paths.reset()
        print(f"Wrote {paths.settings_path()}")
        # A setting that will not be in force is worse than no setting: the
        # user has done the thing that was supposed to fix the split and the
        # split is still there, with nothing on screen to say why.
        shadow = os.environ.get(paths.ENV_DATA_PATH)
        if args.key == "data-dir" and shadow and shadow.strip():
            print(f"Note: {paths.ENV_DATA_PATH}={shadow} is set in this shell "
                  f"and overrides this setting for commands run here.")

    settings = paths.read_settings()
    if not settings:
        print(f"No settings recorded ({paths.settings_path()} does not exist).")
    else:
        print(f"{paths.settings_path()}:")
        for key, value in sorted(settings.items()):
            print(f"  {key} = {value}")
    return 0


def connect_kwargs(args, profile=None):
    """What `connect()` should run with, given the flags and a saved profile.

    A typed flag always beats the saved value. The case that decides it is the
    ordinary one: a server described once, then opened at a different project
    every day -- so `plexora connect hpc other-study` has to mean the saved
    connection with a different datasource, not a refusal to combine them.
    """
    forwards = list(args.forward or ())
    ssh_opts = list(args.ssh_opt or ())
    if profile is not None:
        forwards = forwards or list(profile.forwards)
        ssh_opts = ssh_opts or list(profile.ssh_opts)

    def saved(name, default=None):
        return getattr(profile, name, default) if profile is not None else default

    return {
        "datasource": args.datasource or saved("datasource"),
        "remote_command": (args.remote_command or saved("remote_command")
                           or DEFAULT_REMOTE_COMMAND),
        # `srun` is three-valued: None is "no scheduler", "" is "srun with the
        # site's defaults". `or` would collapse those two into one.
        "srun": args.srun if args.srun is not None else saved("srun"),
        "bind_node": bool(args.bind_node or saved("bind_node", False)),
        "jump": args.jump or saved("jump"),
        "ssh_opts": ssh_opts,
        "local_port": args.port,
        "remote_port": args.remote_port,
        "timeout": args.timeout,
        "data_dir": args.data_dir or saved("data_dir"),
        "plugins": args.plugins if args.plugins is not None else saved("plugins"),
        "browser": not args.no_browser,
        "forwards": forwards,
        "also_serve": list(args.also_serve or ()) or list(saved("serve", ())),
        "local_serve": (list(args.local_serve or ())
                        or list(saved("local_serve", ()))),
        # The saved server's own name when it has one: the nodes this session
        # registers are named from it, and so is the manifest the node on this
        # machine keeps -- which is what lets a project reopened next week find
        # its local files again.
        "node_name": (args.node_name or saved("node_name")
                      or (profile.name if profile is not None else None)),
        "node_port": args.node_port,
        # The flag can turn it off for one run; a profile saved with it off
        # stays off, as it does when the app connects with that profile.
        "local_node": (not args.no_local_node) and bool(saved("local_node", True)),
        # An opt-in either way round, so the flag does not have to beat a saved
        # value: `--install` on the command line, or a profile that was saved
        # with it on. Nothing here can turn it off for one run, which is the
        # right asymmetry -- forgetting to install is a stale Plexora, and
        # installing by surprise is a write to somebody's account.
        "install": bool(getattr(args, "install", False) or saved("install", False)),
        # Which operating system is on the far side, for a saved workstation.
        # There is no flag for it and there should not be: it is not a
        # preference, it is a fact about the machine, and the only place a fact
        # about a machine belongs is the record that describes the machine.
        # Read here so `plexora connect <workstation>` from a terminal builds
        # the same command lines the app does -- without it a Windows profile
        # silently gets POSIX quoting from this entry point alone.
        "remote_os": ((saved("workstation") or {}).get("os")
                      if profile is not None else None),
        # For this run only, never saved: both are about the browser in front
        # of somebody today, not about the server being reached.
        "allow_origin": list(getattr(args, "node_allow_origin", None) or ()) or None,
        "pair": getattr(args, "pair", None),
    }


def _saved_remote(name):
    """A saved profile of that name, or None. Never raises.

    An unrecognised name is simply a hostname -- the older spelling, still the
    only one most people use -- so "not found" is an ordinary answer rather
    than an error. A remotes.json that cannot be read is the same answer: a
    connection typed out in full must not depend on a registry file.
    """
    try:
        from plexora.server.models import remotes

        return remotes.find(str(name))
    except Exception:
        return None


def _save_remote(name, target, kwargs, profile=None):
    """Record this connection under `name`, before trying it.

    Before, not after: a first attempt that fails on the remote command is
    exactly when having the rest of it saved is worth most, because the fix is
    to change one field and press connect again.

    Starts from the profile it was connected with, or else the one already
    saved under `name`: Settings records more than the terminal has flags for
    (a preset, a files record, a workstation's account), and `extra` is
    promised to ride through a `--save` that has never heard of it.
    """
    from dataclasses import replace

    from plexora.server.models.remotes import Remote, save

    base = profile if profile is not None else _saved_remote(name)
    extra = dict(base.extra) if base is not None else {}
    # Only when there is one, so every other profile's `extra` stays the
    # empty dict it has always been. It reaches here only by having been
    # read off a saved workstation -- there is no flag for it -- so this is
    # what stops `--save` under a new name quietly producing a copy that
    # has forgotten which machine it is talking to.
    if kwargs.get("remote_os"):
        extra["workstation"] = {**(extra.get("workstation") or {}),
                                "os": kwargs["remote_os"]}
    fields = dict(
        target=target,
        remote_command=kwargs["remote_command"],
        datasource=kwargs["datasource"],
        data_dir=kwargs["data_dir"],
        plugins=kwargs["plugins"],
        srun=kwargs["srun"],
        bind_node=kwargs["bind_node"],
        jump=kwargs["jump"],
        ssh_opts=tuple(kwargs["ssh_opts"]),
        forwards=tuple(kwargs["forwards"]),
        serve=tuple(kwargs["also_serve"]),
        local_serve=tuple(kwargs["local_serve"]),
        node_name=kwargs["node_name"],
        local_node=kwargs["local_node"],
        install=kwargs["install"],
        extra=extra,
    )
    save(replace(base, name=name, **fields) if base is not None
         else Remote(name=name, **fields))
    print(f"Saved as {name!r}. Next time: plexora connect {name}")


def _run_connect(args):
    from plexora.connect import connect
    from plexora.server.models import remote_access

    # The admin's switch for local sessions (server/models/remote_access.py):
    # free unless it says a licence is needed and this install has none.
    if remote_access.needs_licence():
        print(f"{remote_access.SENTENCE} Connect this device with `plexora license activate`, "
              f"or in the app's Settings › Licence.", file=sys.stderr)
        return 2
    profile = _saved_remote(args.target)
    target = profile.target if profile is not None else args.target
    kwargs = connect_kwargs(args, profile)
    if profile is not None:
        print(f"Using saved server {profile.name!r} ({target}).")
    if args.save:
        _save_remote(args.save, target, kwargs, profile)

    code = connect(target, **kwargs)
    if not args.save and profile is None:
        print(f"\nTip: add  --save NAME  to this command and next time "
              f"`plexora connect NAME` is all you need.")
    return code


def node_serve_argv(serve, port, allow_origin=None, python=None):
    """The command that starts the data node running beside this viewer.

    `python -m plexora` rather than the `plexora` console script: this process
    knows which interpreter it is, and a PATH that could not find `plexora`
    non-interactively is exactly the environment this is most likely to be
    started in.

    No `--token` on it. The node generates one and prints it, which keeps it
    out of `ps` on a shared login node -- the single reason the announce line
    exists at all.
    """
    argv = [python or sys.executable, "-m", "plexora", "node", "serve",
            "--host", "127.0.0.1", "--port", str(int(port))]
    for entry in serve or ():
        argv += ["--serve", entry]
    # One origin or several (`--node-allow-origin` repeats); a single string
    # is still what older callers pass.
    origins = [allow_origin] if isinstance(allow_origin, str) else allow_origin
    for origin in origins or ():
        if origin:
            argv += ["--allow-origin", origin]
    return argv


def _start_side_node(serve, port, allow_origin=None):
    """Run a data node as a child of this viewer, relaying what it says.

    Relaying matters more than it looks: this process's stdout is the far end
    of an ssh pipe when `plexora connect --also-serve` started us, and the
    node's announce line is how that end learns the node's port and token.
    Swallowing the child's output would leave the connection with a node it
    could not register.
    """
    import subprocess

    argv = node_serve_argv(serve, port, allow_origin)
    print(f"Starting a data node: {' '.join(argv)}")
    process = subprocess.Popen(
        argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, **_spawn_flags(),
    )

    def pump():
        for line in process.stdout:
            print(line.rstrip("\r\n"), flush=True)

    threading.Thread(target=pump, daemon=True).start()
    return process


def _stop_side_node(process):
    if process is None or process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=5)
    except Exception:
        try:
            process.kill()
        except Exception:
            pass


def _verify_detected_proxy(mount, port):  # pragma: no cover - needs jupyter_server
    """Warn if the notebook server will not actually proxy this port.

    Best effort and silent about everything it cannot prove -- see
    `notebook_env.verify_proxy_route`, which is where the judgement lives.
    """
    prefix = jupyter_prefix_from_mount(mount)
    if not prefix:
        return
    try:
        from plexora.notebook_env import verify_proxy_route

        verify_proxy_route(prefix, port)
    except Exception:
        pass


def _print_remote_instructions(args, port, token=None):
    """Work out this machine's place in the world and say how to reach it."""
    _scheduler, node, detected_login = scheduler_topology()
    for line in remote_instructions(
        getpass.getuser(),
        remote_host(),
        port,
        args.base_url or "",
        login_host=args.login_host or detected_login,
        node=node,
        bind_node=args.bind_node,
        token=token,
    ):
        # flush, every line: under --srun the task's stdout is a pipe rather
        # than the pty an ordinary `ssh -t` would give it, so Python block
        # -buffers it. The announce line is a few hundred bytes and the server
        # loop below never writes another, so an unflushed one sits in the
        # buffer for the life of the job -- and the waiting side, which has no
        # other way to learn the node and port, times out having been told
        # nothing.
        print(line, flush=True)
    print("", flush=True)


# -- the desktop app's server ----------------------------------------------
#
# `plexora --desktop` is what the desktop shell runs inside its embedded
# Python. Its contract with the shell is small and entirely on the three
# standard streams, so the shell needs no knowledge of Flask or Waitress:
#
#   stdout  exactly one line, JSON, printed once the socket is bound
#           (`ready_line`). Nothing else ever reaches it.
#   stderr  everything a terminal launch would have printed, plus logging.
#   stdin   held open by the shell. End-of-file means "quit", and so does the
#           shell dying, because the OS closes the pipe for it.


def ready_line(*, host, port, token, pid, version, data_root="",
               settings_path="", datasource=None, log_path=None):
    """The one line `--desktop` writes to stdout, as a string.

    Pure, so the test pins the schema without starting anything. Sorted keys
    and ASCII-only: the shell parses it with serde, and a path with a non-ASCII
    character must not depend on anybody's code page to survive the pipe.
    """
    import json

    origin = f"http://{host}:{int(port)}"
    path = "/"
    if datasource:
        path = "/" + quote(str(datasource).strip("/"), safe="")
    return json.dumps({
        "event": "ready",
        "protocol": DESKTOP_PROTOCOL,
        "url": f"{origin}{path}?token={quote(token)}",
        "origin": origin,
        "host": host,
        "port": int(port),
        "token": token,
        "pid": int(pid),
        "version": version,
        "data_root": str(data_root or ""),
        "settings_path": str(settings_path or ""),
        "log": {"stream": "stderr", "path": log_path},
        "shutdown": ["stdin", "POST /shutdown", "SIGTERM"],
    }, ensure_ascii=True, sort_keys=True)


def _set_start(app, name):
    """Make the page of the tool `name` the home page. Returns what is wrong
    with `name`, or None."""
    if not name:
        return None
    from plexora.server import plugins

    paged = sorted(p.name for p in plugins.tools(app) if p.page)
    if name not in paged:
        return (f"--start {name}: no such tool here. "
                f"{'Choose one of: ' + ', '.join(paged) + '.' if paged else 'No installed tool has a page of its own.'}")
    app.config["PLEXORA_START"] = name
    return None


def _desktop_socket(host, port):
    """A socket bound to `port`, or None if it is taken.

    Bound here and handed to Waitress, rather than letting Waitress bind,
    because Waitress sets SO_REUSEADDR and on Windows that option lets a second
    socket share a port another process is actively serving on -- two desktop
    servers on 8420, and the page talking to whichever the OS picks. Exclusive
    use on Windows, SO_REUSEADDR elsewhere (where it only means "a port in
    TIME_WAIT is free", exactly as `_probe_bind` explains). Owning the bind
    also closes the probe-then-bind race: the socket that answered "free" is
    the one that serves.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, int(port)))
    except OSError:
        sock.close()
        return None
    return sock


def _announce_channel():
    """Take the real stdout for the ready line; point fd 1 at stderr.

    At the file-descriptor level, not just `sys.stdout`: anything that writes
    to fd 1 directly -- a C extension's printf, a child process that inherits
    it -- would otherwise land in the middle of the one channel the shell
    parses. Returns a text stream on the original stdout, or the Python-level
    stream itself when the descriptors cannot be moved (a caller that replaced
    sys.stdout, as the tests do).
    """
    original = sys.stdout
    try:
        fileno = original.fileno()
        err_fileno = sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):
        sys.stdout = sys.stderr
        return original
    try:
        original.flush()
        saved = os.dup(fileno)
        os.dup2(err_fileno, fileno)
    except OSError:
        sys.stdout = sys.stderr
        return original
    sys.stdout = sys.stderr
    return os.fdopen(saved, "w", encoding="utf-8", newline="\n")


def _desktop_logging():
    """Logging to stderr (plexora/_logging.py), for every library at once.

    Warnings by default, because every line lands in a log file the user never
    reads unless something went wrong; PLEXORA_LOG_LEVEL raises it. Never on
    stdout, which carries the one JSON ready line the app waits for.
    """
    from plexora import _logging

    _logging.configure(fmt=_logging.DESKTOP_FORMAT, everything=True)


def _announce_server(app, port, *, mode, host="127.0.0.1", base_url="", detected=None):
    """Record this server where an agent's MCP process can find it
    (server/models/server_records.py), and mark the app as serving so agent
    code running inside it drives viewers in-process. Never fatal."""
    try:
        import atexit

        from plexora.server.models import server_records

        app.config["PLEXORA_SERVING"] = True
        server_records.announce(port, app.config.get("PLEXORA_AUTH_TOKEN") or None,
                                mode=mode, host=host, base_url=base_url)
        atexit.register(server_records.forget)
    except Exception:
        pass
    start_telemetry(app, mode, detected=detected)


def start_telemetry(app, mode, *, detected=None):
    """Start optional telemetry for a serving process. Never fatal, never
    blocking: it spawns its own threads, and when the mode is off (or this is
    the test suite) it does nothing at all."""
    try:
        from plexora.telemetry import telemetry

        telemetry.context["detected"] = detected or "none"
        telemetry.start(app, serve_mode=mode)
    except Exception:
        pass


def _count_subcommand(command):
    """One `source=cli` count for the subcommand name. Never fatal."""
    try:
        from plexora.telemetry import telemetry

        telemetry.ensure_library()
        telemetry.count("function.summary", "n", source="cli", fn=command)
    except Exception:
        pass


def telemetry_notice(log=print):
    """Two lines after the URL banner, the first time a terminal serves with
    the usage notice unanswered. The page asks; a line that scrolls past in a
    terminal is not an answer, so it changes nothing. Never fatal."""
    try:
        from plexora.telemetry import config, report

        status = report.status()
        if not (status.get("notice_pending") or status.get("notice_waiting")) or \
                config.read_prefs().get("notice_printed") == config.NOTICE_VERSION:
            return
        log("Plexora sends anonymous usage counts (never file, project or sample names, "
            "images or tables). The page asks about more.")
        log("See exactly what: `plexora telemetry preview`. Turn off: `plexora telemetry "
            "off` or DO_NOT_TRACK=1.")
        config.write_prefs(notice_printed=config.NOTICE_VERSION)
    except Exception:
        pass


def _run_desktop(args):
    """Serve the desktop app: loopback, tokened, tied to stdin. Returns 0."""
    try:
        from plexora._lifetime import (ensure_std_streams, flush_std,
                                       install_signal_handlers,
                                       request_shutdown, watch_stdin)
    except ImportError:  # pragma: no cover - cli.py loaded without the package
        raise SystemExit("--desktop needs the plexora package installed.")

    if args.remote or args.ood:
        print("--desktop cannot be combined with --remote or --ood: the "
              "desktop app serves this machine only.", file=sys.stderr)
        return 2

    ensure_std_streams()
    announce = _announce_channel()

    ignored = [flag for flag, given in (
        ("--host", args.host not in ("127.0.0.1", "localhost")),
        ("--browser", args.browser),
        ("--no-browser", args.no_browser),
        ("--base-url", args.base_url is not None),
    ) if given]
    if ignored:
        print(f"--desktop ignores {', '.join(ignored)}: it always serves "
              f"127.0.0.1 at / and never opens a browser.", file=sys.stderr)

    host = "127.0.0.1"
    token = secrets.token_urlsafe(16)

    if args.data_dir:
        os.environ["PLEXORA_DATA_PATH"] = str(Path(args.data_dir).expanduser())
    if getattr(args, "data_dir_default", None):
        os.environ["PLEXORA_DATA_PATH_DEFAULT"] = str(
            Path(args.data_dir_default).expanduser())
    if args.plugins is not None:
        os.environ["PLEXORA_PLUGINS"] = args.plugins
    os.environ["PLEXORA_DESKTOP"] = "1"
    os.environ["PLEXORA_AUTH_TOKEN"] = token

    _desktop_logging()

    from waitress.server import create_server
    from plexora import app, paths
    from plexora._resources import WAITRESS_LIMITS, worker_threads

    try:
        startup_notices = [line for line in [paths.first_run_notice()] if line]
        startup_notices.extend(paths.data_root_notices())
    except paths.DataRootError as exc:
        print(exc, file=sys.stderr)
        return 2

    # Documents/Plexora as the workspace both apps share, the first time this
    # account runs the desktop app on its own computer (paths.ensure_workspace
    # decides which accounts that is, and does nothing for the rest). Said
    # once, when something was made; a folder that cannot be written is
    # never a reason not to start.
    try:
        workspace = paths.ensure_workspace()
    except Exception:  # noqa: BLE001 -- see above
        workspace = None
    if workspace is not None and workspace.rule != paths.WORKSPACE_FOUND:
        startup_notices.append(f"Plexora workspace ({workspace.rule}): {workspace.path}")

    # Before the announce, so the shell's splash screen covers the slow part
    # rather than the first page view -- see data_model.prime_hot_code.
    from plexora.server.models import data_model
    data_model.prime_hot_code()

    # Overridden on app.config as well as in the environment: create_app()
    # ran during `import plexora`, before this function set either.
    app.config["PLEXORA_AUTH_TOKEN"] = token
    app.config["PLEXORA_DESKTOP"] = True
    wrong = _set_start(app, args.start)
    if wrong:
        print(wrong, file=sys.stderr)
    app.config["PLEXORA_BASE_URL"] = ""

    for line in startup_notices:
        print(line, file=sys.stderr)

    if args.port is not None:
        sock = _desktop_socket(host, args.port)
        if sock is None:
            print(f"Port {args.port} on {host} is already in use.",
                  file=sys.stderr)
            return 2
    else:
        sock = _desktop_socket(host, DESKTOP_PORT) or _desktop_socket(host, 0)
        if sock is None:
            print(f"Could not obtain any free port on {host}.", file=sys.stderr)
            return 2

    server = create_server(
        app,
        sockets=[sock],
        **WAITRESS_LIMITS,
        threads=worker_threads(),
    )
    port = sock.getsockname()[1]
    _announce_server(app, port, mode="desktop", host=host)

    try:
        settings_path = paths.settings_path()
    except Exception:
        settings_path = ""
    line = ready_line(
        host=host, port=port, token=token, pid=os.getpid(),
        version=version_string(), data_root=paths.data_root(),
        settings_path=settings_path, datasource=args.datasource,
        log_path=os.environ.get("PLEXORA_DESKTOP_LOG") or None)
    announce.write(line + "\n")
    announce.flush()
    print(f"Serving Plexora for the desktop app on {host}:{port}",
          file=sys.stderr, flush=True)
    # After the announce, so the splash is not held for it, and once the
    # window's first page has loaded: what a first project open would
    # otherwise import (data_model.warm_after_ready).
    data_model.warm_after_ready(busy=_waitress_busy(server))

    install_signal_handlers()
    watch_stdin(lambda: request_shutdown(
        "the desktop app closed its channel",
        log=lambda message: print(message, file=sys.stderr, flush=True)))

    side_node = None
    if args.also_serve:
        side_node = _start_side_node(args.also_serve, args.node_port,
                                     args.node_allow_origin)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        _stop_side_node(side_node)
        try:
            server.close()
        except Exception:
            pass
        flush_std()
    return 0


def _waitress_busy(server):
    """`() -> bool`: whether `server` (a waitress server) has a request in
    hand -- a worker thread on one, or one queued -- for
    `data_model.warm_after_ready`'s wait. None when this waitress does not
    keep those counts where 3.x does; the warm-up then starts at once."""
    dispatcher = getattr(server, "task_dispatcher", None)
    if not (hasattr(dispatcher, "active_count") and hasattr(dispatcher, "queue")):
        return None
    return lambda: dispatcher.active_count > 0 or len(dispatcher.queue) > 0


def _is_loopback(host):
    return str(host) in ("127.0.0.1", "localhost", "::1")


def _terminal_token(args, host, detected_kind, paths):
    """The token a viewer started from a terminal is guarded by, or None.

    Every launch that a person opens in their own browser gets one, so that
    another account on the same machine -- a shared workstation, a login
    node -- cannot use the port. Not given one:

    * a typed `--remote` on loopback: `plexora connect` reads only the port off
      the ready line, and a remote newer than the laptop's Plexora would
      refuse every request the older laptop made. Loopback plus the browser
      guard still apply there. A bare `plexora` over ssh, remote only by
      detection, is not `plexora connect` (which always types the flag) and
      keeps its token. `--bind-node` keeps one too: it listens on 0.0.0.0,
      where every account on the cluster's network reaches the port, so the
      token goes out on the announce line and `plexora connect` reads it there.
    * a hub's proxy or Colab: the page is framed by, or proxied through,
      another origin, where a SameSite cookie does not arrive.
    * `--no-token`.

    A token already in the environment wins -- the restart after an update,
    a launcher that chose its own.
    """
    inherited = os.environ.get("PLEXORA_AUTH_TOKEN")
    if inherited:
        return inherited
    typed_remote = (args.remote and not getattr(args, "remote_detected", False)
                    and not args.bind_node)
    if args.no_token or typed_remote or detected_kind in ("proxy", "colab"):
        return None
    if _is_loopback(host):
        try:
            token = server_token(paths.data_root())
        except Exception:
            token = None
        if token:
            return token
    # Reachable from the network: a token for this launch only, so a link
    # shared with a colleague stops working when the server does.
    return secrets.token_urlsafe(16)


def main(argv=None):
    command, rest = split_command(list(sys.argv[1:] if argv is None else argv))

    # Only for the serve invocation. `plexora connect --plugins X` also carries
    # the flag, but that one is an instruction for the REMOTE host and has
    # nothing to say about which Blueprints this process registered.
    if command is None and maybe_reexec_for_plugins(rest):
        return 0  # not reached: _relaunch replaces or supersedes this process

    if command == "telemetry":
        from plexora.paths import DataRootError

        try:
            from plexora.telemetry.cli import run as run_telemetry

            return run_telemetry(rest)
        except DataRootError as exc:
            print(exc)
            return 2
    # Before anything resolves the data root: the licence lives in the config
    # directory, and `plexora license status` must answer on an account whose
    # data root is conflicted or unwritable.
    if command == "license":
        from plexora.licensing.cli import run as run_license

        return run_license(rest)
    # Not `node`: a data node keeps no telemetry queue of its own and never
    # uploads (plexora/telemetry/node_hooks.py).
    if command is not None and command != "node":
        _count_subcommand(command)

    args = build_parser(command).parse_args(rest)
    if getattr(args, "allow_source_writes", False) and command is None:
        # Read per request by the agent capability route (agent_routes
        # `_base_policy`); an environment variable so `--desktop` and every
        # serve path below honour it without each being told.
        os.environ[ALLOW_SOURCE_WRITES_ENV] = "1"

    # Handled before anything sets PLEXORA_DATA_PATH, so `where` reports the
    # rule that a plain `plexora` would actually follow rather than one this
    # invocation just installed.
    #
    # `connect` and `node` reach the data root too -- remotes.json and
    # nodes.json both live in it -- so the refusal is caught here for all of
    # them rather than in each runner. `where` and `config` resolve nothing and
    # keep working on a conflicted account on purpose: they are the two
    # commands that can get somebody out of it.
    if command in ("where", "config", "connect", "node", "dataset", "project", "mcp", "ai"):
        from plexora.paths import DataRootError

        try:
            if command == "mcp":
                return _run_mcp(args)
            if command == "ai":
                return _run_ai(args)
            if command == "where":
                return _run_where(args)
            if command == "config":
                return _run_config(args)
            if command == "connect":
                return _run_connect(args)
            if command == "node":
                return _run_node(args)
            if command == "dataset":
                return _run_dataset(args)
            return _run_project(args)
        except DataRootError as exc:
            print(exc)
            return 2

    # The desktop app's server is its own shape: no detection, no browser, one
    # line on stdout for the shell that started it. Branched off before any of
    # the terminal launch's decisions are made, so none of them leak into it.
    if getattr(args, "desktop", False):
        return _run_desktop(args)

    # Before anything reads a flag: fill in the ones the user did not type
    # from what this machine can be seen to be. Gated so that it only ever
    # happens when nothing else has already answered the question.
    detected = None
    detected_kind = None
    if should_detect(rest, disabled=args.no_detect):
        detected = detect_environment()
        if detected is not None:
            detected_kind = apply_detection(args, detected,
                                            remote_env=looks_remote())
    if detected_kind:
        print(f"Detected {DETECTION_LABELS[detected_kind]}; configuring the "
              f"URL to match (--no-detect turns this off).")

    # They answer different questions -- --remote prints an SSH tunnel to a
    # port only you can reach, --ood publishes one the portal reaches for you
    # -- and combining them would print two contradictory sets of directions.
    if args.ood and args.remote:
        raise SystemExit(
            "--ood and --remote cannot be combined: --ood serves through the "
            "OnDemand portal, --remote through an SSH tunnel. Pick one."
        )

    # --bind-node is the whole point of the flag: the login node cannot forward
    # to a port that only listens on the compute node's loopback. --ood needs
    # the same thing for the same reason -- the portal's web host connects to
    # this node over the network.
    host = "0.0.0.0" if (args.remote and args.bind_node) or args.ood else args.host
    if args.remote and not args.bind_node and _public_host(host) != "127.0.0.1":
        print(f"Warning: --host {host} with --remote; the printed tunnel still "
              f"targets 127.0.0.1. Use --bind-node if you meant to expose the "
              f"port on this machine's network.")
    if args.ood and args.host not in ("127.0.0.1", "0.0.0.0", "::"):
        print(f"Warning: --ood serves on 0.0.0.0; ignoring --host {args.host}.")

    # A restart after an in-app update: the old process has only just
    # stopped listening, and on Windows it is still alive, waiting on this one.
    if os.environ.pop(RESTART_ENV_VAR, None) and args.port:
        wait_for_port(host, args.port)
    port = _resolve_port(host, DEFAULT_PORT if args.port is None else args.port,
                         explicit=args.port is not None)

    # The jupyter-server-proxy mount names the port, so it can only be written
    # now. Asking the notebook server whether it will really proxy that port
    # costs one loopback request and turns a silent 404 into a sentence.
    if detected_kind == "proxy":
        args.base_url = detected_base_url(detected, port)
        _verify_detected_proxy(args.base_url, port)

    # Composed only now, because the mount path has to name the port that was
    # actually taken -- which is not necessarily the one that was asked for.
    # An explicit --base-url wins: it is the escape hatch for a site whose
    # portal spells this door differently.
    ood_node = ood_token = None
    if args.ood:
        _scheduler, ood_node, _login = scheduler_topology()
        if detected_kind == "ood":
            ood_node = ood_node_from_mount(detected.server_base) or ood_node
        ood_node = ood_node or socket.gethostname()
        if args.base_url is None:
            args.base_url = ood_mount(ood_node, port)
        # An inherited token wins, as in _terminal_token: the restart after an
        # update must come back with the one the open page's cookie holds.
        ood_token = os.environ.get("PLEXORA_AUTH_TOKEN") or secrets.token_urlsafe(16)
        os.environ["PLEXORA_AUTH_TOKEN"] = ood_token

    # Set only for an explicit --data-dir. There is deliberately no default
    # written here any more: plexora.paths resolves on demand, so the CLI no
    # longer has to guess the answer before the app imports -- which is what
    # made this the only entry point that got the right directory.
    if args.data_dir:
        os.environ["PLEXORA_DATA_PATH"] = str(Path(args.data_dir).expanduser())
    # A different variable, not the same one: this is a suggestion that loses
    # to the account's own recorded directory, and putting it in
    # PLEXORA_DATA_PATH is precisely the override that made a connected viewer
    # read a directory no other command on that account writes to.
    if getattr(args, "data_dir_default", None):
        os.environ["PLEXORA_DATA_PATH_DEFAULT"] = str(
            Path(args.data_dir_default).expanduser())
    if args.base_url is not None:
        os.environ["PLEXORA_BASE_URL"] = args.base_url
    if args.plugins is not None:
        os.environ["PLEXORA_PLUGINS"] = args.plugins

    # Before waitress: its serve() calls logging.basicConfig(), which adds a
    # handler of its own only when the root logger has none.
    from plexora import _logging
    _logging.configure(verbose=getattr(args, "verbose", False))

    from waitress import serve
    from plexora import app, paths, _clean_base_url as app_clean_base_url
    from plexora._resources import WAITRESS_LIMITS, worker_threads

    # Resolved here rather than at the first request, so that an account whose
    # sources disagree gets a sentence and an exit code instead of a traceback
    # from inside a route -- which over `plexora connect` would reach the
    # laptop as "the remote exited" and nothing else.
    try:
        startup_notices = [line for line in [paths.first_run_notice()] if line]
        startup_notices.extend(paths.data_root_notices())
    except paths.DataRootError as exc:
        print(exc)
        return 2

    # The request paths' lazy initializers (PIL's plugin imports, the first
    # mixture fit's threadpoolctl walk), run before a single request exists.
    # On Linux those two colliding under traffic is an interpreter deadlock;
    # see data_model.prime_hot_code.
    from plexora.server.models import data_model
    data_model.prime_hot_code()

    if args.base_url is not None:
        app.config["PLEXORA_BASE_URL"] = app_clean_base_url(args.base_url)
    # Overridden here as well as in the environment for the same reason the
    # base URL is: create_app() ran during `import plexora`, which for the
    # console script happens before main() gets to see a single argument.
    if ood_token:
        app.config["PLEXORA_AUTH_TOKEN"] = ood_token
    view_token = ood_token or _terminal_token(args, host, detected_kind, paths)
    if view_token and not ood_token:
        # In the environment too: a restart after an in-app update inherits
        # it, so the page's cookie still holds.
        os.environ["PLEXORA_AUTH_TOKEN"] = view_token
        app.config["PLEXORA_AUTH_TOKEN"] = view_token
        if _is_loopback(host):
            app.config["PLEXORA_AUTH_COOKIE_MAX_AGE"] = SERVER_TOKEN_COOKIE_SECONDS
    # Bound to loopback, answer only loopback's own names (DNS rebinding; see
    # plexora._guard). Not behind a hub's proxy or a configured origin, whose
    # Host is theirs to choose.
    if _is_loopback(host) and detected_kind not in ("proxy", "colab", "origin"):
        app.config["PLEXORA_TRUSTED_HOSTS"] = [
            *(app.config.get("PLEXORA_TRUSTED_HOSTS") or []), *(args.allowed_host or [])]
    wrong = _set_start(app, args.start)
    if wrong:
        print(wrong, file=sys.stderr)
        return 2
    # Hosted notebooks show what they proxy inside a frame of their own.
    if detected_kind in ("proxy", "colab"):
        app.config["PLEXORA_ALLOW_FRAMING"] = True
    # Both flags say the same thing about the one fact a data form needs: the
    # person filling it in is not sitting at this machine. Recorded rather than
    # detected, because it is only ever known by being told -- see
    # page_routes.server_is_remote.
    if args.remote or args.ood:
        app.config["PLEXORA_SERVER_IS_REMOTE"] = True
        # And for what has no app to ask: new projects stay in the data root
        # (paths.new_projects_root), not in a Documents nobody here browses.
        os.environ["PLEXORA_SERVER_IS_REMOTE"] = "1"

    # Printed before the URL, because a first-time user reading this is about
    # to import data and the one thing they will want later is where it went.
    # The connect runner relays every line of remote stdout to the laptop, so
    # these reach the person who started the session with no extra plumbing.
    for line in startup_notices:
        print(line)

    health_url = browser_url(host, port, args.base_url)
    url = browser_url(host, port, args.base_url, args.datasource)
    if args.ood:
        # A browser on THIS node (X11, VNC) wants the bare address: the mount
        # path exists only on the portal's side of the proxy, and the guard
        # exempts nothing, so the token has to ride along.
        health_url = browser_url(host, port)
        url = f"{browser_url(host, port, '', args.datasource)}?token={ood_token}"

    if args.remote and (getattr(args, "remote_detected", False) or args.bind_node):
        # The tunnel's URL is the only one this user is given, so it carries
        # the token a detected remote or a --bind-node launch kept.
        _print_remote_instructions(args, port, token=view_token)
    elif args.remote:
        _print_remote_instructions(args, port)
    if args.ood:
        # Not the browser_url line: that address is this node's own loopback
        # plus the mount path, which the app does not serve there -- the whole
        # point of /rnode/ is that the portal strips the prefix on the way in.
        for line in ood_instructions(ood_node, port, ood_token, args.base_url,
                                     args.datasource):
            print(line)
        print("")
        print(f"Serving Plexora on {ood_node}:{port}")
    elif detected_kind == "proxy":
        # Same reasoning as --ood: the URL that works is a path on the hub's
        # origin, and this machine's loopback address is not part of it.
        for line in hub_instructions(args.base_url, args.datasource):
            print(line)
        print("")
        print(f"Serving Plexora on {_public_host(host)}:{port}")
    else:
        if detected_kind == "colab":
            for line in colab_instructions():
                print(line)
            print("")
        url = with_token(url, None if ood_token else view_token)
        print(f"Serving Plexora at {url}")

    # --remote and --ood both mean nobody is sitting at this machine, so a
    # browser here would open on the wrong desktop -- but an explicit --browser
    # still wins, for the case where "remote" is a workstation with a screen.
    # A detected proxy route is the same situation with a different URL: what
    # works there is a path on the hub, which webbrowser cannot open.
    preference = _browser_preference(args)
    if (args.remote or args.ood or detected_kind in ("proxy", "colab")) \
            and preference == "auto":
        preference = "no"
    if should_open_browser(preference=preference):
        print("Opening browser...")
        _schedule_browser_open(url, health_url, view_token)
    elif preference == "auto":
        print("Browser auto-open skipped: headless environment detected.")

    # Started after the URL is printed and before the server blocks, so its
    # announce line is already on its way back down the ssh pipe by the time
    # anything is waiting for it. Stopped with this process: a node left
    # running would hold a port and a file handle on a login node forever.
    side_node = None
    if args.also_serve:
        side_node = _start_side_node(args.also_serve, args.node_port,
                                     args.node_allow_origin)

    telemetry_notice()
    _announce_server(app, port, mode="terminal", host=host,
                     base_url=app.config.get("PLEXORA_BASE_URL") or "",
                     detected=detected_kind or ("ood" if args.ood else None))
    # Help > Check for Updates may stop this server to restart it on new code;
    # it only offers that when a launcher is here to do the starting.
    app.config["PLEXORA_CAN_RESTART"] = True
    from plexora._lifetime import install_signal_handlers, make_interruptible

    make_interruptible()
    # A closed terminal (SIGHUP, or SIGBREAK on Windows) or a `kill` (SIGTERM)
    # stops like Ctrl+C, so atexit still ends the ssh sessions and cluster jobs
    # the viewer started and the finally below stops --also-serve's node.
    install_signal_handlers()
    served = {}
    try:
        serve(
            app,
            host=host,
            port=port,
            **WAITRESS_LIMITS,
            # See server_cli for why this is wider than the core count.
            threads=worker_threads(),
            _server=_capturing_server(served),
        )
    finally:
        _stop_side_node(side_node)

    # By its submodule path: `plexora` here may be a stand-in (the tests
    # swap one in), and only the submodule itself is certain to be real.
    from plexora._lifetime import restart_requested

    if restart_requested():
        close_served(served)
        return restart_after_update(restart_command(rest, port))
    return None


def _capturing_server(holder):
    """waitress's `_server` hook, keeping the server so it can be closed.

    Only a restart needs the handle. Waitress returns from `serve()` without
    closing its listening socket, and on Windows -- where the relaunch is a
    child this process waits on -- that socket still being open is the port
    the child cannot bind.
    """
    def create(app, **kwargs):
        from waitress.server import create_server

        server = create_server(app, **kwargs)
        holder["server"] = server
        return server

    return create


def close_served(holder):
    server = holder.get("server")
    if server is None:
        return
    try:
        server.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()
