"""The Settings page, and the one section it currently has.

A page rather than a dialog because the list of things worth setting is only
going to grow, and the left rail is the shape that absorbs that without a
redesign: a section is a `<button>` in the rail plus a `<section>` in the body,
and nothing else on the page has to know it arrived.

**Changing the data directory does not move this process.** `paths.data_root()`
is resolved once per process and everything downstream is holding the result --
an open TIFF or zarr handle in data_model, a SQLite connection per figure, a
tile pyramid path resolved at import. Calling `paths.reset()` here would
repoint the next request at a directory the loaded datasource does not live in,
which fails as a stack trace from whichever tile read got there first. So the
new directory is RECORDED and takes effect at the next start, and the page says
so rather than pretending otherwise. That is also why the state below reports
`in_use` and `pending` separately: between the write and the restart they are
genuinely different answers, and showing only one of them would be a lie in one
direction or the other.
"""

from flask import jsonify, render_template, request
from pathlib import Path
import os

from plexora import app, paths
from plexora.server import plugins as plugin_registry
from plexora.server.models import data_migration
from plexora.server.routes.page_routes import template_data

#: Sections of the settings page, in rail order. One entry, one tab; the
#: template renders both the rail button and the panel shell from this, so
#: adding a section is this list plus a `{% block %}` of markup -- no new route
#: and no change to the page's JavaScript.
SECTIONS = (
    {"id": "data", "label": "Data", "icon": "fa-folder-tree",
     "blurb": "Where Plexora keeps your projects and figures."},
    {"id": "general", "label": "General", "icon": "fa-sliders",
     "blurb": "How Plexora shows your data, wherever you open it."},
    {"id": "segquant", "label": "Segment & Quantify", "icon": "fa-shapes",
     "blurb": "The files a segmentation run writes, and the Python it runs in."},
    {"id": "remotes", "label": "Remote servers", "icon": "fa-server",
     "blurb": "Clusters and workstations to run Plexora on."},
    {"id": "nodes", "label": "Data nodes", "icon": "fa-network-wired",
     "blurb": "Other machines that hold image or cell data."},
    {"id": "webdata", "label": "Web data", "icon": "fa-cloud",
     "blurb": "Images read from a web address, and the space they use here."},
    {"id": "updates", "label": "Updates", "icon": "fa-arrows-rotate",
     "blurb": "Which version this is, and whether to look for newer ones."},
    {"id": "tutorials", "label": "Tutorials", "icon": "fa-compass",
     "blurb": "The guide icon on tools, whether Plexora offers its guided tutorials, and starting them afresh."},
    {"id": "telemetry", "label": "Usage data", "icon": "fa-chart-simple",
     "blurb": "What Plexora sends about how it is used, and turning it off."},
    {"id": "license", "label": "Account", "icon": "fa-circle-user",
     "blurb": "Who you are signed in as, your plan and your AI credits."},
)

#: The desktop app's own section, last: settings of the app's window that a
#: browser tab of a terminal `plexora` does not have (plexora/
#: browser_rendering.py).
DESKTOP_SECTIONS = (
    {"id": "advanced", "label": "Advanced", "icon": "fa-sliders",
     "blurb": "How this app's window reads your images."},
)

#: The website's blurbs where a section means something else there: projects
#: live in the browser's storage, and the site is always the current version.
WEBSITE_BLURBS = {
    "data": "Where your projects are kept: this browser, or a folder you choose.",
    "updates": "Which version this is.",
}


def _on_the_website() -> bool:
    return os.environ.get("PLEXORA_BACKEND") == "browser"


@app.route('/settings')
def settings_page():
    # `sections` is a render argument rather than part of `template_data`,
    # which reaches the page as window.flaskVariables and is golden-tested.
    # Nothing in the browser needs this list -- the rail is server-rendered --
    # so putting it there would only widen a pinned payload.
    #
    # `job_defaults` used to ride along beside it, for the walltime, cores and
    # memory boxes on this page's own "add a server" form. That form is gone --
    # the preset catalogue asks those three, and gets the same constants from
    # `/settings/recipes` with the rest of the recipe.
    #
    # On the website the Data and Updates panels say what applies there
    # instead of reading a data folder or a release feed that do not exist.
    website = _on_the_website()
    sections = tuple({**s, "blurb": WEBSITE_BLURBS.get(s["id"], s["blurb"])} for s in SECTIONS) \
        if website else SECTIONS
    from plexora import __version__, browser_rendering
    desktop = not website and browser_rendering.is_desktop(app)
    if desktop:
        sections = sections + DESKTOP_SECTIONS
    # A plugin's own Settings card (Plugin.settings_scripts): core loads the
    # script and leaves #settings_license_products to it, naming no plugin.
    base_url = app.config.get('PLEXORA_BASE_URL', '')
    scripts = [url for plugin in plugin_registry.settings_scripts_for(app)
               for url in plugin.asset_urls('settings_scripts', base_url)]
    return render_template('settings.html', data=template_data(active_tool_scripts=scripts),
                           sections=sections, website=website, desktop=desktop, version=__version__)


@app.route('/settings/advanced')
def settings_advanced():
    """The desktop app's Advanced settings: `{desktop, browser_rendering,
    modes, paths}` (plexora/browser_rendering.py). Off the desktop app there
    is nothing to set, and `desktop` says so."""
    from plexora import browser_rendering

    return jsonify(desktop=browser_rendering.is_desktop(app),
                   browser_rendering=browser_rendering.mode(),
                   modes=list(browser_rendering.MODES),
                   default=browser_rendering.DEFAULT,
                   paths=browser_rendering.paths_in_use(app))


@app.route('/settings/advanced', methods=['POST'])
def settings_advanced_set():
    """`{browser_rendering: "auto"|"off"}`, stored in the settings file. Takes
    effect when a project is next opened: a viewer already open keeps the
    path its tiles came by."""
    from plexora import browser_rendering

    if not browser_rendering.is_desktop(app):
        return jsonify(error="Browser rendering is a setting of the Plexora desktop app."), 409
    payload = request.get_json(silent=True) or {}
    try:
        browser_rendering.set_mode(payload.get('browser_rendering'))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return settings_advanced()


#: Segment & Quantify's choices (plugins/segquant): the mask and cell-table
#: formats a run writes beside the image, and the Python that runs SCIMAP
#: Pro's sm.im. Kept here, in core, because the settings page is core's; the
#: plugin reads the same keys (plugins/segquant/server/project.py).
SEGQUANT_FORMATS = {"maskFormat": ("ome-tiff", "zarr", "both"), "tableFormat": ("h5ad", "csv")}


def _segquant_state():
    saved = dict(paths.read_settings().get("segquant") or {})
    out = {key: (saved.get(key) if saved.get(key) in allowed else allowed[0])
           for key, allowed in SEGQUANT_FORMATS.items()}
    out["python"] = saved.get("python") or ""
    return out


@app.route('/settings/segquant')
def settings_segquant():
    """`{maskFormat, tableFormat, python}`: OME-TIFF and .h5ad unless changed."""
    return jsonify(_segquant_state())


@app.route('/settings/segquant', methods=['POST'])
def settings_segquant_set():
    """Any of `maskFormat` (ome-tiff | zarr | both), `tableFormat` (h5ad | csv) and
    `python` (a path, or "" for none). The next run follows them; files
    already written stay as they are."""
    payload = request.get_json(silent=True) or {}
    for key, allowed in SEGQUANT_FORMATS.items():
        if key in payload and payload[key] not in allowed:
            return jsonify(error=f"{key} is one of {', '.join(allowed)}."), 400
    if "python" in payload and not isinstance(payload["python"], str):
        return jsonify(error="python is a path."), 400
    with paths.settings_lock():
        settings = paths.read_settings()
        mine = dict(settings.get("segquant") or {})
        for key in SEGQUANT_FORMATS:
            if key in payload:
                mine[key] = payload[key]
        if "python" in payload:
            python = payload["python"].strip()
            if python:
                mine["python"] = python
            else:
                mine.pop("python", None)
        settings["segquant"] = mine
        paths.write_settings(settings)
    return settings_segquant()


