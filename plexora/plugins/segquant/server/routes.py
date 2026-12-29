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
import threading
import time
import uuid
from pathlib import Path

from flask import Blueprint, Response, request

from plexora.api import json_response
from plexora.plugins.segquant.server import jobs, kept, outlines, project, runtime, setup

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
    from plexora.plugins.segquant.server import packs

    try:
        listed = runtime.models(refresh=bool(request.args.get("refresh")))
    except runtime.WorkerError as error:
        return _worker_error(error)
    return json_response({"models": [{**m, "get": packs.describe(m)} for m in listed], "getting": packs.snapshot()})


# One click for a listed model SCIMAP Pro does not download (packs.py). The tick
# on the page ("I have a licence to use these weights") is required; a DeepCell
# token, for CellSAM, lives only in the child that downloads with it.


@segquant_bp.route("/api/models/get", methods=["GET"])
def model_get_state():
    from plexora.plugins.segquant.server import packs

    return json_response({"getting": packs.snapshot()})


@segquant_bp.route("/api/models/get", methods=["POST"])
def model_get():
    from plexora.plugins.segquant.server import packs

    refused = _unlicensed()
    if refused is not None:
        return refused
    body = _body()
    if body.get("haveLicence") is not True:
        return _error("Tick that you have a licence to use these weights first.")
    try:
        model = next(m for m in runtime.models() if m["id"] == body.get("model"))
    except StopIteration:
        return _error(f"no model {body.get('model')!r}", 404)
    except runtime.WorkerError as error:
        return _worker_error(error)
    offer = packs.describe(model)
    if not offer.get("oneClick"):
        return _error(offer.get("manual") or "This model is installed by hand: follow the steps.")
    token = (body.get("token") or "").strip() or None
    if offer.get("token") and not token:
        return _error(f"{offer['token']['name']} needed.")
    try:
        return json_response({"getting": packs.start(model, token)})
    except RuntimeError as error:
        return _error(str(error), 409)


@segquant_bp.route("/api/models/get/cancel", methods=["POST"])
def model_get_cancel():
    from plexora.plugins.segquant.server import packs

    return json_response({"getting": packs.cancel()})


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
    growing = grow not in (None, "", 0) and args["target"] in ("nuclei", "auto")
    # The model scale (Auto-optimise's scale check): the pixel size the model
    # is told, so it resizes the image as if nuclei were that size. Only the
    # model sees it: Grow is turned into pixels at the image's own size, and
    # the run's measurements keep the image's own size (quantPixelSize).
    model_scale = _positive(body.get("modelPixelSize"))
    if model_scale:
        args["pixelSize"] = model_scale
        if growing:
            args["cellExpansion"] = f"{float(grow) / pixel:g}px" if pixel else f"{float(grow):g}px"
    elif pixel:
        args["pixelSize"] = pixel
        if growing:
            args["cellExpansion"] = float(grow)
    else:
        if growing:
            args["cellExpansion"] = f"{float(grow):g}px"
    if body.get("acknowledgeLicence"):
        args["acknowledgeLicence"] = body["acknowledgeLicence"]
    return args


