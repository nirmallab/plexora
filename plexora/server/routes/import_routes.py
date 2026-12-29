"""The HTTP surface of importing, and the writers every surface shares.

Two halves, and the split is the point.

**The routes** are the import dialog's: `/import/inspect` says what a set of
paths holds, `/import/sample` registers it, `/import/layers` adds to a sample
that exists, and `/import/status` says what is still being prepared. Each is a
thin translation into `import_proposal` and `import_sample`, which do the work
and are testable without a request.

**The writers** are everybody's. `attach_segmentation` and
`replace_project_data` are what the edit page, the requirements modal, the Cells
control and the importer all call, and they are here because that is where they
have always been. A mask attached from any of those leaves an identical record
and starts an identical job -- which `tests/test_import_entry_points.py` asserts
rather than assumes.

What used to be here and is not: the three-field form (`POST /import`), the page
that rendered it, and the column-classification screen. The form could take an
image, a mask and a table and nothing else, which made a Xenium run six imports;
the columns screen asked the marker/metadata split up front, which is a
`confirm`-tier requirement the first tool that reads markers already asks better
(see plexora/api/plugin.py's Requires, and manifest.never_confirmed).
"""

import functools
import json
import logging
import os
import shutil
import time
import uuid
from dataclasses import replace
from pathlib import Path

from flask import jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from plexora import app, get_config, get_config_names, paths, telemetry
from plexora.datasource import (
    _segmentation_config_fields,
    _segmentation_spec,
    _with_area_channel,
    deferred_spec,
)
from plexora.server.models import data_model, datasets, table_tidy
from plexora.server.models.adapters import (
    SUPPORTED_DATA_DESCRIPTION,
    detect_data_type,
    is_flat_table,
)
from plexora.server.models.adapters import inspection as data_inspection
from plexora.server.providers.base import is_remote_locator
from plexora.server.utils import pixel_scale, remote_store
from plexora.server.models.adapters.spatialdata_adapter import list_spatialdata_tables
from plexora.server.models.project import (ColumnGroups, ColumnRoles, DataSpec,
                                           Project)


def _base_url():
    return app.config.get('PLEXORA_BASE_URL', '')


def trim_filepath_quotes(path):
    """Drag-and-drop from a file manager often brings the quotes with it, and
    on Windows a copied path is quoted as a matter of course."""
    if not path:
        return path
    path = str(path).strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in ('"', "'"):
        path = path[1:-1]
    return path.strip()


def _resolved(path):
    return Path(trim_filepath_quotes(path)).expanduser() if path else None


# --------------------------------------------------------------------------
# Import Sample: inspect, then register
# --------------------------------------------------------------------------

def _picked(payload):
    """The paths a request named, tidied but not interpreted.

    A `node://<node>/<resource>` is left exactly as it is: the detector asks
    the node what it is serving, and `attach_segmentation` and
    `replace_project_data` both dispatch on that prefix themselves -- so
    splitting it apart here would mean putting it back together twice. Every
    other entry is trimmed of the quotes a file manager wraps a dragged path
    in and expanded, which is what every path field in the app does.

    POSITIONS ARE KEPT. An empty entry becomes an empty entry rather than
    disappearing, because the screen removes a file by its index in the array
    it sent (`LayerProposal.pick`) -- and a list that silently got shorter
    somewhere in the middle is a Remove that takes out the next file along.
    `inspect_paths` skips the blanks itself.
    """
    raw = payload.get('paths') or []
    if isinstance(raw, str):
        raw = [raw]
    return [tidy_pick(entry) for entry in raw]


def tidy_pick(entry):
    """One pick, spelled the way `_picked` hands it on -- '' for a blank.

    Its own function because answers are filed under the pick they are about
    (`import_proposal._said`), and the screen files them under the string IT
    sent: `C:/runs/a/cellRing.ome.tif`, which arrives here as
    `C:\\runs\\a\\cellRing.ome.tif`. Both sides are compared through this,
    or the lookup would miss and fall back to the bare filename -- the very
    collision it exists to prevent.
    """
    text = str(entry).strip()
    if not text:
        return ''
    if text.startswith('node://'):
        return text
    if is_remote_locator(trim_filepath_quotes(text)):
        # A web address: tidied into the one spelling a project records,
        # never through `Path`, which would fold `https://` into `https:/`.
        return remote_store.canonical_url(text)
    return str(_resolved(text) or text)


def _json_errors(route):
    """Answer an unexpected failure as JSON, with its reason, never as HTML.

    The dialog reads every one of these answers with `response.json()`. An
    exception nobody anticipated used to reach Flask's own 500 page, and what
    the user saw was the parser's complaint about that page -- `Unexpected
    token '<', "<!doctype "... is not valid JSON` -- in place of the one
    sentence that said what actually went wrong. Logged in full here; the
    sentence is what goes back.

    A node that cannot be reached is left to the app's own handler
    (`plexora/__init__.py`), which already answers it as JSON -- with a 503,
    since it is temporary, and logged once rather than per request. So is a
    save refused because the data folder is being moved away: settings_routes
    answers it with a 409 that says so, and it is no failure to log.
    """
    from plexora.server.models.data_migration import MovedAway
    from plexora.server.providers.base import ResourceUnavailable

    @functools.wraps(route)
    def wrapped(*args, **kwargs):
        try:
            return route(*args, **kwargs)
        except (ResourceUnavailable, MovedAway):
            raise
        except Exception as exc:  # noqa: BLE001 -- the point is to catch all
            logging.getLogger(__name__).exception("%s failed", request.path)
            return jsonify(error=(str(exc) or type(exc).__name__)), 500
    return wrapped


@app.route('/import/inspect', methods=['POST'])
@_json_errors
def import_inspect():
    """What these files are, and what sample they would make.

    Called as picks accumulate and again whenever a question is answered, so it
    has to be cheap: nothing here opens pixels except the one bounded window
    that tells a small mask from a small grayscale photograph.

    `sample` scopes it to an existing project -- "+ Add Layer" -- which drops
    anything already registered and proposes everything else as a layer of it.
    """
    from plexora.server.models import import_proposal
    from plexora.telemetry import dataset as importing

    payload = request.get_json(silent=True) or {}
    with telemetry.running("data.import.inspect") as op:
        picked = _picked(payload)
        proposal = import_proposal.inspect_paths(
            picked, node=(payload.get('node') or '').strip() or None,
            answers=payload.get('answers') or {},
            sample=(payload.get('sample') or '').strip() or None)
        op.set(format=importing.format_of(proposal))
    importing.unsupported(proposal)
    return jsonify(proposal.to_dict())


#: The largest smallest-level a preview reads (pixels a side): a file whose
#: pyramid stops above it has no preview, rather than a slow one.
_PREVIEW_MAX_SIDE = 4096


#: The files the local first view previews: the TIFF family -- OME-TIFF,
#: QPTIFF and the TIFF-based slides tifffile reads (SVS, NDPI, SCN, BIF) --
#: besides OME-Zarr folders.
_PREVIEW_TIFF_SUFFIXES = ('.tif', '.tiff', '.qptiff', '.svs', '.ndpi', '.scn', '.bif')