@app.route('/settings/pyramids')
def settings_pyramids():
    """`{compress}`: whether a large flat image's pyramidized copy is made
    compressed when nobody chose (`paths.compress_pyramids`), the Import
    dialog's switch's starting point."""
    return jsonify(compress=paths.compress_pyramids())


@app.route('/settings/pyramids', methods=['POST'])
def settings_pyramids_set():
    """`{compress: bool}`, stored in the settings file. The next pyramid
    built follows it; copies already made stay as they are."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload.get('compress'), bool):
        return jsonify(error="Say whether to compress pyramid copies: true or false."), 400
    with paths.settings_lock():
        settings = paths.read_settings()
        settings["compress_pyramids"] = payload['compress']
        paths.write_settings(settings)
    return settings_pyramids()


#: A guided analysis (services/guide.js): whether a guide is offered by itself
#: when a notebook opens. One switch for the user, not per notebook -- "Don't
#: show automatically" means everywhere.
GUIDE_PREFS_DEFAULTS = {"auto": True}


def normalize_guide_prefs(value):
    """The guide preferences, repaired: what does not parse reads as its default."""
    if not isinstance(value, dict):
        raise ValueError("expected an object")
    auto = value.get("auto")
    return {"auto": auto if isinstance(auto, bool) else GUIDE_PREFS_DEFAULTS["auto"]}


@app.route('/guide_prefs', methods=['GET'])
def get_guide_prefs():
    """`{auto}`. In the settings file rather than the browser for the reason
    /viewer_prefs is: the desktop app's origin, and so its storage, can change
    from one run to the next."""
    stored = paths.read_settings().get("guide")
    return jsonify(normalize_guide_prefs(stored if isinstance(stored, dict) else {}))


@app.route('/guide_prefs', methods=['PUT'])
def put_guide_prefs():
    """Merge what was sent over what is stored."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(success=False, error="expected an object"), 400
    with paths.settings_lock():
        settings = paths.read_settings()
        current = settings.get("guide") if isinstance(settings.get("guide"), dict) else {}
        merged = dict(current)
        if isinstance(payload.get("auto"), bool):
            merged["auto"] = payload["auto"]
        stored = normalize_guide_prefs(merged)
        # Beside it, the guide icon switch (server/tutorials.py PREF_OPS): kept.
        settings["guide"] = {**merged, **stored}
        paths.write_settings(settings)
    return jsonify(success=True, prefs=stored)


def _resolve(raw):
    """A user-typed path as an absolute one, or None if it is not usable.

    `expanduser` before `resolve` so `~/plexora-data` works, which is what
    anyone types first. Resolve rather than absolute: a relative path here
    would be relative to the SERVER's working directory, which on a cluster is
    wherever the batch script happened to start.
    """
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return Path(text).expanduser().resolve()
    except (OSError, ValueError, RuntimeError):
        return None


def _record(path):
    """Persist the chosen directory, without disturbing this process.

    Deliberately does NOT call `paths.reset()` -- see the module docstring.
    """
    with paths.settings_lock():
        settings = paths.read_settings()
        settings["data_dir"] = str(path)
        paths.write_settings(settings)


def _env_override():
    """The environment variable that is overriding the settings file, or "".

    Checked by name rather than by comparing resolved paths: the notebook
    sidecar and `plexora --data-dir` both export it, and in both cases a change
    made here would be recorded correctly, ignored completely, and look like a
    bug. Saying which variable is winning is the whole point.
    """
    value = (os.environ.get(paths.ENV_DATA_PATH) or "").strip()
    return paths.ENV_DATA_PATH if value else ""


def _state():
    resolution = paths.data_root_resolution()
    stored = paths.read_settings().get("data_dir")
    stored = stored.strip() if isinstance(stored, str) else ""
    override = _env_override()
    # "Pending" only when the recorded value differs from what this process is
    # actually serving from. Equal values are the ordinary case and must not
    # draw a restart banner.
    pending = stored if stored and Path(stored) != resolution.path else ""
    return {
        "in_use": str(resolution.path),
        "rule": resolution.rule,
        "pending": pending,
        "settings_file": str(paths.settings_path()),
        "env_override": override,
        "notebook_mode": bool(app.config.get('PLEXORA_NOTEBOOK_MODE')),
        "shared_roots": [str(path) for path in paths.shared_roots()],
        "entry_count": len(data_migration.migratable(resolution.path)),
        # True from the moment a migration starts copying out of the root in
        # use: saves are refused from then until the restart.
        "moved_away": _moved_away(),
    }


def _moved_away():
    try:
        data_migration.refuse_writes_if_moved_away()
    except data_migration.MovedAway:
        return True
    return False


@app.errorhandler(data_migration.MovedAway)
def _moved_away_refusal(exc):
    # Any save of the user's state, from any route, once a migration has
    # started copying the data folder away: refused with the sentence, as a
    # 409 rather than a 500 (data_migration.refuse_writes_if_moved_away).
    # import_routes._json_errors lets it through to here for that reason.
    return jsonify(success=False, error=str(exc), moved_away=True), 409


@app.route('/settings/data')
def settings_data():
    return jsonify(_state())


@app.route('/settings/data/check', methods=['POST'])
def settings_data_check():
    """What choosing this directory would mean, before anything is written.

    Every question the confirm step needs is answered here rather than in the
    browser, because all of them -- does it exist, can it be written to, is it
    on the same filesystem, what is already in it -- are questions about the
    SERVER's filesystem, and the page has no access to that at all.
    """
    payload = request.get_json(silent=True) or {}
    target = _resolve(payload.get('path'))
    if target is None:
        return jsonify(error="Enter a directory path."), 400

    current = paths.data_root()
    result = data_migration.plan(current, target).describe()
    result.update({
        "path": str(target),
        "exists": target.is_dir(),
        "is_current": target == current,
        # data_migration.can_write, never paths.is_writable: this route is a
        # preview and must not create the directory it is asked about.
        "writable": data_migration.can_write(target),
        "entries_here": len(data_migration.migratable(target)),
    })
    return jsonify(result)


@app.route('/settings/data', methods=['POST'])
def settings_data_set():
    payload = request.get_json(silent=True) or {}
    target = _resolve(payload.get('path'))
    mode = payload.get('migrate') or data_migration.MODE_NONE

    if target is None:
        return jsonify(error="Enter a directory path."), 400
    if mode not in data_migration.MODES:
        return jsonify(error=f"Unknown migration mode: {mode}"), 400

    override = _env_override()
    if override:
        # Refused rather than written-and-ignored. Recording a preference that
        # provably cannot take effect is worse than declining: the user would
        # restart, land in the same directory, and have no way to tell why.
        return jsonify(
            error=f"{override} is set for this server, and it overrides the "
                  f"stored setting. Unset it and restart Plexora to choose a "
                  f"directory here."
        ), 409
    if data_migration.is_running():
        return jsonify(error="A migration is already running."), 409

    current = paths.data_root()
    if mode == data_migration.MODE_NONE:
        # Covers "point me at a root that already holds my projects", which is
        # the ordinary case on a second machine, and the no-op of re-choosing
        # the current directory. Neither touches a file.
        _record(target)
        return jsonify(_state())

    proposal = data_migration.plan(current, target)
    if not proposal.can_migrate:
        return jsonify(error="This directory cannot be migrated into.",
                       **proposal.describe()), 409

    # The write is the job's LAST step, not its first -- see data_migration's
    # module docstring. A migration that dies half way leaves the setting
    # pointing at the root that still holds the data.
    data_migration.start(current, target, mode, lambda: _record(target))
    return jsonify(_state() | {"migration": data_migration.status()}), 202


@app.route('/settings/data/migration')
def settings_data_migration():
    return jsonify(data_migration.status())


# -- locations ----------------------------------------------------------------
#
# Every place projects are kept (server/models/library.py): the data root, the
# workspace this computer shares with the website, its older nested folder,
# the workspaces the user added, and shared roots. Adding or removing one
# re-reads the list of libraries and nothing else (`paths.reset_libraries`),
# so the data root stays what this process is serving from, for the reason in
# the module docstring.


