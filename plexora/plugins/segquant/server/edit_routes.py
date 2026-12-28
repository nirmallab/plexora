"""Mask correction's and Revert's routes, on Segment & Quantify's blueprint.

    GET  /api/edit/<job>            what can be corrected (targets, grown cells,
                                    each Apply so far, the cell count now)
    GET  /api/edit/<job>/at?x=&y=   the object of the project's mask under a click
    GET  /api/edit/<job>/cell?x=&y= the object under the pointer and its table row (hover)
    POST /api/edit/<job>/within     {points}: the objects mostly inside a drawn area
    POST /api/edit/<job>/preview    {adds: [{target, points}]}: what the waiting outlines do to the mask
    POST /api/edit/<job>/apply      {edits: [...]}: run them, measure, show them
    POST /api/edit/<job>/restore    {confirm: true}: the files from before the corrections
    GET  /api/jobs/<job>/revert     what Revert deletes and changes (the modal's list)
    POST /api/jobs/<job>/revert     {confirm: true}: do it

The work is in `edit.py`; registered by the one import at the end of
`routes.py`.
"""

from __future__ import annotations

import math
import time

from flask import request

from plexora.api import json_response
from plexora.plugins.segquant.server import edit, jobs, kept, runtime
from plexora.plugins.segquant.server.routes import _body, _error, _unlicensed, _worker_error, segquant_bp


def _job(job_id):
    return jobs.get(job_id)


@segquant_bp.route("/api/edit/<job_id>")
def edit_describe(job_id):
    try:
        return json_response(edit.describe(job_id))
    except KeyError:
        return _error("No such run.", 404)


@segquant_bp.route("/api/edit/<job_id>/at")
def edit_at(job_id):
    try:
        job = _job(job_id)
        x, y = float(request.args["x"]), float(request.args["y"])
    except KeyError:
        return _error("No such run, or no point given.", 404)
    except (TypeError, ValueError):
        return _error("Give the point as x and y in image pixels.")
    if not (math.isfinite(x) and math.isfinite(y)):
        return _error("Give the point as x and y in image pixels.")
    try:
        return json_response(edit.object_at(job["project"], x, y))
    except edit.EditRefused as error:
        return _error(str(error), 409, kind="refused")
    except KeyError:
        return _error("The project is gone.", 404)


@segquant_bp.route("/api/edit/<job_id>/within", methods=["POST"])
def edit_within(job_id):
    try:
        job = _job(job_id)
    except KeyError:
        return _error("No such run.", 404)
    try:
        return json_response(edit.objects_within(job["project"], (request.get_json(silent=True) or {}).get("points")))
    except edit.EditRefused as error:
        return _error(str(error), 409, kind="refused")
    except (TypeError, ValueError) as error:
        return _error(str(error) or "Give the area as [x, y] points.")
    except KeyError:
        return _error("The project is gone.", 404)


@segquant_bp.route("/api/edit/<job_id>/preview", methods=["POST"])
def edit_preview(job_id):
    try:
        _job(job_id)
    except KeyError:
        return _error("No such run.", 404)
    try:
        return json_response(edit.preview(job_id, (request.get_json(silent=True) or {}).get("adds")))
    except edit.EditRefused as error:
        return _error(str(error), 409, kind="refused")
    except (TypeError, ValueError) as error:
        return _error(str(error) or "Give the outlines as [x, y] points.")
    except KeyError:
        return _error("The project is gone.", 404)


def _point():
    x, y = float(request.args["x"]), float(request.args["y"])
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError
    return x, y


@segquant_bp.route("/api/edit/<job_id>/cell")
def edit_cell(job_id):
    try:
        _job(job_id)
        x, y = _point()
    except KeyError:
        return _error("No such run, or no point given.", 404)
    except (TypeError, ValueError):
        return _error("Give the point as x and y in image pixels.")
    try:
        return json_response(edit.cell_at(job_id, x, y))
    except edit.EditRefused as error:
        return _error(str(error), 409, kind="refused")
    except KeyError:
        return _error("The project is gone.", 404)


@segquant_bp.route("/api/edit/<job_id>/restore", methods=["POST"])
def edit_restore(job_id):
    refused = _unlicensed()
    if refused is not None:
        return refused
    if _body().get("confirm") is not True:
        return _error("Undo all corrections replaces the files: send confirm: true after the person agreed.")
    try:
        answer = edit.restore_original(job_id)
        kept.restored(job_id)
        return json_response(answer)
    except KeyError:
        return _error("No such run.", 404)
    except edit.EditRefused as error:
        return _error(str(error), 409, kind="refused")


@segquant_bp.route("/api/edit/<job_id>/apply", methods=["POST"])
def edit_apply(job_id):
    refused = _unlicensed()
    if refused is not None:
        return refused
    body = _body()
    try:
        _job(job_id)
    except KeyError:
        return _error("No such run.", 404)
    began, outcome = time.monotonic(), "failed"
    try:
        answer = edit.apply(job_id, body.get("edits"))
        outcome = "ok"
        return json_response(answer)
    except edit.EditRefused as error:
        # SCIMAP Pro's own words (a ValueError from sm.im.editMask), as they are.
        outcome = "refused"
        return _error(str(error), 422, kind="refused")
    except (KeyError, TypeError) as error:
        return _error(f"The edits could not be read: {error}")
    except runtime.WorkerError as error:
        return _worker_error(error)
    finally:
        kept.edited(job_id, outcome, time.monotonic() - began)


@segquant_bp.route("/api/jobs/<job_id>/revert", methods=["GET"])
def revert_plan(job_id):
    try:
        return json_response(edit.revert_plan(job_id))
    except KeyError:
        return _error("No such run.", 404)
    except edit.EditRefused as error:
        return _error(str(error), 409, kind="refused")


@segquant_bp.route("/api/jobs/<job_id>/revert", methods=["POST"])
def revert(job_id):
    body = _body()
    if body.get("confirm") is not True:
        return _error("Revert deletes files: send confirm: true, after the person confirmed the list.")
    try:
        project = _job(job_id).get("project")
        answer = edit.revert(job_id)
        kept.reverted(job_id, project)
        return json_response(answer)
    except KeyError:
        return _error("No such run.", 404)
    except edit.EditRefused as error:
        return _error(str(error), 409, kind="refused")
