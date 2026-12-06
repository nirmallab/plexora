"""Figure Builder's HTTP surface.

Thin on purpose, like ROI's: parse, hand to the repository, translate the
outcome. Every rule about what a figure is lives in `schema`/`operations`, and
every rule about who may overwrite whom lives in `repository`, so there is one
place to read each and no route can quietly disagree with another.

Status codes carry meaning, because the client acts on them differently:

    400  the request is wrong -- an unknown operation, a panel naming a page
         that does not exist. Retrying it unchanged will fail the same way.
    404  no such figure. Distinct from 400 because the library shows it
         differently: a figure that has been deleted is not a bad request.
    409  the request was fine but somebody else wrote first. The client has
         work worth keeping, so this opens the conflict prompt rather than
         discarding either side.
    422  the stored figure cannot be read by this build -- damaged, or written
         by a newer Plexora. Nothing is written and nothing is drawn.
    503  the captures bin itself cannot be written. The request was fine and so
         is the server; the store is unusable, which may not last. The dock
         keeps showing the capture and says it was not kept.

One route here is a PAGE rather than an API: `/figure/<id>` renders the
workspace for a figure opened without a project. A figure spans datasources, so
requiring one before it can be opened would make "open my figure" mean "guess
which of its four images you meant".
"""

from __future__ import annotations

from flask import Blueprint, Response, jsonify, render_template, request, send_file

from plexora import api
from plexora.plugins.figure_builder import PLUGIN, VERSION
from plexora.plugins.figure_builder.server import (
    captures, pixels, render, repository, schema, sources)
from plexora.plugins.figure_builder.server.captures import (
    CapturesUnavailable, UnknownCapture)
from plexora.plugins.figure_builder.server.repository import ConflictError, UnknownFigure

figure_builder_bp = Blueprint(
    'figure_builder', __name__,
    template_folder='../templates',
    static_folder='../static',
    static_url_path='/static',
)

#: Biggest JSON body accepted. A batch of layout edits is kilobytes; a document
#: replace for a 200-panel figure is a few megabytes. Past this the request is a
#: mistake, and the client is told so rather than the server parsing it.
MAX_BODY_BYTES = 64 * 1024 * 1024


def _payload():
    if request.content_length and request.content_length > MAX_BODY_BYTES:
        raise ValueError(f"request body is larger than {MAX_BODY_BYTES // (1024 * 1024)} MB")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("expected a JSON object")
    return body


def _not_found():
    return jsonify(success=False, error="unknown_figure"), 404


def _unreadable(exc):
    return jsonify(success=False, error="unreadable_figure", detail=str(exc)), 422


def _conflict(exc):
    return jsonify(success=False, error="stale_revision", revision=exc.current_revision), 409


def _bin_unavailable(exc):
    """The captures store itself cannot be written.

    503 rather than 400 or 500: the request was fine and so is the server --
    the store is unusable, which is a state that may not last and is nobody's
    fault. The client says the capture was not kept and keeps showing it, which
    is the only honest thing to do with a photograph of a region the user is
    still standing over.
    """
    return jsonify(success=False, error="captures_unavailable", detail=str(exc)), 503


# -- the library ---------------------------------------------------------


@figure_builder_bp.route('/api/figures', methods=['GET'])
def list_figures():
    """Every figure on this machine.

    Deliberately needs no datasource: the Figures tab is reachable with nothing
    open, and this route existing is also how the Open Project page
    feature-detects the plugin (a 404 means core-only, and the tab stays
    hidden).
    """
    return api.json_response({"success": True, "figures": repository.list_figures()})


@figure_builder_bp.route('/api/figures', methods=['POST'])
def create_figure():
    try:
        body = _payload()
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    figure_id = repository.create(title=body.get('title'))
    return api.json_response({"success": True, "figure_id": figure_id,
                              "document": repository.load(figure_id)})