def _locations_state():
    from plexora.server.models import library

    listed = library.locations()
    default = next((place for place in listed if place.is_default), None)
    if default is not None:
        default_save = {"id": default.id, "label": default.label, "path": str(default.path)}
    else:
        default_save = library.default_save()
    return {
        "default_save": default_save,
        "locations": [place.to_dict() for place in listed],
        "website": library.on_the_website(),
        "env_override": paths.ENV_LIBRARY_PATH
        if os.environ.get(paths.ENV_LIBRARY_PATH) is not None else "",
    }


def _location_call(change):
    """Run one change to the list and answer with the new state, or with the
    refusal as `{error}` and its status (400, 404 or 409)."""
    from plexora.server.models import library

    try:
        result = change()
    except library.LocationError as exc:
        return jsonify(error=str(exc)), exc.status
    return jsonify({**_locations_state(), **result})


@app.route('/settings/locations')
def settings_locations():
    """`{default_save: {id, label, path}, locations: [...], website,
    env_override}`. On the website: its /data and the folders it mounted."""
    return jsonify(_locations_state())


@app.route('/settings/locations', methods=['POST'])
def settings_locations_add():
    """`{path}`: add an existing workspace (a folder with a workspace.json, or
    with projects/config.json) to the list."""
    from plexora.server.models import library

    payload = request.get_json(silent=True) or {}
    return _location_call(lambda: {"location": library.register(payload.get('path')).to_dict()})


@app.route('/settings/locations/<location_id>', methods=['DELETE'])
def settings_locations_remove(location_id):
    """Take a workspace the user added off the list. No file is touched."""
    from plexora.server.models import library

    return _location_call(lambda: {"removed": library.unregister(location_id)})


@app.route('/settings/locations/default', methods=['POST'])
def settings_locations_default():
    """`{id}`: where new projects go from now on."""
    from plexora.server.models import library

    payload = request.get_json(silent=True) or {}
    return _location_call(lambda: {"location": library.set_default(payload.get('id')).to_dict()})


@app.route('/settings/locations/tidy', methods=['POST'])
def settings_locations_tidy():
    """`{id}` of the older nested folder: move its projects and pyramids up
    into Documents/Plexora, when nothing is there yet."""
    from plexora.server.models import library

    payload = request.get_json(silent=True) or {}
    return _location_call(lambda: {"tidied": library.tidy(payload.get('id'))})


# -- remote servers ---------------------------------------------------------
#
# The same thing `plexora connect` does, driven from a page instead of a
# terminal: start Plexora on another machine, tunnel to it, open it here. The
# saved profiles are shared between the two front ends -- one remotes.json --
# so a server set up here is reachable as `plexora connect <name>` and the
# other way round.
#
# Nothing here ever holds a password. Credentials travel through the askpass
# relay at the bottom of this section and live in memory for the seconds
# between the user typing one and ssh consuming it; see plexora/askpass.py.


def _session_kind(name=None):
    """Which of the two things "connect to this server" can mean.

    `viewer` -- the default and the historical meaning -- runs Plexora over
    there and tunnels the browser to it. `node` leaves the viewer here and
    starts a data node on the far side, which is what a data form's Remote
    option opens so that a field can name a file on that machine. One profile,
    one login, two entirely different arrangements, so they are asked for
    separately rather than inferred.

    Except for a files-only server (`Remote.files`), which has ONE thing
    connecting can mean and keeps it under the `node` key whichever was asked:
    two SFTP logins for one profile would be two Duo pushes for nothing.
    """
    from plexora.server.models import remote_sessions, remotes as remote_store
    from plexora.server.models import web_remote

    # The website is the viewer: every connection it makes is a data node
    # (server/models/web_remote.py), whichever surface asked.
    if web_remote.active():
        return remote_sessions.KIND_NODE
    if name is not None:
        remote = remote_store.find(name)
        if remote is not None and remote.files:
            return remote_sessions.KIND_NODE
    asked = (request.args.get("kind") or "").strip().lower()
    return (remote_sessions.KIND_NODE if asked == remote_sessions.KIND_NODE
            else remote_sessions.KIND_VIEWER)


def _browser_origin():
    """The origin the browser will send to a node, spelled exactly.

    A node echoes one allowed origin and never `*`, so this has to be the
    string the browser actually sends or every direct tile fetch fails CORS and
    falls back to being proxied through here -- which works, and quietly costs
    a copy of every tile. The request's own `Origin` is the browser's own
    answer to the question; `host_url` is a reconstruction, used only when
    there is no header to read.
    """
    origin = (request.headers.get("Origin") or "").strip()
    return origin or request.host_url.rstrip("/")


def _record_node(name, endpoint, token, *, browser_endpoint=None,
                 managed_by=None, expires_at=None):
    """Put a node a session just started onto this machine's map."""
    from plexora import nodes as node_api

    return node_api.register_node(name, endpoint, token=token,
                                  browser_endpoint=browser_endpoint,
                                  managed_by=managed_by,
                                  expires_at=expires_at)


def _log_lines(default=25):
    """How much of the log this request asked for, clamped to what is kept.

    The list of every profile carries a short tail so a page can show the last
    thing that happened; a modal watching ONE connection asks for the whole
    buffer, because that is the surface where a stack of authentication
    failures is the thing the user needs to read. Clamped at both ends so a
    query string cannot ask for a megabyte or for nothing at all.
    """
    from plexora.server.models.remote_sessions import LOG_LINES

    asked = (request.args.get("log") or "").strip()
    if not asked:
        return default
    try:
        return max(1, min(int(asked), LOG_LINES))
    except ValueError:
        return default


def _remote_view(remote, session=None, log_lines=25):
    """A saved profile plus whatever its live connection is doing."""
    from plexora import connect
    from plexora.server.models import recipes as recipe_store

    recipe_id = recipe_store.for_remote(remote)
    recipe = recipe_store.find(recipe_id)
    view = {
        "name": remote.name,
        "target": remote.target,
        "remote_command": remote.remote_command,
        "install": remote.install,
        # Derived here rather than in the browser, and for the same reason the
        # srun line is split here: the environment the install writes to is
        # decided by `connect.install_command_line`, so the name shown to
        # somebody about to press Connect has to come from the same reading of
        # the same field. A second parser in JavaScript is how a step ends up
        # promising one environment while pip writes to another.
        "install_env": connect.environment_label(remote.remote_command),
        "datasource": remote.datasource,
        "data_dir": remote.data_dir,
        "srun": remote.srun,
        # The same line again, split into the boxes the Settings form offers
        # it in. Split here rather than in the browser so that the page which
        # SHOWS a walltime and the route which STORES one cannot disagree
        # about which flag carries it.
        "srun_parts": recipe_store.split_srun(remote.srun),
        # Which preset's form edits this profile, and the address split into
        # that form's boxes. Both are answered here, next to the srun line and
        # for the same reason: Settings has one form and it is the recipe's, so
        # the page that shows a username and the route that stores one must
        # agree about which half of an address is which. A profile written
        # before any of this names no recipe and gets one inferred -- there is
        # always an answer, so the Edit button always has a form to open.
        "recipe": recipe_id,
        "target_parts": recipe_store.split_target(recipe, remote.target),
        # Two or three words naming the kind of machine, for the saved
        # server's card. Answered here rather than in the browser because it
        # is the recipe's own word and the browser does not have the recipe:
        # the card is drawn from `GET /settings/remotes`, and making it fetch
        # the catalogue as well would be a second request to say "cluster".
        "description": (recipe.summary or recipe.label) if recipe else "",
        "bind_node": remote.bind_node,
        "jump": remote.jump,
        "forwards": list(remote.forwards),
        "serve": list(remote.serve),
        "local_serve": list(remote.local_serve),
        "node_name": remote.node_name,
        # None for every profile that is not a Google Cloud one, which is what
        # the Settings card and the connection modal branch on. Sent whole
        # because the card draws three facts out of it -- the bucket, the
        # region and the machine type -- and there is no credential in it to
        # keep out of a response.
        "gcloud": remote.gcloud,
        # None for every profile that is not a workstation, the same shape rule
        # as `gcloud` above and read the same way by the card: `{"os": ...}`,
        # which is all a workstation has to record. Nothing here is a secret
        # either -- it says which shell is over there, not how to get into it.
        "workstation": remote.workstation,
        # Whether this is a files-only server: Connect opens SFTP and starts
        # nothing over there, so the card and the connection dialog drop every
        # word about jobs and data nodes. `files` below is the live half --
        # where its files are read from, once it is connected.
        "files_only": bool(remote.files),
        "state": "idle",
        "kind": None,
        "node": None,
        "files": None,
        "data_nodes": [],
        "node_errors": [],
        "phase": "",
        "error": None,
        # A key naming the one-button fix for whatever failed, when the failure
        # had one. Always present so the browser never has to tell "no session
        # yet" apart from "a failure with no obvious fix".
        "recovery": "",
        "url": None,
        "prompt": None,
        "log": [],
    }
    if session is not None:
        view.update(session.status(log_lines))
        view["name"] = remote.name
    return view


