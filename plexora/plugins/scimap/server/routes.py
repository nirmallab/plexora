"""SCIMAP's HTTP surface: two pages and a small JSON API.

Thin on purpose: parse, call `notebooks` (or `licence`, `export`), translate
the outcome. Status codes mean what they mean in Figure Builder:

    400  the request is wrong; retrying it unchanged fails the same way
    402  SCIMAP Pro's licence refuses the run (Starter's cell cap, a Pro feature)
    404  no such notebook or step
    409  someone else wrote first (stale revision), or the step is busy
    503  SCIMAP Pro is not installed here

On the website (`PLEXORA_BACKEND=browser`) the page renders the desktop-app
notice and every API route answers 409 with it: nothing imports SCIMAP Pro or
starts a worker in a browser tab.
"""

from __future__ import annotations

import hashlib
import json
import os
import re

from flask import Blueprint, Response, jsonify, redirect, render_template, request

from plexora import api
from plexora.plugins.scimap import PLUGIN, VERSION
from plexora.plugins.scimap.server import (errors, install, licence, notebooks, overlay, palette, runner, store,
                                           tools, usage)
# Registers the notebook's table operations here too (a data node imports the module alone).
from plexora.plugins.scimap.server import tableops  # noqa: F401
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.server import context as ctx
from plexora.plugins.scimap.server.context import ContextError
from plexora.server import licence_usage

scimap_bp = Blueprint("scimap", __name__, template_folder="../templates",
                      static_folder="../static", static_url_path="/static")

MAX_BODY_BYTES = 8 * 1024 * 1024
_STATUS = errors.STATUS


def _on_the_website() -> bool:
    return os.environ.get("PLEXORA_BACKEND") == "browser"


def _website_notice():
    from plexora.browser.routes import feature

    return feature("scimap.workspace")


@scimap_bp.before_app_request
def _frame_pieces_once():
    """A piece split before its tissue box was recorded gets one on the server's first request, whatever
    page that is: the viewer opens a piece on its own tissue without its notebook being opened first
    (owner, 2026-12-20). A flag check after the first; the sweep runs on a thread of its own."""
    if not _on_the_website():
        from plexora.plugins.scimap.server import pieceprojects

        pieceprojects.frame_once()


@scimap_bp.before_request
def _desktop_only():
    if _on_the_website() and request.path.startswith(f"{PLUGIN.url_prefix}/api/"):
        return jsonify(success=False, error="desktop_only", handoff=_website_notice()), 409
    return None


#: The notebook AI's own routes: changing anything through them needs its entitlement (credits.ENTITLEMENT); what it
#: made stays readable.
_AI_PATHS = re.compile(r"/api/(studies|notebooks/[^/]+/(assistant|study|home|changed|why|opportunity|jobs|here|away"
                       r"|tasks|branch|questions|ideas))(/|$)")


@scimap_bp.before_request
def _notebook_ai():
    if request.method in ("GET", "HEAD", "OPTIONS") or not _AI_PATHS.match(request.path[len(PLUGIN.url_prefix):]):
        return None
    from plexora.plugins.scimap.server import credits

    if credits.entitled():
        return None
    return jsonify(success=False, error="license_required", entitlement=credits.ENTITLEMENT,
                   message="Notebook AI is not on this licence."), 403


def _body():
    if request.content_length and request.content_length > MAX_BODY_BYTES:
        raise RunError("invalid_input", "The request is too large.")
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _refusal(exc: RunError):
    return jsonify(errors.answer(exc)), _STATUS.get(exc.code, 400)


def _guarded(fn):
    """Translate the plugin's refusals into answers, in one place."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except RunError as exc:
            return _refusal(exc)
        except ContextError as exc:
            return jsonify(success=False, error=exc.code, message=str(exc)), 404
        except store.UnknownNotebook:
            return jsonify(success=False, error="unknown_notebook",
                           message="That notebook no longer exists."), 404
        except store.ConflictError as exc:
            return jsonify(success=False, error="stale_revision", revision=exc.current_revision,
                           message="The notebook changed in another window."), 409
        except licence.LicenceError as exc:
            return jsonify(success=False, error=exc.code, message=str(exc),
                           licence=licence.state()), 400
        except Exception as exc:  # noqa: BLE001 -- no route answers with an HTML 500
            return _refusal(errors.translate(exc))
    wrapper.__name__ = fn.__name__
    return wrapper


@scimap_bp.errorhandler(Exception)
def _backstop(exc):
    """A route that is not guarded still answers JSON on its API paths."""
    from werkzeug.exceptions import HTTPException

    if isinstance(exc, HTTPException):
        if request.path.startswith(f"{PLUGIN.url_prefix}/api/"):
            return jsonify(success=False, error="invalid_input" if exc.code < 500 else "internal_error",
                           message=exc.description or exc.name), exc.code
        return exc
    return _refusal(errors.translate(exc))


def _ok(**values):
    return api.json_response({"success": True, **values})


# -- status ---------------------------------------------------------------


def status_payload() -> dict:
    return {"install": install.probe(), "licence": licence.state(),
            "desktop": install.desktop(), "website": _on_the_website(),
            "palette": list(palette.OKABE_ITO), "warmed": runner.warmed(),
            "version": VERSION,
            # What a feature waits for from SCIMAP Pro: "" when it can run.
            "needs": {feature: install.why_not(feature) for feature in install.NEEDS}}


@scimap_bp.route("/api/status", methods=["GET"])
def status():
    return _ok(status=status_payload())


@scimap_bp.route("/api/tools", methods=["GET"])
def list_tools():
    return _ok(categories=tools.describe(shortcuts=True))


@scimap_bp.route("/api/warm", methods=["POST"])
def warm():
    runner.warm()
    return _ok(warmed=runner.warmed())


@scimap_bp.route("/api/places", methods=["GET"])
@_guarded
def places():
    from plexora.plugins.scimap.server import context

    return _ok(projects=context.projects(), datasets=context.datasets(),
               notebooks=store.list_all())


# -- notebooks ------------------------------------------------------------


@scimap_bp.route("/api/notebooks", methods=["GET"])
@_guarded
def list_notebooks():
    # The first list after a start puts back what an interrupted run half
    # wrote, in every notebook (QA-STATE-03).
    notebooks.reconcile_all()
    kind, ref = request.args.get("kind"), request.args.get("ref")
    if kind and ref:
        return _ok(notebooks=_with_thumbs(notebooks.for_context(kind, ref)))
    return _ok(notebooks=_with_thumbs(store.list_all()))


def _with_thumbs(items):
    """Each notebook's `context.thumbs`: the projects its card pictures, a slide split into tissue pieces as
    its pieces. The whole slide is a wide strip whose middle, all a 4:3 tile shows of it, is background
    (2026-12-22: the Samples cards were black)."""
    from plexora.plugins.scimap.server import pieceprojects

    seen = {}

    def pictures(project):
        if project not in seen:
            try:
                split = pieceprojects.split_of(project) or {}
            except Exception:  # noqa: BLE001 -- the slide itself, as before
                split = {}
            seen[project] = [p["project"] for p in split.get("pieces") or []] or [project]
        return seen[project]

    out = []
    for nb in items or []:
        context = nb.get("context") if isinstance(nb, dict) else None
        if isinstance(context, dict):
            thumbs = [p for q in context.get("projects") or [] if q for p in pictures(q)]
            nb = {**nb, "context": {**context, "thumbs": thumbs}}
        out.append(nb)
    return out


@scimap_bp.route("/api/notebooks", methods=["POST"])
@_guarded
def create_notebook():
    body = _body()
    document = notebooks.create(body.get("kind"), body.get("ref"), body.get("title"),
                                data=body.get("data") or "ask")
    return _ok(notebook_id=document["id"], view=notebooks.view(document["id"]))


@scimap_bp.route("/api/notebooks/<notebook_id>/data_choice", methods=["POST"])
@_guarded
def choose_data(notebook_id):
    """`{data: "copy" | "same"}`: the answer to "This data already has a
    working file" (owner D1)."""
    return _ok(view=notebooks.choose_data(notebook_id, _body().get("data")))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/imported", methods=["POST"])
