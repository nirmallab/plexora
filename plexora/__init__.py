import multiprocessing

multiprocessing.freeze_support()

from flask import Flask, jsonify, request
from pathlib import Path

import hmac
import os
import threading

# Cap every numeric thread pool at this process's REAL CPU allocation, and do
# it here -- before anything numeric is imported -- so the environment
# variables OpenBLAS/MKL/OpenMP read at load time are already in place.
#
# This replaces a bare `threadpool_limits()`, which capped nothing: threadpoolctl
# only applies a limit when one is passed, so that call's only effect was to
# force the BLAS libraries to load. That effect mattered (it is what stops two
# request threads racing to load them and deadlocking) and is preserved --
# configure_thread_pools() calls threadpool_limits with a real limit, which
# loads them just the same.
#
# See plexora._resources for why os.cpu_count() is the wrong question here: on
# a 2-core SLURM allocation carved out of a 64-core node it reports 64, and the
# resulting oversubscription is what buried the server on HMS O2.
from plexora._resources import configure_thread_pools

configure_thread_pools()

# Where data lives is `plexora.paths`' business, and it is resolved on demand
# rather than here. This module used to compute `data_path` at import, whose
# last fallback was relative to the current working directory -- see that
# module's docstring for why that had to go, and why nothing may snapshot the
# answer into a module constant again.


# Re-exported under its historical name because server_cli.py imports it from
# here. `plexora._url` is a leaf module -- it imports nothing from this package
# -- so pulling it in mid-initialisation is safe.
from plexora._url import clean_prefix as _clean_base_url
from plexora import _guard

# The installed distribution's version. Read from package metadata rather than
# duplicated here, so pyproject.toml stays the one place a release bumps.
from importlib.metadata import PackageNotFoundError as _PackageNotFoundError
from importlib.metadata import version as _distribution_version

try:
    __version__ = _distribution_version("plexora")
except _PackageNotFoundError:  # a source checkout that was never installed
    __version__ = "0"

#: Where the entry URL's `?token=` is remembered for the rest of the session --
#: the historical name. The cookie is now named per port
#: (`_guard.auth_cookie_name`); this one is still accepted when read.
AUTH_COOKIE = _guard.LEGACY_COOKIE

#: GET routes that change something, judged as writes by the browser guard.
_ACTING_GETS = frozenset({"settings_remotes_askpass_answer", "volume_prepare"})

#: Responses that carry a credential and must never sit in a cache.
_NEVER_CACHED = frozenset({"resource_routing", "settings_remotes_askpass_prompt",
                           "settings_remotes_askpass_answer"})


def _env_list(name):
    """A comma-separated environment variable as a list; None when unset."""
    raw = os.environ.get(name)
    if raw is None:
        return None
    return [part.strip() for part in raw.split(",") if part.strip()]


def _refused(message):
    return (message + "\n", 403, {"Content-Type": "text/plain; charset=utf-8"})

#: What the unavailable-resource handler has already said, and the load it said
#: it for. One screenful of the viewer is dozens of tile requests and every one
#: of them fails the same way against the same absent machine, so the sentence
#: is logged once and the rest are quiet.
_said_unavailable = set()
_said_for_generation = None
_said_lock = threading.Lock()


def _say_unavailable_once(message, context=""):
    """Log `message` (a warning) unless this load of a project already has.

    Keyed on `data_model.load_generation` rather than cleared on a timer:
    reloading is the only thing that re-reads a project's bindings, so it is
    exactly when "is that node here" can have a different answer -- which is
    the same reason the tile cache keys on it.

    `context` rides along on the line without joining the key, so the line
    names one of the requests that hit this rather than standing for none of
    them.
    """
    global _said_for_generation

    # Local, like every other import of the server package in this module: it
    # imports this one back, and this runs long after both are built anyway.
    from plexora.server.models import data_model

    with _said_lock:
        if data_model.load_generation != _said_for_generation:
            _said_for_generation = data_model.load_generation
            _said_unavailable.clear()
        if message in _said_unavailable:
            return
        _said_unavailable.add(message)
    import logging

    logging.getLogger(__name__).warning("%s", f"{context} -- {message}" if context else message)


#: Serialises the first `plexora.app`: two threads asking at once must not
#: build two apps (the second would have no core routes; see create_app).
_app_lock = threading.RLock()


