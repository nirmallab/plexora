"""The ROI plugin's HTTP surface.

Thin on purpose: parse, hand to the repository, translate the outcome. Every
rule about what an annotation is lives in `operations`/`schema`/`geometry`, and
every rule about who may overwrite whom lives in `repository`, so there is one
place to read each and no route can quietly disagree with another.

Status codes carry meaning here, because the client acts on them differently:

    400  the request is wrong -- a malformed geometry, an unknown category.
         Fix the request; retrying it unchanged will fail the same way.
    409  the request was fine but somebody else wrote first. The client has
         work worth keeping, so this opens the conflict prompt rather than
         discarding either side.
    422  the image underneath these annotations has changed. Nothing is
         written and nothing is drawn until the user decides.
"""

import functools
import json
import time

from flask import Blueprint, Response, jsonify, request

from plexora import api, telemetry
from plexora.plugins.roi import VERSION
# Imported for its side effect as much as for its names: importing it is what
# registers this plugin's table operations, and the routes below name them. It
# is import-light on purpose (see the module docstring) so this costs nothing.
from plexora.plugins.roi.server import external, geojson, kept, schema, tableops
from plexora.plugins.roi.server.repository import (
    ConflictError,
    ImageMismatch,
    ROIRepository,
)

# template_folder/static_folder make this plugin self-contained: Flask's
# DispatchingJinjaLoader already searches every blueprint's template folder, and
# the blueprint serves its own assets.
roi_bp = Blueprint(
    'roi', __name__,
    template_folder='../templates',
    static_folder='../static',
    static_url_path='/static',
)

#: Biggest request body accepted. A batch of edits is kilobytes; a GeoJSON
#: import of a few thousand traced contours is megabytes. Past this the request
#: is a mistake, and the client is told so rather than the server parsing it.
MAX_BODY_BYTES = 64 * 1024 * 1024


def _counted(feature):
    """Optional telemetry for one export, import or save: how it ended and how
    long it took. A question back to the user (a size mismatch, a name already
    there) is not a failure; a mismatch is not counted at all."""
    def wrap(route):
        @functools.wraps(route)
        def counted(*args, **kwargs):
            began = time.monotonic()
            try:
                answer = route(*args, **kwargs)
            except Exception:
                telemetry.run(feature, "failed", time.monotonic() - began)
                raise
            response, status = answer if isinstance(answer, tuple) else (answer, None)
            status = status or response.status_code
            body = response.get_json(silent=True) if response.is_json else None
            body = body if isinstance(body, dict) else {}
            if status < 400 and body.get("warning"):
                return answer
            if body.get("error") in ("key_exists", "element_exists", "stale_revision"):
                outcome = "refused"
            else:
                outcome = "ok" if status < 400 and body.get("success", True) else "failed"
            telemetry.run(feature, outcome, time.monotonic() - began)
            return answer
        return counted
    return wrap


def _payload():
    """The request's JSON body, or a ValueError worth showing the user."""
    if request.content_length and request.content_length > MAX_BODY_BYTES:
        raise ValueError(f"request body is larger than {MAX_BODY_BYTES // (1024 * 1024)} MB")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("expected a JSON object")
    return body


def _repository(datasource):
    """A repository for a datasource that exists, or a KeyError."""
    if not datasource:
        raise KeyError(datasource)
    api.project_data(datasource)  # raises KeyError for an unknown project
    return ROIRepository(datasource)


def _mismatch_response(exc):
    return jsonify(
        success=False,
        error="image_dimensions_changed",
        stored_image_size=exc.stored,
        image_size=exc.current,
    ), 422


def _broadcast(datasource, revision):
    """Tell every other reader of these regions that they changed.

    The panel's own saves used to say nothing, so a second viewer tab and the
    Analyze notebook (which re-labels its cells when the regions change) went
    on showing the old regions. The writing tab knows the revision it wrote
    (RoiApi.written) and skips its own echo.
    """
    try:
        api.notify_viewers(datasource, "roi", "roi.saved", {"revision": revision})
    except Exception:  # noqa: BLE001 - a broadcast never fails the save
        pass


def _image_id_or_none(datasource):
    """This project's image id, swallowing the ambiguous case.

    Used by the two read-only routes -- the export and the panel's opening
    question -- where an unresolvable column must not cost the user their
    download or their panel. `map_to_cells` calls `mapping.current_image_id`
    directly and lets the ValueError through, because there the ambiguity is
    the difference between annotating the right cells and the wrong ones.
    """
    from plexora.plugins.roi.server import mapping

    try:
        return mapping.current_image_id(api.project_data(datasource))
    except (KeyError, ValueError):
        return None