def _askpass_base():
    """Where the askpass helper posts a prompt back to.

    Built from the port this request arrived on, never from `request.host_url`.
    The helper is a child of this process on this machine, so loopback is both
    correct and the only address guaranteed to work: a hostname that came in
    through a reverse proxy would send the password out onto the network and
    back, if it resolved from here at all.
    """
    port = request.environ.get("SERVER_PORT") or "8000"
    prefix = app.config.get("PLEXORA_BASE_URL") or ""
    return f"http://127.0.0.1:{port}{prefix}/settings/remotes/_askpass"


def _remote_payload(payload, name, existing=None):
    """One saved server, from what the form sent.

    `existing` is the record being edited, and it supplies every field the form
    has no box for. Three groups of them: `serve`, `local_serve` and
    `node_name`, which used to name the files each end would offer and are now
    chosen per field, when the data is added; `jump`, `ssh_opts`, `plugins`,
    `local_node` and any `extra` keys, which only `plexora connect --save` and a
    hand-edited remotes.json ever set; and `datasource`, which the form dropped
    when a saved server stopped meaning "a machine plus one project on it".
    Either way the rule is the same: a profile can carry them, and editing an
    address in Settings is not somebody asking for them to be dropped.
    **Everything the form does not send goes through `kept()`** -- reading such
    a key straight off the payload silently erases it on the first save.
    """
    from plexora.server.models import recipes as recipe_store
    from plexora.server.models.remotes import Remote

    def listed(key):
        value = payload.get(key) or []
        if isinstance(value, str):
            value = [part.strip() for part in value.splitlines()]
        return tuple(str(item).strip() for item in value if str(item).strip())

    def optional(key):
        value = (payload.get(key) or "").strip()
        return value or None

    def kept(key, fallback):
        """A field the form does not send: whatever was already recorded."""
        if key in payload:
            return listed(key) if isinstance(fallback, tuple) else optional(key)
        return fallback

    # The switch and the arguments are separate answers: "run it inside a
    # job" with no arguments is a real and common choice on a site whose
    # defaults are already right, and it has to be distinguishable from "do
    # not use a scheduler at all".
    #
    # The Settings form sends Cores, Memory and Time as three fields and the
    # rest of the line as `srun`; a recipe has already composed the whole line
    # by the time it gets here and sends none of the three. Membership decides
    # which of the two is talking -- splicing an absent box in as "" would be
    # harmless, but reading the payload for keys it never had is how a field
    # gets silently dropped, so the composed line is left exactly alone.
    # `extra` is carried forward wholesale -- it is where every key no form has
    # a box for lives, and an edit in Settings is not somebody asking for them
    # to be dropped. The one thing that may WRITE to it is a compose body that
    # brought a `gcloud` record with it, which is how the Google Cloud preset
    # records the project, bucket and machine its VM is made from. Read off
    # `payload` rather than merged field by field: the schema belongs to
    # `plexora.gcloud`, and a second copy of it here is a second thing to keep
    # in step. Nothing in that record is a credential -- see remotes.py.
    extra = dict(existing.extra) if existing else {}
    if isinstance(payload.get("gcloud"), dict):
        extra["gcloud"] = dict(payload["gcloud"])
    # The same seam again, for the workstation preset's one answer: which
    # operating system is over there. `Remote.workstation` is what validates
    # it -- an unrecognised OS is read as no record at all -- so a hand-written
    # body cannot put an unchecked word where a command line will read it.
    if isinstance(payload.get("workstation"), dict):
        extra["workstation"] = dict(payload["workstation"])
    # And the third record on that seam: which preset composed this, so the
    # Edit button can reopen the form it was filled in on. Only a compose body
    # carries it; a hand-written one keeps whatever was already recorded.
    if str(payload.get("recipe") or "").strip():
        extra["recipe"] = str(payload["recipe"]).strip()
    # A files-only server's record (`Remote.files`). Unlike the two above it
    # is also taken AWAY by a compose body that does not carry it: it changes
    # what Connect does, and a profile re-saved through a preset that runs
    # Plexora must not go on opening SFTP instead.
    if isinstance(payload.get("files"), dict):
        extra["files"] = dict(payload["files"])
    elif str(payload.get("recipe") or "").strip():
        extra.pop("files", None)

    srun = None
    if payload.get("use_srun"):
        srun = (payload.get("srun") or "").strip()
        if any(key in payload for key in ("walltime", "cores", "memory")):
            srun = recipe_store.join_srun(
                srun,
                walltime=(payload.get("walltime") or "").strip(),
                cores=(payload.get("cores") or "").strip(),
                memory=(payload.get("memory") or "").strip())

    return Remote(
        name=name,
        target=(payload.get("target") or "").strip(),
        remote_command=(payload.get("remote_command") or "").strip() or "plexora",
        # Membership, not truthiness: both forms send this switch, and an
        # absent key is a caller that never asked -- `plexora connect --save`,
        # or a hand-written body -- whose saved answer must survive the edit.
        install=(bool(payload["install"]) if "install" in payload
                 else (existing.install if existing else False)),
        datasource=kept("datasource", existing.datasource if existing else None),
        # On the `kept()` rule with everything else the sender may not have
        # a box for. A recipe composes only the keys its form asked, so
        # reading these three straight off the payload meant that editing a
        # preset-made profile silently dropped its data directory and its
        # forwarded ports on the first save.
        data_dir=kept("data_dir", existing.data_dir if existing else None),
        plugins=kept("plugins", existing.plugins if existing else None),
        srun=srun,
        bind_node=(bool(payload["bind_node"]) if "bind_node" in payload
                   else (existing.bind_node if existing else False)),
        jump=kept("jump", existing.jump if existing else None),
        ssh_opts=kept("ssh_opts", existing.ssh_opts if existing else ()),
        forwards=kept("forwards", existing.forwards if existing else ()),
        serve=kept("serve", existing.serve if existing else ()),
        local_serve=kept("local_serve", existing.local_serve if existing else ()),
        node_name=kept("node_name", existing.node_name if existing else None),
        local_node=(bool(payload["local_node"]) if "local_node" in payload
                    else (existing.local_node if existing else True)),
        extra=extra,
    )


def _address_error(target):
    """Why this address cannot be connected to, or None.

    Its own function because two routes ask it. The second case is a typo
    with a bad failure mode rather than an obviously empty box: an address
    with nothing in front of the `@` reaches ssh with no username, and ssh
    answers that with "Permission denied" -- the one error message that sends
    people looking for a key problem they do not have.
    """
    if not target:
        return "Enter the address to connect to, e.g. you@login.cluster.edu."
    if target.startswith("@"):
        return f"Add your username in front of the \u201c@\u201d \u2014 e.g. you{target}."
    return None


def _remote_error(remote, existing=None):
    """Why this profile cannot be saved from Settings, or None.

    The address, then the jump host, then any ssh option that is new in this
    save -- one the profile already carried came from `plexora connect
    --save` or a hand-edited remotes.json, and editing the address in
    Settings is not a reason to drop it.
    """
    from plexora import connect

    problem = _address_error(remote.target) or connect.address_error(remote.target)
    if problem:
        return problem
    if remote.jump and remote.jump != (existing.jump if existing else None):
        problem = connect.address_error(remote.jump, "jump host")
        if problem:
            return problem
    already = set(existing.ssh_opts) if existing else set()
    for option in remote.ssh_opts or ():
        if option not in already:
            problem = connect.ssh_option_error(option)
            if problem:
                return problem
    return None