@app.route('/import/preview', methods=['GET'])
def import_preview():
    """The first channel of a local image at its smallest pyramid level, as an
    8-bit PNG windowed from its own values (0.5th to 99.8th percentile of the
    non-zero pixels; a brightfield slide in its own colours): what the home
    page shows the moment Load is pressed, while the import goes on
    (services/firstView.js). The TIFF family (`_PREVIEW_TIFF_SUFFIXES`; a
    slide whose smallest level is too large shows its thumbnail) and OME-Zarr
    stores -- a folder, named `.zarr` or not, or a web address, resolved as
    the import resolves one (bioformats2raw's series, SpatialData's image).
    204 for anything it does not read -- not one of those on this
    machine, a pyramid that stops large, samples it cannot window -- and the
    page then shows the import's own progress, as before. Reads the file's
    directories and one small plane: 0.1-0.5 s for a 106 GB slide, local or
    on a file share. Its headers name what the first view's channel list
    shows: `X-Plexora-Channels`, the URL-encoded JSON `{count, names}`
    (`_preview_channels`), and `X-Plexora-Bytes`, the file's size (a folder:
    none)."""
    import io

    from flask import Response

    raw = (request.args.get('path') or '').strip()
    if not raw:
        return Response(status=204)
    from plexora.telemetry.dataset import format_of_path

    began = time.monotonic()
    try:
        if '://' in raw or os.path.isdir(raw):
            # A folder, or a store at a web address (s3://, gs://, https://...,
            # read as the import reads it): an OME-Zarr image, or nothing.
            got = _zarr_preview(raw)
        elif raw.lower().endswith(_PREVIEW_TIFF_SUFFIXES) and os.path.isfile(raw):
            got = _tiff_preview(raw)
        else:
            got = None
    except Exception:  # noqa: BLE001 -- no preview; the import reports what is wrong
        logging.getLogger(__name__).debug("No preview of %s", raw, exc_info=True)
        got = None
        telemetry.run("data.import.preview", "failed", time.monotonic() - began,
                      format=format_of_path(raw))
    if got is None:
        return Response(status=204)
    telemetry.run("data.import.preview", "ok", time.monotonic() - began, same=raw,
                  format=format_of_path(raw))
    picture, channels, size = got
    from PIL import Image

    out = io.BytesIO()
    Image.fromarray(picture).save(out, format='PNG', compress_level=1)
    from urllib.parse import quote

    headers = {'Cache-Control': 'no-store',
               'X-Plexora-Channels': quote(json.dumps(channels, separators=(',', ':')))}
    if size:
        headers['X-Plexora-Bytes'] = str(size)
    return Response(out.getvalue(), mimetype='image/png', headers=headers)


def _windowed(plane):
    """A plane as 8 bits, windowed from its non-zero values' 0.5th to 99.8th percentile."""
    import numpy as np

    while plane.ndim > 2:
        plane = plane[0]
    values = plane[plane > 0]
    if values.size:
        low, high = np.percentile(values, [0.5, 99.8])
    else:
        low, high = 0.0, 1.0
    high = max(float(high), float(low) + 1.0)
    return np.clip((plane.astype(np.float32) - float(low)) * (255.0 / (high - float(low))),
                   0, 255).astype(np.uint8)


def _preview_series(tiff):
    """The series a TIFF's preview is of: a Leica SCN's largest image (its
    first is often the glass slide's macro), else `channel_series`."""
    import math

    from plexora.server.utils import tiff_series

    if getattr(tiff, 'is_scn', False) and len(tiff.series) > 1:
        return max(tiff.series, key=lambda series: math.prod(int(side) for side in series.shape))
    return tiff_series.channel_series(tiff)


def _tiff_preview(raw):
    """(picture, channels, size) of a TIFF-family file, or None."""
    import numpy as np
    import zarr

    from plexora.server.utils import tiff_region

    with tiff_region.opened(raw) as tiff:
        series = _preview_series(tiff)
        levels = list(getattr(series, 'levels', None) or [series])
        index = len(levels) - 1
        shape = tuple(int(side) for side in levels[index].shape)
        if len(shape) < 2:
            return None
        if max(shape[-2:] if len(shape) < 3 or shape[-1] not in (3, 4) else shape[:2]) > _PREVIEW_MAX_SIDE:
            # A slide whose pyramid stops large: its thumbnail, when it has one.
            thumbnail = next((s for s in tiff.series if str(getattr(s, 'name', '')).lower() == 'thumbnail'), None)
            if thumbnail is None:
                return None
            series, levels, index = thumbnail, [thumbnail], 0
            shape = tuple(int(side) for side in thumbnail.shape)
            if max(shape[:2]) > _PREVIEW_MAX_SIDE:
                return None
        channels = _preview_channels(tiff, shape)
        level = levels[index]
        array = zarr.open(series.aszarr(level=index) if len(levels) > 1 else series.aszarr(), mode='r')
        if len(shape) == 3 and shape[-1] in (3, 4) and str(level.dtype) == 'uint8':
            picture = np.asarray(array[..., :3])
        else:
            picture = _windowed(np.asarray(array[0] if len(shape) >= 3 else array[...]))
    return picture, channels, os.path.getsize(raw)