def _positive(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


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
    key, key_source, folder = _preview_key(info, args, region)
    meta_path = folder / "preview.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return json_response({**meta, "cached": True})
    # One cancel file per request (written only by a cancel), so a stop meant
    # for this preview never lands on the next one.
    cancel = _cache_root() / _safe(info["project"]) / "_cancel" / uuid.uuid4().hex
    with _preview_lock:
        _preview_cancels.setdefault(info["project"], set()).add(cancel)
    worker_args = dict(args, region=region, out=str(folder), cancel=str(cancel))
    try:
        result = runtime.worker().call("preview", worker_args, supersede=f"preview:{info['project']}")
    except runtime.WorkerError as error:
        shutil.rmtree(folder, ignore_errors=True)
        if error.kind == "Cancelled":
            return json_response({"cancelled": True})
        return _worker_error(error)
    finally:
        with _preview_lock:
            _preview_cancels.get(info["project"], set()).discard(cancel)
        cancel.unlink(missing_ok=True)
    return json_response(_preview_record(info, key, key_source, folder, region, result, body.get("region")))


#: The cancel file of every preview still in flight, by project.
_preview_cancels: dict[str, set[Path]] = {}
_preview_lock = threading.Lock()


@segquant_bp.route("/api/preview/cancel", methods=["POST"])
def preview_cancel():
    """Stop this project's preview: the running one at SCIMAP Pro's next tile
    (or its worker after a few seconds), and any queued behind it."""
    try:
        info = project.describe(_datasource(_body()))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    with _preview_lock:
        pending = list(_preview_cancels.get(info["project"], ()))
    for path in pending:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("cancel", encoding="utf-8")
    running = runtime.worker().cancel(f"preview:{info['project']}")
    return json_response({"ok": True, "running": running})


def _preview_key(info: dict, args: dict, region: list[int]):
    """A preview's key, what it was made from, and its folder in the cache."""
    key_source = {k: v for k, v in args.items() if k != "acknowledgeLicence"}
    key_source.update(region=region, stamp=_stamp(info["image"]))
    key = hashlib.sha1(json.dumps(key_source, sort_keys=True, default=str).encode()).hexdigest()[:16]
    return key, key_source, _cache_root() / _safe(info["project"]) / key


def _preview_record(info, key, key_source, folder, region, result, requested=None) -> dict:
    """Write preview.json for a finished preview and return it."""
    own = info.get("pixelSize")
    pixel = result.get("pixel") or {"value": own, "source": "image" if own else "none",
                                     "units": "um" if own else "px"}
    # Sizes are in the image's own micrometres, also when the model was told
    # another scale; an estimated size stands in only when the image has none.
    size = own or (pixel.get("value") if pixel.get("units") != "px" else None)
    meta = {"key": key, "region": result.get("region") or region, "requested": requested,
            "seconds": result.get("seconds"), "tilesComputed": result.get("tilesComputed"),
            "tilesReused": result.get("tilesReused"), "pixel": pixel, "pixelUnits": pixel.get("units") == "px",
            "stats": outlines.stats(folder, size), "settings": key_source, "at": time.time()}
    (folder / "preview.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


# -- Auto-optimise ------------------------------------------------------------------
#
# A proposal under review (doc "Segment & Quantify: settings from your
# clicks", section "Without marks: Auto-optimise"); the numbers below are
# starting points from two images, not settled.

#: The file's pixel size and the nuclei's estimate disagree when they differ
#: by more than this share.
SCALE_DISAGREE = 0.2
#: Seed thresholds tried, highest first; 0.4 is the floor until a check for
#: false objects exists.
SEEDS = (0.7, 0.6, 0.5, 0.4)
#: Coverage must rise by at least this much from one seed to the next for
#: the lower seed to be worth it.
PLATEAU = 0.01


def _optimise_folder(info: dict) -> Path:
    return _cache_root() / _safe(info["project"]) / "_optimise"


def choose_seed(sweep: list[dict]) -> tuple[dict, bool]:
    """The highest seed after which coverage stops rising.

    `sweep` is ordered by seed, highest first, each with `coverage`. Returns
    the chosen trial and whether coverage was still rising at the last one.
    """
    for here, lower in zip(sweep, sweep[1:]):
        if lower["coverage"] - here["coverage"] < PLATEAU:
            return here, False
    return sweep[-1], True


def scale_check(file_size: float | None, estimate: dict) -> dict:
    """Whether the model should see the image at the nuclei's scale."""
    value = estimate.get("value") if estimate.get("ok") else None
    out = {"file": file_size, "estimate": estimate.get("value"), "ok": bool(estimate.get("ok")),
           "reason": estimate.get("reason") or "", "channel": estimate.get("channel"), "differs": False}
    if file_size and value:
        out["differs"] = abs(value / file_size - 1) > SCALE_DISAGREE
    return out


def _model_seed(body: dict) -> tuple[float | None, float | None]:
    """The seed threshold the page uses now, and the model's default."""
    try:
        model = _model(runtime.models(), body.get("model") or DEFAULT_MODEL) or {}
    except runtime.WorkerError:
        model = {}
    param = next((p for p in model.get("params") or [] if p.get("name") == "seedThreshold"), None)
    if param is None:
        return None, None
    default = param.get("default")
    current = (body.get("modelParams") or {}).get("seedThreshold")
    return float(current if current is not None else default), default


@segquant_bp.route("/api/optimise", methods=["POST"])
def optimise():
    """Auto-optimise on one preview's area: the scale check, then a seed sweep.

    Every trial is kept as an ordinary preview, so the page can compare and
    apply without segmenting again. Nothing is applied here.
    """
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
        return _error(str(error) or "Preview an area first.")
    current_seed, default_seed = _model_seed(body)
    if current_seed is None:
        return _error("Auto-optimize settings works with InstanSeg only, for now.", 422, kind="Unsupported")

    work = _optimise_folder(info)
    work.mkdir(parents=True, exist_ok=True)
    cancel, progress = work / "CANCEL", work / "progress.json"
    cancel.unlink(missing_ok=True)
    progress.unlink(missing_ok=True)
    common = {"image": info["image"], "markers": info["channels"], "channels": body.get("channels")}
    worker = runtime.worker()

    # 1. Scale: only when the image states a size; without one SCIMAP Pro
    #    already works from the nuclei's estimate.
    current_scale = _positive(body.get("modelPixelSize")) or info.get("pixelSize")
    scale = {"file": info.get("pixelSize"), "estimate": None, "ok": False, "reason": "", "differs": False}
    if info.get("pixelSize"):
        try:
            found = worker.call("scale", common)
        except runtime.WorkerError as error:
            return _worker_error(error)
        scale = scale_check(info.get("pixelSize"), found.get("estimate") or {})
    sweep_scale = scale["estimate"] if scale["differs"] else current_scale

    # 2. The trials: the current settings, then the sweep at the chosen scale.
    def trial(seed, model_scale, role):
        params = dict(body.get("modelParams") or {}, seedThreshold=seed)
        settings = dict(body, modelParams=params)
        settings.pop("modelPixelSize", None)
        if model_scale and model_scale != info.get("pixelSize"):
            settings["modelPixelSize"] = model_scale
        args = _run_args(info, settings)
        key, key_source, folder = _preview_key(info, args, region)
        return {"key": key, "keySource": key_source, "out": str(folder), "args": args, "role": role,
                "seed": seed, "modelPixelSize": settings.get("modelPixelSize"), "settings": settings}

    # The grid's rows: the sweep at the chosen scale; when the scale check
    # disagrees, the same sweep at the scale used now as well, so the person
    # sees what the scale does.
    scales = [sweep_scale] if not scale["differs"] else [current_scale, sweep_scale]
    plan = [trial(current_seed, current_scale, "current")]
    rows = []
    for row_scale in scales:
        trials = [trial(seed, row_scale, "sweep") for seed in SEEDS]
        rows.append({"scale": row_scale, "nuclei": row_scale == scale["estimate"] and scale["differs"],
                     "keys": [t["key"] for t in trials]})
        plan += trials
    unique = {}
    for t in plan:
        unique.setdefault(t["key"], t)
    try:
        result = worker.call("trials", {
            **common, "region": region, "cancel": str(cancel), "progress": str(progress),
            "stainOut": str(work / "stain.npy"),
            "trials": [{"key": t["key"], "out": t["out"], "args": t["args"]} for t in unique.values()],
        })
    except runtime.WorkerError as error:
        return _worker_error(error)
    scored = {row["key"]: row for row in result.get("trials") or []}
    for t in unique.values():
        row = scored.get(t["key"])
        if row and row.get("result"):
            _preview_record(info, t["key"], t["keySource"], Path(t["out"]), region, row["result"])
    if result.get("cancelled"):
        return json_response({"cancelled": True, "region": region})

    def public(t):
        row = scored.get(t["key"]) or {}
        return {"key": t["key"], "role": t["role"], "seed": t["seed"], "modelPixelSize": t["modelPixelSize"],
                "objects": row.get("objects"), "coverage": row.get("coverage"), "scoredOn": row.get("scoredOn")}

    current = public(plan[0])
    by_key = {t["key"]: t for t in plan}
    grid = [{"scale": row["scale"], "nuclei": row["nuclei"],
             "trials": [public(by_key[k]) for k in row["keys"]]} for row in rows]
    sweep = grid[-1]["trials"]          # the row at the chosen scale
    chosen, rising = choose_seed(sweep)
    better = chosen["key"] != current["key"] and (chosen["coverage"] or 0) > (current["coverage"] or 0)
    return json_response({
        "cancelled": False, "region": region, "channel": result.get("channel"),
        "scale": scale, "current": current, "sweep": sweep, "grid": grid, "defaultSeed": default_seed,
        "suggestion": chosen if better else None, "stillRising": rising,
        "stamp": int(time.time()),
        "rules": {"scaleDisagree": SCALE_DISAGREE, "seeds": list(SEEDS), "plateau": PLATEAU},
    })


@segquant_bp.route("/api/optimise/stain.png")
def optimise_stain():
    """The nuclear stain of the last Auto-optimize area, as the grid shows it."""
    from PIL import Image

    try:
        info = project.describe(_datasource())
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    path = _optimise_folder(info) / "stain.npy"
    if not path.exists():
        return _error("Run Auto-optimize settings first.", 404)
    import io

    import numpy as np

    buffer = io.BytesIO()
    Image.fromarray(np.load(path), "L").save(buffer, format="PNG", compress_level=3)
    return Response(buffer.getvalue(), mimetype="image/png", headers={"Cache-Control": "no-store"})


@segquant_bp.route("/api/optimise/progress")
def optimise_progress():
    try:
        info = project.describe(_datasource())
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    path = _optimise_folder(info) / "progress.json"
    try:
        return json_response(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return json_response({"done": 0, "total": None, "state": "starting"})


@segquant_bp.route("/api/optimise/cancel", methods=["POST"])
def optimise_cancel():
    try:
        info = project.describe(_datasource(_body()))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    folder = _optimise_folder(info)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "CANCEL").write_text("cancel", encoding="utf-8")
    return json_response({"ok": True})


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
    try:
        stem = project.clean_stem(body.get("name"))
    except ValueError as error:
        return _error(str(error))
    return json_response(project.outputs(info["project"], info["image"], body.get("folder"), stem=stem,
                                         table_only=bool(body.get("tableOnly"))))


# -- measure a mask the person already has -------------------------------------------
#
# No segmentation: SCIMAP Pro's sm.im.quantify on the image and a mask made
# elsewhere (or the one the project shows). The mask is the person's file: the
# run writes the table alone, attaches the pair to the project as any run
# does, and never rewrites, corrects or deletes the mask (attach.py,
# edit.py, cleanup.py read it as files["inputCells"], an input).


@segquant_bp.route("/api/mask_check", methods=["POST"])
def mask_check():
    """{ok, problem}: whether a path can be measured as this image's mask,
    asked as soon as it is chosen so the page says so before Measure."""
    body = _body()
    try:
        info = project.describe(_datasource(body))
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    problem = project.mask_problem(body.get("path"), info.get("size"))
    return json_response({"ok": problem is None, "problem": problem})


@segquant_bp.route("/api/measure", methods=["POST"])
def measure():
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
    if body.get("scope") == "dataset":
        return _measure_dataset(info, body)
    masks = {}
    for key, what in (("cells", "cell"), ("nuclei", "nuclei")):
        value = str(body.get(key) or "").strip()
        if not value:
            continue
        problem = project.mask_problem(value, info.get("size"))
        if problem:
            return _error(f"The {what} mask: {problem}" if key == "nuclei" else problem)
        masks[key] = str(Path(value).expanduser())
    if not masks.get("cells"):
        return _error("Choose the cell mask to measure.")
    try:
        stem = project.clean_stem(body.get("name"))
    except ValueError as error:
        return _error(str(error))
    job_id = jobs.submit(_measure_spec(info, body, masks, stem))
    return json_response(jobs.get(job_id))


def _dataset_masks(info: dict) -> list[dict]:
    """Each image of the project's dataset with the mask a dataset Measure
    reads: its own project's (`project.describe`'s `mask`), or why it has none."""
    out = []
    for name in (info.get("dataset") or {}).get("projects") or []:
        try:
            other = info if name == info["project"] else project.describe(name)
        except KeyError:
            out.append({"project": name, "mask": None, "problem": "The project is gone."})
            continue
        blocking = [p for p in other.get("problems", []) if p["kind"] in ("no-image", "node", "multi", "approx")]
        problem = (blocking[0]["text"] if blocking else other.get("maskProblem")
                   or (None if other.get("mask") else "It has no mask."))
        out.append({"project": name, "mask": None if problem else other.get("mask"), "problem": problem,
                    "info": other})
    return out


@segquant_bp.route("/api/dataset_masks")
def dataset_masks():
    """{images: [{project, mask, problem}]}: what Measure on the whole dataset would read."""
    try:
        info = project.describe(_datasource())
    except KeyError as error:
        return _error(f"unknown project: {error}", 404)
    if not info.get("dataset"):
        return _error("This image is not in a dataset.")
    return json_response({"images": [{k: v for k, v in row.items() if k != "info"} for row in _dataset_masks(info)]})


def _measure_dataset(info: dict, body: dict):
    """Measure every image of the dataset with its own project's mask, one
    after another, each table beside its image and attached to its project.
    An image without a mask that can be measured is left out, with the reason.
    A nuclei mask is one image's, so a dataset Measure takes none."""
    batch_id = jobs.new_batch_id()
    body = dict(body, batch=batch_id, name=None)
    job_ids, skipped = [], []
    for row in _dataset_masks(info):
        if row["problem"]:
            skipped.append({"project": row["project"], "reason": row["problem"]})
            continue
        job_ids.append(jobs.submit(_measure_spec(row["info"], body, {"cells": row["mask"]}, None)))
    if not job_ids:
        return _error("No image of this dataset has a mask to measure.", skipped=skipped)
    jobs.save_batch(batch_id, info["dataset"], job_ids, skipped, started_from=info["project"], kind="measure")
    return json_response(jobs.batch(batch_id))


def _features(measure: dict) -> list:
    """SCIMAP Pro's names of what to measure. "polarity" is what this page once sent, and no SCIMAP Pro ever took."""
    return ["polarization" if f == "polarity" else f for f in measure.get("features") or ()] or ["morphology"]


def _measure_spec(info: dict, body: dict, masks: dict, stem: str | None) -> dict:
    """A run that measures a given mask: the table alone, beside the image by default."""
    planned = project.outputs(info["project"], info["image"], body.get("folder"), stem=stem, table_only=True)
    measure = body.get("measure") or {}
    features = [f for f in _features(measure)
                if f != "compartments" or masks.get("nuclei")]
    return {
        "kind": "measure",
        "segment": False,
        "quantify": True,
        "image": info["image"],
        "markers": info["channels"],
        "cells": masks["cells"],
        "nuclei": masks.get("nuclei"),
        "model": None,
        "project": info["project"],
        "label": f"measure-{time.strftime('%Y%m%d-%H%M%S')}",
        "outputDir": planned["folder"],
        "storeDir": planned["folder"],
        "maskFormat": None,
        "tableFormat": planned["tableFormat"],
        "tableStem": planned["stem"],
        "imageId": info["project"],
        "replace": body.get("ifExists") == "replace",
        "quantPixelSize": info.get("pixelSize"),
        "features": features or ["morphology"],
        "statistics": measure.get("statistics") or ["mean", "sum"],
        "percentiles": measure.get("percentiles") or None,
        "planned": planned,
        "batch": body.get("batch"),
    }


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
    if body.get("scope") == "dataset":
        return _run_dataset(info, body)
    try:
        stem = project.clean_stem(body.get("name"))
    except ValueError as error:
        return _error(str(error))
    job_id = jobs.submit(_run_spec(info, body, stem=stem))
    return json_response(jobs.get(job_id))


def _run_spec(info: dict, body: dict, stem: str | None = None) -> dict:
    """One image's run, as the worker reads it from job.json."""
    planned = project.outputs(info["project"], info["image"], body.get("folder"), stem=stem)
    args = _run_args(info, body)
    model_id = args["model"]
    label = f"{_safe(model_id)[:40]}-{time.strftime('%Y%m%d-%H%M%S')}"
    store_dir = (planned["folder"] if planned["maskFormat"] in ("zarr", "both")
                 else str(project.working_root(info["project"])))
    measure = body.get("measure") or {}
    return {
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
        "features": _features(measure),
        "statistics": measure.get("statistics") or ["mean", "sum"],
        "percentiles": measure.get("percentiles") or None,
        "planned": planned,
        "batch": body.get("batch"),
    }


def _channel_names(channels) -> list[str]:
    if isinstance(channels, str):
        return [] if channels == "auto" else [channels]
    out = []
    for item in channels or []:
        out.extend(_channel_names(item))
    return out


def _run_dataset(info: dict, body: dict):
    """The same settings on every image of the project's dataset, one run each,
    one after another. Each image's files go beside it (or in the chosen
    folder), named after it; each run attaches to its own project."""
    dataset = info.get("dataset")
    if not dataset:
        return _error("This image is not in a dataset.")
    batch_id = jobs.new_batch_id()
    body = dict(body, batch=batch_id)
    wanted = _channel_names(body.get("channels"))
    job_ids, skipped = [], []
    for name in dataset["projects"]:
        try:
            other = info if name == info["project"] else project.describe(name)
        except KeyError:
            skipped.append({"project": name, "reason": "The project is gone."})
            continue
        blocking = [p for p in other.get("problems", []) if p["kind"] in ("no-image", "node", "multi", "approx")]
        if blocking:
            skipped.append({"project": name, "reason": blocking[0]["text"]})
            continue
        missing = [c for c in wanted if c not in (other.get("channels") or [])]
        if missing:
            skipped.append({"project": name, "reason": f"It has no {', '.join(missing)} channel."})
            continue
        job_ids.append(jobs.submit(_run_spec(other, body)))
    if not job_ids:
        return _error("No image of this dataset can run with these settings.", skipped=skipped)
    jobs.save_batch(batch_id, dataset, job_ids, skipped, started_from=info["project"])
    return json_response(jobs.batch(batch_id))


@segquant_bp.route("/api/batches")
def batch_active():
    """{batch}: the dataset run still going that holds ?datasource=, or null."""
    name = request.args.get("datasource") or ""
    return json_response({"batch": jobs.active_batch(name) if name else None})


@segquant_bp.route("/api/batches/<batch_id>")
def batch_state(batch_id):
    try:
        return json_response(jobs.batch(batch_id))
    except KeyError:
        return _error("unknown dataset run", 404)


@segquant_bp.route("/api/batches/<batch_id>/cancel", methods=["POST"])
def batch_cancel(batch_id):
    try:
        return json_response(jobs.cancel_batch(batch_id))
    except KeyError:
        return _error("unknown dataset run", 404)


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
    kept.used(job_id, info.get("project"))
    return json_response({"ok": True, **record})


from plexora.plugins.segquant.server import edit_routes  # noqa: E402,F401 - mask correction and Revert (edit_routes.py)
from plexora.plugins.segquant.server import train_routes  # noqa: E402,F401 - Fine-tune model (train_routes.py)
