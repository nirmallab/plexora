"""The samples of one dataset share what was said about them once.

A cohort's tables almost always come out of one pipeline: the same columns,
the same cell id, the same X and Y, the same markers. And its images come off
one instrument with one panel. Asking about each sample's table, and naming
each image's channels, once per sample is asking the same question forty
times. So a sample that has not been answered yet borrows the answers of a
sample in the same dataset that has -- when, and only when, they fit:

- A **table** borrows a sibling's confirmed answers (column roles, the
  marker/metadata split, coordinates, the matrix and its log1p switch, the
  one-image and row-id flags). Answer by answer: each is taken when what it
  names is in this table too -- the X and Y columns, the obsm array, the
  layer (`fits`) -- so a cluster label or a UMAP only one sample has no longer
  sends every question round again (owner, 2027-01-02: coordinates chosen for
  gating on one image were asked on the next). What does not fit is asked as
  before. A sample keeps every answer it gave itself and borrows the ones it
  never gave (owner, 2026-12-15: one image set, its siblings neither took the
  matrix and log switch nor were asked -- they had confirmed their cell id, and
  a sample that had answered anything borrowed nothing). A sibling whose table
  has exactly the same columns is asked first, then the others in the
  dataset's order. The position
  answers go together (`_GROUPS`): an X of one's own and a Y borrowed is no
  one's answer. The borrowed answers are only kept if the table then reads
  (`tool_routes._reload_or_restore`), and a borrowed matrix or switch is told
  to the plugins as any change of scale is (`features.tell_plugins`), so a
  gate already set on the sample keeps its cells.
- The **segmentation mask** offered and left empty on one sample is not
  offered on the next, as long as no sample of the dataset has one.
- An **image** whose channels still carry names nothing gave them
  (`Channel 1`, `S1.ome.tiff_1`, the tile key a data node served the file
  under) takes the names of a sibling with the same number of channels whose
  names were all given.

Pulled, not pushed: a sample borrows when it is about to ask (a tool opening,
the requirements route) or to be shown (its page, before it reads the table), so samples added to the
dataset later are covered the same way, and nothing writes into forty records
because one was answered.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace

log = logging.getLogger(__name__)

#: Samples whose page borrowed their table's answers as it opened, by whose they
#: are: told by the next tool panel (`take_untold`).
_UNTOLD: dict = {}

#: Names Plexora gives channels when nothing named them: `Channel 3`, or the
#: image file's name and an index (`S1.ome.tiff_3`). A data node's tile key
#: (`nlu138-ome-443cf33d_0`) is caught by comparing with the key itself.
_UNNAMED = re.compile(
    r"channel[ _-]?\d+|.+\.(ome\.)?(tiff?|btf|qptiff|svs|ndpi|ims|zarr)_\d+",
    re.IGNORECASE)


def siblings(name) -> list:
    """The other samples in `name`'s dataset, in the dataset's order."""
    from plexora.server.models import datasets as registry

    dataset = registry.membership().get(name)
    if dataset is None:
        return []
    return [other for other in dataset.projects if other != name]


# -- tables --------------------------------------------------------------------


def _table_scoped(key) -> bool:
    from plexora.server.models.project import _is_table_scoped

    return _is_table_scoped(key)


#: Answers that are only right together: a sample that gave one of them
#: borrows none of the others.
_GROUPS = (("role:x", "role:y", "role:z", "coordinates"),)


def _group(key) -> tuple:
    return next((group for group in _GROUPS if key in group), (key,))


def borrowable(project, donor) -> list:
    """The donor's confirmed table answers that `project` never gave itself,
    in the donor's order. Never `table` (which file is the sample's own)."""
    mine = set(project.confirmed)
    return [key for key in donor.confirmed
            if _table_scoped(key) and key != "table" and key not in mine
            and not any(other in mine for other in _group(key))]


def _header(spec) -> frozenset:
    return frozenset(spec.columns.markers) | frozenset(spec.columns.metadata)


def same_table(mine, theirs) -> bool:
    """Whether two samples' tables are read the same way."""
    from plexora.server.models.adapters import is_flat_table

    if mine is None or theirs is None or mine.type != theirs.type:
        return False
    if mine.table != theirs.table:
        return False
    if mine.src == theirs.src:
        return True
    if is_flat_table(mine.type):
        header = _header(mine)
        return bool(header) and header == _header(theirs)
    obsm = lambda spec: frozenset(str(entry.get("key") or entry.get("name") or entry)  # noqa: E731
                                  for entry in spec.obsm)
    return (bool(mine.obs_columns) and frozenset(mine.obs_columns) == frozenset(theirs.obs_columns)
            and obsm(mine) == obsm(theirs))