@_guarded
def restore_imported(notebook_id, cell_id):
    """Put back the imported column a step's Overwrite replaced (its version 0)."""
    return _ok(view=notebooks.restore_imported(notebook_id, cell_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/own_copy", methods=["POST"])
@_guarded
def own_copy(notebook_id):
    """Make this notebook's own copy of a shared working file."""
    return _ok(view=notebooks.own_copy(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>", methods=["GET"])
@_guarded
def get_notebook(notebook_id):
    # `?check=1`: the page opened or came back into focus; look for writes
    # made outside Plexora first (ARCHITECTURE-R5-05).
    # `?guide_catalog=1`: the page opening asks for the guide catalogue with it (`GET .../guide`'s answer).
    return _ok(view=notebooks.view(notebook_id, check=request.args.get("check") == "1",
                                   guide_catalog=request.args.get("guide_catalog") == "1"))


@scimap_bp.route("/api/notebooks/<notebook_id>", methods=["PATCH"])
@_guarded
def patch_notebook(notebook_id):
    body = _body()
    ops = body.get("ops")
    if not isinstance(ops, list):
        raise RunError("invalid_input", "expected a list of operations")
    saves_subsets = any(isinstance(op, dict) and op.get("op") == "set_subsets" for op in ops)
    before = usage.subsets_of(notebook_id) if saves_subsets else None
    from plexora.plugins.scimap.server import learning

    removed = learning.before_ops(notebook_id, ops)  # the assistant's steps a person takes away: a lesson each
    view = notebooks.apply_ops(notebook_id, ops, body.get("revision"))
    usage.ops_done(notebook_id, ops)
    learning.after_ops(notebook_id, removed)
    if saves_subsets:
        usage.subsets_saved(notebook_id, before)
    created = [op.get("_created") for op in ops if op.get("_created")]
    replaced = [op.get("_replaced") for op in ops if op.get("_replaced")]
    return _ok(view=view, created=created, replaced=replaced)


@scimap_bp.route("/api/notebooks/<notebook_id>/exists", methods=["GET"])
@_guarded
def notebook_exists(notebook_id):
    """`{exists}`, nothing read: whether a note a viewer page holds (the way back from gating, drawing)
    still names a notebook. A deleted one's note is dropped there (scimapViewerReturn.js)."""
    return _ok(exists=bool(store.exists(notebook_id)))


@scimap_bp.route("/api/notebooks/<notebook_id>/delete_plan", methods=["GET"])
@_guarded
def notebook_delete_plan(notebook_id):
    """What deleting a notebook could also delete: its data files, and the
    other notebooks working on the same data (`notebooks.delete_plan`)."""
    return _ok(**notebooks.delete_plan(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>", methods=["DELETE"])
@_guarded
def delete_notebook(notebook_id):
    """`{data, also}`: delete the notebook -- and `also` (other notebooks on
    its data) -- and, with `data`, the data files no remaining notebook uses."""
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    body = request.get_json(silent=True) or {}
    also = body.get("also") if isinstance(body.get("also"), list) else []
    out = notebooks.delete_notebooks([notebook_id] + [str(a) for a in also], data=bool(body.get("data")))
    record = overlay.get()
    if record and record.get("notebook_id") in out["deleted"]:
        overlay.clear()
    return _ok(**out)


@scimap_bp.route("/api/notebooks/<notebook_id>/duplicate", methods=["POST"])
@_guarded
def duplicate_notebook(notebook_id):
    document = store.load(notebook_id)
    copy = {k: v for k, v in document.items() if k not in ("id", "revision", "created_at")}
    copy["title"] = f"{document.get('title') or 'Notebook'} copy"
    cells, ids = [], {}
    for cell in document["cells"]:
        clone = {**cell, "id": store.new_cell_id(), "job_id": None, "folder": None}
        ids[cell["id"]] = clone["id"]
        cells.append(clone)
    copy["cells"] = cells
    made = store.create(copy)
    usage.use("notebook.book.create")
    from plexora.plugins.scimap.server import questions

    asked = questions.carried(notebook_id)
    if asked:
        # The questions follow, each verdict read from the copy's own steps.
        text = re.sub(r"c_[0-9a-f]{8}", lambda m: ids.get(m.group(0), m.group(0)), json.dumps(asked))
        questions.put_carried(made["id"], json.loads(text))
    return _ok(notebook_id=made["id"])


@scimap_bp.route("/api/notebooks/<notebook_id>/usage", methods=["POST"])
def notebook_usage(notebook_id):
    """What only the page knows for the visit's flows (usage.py): `{event}` is `left` (the page is going),
    `back` (it returned from the browser's cache), `subset_tree` (its sheet opened) or `phenotype_<step>`."""
    event = str(_body().get("event") or "")
    if event == "left":
        usage.left(notebook_id)
    elif store.exists(notebook_id):
        if event == "back":
            usage.opened(notebook_id)
        elif event == "subset_tree":
            usage.step(notebook_id, event, "open")
        elif event == "phenotype_review":
            usage.reviewed(notebook_id)
        elif event in ("phenotype_open", "phenotype_define", "phenotype_check"):
            usage.step(notebook_id, "phenotype", event[len("phenotype_"):])
    return "", 204


@scimap_bp.route("/api/notebooks/<notebook_id>/plan", methods=["GET"])
@_guarded
def prepare_plan(notebook_id):
    document = store.load(notebook_id)
    folder = request.args.get("folder") or document.get("results_dir") or ""
    return _ok(plan=notebooks.prepare_plan(document, folder))


@scimap_bp.route("/api/notebooks/<notebook_id>/column", methods=["GET"])
@_guarded
def column_summary(notebook_id):
    return _ok(summary=notebooks.column_summary(notebook_id, request.args.get("name") or "",
                                                       cell_id=request.args.get("cell") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/run_all", methods=["POST"])
@_guarded
def run_all(notebook_id):
    # `unverified`: "Re-run the notebook", which also runs the results an
    # older Plexora made (ARCHITECTURE-R5-06).
    body = request.get_json(silent=True) or {}
    return _ok(queued=notebooks.run_all(notebook_id, unverified=bool(body.get("unverified")),
                                      outdated=bool(body.get("outdated"))),
               view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/run", methods=["POST"])
@_guarded
def run_cell(notebook_id, cell_id):
    body = _body()
    sample = body.get("sample")
    queued = notebooks.run_cell(notebook_id, cell_id, sample=int(sample) if sample else None,
                                on_clash=body.get("on_clash"), confirm=bool(body.get("confirm")),
                                keep_as=body.get("keep_as"), revision=body.get("revision"))
    return _ok(**queued, view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/cancel", methods=["POST"])
@_guarded
def cancel_cell(notebook_id, cell_id):
    notebooks.cancel_cell(notebook_id, cell_id)
    return _ok(view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/result", methods=["GET"])
@_guarded
def cell_result(notebook_id, cell_id):
    from plexora.plugins.scimap.server import results

    return _ok(result=results.for_page(notebooks.summary(notebook_id, cell_id,
                                                         refresh=request.args.get("refresh") == "1")))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/grids.csv", methods=["GET"])
@_guarded
def cell_grids_csv(notebook_id, cell_id):
    """An interaction or distance step's per-image grids, as CSV (the page never holds them)."""
    from plexora.plugins.scimap.server import results, store
    from plexora.plugins.scimap.server.notebooks import RunError

    cell = notebooks._find(store.load(notebook_id), cell_id) or {}
    if cell.get("tool") not in results.GRID_TOOLS:
        raise RunError("invalid_input", "Only interaction and distance steps have per-image grids.")
    with usage.exporting(notebook_id, "csv"):
        name, text = results.grids_csv(cell["tool"], notebooks.summary(notebook_id, cell_id))
    return Response(text.encode("utf-8"), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": _attachment(name)})


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/stability", methods=["GET", "POST"])
@_guarded
def cell_stability(notebook_id, cell_id):
    """A clustering's stability check: GET what is kept, POST to run it."""
    return _ok(stability=notebooks.stability(notebook_id, cell_id, compute=request.method == "POST"))


@scimap_bp.route("/api/notebooks/<notebook_id>/noticed", methods=["GET"])
@_guarded
def noticed(notebook_id):
    """What does not fit in the gates and cell types the steps rest on, asked for once the page is drawn."""
    from plexora.plugins.scimap.server import secondlook

    return _ok(**secondlook.everywhere(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/flagged_by_type", methods=["GET"])
@_guarded
def cell_flagged_by_type(notebook_id, cell_id):
    """Check quality's share flagged per cell type; `keep` (comma-separated) names the reasons that stay."""
    keep = request.args.get("keep")
    return _ok(by_type=notebooks.flagged_by_type(notebook_id, cell_id,
                                                 None if keep is None else [k for k in keep.split(",") if k]))


# -- the QC review (qcreview) ----------------------------------------------------


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/quality_plan", methods=["GET"])
@_guarded
def cell_quality_plan(notebook_id, cell_id):
    """The checks a Check quality step would run on this data, for its card before the run."""
    return _ok(plan=notebooks.quality_plan(notebook_id, cell_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review", methods=["GET"])
@_guarded
def cell_review(notebook_id, cell_id):
    """A Check quality step's QC review: its findings, the ledger of every cell's flags and the draft."""
    from plexora.plugins.scimap.server import qcreview

    review = qcreview.state(notebook_id, cell_id)
    usage.step(notebook_id, "qc_review", "open")
    return _ok(review=review)


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/distribution", methods=["GET"])
@_guarded
def cell_review_distribution(notebook_id, cell_id):
    from plexora.plugins.scimap.server import qcreview

    found = qcreview.distribution(notebook_id, cell_id, request.args.get("finding") or "",
                                  request.args.get("image") or None)
    # Asked for by a finding's own page alone: somebody is reading it.
    usage.findings_read(notebook_id)
    return _ok(distribution=found)


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/map.png", methods=["GET"])
@_guarded
def cell_review_map(notebook_id, cell_id):
    """One image's cells, the finding's lit: a PNG, y down as in the image."""
    from flask import Response

    from plexora.plugins.scimap.server import qcreview

    try:
        size = int(request.args.get("size") or 520)
    except ValueError:
        size = 520
    decisions = _through_decisions()
    data = qcreview.map_png(notebook_id, cell_id, request.args.get("finding") or None,
                            request.args.get("image") or "", size=size, decisions=decisions)
    response = Response(data, mimetype="image/png")
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


def _through_decisions():
    """The cycles finding follows the draft: the cycle kept through, from the page (`through`)."""
    if request.args.get("through"):
        try:
            return {"cycles": {"through": int(request.args["through"])}}
        except ValueError:
            return None
    return None


def _binary(data):
    from flask import Response

    response = Response(data, mimetype="application/octet-stream")
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/points.bin", methods=["GET"])
@_guarded
def cell_review_points(notebook_id, cell_id):
    """One image's cell positions for the zoomable map: float32 x, y interleaved."""
    from plexora.plugins.scimap.server import qcreview

    return _binary(qcreview.points(notebook_id, cell_id, request.args.get("image") or ""))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/flags.bin", methods=["GET"])
@_guarded
def cell_review_flags(notebook_id, cell_id):
    """One finding's flag for each of one image's cells: a byte each, in the order of points.bin."""
    from plexora.plugins.scimap.server import qcreview

    return _binary(qcreview.flags(notebook_id, cell_id, request.args.get("finding") or "",
                                  request.args.get("image") or "", decisions=_through_decisions()))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/values.bin", methods=["GET"])
@_guarded
def cell_review_values(notebook_id, cell_id):
    """One image's cells on a movable cut-off's own scale (MADs, or neighbors): float32 each, in the order of
    points.bin, so the map follows a dragged cut-off with nothing run."""
    from plexora.plugins.scimap.server import qcreview

    return _binary(qcreview.setting_values(notebook_id, cell_id, request.args.get("finding") or "",
                                           request.args.get("image") or ""))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/by_type", methods=["POST"])
@_guarded
def cell_review_by_type(notebook_id, cell_id):
    from plexora.plugins.scimap.server import qcreview

    body = _body()
    return _ok(by_type=qcreview.by_type(notebook_id, cell_id, body.get("decisions") or {},
                                        suggested=bool(body.get("suggested"))))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/examples", methods=["POST"])
@_guarded
def cell_review_examples(notebook_id, cell_id):
    from plexora.plugins.scimap.server import qcexamples

    body = _body()
    return _ok(examples=qcexamples.examples(notebook_id, cell_id, str(body.get("finding") or ""),
                                            image=body.get("image") or None, how=body.get("how") or "extreme",
                                            channels=body.get("channels") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/view", methods=["POST"])
@_guarded
def cell_review_view(notebook_id, cell_id):
    """View in tissue: the viewer opens on one finding's cells."""
    from plexora.plugins.scimap.server import qcreview

    body = _body()
    shown = qcreview.view_finding(notebook_id, cell_id, str(body.get("finding") or ""),
                                  image=body.get("image") or None) or {}
    usage.use("notebook.tissue.open")
    return _ok(**shown)


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/cutoff", methods=["POST"])
@_guarded
def cell_review_cutoff(notebook_id, cell_id):
    """Move one finding's cut-off for the whole Check quality step, and run it again."""
    from plexora.plugins.scimap.server import qcreview

    body = _body()
    return _ok(**qcreview.move_cutoff(notebook_id, cell_id, str(body.get("finding") or ""), body.get("value")))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/review/apply", methods=["POST"])
@_guarded
def cell_review_apply(notebook_id, cell_id):
    """Make or update Passed quality from the review's decisions, and run it."""
    from plexora.plugins.scimap.server import qcreview

    body = _body()
    switch = [str(s) for s in body.get("switch") or []][:50]
    applied = qcreview.apply(notebook_id, cell_id, body.get("decisions") or {},
                             use_suggestions=bool(body.get("use_suggestions")), switch=switch)
    usage.use("notebook.qc.review")
    usage.step(notebook_id, "qc_review", "apply")
    usage.ended(notebook_id, "qc_review")
    return _ok(**applied)


@scimap_bp.route("/api/notebooks/<notebook_id>/pieces", methods=["POST"])
@_guarded
def notebook_pieces(notebook_id):
    """The Tissue pieces answers of Prepare's card (pieces.py): `{answers?, apply?}`. The answers are kept as the
    draft; `apply` writes them into the data."""
    from plexora.plugins.scimap.server import pieces

    body = _body()
    answers = body.get("answers") if isinstance(body.get("answers"), dict) else None
    return _ok(**pieces.answer(notebook_id, answers, apply=bool(body.get("apply"))))


@scimap_bp.route("/api/notebooks/<notebook_id>/pieces/early", methods=["GET"])
@_guarded
def notebook_pieces_early(notebook_id):
    """Tissue pieces before the first Prepare (piecesearly.py): where the background look stands, started when
    it has not run for the columns as they are. `{status, done, total, stage, pieces?}`."""
    from plexora.plugins.scimap.server import piecesearly

    return _ok(**piecesearly.status(notebook_id, start=request.args.get("start") != "0"))


@scimap_bp.route("/api/notebooks/<notebook_id>/pieces.png", methods=["GET"])
@_guarded
def notebook_pieces_map(notebook_id):
    """One image's cells as Prepare found them, a colour per piece of tissue, the small parts grey: a PNG, y
    down as in the image."""
    from flask import Response

    from plexora.plugins.scimap.server import pieces

    def number(name, default):
        try:
            return int(request.args.get(name) or default)
        except ValueError:
            return default

    data = pieces.map_png(notebook_id, request.args.get("image") or "", under=number("under", pieces.UNDER),
                          size=number("size", 360))
    response = Response(data, mimetype="image/png")
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/history", methods=["GET"])
@_guarded
def cell_history(notebook_id, cell_id):
    return _ok(history=notebooks.history(notebook_id, cell_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/compare", methods=["GET"])
@_guarded
def cell_compare(notebook_id, cell_id):
    try:
        a, b = int(request.args.get("a", "")), int(request.args.get("b", ""))
    except ValueError as exc:
        raise RunError("invalid_input", "Choose two versions to compare.") from exc
    return _ok(compare=notebooks.compare(notebook_id, cell_id, a, b))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/current", methods=["POST"])
@_guarded
def cell_make_current(notebook_id, cell_id):
    version = _body().get("version")
    if version is None:
        raise RunError("invalid_input", "Which version?")
    return _ok(view=notebooks.make_current(notebook_id, cell_id, int(version),
                                           confirm=bool(_body().get("confirm"))))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/advanced", methods=["POST"])
@_guarded
def cell_advanced(notebook_id, cell_id):
    """Check one function's Advanced box as it is typed."""
    from plexora.plugins.scimap.server import advanced, tools

    body = _body()
    document = store.load(notebook_id)
    cell = notebooks._find(document, cell_id)
    params = {**(cell.get("params") or {}), **(body.get("params") or {})}
    params.pop("advanced", None)
    key = body.get("key") or advanced.analysis(cell["tool"], params)
    allowed = {f["key"] for f in advanced.functions(cell["tool"], params)}
    if key not in allowed:
        raise RunError("invalid_input", f"This step does not call {key}.")
    form, place = {}, None
    if key == advanced.analysis(cell["tool"], params):
        work = notebooks.work_of(document)

        def run(settings):
            return tools.effective(cell["tool"], settings, work, document, cell_id)["kwargs"]

        try:
            form = run(params)
        except (ValueError, RunError):  # a refusal (Compare's too few samples) checks against the bare form
            form = {}
        place = advanced.placer(cell["tool"], params, run)
    return _ok(check=advanced.check(cell["tool"], key, body.get("text") or "", form, place))


@scimap_bp.route("/api/notebooks/<notebook_id>/data", methods=["GET"])
@_guarded
def notebook_data(notebook_id):
    from plexora.plugins.scimap.server import data

    return _ok(data=data.compact(data.view(notebook_id)))


@scimap_bp.route("/api/notebooks/<notebook_id>/marker_names", methods=["POST"])
@_guarded
def notebook_marker_names(notebook_id):
    """What Preprocess's Marker names would rename (`data.marker_rename_plan`):
    `{text}`, `{path}` or `{mapping}`. Nothing is saved here; the step's
    `rename` param is, by the page, once the scientist is done."""
    from plexora.plugins.scimap.server import data

    return _ok(**data.marker_rename_plan(notebook_id, _body()))


@scimap_bp.route("/api/notebooks/<notebook_id>/marker_names/apply", methods=["POST"])
@_guarded
def notebook_marker_names_apply(notebook_id):
    """Rename the notebook's markers (`data.apply_marker_rename`): `{mapping}`,
    {table name: new name}. Written into each local .h5ad table; a CSV's
    names change in the working file only."""
    from plexora.plugins.scimap.server import data

    out = data.apply_marker_rename(notebook_id, _body().get("mapping") or {})
    return _ok(**out, view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/data", methods=["POST"])
@_guarded
def notebook_data_edit(notebook_id):
    """One edit to the notebook's data, written to Plexora's records:
    `{add: [projects]}`, `{remove: project}` or `{rename: name}`."""
    from plexora.plugins.scimap.server import data

    body = _body()
    if body.get("add") is not None:
        out = data.add_projects(notebook_id, list(body["add"]))
    elif body.get("remove"):
        out = data.remove_project(notebook_id, body["remove"])
    elif body.get("rename") is not None:
        out = data.rename_dataset(notebook_id, body["rename"])
    else:
        raise RunError("invalid_input", "expected add, remove or rename")
    return _ok(data=data.compact(out), view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/data/tables", methods=["POST"])
@_guarded
def notebook_add_table(notebook_id):
    """`{path}`: a cell table registered as a project and added to the
    notebook's data (Prepare's Data step, a dropped or browsed table)."""
    from plexora.plugins.scimap.server import data

    body = _body()
    out = data.add_table(notebook_id, body.get("path"), body.get("split_by"))
    return _ok(data=data.compact(out), added=out.get("added"), view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/data/image", methods=["POST"])
@_guarded
def notebook_link_image(notebook_id):
    """`{project, image, mask?}`: link a tissue image (and a mask) to a
    table-only project of the notebook (D6), through the core's sample re-import."""
    from plexora.plugins.scimap.server import data

    body = _body()
    data.link_image(notebook_id, body.get("project"), body.get("image"), body.get("mask"))
    return _ok(linked=body.get("project"), view=notebooks.view(notebook_id))


@scimap_bp.route("/api/tables/inspect", methods=["POST"])
@_guarded
def inspect_table_path():
    """`{path}`: what a path is before the start page makes anything of it --
    one table, a folder of tables, something for the main importer, or
    nothing. Read-only. `{path, kind, name, tables, other, importable, plan}`."""
    from plexora.plugins.scimap.server import table_inspect

    return _ok(**table_inspect.inspect(_body().get("path")))


@scimap_bp.route("/api/tables", methods=["POST"])
@_guarded
def new_table_notebook():
    """`{path, split_by}`: a cell table dropped with nothing open. It becomes a
    project (one per image with `split_by`, a column), and a notebook is made
    for it, opened on Prepare's setup.
    `{paths, dataset, split_by}`: several tables (an inspected folder), one
    project each -- one per image for a table `split_by` (`{path: column}`)
    names -- in ONE new dataset and a dataset notebook; a table that cannot be
    read is skipped (`skipped: [{name, reason}]`). One path is the
    single-table case."""
    from plexora.plugins.scimap.server import data

    body = _body()
    paths = body.get("paths")
    if paths is not None:
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise RunError("invalid_input", "paths is a list of table paths.")
        paths = [p for p in paths if p.strip()]
        if not paths:
            raise RunError("invalid_input", "Choose a cell table.")
    split = body.get("split_by")
    if paths and len(paths) > 1:
        # `split_by` here is `{path: column}`: the tables to make one project per image of.
        made = data.create_tables(paths, body.get("dataset"), split if isinstance(split, dict) else None)
        document = notebooks.create("dataset", made["dataset_id"])
        return _ok(notebook_id=document["id"], dataset_id=made["dataset_id"],
                   projects=made["projects"], skipped=made["skipped"],
                   view=notebooks.view(document["id"]))
    made = data.create_table_project(paths[0] if paths else body.get("path"),
                                     split_by=split if isinstance(split, str) else None)
    names = made.get("projects") or [made["name"]]
    dataset_id = None
    if len(names) > 1:
        found = next((d for d in api.list_datasets() if names[0] in d.get("projects", ())), None)
        dataset_id = found["id"] if found else None
        document = notebooks.create("dataset", found["id"]) if found else notebooks.create("project", names[0])
    else:
        document = notebooks.create("project", made["name"])
    return _ok(project=made["name"], notebook_id=document["id"], dataset_id=dataset_id,
               projects=names, skipped=[], view=notebooks.view(document["id"]))


@scimap_bp.route("/api/notebooks/<notebook_id>/data/projects/<name>", methods=["GET"])
@_guarded
def notebook_project_columns(notebook_id, name):
    from plexora.plugins.scimap.server import data

    document = store.load(notebook_id)
    if name not in document["context"]["projects"] and name not in data.piece_projects(document):
        raise RunError("invalid_input", f"{name} is not part of this notebook's data.")
    return _ok(project=data.project_columns(name))


@scimap_bp.route("/api/notebooks/<notebook_id>/data/projects/<name>", methods=["POST"])
@_guarded
def notebook_project_edit(notebook_id, name):
    from plexora.plugins.scimap.server import data

    out = data.edit_project(notebook_id, name, _body().get("edits") or {})
    return _ok(data=data.compact(out), project=data.project_columns(name), view=notebooks.view(notebook_id))


@scimap_bp.route("/api/stamp", methods=["GET"])
@_guarded
def records_stamp():
    """Changes whenever a project or dataset record changes anywhere, so the
    page redraws its data from Plexora. With `notebook`, also the revision of
    its projects' stored gates: a gate moved in the viewer reaches the page
    within one poll (Gate cells reloads, Cell types from gates goes stale)."""
    from plexora import api
    from plexora.plugins.scimap.server import gates

    out = {"stamp": api.records_stamp()}
    notebook_id = request.args.get("notebook")
    if notebook_id:
        # The notebook's revision: an edit made in another tab or by an agent
        # reaches this page on its next poll (QA-STATE-06).
        try:
            out["revision"] = store.load(notebook_id).get("revision")
        except Exception:  # noqa: BLE001 -- the stamp always answers
            out["revision"] = None
        try:
            out["gates"] = gates.revision(store.load(notebook_id))
        except Exception:  # noqa: BLE001 -- a notebook gone or unreadable has no gates to watch
            out["gates"] = None
        # The regions drawn in the viewer: a change is recorded in the
        # notebook at once and Regions from the viewer follows it when idle.
        try:
            from plexora.plugins.scimap.server import regions as _regions

            out["regions"] = _regions.digest(store.load(notebook_id))
            out["regions_pending"] = notebooks.sync_regions(notebook_id)
        except Exception:  # noqa: BLE001 -- the stamp always answers
            out["regions"] = None
        # What runs now, and at which stage: Save and view leaves for the
        # viewer once the save says the viewer has the gates.
        out["running"] = [{"cell_id": j["cell_id"], "status": j["status"], "stage": j["stage"]}
                          for j in runner.active(notebook_id)]
        # The conversation, asked in another tab: this one follows it from its next poll.
        from plexora.plugins.scimap.server import assistant

        out["talk"] = assistant.stamp(notebook_id)
        # The guide's progress revision: a step marked in another window or on
        # the viewer reaches the page on its existing poll.
        from plexora.plugins.scimap.server import guide

        try:
            out["guide"] = guide.progress_of(notebook_id)["rev"] if store.exists(notebook_id) else 0
        except Exception:  # noqa: BLE001 -- the stamp always answers
            out["guide"] = 0
    return _ok(**out)


# -- guided analysis -------------------------------------------------------


def _guide_inputs(notebook_id):
    """The notebook as the guide reads it: the same view the page draws (no guide state in it)."""
    view = notebooks.view(notebook_id, guide=False)
    return view["notebook"], view["working"], notebooks.guide_bits(view)


def _guide_state(notebook_id, progress, guide_id=None):
    from plexora.plugins.scimap.server import guide

    guide_id = guide_id or progress.get("active")
    if not guide_id or not guide.known(guide_id):
        return None
    document, work, bits = _guide_inputs(notebook_id)
    return guide.state(guide_id, document, work, bits, progress)


def _unknown_guide():
    return jsonify(success=False, error="unknown_guide", message="That guide does not exist."), 404


@scimap_bp.route("/api/notebooks/<notebook_id>/guide", methods=["GET"])
@_guarded
def guide_catalog(notebook_id):
    from plexora.plugins.scimap.server import guide

    progress = guide.progress_of(notebook_id)
    document, work, bits = _guide_inputs(notebook_id)
    return _ok(catalog=guide.catalog(document, work, bits, progress), progress=progress, prefs_hint=None)


@scimap_bp.route("/api/notebooks/<notebook_id>/guide/state", methods=["GET"])
@_guarded
def guide_state(notebook_id):
    from plexora.plugins.scimap.server import guide

    progress = guide.progress_of(notebook_id)
    return _ok(state=_guide_state(notebook_id, progress), progress=progress)


@scimap_bp.route("/api/notebooks/<notebook_id>/guide/<guide_id>", methods=["GET"])
@_guarded
def guide_resolved(notebook_id, guide_id):
    from plexora.plugins.scimap.server import guide

    progress = guide.progress_of(notebook_id)
    if not guide.known(guide_id):
        return _unknown_guide()
    document, work, bits = _guide_inputs(notebook_id)
    return _ok(guide=guide.resolve(guide_id, document, work, bits, progress),
               state=guide.state(guide_id, document, work, bits, progress), progress=progress)


@scimap_bp.route("/api/notebooks/<notebook_id>/guide", methods=["PUT"])
@_guarded
def guide_ops(notebook_id):
    from plexora.plugins.scimap.server import guide

    body = _body()
    try:
        progress = guide.apply_ops(notebook_id, body.get("ops"))
    except guide.UnknownGuide:
        return _unknown_guide()
    usage.guided(body.get("ops"))
    return _ok(progress=progress, state=_guide_state(notebook_id, progress))


@scimap_bp.route("/api/tools/<tool_id>/functions", methods=["GET"])
@_guarded
def tool_functions(tool_id):
    from plexora.plugins.scimap.server import advanced, tools

    if tool_id not in tools.TOOLS:
        raise RunError("invalid_input", f"unknown tool {tool_id!r}")
    engine = request.args.get("engine") or None
    return _ok(functions=advanced.functions(tool_id, {"engine": engine} if engine else None))


@scimap_bp.route("/api/notebooks/<notebook_id>/reading", methods=["POST"])
@_guarded
def notebook_reading(notebook_id):
    return _ok(**notebooks.reading(notebook_id, _body().get("memory")), view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/data-card", methods=["POST"])
@_guarded
def notebook_data_card(notebook_id):
    """The "Here is your data" card: confirm it, change the positions' unit, use or stop using the
    results already in the file."""
    from plexora.plugins.scimap.server import datacard

    return _ok(view=datacard.act(notebook_id, _body()))


@scimap_bp.route("/api/notebooks/<notebook_id>/samples", methods=["GET"])
@_guarded
def notebook_samples(notebook_id):
    from plexora.plugins.scimap.server import samples

    document = store.load(notebook_id)
    table = samples.get(document["context"])
    work = notebooks.work_of(document)
    images = work.get("images") if work.get("exists") else notebooks._images_before(document)
    return _ok(samples=table, images=images, match=samples.matched(table, images))


@scimap_bp.route("/api/notebooks/<notebook_id>/samples", methods=["PUT"])
@_guarded
def notebook_samples_put(notebook_id):
    return _ok(**notebooks.save_samples(notebook_id, _body().get("samples") or {}),
               view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/samples/import", methods=["POST"])
@_guarded
def notebook_samples_import(notebook_id):
    """A CSV or Excel sheet, read into a table for the page to show; saved
    only when the user saves it."""
    from plexora.plugins.scimap.server import samples

    upload = request.files.get("file")
    if upload is None:
        raise RunError("invalid_input", "Choose a CSV or Excel file.")
    payload = upload.read(20 * 1024 * 1024 + 1)
    if len(payload) > 20 * 1024 * 1024:
        raise RunError("invalid_input", "That sheet is larger than 20 MB.")
    try:
        table = samples.from_file(upload.filename or "sheet.csv", payload)
    except Exception as exc:  # noqa: BLE001 -- a sheet we cannot read
        raise RunError("invalid_input", f"That file could not be read as a table: {exc}") from exc
    return _ok(samples=table)


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/figures", methods=["GET"])
@_guarded
def cell_figures(notebook_id, cell_id):
    return _ok(figures=notebooks.figures_for(notebook_id, cell_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/draw", methods=["POST"])
@_guarded
def cell_draw(notebook_id, cell_id):
    """One view of the step's result, drawn from what its run stored."""
    body = request.get_json(silent=True) or {}
    opts = body.get("opts") if isinstance(body.get("opts"), dict) else {}
    return _ok(figure=notebooks.view_for(notebook_id, cell_id, str(body.get("view") or ""), opts,
                                         compute=bool(body.get("compute"))))


def _attachment(name) -> str:
    """A download's Content-Disposition: an ASCII name every browser reads, and the real one (a label in
    another script, or with a quote) as RFC 5987's filename*. A raw quote or non-Latin-1 name broke the header."""
    from urllib.parse import quote

    plain = re.sub(r'[^A-Za-z0-9._ -]+', "_", str(name)).strip() or "download"
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(str(name), safe='')}"


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/figures/<name>.<fmt>", methods=["GET"])
@_guarded
def cell_figure_file(notebook_id, cell_id, name, fmt):
    from plexora.plugins.scimap.server import figures

    if fmt not in figures.FORMATS:
        raise RunError("invalid_input", f"Unknown format {fmt!r}: PNG, PDF or SVG.")
    view = request.args.get("view") or None
    try:
        opts = json.loads(request.args.get("opts") or "{}")
    except ValueError as exc:
        raise RunError("invalid_input", "The view settings are not valid JSON.") from exc
    with usage.exporting(notebook_id, fmt):
        data, filename = notebooks.figure_file(notebook_id, cell_id, name, fmt, view=view,
                                               opts=opts if isinstance(opts, dict) else {})
    return Response(data, mimetype=figures.FORMATS[fmt],
                    headers={"Content-Disposition": _attachment(filename), "Cache-Control": "no-store"})


@scimap_bp.route("/vendor/plotly.min.js", methods=["GET"])
def plotly_js():
    """plotly.js from the installed plotly package, the same build SCIMAP Pro's
    figures were made for, so nothing is fetched from a CDN."""
    import importlib.util
    from pathlib import Path

    from flask import send_file

    spec = importlib.util.find_spec("plotly")
    if spec is None or not spec.origin:
        return Response("plotly is not installed", status=404, mimetype="text/plain")
    path = Path(spec.origin).parent / "package_data" / "plotly.min.js"
    if not path.is_file():
        return Response("plotly.js is missing", status=404, mimetype="text/plain")
    response = send_file(path, mimetype="text/javascript", max_age=86400)
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/colors", methods=["GET"])
@_guarded
def cell_colors(notebook_id, cell_id):
    column = request.args.get("column") or ""
    return _ok(colors=notebooks.color_codes(notebook_id, cell_id, column))


@scimap_bp.route("/api/notebooks/<notebook_id>/colors", methods=["POST"])
@_guarded
def notebook_color(notebook_id):
    """`{column, category, color}`: a person's colour for one group, everywhere in this notebook."""
    store.load(notebook_id)  # a notebook that is not there is a 404, not a new map
    body = _body()
    return _ok(colors=palette.set_color(notebook_id, body.get("column"), body.get("category"), body.get("color")))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/lasso", methods=["POST"])
@_guarded
def cell_lasso(notebook_id, cell_id):
    body = _body()
    polygon = body.get("polygon")
    if not isinstance(polygon, list) or len(polygon) < 3:
        raise RunError("invalid_input", "A selection needs at least three points.")
    return _ok(selection=notebooks.lasso(notebook_id, cell_id, polygon, body.get("color")))


# -- the embedding (every cell, binary) and labels --------------------------


def _binary(payload: bytes):
    response = Response(payload, mimetype="application/octet-stream")
    response.headers["Cache-Control"] = "no-store"
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/embedding", methods=["GET"])
@_guarded
def embedding_info(notebook_id):
    return _ok(embedding=notebooks.embedding_info(notebook_id, request.args.get("cell") or None,
                                                  data_id=request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/embedding/coords", methods=["GET"])
@_guarded
def embedding_coords(notebook_id):
    key = request.args.get("key") or "X_umap"
    try:
        dims = tuple(int(v) for v in (request.args.get("dims") or "0,1").split(","))[:2]
    except ValueError:
        raise RunError("invalid_input", "dims is two numbers, as 0,1")
    return _binary(notebooks.embedding_coords(notebook_id, key, dims if len(dims) == 2 else (0, 1),
                                              image=request.args.get("image") or None,
                                              cell_id=request.args.get("cell") or None,
                                              data_id=request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/gate/setup", methods=["GET"])
@_guarded
def gate_setup(notebook_id):
    from plexora.plugins.scimap.server import gatestep

    log = request.args.get("log")
    return _ok(setup=gatestep.setup(notebook_id, request.args.get("layer") or None,
                                    None if log is None else log == "1", cell_id=request.args.get("cell") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/objects/check", methods=["GET"])
@_guarded
def objects_check(notebook_id):
    """The data objects whose file is gone (the page's missing-files modal);
    those found by name nearby are taken up without asking, and data no one
    saved is made again from its record (`remade`, the names)."""
    return _ok(**notebooks.check_files(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/objects/save", methods=["POST"])
@_guarded
def objects_save(notebook_id):
    body = _body()
    items = body.get("items") if isinstance(body.get("items"), list) else []
    return _ok(view=notebooks.save_data(notebook_id, items))


@scimap_bp.route("/api/notebooks/<notebook_id>/objects/locate", methods=["POST"])
@_guarded
def objects_locate(notebook_id):
    body = _body()
    return _ok(view=notebooks.locate_data(notebook_id, str(body.get("data_id") or ""), body.get("path")))


@scimap_bp.route("/api/notebooks/<notebook_id>/objects/remove", methods=["POST"])
@_guarded
def objects_remove(notebook_id):
    return _ok(view=notebooks.remove_data(notebook_id, str(_body().get("data_id") or "")))


@scimap_bp.route("/api/notebooks/<notebook_id>/objects/rebuild", methods=["POST"])
@_guarded
def objects_rebuild(notebook_id):
    return _ok(**notebooks.rebuild_data(notebook_id, str(_body().get("data_id") or "")))


@scimap_bp.route("/api/notebooks/<notebook_id>/subset/count", methods=["POST"])
@_guarded
def subset_count(notebook_id):
    body = _body()
    where = body.get("where") if isinstance(body.get("where"), dict) else {}
    return _ok(**notebooks.subset_count(notebook_id, body.get("cell") or None, where))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/setup", methods=["GET"])
@_guarded
def regions_setup(notebook_id):
    from plexora.plugins.scimap.server import regionstep

    # `known`: the ROI sheet's ledger, `{project: digest}` as JSON; those projects' regions are not sent again.
    try:
        known = json.loads(request.args.get("known") or "null")
    except ValueError:
        known = None
    return _ok(setup=regionstep.setup(notebook_id, request.args.get("cell") or None,
                                      known if isinstance(known, dict) else None))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/outlines", methods=["GET"])
@_guarded
def regions_outlines(notebook_id):
    """One image's stored regions, outlined over its cells (the working file's coordinates)."""
    from plexora.plugins.scimap.server import regionfiles

    return _ok(outlines=regionfiles.outlines(notebook_id, request.args.get("image") or ""))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/outcome", methods=["GET"])
@_guarded
def regions_outcome(notebook_id):
    """What a done Regions step wrote: cells per ROI category and name, and outside."""
    from plexora.plugins.scimap.server import regionstep

    return _ok(outcome=regionstep.outcome(notebook_id, request.args.get("cell") or ""))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/counts", methods=["GET"])
@_guarded
def regions_counts(notebook_id):
    """The cells inside each stored region of one image, as the step's run counts them."""
    from plexora.plugins.scimap.server import regionfiles

    return _ok(counts=regionfiles.counts(notebook_id, request.args.get("image") or ""))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/import/parse", methods=["POST"])
@_guarded
def regions_import_parse(notebook_id):
    """A dropped QuPath, OMERO or Plexora file, kept with the notebook and read by SCIMAP Pro."""
    from plexora.plugins.scimap.server import regionfiles

    upload = request.files.get("file")
    if upload is None:
        raise RunError("invalid_input", "Choose an ROI file.")
    return _ok(file=regionfiles.parse(notebook_id, upload.filename, upload.read(regionfiles.MAX_BYTES + 1)))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/import/preview", methods=["POST"])
@_guarded
def regions_import_preview(notebook_id):
    """A kept file placed on one image: cells per region, and the regions off the image."""
    from plexora.plugins.scimap.server import regionfiles

    body = _body()
    offset = body.get("offset") if isinstance(body.get("offset"), list) and len(body["offset"]) == 2 else (0, 0)
    try:
        scale = float(body.get("scale") or 1.0)
    except (TypeError, ValueError):
        raise RunError("invalid_input", "The scale is a number.")
    return _ok(preview=regionfiles.preview(notebook_id, str(body.get("file") or ""), str(body.get("image") or ""),
                                           scale, offset))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/save", methods=["POST"])
@_guarded
def regions_save(notebook_id):
    """The Regions sheet's save: regions into each project, choices into the step, then its run."""
    from plexora.plugins.scimap.server import regionwrite

    return _ok(**regionwrite.save(notebook_id, _body()))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/overlaps", methods=["POST"])
@_guarded
def regions_overlaps(notebook_id):
    """The cells two categories of one column share, were the ROI sheet's work saved as it is (nothing is written)."""
    from plexora.plugins.scimap.server import regionoverlap

    return _ok(overlaps=regionoverlap.check(notebook_id, _body()))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/trim", methods=["POST"])
@_guarded
def regions_trim(notebook_id):
    """One ROI of the sheet's work, cut back to the edges of those it overlaps (nothing is written)."""
    from plexora.plugins.scimap.server import regionoverlap

    return _ok(**regionoverlap.trim(notebook_id, _body()))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/keep-rois", methods=["POST"])
@_guarded
def keep_rois(notebook_id, cell_id):
    """An Outline regions step's outlines, kept as ROIs; `leave_out` names those that are not the structure."""
    from plexora.plugins.scimap.server import outlinestep

    body = _body()
    return _ok(**outlinestep.keep(notebook_id, cell_id, name=body.get("name"), leave_out=body.get("leave_out") or ()))


@scimap_bp.route("/api/notebooks/<notebook_id>/regions/undo", methods=["POST"])
@_guarded
def regions_undo(notebook_id):
    """The last save's regions, put back where nobody changed them since."""
    from plexora.plugins.scimap.server import regionwrite

    return _ok(**regionwrite.undo(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/settings", methods=["GET"])
@_guarded
def data_settings(notebook_id):
    from plexora.plugins.scimap.server import settings

    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    with notebooks._reading(work["path"]) if work.get("exists") else _nothing():
        return _ok(settings=settings.options(document, work))


@scimap_bp.route("/api/notebooks/<notebook_id>/settings/points", methods=["POST"])
@_guarded
def data_settings_points(notebook_id):
    """Where a candidate pair of position columns puts one image's cells."""
    from plexora.plugins.scimap.server import settings

    body = _body()
    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    with notebooks._reading(work["path"]) if work.get("exists") else _nothing():
        return _ok(points=settings.points(
            document, work, x_column=body.get("x_column"), y_column=body.get("y_column"),
            obsm=body.get("obsm"), axes=body.get("axes") or (0, 1), unit=body.get("unit"),
            image=body.get("image")))


@scimap_bp.route("/api/notebooks/<notebook_id>/intros", methods=["POST"])
@_guarded
def intros_seen(notebook_id):
    """A guided step's intro was read: remembered with the notebook, so a
    reopen, another tab or another browser does not show it again."""
    from plexora.plugins.scimap.server import workflow

    body = _body()
    return _ok(seen=workflow.mark_intro_seen(notebook_id, body.get("stage")))


@scimap_bp.route("/api/notebooks/<notebook_id>/settings/preview", methods=["POST"])
@_guarded
def data_settings_preview(notebook_id):
    from plexora.plugins.scimap.server import settings

    body = _body()
    return _ok(**settings.preview(notebook_id, body.get("changes") or {}))


@scimap_bp.route("/api/notebooks/<notebook_id>/settings", methods=["POST"])
@_guarded
def data_settings_apply(notebook_id):
    from plexora.plugins.scimap.server import settings

    body = _body()
    return _ok(view=settings.apply(notebook_id, body.get("changes") or {}))


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@scimap_bp.route("/api/notebooks/<notebook_id>/subset/preview", methods=["POST"])
@_guarded
def subset_preview(notebook_id):
    body = _body()
    where = body.get("where") if isinstance(body.get("where"), dict) else {}
    return _ok(preview=notebooks.subset_preview(notebook_id, body.get("cell") or None, where,
                                                image=body.get("image"), by=body.get("by")))


@scimap_bp.route("/api/notebooks/<notebook_id>/subsets/evaluate", methods=["POST"])
@_guarded
def subsets_evaluate(notebook_id):
    """The Subset sheet's counts: the tree as the page holds it, unsaved edits and all."""
    body = _body()
    nodes = body.get("nodes") if isinstance(body.get("nodes"), list) else []
    describe = body.get("describe") if isinstance(body.get("describe"), list) else []
    return _binary(notebooks.subset_evaluate(notebook_id, nodes, selected=body.get("selected") or None,
                                             describe=describe[:8]))


@scimap_bp.route("/api/notebooks/<notebook_id>/subsets/profile", methods=["POST"])
@_guarded
def subsets_profile(notebook_id):
    """Small histograms or value counts of many variables within one node, for the variable browser."""
    body = _body()
    nodes = body.get("nodes") if isinstance(body.get("nodes"), list) else []
    variables = body.get("variables") if isinstance(body.get("variables"), list) else []
    bins = max(4, min(60, int(body.get("bins") or 16)))
    most = max(1, min(500, int(body.get("maxCategories") or 12)))
    describe = [{**{k: v[k] for k in ("obs", "marker", "layer") if k in v}, "node": body.get("node") or None,
                 "bins": bins, "maxCategories": most} for v in variables[:64] if isinstance(v, dict)]
    from plexora.plugins.scimap.server import subsets

    meta, _ = subsets.evaluate(notebook_id, nodes, describe=describe)
    return _ok(profiles=meta.get("describe") or [])


@scimap_bp.route("/api/notebooks/<notebook_id>/subsets/fields", methods=["GET"])
@_guarded
def subsets_fields(notebook_id):
    return _ok(fields=notebooks.subset_fields(notebook_id, request.args.get("node") or None,
                                              request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/subsets/use", methods=["POST"])
@_guarded
def subsets_use(notebook_id):
    body = _body()
    steps = body.get("steps") if isinstance(body.get("steps"), list) else []
    used = notebooks.use_subset(notebook_id, str(body.get("node") or ""), steps=steps)
    return _ok(**used, view=notebooks.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/structure", methods=["GET"])
@_guarded
def dataview_structure(notebook_id):
    from plexora.plugins.scimap.server import dataview

    return _ok(**dataview.structure(store.load(notebook_id), request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/table", methods=["POST"])
@_guarded
def dataview_table(notebook_id):
    from plexora.plugins.scimap.server import dataview

    body = _body()
    return _ok(**dataview.window(store.load(notebook_id), body.get("data") or None, str(body.get("block") or "obs"),
                                 start=body.get("start") or 0, stop=body.get("stop") or 100,
                                 columns=body.get("columns"), search=body.get("search"), sort=body.get("sort"),
                                 descending=bool(body.get("descending")), path=body.get("path")))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/column", methods=["GET"])
@_guarded
def dataview_column(notebook_id):
    from plexora.plugins.scimap.server import dataview

    return _ok(column=dataview.column(store.load(notebook_id), request.args.get("data") or None,
                                      str(request.args.get("name") or "")))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/features", methods=["GET"])
@_guarded
def dataview_features(notebook_id):
    """What the Distributions tab can plot: markers, number columns, group columns, layers."""
    from plexora.plugins.scimap.server import dataview

    return _ok(features=dataview.features(store.load(notebook_id), request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/distribution", methods=["POST"])
@_guarded
def dataview_distribution(notebook_id):
    """Histograms, density and box-plot numbers of a few markers or columns, view only."""
    from plexora.plugins.scimap.server import dataview

    body = _body()
    features = body.get("features") if isinstance(body.get("features"), list) else []
    groups = body.get("groups") if isinstance(body.get("groups"), list) else None
    rows = body.get("rows") if isinstance(body.get("rows"), list) else None
    try:
        bins = int(body.get("bins") or 60)
    except (TypeError, ValueError):
        bins = 60
    return _ok(distribution=dataview.distribution(
        store.load(notebook_id), body.get("data") or None, features=features, layer=body.get("layer") or None,
        group_by=body.get("group_by") or None, groups=groups, rows=rows, bins=bins,
        side=bool(body.get("side"))))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/abundance/cells", methods=["GET"])
@_guarded
def dataview_abundance_cells(notebook_id):
    """View data > Abundance: each cell's image, the markers with their gated images and the columns, binary."""
    from plexora.plugins.scimap.server import abundance

    return _binary_fresh(abundance.cells(store.load(notebook_id), request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/abundance/parts", methods=["POST"])
@_guarded
def dataview_abundance_parts(notebook_id):
    """View data > Abundance: positivity of a few markers and the codes of a few cell columns, binary."""
    from plexora.plugins.scimap.server import abundance

    body = _body()
    names = lambda key: [str(v) for v in body.get(key) or [] if isinstance(v, str)] if isinstance(body.get(key), list) else []  # noqa: E731
    return _binary_fresh(abundance.parts(store.load(notebook_id), body.get("data") or None,
                                         markers=names("markers"), columns=names("columns")))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/abundance/revision", methods=["GET"])
@_guarded
def dataview_abundance_revision(notebook_id):
    """What the Abundance tab's copy is valid for: the data and the stored gates."""
    from plexora.plugins.scimap.server import abundance

    return _ok(revision=abundance.revision(store.load(notebook_id), request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/abundance/gmm", methods=["POST"])
@_guarded
def dataview_abundance_gmm(notebook_id):
    """Quick GMM: the viewer's automatic gate for markers some images have no gate for, saved in the viewer."""
    from plexora.plugins.scimap.server import abundance

    body = _body()
    wanted = body.get("markers") if isinstance(body.get("markers"), dict) else {}
    return _ok(gmm=abundance.gmm(store.load(notebook_id), body.get("data") or None, wanted))


def _binary_fresh(data):
    """Binary that is never kept by the browser: the gates move under it."""
    from flask import Response

    response = Response(data, mimetype="application/octet-stream")
    response.headers["Cache-Control"] = "no-store"
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/dataview/abundance/figure.<fmt>", methods=["POST"])
@_guarded
def dataview_abundance_figure(notebook_id, fmt):
    """View data > Abundance: the figure the page shows, as a file drawn under SCIMAP Pro's figure theme (mockup)."""
    from plexora.plugins.scimap.server import abundfig

    if fmt not in abundfig.FORMATS:
        raise RunError("invalid_input", f"Unknown format {fmt!r}: PNG, PDF or SVG.")
    store.load(notebook_id)
    try:
        with usage.exporting(notebook_id, fmt):
            data = abundfig.draw(_body(), fmt)
    except ValueError as exc:
        raise RunError("invalid_input", str(exc)) from exc
    return Response(data, mimetype=abundfig.FORMATS[fmt],
                    headers={"Content-Disposition": _attachment("abundance." + fmt), "Cache-Control": "no-store"})


@scimap_bp.route("/api/notebooks/<notebook_id>/checks", methods=["POST"])
@_guarded
def checks_again(notebook_id):
    return _ok(view=notebooks.check_again(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/workflow", methods=["POST"])
@_guarded
def workflow_events(notebook_id):
    ops = _body().get("ops")
    if not isinstance(ops, list):
        raise RunError("invalid_input", "ops must be a list")
    return _ok(view=notebooks.workflow_ops(notebook_id, ops))


@scimap_bp.route("/api/notebooks/<notebook_id>/workflow/skip-effects", methods=["GET"])
@_guarded
def workflow_skip_effects(notebook_id):
    from plexora.plugins.scimap.server import workflow

    out = notebooks.view(notebook_id, guide=False)
    document = store.load(notebook_id)
    effects = workflow.skip_effects(document, notebooks.work_of(document), notebooks.guide_bits(out),
                                    str(request.args.get("stage") or ""))
    return _ok(blocks=effects)


@scimap_bp.route("/api/notebooks/<notebook_id>/gate/draw", methods=["POST"])
@_guarded
def gate_draw(notebook_id):
    from plexora.plugins.scimap.server import gatestep

    body = _body()
    opts = body.get("opts") if isinstance(body.get("opts"), dict) else {}
    return _ok(figure=gatestep.draw(notebook_id, str(body.get("view") or ""), opts,
                                    cell_id=body.get("cell") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/gate/gmm", methods=["GET"])
@_guarded
def gate_gmm(notebook_id):
    """Gates SCIMAP Pro's mixture proposes for `markers` (comma separated), on
    the step's values; shown to accept, never saved here."""
    from plexora.plugins.scimap.server import gatestep

    markers = [m for m in (request.args.get("markers") or "").split(",") if m]
    log = request.args.get("log")
    try:
        found = gatestep.gmm(notebook_id, markers, layer=request.args.get("layer") or None,
                             log=None if log is None else log == "1", cell_id=request.args.get("cell") or None)
    except ValueError as exc:
        raise RunError("not_available", str(exc)) from exc
    return _ok(gmm=found)


@scimap_bp.route("/api/notebooks/<notebook_id>/gate/values", methods=["GET"])
@_guarded
def gate_values(notebook_id):
    return _binary(notebooks.gate_values(notebook_id, request.args.get("marker") or "",
                                         request.args.get("layer") or None, request.args.get("cell") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/embedding/identity", methods=["GET"])
@_guarded
def embedding_identity(notebook_id):
    return _binary(notebooks.embedding_identity(notebook_id, request.args.get("cell") or None,
                                                data_id=request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/embedding/color", methods=["GET"])
@_guarded
def embedding_color(notebook_id):
    return _binary(notebooks.embedding_color(notebook_id, request.args.get("column") or "",
                                             layer=request.args.get("layer") or None,
                                             cell_id=request.args.get("cell") or None,
                                             data_id=request.args.get("data") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/labels", methods=["POST"])
@_guarded
def label_cells(notebook_id):
    import base64
    import binascii

    body = _body()
    try:
        bitmask = base64.b64decode(str(body.get("cells") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise RunError("invalid_input", "The selection could not be read.")
    if len(bitmask) > 64 * 1024 * 1024:
        raise RunError("invalid_input", "The selection is too large.")
    labels = notebooks.label_cells(notebook_id, body.get("column"), body.get("label"), bitmask,
                                   overwrite=bool(body.get("overwrite")), new=bool(body.get("new")),
                                   cell_id=body.get("cell") or None)
    usage.labels_edited(notebook_id, body.get("column"), int.from_bytes(bitmask, "little").bit_count())
    return _ok(labels=labels)


@scimap_bp.route("/api/notebooks/<notebook_id>/labels/undo", methods=["POST"])
@_guarded
def undo_label(notebook_id):
    labels = notebooks.undo_label(notebook_id)
    usage.labels_edited(notebook_id, (labels or {}).get("column"), undo=True)
    return _ok(labels=labels)


@scimap_bp.route("/api/notebooks/<notebook_id>/selections", methods=["POST"])
@_guarded
def save_selection(notebook_id):
    import base64
    import binascii

    body = _body()
    try:
        bitmask = base64.b64decode(str(body.get("cells") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise RunError("invalid_input", "The selection could not be read.")
    if len(bitmask) > 64 * 1024 * 1024:
        raise RunError("invalid_input", "The selection is too large.")
    return _ok(saved=notebooks.save_selection(notebook_id, body.get("name"), bitmask, cell_id=body.get("cell") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/overlay", methods=["POST"])
@_guarded
def overlay_column(notebook_id):
    body = _body()
    return _ok(**notebooks.overlay_column(notebook_id, str(body.get("column") or ""), cell_id=body.get("cell") or None))


@scimap_bp.route("/api/embedding", methods=["GET"])
@_guarded
def embedding_for_project():
    project = request.args.get("project") or ""
    return _ok(notebooks=notebooks.embedding_for_project(project) if project else [])


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/view", methods=["POST"])
@_guarded
def cell_view(notebook_id, cell_id):
    body = _body()
    cells = None
    if body.get("cells"):
        import base64
        import binascii

        try:
            cells = base64.b64decode(str(body["cells"]), validate=True)
        except (binascii.Error, ValueError):
            raise RunError("invalid_input", "The selection could not be read.")
        if len(cells) > 64 * 1024 * 1024:
            raise RunError("invalid_input", "The selection is too large.")
    shown = notebooks.show_in_viewer(notebook_id, cell_id, focus=body.get("focus"),
                                     selection=bool(body.get("selection")),
                                     project=body.get("project"), cells=cells,
                                     image=body.get("image"), column=body.get("column"),
                                     pair=body.get("pair"), polar=body.get("polar"))
    usage.use("notebook.tissue.open")
    usage.reviewed(notebook_id, cell_id)
    return _ok(**shown)


def _cells_of(body):
    """The page's bitmask of chosen rows, base64, as `cell_view` reads it."""
    if not body.get("cells"):
        return None
    import base64
    import binascii

    try:
        cells = base64.b64decode(str(body["cells"]), validate=True)
    except (binascii.Error, ValueError):
        raise RunError("invalid_input", "The selection could not be read.")
    if len(cells) > 64 * 1024 * 1024:
        raise RunError("invalid_input", "The selection is too large.")
    return cells


@scimap_bp.route("/api/notebooks/<notebook_id>/view", methods=["POST"])
@_guarded
def notebook_view(notebook_id):
    """A map that is no step's (View data, ROIs, Subsets) in the image viewer: its colour column, the groups shown
    and the cells chosen, on the image it shows."""
    body = _body()
    cells = _cells_of(body)
    shown = notebooks.show_in_viewer(notebook_id, None, focus=body.get("focus"),
                                     selection=bool(body.get("selection")) or cells is not None,
                                     project=body.get("project"), cells=cells, image=body.get("image"),
                                     column=body.get("column"), data_id=body.get("data_id"))
    usage.use("notebook.tissue.open")
    return _ok(**shown)


@scimap_bp.route("/api/notebooks/<notebook_id>/runs", methods=["GET"])
@_guarded
def notebook_runs(notebook_id):
    return _ok(runs=store.runs(notebook_id, request.args.get("cell")))


# -- exports --------------------------------------------------------------


@scimap_bp.route("/api/notebooks/<notebook_id>/export", methods=["GET"])
@_guarded
def export_notebook(notebook_id):
    from plexora.plugins.scimap.server import export

    fmt = request.args.get("format", "ipynb")
    include = request.args.get("include", "workflow")
    with usage.exporting(notebook_id, fmt):
        name, mimetype, payload = export.build(notebook_id, fmt, include)
    if not isinstance(payload, (bytes, str)):
        from flask import send_file

        return send_file(payload, mimetype=mimetype, as_attachment=True, download_name=name)
    return Response(payload, mimetype=mimetype, headers={"Content-Disposition": _attachment(name)})


@scimap_bp.route("/api/notebooks/<notebook_id>/files/<name>", methods=["GET"])
@_guarded
def notebook_file(notebook_id, name):
    """A file saved in the notebook (handson.save_file), as a download."""
    from flask import send_file

    from plexora.plugins.scimap.server import handson

    path = handson.file_of(notebook_id, name)
    if request.args.get("view") and path.suffix == ".png":    # shown in the chat, which is no download
        return send_file(path, mimetype="image/png")
    with usage.exporting(notebook_id, path.suffix.lstrip(".") or "file"):
        return send_file(path, mimetype="application/octet-stream", as_attachment=True, download_name=path.name)


@scimap_bp.route("/api/notebooks/<notebook_id>/export/estimate", methods=["GET"])
@_guarded
def export_estimate(notebook_id):
    from plexora.plugins.scimap.server import export

    return _ok(sizes=export.estimate(notebook_id))


@scimap_bp.route("/api/import", methods=["POST"])
@_guarded
def import_notebook():
    from plexora.plugins.scimap.server import export

    upload = request.files.get("file")
    if upload is None:
        raise RunError("invalid_input", "Choose a .scimap file.")
    made = export.import_native(upload.stream, kind=request.form.get("kind"),
                                ref=request.form.get("ref"))
    usage.use("notebook.book.create")
    return _ok(notebook_id=made["id"])


# -- the viewer overlay ---------------------------------------------------


@scimap_bp.route("/api/overlay", methods=["GET"])
def get_overlay():
    return _ok(overlay=overlay.public(overlay.get()))


@scimap_bp.route("/api/overlay/layer/<layer>", methods=["GET"])
def overlay_layer(layer):
    """The pair's lines or density (overlay.pair_layer), or polarization's arrows (overlay.polar_layer), for the
    viewer's project: float32 in image pixels."""
    if layer not in ("links", "density", "arrows"):
        return jsonify(success=False, error="not_found", message="No such layer."), 404
    try:
        ds = api.project_data(request.args.get("project") or "")
    except Exception:  # noqa: BLE001
        return jsonify(success=False, error="not_found", message="No such project."), 404
    data = overlay.polar_layer(ds) if layer == "arrows" else overlay.pair_layer(ds, layer)
    return Response(data, mimetype="application/octet-stream",
                    headers={"Cache-Control": "no-store"})


@scimap_bp.route("/api/overlay/pair", methods=["POST"])
def change_overlay_pair():
    """The viewer's pair bar: another From or To, the lines, the density or the scale (overlay.change_pair). The
    viewers on its projects colour again (Cell Explorer re-reads the annotation)."""
    record = overlay.change_pair(_body())
    if record is None:
        return jsonify(success=False, error="invalid_input", message="There is no pair to change."), 400
    for project in record.get("projects") or []:
        try:
            api.notify_viewers(project, "core", "dataset.changed", {"sections": [f"obs:{overlay.ANNOTATION}"]})
        except Exception:  # noqa: BLE001
            pass
    return _ok(overlay=overlay.public(record))


@scimap_bp.route("/api/overlay/polar", methods=["POST"])
def change_overlay_polar():
    """The viewer's polarization bar: another marker, From or To, the layers, the colour or a slider
    (overlay.change_polar). The viewers on its projects colour again."""
    record = overlay.change_polar(_body())
    if record is None:
        return jsonify(success=False, error="invalid_input", message="There is no polarization to change."), 400
    for project in record.get("projects") or []:
        try:
            api.notify_viewers(project, "core", "dataset.changed", {"sections": [f"obs:{overlay.ANNOTATION}"]})
        except Exception:  # noqa: BLE001
            pass
    return _ok(overlay=overlay.public(record))


@scimap_bp.route("/api/split", methods=["GET"])
def get_split():
    """Whether the viewer's project was split into tissue pieces (pieceprojects.split_of): its pieces, for the
    viewer's notice (scimapSplitNotice.js). `split` is null for a project never split."""
    from plexora.plugins.scimap.server import pieceprojects

    return _ok(split=pieceprojects.split_of(str(request.args.get("project") or "")))


@scimap_bp.route("/api/overlay", methods=["DELETE"])
def clear_overlay():
    record = overlay.get()
    overlay.clear()
    if record:
        for project in record.get("projects") or []:
            try:
                api.notify_viewers(project, "core", "dataset.changed",
                                   {"sections": [f"obs:{overlay.ANNOTATION}"]})
            except Exception:  # noqa: BLE001
                pass
    return _ok()


# -- SCIMAP Pro's licence -------------------------------------------------


def _local_or_token():
    import ipaddress

    from flask import current_app

    if current_app.config.get("PLEXORA_AUTH_TOKEN"):
        return None
    try:
        if ipaddress.ip_address(request.remote_addr or "").is_loopback:
            return None
    except ValueError:
        pass
    return jsonify(success=False, error="forbidden",
                   message="License changes are accepted from this computer only."), 403


@scimap_bp.route("/api/licence", methods=["GET"])
def licence_state():
    return _ok(licence=licence.state())


@scimap_bp.route("/api/licence/activate", methods=["POST"])
@_guarded
def licence_activate():
    refused = _local_or_token()
    if refused:
        return refused
    with licence_usage.activation():
        state = licence.activate(_body().get("credential"))
    return _ok(licence=state)


@scimap_bp.route("/api/licence/install", methods=["POST"])
@_guarded
def licence_install():
    refused = _local_or_token()
    if refused:
        return refused
    upload = request.files.get("file")
    text = upload.read(licence.MAX_CERTIFICATE_TEXT + 1).decode("utf-8", "replace") if upload \
        else _body().get("certificate")
    with licence_usage.activation():
        state = licence.install_file(text)
    return _ok(licence=state)


@scimap_bp.route("/api/licence/connect", methods=["POST"])
@_guarded
def licence_connect():
    refused = _local_or_token()
    if refused:
        return refused
    started = licence.connect_start()
    licence_usage.sign_in_started(started["code"], started.get("expires_in"))
    return _ok(**started)


@scimap_bp.route("/api/licence/connect/poll", methods=["POST"])
@_guarded
def licence_connect_poll():
    refused = _local_or_token()
    if refused:
        return refused
    code = str(_body().get("code") or "").strip().upper()
    try:
        answer = licence.connect_poll(code)
    except licence.LicenceError as exc:
        licence_usage.sign_in_ended(code, exc)
        raise
    if not answer.get("pending"):
        licence_usage.sign_in_ended(code)
    return _ok(**answer)


@scimap_bp.route("/api/licence/check", methods=["POST"])
@_guarded
def licence_check():
    refused = _local_or_token()
    if refused:
        return refused
    return _ok(licence=licence.check())


@scimap_bp.route("/api/licence/remove", methods=["POST"])
@_guarded
def licence_remove():
    refused = _local_or_token()
    if refused:
        return refused
    return _ok(licence=licence.remove())


# -- pages ----------------------------------------------------------------


def _page_data(**values):
    """The context base.html reads, built here as Figure Builder's pages build
    theirs (see figure_builder/server/routes.py `_page_data` for why)."""
    from plexora import app, get_config_names
    from plexora.server import plugins as plugin_registry
    from plexora.server import tutorials
    from plexora.server.routes.volume_routes import notebook_prefs

    base_url = app.config.get("PLEXORA_BASE_URL", "")
    data = {
        "datasource": "",
        "datasources": get_config_names(),
        "is_docker": app.config.get("IS_DOCKER", False),
        "base_url": base_url,
        "image_kind": "",
        "active_tool": "",
        "available_tools": [],
        "active_tool_scripts": PLUGIN.asset_urls("scripts", base_url),
        "active_tool_styles": PLUGIN.asset_urls("styles", base_url),
        "active_tool_panels": {},
        "plugin_nav_items": plugin_registry.nav_items(app, base_url),
        "scimap_url": f"{base_url}{PLUGIN.url_prefix}",
        "scimap_version": VERSION,
        # What stands out on the page (scimapFocus.js), so it opens as it will stay.
        "focus": notebook_prefs(),
        # Which video covers which tool, for the compasses (scimapGuide.js).
        "tutorials": tutorials.page_basics(app),
    }
    if os.environ.get("PLEXORA_BACKEND"):
        data["backend"] = os.environ["PLEXORA_BACKEND"]
    data.update(values)
    return data


def _loaded_datasource():
    try:
        from plexora.server.models import data_model

        name = data_model.get_current_datasource_name()
        return name or ""
    except Exception:  # noqa: BLE001
        return ""


#: What `?open=` may ask a notebook page to open on arrival.
_OPENINGS = ("celltypes",)


@scimap_bp.route("/notebook", methods=["GET"])
def notebook_page():
    """Open the right notebook for what was asked: `?notebook=`, a context
    (`?project=` / `?dataset=`) -- its latest notebook, made if it has none --
    or the project the viewer has loaded. With none of those, the page offers
    a project or a dataset.

    A project in a dataset of several opens the dataset's notebook: the viewer's
    Tools row (and `/<project>/tools/scimap`) name the image on screen, and the
    viewer walks its dataset (owner, 2026-12-13: an image of a dataset opens the
    whole dataset's notebook). `&only=1` is a project picked for itself (the
    notebook's own Open project…, New notebook on this data): that project alone."""
    if _on_the_website():
        return render_template("scimap/workspace.html",
                               data=_page_data(notebook_id="", handoff=_website_notice()))
    # `?open=celltypes` (SCIMAP Pro's viewImage(tool="celltypes")) goes with every redirect below.
    opening = f"?open={request.args['open']}" if request.args.get("open") in _OPENINGS else ""
    wanted = request.args.get("notebook")
    if wanted and store.exists(wanted):
        return redirect(f"{PLUGIN.url_prefix}/notebook/{wanted}{opening}")
    if request.args.get("start") == "1":
        # `plexora --start scimap`: this page is home, so it opens on the notebook worked on last.
        last = store.list_all()
        return redirect(f"{PLUGIN.url_prefix}/notebook/{last[0]['id']}" if last else f"{PLUGIN.url_prefix}/notebook?new=1")
    kind, ref = None, None
    if request.args.get("dataset"):
        kind, ref = "dataset", request.args["dataset"]
    elif request.args.get("project"):
        kind, ref = "project", request.args["project"]
    elif request.args.get("new") != "1":
        # `?new=1` alone is New notebook: the page where the data is chosen or added, never the latest
        # notebook of the project the viewer has open (owner, 2026-12-11).
        loaded = _loaded_datasource()
        if loaded:
            kind, ref = "project", loaded
    if kind == "project" and request.args.get("only") != "1":
        try:
            held = ctx.dataset_of(ref)
        except Exception:  # noqa: BLE001 -- no datasets to read: the project alone, as before
            held = None
        if held:
            kind, ref = "dataset", held["id"]
    if kind:
        try:
            existing = notebooks.for_context(kind, ref)
            if existing and request.args.get("new") != "1":
                return redirect(f"{PLUGIN.url_prefix}/notebook/{existing[0]['id']}{opening}")
            document = notebooks.create(kind, ref, data="ask")
            return redirect(f"{PLUGIN.url_prefix}/notebook/{document['id']}{opening}")
        except ContextError:
            pass
    return render_template("scimap/workspace.html", data=_page_data(notebook_id=""))


@scimap_bp.route("/notebooks", methods=["GET"])
def notebooks_page():
    """Every saved notebook, to open or delete: the Samples page's
    Single-cell analysis tab, drawn there in place by scimapLibrary.js
    (owner, 2026-12-05: one page, the lists as its tabs)."""
    from flask import current_app

    return redirect(f"{current_app.config.get('PLEXORA_BASE_URL', '')}/open_project?tab=notebooks")


@scimap_bp.route("/notebook/<notebook_id>", methods=["GET"])
def notebook_by_id(notebook_id):
    if _on_the_website():
        return render_template("scimap/workspace.html",
                               data=_page_data(notebook_id="", handoff=_website_notice()))
    if not store.exists(notebook_id):
        return redirect(f"{PLUGIN.url_prefix}/notebook")
    opening = {}
    if request.args.get("open") == "celltypes":
        # Straight into the Cell Type Builder: the step it lives in, made ready here, and the page
        # opens the builder on it once its data is in (scimapBuilder.js, `open`).
        cell_id = notebooks.open_celltypes(notebook_id)
        if cell_id:
            opening = {"tool": "celltypes", "cell": cell_id}
    runner.warm()
    # The page's first view reads the working file: start reading it now, while the page loads.
    notebooks.warm_open(notebook_id)
    usage.opened(notebook_id)
    return render_template("scimap/workspace.html", data=_page_data(notebook_id=notebook_id, opening=opening))


# -- Cell types with strict rules: helpers the rule table calls (each only SCIMAP Pro) ---------------------------


def _phenowork(notebook_id):
    from plexora.plugins.scimap.server import notebooks

    return notebooks._embedding_work(notebook_id)[1]


def _phenocall(fn, *needs):
    """SCIMAP Pro refusing what it was given (a rule, a file, a name) is about the input, never a missing
    release: `not_available` would title it "Needs a newer SCIMAP Pro". A release that lacks a helper the
    route calls (`needs`, install.NEEDS keys) is said so before the call, never an AttributeError (QA-R5-10)."""
    from plexora.plugins.scimap.server import install

    for need in needs:
        if not install.supports(need):
            raise RunError("not_available", install.why_not(need))
    try:
        return fn()
    except FileExistsError as exc:
        raise RunError("conflict", str(exc).strip("'\""), title="That name is already saved") from exc
    except (ValueError, KeyError) as exc:
        raise RunError("invalid_input", str(exc).strip("'\""), title="SCIMAP Pro cannot read this") from exc


@scimap_bp.route("/api/notebooks/<notebook_id>/celltypes/suggest", methods=["GET"])
@_guarded
def celltypes_suggest(notebook_id):
    """The knowledge base's cell types for this panel, as rows (`rules=1`: each with its own markers)."""
    from plexora.plugins.scimap.server import phenostep

    work = _phenowork(notebook_id)
    return _ok(rules=_phenocall(lambda: phenostep.suggest(work, tissue=request.args.get("tissue") or None,
                                                          rules=request.args.get("rules") == "1",
                                                          species=phenostep.species_of(request.args)),
                                "workflow"))


@scimap_bp.route("/api/notebooks/<notebook_id>/celltypes/tree", methods=["POST"])
@_guarded
def celltypes_tree(notebook_id):
    """POST `{tissue, disease, species, matches, fresh}`: what the Cell Type Builder reads for a step
    (phenostep.builder_data): the panel's marker matches, the knowledge base's tree for this panel and context
    with the matches applied, the types the panel cannot call and the channels nothing reads; the panel itself;
    `sample`, the tissue and disease gating was given for these projects (gates.sample_context), a `fresh`
    step (no context chosen yet) being read for it; and `gates`, each marker's gates (gates.marker_status)."""
    from plexora.plugins.scimap.server import gates, notebooks, phenostep

    body = _body()
    # The step's own data (a subset such as Passed quality): its gates are asked of the images it holds.
    document, work = notebooks._embedding_work(notebook_id, body.get("cell") or None)
    sample = gates.sample_context(document)
    tissue, disease = body.get("tissue") or None, body.get("disease") or None
    if body.get("fresh") and not tissue and not disease:
        tissue, disease = sample.get("tissue"), sample.get("disease")
    matches = body.get("matches") if isinstance(body.get("matches"), dict) else None
    species = phenostep.species_of(body)
    found = _phenocall(lambda: phenostep.builder_data(work, tissue=tissue, disease=disease, matches=matches,
                                                      species=species),
                       "workflow", "match_markers")
    gate_step = any(c.get("tool") == "gate" and (c.get("run") or {}).get("status") == "done"
                    for c in document.get("cells") or [])
    return _ok(panel=list(work.get("markers") or []), sample=sample, gates=gates.marker_status(document, work),
               gate_step=gate_step, **found)


@scimap_bp.route("/api/notebooks/<notebook_id>/celltypes/markers", methods=["GET"])
@_guarded
def celltypes_markers(notebook_id):
    """`?q=`: knowledge-base markers close to the text, best first (the builder's marker search)."""
    from plexora.plugins.scimap.server import phenostep

    return _ok(markers=_phenocall(lambda: phenostep.markers(request.args.get("q") or ""), "match_markers"))


@scimap_bp.route("/api/notebooks/<notebook_id>/celltypes/check", methods=["POST"])
@_guarded
def celltypes_check(notebook_id):
    """The table checked by SCIMAP Pro before it runs: every problem on its row, a marker name the panel does
    not give (QA-R5-02) and a marker with no gate yet (BEGINNER-R5-04) among them."""
    from plexora.plugins.scimap.server import gates, notebooks, phenostep

    body = _body()
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    document, work = notebooks._embedding_work(notebook_id)

    def missing(used):
        try:
            return gates.missing(gates.sources(document, work), used)
        except ValueError:
            return []                       # gates on mixed scales: Run says so

    return _ok(**_phenocall(lambda: phenostep.check(work, params, missing=missing), "check_workflow"))


@scimap_bp.route("/api/notebooks/<notebook_id>/celltypes/text", methods=["POST"])
@_guarded
def celltypes_text(notebook_id):
    """The table as the workflow text SCIMAP Pro runs."""
    from plexora.plugins.scimap.server import phenostep

    body = _body()
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    work = _phenowork(notebook_id)
    return _ok(text=_phenocall(lambda: phenostep.text(work, params), "workflow_tissue"))


@scimap_bp.route("/api/notebooks/<notebook_id>/celltypes/read", methods=["POST"])
@_guarded
def celltypes_read(notebook_id):
    """Rows from a workflow's text, an sc.phenotype table or a saved name."""
    from plexora.plugins.scimap.server import phenostep

    body = _body()
    work = _phenowork(notebook_id)
    if body.get("name"):
        return _ok(**_phenocall(lambda: phenostep.load(work, str(body["name"])), "workflows"))
    return _ok(**_phenocall(lambda: phenostep.read(work, str(body.get("text") or ""))))


@scimap_bp.route("/api/notebooks/<notebook_id>/celltypes/library", methods=["GET", "POST", "DELETE"])
@_guarded
def celltypes_library(notebook_id):
    """GET: the saved workflows. POST `{params, name, overwrite}`: save the table under `name`. DELETE `{name}`:
    delete that saved workflow; the notebook's own cell types stay as they are."""
    from plexora.plugins.scimap.server import phenostep

    if request.method == "GET":
        return _ok(saved=_phenocall(phenostep.library, "workflows"))
    body = _body()
    if request.method == "DELETE":
        _phenocall(lambda: phenostep.forget(str(body.get("name") or "")), "workflows")
        return _ok(saved=_phenocall(phenostep.library, "workflows"))
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    work = _phenowork(notebook_id)
    path = _phenocall(lambda: phenostep.save(work, params, str(body.get("name") or ""),
                                             overwrite=bool(body.get("overwrite"))), "workflows")
    return _ok(path=path, saved=_phenocall(phenostep.library, "workflows"))


# -- the tissue viewer: the image under a map's cells (server/tissue.py) ------------------------------------------


#: `(notebook, project)` pairs a tile route has found to be a piece's own viewer project of that notebook.
_PIECE_PROJECTS: set = set()


def _tissue_project(notebook_id, project):
    """The project, when it is one of this notebook's: a tile URL never reads another project's pixels. A piece's
    own viewer project (Separate samples) is the notebook's too, through the image it was cut from (2026-12-16:
    every image and mask tile of a piece was refused, so the Image overlay showed neither picture nor outlines)."""
    project = str(project)
    if (notebook_id, project) in _PIECE_PROJECTS:
        return project
    document = store.load(notebook_id)
    projects = [str(p) for p in ((document.get("context") or {}).get("projects") or [])]
    if project in projects:
        return project
    from plexora.plugins.scimap.server import images

    try:
        source = images.source_of(document, notebooks.work_of(document), project)
    except Exception:  # noqa: BLE001 -- no mapping: not one of the notebook's
        source = None
    if source is None or source not in projects:
        raise RunError("invalid_input", "That image is not one of this notebook's.")
    if len(_PIECE_PROJECTS) > 1024:
        _PIECE_PROJECTS.clear()
    _PIECE_PROJECTS.add((notebook_id, project))
    return project


def _tile_response(data, mimetype, version):
    """A tile, cached for good when its address names the image's current version (as the main viewer's tiles)."""
    from flask import Response

    response = Response(data, mimetype=mimetype)
    if version and request.args.get("c") == version:
        response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    else:
        response.headers["Cache-Control"] = "private, no-cache"
    response.headers["ETag"] = '"' + hashlib.sha1(data).hexdigest()[:20] + '"'
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/tissue/frame", methods=["GET"])
@_guarded
def tissue_frame(notebook_id):
    """Where one image's pixels sit under a map's cells, its channels and their windows; or why there is none."""
    from plexora.plugins.scimap.server import tissue

    found = tissue.frame(notebook_id, request.args.get("image") or "", cell_id=request.args.get("cell") or None,
                         data_id=request.args.get("data") or None)
    if not found.get("none"):
        found = dict(found)
        windows = {}
        for name in found.get("channels") or []:
            if found.get("kind") == "brightfield":
                break
            try:
                windows[name] = tissue.window(found["project"], name)
            except Exception:  # noqa: BLE001 - one unreadable channel does not cost the frame
                continue
        found["windows"] = windows
    return _ok(frame=found)


@scimap_bp.route("/api/notebooks/<notebook_id>/tissue/tile/<project>/<int:level>/<int:x>_<int:y>.webp",
                 methods=["GET"])
@_guarded
def tissue_tile(notebook_id, project, level, x, y):
    """One 512-pixel tile of one channel (`ch`), 8-bit grey over the channel's window; RGB for brightfield."""
    import time

    from plexora.plugins.scimap.server import tissue

    project = _tissue_project(notebook_id, project)
    started = time.perf_counter()
    data, mimetype = tissue.tile(project, request.args.get("ch") or "", level, x, y)
    response = _tile_response(data, mimetype, request.args.get("c") and tissue._image_stamp(project))  # noqa: SLF001
    response.headers["Server-Timing"] = f"tile;dur={(time.perf_counter() - started) * 1000:.1f}"
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/tissue/labels/<project>/<int:level>/<int:x>_<int:y>.png",
                 methods=["GET"])
@_guarded
def tissue_labels(notebook_id, project, level, x, y):
    """The cell mask's labels under one tile (RGBA = uint32 little-endian), where cells are legible."""
    import time

    from plexora.plugins.scimap.server import tissue

    project = _tissue_project(notebook_id, project)
    started = time.perf_counter()
    data, mimetype = tissue.label_tile(project, level, x, y)
    response = _tile_response(data, mimetype, request.args.get("c") and tissue._image_stamp(project))  # noqa: SLF001
    response.headers["Server-Timing"] = f"labels;dur={(time.perf_counter() - started) * 1000:.1f}"
    return response


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/polar.bin", methods=["GET"])
@_guarded
def embedding_polar(notebook_id, cell_id):
    """One pair of a Cell polarization step on one image: `marker`, `to` (what it points toward; empty: the one
    the step found strongest) and `from` (the cell type read; empty: all cells)."""
    args = request.args
    return _binary(notebooks.embedding_polar(notebook_id, cell_id, args.get("image") or "", args.get("marker") or "",
                                             source=args.get("from") or None, target=args.get("to") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/polar/cell", methods=["GET"])
@_guarded
def polar_cell(notebook_id, cell_id):
    """One cell's polarization numbers for the hover card: `row`, `image`, `marker`, `from`, `to`."""
    args = request.args
    try:
        row = int(args.get("row") or "")
    except ValueError:
        return jsonify({"error": "row must be a whole number"}), 400
    return jsonify(notebooks.polar_cell(notebook_id, cell_id, args.get("image") or "", args.get("marker") or "",
                                        row, source=args.get("from") or None, target=args.get("to") or None))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/places.bin", methods=["GET"])
@_guarded
def embedding_places(notebook_id, cell_id):
    """Where two cell types meet in one image, or one gathers along an edge: `key`, as the step names the pair."""
    return _binary(notebooks.embedding_places(notebook_id, cell_id, request.args.get("image") or "",
                                              request.args.get("key") or ""))


@scimap_bp.route("/api/notebooks/<notebook_id>/cells/<cell_id>/pair.bin", methods=["GET"])
@_guarded
def embedding_pair(notebook_id, cell_id):
    """One pair of cell types of an interaction or distance step on one image: `from` and `to` (empty: every
    type), `lines=0` to leave the lines out, `box=x0,y0,x1,y1` for the lines touching the view."""
    args = request.args
    box = None
    if args.get("box"):
        try:
            box = [float(v) for v in args["box"].split(",")]
        except ValueError:
            box = None
        if box is not None and len(box) != 4:
            box = None
    return _binary(notebooks.embedding_pair(
        notebook_id, cell_id, args.get("image") or "", source=args.get("from") or None,
        target=args.get("to") or None, box=box, lines=args.get("lines") != "0"))
