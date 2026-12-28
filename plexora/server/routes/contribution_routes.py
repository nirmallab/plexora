"""The Research contribution card of a project's edit page (plexora/contribution).

Every step is a person's press: preview, allow, send, withdraw. Nothing here is
called by a page load except the status, which reads two small records.
"""

import functools

from flask import Response, jsonify, request

from plexora import app
from plexora.contribution import permission, record, service
from plexora.contribution.permission import NotAllowed
from plexora.server.models.project import Project


def _answered(route):
    """The project, and a refusal as a sentence."""
    @functools.wraps(route)
    def run(name, **kwargs):
        project = Project.find(name)
        if project is None:
            return jsonify(success=False, error="Unknown project"), 404
        try:
            return route(project, **kwargs)
        except NotAllowed as exc:
            return jsonify(success=False, code=exc.code, error=str(exc)), 403
        except service.SendFailed as exc:
            return jsonify(success=False, code="send_failed", error=str(exc)), 502
    return run


def _entry(entry):
    return {k: entry.get(k) for k in ("id", "at", "terms", "counts", "bytes", "status", "withdrawn_at")}


def _state(project, terms):
    return {"success": True, "terms": terms, "clinical": record.clinical(project),
            "enabled": record.enabled(project.name, terms),
            "sent": [_entry(e) for e in record.sent(project.name)]}


@app.route('/project/<string:name>/contribution')
@_answered
def contribution_status(project):
    # With nothing offered, a project that gave something still answers, so that
    # it can be withdrawn.
    terms = permission.offered() if record.sent(project.name) else permission.require_offered()
    return jsonify(_state(project, terms))


@app.route('/project/<string:name>/contribution/clinical', methods=['POST'])
@_answered
def contribution_clinical(project):
    terms = permission.require_offered()
    if project.is_shared:
        raise NotAllowed("shared", "This project is on a shared data directory and cannot be changed.")
    service.discard(project.name)
    marked = (request.get_json(silent=True) or {}).get("clinical")
    # Only a plain false takes the mark off.
    project = record.set_clinical(project.name, marked is not False) or project
    return jsonify(_state(project, terms))


@app.route('/project/<string:name>/contribution/preview', methods=['POST'])
@_answered
def contribution_preview(project):
    return jsonify(success=True, preview=service.preview(project).preview())


@app.route('/project/<string:name>/contribution/bundle')
@_answered
def contribution_bundle(project):
    """The previewed file itself, to look through before deciding."""
    permission.require_offered()
    held = service.previewed(project.name, request.args.get("sha256") or "-")
    if held is None:
        raise NotAllowed("preview_first", "Preview the contribution again.")
    return Response(held.data, mimetype="application/zip", headers={
        "Content-Disposition": 'attachment; filename="contribution.zip"', "Cache-Control": "no-store"})


@app.route('/project/<string:name>/contribution/enabled', methods=['POST'])
@_answered
def contribution_enabled(project):
    terms = permission.require_offered()
    body = request.get_json(silent=True) or {}
    if body.get("enabled") is True:
        permission.require_project(project)
        if service.previewed(project.name, body.get("sha256") or "-") is None:
            raise NotAllowed("preview_first", "Preview the contribution first.")
        record.set_enabled(project.name, terms)
    else:
        record.set_enabled(project.name, None)
    return jsonify(_state(project, terms))


@app.route('/project/<string:name>/contribution/send', methods=['POST'])
@_answered
def contribution_send(project):
    sent = service.send(project, str((request.get_json(silent=True) or {}).get("sha256") or "-"))
    return jsonify(success=True, sent=_entry(sent))


@app.route('/project/<string:name>/contribution/<string:contribution_id>/withdraw', methods=['POST'])
@_answered
def contribution_withdraw(project, contribution_id):
    """Works without either key: a deletion is never refused for want of one."""
    return jsonify(success=True, sent=_entry(service.withdraw(project.name, contribution_id)))