def _zarr_preview(raw):
    """(picture, channels, size) of an OME-Zarr store (a folder or a web
    address), or None: channel 0 of a small level, its names from the store's
    omero metadata."""
    import numpy as np

    from plexora.server.utils import ome_zarr

    if not ome_zarr.is_zarr_image_path(raw):
        return None
    image = ome_zarr.resolve_image_path(raw)
    pyramid = ome_zarr.open_image(image)
    # The smallest level at least _PREVIEW_ZARR_SIDE a side, else the largest
    # up to _PREVIEW_MAX_SIDE: a store's pyramid often goes down to a hundred
    # pixels (firstView.js chooses the same).
    index = len(pyramid) - 1
    while (index > 0 and max(pyramid[index].shape[-2:]) < _PREVIEW_ZARR_SIDE
           and max(pyramid[index - 1].shape[-2:]) <= _PREVIEW_MAX_SIDE):
        index -= 1
    level = pyramid[index]
    shape = tuple(int(side) for side in level.shape)
    if max(shape[-2:]) > _PREVIEW_MAX_SIDE:
        return None
    if 'z' in pyramid.axes:
        # A volume's middle plane, the one the viewer opens on (volume/model.py).
        depth = int(getattr(level, '_array', level).shape[list(pyramid.axes).index('z')])
        if depth > 1:
            level = ome_zarr.open_image(image, z=depth // 2)[index]
    picture = _windowed(np.asarray(level[0]))
    names = ome_zarr.channel_labels(image, shape[0]) or []
    return picture, {'count': shape[0], 'names': [str(name or '') for name in names[:_PREVIEW_MAX_NAMES]]}, 0


#: The side an OME-Zarr preview would rather have (`_zarr_preview`).
_PREVIEW_ZARR_SIDE = 512

#: The most channel names the preview's header carries (the page shows five).
_PREVIEW_MAX_NAMES = 64


def _preview_channels(tiff, shape):
    """`{count, names}` of a TIFF for the first view's channel list: the
    OME-XML's channel names and SizeC (a QPTIFF's biomarkers), else the planes
    of a (C, Y, X) level; for interleaved RGB one channel, no names and `rgb`
    (the frame shows the viewer's brightfield card)."""
    import re

    if len(shape) == 3 and shape[-1] in (3, 4):
        return {'count': 1, 'names': [], 'rgb': True}
    names, count = [], 0
    # The first page's description: opened() reads files without tifffile's
    # OME parsing, so `ome_metadata` is empty there.
    try:
        xml = tiff.pages.first.description or ''
    except Exception:  # noqa: BLE001 -- no description: no names
        xml = ''
    if 'openmicroscopy' in xml[:4096] or '<OME' in xml[:4096]:
        from html import unescape

        for tag in re.finditer(r'<(?:\w+:)?Channel\b[^>]*>', xml):
            if len(names) >= _PREVIEW_MAX_NAMES:
                break
            named = re.search(r'\bName="([^"]*)"', tag.group(0))
            names.append(unescape(named.group(1)).strip() if named else '')
        pixels = re.search(r'<(?:\w+:)?Pixels\b[^>]*>', xml)
        size_c = pixels and re.search(r'\bSizeC="(\d+)"', pixels.group(0))
        count = int(size_c.group(1)) if size_c else len(names)
    elif getattr(tiff, 'is_qpi', False) and len(shape) >= 3:
        # A QPTIFF names each channel in its own page's description (Akoya's
        # PerkinElmer-QPI XML): the biomarker where it says one, else the name.
        count = int(shape[0])
        for at in range(min(count, _PREVIEW_MAX_NAMES, len(tiff.pages))):
            text = getattr(tiff.pages[at], 'description', '') or ''
            found = (re.search(r'<Biomarker>([^<]*)</Biomarker>', text)
                     or re.search(r'<Name>([^<]*)</Name>', text))
            names.append(found.group(1).strip() if found else '')
    if not count:
        count = int(shape[0]) if len(shape) >= 3 else 1
    return {'count': count, 'names': names}


@app.route('/import/sample', methods=['POST'])
@_json_errors
def import_sample_route():
    """Register the sample these paths make, and say where to open it.

    `location`, optional: the id of one of the user's own locations
    (`/settings/locations`) to write the sample's record in, instead of where
    new projects go by default."""
    from plexora.server.models import import_sample as importer
    from plexora.server.models import library

    payload = request.get_json(silent=True) or {}
    try:
        saving_to = library.root_for_new_projects(payload.get('location'))
    except library.LocationError as exc:
        return jsonify(error=str(exc)), exc.status
    try:
        with paths.new_projects_in(saving_to):
            result = importer.import_sample(
                _picked(payload), answers=payload.get('answers') or {},
                name=(payload.get('name') or '').strip() or None,
                dataset=payload.get('dataset'),
                node=(payload.get('node') or '').strip() or None,
                replace=(payload.get('replace') or '').strip() or None,
                index=int(payload.get('index') or 0),
                key=(payload.get('key') or '').strip() or None,
                token=(payload.get('token') or '').strip() or None)
    except importer.NameTaken as exc:
        # 409 with a free name rather than renaming silently: somebody who
        # typed a name meant it, and quietly filing their import under
        # `melanoma_2` is how two copies of one slide happen.
        return jsonify(error=str(exc), suggestion=exc.suggestion), 409
    except (importer.ImportError_, ValueError) as exc:
        return jsonify(error=str(exc)), 400

    result['redirect'] = f"{_base_url()}/{result['name']}"
    return jsonify(result)


@app.route('/import/release', methods=['POST'])
@_json_errors
def import_release_route():
    """Picks the dialog let go of: stop a node serving what reading them shared.

    Sent when a row is removed and when the dialog closes. Only what
    inspection itself shared is released, and never a resource a project
    reads -- see `import_proposal.release_picks`.
    """
    from plexora.server.models import import_proposal

    payload = request.get_json(silent=True) or {}
    return jsonify(released=import_proposal.release_picks(_picked(payload)))


@app.route('/import/layers', methods=['POST'])
@_json_errors
def import_layers_route():
    """Add layers to a sample that already exists. "+ Add Layer"."""
    from plexora.server.models import import_sample as importer

    payload = request.get_json(silent=True) or {}
    sample = (payload.get('sample') or '').strip()
    if not sample:
        return jsonify(error="sample is required"), 400
    try:
        result = importer.add_layers(
            sample, _picked(payload), answers=payload.get('answers') or {},
            node=(payload.get('node') or '').strip() or None,
            token=(payload.get('token') or '').strip() or None)
    except (importer.ImportError_, ValueError) as exc:
        return jsonify(error=str(exc)), 400
    # A layer or a mask is a layer added; a cell table alone edits the project.
    telemetry.use("view.layer.add" if result.get("layers") or result.get("reload")
                  else "data.project.edit")
    return jsonify(result)


@app.route('/import/reclassify', methods=['POST'])
@_json_errors
def import_reclassify_route():
    """Read one of a sample's files as the other thing, in place: the mask as
    an image layer, or an image layer as the mask. See
    `import_sample.reclassify`."""
    from plexora.server.models import import_sample as importer

    payload = request.get_json(silent=True) or {}
    sample = (payload.get('sample') or '').strip()
    layer = (payload.get('layer') or '').strip()
    target = (payload.get('as') or '').strip()
    if not sample or not layer:
        return jsonify(error="sample and layer are required"), 400
    try:
        answer = importer.reclassify(sample, layer, target)
        telemetry.use("data.project.edit")
        return jsonify(answer)
    except (importer.ImportError_, ValueError) as exc:
        return jsonify(error=str(exc)), 400


# --------------------------------------------------------------------------
# What a sample is still preparing
# --------------------------------------------------------------------------

@app.route('/import/status')
def import_status():
    """Everything one sample is still building, as one document.

    Replaces two polls with one. The mask had `/get_segmentation_status` and a
    percentage-band vocabulary; the transcripts plugin had
    `/plugins/transcripts/status` and a different one, private to it and lost
    on a restart. A third modality would have been a third endpoint, and the
    viewer would have had to know which to ask before it knew what it had.

    `/get_segmentation_status` stays exactly as it is -- it is what an import
    page polls and what a node's own progress surface uses -- and this is not a
    rename of it: it is the composition, and `layer_jobs.status` is where the
    composing happens.
    """
    from plexora.server.models import layer_jobs

    # An import still inside its POST has no sample to ask about yet; the
    # dialog names it by the token it sent. See `layer_jobs.registering`.
    # `registration=`, not `token=`: that is the launch token the auth guard
    # reads from every request (plexora/__init__.py `require_auth_token`).
    token = (request.args.get('registration') or '').strip()
    if token:
        return jsonify(layer_jobs.registration(token)
                       or {"layers": {}, "pending": False})
    sample = (request.args.get('sample') or '').strip()
    if not sample:
        return jsonify(layers={}, pending=False), 400
    return jsonify(layer_jobs.status(sample))


# --------------------------------------------------------------------------
# Inspecting a data file before it is imported
# --------------------------------------------------------------------------

@app.route('/inspect_data', methods=['POST'])
def inspect_data():
    """What the upload form needs to know about the path the user just typed.

    Called as the Data field changes, and again once a table inside a
    multi-table store has been picked. Answers three questions at once -- is
    this readable, what format is it, and is there anything about it that
    cannot be worked out -- so the form reveals a table, matrix or subset
    picker only when the file genuinely forces the choice. One request rather
    than one per format is what lets the page have a single Data input.

    `table` names which table inside a .zarr store to look at. It is what makes
    the second call possible: everything after the table choice -- which matrix
    holds the intensities, whether the table spans several images -- is a
    question ABOUT a table, and a store with several has no answer to any of it
    until one is named.
    """
    payload = request.get_json(silent=True) or {}
    chosen_table = (payload.get('table') or '').strip() or None

    # A node address in the field: the same questions, answered by the node,
    # which is the only process that can open the file. Handled before
    # `_resolved`, which would otherwise turn the locator into a path that
    # exists nowhere and report an unreadable file -- a red border that then
    # BLOCKS the form from submitting a perfectly serveable table.
    try:
        located = _node_locator(payload.get('path'))
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 200
    if located:
        return _inspect_on_node(located, chosen_table)

    raw = trim_filepath_quotes(payload.get('path'))
    path = (remote_store.canonical_url(raw) if is_remote_locator(raw)
            else _resolved(payload.get('path')))
    if not path:
        return jsonify(ok=False, error="No path given"), 400

    try:
        data_type = detect_data_type(path)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 200

    result = {"ok": True, "data_type": data_type, "tables": [], "ambiguous": [],
              "layers": []}

    if is_flat_table(data_type):
        # One table, whose columns get confirmed on the classification screen.
        # The one thing to ask: which image's rows, when it holds several.
        several = table_tidy.images_in(path, data_type)
        if several:
            entry = {"column": several["column"], "values": several["values"]}
            suggested = subset_match(several["values"], _project_image_names(payload.get('datasource')))
            result["ambiguous"] = [{**entry, "suggested": suggested} if suggested else entry]
        return jsonify(result)

    if data_type == "spatialdata":
        try:
            tables = list_spatialdata_tables(path)
        except Exception as exc:  # a malformed store, not a bug
            return jsonify(ok=False, error=f"Could not read the store: {exc}"), 200
        if not tables:
            return jsonify(ok=False, error="This .zarr store holds no tables."), 200
        result["tables"] = tables
        names = [t["name"] for t in tables]
        if chosen_table in names:
            table = chosen_table
        elif len(tables) > 1:
            # Nothing else is answerable yet. The form asks again with the
            # table once the user picks one -- which it must, because
            # otherwise the matrix and subset questions are never put, and an
            # import that should have asked "raw counts or log values?"
            # silently reads X.
            return jsonify(result)
        else:
            table = names[0]
    else:
        table = None

    try:
        inspection = _inspect(path, data_type, table)
    except Exception as exc:
        return jsonify(ok=False, error=f"Could not read the file: {exc}"), 200

    proposal = data_inspection.propose_read_spec(inspection)
    result["table"] = table
    # A file with extra expression matrices does not say which one holds the
    # values to threshold on -- raw counts and a log-transformed copy live side
    # by side, and picking X for the user silently decides what every marker
    # histogram in the app is a histogram of.
    result["layers"] = list(inspection.get("layers") or [])
    result["ambiguous"] = _ambiguous_view(inspection, proposal,
                                          payload.get('datasource'))
    # Where each cell is: the detected read spec, or {} -- and then what the
    # field offers to pick the X and Y from, rather than an import that fails
    # in the adapter for want of a name nothing in the file uses.
    result["coordinates"] = dict(proposal.get("coordinates") or {})
    result["obs_columns"] = [str(c["name"]) for c in inspection.get("obs_columns") or ()
                             if c.get("name")]
    result["obsm"] = [dict(e) for e in inspection.get("obsm") or ()
                      if isinstance(e, dict) and _two_axes(e)]
    return jsonify(result)


def _two_axes(entry) -> bool:
    """Whether an obsm array could hold both axes: two columns or more, or a
    shape nobody recorded (which the adapter still checks on read)."""
    shape = entry.get("shape")
    if not isinstance(shape, (list, tuple)) or len(shape) < 2:
        return shape is None
    try:
        return int(shape[1]) >= 2
    except (TypeError, ValueError):
        return True


def _ambiguous_view(inspection, proposal, datasource=None):
    """The subset picker's columns and values -- and, for a project whose
    image is known, the value that names it (`suggested`), which the picker
    preselects: twenty identifiers and "Choose an image…" was a lookup the
    user had to do by hand every time, for an answer the file name gave."""
    columns = inspection.get("obs_columns") or []
    names = _project_image_names(datasource)
    view = []
    for column in proposal.get("ambiguous") or []:
        values = next((c.get("values") or [] for c in columns
                       if c.get("name") == column), [])
        entry = {"column": column, "values": values}
        if names and values:
            from plexora.server.models.import_proposal import subset_match

            entry["suggested"] = subset_match(values, names)
        view.append(entry)
    return view


def _project_image_names(datasource):
    """What a project's image is called, every way it says so, or []."""
    if not datasource:
        return []
    from plexora.server.models.import_proposal import _image_names

    project = Project.find(str(datasource))
    if project is None:
        return []
    return _image_names(project.image.src, project.name)


def _inspect_on_node(located, chosen_table):
    """`/inspect_data`, when the file lives on a data node.

    The node's /inspect endpoint produces the same document the local
    inspection does, so this is a reshaping rather than a second
    implementation: the form's table, matrix and subset questions appear for a
    remote file exactly when they would for a local one.
    """
    from plexora import nodes as node_api

    node, resource_id = located
    try:
        document = node_api.inspect_table(node, resource_id, table=chosen_table)
    except KeyError:
        return jsonify(ok=False, error=f"No data node named {node!r} is "
                       f"registered here."), 200
    except Exception as exc:
        return jsonify(ok=False, error=f"The node {node!r} could not inspect "
                       f"{resource_id!r}: {exc}"), 200

    result = {"ok": True, "data_type": document.get("data_type"),
              "tables": list(document.get("tables") or []), "ambiguous": [],
              "layers": []}
    if "proposed" not in document:
        # A multi-table store with no table chosen yet: the form shows the
        # picker and asks again, exactly as for a local store.
        return jsonify(result)
    result["table"] = document.get("table")
    result["layers"] = list(document.get("layers") or [])
    result["ambiguous"] = ([{"column": document["images"]["column"], "values": document["images"]["values"]}]
                           if document.get("images") else _ambiguous_view(document, document["proposed"]))
    return jsonify(result)


@app.route('/list_spatialdata_tables', methods=['POST'])
def list_spatialdata_tables_route():
    """The tables inside a .zarr store, for the picker that appears when there
    is more than one."""
    payload = request.get_json(silent=True) or {}
    raw = trim_filepath_quotes(payload.get('path'))
    if is_remote_locator(raw):
        try:
            return jsonify(ok=True, tables=list_spatialdata_tables(
                remote_store.canonical_url(raw)))
        except Exception as exc:
            return jsonify(ok=False, error=str(exc)), 200
    path = _resolved(payload.get('path'))
    if not path or not path.is_dir():
        return jsonify(ok=False, error="Not a .zarr store"), 200
    try:
        return jsonify(ok=True, tables=list_spatialdata_tables(path))
    except Exception as exc:
        return jsonify(ok=False, error=str(exc)), 200


def _inspect(path, data_type, table=None):
    if is_flat_table(data_type):
        return data_inspection.inspect_flat_table(path, data_type)
    if data_type == "spatialdata":
        return data_inspection.inspect_spatialdata_table(path, table)
    return data_inspection.inspect_anndata(path)


# --------------------------------------------------------------------------
# Import
# --------------------------------------------------------------------------

def _features_layer(value):
    """Which matrix the marker intensities come from, as the requirements modal
    and the edit page send it -- never the import form, which does not ask.

    `"X"` is the main matrix and `"layer:<name>"` names one of `adata.layers`.
    Prefixed rather than sent bare so that a layer called "X" -- which anndata
    permits -- cannot be confused with the main matrix. Returns the layer name,
    or None for X and for a caller that did not name one.
    """
    value = (value or "").strip()
    return value.split(":", 1)[1] or None if value.startswith("layer:") else None


def _dataset_request(form):
    """`(dataset_id, new_name)` from the import form, checked before anything
    is registered.

    Checked early on purpose. The project is filed *after* it exists -- a
    dataset can only hold projects that do -- and by then the import has
    already written config.json and copied nothing back. A dataset id that has
    since been deleted, or a name that collides, would have to be reported
    against a project that is already registered, which leaves the user with
    the thing they asked for filed somewhere they did not ask for and an error
    page saying so. So the id is resolved here, where refusing still costs
    nothing but the form.

    Raises ValueError with something worth showing the user.
    """
    dataset_id = (form.get("dataset") or "").strip()
    new_name = (form.get("dataset_new") or "").strip()
    if new_name:
        # A name that is already taken is not an error: the picker offers
        # "New dataset..." to somebody who could not find the folder they
        # wanted, and two people typing the same cohort name mean the same
        # folder. Resolving it here is what keeps `create` below from
        # refusing on a duplicate.
        existing = datasets.find_by_name(new_name, known=get_config_names())
        return (existing.id, "") if existing else ("", new_name)
    if dataset_id and datasets.find(dataset_id, known=get_config_names()) is None:
        raise ValueError(
            "That dataset no longer exists. Choose another, or none.")
    return dataset_id, ""


def _file_under(name, dataset_id, new_name):
    """Put a freshly registered project in its dataset, if one was asked for.

    Never raises. Every caller is past the point of no return -- the project
    is registered and the response is a redirect into it -- so a dataset that
    vanished between the check above and here costs the filing and not the
    import. The project lands at the top level, where it is one drag from
    where it should be.
    """
    if not dataset_id and not new_name:
        return
    try:
        if new_name:
            datasets.create(new_name, projects=[name],
                            known=get_config_names())
        else:
            datasets.assign([name], dataset_id, known=get_config_names())
    except (datasets.DatasetError, OSError):
        pass


def _node_locator(value):
    """`(node, resource)` when this field names a data node, else None.

    Tested before anything treats the value as a path, because
    `Path("node://hpc/slide")` is a perfectly valid relative path that exists
    nowhere -- so the "provide a valid path" refusal would be the answer to a
    question the user did not ask.
    """
    from plexora.server.providers.base import NODE_SCHEME

    text = trim_filepath_quotes(value or "").strip()
    if not text.startswith(NODE_SCHEME):
        return None
    rest = text[len(NODE_SCHEME):].strip("/")
    node, _, resource = rest.partition("/")
    if not node or not resource:
        raise ValueError(
            f"{text!r} is not a data node address. Write it as "
            f"node://<node>/<resource>.")
    return node, resource


#: Flat pictures. Not a pyramid, no channels, no tiles -- the same thing quick
#: view calls `rgb`, and the only image kind anything routes by EXTENSION.
#: Everything else is decided by reading the file.
_FLAT_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")


def attach_segmentation(name, mask_path, mode=None, transform=None):
    """Point a project at a segmentation mask and start its conversion.

    Shared by import, the edit page and the requirements modal, because a mask
    arrives by all three routes and the work is identical: fingerprint the
    source, record it, then let the background job derive the pyramid and patch
    the project when it lands.

    `mask_path` may name a data node instead (`node://<node>/<resource>`), and
    the dispatch is here rather than in each caller for the same reason the
    rest of this function is shared: all three surfaces offer the same field,
    and a mask that could only be moved onto a node from one of them would be a
    mask the other two silently deleted.
    """
    from plexora import nodes as node_api
    from plexora.server.utils import segmentation_pyramid

    located = _node_locator(mask_path)
    if located:
        updated = node_api.attach_segmentation(name, node=located[0],
                                               resource_id=located[1])
        return Project.find(name) if table_tidy.match_mask(name) else updated
    # Before anything is recorded: a JPEG or a slide recorded as the mask
    # fails later, inside the conversion job, with a reader's error about a
    # file it was never going to understand.
    refusal = mask_path and segmentation_pyramid.mask_format_refusal(mask_path)
    if refusal:
        raise ValueError(refusal)

    project = Project.find(name)
    if project is not None and project.resource("segmentation") is not None:
        # Coming home from a node -- or being cleared while on one. The binding
        # goes first, or the project would keep reading the mask from a machine
        # its own record no longer names.
        node_api.detach(name, "segmentation", path=mask_path)

    dataset_dir = paths.derived_root(name)
    dataset_dir.mkdir(parents=True, exist_ok=True)
    if mask_path and is_remote_locator(mask_path):
        # Kept a string: a label image at a web address is converted into this
        # project through the chunk cache, and `Path` would mangle it.
        mask_source = remote_store.canonical_url(mask_path)
    else:
        mask_source = Path(mask_path) if mask_path else None
    fields, pending = _segmentation_config_fields(
        mask_source, dataset_dir,
        segmentation_async=bool(mask_path), segmentation_mode=mode,
    )
    if transform is not None and mask_path:
        # Polygons in a frame of their own (a Visium HD run's full-res
        # pixels): recorded with the mask, and read by the job that draws it.
        fields["segmentationTransform"] = [float(v) for v in transform]

    def _apply(project):
        # The viewer expects the mask layer first in imageData -- shared with
        # the node path, which has to keep the same promise.
        return project.patch(
            image=replace(project.image, channels=tuple(_with_area_channel(
                name, project.image.channels, mask_path))),
            segmentation=_segmentation_spec(fields),
        )

    updated = Project.mutate(name, _apply)
    if not pending:
        # A finished job's record is what `/get_segmentation_status` answers
        # from first; left behind, it would hand the viewer a mask this project
        # no longer has: the one just taken off, or -- for a mask at a web
        # address, read in place or converted once the sample is opened, so no
        # job starts here to replace the record -- an earlier project's of the
        # same name. A running one finds itself stale and stops writing.
        record = data_model._segmentation_jobs.get(name)
        if record is not None and record.get("status") != "pending":
            data_model._segmentation_jobs.pop(name, None)
    if updated is not None and pending:
        data_model.start_segmentation_job(
            name, pending, dataset_dir, fields["segmentationMode"]
        )
    if mask_path and table_tidy.match_mask(name):
        # The table was here first, and its cells now have this mask's labels.
        updated = Project.find(name)
    return updated


def refuse_before_applying(data_path_str=None, mask_path=None):
    """The refusals `replace_project_data` and `attach_segmentation` make,
    made before either of them changes anything.

    The edit page and the requirements modal post a data file and a mask
    together and say "nothing was saved" when one is refused. Applied one
    after the other, the first was already recorded -- a table copied into the
    project, a mask's conversion started -- by the time the second said no.
    Raises ValueError with the same message the apply would have.
    """
    from plexora.server.utils import segmentation_pyramid

    if (data_path_str and not _node_locator(data_path_str)
            and not is_remote_locator(data_path_str)):
        source = Path(data_path_str).expanduser()
        if not source.exists():
            raise ValueError(f"No such data file: {source}")
    if mask_path and not _node_locator(mask_path):
        refusal = segmentation_pyramid.mask_format_refusal(mask_path)
        if refusal:
            raise ValueError(refusal)


def replace_project_data(name, data_path_str, payload=None, spatial=None):
    """Attach a feature table to a project, or swap the one it has.

    Used by the edit page and by the requirements modal, so a project that
    started as an image only becomes a full one by the same route an existing
    project changes its data file by. Re-detects the format rather than
    assuming the new file matches the old: swapping a CSV for an .h5ad is an
    ordinary thing to want, and it is what the old edit path silently
    corrupted.

    Roles that still name a real column survive the swap; the rest are cleared,
    because a role pointing at a column that no longer exists is worse than an
    unanswered one -- whatever needs it will ask again.

    @param spatial - `{"pixel_size", "root"}` when this table came out of a
        spatial run, which is the only case where the file as shipped is not
        readable as it stands. See `server/utils/xenium_cells.py`.
    """
    payload = payload or {}
    project = Project.find(name)
    if project is None:
        raise ValueError(f"Unknown project: {name!r}")
    table = (payload.get("table") or "").strip() or None

    if not data_path_str:
        # Clearing the data file. The image and mask stay; every table-derived
        # fact goes, since none of it describes anything any more -- the
        # binding included, or the project would keep reading through a node
        # for a table it no longer has.
        return Project.mutate(
            name, lambda p: p.patch(dataset=None)
                             .with_resource("table", None)
                             .forget_table_answers())

    located = _node_locator(data_path_str)
    if located:
        # The table is on a data node. Delegated rather than reimplemented:
        # `nodes.attach_table` has the node run the same inspection this
        # function runs locally, and records the binding alongside the spec, so
        # a table swapped in here comes out shaped like one attached anywhere
        # else. `reinspect` because this field means "read that other file",
        # not "the same table moved" -- reusing a CSV's spec to read an .h5ad
        # is exactly the silent corruption this function exists to prevent.
        from plexora import nodes as node_api

        # The answers are forgotten on the project handed over, not saved
        # first: `attach_table` saves only once the node has loaded the new
        # file, so a node that refuses leaves the old table WITH its answers
        # (audit sc-import-8).
        return node_api.attach_table(
            project.forget_table_answers(), node=located[0], resource_id=located[1], table=table,
            subset_column=(payload.get("subset_column") or "").strip() or None,
            subset_value=(payload.get("subset_value") or "").strip() or None,
            measure=payload.get("measure"), reinspect=True)

    if _is_copied_table(data_path_str):
        # A CSV on a files-only server or in a bucket: nothing streams one, so
        # it is brought across once, staged as an upload is, and from there it
        # is an ordinary local table -- copied into the project, the staged
        # copy dropped (`_copy_into_project`).
        data_path_str = str(_fetch_copied_table(data_path_str))

    if is_remote_locator(data_path_str):
        # A table at a web address: read where it is, through the chunk cache.
        # Only zarr is read from the web, so none of the local-file steps below
        # (10x conversion, copying a flat table in) can apply.
        source = remote_store.canonical_url(data_path_str)
        tenx = None
    else:
        source = Path(data_path_str).expanduser()
        if not source.exists():
            raise ValueError(f"No such data file: {source}")
        tenx = _tenx_context(name, source, spatial)
        if tenx is not None:
            source = tenx["converted"]
    data_type = detect_data_type(source)

    subset_column = (payload.get("subset_column") or "").strip() or None
    # Where each cell is, when the person said: the data field's X/Y picker,
    # shown for a file that names nothing like a position.
    given_coordinates = payload.get("coordinates") or None
    if given_coordinates is not None and not isinstance(given_coordinates, dict):
        raise ValueError("coordinates must be an object.")
    # The same relaxation `_register_anndata` makes, and for the same reason:
    # this is the route the edit page and the requirements modal post through,
    # so answering the table question later is re-posting this path WITH a
    # table. Recorded unresolved, the project keeps the path and stays
    # openable as an image.
    deferred = deferred_spec(
        source, data_type, table=table, subset_by=subset_column,
        subset_value=(payload.get("subset_value") or "").strip() or None,
        coordinates_given=bool(given_coordinates) or tenx is not None)
    if deferred is not None:
        return Project.mutate(
            name, lambda p: p.forget_table_answers()
                             .with_resource("table", None)
                             .patch(dataset=deferred))

    if data_type == "spatialdata" and not table:
        table = list_spatialdata_tables(source)[0]["name"]

    flat = is_flat_table(data_type)
    derived, tidied = {}, None
    if flat:
        # Copied and corrected BEFORE inspection, not after. The header the
        # roles are predicted from has to be the header the adapter will
        # actually read -- a `cell_index` added afterwards is a column no role
        # can name, which is how the Xenium cell id stayed a string.
        original = source
        try:
            stat = original.stat()
        except OSError:
            stat = None
        subset = ({"column": subset_column, "value": (payload.get("subset_value") or "").strip()}
                  if subset_column else None)
        # Another tool's table, or a study's of many images, is written into
        # the project the way Plexora reads one (table_tidy); a run's own
        # table is corrected below, and any other is copied as it is.
        tidied = None if spatial else table_tidy.prepare(
            source, paths.project_state_dir(name), data_type, image=name,
            pixel_size=(pixel_scale.pixel_size(project) or {}).get("value"), subset=subset,
            measure=payload.get("measure"), channels=lambda: project.channel_names,
            keep=project.dataset.src if project.dataset is not None else None)
        if tidied is not None:
            source, data_type, derived = tidied["path"], tidied["data_type"], dict(tidied["derived"])
            _forget_upload(original)
        elif spatial or not _picked_on_the_website(source):
            # Never over the copy the record names now: this table has not
            # been read yet, and a swap refused below, or by the reload after
            # it, leaves that record -- and those bytes -- in force.
            source = _copy_into_project(
                name, source,
                keep=project.dataset.src if project.dataset is not None else None)
        copied = source != original and Path(source).resolve() != original.resolve()
        try:
            if spatial:
                from plexora.server.utils import xenium_cells

                record = xenium_cells.normalise_cells_table(
                    source, pixel_size=spatial.get("pixel_size"),
                    root=spatial.get("root"))
                derived = dict(record) if record else {}
            inspection = _inspect(source, data_type, table)
            if tidied is not None:
                inspection = table_tidy.as_tidied(inspection, tidied)
        except BaseException:
            if copied:
                # A copy nothing names, of a table that was refused.
                try:
                    source.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        if stat is not None and (derived
                                 or (copied and source.name != original.name)):
            # The copy was rewritten, or copied beside the record's own file
            # of that name, so its name, size and mtime no longer match the
            # run's file, which is how "+ Add Layer" recognises a table this
            # sample already has (`import_proposal._scoped_sample`). Without
            # this the run's raw table is offered again and copied over this
            # one.
            derived["copied_from"] = {
                "src": str(original), "name": original.name,
                "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    else:
        inspection = _inspect(source, data_type, table)
    # Both branches produce markers/metadata/roles: inspect_flat_table
    # classifies the header directly, propose_read_spec folds
    # classify_from_inspection into the read spec. Read the classification off
    # `proposal` in both -- the raw AnnData inspection has var_names/obs_columns
    # and no such keys.
    proposal = (inspection if flat
                else data_inspection.propose_read_spec(inspection))

    if flat:
        spec_kwargs = {"coordinates": {}, "features": {}, "obs_id_field": None,
                       "obs_columns": (), "layers": ()}
    else:
        layer = _features_layer(payload.get("features_layer"))
        if layer and layer not in (inspection.get("layers") or []):
            source_name = (remote_store.url_name(source) if is_remote_locator(source)
                           else source.name)
            raise ValueError(f"{source_name} has no layer named {layer!r}.")
        coordinates = dict(proposal["coordinates"] or {})
        if given_coordinates:
            # Validated against what the file carries, by the same rule the
            # edit page's coordinate picker answers through.
            from plexora.server.models.project import _with_coordinate_spec

            coordinates = dict(_with_coordinate_spec(
                DataSpec(type=data_type, src=str(source),
                         obs_columns=tuple(str(c["name"]) for c in
                                           (inspection.get("obs_columns") or ())
                                           if c.get("name")),
                         obsm=tuple(e for e in (inspection.get("obsm") or ())
                                    if isinstance(e, dict))),
                given_coordinates).coordinates)
        if tenx is not None:
            # Space Ranger states positions in the FULL-RES microscope image;
            # the sample is drawn in whichever picture is the reference, which
            # for a run imported with its own hires PNG is a fraction of it.
            coordinates = {"source": "obsm", "obsm_key": "spatial",
                           "scale": tenx["scale"]}
        spec_kwargs = {
            "coordinates": coordinates,
            "features": ({"source": "layer", "layer": layer} if layer
                         else proposal["features"]),
            # Segmented cells are keyed by the integer their polygons are
            # labelled with, so a cell's row and its outline in the mask are
            # the same id without a lookup table.
            "obs_id_field": tenx["obs_id_field"] if tenx else None,
            "subset": ({"column": subset_column,
                        "value": (payload.get("subset_value") or "").strip()}
                       if subset_column else {}),
            # The file's own annotation columns, which is what the role
            # questions are asked about for these formats -- unlike `metadata`
            # below, which is what the adapter's table ends up holding.
            "obs_columns": tuple(
                str(c["name"]) for c in (inspection.get("obs_columns") or ())
                if c.get("name")
            ),
            "layers": tuple(str(name) for name in (inspection.get("layers") or ())),
            # The file's obsm arrays, so the coordinate question has something
            # to offer after the fact. Recorded from the one pass that already
            # knows -- `described_spec` does the same for the programmatic API,
            # and this path used to be the one that did not, which left the
            # edit page's coordinate picker with nothing but the detected key.
            "obsm": tuple(entry for entry in (inspection.get("obsm") or ())
                          if isinstance(entry, dict)),
        }

    known = set(proposal["markers"]) | set(proposal["metadata"])
    if not flat:
        # The adapter synthesizes these regardless of what the file calls them.
        known |= {"id", "X", "Y"}

    def _apply(current):
        # An AnnData's `id`, `X` and `Y` are the adapter's own synthesized
        # columns, not answers about the file -- carried into a flat table
        # they would name whatever of its columns happens to share the name,
        # which is how a CSV's own `id` became its cell id.
        synthesized = ({"id", "X", "Y"} if flat and current.columns_are_structural
                       else set())
        kept = {role: column for role, column in current.roles.to_dict().items()
                if column in known and column not in synthesized}
        if tidied is not None and tidied["roles"] is not None:
            # The old table's roles may name columns the copy kept beside its own (positions in microns).
            kept = {role: column for role, column in kept.items() if not tidied["roles"].get(role)}
        roles = ColumnRoles(**{**proposal["roles"], **kept})
        if not flat:
            roles = replace(roles, x="X", y="Y",
                            cell_id=(tenx or {}).get("obs_id_field") or "id")
        if derived.get("cell_index_from"):
            # The numeric id the normaliser added. Set rather than predicted:
            # the header still carries the vendor's string `cell_id`, and
            # every name-based heuristic picks that one -- which is the value
            # that cannot be packed into a centroid record.
            from plexora.server.utils.xenium_cells import INDEX_COLUMN

            roles = replace(roles, cell_id=INDEX_COLUMN)
        # Whatever the user confirmed about the old table described columns
        # that may not exist in this one, so those answers are dropped and the
        # fresh predictions go back in front of them. The mask and the cell
        # layer are unaffected -- neither is a fact about the table.
        current = current.forget_table_answers()
        # The file is on this machine now, so any node binding it had is a
        # stale instruction to read it somewhere else.
        current = current.with_resource("table", None)
        return current.patch(dataset=DataSpec(
            type=data_type,
            src=str(source),
            table=table,
            roles=roles,
            columns=ColumnGroups(markers=tuple(proposal["markers"]),
                                 metadata=tuple(proposal["metadata"])),
            derived=derived,
            **spec_kwargs,
        ))

    updated = Project.mutate(name, _apply)
    if flat and table_tidy.match_mask(name):
        updated = Project.find(name)
    return updated


def _tenx_context(name, source, spatial):
    """A 10x feature-barcode matrix, converted into the project. Or None.

    `filtered_feature_bc_matrix.h5` is barcode-major and every question a
    viewer asks of it is per gene, so it is rewritten once, gene-major, as an
    ordinary `.h5ad` in the project's derived directory -- and the project
    reads THAT, as the AnnData it is. See `server/utils/tenx_matrix.py`.
    Reconverted only when the source changes.

    None, before the file is so much as opened, on a licence without
    `transcriptomics:visium`: a 10x matrix is how a Visium run's table arrives,
    and the modality is Pro. The table then reads as whatever else it is --
    for a 10x `.h5`, nothing -- which is what the importer already said by not
    detecting the run (`import_proposal._licensed`).

    @returns `{"converted", "scale", "obs_id_field"}`
    """
    from plexora.server.models import import_proposal
    from plexora.server.utils import tenx_matrix

    if not import_proposal._licensed(import_proposal.VISIUM_ENTITLEMENT):
        return None
    if not tenx_matrix.is_tenx_matrix(source):
        return None
    layout = tenx_matrix.layout_for(source)
    target = (paths.derived_root(name) / "tenx"
              / f"{source.parent.name}_{source.stem}.h5ad")
    from plexora.server.models import layer_jobs

    logging.getLogger(__name__).info("Converting %s for %s (one-time)", source.name, name)
    labels = {"positions": "Reading positions",
              "converting": "Converting the 10x matrix (one-time)"}
    tenx_matrix.ensure_converted(
        layout, target, progress=layer_jobs.registration_progress,
        stage=lambda key: layer_jobs.registration_progress(
            0, 1, labels.get(key)))
    scale = float((spatial or {}).get("frame_scale") or 1.0)
    return {"converted": target, "scale": scale,
            "obs_id_field": "cell_id" if layout.kind == "cells" else None}


def _is_copied_table(value) -> bool:
    """A delimited table at a web address, which is copied here to be read."""
    from plexora.server.models.import_proposal import SFTP_TABLE_SUFFIXES

    text = str(value or "").strip().strip("'\"").strip()
    if not is_remote_locator(text):
        return False
    url = remote_store.canonical_url(text)
    return (remote_store.url_name(url).lower().endswith(SFTP_TABLE_SUFFIXES)
            and not remote_store._has_zarr_segment(url))


def _fetch_copied_table(url):
    """The table at a web address, downloaded into the uploads area."""
    from plexora.server.models import layer_jobs
    from plexora.server.utils import sftp

    _sweep_uploads()
    url = remote_store.canonical_url(url)
    name = remote_store.url_name(url)
    staged = _uploads_root() / uuid.uuid4().hex

    def progress(done, total):
        # A bucket's cell table can be a gigabyte: the megabytes say the copy
        # is moving between one percent and the next.
        layer_jobs.registration_progress(
            done, total, f"Copying {name} to this computer, "
                         f"{done / 1e6:,.0f} of {total / 1e6:,.0f} MB")

    fetch = sftp.download if url.startswith(f"{sftp.SCHEME}://") else remote_store.download
    try:
        copied = fetch(url, staged / name, progress=progress)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    layer_jobs.registration_progress(0, 0, "Reading the table")
    return copied


def _picked_on_the_website(path) -> bool:
    """A table the user picked on the website, referenced where the page
    mounted it rather than copied: a project's folder there is the browser's
    storage, held in memory while the page is open, and the page remembers
    the pick itself (services/pickedFiles.js)."""
    return os.environ.get("PLEXORA_BACKEND") == "browser" and str(path).startswith("/picked/")


def _copy_into_project(name, table_path, keep=None):
    """A quantification table is small next to the image, and a project that
    keeps working after the user tidies their downloads folder is worth the
    disk. AnnData and SpatialData are referenced in place -- those are not
    small.

    A Xenium run's `cells.parquet` is a few megabytes beside five gigabytes of
    morphology, so the same rule holds for it: the copy is what the ROI
    plugin's region columns get written into, and writing those back into the
    vendor's own output directory is not something to do behind the user.

    `keep`: the copy the project's record names now, which is never written
    over. Every MCMICRO run calls its table `cells.csv`, so a new one of that
    name goes beside it (`cells-2.csv`), and the one after that back to
    `cells.csv`, which nothing names by then."""
    dataset_dir = paths.project_state_dir(name)
    dataset_dir.mkdir(parents=True, exist_ok=True)
    local = dataset_dir / table_path.name
    if table_path.resolve() == local.resolve():
        return local
    try:
        named = bool(keep) and local.exists() and local.samefile(keep)
    except (OSError, ValueError):
        named = False
    if named:
        stem, dot, rest = table_path.name.partition(".")
        local = dataset_dir / f"{stem}-2{dot}{rest}"
        if local.resolve() == table_path.resolve():
            return local
    shutil.copy2(table_path, local)
    _forget_upload(table_path)
    return local


# --------------------------------------------------------------------------
# A CSV handed over by the browser
#
# The one thing a browser CAN do that a path cannot: send the bytes. It is
# offered for a flat quantification table and for nothing else, and the reason
# is the line above -- a flat table is copied into the project directory
# anyway, so uploading one costs a copy that was always going to happen, and
# the result outlives the session that produced it. An .h5ad or a .zarr store
# is referenced in place and is routinely tens of gigabytes; uploading one
# would be moving the very data this whole design exists to leave where it is.
#
# It is also the ONLY way to name a local file when there is no data node on
# the user's machine -- a session started by hand over ssh, or through an Open
# OnDemand portal. Those sessions can still bring their cell table.
# --------------------------------------------------------------------------

#: What the upload accepts: the FLAT table formats, for the reason in the block
#: above -- those are the ones copied into the project anyway. Extensions
#: rather than sniffing, because this is a staging step: `detect_data_type`
#: reads the file afterwards and is the thing that actually decides what it is.
#: Kept in step with `dataLocation.js`, which greys the Upload option out for
#: anything else before the request is made.
UPLOAD_SUFFIXES = (".csv", ".tsv", ".txt", ".parquet")

#: A ceiling, not a target. A quantification table for a whole slide is tens of
#: megabytes; something a hundred times that is not a CSV somebody meant to
#: send through a browser, and refusing it early beats filling a scratch disk.
UPLOAD_MAX_BYTES = 512 * 1024 * 1024

#: What multipart framing adds around the file itself: the boundaries and the
#: part headers. Generous, so a file just under the limit is never refused for
#: its envelope.
UPLOAD_MULTIPART_SLACK = 1024 * 1024


def _too_large(what):
    return jsonify(
        ok=False,
        error=f"{what} is larger than this server accepts through a "
              f"browser. Put it somewhere the server can read, or connect "
              f"this computer as a data node.",
    ), 400

#: How long a staged file survives if nothing imports it. Long enough that a
#: user who uploads and then goes to find their image still has it; short
#: enough that an abandoned import does not sit on the disk for a week.
UPLOAD_KEEP_SECONDS = 24 * 60 * 60


def _uploads_root():
    return paths.data_root() / "uploads"


@app.route('/upload_data_file', methods=['POST'])
def upload_data_file():
    """Stage a flat table the browser sent, and answer with a path on this
    machine.

    A path, deliberately: from here the file is an ordinary local file and
    every import route treats it as one, so nothing downstream learns that a
    browser was involved.
    """
    # Bounded BEFORE request.files is touched: reading it parses the whole
    # multipart body into a temporary file, so a check after that is a check
    # on a disk that has already been filled. The declared length turns an
    # honest oversized upload away at once; the per-request cap stops one
    # whose length was not declared (chunked) at the cap while it streams.
    limit = UPLOAD_MAX_BYTES + UPLOAD_MULTIPART_SLACK
    if (request.content_length or 0) > limit:
        return _too_large("The file")
    request.max_content_length = limit
    try:
        upload = request.files.get('file')
    except RequestEntityTooLarge:
        return _too_large("The file")
    if upload is None or not (upload.filename or '').strip():
        return jsonify(ok=False, error="No file was sent."), 400

    filename = Path(upload.filename).name
    if not filename.lower().endswith(UPLOAD_SUFFIXES):
        return jsonify(
            ok=False,
            error=f"Only {', '.join(UPLOAD_SUFFIXES)} can be sent from your "
                  f"computer this way. AnnData and SpatialData are read where "
                  f"they lie -- name a path on the server, or connect this "
                  f"computer as a data node.",
        ), 400

    _sweep_uploads()
    staged = _uploads_root() / uuid.uuid4().hex
    staged.mkdir(parents=True, exist_ok=True)
    target = staged / filename
    try:
        upload.save(target)
    except OSError as exc:
        shutil.rmtree(staged, ignore_errors=True)
        return jsonify(ok=False, error=f"Could not save the file: {exc}"), 500

    if target.stat().st_size > UPLOAD_MAX_BYTES:
        # Checked after the write rather than from Content-Length: a length
        # header is the client's claim about the body, and this is the only
        # number that is a fact.
        shutil.rmtree(staged, ignore_errors=True)
        return _too_large(filename)

    return jsonify(ok=True, path=str(target), name=filename)


def _forget_upload(path):
    """Drop a staged upload once it has been copied into a project.

    Only ever inside the uploads directory, and only the one staging folder --
    this runs on every flat-table import, including the overwhelming majority
    that came from a path the user typed and that Plexora has no business
    deleting.
    """
    try:
        staged = Path(path).resolve().parent
        if staged.parent == _uploads_root().resolve():
            shutil.rmtree(staged, ignore_errors=True)
    except OSError:
        pass


def _sweep_uploads():
    """Remove staged files nothing ever imported.

    An upload that is never imported -- the user changed their mind, or the
    import failed on the image path -- would otherwise sit there forever. Run
    on the way in rather than at startup: it is a directory listing, it is
    bounded by how many uploads are outstanding, and a server that is never
    restarted still tidies up.
    """
    root = _uploads_root()
    if not root.is_dir():
        return
    cutoff = time.time() - UPLOAD_KEEP_SECONDS
    try:
        for staged in root.iterdir():
            if staged.is_dir() and staged.stat().st_mtime < cutoff:
                shutil.rmtree(staged, ignore_errors=True)
    except OSError:
        pass


# --------------------------------------------------------------------------
# Column classification -- marker versus metadata
# --------------------------------------------------------------------------

@app.route('/check_file_existence', methods=['POST'])
def check_file_existence():
    payload = request.get_json(silent=True) or {}
    path = _resolved(payload.get('path'))
    return jsonify(exists=bool(path and path.is_file()))


@app.route('/check_path_existence', methods=['POST'])
def check_path_existence():
    """Exists as either a file or a directory -- a .zarr store is a directory,
    and the single Data input accepts both.

    A web address is answered without the network: the form asks on every
    keystroke, and whether a host answers is the import's question to ask,
    once, with a proper error when it does not."""
    payload = request.get_json(silent=True) or {}
    if is_remote_locator(trim_filepath_quotes(payload.get('path'))):
        return jsonify(exists=True, remote=True)
    path = _resolved(payload.get('path'))
    return jsonify(exists=bool(path and path.exists()))


@app.route('/detect_image_type', methods=['POST'])
def detect_image_type():
    """What the image at this path is, before anything has been imported.

    The form used to ask, with "Automatic" preselected. It does not any more:
    the answer is in the file for all but a handful of images, and a question
    whose answer is already known is a question that should not be on a form.
    So the same detector conversion runs is run here, and what comes back is
    shown beside the project name as a fact -- with a pencil, for the file that
    genuinely says nothing about itself.

    Metadata only. A whole-slide format states its layout structurally and
    DICOM states its acquisition mode in every instance header; the TIFF ladder
    reads headers and, at worst, one small plane. It never converts anything.

    Never an error the form has to handle: an unreadable or half-typed path is
    a null verdict, the select stays on "Automatic", and conversion detects
    again from scratch. Being unable to say so early costs nothing.
    """
    from plexora.server.providers import local as local_providers

    payload = request.get_json(silent=True) or {}

    # A node address in the field, handled before `_resolved` for the same
    # reason /inspect_data handles it there: `Path("node://hpc/slide")` is a
    # perfectly valid relative path that exists nowhere, so the check below
    # would report "nothing here" about a file the node can read perfectly
    # well -- and the line beside the project name would stay blank for every
    # image on another machine.
    try:
        located = _node_locator(payload.get('path'))
    except ValueError:
        return jsonify(verdict=None)
    if located:
        return _detect_on_node(located)

    # A web address: a TIFF-family file is detected like a local one, through
    # the chunk cache (its header and at worst one small plane). Anything
    # else stays on Automatic -- OME-Zarr says nothing about brightfield, and
    # a DICOM verdict would cost a folder listing and a header sweep on every
    # keystroke; conversion detects it anyway.
    remote = trim_filepath_quotes(payload.get('path'))
    if is_remote_locator(remote):
        from plexora.server.utils import remote_image

        if remote_image.kind_or_none(remote, probe=False) != remote_image.TIFF:
            return jsonify(verdict=None)
        try:
            found = local_providers.detect_image_type(remote)
        except Exception:
            return jsonify(verdict=None)
        return jsonify(verdict=found.verdict, confidence=found.confidence,
                       reason=found.reason)

    path = _resolved(payload.get('path'))
    if not path or not path.exists():
        return jsonify(verdict=None)
    try:
        found = local_providers.detect_image_type(path)
    except Exception:
        return jsonify(verdict=None)
    return jsonify(verdict=found.verdict, confidence=found.confidence,
                   reason=found.reason)


def _detect_on_node(located):
    """`/detect_image_type`, when the image lives on a data node.

    The node ran the same detector when the resource was added and reports the
    answer in its handshake, so this is a lookup rather than a second
    implementation -- and the form says the same thing about a slide whichever
    machine it is on. A node that is unreachable, or too old to say, is a null
    verdict like any other: the same silence a half-typed path produces, and
    the import records whatever the node reports at attach time regardless.
    """
    from plexora import nodes as node_api

    node, resource_id = located
    try:
        verdict, reason = node_api.image_type_on_node(node, resource_id)
    except Exception:
        return jsonify(verdict=None)
    return jsonify(verdict=verdict, confidence=None, reason=reason)


@app.route('/dataset_existence', methods=['POST'])
def check_dataset_exists():
    payload = request.get_json(silent=True) or {}
    return jsonify(exists=(payload.get('datasetName') in get_config()))


@app.route('/supported_data_formats')
def supported_data_formats():
    """So the form's help text and the server's rejection message cannot
    disagree about what the Data input takes."""
    return jsonify(description=SUPPORTED_DATA_DESCRIPTION)
