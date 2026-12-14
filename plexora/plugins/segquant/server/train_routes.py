"""Fine-tune model's routes (training.py), under /plugins/segquant/api/train.

GET    /api/train                      the boxes, the count, the last run
POST   /api/train/box                  {box, ...settings}: segment a new box
GET    /api/train/box/<id>/objects     its objects, as pixel runs
POST   /api/train/box/<id>/edit        {edits}: corrections, applied at once
POST   /api/train/box/<id>             {heldOut}: set it aside to check the model
DELETE /api/train/box/<id>             forget it
POST   /api/train/clear                every box
POST   /api/train/start                {name?, steps?}: collect the set and train
POST   /api/train/cancel               stop the training run

Segmenting a box and training need a SCIMAP Pro licence, as every run does.
"""

from __future__ import annotations

from flask import request

from plexora.api import json_response
from plexora.plugins.segquant.server import edit, jobs, project, runtime, training
from plexora.plugins.segquant.server.routes import (
    _body, _datasource, _error, _run_args, _unlicensed, _worker_error, segquant_bp,
)


def _info(body=None):
    return project.describe(_datasource(body))


def _guard(fn):
    """The errors every route answers the same way."""
    try:
        return fn()
    except training.TrainRefused as error:
        return _error(str(error), 409)
    except edit.EditRefused as error:
        return _error(str(error), 409)
    except runtime.WorkerError as error:
        return _worker_error(error)
    except KeyError as error:
        return _error(f"Not found: {error}", 404)


@segquant_bp.route("/api/train")
def train_state():
    def go():
        out = training.state(_info())
        devices = (runtime.status().get("hello") or {}).get("devices") if request.args.get("devices") else None
        if devices is not None:
            out["estimate"] = training.estimate(out["model"], devices)
        return json_response(out)
    return _guard(go)


@segquant_bp.route("/api/train/box", methods=["POST"])
def train_box():
    refused = _unlicensed()
    if refused is not None:
        return refused
    body = _body()

    def go():
        info = _info(body)
        blocking = [p for p in info.get("problems", []) if p["kind"] in ("no-image", "node", "multi", "approx")]
        if blocking:
            return _error(blocking[0]["text"])
        if runtime.python()[0] is None:
            return _error("Segmentation is not set up.", 409, kind="NotSetUp")
        return json_response(training.add_box(info, body, _run_args(info, body)))
    return _guard(go)


@segquant_bp.route("/api/train/box/<box_id>/objects")
def train_box_objects(box_id):
    return _guard(lambda: json_response(training.objects(_info(), box_id)))


@segquant_bp.route("/api/train/box/<box_id>/edit", methods=["POST"])
def train_box_edit(box_id):
    body = _body()
    return _guard(lambda: json_response(training.edit_box(_info(body), box_id, body.get("edits") or [])))


@segquant_bp.route("/api/train/box/<box_id>", methods=["POST", "DELETE"])
def train_box_set(box_id):
    body = _body()
    if request.method == "DELETE":
        return _guard(lambda: json_response(training.delete_box(_info(body), box_id)))
    return _guard(lambda: json_response(training.set_box(_info(body), box_id, body)))


@segquant_bp.route("/api/train/clear", methods=["POST"])
def train_clear():
    body = _body()
    return _guard(lambda: json_response(training.clear(_info(body))))


@segquant_bp.route("/api/train/start", methods=["POST"])
def train_start():
    refused = _unlicensed()
    if refused is not None:
        return refused
    body = _body()

    def go():
        if runtime.python()[0] is None:
            return _error("Segmentation is not set up.", 409, kind="NotSetUp")
        return json_response(training.start(_info(body), body))
    return _guard(go)


@segquant_bp.route("/api/train/cancel", methods=["POST"])
def train_cancel():
    body = _body()

    def go():
        out = training.state(_info(body))
        run = out.get("run")
        if run and run.get("state") not in jobs.FINISHED:
            jobs.cancel(run["id"])
        return json_response(training.state(_info(body)))
    return _guard(go)