def create_app(plugins=None):
    """Build the Flask app, then register the core routes and whichever
    plugins this process activates.

    `global app` is assigned immediately after constructing Flask(...) --
    before the route-module imports below -- because those modules do
    `from plexora import app` themselves; if the module-level
    `app` attribute didn't exist yet at that point (e.g. only assigned via
    `app = create_app()` after this function returns), that import would
    fail on a partially-initialized package.

    In practice this is called exactly once, by the first `plexora.app`
    (the module `__getattr__` at the bottom of this file) -- so `import
    plexora` alone builds nothing, which a headless import (a script, the
    MCP server, the website's Python worker) does not want to pay for. It's
    a factory (rather than a bare module-level Flask()) so plugins can be
    chosen before route registration happens. Calling it a second time in
    one interpreter does NOT rebuild the app: the route modules below are
    already in sys.modules, so their @app.route decorators never run again
    and the second app comes back with no core routes at all.
    """
    global app
    # static_folder is None on purpose. It used to be "data", which Flask
    # resolves against the PACKAGE directory -- so it pointed at
    # site-packages/plexora/data whatever the data root actually was, and in
    # the old dev layout (where those happened to be the same directory) it
    # served the entire data tree from `/data/<path:filename>`. Nothing ever
    # used it: no template calls url_for('static'), no client code requests
    # /data/, and tiles go through /generated/data/... instead.
    app = Flask(__name__, template_folder=Path("client/templates"), static_folder=None)
    # Every page carries the documentation site's address (base.html puts it
    # on <body>), so the Help menu and each tool's help read one constant.
    from plexora.links import DOCS_URL, PRICING_URL

    app.jinja_env.globals["docs_url"] = DOCS_URL
    app.jinja_env.globals["pricing_url"] = PRICING_URL
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.config["CLIENT_PATH"] = app.root_path + "/client/"
    # Read from the environment as well as being settable afterwards. It used
    # to be set only by run.py, from its second positional argv -- so the flag
    # (which drives the import page's path hints) was silently False for every
    # other way of starting the server, including the console script the
    # container could otherwise use.
    app.config["IS_DOCKER"] = os.environ.get("PLEXORA_DOCKER", "").lower() in ("1", "true", "yes")
    app.config["PLEXORA_BASE_URL"] = _clean_base_url(os.environ.get("PLEXORA_BASE_URL", ""))
    app.config["PLEXORA_NOTEBOOK_MODE"] = os.environ.get("PLEXORA_NOTEBOOK_MODE", "").lower() in ("1", "true", "yes")
    # Whether this server is the one the desktop app started (`plexora
    # --desktop`). Pages read it to offer "Open in Browser" and to prefer the
    # shell's own dialogs; routes read it to answer `/desktop/info` honestly.
    app.config["PLEXORA_DESKTOP"] = os.environ.get("PLEXORA_DESKTOP", "").lower() in ("1", "true", "yes")
    # The server token. Minted by every launcher that starts a viewer for a
    # person (`plexora`, `--desktop`, `--ood`, `--remote`) and read here from
    # the environment, which is also how a restart after an update and a
    # notebook sidecar inherit it. Empty means no token: the Docker image
    # (deliberately 0.0.0.0, deliberately shared), a loopback notebook sidecar
    # (an iframe on another site, where a SameSite cookie never arrives) and
    # `--no-token`. Those rely on the browser guard below instead.
    app.config["PLEXORA_AUTH_TOKEN"] = os.environ.get("PLEXORA_AUTH_TOKEN", "")
    # How long the browser keeps the token's cookie. None = until the browser
    # closes, the right answer for a token minted per launch; a launcher that
    # reuses one token across launches (`plexora`, see cli.server_token) sets a
    # lifetime so a pinned tab survives the server restarting.
    app.config["PLEXORA_AUTH_COOKIE_MAX_AGE"] = None
    # Host names a loopback-bound viewer answers besides IP literals and
    # localhost. None = no Host check at all, which is what a viewer bound to
    # a network address (Docker, --bind-node) and every bare create_app() get;
    # the launchers that bind loopback switch it on with a list.
    app.config["PLEXORA_TRUSTED_HOSTS"] = _env_list("PLEXORA_TRUSTED_HOSTS")
    # Origins whose writes are accepted although the browser calls them
    # another site -- a reverse proxy that rewrites the Host on the way in.
    app.config["PLEXORA_ALLOWED_ORIGINS"] = _env_list("PLEXORA_ALLOWED_ORIGINS") or []
    # Whether a page on another origin may frame the viewer. Notebook mode
    # implies it (the sidecar is always framed by the notebook's own origin);
    # the launchers set it for hosted notebooks (Colab, a hub's proxy).
    app.config["PLEXORA_ALLOW_FRAMING"] = os.environ.get(
        "PLEXORA_ALLOW_FRAMING", "").lower() in ("1", "true", "yes")

    # Every hook below is registered unconditionally and consults app.config
    # per request, NOT registered only when a setting is on: create_app() runs
    # once per interpreter (see the docstring), so a second call cannot add
    # one later -- a test, or any caller that sets the token after import,
    # would silently get an unguarded app.
    @app.before_request
    def require_trusted_host():
        """Refuse a Host a loopback viewer does not have (DNS rebinding).

        Skipped when a token is set: a rebound name is a different host to the
        browser, so it never carries this viewer's cookie, and the token check
        refuses it anyway.
        """
        trusted = app.config.get("PLEXORA_TRUSTED_HOSTS")
        if trusted is None or app.config.get("PLEXORA_AUTH_TOKEN"):
            return None
        if _guard.trusted_host(request.host, trusted):
            return None
        return _refused(
            f"This viewer does not answer to the name {_guard.host_name(request.host)!r}. "
            "Open it at the address printed in your terminal "
            "(or start it with --allowed-host NAME)."
        )

    @app.before_request
    def refuse_cross_site_writes():
        """Refuse a write another web page made the browser send.

        See plexora._guard for what passes. The two GETs that act -- the
        askpass answer, and preparing a volume -- are judged as writes.
        """
        reason = _guard.cross_site_refusal(
            request.method, request.headers,
            acting=request.endpoint in _ACTING_GETS,
            allowed_origins=app.config.get("PLEXORA_ALLOWED_ORIGINS") or (),
        )
        if reason is None:
            return None
        return _refused(f"Refused {reason}: Plexora only accepts changes made "
                        "from its own pages.")

    @app.before_request
    def require_auth_token():
        expected = app.config.get("PLEXORA_AUTH_TOKEN") or ""
        if not expected:
            return None
        if _token_supplied(expected):
            return None
        # Nothing is exempt, health checks included: whoever started this
        # server knows the token and passes it, and a same-node neighbour is
        # precisely who the token is keeping out.
        return _refused(
            "This viewer requires a token. Use the exact link printed in your "
            "notebook or terminal (it ends in ?token=...)."
        )

    def _token_supplied(expected):
        candidates = (
            request.args.get("token"),
            request.headers.get(_guard.TOKEN_HEADER),
            request.cookies.get(_guard.auth_cookie_name(request.host)),
            request.cookies.get(_guard.LEGACY_COOKIE),
        )
        return any(value and hmac.compare_digest(str(value), str(expected))
                   for value in candidates)

    @app.after_request
    def remember_auth_token(response):
        """Trade the URL's token for a cookie, so only the entry URL carries it.

        Every asset, tile and API call the page then makes rides the cookie
        instead, which keeps the token out of the query string of hundreds of
        requests -- and means the viewer survives navigation inside the app.

        Scoped to this server's own mount path, not "/": under Open OnDemand
        every job on the cluster is proxied through one portal origin, so a
        cookie at "/" would be sent to -- and overwritten by -- every other
        Plexora and every other OnDemand app the user opens. Named per port
        for the same reason on a laptop: see _guard.auth_cookie_name.
        """
        expected = app.config.get("PLEXORA_AUTH_TOKEN") or ""
        supplied = request.args.get("token") or ""
        if expected and supplied and hmac.compare_digest(str(supplied), str(expected)):
            response.set_cookie(
                _guard.auth_cookie_name(request.host),
                expected,
                max_age=app.config.get("PLEXORA_AUTH_COOKIE_MAX_AGE"),
                httponly=True,
                samesite="Lax",
                secure=request.is_secure,
                path=app.config.get("PLEXORA_BASE_URL") or "/",
            )
        return response

    @app.after_request
    def add_security_headers(response):
        """The headers that cost nothing and close whole classes of mistake.

        nosniff: a tile, a CSV or an uploaded file is never re-read as script.
        Referrer-Policy: a page's URL -- a project path, an entry URL's token
        -- never leaves for another site in a Referer.
        X-Frame-Options: no other site frames the viewer to steer clicks,
        except where being framed is the point: a notebook sidecar is always
        on another origin than the notebook embedding it, and hosted
        notebooks frame what they proxy. A framing page there still cannot
        read the HttpOnly cookie or anything inside the frame.
        """
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "same-origin")
        if not (app.config.get("PLEXORA_NOTEBOOK_MODE")
                or app.config.get("PLEXORA_ALLOW_FRAMING")):
            headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        if request.endpoint in _NEVER_CACHED:
            headers["Cache-Control"] = "no-store"
        return response

    # The one failure the provider layer is built to survive, answered as one.
    #
    # `ResourceUnavailable` means a machine did not answer -- a laptop asleep, a
    # tunnel dropped, a compute job ended, a node disconnected -- and it arrives
    # already carrying the sentence its owner should read. Unhandled, Flask
    # called that a 500 and logged the whole traceback, and since the viewer
    # asks for one tile at a time, a single screenful of a project on a vanished
    # node buried the terminal in dozens of identical stacks. None of it was
    # news: the node is named in the first line, and `/resource_status` has
    # already put the same sentence on screen with the button that fixes it.
    #
    # 503 rather than 500 because the condition is temporary by definition, and
    # rather than 404 because the resource has not gone -- the road to it has.
    # The answer is JSON because only routes that read data can arrive here;
    # rendering a page touches no resource.
    from plexora.server.providers.base import ResourceUnavailable

    @app.errorhandler(ResourceUnavailable)
    def resource_unavailable(exc):
        # The path goes in the line but not in the key: one request stands for
        # the screenful, and keying on it would print every one of them.
        _say_unavailable_once(str(exc), f"{request.method} {request.path}")
        from plexora.telemetry import telemetry

        telemetry.count("server.summary", "unavailable_503")
        return jsonify(success=False, error=str(exc), node=exc.node,
                       unavailable=True), 503

    # A build or read the website's tab cannot hold (server/utils/tab_room.py):
    # refused before it started, with the sentence already said on the page.
    # 507 (Insufficient Storage) because that is what it is -- not a fault.
    from plexora.server.utils.tab_room import TooLargeForTab

    @app.errorhandler(TooLargeForTab)
    def too_large_for_tab(exc):
        return jsonify(success=False, error=str(exc), tab_limit=True), 507

    # Imported here (not at module top) purely for their route-registration
    # side effects -- see the docstring above for why `app` must already be
    # assigned by this point.
    from plexora.server.routes import page_routes, data_routes, import_routes, browse_routes, transfer_routes, tool_routes, system_routes, project_routes, bundle_routes, dataset_routes, settings_routes, gcloud_routes, desktop_routes, drop_routes, update_routes, contribution_routes
    # Optional, anonymous usage telemetry (plexora/telemetry). Its routes answer
    # whatever the mode, and nothing in the app depends on them.
    from plexora.server.routes import telemetry_routes
    # Guided Tutorials (plexora/server/tutorials.py): the catalogue, one
    # tutorial resolved for a page, and each user's progress in settings.json.
    from plexora.server.routes import tutorial_routes
    # Volumes (plexora/server/volume): what a z-stack is and where the viewer
    # was in it. Pixels come down the ordinary tile route with `view=`.
    from plexora.server.routes import volume_routes
    # A dataset from a folder: scan it, match its files, create the projects.
    from plexora.server.routes import dataset_scan_routes
    # Surfaces (plexora/server/surface): meshes of a volume, kept as layers.
    from plexora.server.routes import surface_routes
    from plexora.server.models import data_model, database_model
    from plexora.server import plugins as plugin_registry

    # The viewer control plane for external agents (plexora/agent): open tabs
    # register and long-poll here, and an agent's MCP process sends them
    # commands. A Blueprint under /agent/v1 so it can carry its own guard --
    # see agent_routes.
    from plexora.server.routes.agent_routes import agent_bp
    app.register_blueprint(agent_bp, url_prefix="/agent/v1")
    # Plexora AI conversations (plexora/ai/harness): the chat panel's wire,
    # guarded by the ai:chat entitlement -- see ai_chat_routes.
    from plexora.server.routes.ai_chat_routes import ai_chat_bp
    app.register_blueprint(ai_chat_bp, url_prefix="/ai/v1")
    # Licensing (plexora/licensing): Settings > Account and the Pro-feature
    # modal. Nothing Free calls it; its mutations answer this machine only.
    from plexora.server.routes.license_routes import license_bp
    app.register_blueprint(license_bp)
    # Bug reports and feature requests (the navbar's feedback menu), relayed
    # to the platform with this device's certificate. Writes nothing here.
    from plexora.server.routes.feedback_routes import feedback_bp
    app.register_blueprint(feedback_bp)
    # Plexora AI runs from the viewer (plexora/ai/harness): the `ai.*`
    # capabilities over HTTP, behind the `ai` entitlement and this machine.
    from plexora.server.routes.ai_routes import ai_bp
    app.register_blueprint(ai_bp, url_prefix="/ai/v1")
    # Magic select (plexora/vision): click-to-outline for the ROI and QC
    # panels. Core so core JavaScript may call it; Free, writes nothing.
    from plexora.server.routes.segment_routes import segment_bp
    app.register_blueprint(segment_bp, url_prefix="/segment/v1")

    # `plugins is None` means "not passed, consult PLEXORA_PLUGINS", which in
    # turn distinguishes unset (activate everything installed) from "" (a
    # deliberate core-only build). A truthy check here would collapse those.
    plugin_registry.install(app, plugins)

    # Last, so every route -- core's and each plugin's -- is known when the
    # hooks name one. Registered whatever the telemetry mode: the
    # Server-Timing header on tiles is for the browser's devtools too, and a
    # mode change later must not need a second create_app().
    from plexora.telemetry import flask_hooks
    flask_hooks.install(app)

    # Every request an outermost call: on a runtime without threads, the work
    # a request queued runs once it has been answered (plexora._work).
    from plexora import _work

    app.wsgi_app = _work.wsgi(app.wsgi_app)

    return app


