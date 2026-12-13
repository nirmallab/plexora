"""Segment & Quantify's routes, under /plugins/segquant/.

Every pixel operation goes to SCIMAP Pro's sm.im in the worker's process
(`runtime`, `jobs`); these routes only read the project record, choose
names and folders, and hand results back to the viewer.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import time
from pathlib import Path

from flask import Blueprint, Response, request

from plexora.api import json_response
from plexora.plugins.segquant.server import jobs, outlines, project, runtime, setup

_log = logging.getLogger(__name__)

segquant_bp = Blueprint(
    "segquant", __name__,
    template_folder="../templates",
    static_folder="../static",
    static_url_path="/static",
)

#: A preview is at most this many pixels on a side (4 InstanSeg tiles at
#: 0.5 µm, a few seconds on a laptop GPU). A larger view is cropped to its
#: centre, and the page says so.
PREVIEW_MAX = 2048
DEFAULT_MODEL = "instanseg-fluorescence"


def _error(message, status=400, **extra):
    response = json_response({"error": message, **extra})
    response.status_code = status
    return response


def _body() -> dict:
    return request.get_json(silent=True) or {}


def _datasource(body=None) -> str:
    name = (body or {}).get("datasource") or request.args.get("datasource")
    if not name:
        raise KeyError("datasource")
    return name


def _worker_error(error: runtime.WorkerError):
    status = 409 if error.kind in ("NotSetUp", "Superseded") else 422
    if error.kind == "PermissionError":
        status = 403
    return _error(str(error), status=status, kind=error.kind)


def _model(models: list[dict], model_id: str) -> dict | None:
    return next((m for m in models if m.get("id") == model_id), None)


def _cache_root() -> Path:
    from plexora import paths

    return paths.data_root() / ".cache" / "segquant" / "previews"


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name) or "project"


# -- what is here -------------------------------------------------------------


def _licence() -> dict:
    """SCIMAP Pro's licence as the Analyze plugin reads it, plus `known`:
    whether a SCIMAP Pro manifest was found to read it with (none before
    setup in a Plexora without SCIMAP Pro)."""
    from plexora.plugins.scimap.server import licence

    out = licence.state()
    out["known"] = licence._licensing() is not None  # noqa: SLF001
    return out


def _unlicensed():
    """None when SCIMAP Pro is licensed here, else the 402 the page answers
    with Add license (owner, 2026-12-13: Segment & Quantify needs a SCIMAP
    Pro licence, whatever the image's size)."""
    from plexora.plugins.scimap.server import licence

    if licence.gate_open():
        return None
    state = _licence()
    if not state["known"] and runtime.python()[0] is not None:
        # This Plexora cannot read the licence; the SCIMAP Pro that segments can.
        try:
            if (runtime.worker().call("licence", timeout=60) or {}).get("licensed"):
                return None
        except runtime.WorkerError:
            pass
    return _error(licence.REQUIRED_MESSAGE.format(what="Segment & Quantify"), 402,
                  kind="licence", licence=state)


def _local_only():
    """Installing packages is for this computer's person, or a token holder."""
    import ipaddress

    from flask import current_app

    if current_app.config.get("PLEXORA_AUTH_TOKEN"):
        return None
    try:
        if ipaddress.ip_address(request.remote_addr or "").is_loopback:
            return None
    except ValueError:
        pass
    return _error("Segmentation is set up from the computer Plexora runs on.", 403, kind="forbidden")


@segquant_bp.route("/api/status")
def status():
    out = runtime.status()
    out["settings"] = project.settings()
    out["licence"] = _licence()
    out["setup"] = setup.snapshot()
    out["canSetUp"] = out["origin"] in ("none", "setup", "plexora")
    return json_response(out)


# -- set up segmentation ------------------------------------------------------


@segquant_bp.route("/api/setup", methods=["GET"])
def setup_state():
    return json_response({"setup": setup.snapshot()})


@segquant_bp.route("/api/setup", methods=["POST"])
def setup_start():
    refused = _local_only()
    if refused is not None:
        return refused
    if _licence()["known"]:
        # Ask for the licence before a large download it would be useless without.
        refused = _unlicensed()
        if refused is not None:
            return refused
    return json_response({"setup": setup.start()})


@segquant_bp.route("/api/setup/cancel", methods=["POST"])
def setup_cancel():
    refused = _local_only()
    if refused is not None:
        return refused
    return json_response({"setup": setup.cancel()})


@segquant_bp.route("/api/project")
def project_info():
    try:
        name = _datasource()
        return json_response(project.describe(name))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)


@segquant_bp.route("/api/settings")
def settings():
    """Read-only here: Settings › Segment & Quantify writes them (/settings/segquant)."""
    return json_response(project.settings())


# -- models ---------------------------------------------------------------------


