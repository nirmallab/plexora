"""Whether any name in a project looks like a record number or a date.

No name is ever sent. A project named after a patient's record is refused all
the same: the person who named it so is working with identifiable data, whatever
the box on its page says. The check errs towards refusing, and a name that
cannot be read refuses too.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

_log = logging.getLogger(__name__)

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
          r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_YEAR = r"(?:19|20)\d{2}"
_RECORD = re.compile(
    # Six digits in a row, whatever stands around them (which covers 19790412);
    r"\d{6,}"
    # digits in groups, as record and insurance numbers are written;
    r"|(?<!\d)\d{2,5}(?:[ -]\d{2,5}){2,}(?!\d)"
    # and the words themselves.
    r"|(?<![a-z])(?:mrn|nhs|ssn|dob|d\.o\.b|date[ _-]?of[ _-]?birth|birth[ _-]?date|medical[ _-]?record"
    r"|hospital[ _-]?(?:no|number|id))(?![a-z])", re.IGNORECASE)
_DATE = re.compile(
    rf"(?<!\d){_YEAR}[-_/. ]\d{{1,2}}[-_/. ]\d{{1,2}}(?!\d)|(?<!\d)\d{{1,2}}[-_/. ]\d{{1,2}}[-_/. ](?:{_YEAR}|\d{{2}})(?!\d)"
    rf"|(?<![a-z]){_MONTH}[-_/. ]*\d{{1,2}}(?:st|nd|rd|th)?[-_/., ]+{_YEAR}(?!\d)"
    rf"|(?<!\d)\d{{1,2}}(?:st|nd|rd|th)?[-_/. ]*{_MONTH}[-_/., ]*{_YEAR}(?!\d)", re.IGNORECASE)
#: What Plexora's own segmentation runs put in the names of their files and layers
#: (plugins/segquant: `cyto3-20261213-104455`).
_RUN = re.compile(r"(?<!\d)20\d{6}-\d{4,6}(?:-[0-9a-f]{6})?(?!\d)")
_COLOR = re.compile(r"#[0-9a-fA-F]{6,8}")
#: A column of text with more different values than this holds ids of cells, not labels.
MAX_LABELS = 2000
_PERSON = re.compile(r"patient|person|participant|subject|donor|case|sample|specimen|accession|birth", re.IGNORECASE)


def looks_identifying(text) -> bool:
    text = _RUN.sub("", str(text or ""))
    return bool(_RECORD.search(text) or _DATE.search(text))


def _files(project):
    yield project.image.src
    yield project.segmentation.source
    yield project.segmentation.derived
    if project.dataset is not None:
        yield project.dataset.src
    for layer in project.spatial_layers:
        yield layer.src
    for binding in project.resources.values():
        yield binding.resource_id


def _words(value):
    """Every text in a value of a dataset's `meta`, keys included."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield str(key)
            yield from _words(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _words(inner)
    elif value is not None and not isinstance(value, (bool, float)) and not _COLOR.fullmatch(str(value)):
        yield str(value)


def _samples(project):
    """The values of the table's columns that name things: the sample column,
    every column of text with few enough values to be labels, and a column of
    numbers whose own name says a person, a sample or a case."""
    spec = project.dataset
    if spec is None:
        return
    yield (spec.subset or {}).get("value")
    if not project.has_table:
        return
    import numpy as np

    from plexora import api

    table = api.project_data(project.name).table
    samples = {(spec.subset or {}).get("column"), project.roles.image_id} - {None, ""}
    for column in dict.fromkeys((*samples, *table.metadata_columns, *spec.obs_columns)):
        try:
            held = table.metadata_values(column)
        except KeyError:
            continue   # named by the record, not in the table: it has no values
        values = held.categories if held.categories is not None else held.values
        always = column in samples or _PERSON.search(str(column))
        if not always and np.issubdtype(np.asarray(values).dtype, np.number):
            continue
        seen = {str(v) for v in values if v is not None}
        # One value for each cell is a cell's id, not a label.
        if always or len(seen) <= MAX_LABELS:
            yield from seen


def _regions(project):
    try:
        from plexora.plugins.roi.server import service
    except ImportError:
        return
    from plexora import api

    _revision, regions = service.list_rois(api.project_data(project.name))
    for roi in regions:
        yield roi.get("name")


def _dataset(project):
    from plexora.server.models import datasets

    for held in datasets.load_all().values():
        if project.name in held.projects:
            yield held.name
            yield from _words(held.description)
            # `meta` may hold a table of every sample; its values are names too.
            yield from _words(dict(held.meta))


def of(project):
    """`(what it is, the name)` for every name the project goes by or holds."""
    yield "project's name", project.name
    yield "project's name", project.title
    for path in _files(project):
        # The file and the folder it is in: a scanner's export is `<case>/scan.tif`.
        for part in Path(str(path or "")).parts[-2:]:
            yield "file name", part
    for name in project.image.channel_names:
        yield "channel name", name
    spec = project.dataset
    if spec is not None:
        for name in (*spec.columns.all, *spec.obs_columns):
            yield "column name", name
    for layer in project.spatial_layers:
        yield "layer name", layer.label
    for name in _samples(project):
        yield "value in the table", name
    for name in _dataset(project):
        yield "dataset's record", name
    for name in _regions(project):
        yield "region name", name


def identifying(project) -> str | None:
    """Why a name in this project refuses it, or None."""
    try:
        for what, name in of(project):
            if name and looks_identifying(name):
                return (f"A {what} looks like a record number or a date ({str(name)[:60]}). "
                        "Projects with identifying names cannot be contributed.")
    except Exception:  # noqa: BLE001 - a name nobody could read was not checked
        _log.debug("contribution: the names could not be read", exc_info=True)
        return "The names in this project could not all be read, so it cannot be contributed."
    return None