def get_config():
    """Every project this user can open, merged across the roots.

    Thin wrapper over the project registry, kept because a great deal of the
    route layer already calls it. The merge -- and the rule that the user's own
    root wins a name collision with a shared one -- lives in project.py, which
    is the module that knows how to read a config.json safely.
    """
    # Imported here rather than at module scope: project.py is part of the
    # server package, which imports this module back.
    from plexora.server.models.project import Project

    return Project.load_all()


def get_config_names():
    """The names `get_config()` has, in its order, without parsing every
    root's config.json again for them (`project.config_names`): every page's
    context asks (page_routes.template_data)."""
    from plexora import paths
    from plexora.server.models.project import config_names

    names: list = []
    seen: set = set()
    for root in paths.roots():
        for name in config_names(paths.config_path(root)):
            if name not in seen:
                seen.add(name)
                names.append(name)
    return names


#: Arguments to `view()` that describe DATA rather than the viewer.
#:
#: Their presence is what turns `view(name)` -- open a project that already
#: exists -- into `view(name, image=..., adata=...)` -- register this and then
#: open it. Listed rather than inferred so the split is one thing to read, and
#: so a typo'd viewer argument is a TypeError from the viewer rather than being
#: swallowed as data.
_DATA_ARGUMENTS = frozenset({
    "image", "segmentation", "adata", "table",
    "sdata", "sdata_table", "sdata_image", "sdata_labels",
    "channel_names", "coordinate_source", "obsm_key", "x", "y",
    "feature_source", "layer", "feature_obs_columns", "obs_id_field",
    "celltype_column", "subset_by", "subset_value", "apply_log_transform",
    "pixel_size", "image_type", "segmentation_mode",
    "axes", "z_step", "frame_interval",
})