@app.route('/settings/remotes')
def settings_remotes():
    from plexora.server.models import remote_sessions, remotes as remote_store

    listed = []
    for remote in remote_store.load_all().values():
        listed.append(_remote_view(remote, remote_sessions.get(remote.name)))
    return jsonify(remotes=sorted(listed, key=lambda item: item["name"]))


@app.route('/settings/recipes')
def settings_recipes():
    """Starting points for adding a server.

    Static, and served rather than shipped in the page, so that the connection
    modal -- which is loaded on every page, including the viewer -- does not
    carry a catalogue of cluster documentation it will use on one page in a
    hundred. One request, when somebody presses "Add a new server".
    """
    from plexora.server.models import recipes as recipe_store

    # `defaults` rides along so the form's boxes and the srun line a preset
    # composes cannot drift apart: the walltime, cores and memory somebody
    # reads on screen are the same three constants the server splices.
    return jsonify(recipes=[recipe.to_dict()
                            for recipe in recipe_store.all_recipes()],
                   defaults=recipe_store.defaults())


@app.route('/settings/recipes/<recipe_id>', methods=['POST'])
def settings_recipes_save(recipe_id):
    """Save the profile a recipe and these answers describe.

    Composing happens here rather than in the browser so that there is one
    implementation of it. The result goes through exactly the same save as the
    Settings form -- a recipe is a filled-in form, not a second way to write a
    profile, and it must not be able to produce one the form could not.
    """
    from plexora.server.models import recipes as recipe_store
    from plexora.server.models import remotes as remote_store

    payload = request.get_json(silent=True) or {}
    try:
        body = recipe_store.compose(recipe_id, payload)
    except KeyError:
        return jsonify(error=f"No preset called “{recipe_id}”."), 404
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    name = (body.get("name") or "").strip()
    if not name:
        return jsonify(error="Give this server a short name, e.g. “hpc”."), 400
    if "/" in name or name.startswith("_"):
        return jsonify(error="Use a plain name -- letters, digits and dashes."), 400
    existing = remote_store.find(name)
    remote = _remote_payload(body, name, existing)
    problem = _remote_error(remote, existing)
    if problem:
        return jsonify(error=problem), 400
    remote_store.save(remote)
    return jsonify(remote=_remote_view(remote))


@app.route('/settings/remotes', methods=['POST'])
def settings_remotes_save():
    """Create or update one saved server.

    Nothing is contacted here. Unlike adding a data node -- where a typo can
    only be caught by asking the node -- the test of a remote server is
    pressing Connect, which the user is about to do anyway, and which reports
    far more than a reachability check could.
    """
    from plexora.server.models import remotes as remote_store

    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return jsonify(error="Give this server a short name, e.g. “hpc”."), 400
    if "/" in name or name.startswith("_"):
        return jsonify(error="Use a plain name -- letters, digits and dashes."), 400
    existing = remote_store.find(name)
    remote = _remote_payload(payload, name, existing)
    problem = _remote_error(remote, existing)
    if problem:
        return jsonify(error=problem), 400
    remote_store.save(remote)
    return jsonify(remote=_remote_view(remote))


@app.route('/settings/remotes/<name>', methods=['DELETE'])
def settings_remotes_remove(name):
    """Forget a saved server, disconnecting it first if it is up."""
    from plexora.server.models import remote_sessions, remotes as remote_store

    remote_sessions.forget(name)
    remote_sessions.forget(name, remote_sessions.KIND_NODE)
    _forget_node(name)
    remote_store.remove(name)
    return jsonify(ok=True)


@app.route('/data_places')
def data_places():
    """Every machine a data field can name a file on, and its state.

    The list behind the Remote option on every data form. It answers one
    question -- "where could this file be?" -- and it has to answer it the same
    way on a laptop running Plexora by itself and on a laptop looking at a
    Plexora running on a cluster, because the person filling in the form is in
    the same position either way.

    Three kinds of answer:

    - `local`: the machine the browser is on. Reachable as plain paths when
      Plexora is running on it too, and through the node `plexora connect`
      started otherwise. Never listed here as a "place" -- it is the other
      half of the switch -- but its situation is reported so the field knows
      which of those two it is.
    - `server`: the machine Plexora is running on, when that is NOT the
      browser's. Plain paths, and the historical meaning of every path box.
    - one entry per saved connection: reachable once a data node has been
      opened on it, which this list says whether it has.
    """
    from plexora.server.models import nodes as node_registry
    from plexora.server.models import remote_sessions, remotes as remote_store

    # One read for the whole listing. This route is what the surfaces poll, so
    # a registry read per profile would be a file read per profile per second
    # while anybody has the Settings page or a dialog open.
    registry = node_registry.load_all()
    places = []
    if _server_is_remote():
        places.append({
            "id": "server",
            "kind": "server",
            "label": "This Plexora server",
            "detail": "The machine Plexora itself is running on.",
            "node": None,
            "registered_node": None,
            "time_left": None,
            "time_limit": None,
            "state": "connected",
        })
    for remote in sorted(remote_store.load_all().values(),
                         key=lambda item: item.name):
        session = remote_sessions.get(remote.name, remote_sessions.KIND_NODE)
        status = session.status(log_lines=8) if session is not None else {}
        # A viewer connection to the same profile is a separate thing serving a
        # separate purpose, and opening a data node does not disturb it. It is
        # reported because it is not free: on a profile that runs Plexora
        # inside a job, these are two allocations, and somebody should not
        # discover that from `squeue`.
        viewer = remote_sessions.get(remote.name, remote_sessions.KIND_VIEWER)
        registered = _registered_node_for(remote, registry)
        # How long this connection has left, when it is running inside a job.
        # The live session first, the registry entry behind it: a data node
        # outlives the process that started it, so after a restart the session
        # is gone and the tunnel is not -- and that is exactly the moment
        # somebody most needs to know, because nothing else would say.
        time_left = status.get("time_left")
        if time_left is None and registered:
            entry = registry.get(registered)
            time_left = entry.time_left if entry is not None else None
        places.append({
            "id": remote.name,
            "kind": "remote",
            "label": remote.name,
            "detail": remote.target,
            "node": status.get("node"),
            # The name this profile is on the MAP under, whoever put it there.
            # `node` above is only ever set by a session this process owns, so
            # it is empty for a node that outlived the Plexora that started it
            # -- and a surface matching a project's routing against `node`
            # alone was comparing two empties and calling that a match. See
            # `_registered_node_for`.
            "registered_node": registered,
            # Sent as a DURATION rather than a deadline, so a browser whose
            # clock disagrees with this machine's still counts down correctly.
            "time_left": time_left,
            "time_limit": status.get("time_limit"),
            "state": status.get("state") or "idle",
            "phase": status.get("phase") or "",
            "error": status.get("error"),
            "recovery": status.get("recovery") or "",
            "prompt": status.get("prompt"),
            # A short tail, so a surface showing this connection has something
            # to draw before anyone asks for the deep log. Eight lines is the
            # last thing ssh said, which is what "why is it stuck" needs; the
            # 200-line pull is `…/status?log=` and is asked for per connection,
            # not per list.
            "log": status.get("log") or [],
            "viewer_state": viewer.state if viewer is not None else None,
            # Whether choosing this place will ask a scheduler for a node --
            # which turns Connect from seconds into a wait in a queue, and is
            # the profile's own setting rather than anything decided here.
            "queued": remote.srun is not None,
            # `{expected, found}` when the machine that answered is not the
            # operating system this profile claims, None otherwise -- which is
            # every profile that never named one. On a WORKING connection: the
            # launch already succeeded, so this is something to correct before
            # the next one rather than an error about this one.
            "os_mismatch": status.get("os_mismatch"),
            # A files-only server has no node to name, ever. What makes it a
            # place is `files` -- `{base, home}`, the `sftp://` address its
            # files are read at and the folder browsing opens in -- set once
            # its SFTP connection is up.
            "files_only": bool(remote.files),
            "files": status.get("files"),
        })
    return jsonify(places=places, client_node=_client_node_name(),
                   server_is_remote=_server_is_remote())


def _server_is_remote():
    from plexora.server.routes.page_routes import server_is_remote

    return server_is_remote()


def _client_node_name():
    from plexora.server.routes.page_routes import _client_node_name as named

    return named()