@figure_builder_bp.route('/api/figures/<figure_id>', methods=['GET'])
def get_figure(figure_id):
    """The whole document, plus each source's status right now.

    Status is computed on read rather than stored, because it is a statement
    about the world outside this figure and the world changes without telling
    the figure. Stored `status` in the document is only ever what the user last
    acknowledged.
    """
    try:
        schema.validate_figure_id(figure_id)
        document = repository.load(figure_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)

    return api.json_response({
        "success": True,
        "document": document,
        "source_status": {source_id: sources.status_of(source)
                          for source_id, source in document["sources"].items()},
    })


@figure_builder_bp.route('/api/figures/<figure_id>', methods=['PATCH'])
def patch_figure(figure_id):
    """Apply a batch of edits, if the client is writing against the revision it
    last read. The batch is all-or-nothing, and is one undo step."""
    try:
        schema.validate_figure_id(figure_id)
        body = _payload()
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    try:
        revision = repository.apply(figure_id, body.get('base_revision'), body.get('operations'))
    except UnknownFigure:
        return _not_found()
    except ConflictError as exc:
        return _conflict(exc)
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    return jsonify(success=True, revision=revision)


@figure_builder_bp.route('/api/figures/<figure_id>', methods=['PUT'])
def replace_figure(figure_id):
    """Store a whole document. For import and recovery only -- ordinary editing
    goes through PATCH, which is undoable and journalled."""
    try:
        schema.validate_figure_id(figure_id)
        body = _payload()
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    try:
        revision = repository.replace(figure_id, body.get('base_revision'), body.get('document'))
    except UnknownFigure:
        return _not_found()
    except ConflictError as exc:
        return _conflict(exc)
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    return jsonify(success=True, revision=revision)