def view(datasource=None, **kwargs):
    """Open a notebook-displayable viewer on `datasource`.

    In a Jupyter cell, making this the last expression starts a server and
    displays the viewer in an iframe.

    `datasource` may be left out when data is given: the project is named
    after the image file, as the Import dialog would name it, and calling
    again with the same data refreshes that project. Only opening an
    existing project needs its name.

    Called with a name alone, it opens a project that already exists.
    Called with data as well -- an image, a table, an AnnData, a
    SpatialData object -- it registers that data under `datasource` first,
    exactly as `plexora.register_memory_datasource` does, and then opens
    the viewer on it. Each of `image`, `segmentation` and the table may be
    a path or an in-memory object; a path is read from disk as it always
    was, and an object is served out of this kernel, so nothing is written
    and `viewer.refresh(adata)` shows the next round of annotation.

    `**kwargs` accepts two kinds of keyword, freely mixed:

    - Data arguments -- `image`, `segmentation`, `adata`, `table`, `sdata`,
      `sdata_table`, `sdata_image`, `sdata_labels`, `channel_names`,
      `coordinate_source`, `obsm_key`, `x`, `y`, `feature_source`, `layer`,
      `feature_obs_columns`, `obs_id_field`, `celltype_column`,
      `subset_by`, `subset_value`, `apply_log_transform`, `pixel_size`,
      `image_type`, `segmentation_mode`, `axes`, `z_step`, `frame_interval`
      -- are what
      `plexora.register_memory_datasource` accepts, and documents.
      `to_disk=True` writes a live AnnData to an `.h5ad` and registers that
      file instead of serving the object from memory -- worth asking for
      when the project should outlive this kernel.
    - Viewer options -- `tool`, `overlay`, `channels`, `height`, `width`,
      `proxy`, `base_url`, `plugins`, `data_dir`, `start` -- are what
      `plexora.PlexoraViewer` accepts, and documents.

    `tool`, `overlay` and `channels` say what the viewer should already be
    showing when it appears -- which plugin panel is open, which column is
    drawn over the cells, which image channels are on. All three are
    EPHEMERAL: they belong to this one viewer and are never written to the
    project, so the project's saved channels and overlay are exactly what
    a plain `plexora.view(name)` restores.

    Args:
        datasource (str): The project's name. Registered first when
            `**kwargs` includes a data argument; opened as-is otherwise.
        **kwargs: Data arguments and viewer options, described above.

    Returns:
        PlexoraViewer: The viewer. Its server starts, and it displays,
        when it is shown or returned as a cell's last expression.

    Example:
        ```python runnable
        import plexora

        viewer = plexora.view("quicklook", image="slide.ome.tif", start=False)
        ```

    See Also:
        plexora.PlexoraViewer, plexora.register_memory_datasource, plexora.import_sample
    """
    from plexora.jupyter import PlexoraViewer
    from plexora.telemetry import telemetry

    telemetry.ensure_library()
    telemetry.count("function.summary", "n", source="python", fn="view")
    data = {key: kwargs.pop(key) for key in list(kwargs) if key in _DATA_ARGUMENTS}
    if datasource is None:
        if not data:
            raise TypeError("view() needs a project name, or data (image=, adata=, ...) "
                            "to register one from")
        from plexora.memory import infer_project_name

        datasource = infer_project_name(data.get("image"), kwargs.get("data_dir"))
    if kwargs.pop("to_disk", False):
        return PlexoraViewer.from_anndata(
            datasource, data.pop("image", None), to_disk=True, **data, **kwargs)
    if data:
        return PlexoraViewer.from_memory(datasource, **data, **kwargs)
    return PlexoraViewer(datasource=datasource, **kwargs)