def _key_of(array) -> str:
    return str(array.get("key") or array.get("name") or array)


def fits(key, mine, theirs) -> bool:
    """Whether the answer `theirs` gives to `key` can be read from `mine`:
    every column, array or matrix it names is there too."""
    from plexora.server.models.adapters import is_flat_table

    flat = is_flat_table(mine.type)
    columns = _header(mine) if flat else frozenset(mine.obs_columns)
    if key.startswith("role:"):
        role = key.split(":", 1)[1]
        if flat or role == "image_id":
            named = getattr(theirs.roles, role, None)
        else:
            named = theirs.obs_id_field if role == "cell_id" else None
        return not named or named in columns
    if key == "coordinates":
        chosen = theirs.coordinates or {}
        if chosen.get("source") == "obsm":
            return str(chosen.get("obsm_key")) in {_key_of(entry) for entry in mine.obsm}
        named = [chosen.get("x_column"), chosen.get("y_column")]
        return all(named) and set(named) <= columns
    if key == "features":
        layer = (theirs.features or {}).get("layer")
        return not layer or layer in mine.layers
    if key == "markers":
        # Every column of this table is one the sibling sorted.
        return (bool(columns) and columns <= _header(theirs)) if flat else _header(mine) == _header(theirs)
    return False


def _takes(project, donor) -> list:
    """The answers of `donor` that `project` lacks and can read."""
    keys = borrowable(project, donor)
    if same_table(project.dataset, donor.dataset):
        return keys
    if project.dataset.type != donor.dataset.type:
        return []
    kept = {key for key in keys if fits(key, project.dataset, donor.dataset)}
    return [key for key in keys
            if all(other in kept for other in keys if other in _group(key))]


def table_donors(project) -> list:
    """`[(sibling, the answers project takes from it)]`, each answer from the
    first sibling that gave it: those with exactly the same columns, then the
    rest, in the dataset's order."""
    from plexora.server.models.project import Project

    if project is None or project.dataset is None or project.dataset.unresolved:
        return []
    others = [donor for donor in map(Project.find, siblings(project.name))
              if donor is not None and donor.dataset is not None]
    others.sort(key=lambda donor: not same_table(project.dataset, donor.dataset))
    out, taken = [], set()
    for donor in others:
        keys = [key for key in _takes(project, donor) if not taken & set(_group(key))]
        if keys:
            out.append((donor, keys))
            taken.update(keys)
    return out


def table_donor(project):
    """The first sibling whose answers `project` can borrow (one it never
    gave), or None."""
    found = table_donors(project)
    return found[0][0] if found else None


def _borrowed(spec, theirs, keys):
    """`spec` with the parts of `theirs` that answer `keys`."""
    from plexora.server.models.project import ROLE_NAMES

    changes = {}
    roles = {}
    for key in keys:
        if key.startswith("role:"):
            role = key.split(":", 1)[1]
            if role not in ROLE_NAMES:
                continue
            roles[role] = getattr(theirs.roles, role)
            if role == "cell_id":
                changes.update(obs_id_field=theirs.obs_id_field, row_number_ids=theirs.row_number_ids)
            elif role == "image_id":
                changes["single_image"] = theirs.single_image
            elif role == "z":
                changes["flat_cells"] = theirs.flat_cells
        elif key == "coordinates":
            changes["coordinates"] = dict(theirs.coordinates)
        elif key == "features":
            changes.update(features=dict(theirs.features), is_transformed=theirs.is_transformed)
            if theirs.layers and not spec.layers:
                changes["layers"] = theirs.layers
        elif key == "markers":
            own = _header(spec)
            changes["columns"] = theirs.columns if own == _header(theirs) else replace(
                theirs.columns, markers=tuple(c for c in theirs.columns.markers if c in own),
                metadata=tuple(c for c in theirs.columns.metadata if c in own))
    if roles:
        changes["roles"] = replace(spec.roles, **roles)
    return replace(spec, **changes)


def adopt_no_mask(name) -> bool:
    """Take a sibling's "no mask" for `name`: the offer was shown there and left empty, and no sample of the
    dataset has a mask. The mask itself is each image's own, so it is never borrowed."""
    from plexora.server.models.project import Project

    project = Project.find(name)
    key = "segmentation"
    if project is None or key in project.confirmed or project.segmentation.requested:
        return False
    others = [other for other in map(Project.find, siblings(name)) if other is not None]
    if any(other.segmentation.requested for other in others) or not any(key in other.confirmed for other in others):
        return False
    Project.mutate(name, lambda now: now.with_confirmed([key]))
    return True