@segquant_bp.route("/api/models")
def models():
    try:
        return json_response({"models": runtime.models(refresh=bool(request.args.get("refresh")))})
    except runtime.WorkerError as error:
        return _worker_error(error)


@segquant_bp.route("/api/models/<op>", methods=["POST"])
def model_action(op):
    if op not in ("terms", "acknowledge", "install", "register", "remove"):
        return _error(f"unknown action {op!r}", 404)
    body = _body()
    args = {k: body[k] for k in ("model", "termsId", "path") if body.get(k) is not None}
    if op == "acknowledge" and not args.get("termsId"):
        return _error("Acknowledging needs the terms' id, from the box the person ticked.")
    if op in ("install", "register"):
        refused = _unlicensed()
        if refused is not None:
            return refused
    try:
        result = runtime.worker().call(op, args, timeout=3600)
    except runtime.WorkerError as error:
        return _worker_error(error)
    if op != "terms":
        runtime.forget_models()
    return json_response({"result": result})


@segquant_bp.route("/api/recommend", methods=["POST"])
def recommend():
    refused = _unlicensed()
    if refused is not None:
        return refused
    body = _body()
    try:
        info = project.describe(_datasource(body))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    if not info.get("image"):
        return _error("This project has no image.")
    try:
        result = runtime.worker().call("recommend", {
            "image": info["image"], "model": body.get("model") or DEFAULT_MODEL,
            "markers": info["channels"]}, supersede=f"recommend:{info['project']}")
    except runtime.WorkerError as error:
        return _worker_error(error)
    return json_response(result)


# -- one run's settings, as sm.im takes them ----------------------------------------


def _run_args(info: dict, body: dict) -> dict:
    """The sm.im.segment arguments for this project and the page's choices.

    No pixel size in the image: none is passed. SCIMAP Pro estimates it from
    the nuclei, or works in pixels when it cannot (owner, 2026-12-12: never
    blocks); the result says which. "Grow each nucleus" is then in pixels,
    which works either way.
    """
    model_id = body.get("model") or DEFAULT_MODEL
    args = {
        "image": info["image"],
        "model": model_id,
        "target": body.get("target") or "auto",
        "channels": body.get("channels") or "auto",
        "markers": info["channels"],
        "modelParams": {k: v for k, v in (body.get("modelParams") or {}).items() if v is not None} or None,
    }
    pixel = info.get("pixelSize")
    grow = body.get("cellExpansion")
    if pixel:
        args["pixelSize"] = pixel
        if grow not in (None, "", 0) and args["target"] in ("nuclei", "auto"):
            args["cellExpansion"] = float(grow)
    else:
        if grow not in (None, "", 0) and args["target"] in ("nuclei", "auto"):
            args["cellExpansion"] = f"{float(grow):g}px"
    if body.get("acknowledgeLicence"):
        args["acknowledgeLicence"] = body["acknowledgeLicence"]
    return args


def _clip_region(info: dict, region) -> list[int]:
    width, height = info.get("size") or (None, None)
    x0, y0, x1, y1 = (int(round(float(v))) for v in region)
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if width:
        x0, x1 = max(0, x0), min(int(width), x1)
    if height:
        y0, y1 = max(0, y0), min(int(height), y1)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    if x1 - x0 > PREVIEW_MAX:
        x0, x1 = cx - PREVIEW_MAX // 2, cx + PREVIEW_MAX // 2
    if y1 - y0 > PREVIEW_MAX:
        y0, y1 = cy - PREVIEW_MAX // 2, cy + PREVIEW_MAX // 2
    if x1 - x0 < 64 or y1 - y0 < 64:
        raise ValueError("The area is too small to preview; zoom out a little.")
    return [x0, y0, x1, y1]


def _stamp(path: str) -> str:
    try:
        st = os.stat(path)
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return "?"


# -- preview --------------------------------------------------------------------


@segquant_bp.route("/api/preview", methods=["POST"])
def preview():
    refused = _unlicensed()
    if refused is not None:
        return refused
    body = _body()
    try:
        info = project.describe(_datasource(body))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    blocking = [p for p in info.get("problems", []) if p["kind"] in ("no-image", "node", "multi")]
    if blocking:
        return _error(blocking[0]["text"])
    try:
        region = _clip_region(info, body.get("region") or [])
    except (ValueError, TypeError) as error:
        return _error(str(error) or "Give the area to preview as x0, y0, x1, y1.")
    args = _run_args(info, body)
    key_source = {k: v for k, v in args.items() if k != "acknowledgeLicence"}
    key_source.update(region=region, stamp=_stamp(info["image"]))
    key = hashlib.sha1(json.dumps(key_source, sort_keys=True, default=str).encode()).hexdigest()[:16]
    folder = _cache_root() / _safe(info["project"]) / key
    meta_path = folder / "preview.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return json_response({**meta, "cached": True})
    worker_args = dict(args, region=region, out=str(folder))
    try:
        result = runtime.worker().call("preview", worker_args, supersede=f"preview:{info['project']}")
    except runtime.WorkerError as error:
        shutil.rmtree(folder, ignore_errors=True)
        return _worker_error(error)
    pixel = result.get("pixel") or {"value": info.get("pixelSize"), "source": "image" if info.get("pixelSize") else "none",
                                     "units": "um" if info.get("pixelSize") else "px"}
    meta = {"key": key, "region": result.get("region") or region, "requested": body.get("region"),
            "seconds": result.get("seconds"), "tilesComputed": result.get("tilesComputed"),
            "tilesReused": result.get("tilesReused"), "pixel": pixel, "pixelUnits": pixel.get("units") == "px",
            "stats": outlines.stats(folder, pixel.get("value") if pixel.get("units") != "px" else None),
            "settings": key_source, "at": time.time()}
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return json_response(meta)