#: Public API reached through `plexora.<name>`, and the module each lives in.
#:
#: Resolved lazily by `__getattr__` below rather than imported here, and that is
#: load-bearing rather than tidiness: `plexora.nodes` pulls in the adapter
#: inspection layer, which pulls in anndata, and a core build importing anndata
#: is exactly what tests/test_plugin_boundary.py exists to prevent. Nobody pays
#: for a module they do not name.
_PUBLIC_API = {
    "register_node": "plexora.nodes",
    "forget_node": "plexora.nodes",
    "list_nodes": "plexora.nodes",
    "node_resources": "plexora.nodes",
    "attach_table": "plexora.nodes",
    "attach_image": "plexora.nodes",
    "attach_segmentation": "plexora.nodes",
    "detach": "plexora.nodes",
    "inspect_table": "plexora.nodes",
    "register_datasource": "plexora.datasource",
    "register_anndata_datasource": "plexora.datasource",
    "register_spatialdata_datasource": "plexora.datasource",
    "register_image_datasource": "plexora.datasource",
    "register_memory_datasource": "plexora.memory",
    # Datasets and the progressive project API. Lazy for the same reason
    # everything above it is: `plexora.datasets` reaches the adapters, and a
    # core build importing anndata is what test_plugin_boundary.py prevents.
    "create_dataset": "plexora.datasets",
    "create_project": "plexora.datasets",
    # A dataset from a folder: plan what goes together, then register it.
    "plan_dataset": "plexora.datasets",
    "create_dataset_from_directory": "plexora.datasets",
    # Detection-first registration: point at files or a run folder and let
    # Plexora work out what they are. `create_project` is the same thing with
    # the roles named -- see its docstring for when each reads better.
    "import_sample": "plexora.datasets",
    "add_layers": "plexora.datasets",
    "configure_project": "plexora.datasets",
    "project_manifest": "plexora.datasets",
    "project_from_spec": "plexora.datasets",
    # `list_datasets` and not `datasets`, which would shadow the submodule the
    # moment anybody wrote `from plexora import datasets`.
    "list_datasets": "plexora.datasets",
    "dataset": "plexora.datasets",
    "Dataset": "plexora.datasets",
    "DatasetCreateError": "plexora.datasets",
    "PROJECT_SPEC_KEYS": "plexora.datasets",
    # What `view()` returns, and what it raises when the viewer server will
    # not start. Named here so a notebook can construct or catch them without
    # reaching into `plexora.jupyter`.
    "PlexoraViewer": "plexora.jupyter",
    "ServerStartError": "plexora.jupyter",
}