@roi_bp.route('/api/state', methods=['GET'])
def get_state():
    """Everything the panel draws from: categories, this image's regions, the
    revision to write against, and whether the image still matches."""
    try:
        repository = _repository(request.args.get('datasource'))
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400

    try:
        state = repository.load()
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    entry = state["images"].get(schema.DEFAULT_IMAGE) or schema.empty_image()
    return api.json_response({
        "success": True,
        "schema_version": state["schema_version"],
        "revision": state["revision"],
        "categories": state["categories"],
        "image": schema.DEFAULT_IMAGE,
        "coordinate_space": entry["coordinate_space"],
        "features": entry["features"],
        **repository.status(state),
    })


#: Giving a flat region a shape through a z-stack's planes -- carried,
#: an ellipsoid, built from cells -- is Plexora 3D (plexora/licensing/
#: manifest.py). Editing, flattening, restoring or deleting a region that is
#: already 3-D stays Free: it is something a Pro feature made.
SOLID_ENTITLEMENT = "volume:objects"


def _makes_a_solid(repository, operations) -> bool:
    """Whether this batch turns a flat region into a 3-D one."""
    setting = [op for op in operations or () if isinstance(op, dict)
               and op.get("op") == "roi.set_solid" and op.get("solid")]
    if not setting:
        return False
    state = repository.load()
    for op in setting:
        entry = state["images"].get(op.get("image") or schema.DEFAULT_IMAGE) or {}
        _, feature = schema.find(entry.get("features") or [], op.get("id"))
        if feature is not None and not feature.get("solid"):
            return True
    return False


