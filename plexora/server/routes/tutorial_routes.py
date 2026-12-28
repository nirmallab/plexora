"""Guided Tutorials over HTTP (plexora/server/tutorials.py; the page side is services/tutorials.js).

    GET  /tutorials?ds=<project>             the catalogue for this page, with the user's standing
    GET  /tutorials/<id>?ds=<project>        one tutorial resolved for this page, its progress and state
    GET  /tutorials/<id>/thumbnail           its video thumbnail (shipped beside its YAML)
    PUT  /tutorials        {ops: [...]}       progress (settings.json), merged under the settings lock
    GET  /tutorials/find?q=...&ds=<project>  tutorials and steps that answer a question (Plexora AI)
    /samples/v1/...                          the sample project a tutorial can open (below)

`ds` is the project the page has open, or absent on the home page; it is what lets a tutorial drop the
mask stage on a project with no mask, or say what is missing.
"""

from flask import jsonify, request, send_file

from plexora import app
from plexora.server import tutorials
from plexora.telemetry import telemetry


def _ctx():
    return tutorials.Context(app, (request.args.get("ds") or "").strip() or None)


@app.route('/tutorials', methods=['GET'])
def tutorials_catalog():
    return jsonify(tutorials.catalog(_ctx()))


@app.route('/tutorials/find', methods=['GET'])
def tutorials_find():
    return jsonify(results=tutorials.find(request.args.get("q") or "", _ctx()))


@app.route('/tutorials/<tutorial_id>', methods=['GET'])
def tutorials_one(tutorial_id):
    ctx = _ctx()
    try:
        resolved = tutorials.resolve(tutorial_id, ctx)
    except tutorials.UnknownTutorial:
        return jsonify(success=False, error=f"no tutorial {tutorial_id!r}"), 404
    progress = tutorials.read_progress()
    return jsonify(guide=resolved, progress=progress, state=tutorials.static_state(resolved, ctx))


@app.route('/tutorials/<tutorial_id>/thumbnail', methods=['GET'])
def tutorials_thumbnail(tutorial_id):
    """The tutorial's video thumbnail, which ships beside its YAML: the card shows it without asking YouTube."""
    path = tutorials.thumbnail_path(tutorial_id, app)
    if path is None:
        return jsonify(success=False, error=f"no thumbnail for {tutorial_id!r}"), 404
    return send_file(path, max_age=86400)


def _count(ops):
    """A tutorial started, finished or left, for the usage counts: never which one. A finished tutorial
    taken again saves a restart and a start together, which is one start; a resumed one saves neither."""
    try:
        kinds = [op["op"] for op in ops]
        if "start" in kinds or "restart" in kinds:
            telemetry.use("app.tutorial.start", driver="ui")
        for op in ops:
            if op["op"] == "exit":
                telemetry.use("app.tutorial.finish" if op.get("finished") else "app.tutorial.skip", driver="ui")
    except Exception:  # noqa: BLE001 -- counting never fails a save
        pass


@app.route('/tutorials', methods=['PUT'])
def tutorials_save():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(success=False, error="expected an object"), 400
    try:
        progress = tutorials.apply_ops(payload.get("ops"), app)
    except tutorials.UnknownTutorial as exc:
        return jsonify(success=False, error=f"no tutorial {exc.args[0]!r}"), 404
    except tutorials.InvalidOps as exc:
        return jsonify(success=False, error=str(exc)), 400
    _count(payload["ops"])
    return jsonify(success=True, progress=progress)


# -- sample projects (plexora/samples.py) -----------------------------------------------------------------------
#
#     GET  /samples/v1/status                        every sample, whether it is here, the running job
#     POST /samples/v1/install  {sample, fresh?, fetch_only?}  download, check and import one (a job; poll
#                                                     status); fetch_only stops after the download
#     POST /samples/v1/install/cancel


@app.route('/samples/v1/status', methods=['GET'])
def samples_status():
    from plexora import samples

    return jsonify(samples.describe())


@app.route('/samples/v1/install', methods=['POST'])
def samples_install():
    from plexora import samples

    payload = request.get_json(silent=True) or {}
    try:
        job = samples.install(str(payload.get("sample") or ""), fresh=bool(payload.get("fresh")),
                              fetch_only=bool(payload.get("fetch_only")))
    except samples.UnknownSample:
        return jsonify(success=False, error="no such sample"), 404
    return jsonify(success=True, job=job)


@app.route('/samples/v1/install/cancel', methods=['POST'])
def samples_cancel():
    from plexora import samples

    return jsonify(success=True, job=samples.cancel())