#: How long a health probe may take before it is a "no".
#:
#: Short on purpose. This answers "is that machine answering *right now*", for
#: somebody who has just opened a menu -- a probe that took ten seconds to say
#: "unreachable" would have been replaced by the user's own conclusion long
#: before it arrived.
HEALTH_TIMEOUT = 4.0


@app.route('/remote_health')
def remote_health():
    """Whether each open data node is actually answering, and how fast.

    Session state says what Plexora *did* -- it started an ssh, the node
    announced, the tunnel is up. That is not the same claim as "the node
    answers now", and the gap between them is exactly the failure people hit:
    a laptop sleeps, a job hits its walltime, a VPN drops, and the session
    still reads `connected` because nothing has told it otherwise.

    So this is a live probe, and it is deliberately **not** polled. It is asked
    for when somebody opens the connections menu, because that is when the
    question is being asked; a background health poll would be a second opinion
    running against every connection forever, and the first thing it would do
    is disagree with the session state at some point that nobody was watching.

    One authenticated GET per node (`/node/v1/hello`, which is also the version
    handshake), timed. Nothing is contacted for a profile that has no node up
    -- there is nothing there to ask.

    **And it checks that the probe is about the same node the project is
    reading from.** This route resolves the node freshly out of the registry on
    every call, while a loaded project holds the one its providers resolved
    when it opened. Those are usually the same entry and the distinction never
    comes up -- but a reconnect lands the tunnel on whatever local port was
    free, and then they are two different addresses, only one of which anything
    is listening on. Probing the registry's copy in that state answers a
    question nobody asked: it reports a machine that is genuinely up and well
    while every tile, stat and GMM in the open project is refused against the
    port that has gone. So the held address is compared first, and a mismatch
    is its own state rather than a fast green tick.
    """
    from plexora.server.models import data_model
    from plexora.server.models import nodes as node_registry
    from plexora.server.models import remote_sessions, remotes as remote_store
    from plexora.server.providers import http

    held = data_model.held_node_addresses()
    health = {}
    # Profile name -> registry entry, probed together after the loop
    # (http.hello_each): one dead node costs one budget, not one each.
    to_probe = {}
    for remote in sorted(remote_store.load_all().values(),
                         key=lambda item: item.name):
        session = remote_sessions.get(remote.name, remote_sessions.KIND_NODE)
        node_name = session.status(log_lines=0).get("node") if session else None
        if not node_name:
            node_name = _registered_node_for(remote)
        if not node_name:
            continue
        entry = node_registry.find(node_name)
        if entry is None:
            health[remote.name] = {"state": "unknown", "ms": None,
                                   "detail": "That node is not on the map."}
            continue
        holding = held.get(node_name)
        if holding is not None and holding != entry.endpoint:
            # Said as the thing to do about it, not as a diagnosis. The node is
            # up, the tunnel is up, and nothing the user can see is wrong --
            # the open project is simply still addressed to where that node was
            # before it was reconnected.
            health[remote.name] = {
                "state": "stale", "ms": None,
                "detail": "That machine is answering, but this project is "
                          "still pointed at the address it had before it was "
                          "reconnected. Reload the project to read from it "
                          "again.",
            }
            continue
        to_probe[remote.name] = entry
    answers = http.hello_each(to_probe.values(), timeout=HEALTH_TIMEOUT)
    for remote_name, (answer, exc, ms) in zip(to_probe, answers):
        if exc is not None:
            health[remote_name] = {
                "state": "unreachable", "ms": None,
                # The reason, not a category: "refused this server's token" and
                # "connection timed out" want different things done about them.
                "detail": str(exc) or exc.__class__.__name__,
            }
            continue
        health[remote_name] = {
            "state": "healthy",
            "ms": ms,
            "detail": "",
            # What kind of machine answered -- cores, memory, a GPU if it has
            # one, room left where the data goes. It rides on the probe rather
            # than costing a route of its own because the probe already asks
            # the one question that returns it, and this is the moment somebody
            # is looking at the panel. Absent against a node too old to say, and
            # `.get` rather than `[...]` for exactly that reason.
            "machine": (answer or {}).get("machine"),
        }
    return jsonify(health=health)


def _registered_node_for(remote, registry=None):
    """The node this profile left on the map, when no session owns it.

    A data node outlives the process that started it. `nodes.json` is written
    when the node announces and is still there after Plexora restarts -- which
    is exactly when `remote_sessions` is empty, because a session is a child
    process this server started and nothing rebuilds one on boot.

    Routing already reads the registry, and that is the whole point: it is
    what makes a reopened project try the node at all. So a panel that
    reported only on sessions called the machine "Unknown" and offered no
    latency, while the rest of the app was busy failing to reach that very
    node and logging the refusal. Two answers to one question, and the one on
    screen was the less informed of them.

    `managed_by` is the proof of ownership, the same test `_forget_node`
    makes: a node somebody registered by hand under this name is theirs, it
    points at an address they maintain, and this profile does not get to
    speak for it.
    """
    from plexora.server.models import nodes as node_registry

    node_name = remote.node_name or remote.name
    entries = node_registry.load_all() if registry is None else registry
    entry = entries.get(node_name)
    if entry is not None and entry.managed_by == f"connect:{node_name}":
        return node_name
    return None


@app.route('/settings/remotes/<name>/connect', methods=['POST'])
def settings_remotes_connect(name):
    """Start connecting, and answer immediately.

    202 and a poll, never a blocking request: a `--srun` connection waits in
    the scheduler's queue, legitimately and sometimes for a quarter of an
    hour, and a route that waited with it would pin a Waitress worker and time
    out in the browser long before the job started.
    """
    from plexora.server.models import remote_access, remote_sessions, remotes as remote_store

    remote = remote_store.find(name)
    if remote is None:
        return jsonify(error=f"No saved server named “{name}”."), 404
    # The admin's switch: free unless it says a licence is needed here.
    refused = remote_access.refusal()
    if refused is not None:
        return refused
    kind = _session_kind(name)
    extra = {}
    if kind == remote_sessions.KIND_NODE:
        # Read here, in the request, because both are facts about the browser
        # that made it -- and the thread that uses them has no request to ask.
        # `unregister` is the other half of `register`: when the session ends
        # on its own -- a walltime, a dropped network -- the node it put on
        # the map is dead, and the session's own teardown is the only thing
        # left that knows to take it off.
        extra = {"allow_origin": _browser_origin(), "register": _record_node,
                 "unregister": _forget_node_entry}
    try:
        session = remote_sessions.start(
            remote,
            askpass_url=_askpass_base(),
            auth_token=app.config.get("PLEXORA_AUTH_TOKEN") or None,
            kind=kind,
            **extra,
        )
    except remote_sessions.ConnectionRefused as exc:
        return jsonify(error=str(exc)), 409
    return jsonify(_remote_view(remote, session)), 202


@app.route('/settings/remotes/<name>/disconnect', methods=['POST'])
def settings_remotes_disconnect(name):
    from plexora.server.models import remote_sessions, remotes as remote_store

    kind = _session_kind(name)
    # Whether anything was actually running decides who stops the VM. A live
    # session stops its own (see `RemoteSession._release_compute`, which is
    # also what covers a crash, a dropped link and a quit app); the fallback
    # below is only for the case that has no session to do it -- a Plexora
    # restarted while a VM was left up, where Disconnect is the user telling
    # us about a machine this process has never seen.
    had_session = remote_sessions.get(name, kind) is not None
    remote_sessions.stop(name, kind)
    if kind == remote_sessions.KIND_NODE:
        # The node entry is the tunnel, and the tunnel has just gone. Leaving
        # it on the map would offer a machine that cannot answer -- and worse,
        # would offer it under a port number the next session gives to
        # something else.
        _forget_node(name)
    remote = remote_store.find(name)
    session = remote_sessions.get(name, kind)
    if remote is None:
        return jsonify(ok=True)
    if not had_session:
        _stop_vm_if_asked(remote)
    return jsonify(_remote_view(remote, session))