@roi_bp.route('/api/operations', methods=['POST'])
def post_operations():
    """Apply a batch of edits, if the client is writing against the revision it
    last read. The batch is all-or-nothing."""
    try:
        body = _payload()
        repository = _repository(body.get('datasource'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400

    from plexora import licensing
    from plexora.licensing import guards

    try:
        needs_3d = _makes_a_solid(repository, body.get('operations'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    if needs_3d and not licensing.allows(SOLID_ENTITLEMENT):
        return guards.http_refusal(SOLID_ENTITLEMENT, what="roi.set_solid")

    before = kept.shapes_before(repository, body.get('operations'))
    try:
        revision = repository.apply(body.get('base_revision'), body.get('operations'))
    except ConflictError as exc:
        return jsonify(success=False, error="stale_revision",
                       revision=exc.current_revision), 409
    except ImageMismatch as exc:
        return _mismatch_response(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    _broadcast(body.get('datasource'), revision)
    kept.applied(body.get('datasource'), body.get('operations'), before)
    return jsonify(success=True, revision=revision)


@roi_bp.route('/api/export.geojson', methods=['GET'])
@_counted("roi.set.export")
def export_geojson():
    """The whole annotation project as a file.

    Deliberately has no preconditions beyond the project existing: export is the
    escape hatch, and the moments a user most needs it -- a failed save, a
    conflict, an image that no longer matches -- are exactly the moments a
    stricter route would refuse.
    """
    datasource = request.args.get('datasource')
    try:
        repository = _repository(datasource)
        state = repository.load()
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    document = geojson.export_document(state, datasource, VERSION,
                                       image_id=_image_id_or_none(datasource))
    kept.exported(datasource)
    return Response(
        json.dumps(document, indent=2),
        mimetype=geojson.MIME_TYPE,
        headers={"Content-disposition": f"attachment; filename={datasource}_rois.geojson"},
    )


def _image_names(datasource):
    """The names this project's image may go by in another tool's table."""
    names = [str(datasource or "")]
    image_id = _image_id_or_none(datasource)
    if image_id:
        names.insert(0, str(image_id))
    return [n for n in names if n]


@roi_bp.route('/api/import/read', methods=['POST'])
def import_read():
    """What a QuPath or OMERO file holds, before it is placed on this image.

    `{tool, regions: [{id, name, category, color, image, bounds}], skipped,
    images, image, image_size}`: bounds in the file's pixels, so the page can
    tell which regions a scale and offset put off the image; `image` is the
    one of `images` this project is, when one is. A Plexora export answers
    `tool: "plexora"` and nothing else: the ordinary import reads it.
    """
    try:
        body = _payload()
        repository = _repository(body.get('datasource'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400
    try:
        found = external.read(body.get('filename'), body.get('text') or "")
    except external.NotExternal:
        return jsonify(success=True, tool="plexora")
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    if not found["regions"]:
        said = ", ".join(f"{n} {why}" for why, n in sorted(found["skipped"].items()))
        return jsonify(success=False, error=(
            f"this {external.TOOL_LABELS[found['tool']]} file holds no regions"
            + (f" (skipped {said})" if said else ""))), 400
    names = _image_names(body.get('datasource'))
    image = next((n for n in names if n in found["images"]), None)
    width, height = repository.image_size()
    return jsonify(
        success=True, tool=found["tool"], skipped=found["skipped"], images=found["images"],
        image=image, image_size=[width, height],
        regions=[{k: r[k] for k in ("id", "name", "category", "color", "image", "bounds")}
                 for r in found["regions"]])


def _import_external(body, repository):
    """`(document, None)` from a QuPath or OMERO file placed by the page, or
    `(None, response)` when it cannot be read."""
    source = body.get('source') if isinstance(body.get('source'), dict) else {}
    try:
        found = external.read(source.get('filename'), source.get('text') or "")
        offset = source.get('offset') or [0, 0]
        if not isinstance(offset, (list, tuple)) or len(offset) != 2:
            raise ValueError("the offset is two numbers, in file pixels")
        ids = source.get('ids')
        document = external.to_document(
            found, source.get('filename'), scale=source.get('scale', 1.0), offset=offset,
            image=source.get('image') or None,
            ids=[str(i) for i in ids] if isinstance(ids, list) else None)
    except external.NotExternal:
        return None, (jsonify(success=False, error="that file is a Plexora export: import it as one"), 400)
    except (TypeError, ValueError) as exc:
        return None, (jsonify(success=False, error=str(exc)), 400)
    if not document["features"]:
        return None, (jsonify(success=False, error="none of this file's regions were chosen"), 400)
    return document, None


@roi_bp.route('/api/import', methods=['POST'])
@_counted("roi.set.import")
def import_geojson():
    """Add a GeoJSON document's regions to this project.

    A dimension mismatch comes back as `success: false` with a warning rather
    than an error: it is a question for the user, and the answer is normally no.
    Re-post with `accept_dimension_mismatch` to go ahead anyway.

    With `source` instead of `document` -- `{filename, text, scale, offset,
    image, ids}` -- the regions come from a QuPath or OMERO file, placed by
    the scale and offset the page asked for (external.py); the page has
    already shown where they land, so no dimension question is asked.
    """
    try:
        body = _payload()
        repository = _repository(body.get('datasource'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400

    if body.get('source') is not None:
        document, refusal = _import_external(body, repository)
        if refusal is not None:
            return refusal
        return _apply_import(body, repository, document, skipped=0)

    document = body.get('document')
    width, height = repository.image_size()
    errors, warnings = geojson.validate_document(document, image_size=(width, height))
    if errors:
        return jsonify(success=False, error="; ".join(errors)), 400
    image_id = _image_id_or_none(body.get('datasource'))
    document, skipped, images = geojson.for_image(document, image_id)
    if skipped and not document.get("features"):
        return jsonify(success=False, error=(
            f"none of this file's regions are on image {image_id}: it holds regions "
            f"of {', '.join(images)}")), 400
    if warnings.get("dimension_mismatch") and not body.get("accept_dimension_mismatch"):
        return jsonify(success=False, warning="dimension_mismatch",
                       **warnings["dimension_mismatch"])
    return _apply_import(body, repository, document, skipped)


def _apply_import(body, repository, document, skipped):
    """The document's regions added to this project in one operation."""
    try:
        state = repository.load()
        operation, report = geojson.import_features(state, document)
        revision = repository.apply(body.get('base_revision'), [operation])
    except ConflictError as exc:
        return jsonify(success=False, error="stale_revision",
                       revision=exc.current_revision), 409
    except ImageMismatch as exc:
        return _mismatch_response(exc)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

    _broadcast(body.get('datasource'), revision)
    return jsonify(success=True, revision=revision, operation=operation,
                   skipped_other_images=skipped, **report)


# -- native export adapters ---------------------------------------------
#
# Everything below writes into the file the project was imported from, which is
# the user's own data. All of it is explicit, none of it happens on a save, and
# none of it replaces an existing element without being told to.


@roi_bp.route('/api/adapters/destination', methods=['GET'])
def adapter_destination():
    """Where this project's annotations can go, and what to call them there.

    One route because it is one question, asked once when the panel opens:
    which native destination this project has (a CSV has none -- a CSV cannot
    hold a polygon, and the honest companion for one is the GeoJSON sidecar),
    what the entry is called by default, which names are already taken in the
    user's file, and which one this project last wrote to.

    Answering it in pieces meant two round trips and a `window.prompt` that
    re-asked from scratch every time.
    """
    from plexora.plugins.roi.server import adapters

    datasource = request.args.get('datasource')
    try:
        dataset = api.project_data(datasource)
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400

    kind = dataset.source_kind
    payload = {"success": True, "source_kind": kind, "kind": None,
               "label": "", "default_name": "", "existing": [],
               # Whether there are cells to map regions onto at all. Answered
               # here rather than in a route of its own because the panel needs
               # it at the same moment it needs everything else on this payload,
               # and one question the panel asks once should stay one request.
               "has_table": bool(dataset.table.available),
               "image_id": _image_id_or_none(datasource),
               "remembered": ROIRepository(datasource).destination()}

    # Listing is best-effort by design: it is a convenience for naming, and a
    # file that cannot be listed right now must not cost the user their panel.
    # The write path checks again, for real, and refuses there. That is also
    # why an unreachable node is caught here rather than allowed to fail the
    # panel -- the names are a nicety, and the refusal that matters happens on
    # the write.
    if kind in ('anndata', 'spatialdata'):
        try:
            existing = dataset.table.run("roi.destinations", {}).get("existing", [])
        except Exception:
            existing = []
        if kind == 'anndata':
            payload.update(kind="anndata", label="AnnData (.uns)",
                           default_name=adapters.DEFAULT_UNS_KEY,
                           existing=existing)
        else:
            payload.update(kind="spatialdata", label="SpatialData shapes",
                           default_name=adapters.DEFAULT_ELEMENT,
                           existing=existing)

    return jsonify(**payload)


@roi_bp.route('/api/adapters/anndata', methods=['POST'])
@_counted("roi.set.save")
def save_to_anndata():
    """Write the annotations into the source .h5ad at uns/plexora/<key>.

    Only that subtree is rewritten -- never a read-and-write-back of the whole
    file, which would rebuild X and obs and turn an annotation export into a
    rewrite of the user's measurements.

    An existing key is refused unless `replace` says otherwise, so one file can
    carry several annotation passes and no pass can quietly land on another.
    """
    try:
        body = _payload()
        dataset = api.project_data(body.get('datasource'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400

    repository = ROIRepository(dataset.name)
    result = dataset.table.run("roi.save_anndata", {
        "state": repository.load(),
        "plugin_version": VERSION,
        "key": body.get('key'),
        "replace": bool(body.get('replace')),
    })
    if not result.get("ok"):
        if result.get("reason") == tableops.KEY_EXISTS:
            return jsonify(success=False, error="key_exists",
                           keys=result["existing"], suggestion=result["suggestion"])
        return jsonify(success=False, error=result.get("message", "")), 400

    repository.remember_destination(result["name"])
    kept.exported(dataset.name)
    return jsonify(success=True, **{k: v for k, v in result.items() if k != "ok"})


@roi_bp.route('/api/adapters/spatialdata', methods=['POST'])
@_counted("roi.set.save")
def save_to_spatialdata():
    """Write the annotations into the store as a shapes element."""
    try:
        body = _payload()
        dataset = api.project_data(body.get('datasource'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400

    # Passed through as given: naming, defaulting and validation are the
    # adapter's, so there is one rule rather than two that can disagree.
    repository = ROIRepository(dataset.name)
    result = dataset.table.run("roi.save_spatialdata", {
        "state": repository.load(),
        "element_name": body.get('element_name'),
    })
    if not result.get("ok"):
        if result.get("reason") == tableops.ELEMENT_EXISTS:
            # Not an error: naming an element that is already there is an
            # ordinary thing to do, and the answer is a different name -- never
            # a silent overwrite of a layer that may be somebody's
            # segmentation. Unlike the AnnData branch there is no `replace`:
            # spatialdata's own writer refuses it, and delete-then-rewrite has
            # a window where the user has neither.
            return jsonify(success=False, error="element_exists",
                           elements=result["existing"],
                           suggestion=result["suggestion"])
        return jsonify(success=False, error=result.get("message", "")), 400

    repository.remember_destination(result["name"])
    kept.exported(dataset.name)
    return jsonify(success=True, **{k: v for k, v in result.items() if k != "ok"})


@roi_bp.route('/api/from_cells', methods=['POST'])
def from_cells():
    """A region that IS some cells of the project's 3-D mask.

    `{datasource, ids: [label ids], t?, category?, name?}`. Outlined plane by
    plane from the mask, and holding exactly those cells (schema `labels`).
    400 with the reason when the mask is not a 3-D label volume or none of
    the cells is in it.
    """
    from plexora.plugins.roi.server import service

    try:
        body = _payload()
        dataset = api.project_data(body.get('datasource'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400
    try:
        ids = [int(v) for v in body.get('ids') or []]
        t = int(body.get('t') or 0)
        solid = service.labels_solid(dataset, ids, t=t)
        name = body.get('name') or (f"Cell {ids[0]}" if len(ids) == 1
                                    else f"{len(solid['ids'])} cells")
        _, revision, roi = service.create_roi(
            dataset, category=body.get('category') or "Cells",
            geometry=service.footprint_of(solid["planes"]), name=name, solid=solid)
    except (LookupError, ValueError, TypeError) as exc:
        return jsonify(success=False, error=str(exc)), 400
    return jsonify(success=True, revision=revision, roi=roi)


@roi_bp.route('/api/map_to_cells', methods=['POST'])
def map_to_cells():
    """Annotate this project's cells with the regions they fall inside.

    The other direction from everything above: those routes write the polygons
    into the user's file, this one writes onto the rows. Two columns --
    `<name>_category` and `<name>_name` -- so the result is something a user can
    group by without parsing anything.

    Two `needs` replies rather than error text. A cell id is what lines a label
    up with a row, and an image id is what stops one image's regions being
    written onto another's cells; when either is unanswered the client asks for
    it through the requirements modal and retries. The client branches on this
    field, never on the message -- wording is not an API.
    """
    from plexora.plugins.roi.server import mapping, tableops

    try:
        body = _payload()
        dataset = api.project_data(body.get('datasource'))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except KeyError:
        return jsonify(success=False, error="Unknown datasource"), 400

    if not dataset.table.available:
        return jsonify(success=False,
                       error="This project has no cell-level data",
                       needs="table"), 400

    schema_ = dataset.schema
    if schema_ is None or not schema_.cell_id:
        return jsonify(success=False,
                       error="No cell ID column recorded for this project",
                       needs="role:cell_id"), 400

    try:
        # Deliberately not swallowed the way the read-only routes swallow it: a
        # column that resolves to several images means Plexora cannot tell whose
        # cells these are, and guessing writes labels onto somebody else's.
        mapping.current_image_id(dataset)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc), needs="role:image_id"), 400

    repository = ROIRepository(dataset.name)
    state = repository.load()
    entry = state["images"].get(schema.DEFAULT_IMAGE) or schema.empty_image()
    if not entry["features"]:
        return jsonify(success=False, error="There are no ROIs to map"), 400
    # Refused the way an edit is (and the preview with it): regions drawn on an
    # image of another size would be written onto this image's cells.
    try:
        repository._require_matching_image(state)
    except ImageMismatch as exc:
        return _mismatch_response(exc)

    # The join and the write go out as one operation, because both need the
    # table's file and the loaded frame to be the same machine's -- see
    # tableops.map_to_cells. For an ordinary project this is a direct call.
    result = dataset.table.run("roi.map_to_cells", {
        "features": entry["features"],
        "categories": state["categories"],
        "x_column": schema_.x,
        "y_column": schema_.y,
        "z_column": schema_.get("z"),
        "t_column": schema_.get("t"),
        "id_column": schema_.cell_id,
        "prefix": body.get('name'),
        "replace": bool(body.get('replace')),
        # What the write would do, and no write: the panel's confirmation.
        "preview": bool(body.get('preview')),
    })
    if not result.get("ok"):
        if result.get("reason") == tableops.COLUMN_EXISTS:
            return jsonify(success=False, error="column_exists",
                           columns=result["existing"],
                           suggestion=result["suggestion"])
        return jsonify(success=False, error=result.get("message", "")), 400

    return jsonify(success=True, n_rois=len(entry["features"]),
                   **{k: v for k, v in result.items() if k != "ok"})