def __getattr__(name):
    """The public API, imported on first use (see `_PUBLIC_API`), and `app`,
    built on first use (see `create_app`)."""
    if name == "app":
        return _built_app()
    import importlib.util

    module = _PUBLIC_API.get(name)
    if module is None:
        # A submodule not imported yet: `plexora.datasource.register_...`
        # after a bare `import plexora` worked when importing the package built
        # the app (which imported them all), and must keep working now it does
        # not.
        try:
            found = not name.startswith("__") and importlib.util.find_spec(f"{__name__}.{name}")
        except (ImportError, ValueError):  # a stand-in in sys.modules (a test's)
            found = None
        if found:
            return importlib.import_module(f"{__name__}.{name}")
        raise AttributeError(f"module 'plexora' has no attribute {name!r}")

    value = getattr(importlib.import_module(module), name)
    if callable(value) and not isinstance(value, type):
        value = _counted(name, value)
    globals()[name] = value
    return value


def _counted(name, function):
    """`function`, counted for optional telemetry as `source=python`: its
    public name, whether it raised, and a duration band -- never arguments.
    Wrapped once, at first resolution; a no-op when telemetry is off."""
    import functools
    from time import perf_counter

    @functools.wraps(function)
    def counted(*args, **kwargs):
        from plexora.telemetry import telemetry

        telemetry.ensure_library()
        if not telemetry.enabled:
            return function(*args, **kwargs)
        started = perf_counter()
        failed = True
        try:
            result = function(*args, **kwargs)
            failed = False
            return result
        finally:
            ms = (perf_counter() - started) * 1000.0
            telemetry.count("function.summary", "n", source="python", fn=name)
            telemetry.observe("function.summary", "ms", ms, source="python", fn=name)
            if failed:
                telemetry.count("function.summary", "err", source="python", fn=name)

    return counted


def _built_app():
    """The Flask app, built by the first caller to ask. `create_app` sets the
    module global itself, before importing a route module, so this runs once;
    a build that fails leaves no half-built app behind for the next asker."""
    with _app_lock:
        built = globals().get("app")
        if built is not None:
            return built
        try:
            return create_app()
        except BaseException:
            globals().pop("app", None)
            raise


def __dir__():
    return sorted(set(globals()) | set(_PUBLIC_API) | {"app"})


# Before anything can write, because the first write is a request or an API
# call away. Windows only, so this is where Windows pays for importing zarr; see
# `plexora._transient_locks` for what Windows refuses and why.
from plexora._transient_locks import install_zarr_retry  # noqa: E402

install_zarr_retry()