def _stop_vm_if_asked(remote):
    """End a rented machine on disconnect when no session is left to do it.

    The fallback half of the billing story. `RemoteSession._release_compute`
    is the other half and the one that runs almost always -- it covers the
    Disconnect button, a failed connect, a connection that died on its own and
    the app quitting. What it cannot cover is a VM whose session this process
    never had: restart Plexora with a rented machine still up, and the only
    thing that knows the machine exists is the saved profile.

    Stopping is the default, because the two mistakes are not the same size.
    Leaving it running costs an e2-highmem-16 by the hour for as long as nobody
    notices; stopping it costs about forty seconds on the next connect. Which
    of the three endings this profile actually asked for is
    `gcloud.exit_action`'s answer, not a boolean read here -- there is one
    reading of that question in the codebase and four callers of it.

    Never fatal: the connection HAS been disconnected by the time this runs,
    and a gcloud that refuses must not turn a successful disconnect into an
    error.
    """
    record = remote.gcloud
    if not record:
        return
    try:
        from plexora import gcloud

        wanted = gcloud.exit_action(record)
        if wanted == gcloud.EXIT_DELETE:
            gcloud.delete_instance(record, block=False)
        elif wanted == gcloud.EXIT_STOP:
            gcloud.stop_instance(record, block=False)
    except Exception:
        pass


def _forget_node(name):
    """Drop the node record a node session created. Never fatal.

    `name` is the PROFILE's name, and the node it registered may be called
    something else -- a profile with a `node_name` sets both the map entry and
    the `managed_by` marker from that, not from the profile name. Resolving the
    profile first is what makes disconnect actually clean up: matching on the
    profile name left the entry behind, offering a machine whose tunnel had
    gone under a port the next session would give to something else.

    Only a node this session is responsible for -- `managed_by` is the proof.
    A node somebody registered by hand under the same name is theirs, points at
    an address they can fix, and is none of this route's business.
    """
    try:
        from plexora.server.models import remotes as remote_store

        remote = remote_store.find(name)
        node_name = (remote.node_name or name) if remote is not None else name
        _forget_node_entry(node_name)
    except Exception:
        pass


def _forget_node_entry(node_name):
    """Drop one registry entry, if a saved connection is what wrote it.

    The half of `_forget_node` that acts on a NODE name rather than a profile
    name. Shared with the session's own teardown (`remote_sessions.start`'s
    `unregister`), which already knows the node's name and has no request to
    resolve a profile from. Never fatal, and guarded by the same `managed_by`
    proof: an entry somebody registered by hand is theirs.
    """
    try:
        from plexora import nodes as node_api
        from plexora.server.models import nodes as node_registry

        entry = node_registry.load_all().get(node_name)
        if entry is not None and entry.managed_by == f"connect:{node_name}":
            node_api.forget_node(node_name)
    except Exception:
        pass


@app.route('/settings/remotes/<name>/status')
def settings_remotes_status(name):
    from plexora.server.models import remote_sessions, remotes as remote_store

    remote = remote_store.find(name)
    if remote is None:
        return jsonify(error=f"No saved server named “{name}”."), 404
    return jsonify(_remote_view(remote,
                                remote_sessions.get(name, _session_kind(name)),
                                log_lines=_log_lines()))


@app.route('/settings/remotes/<name>/answer', methods=['POST'])
def settings_remotes_answer(name):
    """Hand ssh the password, code or yes/no the user just typed.

    The value is passed straight to the waiting session and is not stored,
    echoed back, or written to the log the status route serves.
    """
    from plexora.server.models import remote_sessions

    session = remote_sessions.get(name, _session_kind(name))
    if session is None:
        return jsonify(error="That connection is no longer running."), 404
    payload = request.get_json(silent=True) or {}
    if not session.answer(payload.get("answer") or "", payload.get("id")):
        return jsonify(error="Nothing is waiting for an answer."), 409
    return jsonify(ok=True)


# The two routes the askpass helper itself talks to. Authenticated by the
# per-session nonce it was given in its environment -- loopback alone is not an
# authorisation on a shared machine, where every other account can reach
# 127.0.0.1 too. They are ordinary guarded routes otherwise: the helper carries
# the app's auth token when there is one, so neither needs an exemption from
# the rule that nothing is exempt.


@app.route('/settings/remotes/_askpass/prompt', methods=['POST'])
def settings_remotes_askpass_prompt():
    from plexora.server.models import remote_sessions

    payload = request.get_json(silent=True) or {}
    session = remote_sessions.find_by_nonce(payload.get("nonce"))
    if session is None:
        return jsonify(error="unknown connection"), 403
    # `asker` says WHICH ssh is asking, which is the only thing that
    # distinguishes the second hop's identical question from a first hop
    # re-asking because the answer was refused. Absent on Windows; see
    # askpass.asking_process.
    prompt = session.open_prompt(payload.get("prompt") or "Password:",
                                 asker=payload.get("asker"))
    return jsonify(id=prompt.id)


@app.route('/settings/remotes/_askpass/answer')
def settings_remotes_askpass_answer():
    from plexora.server.models import remote_sessions

    session = remote_sessions.find_by_nonce(request.args.get("nonce"))
    if session is None:
        return jsonify(error="unknown connection"), 403
    answer = session.collect(request.args.get("id"))
    if answer is False:
        return jsonify(state="cancelled")
    if answer is None:
        return jsonify(state="pending")
    return jsonify(state="answered", answer=answer)


# -- data nodes -------------------------------------------------------------
#
# A node is a machine that holds image or cell data this Plexora reads over the
# network. It is registered here rather than per project because one node
# routinely serves several, and because the token is rotated in one place.
#
# Nothing here ever sends a token back to the browser. The page needs to know
# WHICH nodes exist and whether they answer; the secret is the server's, and a
# settings page that displayed it would put it in a screenshot the first time
# somebody asked for help.


def _node_view(node, resources=None, error=None):
    return {
        "name": node.name,
        "endpoint": node.endpoint,
        "browser_endpoint": node.browser_endpoint,
        "node_id": node.node_id,
        "plexora_version": node.plexora_version,
        "last_seen": node.last_seen,
        "has_token": bool(node.token),
        # Which saved connection set this up, if any. A managed node's address
        # and token are rewritten every session, so editing them by hand is
        # not a repair -- reconnecting is.
        "managed_by": (node.extra or {}).get("managed_by"),
        # "client" for the node on the user's own computer -- see Node.role.
        # Listed so the settings page can say which one that is rather than
        # showing two indistinguishable loopback addresses.
        "role": node.role,
        "reachable": error is None and resources is not None,
        "error": error,
        "resources": resources or [],
    }


@app.route('/settings/nodes')
def settings_nodes():
    """Every registered node, and what each one is serving right now.

    Contacted on load rather than reported from the record, because "is it
    reachable" is the question this page exists to answer and a stored
    `last_seen` answers a different one. Each is probed independently so one
    sleeping laptop does not blank the list.
    """
    from plexora.server.models import nodes as node_registry
    from plexora.server.providers import http as node_http

    listed = []
    # All at once (node_http.hello_each): one dead node costs one budget, not
    # one each.
    nodes = list(node_registry.load_all().values())
    for node, (hello, failed, _ms) in zip(nodes, node_http.hello_each(nodes, timeout=2.5)):
        try:
            if failed is not None:
                raise failed
            listed.append(_node_view(node, hello.get("resources") or []))
        except Exception as exc:
            listed.append(_node_view(node, None, str(exc)))
    return jsonify(nodes=listed)


@app.route('/settings/nodes', methods=['POST'])
def settings_nodes_add():
    """Register a node, after checking that it answers.

    The check is not optional here, unlike in the programmatic API: somebody
    typing an address into a form has no other way to find out they mistyped
    it, and a node that is recorded but wrong produces its first error later,
    in a project, wearing the costume of a broken project.
    """
    from plexora import nodes as node_api

    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    endpoint = (payload.get("endpoint") or "").strip()
    if not name:
        return jsonify(error="Give this node a name -- projects point at it by name."), 400
    if not endpoint:
        return jsonify(error="Enter the address the node is serving on."), 400
    try:
        node = node_api.register_node(
            name, endpoint,
            token=(payload.get("token") or "").strip(),
            browser_endpoint=(payload.get("browser_endpoint") or "").strip() or None,
            # Set only by `plexora connect`, which POSTs here through its own
            # tunnel rather than writing the far side's registry directly. A
            # person filling in the form never sends either of these -- and for
            # `role` that is the right answer: somebody typing an address into
            # this form is describing a machine somewhere else, which is
            # precisely what "client" does not mean.
            managed_by=(payload.get("managed_by") or "").strip() or None,
            role=(payload.get("role") or "").strip() or None,
        )
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        return jsonify(
            error=f"Could not reach a Plexora data node at {endpoint}: {exc}"), 400
    return jsonify(node=_node_view(node, []))