@figure_builder_bp.route('/api/figures/<figure_id>', methods=['DELETE'])
def delete_figure(figure_id):
    try:
        schema.validate_figure_id(figure_id)
        repository.delete(figure_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    except repository.FigureInUse:
        return jsonify(success=False, error="A file of this figure is still open "
                       "(an export or a preview). Try again in a moment."), 409
    return jsonify(success=True)


@figure_builder_bp.route('/api/figures/<figure_id>/duplicate', methods=['POST'])
def duplicate_figure(figure_id):
    """A copy, previews and imported assets included.

    A file copy rather than a document round trip: re-rendering every preview
    for a duplicate the user made in order to try a different layout would be
    minutes of work to produce pixels that already exist.
    """
    try:
        schema.validate_figure_id(figure_id)
        body = request.get_json(silent=True) or {}
        new_id = repository.duplicate(figure_id, title=body.get('title'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)
    return jsonify(success=True, figure_id=new_id)


# -- rasters -------------------------------------------------------------


#: How a preview whose URL names the render revision it holds may be cached:
#: for good. See `get_preview`.
IMMUTABLE = "public, max-age=31536000, immutable"


def _image_response(data, media_type, immutable=False):
    """A raster the browser may cache only after revalidating -- or, when the
    URL names exactly these bytes, keep.

    `no-cache` by default rather than a max-age: a thumbnail is replaced in
    place, at the same URL, and a cached copy would show the user the figure
    they just edited away from.
    """
    return Response(data, mimetype=media_type,
                    headers={"Cache-Control": IMMUTABLE if immutable else "no-cache, must-revalidate"})


@figure_builder_bp.route('/api/figures/<figure_id>/previews/<panel_id>', methods=['GET'])
def get_preview(figure_id, panel_id):
    """A panel's preview raster.

    Cached for good when the URL's `?v=` is the render revision the stored
    preview was rendered at (`FigureBuilderApi.previewUrl` always sends it):
    a panel's picture at one render revision never changes -- a new picture is
    a new revision, which is a new URL. Without that, every panel the canvas
    drew asked again on every page and every reload, and on the website each
    ask is a turn of the page's one Python queue. A `?v=` that does not match
    (an old URL asked after a newer picture landed, or before this one did) is
    answered `no-cache`, because those bytes are not the ones it names.

    What keeps "never changes" true is that a render revision is never reused
    for different bytes: it only goes forwards (operations.update_panel), an
    undo keeps it forwards (repository.replace), and a copy is a new panel.
    """
    try:
        schema.validate_figure_id(figure_id)
        found = repository.get_preview(figure_id, panel_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    if found is None:
        return jsonify(success=False, error="no_preview"), 404
    data, fmt, revision = found
    asked = request.args.get('v', '')
    return _image_response(data, f"image/{fmt}",
                           immutable=asked.isdigit() and int(asked) == revision)


@figure_builder_bp.route('/api/figures/<figure_id>/previews/<panel_id>', methods=['POST'])
def put_preview(figure_id, panel_id):
    """Store a panel's preview raster.

    The body is the image itself rather than JSON with a base64 field: a WebP
    goes over the wire as bytes, and base64 would add a third to every panel
    the user captures. The render revision rides on the query string, and a
    render older than the one already stored is refused -- see
    repository.put_preview.
    """
    try:
        schema.validate_figure_id(figure_id)
        render_revision = int(request.args.get('render_revision', '0'))
        stored = repository.put_preview(
            figure_id, panel_id, render_revision, request.get_data(),
            width=int(request.args.get('width', '0') or 0),
            height=int(request.args.get('height', '0') or 0),
        )
    except (TypeError, ValueError) as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    return jsonify(success=True, stored=stored)


@figure_builder_bp.route('/api/figures/<figure_id>/thumbnail', methods=['GET'])
def get_thumbnail(figure_id):
    try:
        schema.validate_figure_id(figure_id)
        found = repository.get_thumbnail(figure_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    if found is None:
        return jsonify(success=False, error="no_thumbnail"), 404
    data, fmt = found
    return _image_response(data, f"image/{fmt}")


@figure_builder_bp.route('/api/figures/<figure_id>/thumbnail', methods=['PUT'])
def put_thumbnail(figure_id):
    try:
        schema.validate_figure_id(figure_id)
        repository.put_thumbnail(figure_id, request.get_data())
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    return jsonify(success=True)


# -- figure-only assets --------------------------------------------------


@figure_builder_bp.route('/api/figures/<figure_id>/assets', methods=['POST'])
def add_asset(figure_id):
    """Import an image into this figure and nowhere else.

    The filename comes from the query string and the bytes from the body, so
    nothing here parses a multipart form -- the client already has the file as
    a Blob and this is the cheapest thing to send it as.
    """
    try:
        schema.validate_figure_id(figure_id)
        asset = repository.import_asset(
            figure_id, request.args.get('filename', ''), request.get_data())
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    return jsonify(success=True, **asset)


@figure_builder_bp.route('/api/figures/<figure_id>/assets/<asset_id>', methods=['GET'])
def get_asset(figure_id, asset_id):
    try:
        schema.validate_figure_id(figure_id)
        path = repository.asset_path(figure_id, asset_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    if path is None:
        return jsonify(success=False, error="no_such_asset"), 404
    return send_file(str(path), conditional=True)


# -- the captures bin ----------------------------------------------------
#
# Nothing here names a figure, which is the point: a capture in the bin belongs
# to no figure, and the question of which one it should join is asked once,
# later, on the way to the canvas. See server/captures.py.


@figure_builder_bp.route('/api/captures', methods=['GET'])
def list_captures():
    """The bin, newest first. `datasource` narrows it to one image.

    Narrowed is what the in-viewer strip asks for: a capture's outline is drawn
    in the coordinates of the image it came from, so captures from another
    slide have nowhere to be drawn on this one. `bookmarked=1` keeps the
    bookmarks only (core's bookmarks tray).
    """
    return api.json_response({
        "success": True,
        "captures": captures.list_captures(
            request.args.get('datasource') or None,
            bookmarked=request.args.get('bookmarked') in ('1', 'true')),
    })


@figure_builder_bp.route('/api/captures', methods=['POST'])
def add_capture():
    """Keep a capture, with nothing asked about where it is going.

    The id is the client's, like a panel's, so the strip shows the thumbnail
    the instant the shutter closes rather than after a round trip.
    """
    try:
        body = _payload()
        stored = captures.add(
            body.get('capture_id'), body.get('datasource'),
            body.get('source'), body.get('scene'), caption=body.get('caption'),
            bookmarked=body.get('bookmarked', False), label=body.get('label') or "")
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)
    except CapturesUnavailable as exc:
        return _bin_unavailable(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    return api.json_response({"success": True, "capture": stored})


@figure_builder_bp.route('/api/captures/<capture_id>', methods=['PATCH'])
def patch_capture(capture_id):
    """Bookmark a capture, take its bookmark off, or rename it: `{bookmarked?,
    label?}`. Taking a bookmark off leaves the capture in the bin and every
    figure panel made from it as it was."""
    try:
        body = _payload()
        stored = captures.set_bookmark(capture_id, bookmarked=body.get('bookmarked'),
                                       label=body.get('label'))
    except UnknownCapture:
        return jsonify(success=False, error="unknown_capture"), 404
    except CapturesUnavailable as exc:
        return _bin_unavailable(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    return api.json_response({"success": True, "capture": stored})


@figure_builder_bp.route('/api/captures/<capture_id>/preview', methods=['POST'])
def put_capture_preview(capture_id):
    """The raster, as bytes rather than a base64 field -- same bargain as a
    panel's preview. A second call because the browser produces the blob
    asynchronously, a moment after the row it belongs to."""
    try:
        stored = captures.put_preview(
            capture_id, request.get_data(),
            width=int(request.args.get('width', '0') or 0),
            height=int(request.args.get('height', '0') or 0))
    except CapturesUnavailable as exc:
        return _bin_unavailable(exc)
    except (TypeError, ValueError) as exc:
        return jsonify(success=False, error=str(exc)), 400
    if not stored:
        return jsonify(success=False, error="unknown_capture"), 404
    return jsonify(success=True, stored=True)


@figure_builder_bp.route('/api/captures/<capture_id>/preview', methods=['GET'])
def get_capture_preview(capture_id):
    try:
        found = captures.get_preview(capture_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    if found is None:
        return jsonify(success=False, error="no_preview"), 404
    data, fmt = found
    return _image_response(data, f"image/{fmt}")


@figure_builder_bp.route('/api/captures', methods=['DELETE'])
def remove_captures():
    """Discard a selection of captures.

    Bulk, with the ids in the body rather than on the query string: clearing a
    bin of forty is one thing the user did, and forty requests would be forty
    chances for half of it to happen.
    """
    try:
        body = _payload()
        removed = captures.remove(body.get('capture_ids'))
    except CapturesUnavailable as exc:
        return _bin_unavailable(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    return jsonify(success=True, removed=removed)


@figure_builder_bp.route('/api/captures/<capture_id>', methods=['DELETE'])
def remove_capture(capture_id):
    try:
        removed = captures.remove([capture_id])
    except CapturesUnavailable as exc:
        return _bin_unavailable(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    if not removed:
        return jsonify(success=False, error="unknown_capture"), 404
    return jsonify(success=True, removed=removed)


@figure_builder_bp.route('/api/figures/<figure_id>/previews/from_captures', methods=['POST'])
def adopt_capture_previews(figure_id):
    """Move captures' rasters into this figure, and empty their bin rows.

    The panels themselves are created by the client, in the one PATCH batch
    that makes "add these captures" a single undo step -- so this is the second
    half of an adoption and never the whole of it. Building the panels here as
    well would be a second implementation of the panel defaults to disagree
    with the first. A capture whose raster cannot be found still leaves the
    bin: the panel exists by then, and a bin row for a capture that is already
    in a figure is the one thing the bin must never show -- unless it is a
    bookmark, which stays (`kept`).
    """
    try:
        schema.validate_figure_id(figure_id)
        result = captures.transfer_previews(figure_id, _payload().get('pairs'))
    except UnknownFigure:
        return _not_found()
    except UnknownCapture:  # pragma: no cover - raced with a delete
        return jsonify(success=False, error="unknown_capture"), 404
    except CapturesUnavailable as exc:
        return _bin_unavailable(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    return jsonify(success=True, **result)


# -- sources -------------------------------------------------------------


@figure_builder_bp.route('/api/sources/<datasource>', methods=['GET'])
def describe_source(datasource):
    """What this project looks like right now, for capture and for relinking.

    Reads the project record only. Nothing here loads a datasource, so asking
    about eight sources in a row cannot evict the one the user is looking at.
    """
    try:
        return api.json_response({"success": True, "source": sources.describe(datasource)})
    except KeyError:
        return jsonify(success=False, error="unknown_datasource"), 404


# -- source pixels, for Quick Edit ----------------------------------------


@figure_builder_bp.route(
    '/api/figures/<figure_id>/sources/<source_id>/pixels', methods=['GET'])
def source_pixels(figure_id, source_id):
    """One channel of one region of a figure's source, as raw numbers.

    For Quick Edit's mini viewer, which composites in the browser so that
    changing a colour or dragging a contrast slider costs no request at all.
    See server/pixels.py for why this exists rather than reusing the viewer's
    own tile routes.

    The body is uint16 little-endian, row-major, with the shape and the
    actually-read box in headers: a region that ran off the edge of the slide
    has to be drawn in the right PLACE, and a caller given only the pixels
    would centre the wrong thing.
    """
    try:
        schema.validate_figure_id(figure_id)
        document = repository.load(figure_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)

    source = document["sources"].get(source_id)
    if source is None:
        return jsonify(success=False, error="unknown_source"), 404
    if source["kind"] != "plexora_project" or not source["datasource"]:
        return jsonify(success=False, error="not_a_project_image"), 400

    try:
        channel = request.args.get("channel") or ""
        box = tuple(float(request.args.get(name, 0)) for name in ("x", "y", "w", "h"))
        out = (int(request.args.get("out_w", 0)), int(request.args.get("out_h", 0)))
    except (TypeError, ValueError):
        return jsonify(success=False, error="bad_region"), 400
    if box[2] <= 0 or box[3] <= 0:
        return jsonify(success=False, error="bad_region"), 400
    # A z-stack panel's plane or projection (`z12`, `z4-19max`); a token the
    # image cannot be read at is the RenderError below.
    view = (request.args.get("view") or "").strip()

    try:
        array, clipped = pixels.read_region(
            source["datasource"], channel, box, out, view=view)
    except render.RenderError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="unknown_datasource"), 404

    return Response(
        array.astype('<u2').tobytes(), mimetype="application/octet-stream",
        headers={
            "X-Fb-Shape": f"{array.shape[1]}x{array.shape[0]}",
            "X-Fb-Box": ",".join(f"{value:.3f}" for value in clipped),
            # Same reasoning as a preview: the pixels behind one URL change
            # whenever the panel does.
            "Cache-Control": "no-cache, must-revalidate",
        })


@figure_builder_bp.route(
    '/api/figures/<figure_id>/sources/<source_id>/pixel_info', methods=['GET'])
def source_pixel_info(figure_id, source_id):
    """A channel's intensity range, for a contrast slider's domain."""
    try:
        schema.validate_figure_id(figure_id)
        document = repository.load(figure_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)

    source = document["sources"].get(source_id)
    if source is None:
        return jsonify(success=False, error="unknown_source"), 404
    if source["kind"] != "plexora_project" or not source["datasource"]:
        return jsonify(success=False, error="not_a_project_image"), 400

    try:
        stats = pixels.channel_stats(source["datasource"], request.args.get("channel") or "")
    except render.RenderError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="unknown_datasource"), 404
    return api.json_response({"success": True, "stats": stats})


# -- export --------------------------------------------------------------


@figure_builder_bp.route('/api/figures/<figure_id>/export/preflight', methods=['POST'])
def export_preflight(figure_id):
    """What the user should know before committing to an export.

    Answered before a single pixel is rendered, so "this panel is 96 DPI at that
    size" and "this channel is gone" arrive while the dialog is open rather than
    as a warning attached to a file that is already written.
    """
    from plexora.plugins.figure_builder.server import export

    try:
        schema.validate_figure_id(figure_id)
        body = _payload()
        document = repository.load(figure_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)

    return api.json_response({"success": True, **export.preflight(document, body)})


@figure_builder_bp.route('/api/figures/<figure_id>/export', methods=['POST'])
def start_export(figure_id):
    """Begin an export and answer with a job id.

    The document is read HERE and handed to the job, so the export renders one
    revision throughout. A figure edited while an export runs must not produce a
    file that is half of one layout and half of another.
    """
    from plexora.plugins.figure_builder.server import export, export_jobs

    try:
        schema.validate_figure_id(figure_id)
        body = _payload()
        document = repository.load(figure_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except UnknownFigure:
        return _not_found()
    except schema.UnreadableFigure as exc:
        return _unreadable(exc)

    if body.get("format", "pdf") not in export.FORMATS:
        return jsonify(success=False, error="unknown_format",
                       formats=list(export.FORMATS)), 400
    if not any(panel["placement"] for panel in document["panels"].values()):
        return jsonify(success=False,
                       error="This figure has no panels on a page yet."), 400

    job_id = export_jobs.start(figure_id, document, body)
    return jsonify(success=True, job_id=job_id)


@figure_builder_bp.route('/api/figures/<figure_id>/export/<job_id>', methods=['GET'])
def export_status(figure_id, job_id):
    from plexora.plugins.figure_builder.server import export_jobs

    job = export_jobs.get(job_id)
    if job is None or job["figure_id"] != figure_id:
        return jsonify(success=False, error="unknown_job"), 404
    if job["status"] == "unavailable":
        # A format this build cannot write. 501 rather than 500: the request was
        # fine and the answer is an install line, not a bug report.
        return jsonify(success=False, error="format_unavailable",
                       detail=job["error"], job=job), 501
    return api.json_response({"success": True, "job": job})


@figure_builder_bp.route('/api/figures/<figure_id>/export/<job_id>', methods=['DELETE'])
def cancel_export(figure_id, job_id):
    """Ask a running export to stop.

    Cancelling changes nothing about the figure -- it is a render, not an edit
    -- and anything half-written is removed, because a partial PDF in the
    downloads folder is worse than no PDF: it looks finished.
    """
    from plexora.plugins.figure_builder.server import export_jobs

    job = export_jobs.get(job_id)
    if job is None or job["figure_id"] != figure_id:
        return jsonify(success=False, error="unknown_job"), 404
    export_jobs.cancel(job_id)
    return jsonify(success=True)


@figure_builder_bp.route('/api/figures/<figure_id>/export/<job_id>/download', methods=['GET'])
def download_export(figure_id, job_id):
    from plexora.plugins.figure_builder.server import export_jobs

    job = export_jobs.get(job_id)
    if job is None or job["figure_id"] != figure_id:
        return jsonify(success=False, error="unknown_job"), 404
    path = export_jobs.download_path(job_id)
    if not path:
        return jsonify(success=False, error="not_ready"), 409
    return send_file(path, as_attachment=True)


# -- pages of its own ----------------------------------------------------
#
# Two pages, neither of which is about a datasource. A figure spans several, so
# requiring one before it can be opened would make "open my figure" mean "guess
# which of its four images you meant" -- and the library is reached most often
# from the state where nothing at all is open.


def _page_data(**values):
    """The context base.html reads, built here rather than through core's
    `template_data`.

    That looks like duplication and is the boundary working: these are the
    plugin's own pages, base.html is the only thing they inherit, and a plugin
    importing `plexora.server.routes.page_routes` for a helper is a plugin that
    breaks when core reorganises its routes. The keys below are exactly the ones
    base.html reads, and the asset lists come from the descriptor so they cannot
    drift from what the tool path serves.
    """
    # The app at call time, never at import: importing this module must not
    # build it (plexora.create_app imports this module while building).
    from plexora import app, get_config_names
    from plexora.server import plugins as plugin_registry

    base_url = app.config.get('PLEXORA_BASE_URL', '')
    data = {
        'datasource': '',
        'datasources': get_config_names(),
        'is_docker': app.config.get('IS_DOCKER', False),
        'base_url': base_url,
        'image_kind': '',
        'active_tool': '',
        'available_tools': [],
        'active_tool_scripts': PLUGIN.asset_urls('scripts', base_url),
        'active_tool_styles': PLUGIN.asset_urls('styles', base_url),
        'active_tool_panels': {},
        # base.html renders the File menu on every page, this one included --
        # so the entry that leads here has to be present here too, or the menu
        # loses items the moment the user follows one of them.
        'plugin_nav_items': plugin_registry.nav_items(app, base_url),
        'figure_builder_url': f"{base_url}{PLUGIN.url_prefix}",
        'figure_builder_version': VERSION,
        'loaded_datasource': _loaded_datasource(),
    }
    # Who answers the page's requests, as core's pages say it: on the website
    # the app runs in the page's own worker, and services/backend.js sends a
    # request there only when the page says "browser". Without it every
    # request a figure page made failed on the website.
    import os
    if os.environ.get("PLEXORA_BACKEND"):
        data['backend'] = os.environ["PLEXORA_BACKEND"]
    data.update(values)
    return data


def _loaded_datasource():
    """The datasource the viewer has loaded, or "" with none.

    Quick Edit's live 3-D view reads through core's `/volume/<ds>/...` routes,
    which LOAD the datasource they are asked about; it is offered only for a
    panel on this one, so a figure never evicts what the viewer has open.
    Asked, never loaded -- the way `api.features.reload_if_loaded` asks -- and
    read once per page: a stale answer only falls back to the stored picture.
    """
    try:
        from plexora.server.models import data_model
        name = data_model.get_current_datasource_name()
        return name if name and data_model.is_loaded(name) else ""
    except Exception:  # noqa: BLE001 -- a process without the viewer
        return ""


def _samples_tab(tab):
    """The Samples page on one of this plugin's tabs, drawn there in place
    (figureSamplesTabs.js); the address's other parameters ride along
    (`bookmarked=1`), and the browser keeps a `#capture` fragment."""
    from urllib.parse import urlencode

    from flask import current_app, redirect

    base_url = current_app.config.get("PLEXORA_BASE_URL", "")
    query = urlencode([("tab", tab)] + [(k, v) for k, v in request.args.items(multi=True) if k != "tab"])
    return redirect(f"{base_url}/open_project?{query}")


@figure_builder_bp.route('/figures', methods=['GET'])
def library_page():
    """The figure library: every figure on this machine -- the Samples page's
    Figures tab (owner, 2026-12-05: one page, the lists as its tabs)."""
    return _samples_tab("figures")


@figure_builder_bp.route('/captures', methods=['GET'])
def captures_page():
    """The captures bin: everything captured and not yet in a figure -- the
    Samples page's Captures tab, beside Figures rather than inside it."""
    return _samples_tab("captures")


@figure_builder_bp.route('/figure/<figure_id>', methods=['GET'])
def figure_page(figure_id):
    """One figure, opened with no project."""
    try:
        schema.validate_figure_id(figure_id)
    except ValueError:
        return jsonify(success=False, error="unknown_figure"), 404
    if not repository.exists(figure_id):
        return jsonify(success=False, error="unknown_figure"), 404

    # `figure_id` rides on the page rather than being fetched, so the workspace
    # knows which figure it is without an extra round trip before it can start
    # the one that matters.
    return render_template('figure_builder/workspace.html',
                           data=_page_data(figure_id=figure_id))