@segquant_bp.route("/api/preview/<key>/outlines.png")
def preview_png(key):
    try:
        name = _datasource()
    except KeyError:
        return _error("datasource is required", 400)
    if not key.isalnum():
        return _error("bad key", 400)
    folder = _cache_root() / _safe(name) / key
    if not folder.exists():
        return _error("This preview is gone; run it again.", 404)
    targets = tuple(t for t in (request.args.get("show") or "cells,nuclei").split(",") if t)
    return Response(outlines.render(folder, targets), mimetype="image/png",
                    headers={"Cache-Control": "private, max-age=3600"})


# -- run --------------------------------------------------------------------------


@segquant_bp.route("/api/outputs", methods=["POST"])
def planned_outputs():
    body = _body()
    try:
        info = project.describe(_datasource(body))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    if not info.get("image"):
        return _error("This project has no image.")
    return json_response(project.outputs(info["project"], info["image"], body.get("folder")))


@segquant_bp.route("/api/run", methods=["POST"])
def run():
    refused = _unlicensed()
    if refused is not None:
        return refused
    body = _body()
    try:
        info = project.describe(_datasource(body))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    blocking = [p for p in info.get("problems", []) if p["kind"] in ("no-image", "node", "multi", "approx")]
    if blocking:
        return _error(blocking[0]["text"])
    if runtime.python()[0] is None:
        return _error("Segmentation is not set up.", 409, kind="NotSetUp", install=runtime.INSTALL_LINE)
    planned = project.outputs(info["project"], info["image"], body.get("folder"))
    args = _run_args(info, body)
    model_id = args["model"]
    label = f"{_safe(model_id)[:40]}-{time.strftime('%Y%m%d-%H%M%S')}"
    store_dir = (planned["folder"] if planned["maskFormat"] in ("zarr", "both")
                 else str(project.working_root(info["project"])))
    measure = body.get("measure") or {}
    spec = {
        **args,
        "project": info["project"],
        "label": label,
        "outputDir": planned["folder"],
        "storeDir": store_dir,
        "maskFormat": planned["maskFormat"],
        "tableFormat": planned["tableFormat"],
        "tableStem": planned["stem"],
        "imageId": info["project"],
        "replace": body.get("ifExists") == "replace",
        # The image's own size; with none, the worker passes on SCIMAP Pro's
        # estimate, or nothing for a run in pixels.
        "quantPixelSize": info.get("pixelSize"),
        "features": measure.get("features") or ["morphology"],
        "statistics": measure.get("statistics") or ["mean", "sum"],
        "percentiles": measure.get("percentiles") or None,
        "planned": planned,
    }
    job_id = jobs.submit(spec)
    return json_response(jobs.get(job_id))


@segquant_bp.route("/api/jobs")
def job_list():
    return json_response({"jobs": jobs.listing(request.args.get("datasource"))})


@segquant_bp.route("/api/jobs/<job_id>")
def job(job_id):
    try:
        return json_response(jobs.get(job_id))
    except KeyError:
        return _error("No such run.", 404)


@segquant_bp.route("/api/jobs/<job_id>/cancel", methods=["POST"])
def job_cancel(job_id):
    try:
        return json_response(jobs.cancel(job_id))
    except KeyError:
        return _error("No such run.", 404)


@segquant_bp.route("/api/jobs/<job_id>/use", methods=["POST"])
def job_use(job_id):
    """Make this run's mask and table the project's own, together (the
    person's answer when the project already had a pair)."""
    from plexora.plugins.segquant.server import attach

    try:
        info = jobs.get(job_id)
    except KeyError:
        return _error("No such run.", 404)
    if info.get("state") != "done":
        return _error("This run has not finished.")
    try:
        record = attach.use(info, jobs.root() / job_id)
    except (KeyError, ValueError) as error:
        return _error(str(error), 422)
    return json_response({"ok": True, **record})