# --------------------------------------------------------------------------
# Telling a node about a file, from the browser
#
# The browser cannot talk to a node directly for this: it has no token (the
# one it gets for tiles is scoped to a URL it was handed, and this is a write),
# and on the layout that matters the node is on the user's own machine while
# the page came from a cluster. So the viewer relays -- which is also the only
# place that knows the node's address and token at all.
#
# Deliberately not under /settings: this is a data-import action a user takes
# from the upload and edit forms, not a setting they configure.
# --------------------------------------------------------------------------


def _relayed(call):
    """Run a node call, turning its failures into ones a form can show."""
    from plexora.server.providers.base import ResourceError, ResourceUnavailable

    try:
        return jsonify(ok=True, resource=call())
    except KeyError as exc:
        return jsonify(error=str(exc).strip("'\"")), 400
    except ResourceUnavailable as exc:
        return jsonify(error=str(exc)), 503
    except ResourceError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        return jsonify(error=str(exc)), 502


@app.route('/nodes/<name>/resources', methods=['POST'])
def node_share_resource(name):
    """Have a node start serving one more file from its own machine.

    Answers with the `node://` locator the form field then holds, and with the
    resource's state -- a mask may still be converting, and the field shows a
    pill and polls rather than letting somebody attach a mask that cannot yet
    serve a tile.
    """
    from plexora import nodes as node_api

    payload = request.get_json(silent=True) or {}
    kind = (payload.get("kind") or "").strip()
    path = (payload.get("path") or "").strip()
    if not path:
        return jsonify(error="Choose a file on that machine."), 400
    from plexora.server.models.import_proposal import _bound_project

    # Replacing, not adding: a registration left over from an abandoned import
    # used to make this refuse the very file it was asked for. See
    # `share_path_replacing`.
    return _relayed(lambda: node_api.share_path_replacing(
        name, kind, path, owner_of=_bound_project))


@app.route('/nodes/<name>/resources/<resource_id>/status')
def node_resource_status(name, resource_id):
    from plexora import nodes as node_api

    return _relayed(lambda: node_api.resource_status(name, resource_id))


@app.route('/nodes/<name>/resources/<resource_id>', methods=['DELETE'])
def node_unshare_resource(name, resource_id):
    """Stop a node serving one resource. Nothing on its disk is touched.

    Sent when a field that had picked a file is pointed somewhere else, so a
    node does not accumulate every path a user browsed past on the way to the
    one they meant.
    """
    from plexora import nodes as node_api

    return _relayed(lambda: node_api.unshare_path(name, resource_id))


@app.route('/settings/nodes/<name>', methods=['DELETE'])
def settings_nodes_remove(name):
    """Forget a node.

    Projects that read from it keep their bindings and will report the node
    unreachable, which is the honest outcome: forgetting an address is not the
    same as deciding a project no longer has a table, and silently unbinding
    every project here would be a much larger action than the button says.
    """
    from plexora import nodes as node_api
    from plexora.server.models.project import all_projects

    using = sorted(
        project.name for project in all_projects()
        if any(binding.node == name for binding in project.resources.values())
    )
    node_api.forget_node(name)
    return jsonify(ok=True, projects_affected=using)


# --------------------------------------------------------------------------
# Web data: the chunk cache for images read from https / s3 / gs / az
# --------------------------------------------------------------------------
#
# Named "Web data" on the page rather than "Remote data" because "Remote
# servers" is already a section, and the two are unrelated: that one runs
# Plexora somewhere else; this one reads bytes from somewhere else into this
# Plexora. See models/remote_sources.py and server/utils/remote_store.py.


@app.route('/settings/webdata')
def settings_webdata():
    """Where the cache is, its budget and usage, every store in it, the
    address book, and which schemes this install can read."""
    from plexora.server.models import remote_sources

    return jsonify(remote_sources.usage())


@app.route('/settings/webdata', methods=['POST'])
def settings_webdata_budget():
    """`{budget_gb}` -> the new budget, applied now (evicting if over)."""
    from plexora.server.models import remote_sources

    payload = request.get_json(silent=True) or {}
    try:
        gigabytes = float(payload.get('budget_gb'))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="Give the budget in gigabytes."), 400
    if os.environ.get(paths.ENV_REMOTE_CACHE_BYTES):
        return jsonify(ok=False, error=(
            f"{paths.ENV_REMOTE_CACHE_BYTES} is set in this server's environment "
            "and overrides this setting.")), 409
    try:
        remote_sources.set_budget(int(gigabytes * 1024 ** 3))
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    return jsonify(ok=True, **remote_sources.usage())


@app.route('/settings/webdata/clear', methods=['POST'])
def settings_webdata_clear():
    """`{source?}` -> empty the whole cache, or one store's part of it."""
    from plexora.server.models import remote_sources

    payload = request.get_json(silent=True) or {}
    remote_sources.clear(payload.get('source') or None)
    return jsonify(ok=True, **remote_sources.usage())


@app.route('/settings/webdata/pin', methods=['POST'])
def settings_webdata_pin():
    """`{source}` (a URL) -> start making that store available offline."""
    from plexora.server.models import remote_sources
    from plexora.server.providers.base import RemoteUnreachable, is_remote_locator

    payload = request.get_json(silent=True) or {}
    source = str(payload.get('source') or '').strip()
    if not is_remote_locator(source):
        return jsonify(ok=False, error="Give the web address of the store."), 400
    try:
        record = remote_sources.start_pin(source)
    except remote_sources.OverBudget as exc:
        return jsonify(ok=False, error=str(exc), estimate=exc.estimate,
                       pinned=exc.pinned, budget=exc.budget), 409
    except RemoteUnreachable as exc:
        return jsonify(ok=False, error=str(exc)), 503
    except Exception as exc:  # noqa: BLE001 -- said on the page
        return jsonify(ok=False, error=str(exc)), 400
    return jsonify(ok=True, job=record), 202


@app.route('/settings/webdata/unpin', methods=['POST'])
def settings_webdata_unpin():
    """`{source}` (a URL or store id) -> stop keeping it offline; the bytes
    stay cached until they are evicted like any others."""
    from plexora.server.models import remote_sources

    payload = request.get_json(silent=True) or {}
    source = str(payload.get('source') or '').strip()
    if not source:
        return jsonify(ok=False, error="Say which store."), 400
    remote_sources.unpin(source)
    return jsonify(ok=True, **remote_sources.usage())


@app.route('/settings/webdata/sources/<store_id>', methods=['DELETE'])
def settings_webdata_remove(store_id):
    """Stop, unpin and evict one store."""
    from plexora.server.models import remote_sources

    remote_sources.remove_source(store_id)
    return jsonify(ok=True, **remote_sources.usage())


@app.route('/settings/webdata/jobs')
def settings_webdata_jobs():
    """Warm jobs of one sample (`?sample=`), or every offline job."""
    from plexora.server.models import remote_sources

    return jsonify(jobs=remote_sources.jobs(request.args.get('sample') or None))


@app.route('/settings/webdata/options')
def settings_webdata_options():
    from plexora.server.models import remote_sources

    return jsonify(options=remote_sources.list_options())


@app.route('/settings/webdata/options', methods=['POST'])
def settings_webdata_options_save():
    """`{prefix, endpoint_url?, anon?, profile?, region?, account_name?,
    label?}`. Never a key or a secret: anything not in that list is dropped."""
    from plexora.server.models import remote_sources

    payload = request.get_json(silent=True) or {}
    try:
        stored = remote_sources.set_options(payload.get('prefix'), payload)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    return jsonify(ok=True, stored=stored, options=remote_sources.list_options())


@app.route('/settings/webdata/options', methods=['DELETE'])
def settings_webdata_options_delete():
    from plexora.server.models import remote_sources

    payload = request.get_json(silent=True) or {}
    removed = remote_sources.delete_options(str(payload.get('prefix') or ''))
    return jsonify(ok=removed, options=remote_sources.list_options())