def adopt_for_page(name):
    """`adopt_table_answers` as `name`'s page opens, before it reads a value.

    The page reads the table's columns and their ranges as it loads. Borrowed
    only when the tool's panel asked, a sibling's log1p switch came after them:
    the page held raw values under a logged record, and a gate carried from
    that sibling (6.2, on the log scale) was drawn on raw ones (2026-12-24).
    """
    donor = adopt_table_answers(name)
    if donor:
        _UNTOLD[name] = donor
    return donor


def take_untold(name):
    """The sample `name`'s page borrowed its answers from, said once; or None."""
    return _UNTOLD.pop(name, None)


def adopt_table_answers(name):
    """Borrow the siblings' table answers for `name`; the first sibling's name, or None.

    Only the answers `name` never gave (`borrowable`) and can read (`fits`),
    and kept only if the table reads with them. Refused, they are tried once
    more from the siblings with exactly the same columns alone.
    """
    from plexora.api import features
    from plexora.server.models.project import Project

    previous = Project.find(name)
    found = table_donors(previous)
    alike = [(donor, keys) for donor, keys in found if same_table(previous.dataset, donor.dataset)]
    for plan in [found] + ([alike] if alike and len(alike) < len(found) else []):
        if plan and _take(name, previous, plan):
            break
    else:
        return None
    now = Project.find(name)
    if now is not None:
        features.tell_plugins(name, _scale(previous), _scale(now))
    for donor, keys in plan:
        log.info("%s took %s from %s (same dataset)", name, ", ".join(keys), donor.name)
    return plan[0][0].name


def _take(name, previous, plan) -> bool:
    """Record `plan`'s answers on `name`; False, and `previous` back, when the table does not read with them."""
    from plexora.server.models.project import Project
    from plexora.server.routes.tool_routes import _reload_or_restore

    def borrow(project):
        for donor, keys in plan:
            project = project.patch(dataset=_borrowed(project.dataset, donor.dataset, keys)).with_confirmed(keys)
        return project

    whose = ", ".join(donor.name for donor, _keys in plan)
    Project.mutate(name, borrow)
    try:
        refused = _reload_or_restore(name, previous)
    except Exception:  # noqa: BLE001 -- restored; the sample asks as it would have
        log.exception("Borrowing the table answers of %s for %s", whose, name)
        return False
    if refused:
        log.info("The table answers of %s do not read for %s: %s", whose, name, refused)
    return not refused


def _scale(project) -> dict:
    return {"features_layer": project.feature_source, "features_log": bool(project.log_transformed)}


# -- channel names -------------------------------------------------------------


def _channels(project):
    return [channel for channel in project.image.channels if channel.get("name") != "Area"]


def _unnamed(channel) -> bool:
    name = str(channel.get("name") or "")
    key = str(channel.get("src") or "").rstrip("/").rsplit("/", 1)[-1]
    return not name or name == key or bool(_UNNAMED.fullmatch(name))


def channel_donor(project):
    """The sibling whose channel names `project` can take, or None."""
    from plexora.server.models.project import Project

    # Any default name left means nobody named this panel: a list is named
    # whole, and a half-named one (a first channel guessed from a table's
    # markers, the rest `S1.ome.tiff_N`) is no one's choice either.
    mine = _channels(project) if project is not None else []
    if not mine or not any(_unnamed(channel) for channel in mine):
        return None
    for other in siblings(project.name):
        donor = Project.find(other)
        if donor is None:
            continue
        theirs = _channels(donor)
        if len(theirs) == len(mine) and not any(_unnamed(channel) for channel in theirs):
            return donor
    return None


def adopt_channel_names(name):
    """Name `name`'s unnamed channels after a sibling's; the sibling, or None."""
    from plexora.datasource import rename_channels
    from plexora.server.models.project import Project

    donor = channel_donor(Project.find(name))
    if donor is None:
        return None
    names = [channel["name"] for channel in _channels(donor)]
    try:
        rename_channels(name, names)
    except (ValueError, KeyError):
        return None
    try:
        from plexora.server.models import data_model

        data_model.load_datasource(name, reload=True)
    except Exception:  # noqa: BLE001 -- the record is right; the page reloads it anyway
        pass
    log.info("%s took its channel names from %s (same dataset)", name, donor.name)
    return donor.name
