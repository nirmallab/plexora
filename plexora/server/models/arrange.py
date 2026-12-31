"""A scanned folder, arranged into a dataset: what the names alone cannot say.

`dataset_plan` pairs a folder's files by their names. This takes the plan the
rest of the way, on the scan itself, so any page that holds a scan's token can
use it: the notebook's start page, New Dataset, Import sample(s).

- **Cells on masks.** A mask no name pairs with an image is paired by the cells:
  the image's cells sit on the labels of their own mask and of no other. The
  same look says of every pair whether its cells and mask agree.
- **Sample details.** A sheet beside the images (`samples.csv`, an Excel file)
  is read, its rows matched to the images, and its columns kept with the dataset.
- **Columns.** Which columns of a table are markers, and which hold the cell id
  and the position, read as an import reads them and correctable here.
- **What is still open** goes to BioCognia Intelligence when it is asked
  (`plexora.ai.arranging`): names, columns, sheet rows and the user's own
  sentence, never an image or a cell. Its answer is held to the scan
  (`settle`) and comes back as the same corrections a person makes, so the plan
  still decides what is made and nothing is made until Create.

A folder the rules answer in full asks nothing and spends nothing. No file of
the user's is written.

What is decided lives on `Scan.arranged` (keys in `_empty`) and in the scan's
own `overrides`; `dress` puts it into the scan's snapshot as `arrange`.
"""

from __future__ import annotations

import logging
import re
import threading
import time

import numpy as np

from plexora.server.models import sample_sheet

_log = logging.getLogger(__name__)

TASK_OWNER = "dataset-arrange"
STAGES = {
    "reading": (0, 25, "Reading the tables"),
    "checking": (25, 70, "Checking cells against masks"),
    "asking": (70, 100, "Arranging"),
}

#: The share of the cells looked at that must sit on a label of their own, and
#: how far the right mask must be ahead of the next.
ON_MASK = 0.8
AHEAD = 0.15
#: Fewer cells than `ON_MASK` still say a mask is theirs when they are this far
#: ahead of the same cells moved a little way off: in dense tissue many land on
#: some label wherever they are.
ABOVE_CHANCE = 0.25
_AWAY = ((37, 0), (0, 41), (-43, 29), (31, -47))
#: Time given to looking cells up in masks; what is left is matched by name or asked.
CHECK_BUDGET_S = 60.0
#: Markers no vocabulary knows, as a share of a table's, that leave its columns open.
UNKNOWN_MARKERS = 0.4
MAX_NOTE = 1_000
SLOTS = {"mask": "masks", "table": "tables"}


def _empty() -> dict:
    return {
        "seq": 0,
        #: `{"path", "key", "rows": {image path: row index}, "by": "rule"|"ai"|"user"}`, or None.
        "sheet": None,
        #: A person said no sheet.
        "no_sheet": False,
        #: `[{"image", "column", "value"}]`: details said rather than read.
        "details": [],
        #: `{table path: {"markers": [...], "roles": {role: column}}}`: corrections.
        "columns": {},
        #: `{table path: reading}` (`read_table`).
        "tables": {},
        #: `{path: {"by": "cells"|"ai", "project": id}}`: who placed a file.
        "placed": {},
        #: `{image path: {"mask", "table", "share", "ids", "sits"}}` (`check_pairs`).
        "checks": {},
        "notes": [],
        "name": None, "reply": None, "asked": False, "problem": None, "read": False,
    }


def _state(record) -> dict:
    with record.lock:
        if not record.arranged:
            record.arranged.update(_empty())
        return record.arranged


def _entry(record, path):
    return record.inventory.entries.get(path)


def _local(record) -> bool:
    return record.inventory.place is None


# -- the sheets -----------------------------------------------------------------------


def sheets(record) -> list:
    """The scan's sample sheets, as entries."""
    return [e for e in record.inventory.ordered() if e.modality == "sheet"
            and e.path not in (record.overrides.get("exclude") or ())]


def sheet_rows(record, path) -> dict | None:
    entry = _entry(record, path)
    return sample_sheet.read(entry.proxy or entry.path) if entry is not None else None


def _called(record, project) -> list:
    """What a project's image is called, its file's name first."""
    entry = _entry(record, project["image"]["path"])
    names = [re.sub(r"(\.ome)?\.[^.]+$", "", project["image"]["name"])]
    if entry is not None and entry.ome_name:
        names.append(entry.ome_name)
    return names


def match_sheet(record, plan, path, key=None) -> dict | None:
    """The sheet at `path` against the plan's images: by its column `key`, or
    by the column that names the most of them."""
    sheet = sheet_rows(record, path)
    if sheet is None:
        return None
    names = {p["image"]["path"]: _called(record, p) for p in plan["projects"]}
    if key is None:
        found = sample_sheet.match(sheet, names)
    elif key in sheet["columns"]:
        found = {"key": key, "rows": sample_sheet.match_column(sheet, key, names)}
    else:
        raise ValueError(f"The sheet has no column {key!r}.")
    return {"path": path, **found, "by": "rule" if key is None else "user"} if found else None


def samples(record, plan) -> dict:
    """`{"columns": [...], "rows": {project id: {column: value}}}`."""
    state = _state(record)
    columns, rows = [], {p["id"]: {} for p in plan["projects"]}
    by_image = {p["image"]["path"]: p["id"] for p in plan["projects"]}
    used = state["sheet"]
    sheet = sheet_rows(record, used["path"]) if used else None
    if sheet is not None:
        # The column that spells the images' names says nothing more; one the
        # AI followed (a core's position on the block) is a detail like the rest.
        spells = None if used["by"] == "ai" else used["key"]
        names = {c: sample_sheet.detail_name(c) for c in sheet["columns"] if c != spells}
        matched = {by_image[image]: sheet["rows"][at] for image, at in used["rows"].items()
                   if image in by_image and 0 <= at < len(sheet["rows"])}
        for i, column in enumerate(sheet["columns"]):
            if column == spells or not any(row[i] for row in matched.values()):
                continue
            columns.append(names[column])
            for project, row in matched.items():
                rows[project][names[column]] = row[i]
    for item in state["details"]:
        project = by_image.get(item["image"])
        if project is None:
            continue
        column = next((c for c in columns if c.casefold() == item["column"].casefold()), item["column"])
        if column not in columns:
            columns.append(column)
        rows[project][column] = item["value"]
    return {"columns": columns[:sample_sheet.MAX_COLUMNS], "rows": rows}


# -- the tables -------------------------------------------------------------------------


def read_table(entry) -> dict:
    """How an import will read the table `entry`: its tool, markers and columns,
    and in `patches` the cells of each of its images that get looked up in a mask.

    `images` is `{value: cells}` (one value, None, for a table of one image).
    """
    from plexora.server.models.adapters import detect_data_type, is_flat_table

    path = entry.path
    kind = detect_data_type(path)
    if is_flat_table(kind):
        return _read_flat(entry, kind)
    return _read_anndata(entry, path) if kind == "anndata" else {"format": kind, "markers": [], "images": {}}


def _read_flat(entry, kind):
    from plexora.server.models import table_tidy
    from plexora.server.models.adapters import inspection
    from plexora.server.models.adapters.classify import is_numeric_dtype

    document = inspection.inspect_flat_table(entry.path, kind)
    layout = table_tidy.layout_of(entry.path, kind, columns=document["columns"])
    names = [c["name"] for c in document["columns"]]
    roles = dict(document["roles"])
    out = {"format": kind, "tool": layout.label if layout else None, "columns": names,
           "numeric": [c["name"] for c in document["columns"] if is_numeric_dtype(c["dtype"])],
           "measure": list(layout.measure) if layout and len(layout.measures) > 1 else None,
           "measures": [list(m) for m in layout.measures] if layout else []}
    if layout is not None:
        out["markers"] = [m.name for m in layout.markers] or list(document["markers"])
        out["roles"] = {"cell_id": layout.cell_id, "celltype": layout.celltype,
                        "x": layout.x.columns[0] if layout.x else None, "y": layout.y.columns[0] if layout.y else None}
        x, y = ((list(p.columns) if p else None) for p in (layout.x, layout.y))
        unit = layout.x.unit if layout.x else None
        used = {m.column for m in layout.markers} | {m.column for m in layout.others if hasattr(m, "column")}
    else:
        out["markers"] = list(document["markers"])
        out["roles"] = {role: roles.get(role) for role in ("cell_id", "celltype", "x", "y")}
        x, y = ([roles[r]] if roles.get(r) else None for r in ("x", "y"))
        unit, used = None, set(out["markers"])
    out["unit"] = unit
    column = (entry.subset or {}).get("column") or (layout.image_id if layout else roles.get("image_id"))
    out["image_column"] = column
    said = {column, *(x or ()), *(y or ()), *(c for c in out["roles"].values() if c)}
    out["details"] = [n for n in names if n not in used and n not in said][:200]
    frame = _positions(entry.path, kind, x, y, out["roles"]["cell_id"], column if entry.subset else None)
    out["images"], out["patches"] = _patches(frame, bool(entry.subset))
    return out


def _positions(path, kind, x, y, cell_id, column):
    """A frame of `image`, `x`, `y`, `cell` for every row, reading those columns alone."""
    import polars as pl

    from plexora.server.models.adapters.flat_table import delimited_options, readable

    comma = False
    if kind == "parquet":
        lazy = pl.scan_parquet(str(path))
    else:
        path = readable(path)
        options = delimited_options(path)
        comma = options.pop("decimal_comma", False)
        lazy = pl.scan_csv(str(path), infer_schema=False, **options)

    def number(name):
        text = pl.col(name)
        if comma:
            text = text.cast(pl.Utf8).str.replace(",", ".", literal=True)
        return text.cast(pl.Float64, strict=False)

    def middle(columns):
        return sum((number(c) for c in columns[1:]), number(columns[0])) / len(columns) if columns else pl.lit(None, pl.Float64)

    image = pl.col(column).cast(pl.Utf8).str.strip_chars() if column else pl.lit(None, pl.Utf8)
    # One real column keeps the row count when a table says neither place nor image.
    first = lazy.collect_schema().names()[0]
    return lazy.select(image.alias("image"), middle(x).alias("x"), middle(y).alias("y"),
                       (number(cell_id) if cell_id else pl.lit(None, pl.Float64)).alias("cell"),
                       pl.col(first).is_null().alias("_")).collect()


def _patches(frame, many):
    from plexora.server.models import table_tidy

    counts, patches = {}, {}
    parts = frame.partition_by("image", as_dict=True) if many else {(None,): frame}
    for (value,), part in parts.items():
        if many and not value:
            continue
        counts[value] = part.height
        x, y, cell = (part[c].fill_null(float("nan")).to_numpy() for c in ("x", "y", "cell"))
        rows = table_tidy._sampled(x, y)  # noqa: SLF001 -- the same patch the import looks at
        if rows.size:
            patches[value] = (x[rows], y[rows], cell[rows])
    return counts, patches


def _read_anndata(entry, path):
    import polars as pl

    from plexora.server.models.adapters import inspection
    from plexora.server.models.adapters.classify import guess_roles

    document = inspection.inspect_anndata(path)
    names = [c.get("name") for c in document.get("obs_columns") or ()]
    roles = guess_roles(names)
    column = (entry.subset or {}).get("column")
    out = {"format": "anndata", "tool": None, "markers": list(document.get("var_names") or ()), "columns": names,
           "numeric": [], "measure": None, "measures": [], "unit": None, "image_column": column, "details": names,
           "roles": {role: roles.get(role) for role in ("cell_id", "celltype", "x", "y")}, "images": {}, "patches": {}}
    if not str(path).lower().endswith(".h5ad"):
        return out
    import h5py
    from anndata.io import read_elem

    with h5py.File(path, "r") as handle:
        obs = read_elem(handle["obs"])
        held = {"x": roles.get("x"), "y": roles.get("y"), "cell": roles.get("cell_id")}
        frame = {k: (np.asarray(obs[c].to_numpy(), dtype=object) if c else [None] * len(obs)) for k, c in held.items()}
        if not (held["x"] and held["y"]) and "obsm" in handle and "spatial" in handle["obsm"]:
            where = np.asarray(read_elem(handle["obsm"]["spatial"]))
            frame["x"], frame["y"] = where[:, 0], where[:, 1]
        images = [None if v is None else str(v) for v in obs[column]] if column else [None] * len(obs)
    made = pl.DataFrame({"image": pl.Series(images, dtype=pl.Utf8)}).with_columns(
        *(pl.Series(k, [_number(v) for v in values], dtype=pl.Float64) for k, values in frame.items()))
    out["images"], out["patches"] = _patches(made, bool(column))
    return out


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def unknown_markers(reading) -> list:
    """The markers of a table no tool wrote that no vocabulary knows."""
    if reading.get("tool") or reading.get("format") == "anndata":
        return []
    from plexora.ai import vocabulary

    try:
        return [m for m in reading["markers"] if vocabulary.canonical(m) is None]
    except Exception:  # noqa: BLE001 -- no vocabulary, nothing to say
        return []


# -- cells on masks -----------------------------------------------------------------------


def share_on(plane, patch, unit, pixel_size) -> tuple:
    """`(share of a patch of cells on a label of their own, whether the table's
    ids are those labels, whether the mask is these cells')`. Positions in microns are taken to pixels first;
    where the table does not say, the scales an import tries are tried."""
    from plexora.server.models import table_tidy

    x, y, cell = patch
    if unit in ("um", "mm"):
        if not pixel_size:
            unit = None
        else:
            factor = (1000.0 if unit == "mm" else 1.0) / float(pixel_size)
            x, y, unit = x * factor, y * factor, "px"
    if unit is None:
        scale = table_tidy._scale(plane, x, y, pixel_size, None)  # noqa: SLF001
        if scale is None:
            return float(table_tidy.own_labels(table_tidy.labels_at(plane, x, y)).mean()), False, _sits(plane, x, y)
        x, y = x * scale, y * scale
    labels = table_tidy.labels_at(plane, x, y)
    return (float(table_tidy.own_labels(labels).mean()), bool(np.mean(labels == cell) >= table_tidy.MIN_ON_LABEL),
            _sits(plane, x, y))


def _sits(plane, x, y) -> bool:
    from plexora.server.models import table_tidy

    def share(dx, dy):
        return float(table_tidy.own_labels(table_tidy.labels_at(plane, x + dx, y + dy)).mean())

    here = share(0, 0)
    return here >= ON_MASK or here - float(np.mean([share(*away) for away in _AWAY])) >= ABOVE_CHANCE


def _patch(state, project):
    table = project.get("table")
    reading = state["tables"].get((table or {}).get("path"))
    if not reading:
        return None, None
    value = (table.get("subset") or {}).get("value")
    return reading.get("patches", {}).get(value if value is None else str(value).strip()), reading


def _size(entry):
    return entry.size_wh() if entry is not None else None


def _look(record, mask, wanted):
    """`{key: (share, ids agree, sits)}` for each `(key, image entry, patch, unit)` of
    `wanted` on the mask at `mask`."""
    from plexora.server.models import table_tidy

    wh = next((_size(e) for _k, e, _p, _u in wanted if _size(e)), None)
    try:
        opened = table_tidy.open_plane(mask, (wh[1], wh[0]) if wh else None)
    except Exception:  # noqa: BLE001 -- a mask that cannot be opened says nothing here
        opened = None
    if opened is None:
        return {}
    plane, close = opened
    try:
        return {key: share_on(plane, patch, unit, entry.pixel_size) for key, entry, patch, unit in wanted}
    finally:
        close()


def pair_by_cells(record, plan, *, until, cancel=None, report=None) -> list:
    """`[{"path", "project"}]`: the masks no name placed, each with the image
    whose cells sit on it."""
    state = _state(record)
    masks = [u["path"] for u in plan["unassigned"] if u["kind"] == "mask"]
    waiting = []
    for project in plan["projects"]:
        patch, reading = _patch(state, project)
        if project["kind"] != "bundle" and not project.get("mask") and patch is not None:
            waiting.append((project["id"], _entry(record, project["image"]["path"]), patch, reading["unit"]))
    shares = {}
    for at, mask in enumerate(masks):
        if not waiting or time.monotonic() > until or (cancel is not None and cancel.is_set()):
            break
        size = _size(_entry(record, mask))
        alike = [w for w in waiting if not size or not _size(w[1]) or _size(w[1]) == size]
        for project, (share, *_rest) in (_look(record, mask, alike) if alike else {}).items():
            shares[(mask, project)] = share
        if report is not None:
            report(at + 1, len(masks))
    found = []
    for (mask, project), share in shares.items():
        rivals = [s for (m, p), s in shares.items() if (m == mask) != (p == project)]
        if share >= ON_MASK and share - max(rivals, default=0.0) >= AHEAD:
            found.append({"path": mask, "project": project})
    return found


def check_pairs(record, plan, *, until, cancel=None, report=None) -> None:
    """Look at every pair of cells and mask once; `state["checks"]` says how it went."""
    state = _state(record)
    todo = []
    for project in plan["projects"]:
        image, mask = project["image"]["path"], (project.get("mask") or {}).get("path")
        held = state["checks"].get(image)
        if held and (held["mask"], held["table"]) == (mask, (project.get("table") or {}).get("path")):
            continue
        state["checks"].pop(image, None)
        patch, reading = _patch(state, project)
        if mask and patch is not None:
            todo.append((project, mask, patch, reading))
    for at, (project, mask, patch, reading) in enumerate(todo):
        if time.monotonic() > until or (cancel is not None and cancel.is_set()):
            return
        image = project["image"]["path"]
        seen = _look(record, mask, [(image, _entry(record, image), patch, reading["unit"])]).get(image)
        if seen is not None:
            state["checks"][image] = {"mask": mask, "table": project["table"]["path"], "share": round(seen[0], 3),
                                      "ids": seen[1], "sits": seen[2]}
        if report is not None:
            report(at + 1, len(todo))


# -- the work -------------------------------------------------------------------------------


def needs(record, plan) -> list:
    """What the rules leave open, as `masks`, `tables`, `sheet` and `columns`."""
    state = _state(record)
    out = []
    loose = [p for p in plan["projects"] if p["kind"] != "bundle" and not p.get("existing")]
    for slot, word in SLOTS.items():
        if any(u["kind"] == slot for u in plan["unassigned"]) and any(not p.get(slot) for p in loose):
            out.append(word)
    used = state["sheet"]
    if not state["no_sheet"] and plan["projects"] and sheets(record) \
            and (used is None or (used["by"] == "rule" and len(used["rows"]) < len(plan["projects"]))):
        out.append("sheet")
    placed = {p["table"]["path"] for p in plan["projects"] if p.get("table") and p["table"].get("path")}
    for path in placed:
        reading = state["tables"].get(path)
        if not reading or reading.get("tool") or reading.get("format") == "anndata" or path in state["columns"]:
            continue
        roles = reading["roles"]
        if not reading["markers"] or not (roles["x"] and roles["y"]) \
                or len(unknown_markers(reading)) > UNKNOWN_MARKERS * len(reading["markers"]):
            out.append("columns")
            break
    return out


def place(record, items, by) -> None:
    """Add pairings to the scan's own corrections, remembering who made them."""
    from plexora.server.models import dataset_scan

    state = _state(record)
    paths = {item["path"] for item in items}
    kept = [a for a in record.overrides.get("assign") or () if a["path"] not in paths]
    for item in items:
        state["placed"][item["path"]] = {"by": by, "project": item["project"]}
    dataset_scan.set_overrides(record.token, {**record.overrides, "assign": [
        *kept, *({k: item[k] for k in ("path", "project", "slot", "value") if item.get(k)} for item in items)]})


def run(token, *, note=None, ask=True, gateway=None, stage=None, report=None, cancel=None) -> None:
    """Arrange the scan `token`. `ask`: whether what is left open, or a `note`,
    may go to BioCognia Intelligence."""
    from plexora.server.models import dataset_scan

    record = dataset_scan.get_scan(token)
    if record is None:
        raise KeyError(token)
    state = _state(record)
    state.update(problem=None, reply=None)
    stage = stage or (lambda _name: None)
    stage("reading")
    plan = dataset_scan.plan_for(token)
    until = time.monotonic() + CHECK_BUDGET_S
    if _local(record):
        tables = [e for e in record.inventory.ordered() if e.role == "table" and e.path not in state["tables"]]
        for at, entry in enumerate(tables):
            if cancel is not None and cancel.is_set():
                return
            try:
                state["tables"][entry.path] = read_table(entry)
            except Exception:  # noqa: BLE001 -- the import says what is wrong with it, on its own row
                _log.info("%s could not be read for arranging", entry.name, exc_info=True)
            if report is not None:
                report(at + 1, len(tables))
    if state["sheet"] is None and not state["no_sheet"]:
        found = [m for m in (match_sheet(record, plan, e.path) for e in sheets(record)) if m]
        if found:
            state["sheet"] = max(found, key=lambda m: len(m["rows"]))
    stage("checking")
    found = pair_by_cells(record, plan, until=until, cancel=cancel, report=report)
    if found:
        place(record, [{**f, "slot": "mask"} for f in found], "cells")
        plan = dataset_scan.plan_for(token)
    check_pairs(record, plan, until=until, cancel=cancel)
    state["read"] = True
    if cancel is not None and cancel.is_set():
        return
    note = " ".join(str(note or "").split())[:MAX_NOTE]
    if not ask or not (note or needs(record, plan)):
        return
    stage("asking")
    _ask(record, plan, note, gateway)
    check_pairs(record, dataset_scan.plan_for(token), until=time.monotonic() + CHECK_BUDGET_S, cancel=cancel)
    _drop_wrong(record)


def _ask(record, plan, note, gateway):
    from plexora.ai import arranging, credits

    state = _state(record)
    try:
        said = arranging.ask(gateway or credits.gateway(), arranging.facts(record, plan, note, needs(record, plan)),
                             images=len(plan["projects"]))
    except Exception as error:  # noqa: BLE001 -- what the rules arranged stays, and the page says why the rest is open
        code = str(getattr(error, "code", None))
        name = credits.CODES.get(code, "failed")
        if name != "failed":
            credits.refused(code, getattr(error, "retry_after", None))
        _log.info("arranging was not answered: %s", error)
        large = isinstance(error, arranging.TooLarge)
        limited = f"{credits.limit_message(getattr(error, 'retry_after', None))} Choose what is missing below, or try again then."
        state["problem"] = {"state": "too_large" if large else name, "message": (
            f"{error} cannot be arranged at once. Choose what is missing below." if large else
            limited if name == "limited" else _SAYS.get(name) or credits.STATES[name][1])}
        return
    state["asked"] = True
    settle(record, plan, said, note=bool(note))


def _drop_wrong(record) -> None:
    """Take back a mask the cells say is not the image's."""
    from plexora.server.models import dataset_scan

    state = _state(record)
    wrong = {c["mask"] for c in state["checks"].values()
             if not c["sits"] and (state["placed"].get(c["mask"]) or {}).get("by") == "ai"}
    if not wrong:
        return
    dataset_scan.set_overrides(record.token, {**record.overrides, "assign": [
        a for a in record.overrides["assign"] if a["path"] not in wrong]})
    for path in wrong:
        state["placed"].pop(path, None)
        name = getattr(_entry(record, path), "name", path)
        state["notes"].append({"about": "masks", "by": "cells",
                               "say": f"{name} was left out: the cells do not sit on it."})


# -- an answer, held to the scan --------------------------------------------------------------


_ROLE = {"cell_id": "cell_id", "x": "x", "y": "y", "cell_type": "celltype"}


def settle(record, plan, said, *, note=False) -> None:
    """Keep of an answer what this scan holds and allows.

    Every file and row is one that was sent; a mask goes to one image and an
    image gets one mask, of its own size; a pair the names or the cells made is
    changed only when the user wrote something (`note`)."""
    from plexora.ai import arranging

    state = _state(record)
    ids = arranging.names(record, plan)
    projects = {p["id"]: p for p in plan["projects"]}
    by_image = {p["image"]["path"]: p for p in plan["projects"]}

    def image_of(text):
        return by_image.get(ids["image"].get(str(text or "").strip()))

    items, taken = [], set()
    for slot, word in SLOTS.items():
        for pair in said.get(word) or ():
            path, project = ids[slot].get(str(pair.get("file") or "").strip()), image_of(pair.get("image"))
            if path is None or project is None or project["kind"] == "bundle" or (slot, project["id"]) in taken \
                    or (slot == "mask" and path in taken):
                continue
            if project.get(slot) and not note:
                continue
            mine, its = _size(_entry(record, path)), _size(_entry(record, project["image"]["path"]))
            if slot == "mask" and mine and its and mine != its:
                continue
            item = {"path": path, "project": project["id"], "slot": slot}
            if slot == "table":
                values = [str(v) for v in ((_entry(record, path).subset or {}).get("values") or ())]
                if values:
                    if str(pair.get("value") or "") not in values:
                        continue
                    item["value"] = str(pair["value"])
            elif (project.get("mask") or {}).get("path") == path:
                continue  # as it already is
            taken.add((slot, project["id"]))
            if slot == "mask":
                taken.add(path)
            items.append(item)
    if items:
        # A table of several images keeps the pairs the answer did not name.
        kept = [a for a in record.overrides.get("assign") or () if a["slot"] == "table"
                and a["path"] in {i["path"] for i in items if i["slot"] == "table"}
                and ("table", a["project"]) not in taken]
        place(record, [*kept, *items], "ai")

    _settle_sheet(record, ids, said.get("sheet"), image_of, note)
    details = {(d["image"], d["column"].casefold()): d for d in state["details"]}
    for item in (said.get("details") or ()) if note else ():
        project, value = image_of(item.get("image")), " ".join(str(item.get("value") or "").split())[:200]
        if project is not None and str(item.get("column") or "").strip():
            column = sample_sheet.detail_name(item["column"])
            details[(project["image"]["path"], column.casefold())] = {
                "image": project["image"]["path"], "column": column, "value": value}
    state["details"] = list(details.values())
    _settle_columns(record, ids, said.get("columns") or ())
    left = [ids["any"][str(f).strip()] for f in said.get("leave_out") or () if str(f).strip() in ids["any"]]
    if left and note:
        from plexora.server.models import dataset_scan

        dataset_scan.set_overrides(record.token, {**record.overrides, "exclude": [
            *(record.overrides.get("exclude") or ()), *left]})
    if note and str(said.get("dataset_name") or "").strip():
        state["name"] = " ".join(str(said["dataset_name"]).split())[:80]
    known = set(projects) and {n["about"] for n in said.get("because") or ()}
    state["notes"] = [n for n in state["notes"] if n["about"] not in known or n["by"] == "cells"] + [
        {"about": n["about"], "say": " ".join(str(n.get("say") or "").split())[:200], "by": "ai"}
        for n in (said.get("because") or ())[:5] if str(n.get("say") or "").strip()]
    state["reply"] = " ".join(str(said.get("reply") or "").split())[:300] or None


def _settle_sheet(record, ids, said, image_of, note):
    state = _state(record)
    if not isinstance(said, dict) or (state["sheet"] and state["sheet"]["by"] == "user" and not note):
        return
    path = ids["sheet"].get(str(said.get("file") or "").strip())
    sheet = sheet_rows(record, path) if path else None
    if sheet is None:
        return
    rows = {}
    for pair in said.get("rows") or ():
        project, at = image_of(pair.get("image")), pair.get("row")
        if project is not None and isinstance(at, int) and 1 <= at <= len(sheet["rows"]):
            rows[project["image"]["path"]] = at - 1
    if not rows:
        return
    key = str(said.get("names_the_image") or "")
    held = state["sheet"]
    if held and held["path"] == path and not note:
        rows = {**rows, **held["rows"]}  # the rows a rule was sure of stay
    state["sheet"] = {"path": path, "key": key if key in sheet["columns"] else sheet["columns"][0], "rows": rows,
                      "by": "ai"}


def _settle_columns(record, ids, said):
    state = _state(record)
    for path, reading in state["tables"].items():
        mine = [c for c in said if ids["table"].get(str(c.get("file") or "").strip()) == path]
        if not mine or reading.get("format") == "anndata":
            continue
        markers, roles = list((state["columns"].get(path) or {}).get("markers") or reading["markers"]), {}
        allowed = set(markers) | set(reading["markers"]) | set(reading["columns"])
        for item in mine:
            name, what = str(item.get("column") or ""), item.get("is")
            if name not in allowed:
                continue
            if what == "marker" and name not in markers and (name in reading["numeric"] or name in reading["markers"]):
                markers.append(name)
            elif what != "marker" and name in markers:
                markers.remove(name)
            if what in _ROLE and not reading["tool"] and name in reading["columns"]:
                roles[_ROLE[what]] = name
        correct_columns(record, path, {"markers": markers, "roles": roles}, by="ai")


def correct_columns(record, path, wanted, *, by="user") -> None:
    """Keep a table's corrected markers and columns. A table a known tool wrote
    keeps that tool's cell id and position; its markers can still be chosen."""
    state = _state(record)
    reading = state["tables"].get(path)
    if reading is None:
        raise ValueError("That table is not in this folder.")
    held = dict(state["columns"].get(path) or {"by": by})
    if wanted.get("measure") and list(wanted["measure"]) in reading["measures"] and wanted["measure"] != reading["measure"]:
        from plexora.server.models import table_tidy

        # Another measurement of the same markers: which there are may differ.
        layout = table_tidy.layout_of(path, reading["format"], measure=tuple(wanted["measure"]))
        reading["measure"], reading["markers"] = list(layout.measure), [m.name for m in layout.markers]
        held.pop("markers", None)
        held["measure"] = reading["measure"]
    allowed = [*reading["markers"], *(c for c in reading["columns"] if c not in reading["markers"])]
    if wanted.get("markers") is not None:
        chosen = {str(m) for m in wanted["markers"]}
        held["markers"] = [m for m in allowed if m in chosen]
    roles = {k: v for k, v in (wanted.get("roles") or {}).items()
             if k in _ROLE.values() and v in reading["columns"]} if not reading["tool"] else {}
    held["roles"] = {**(held.get("roles") or {}), **roles}
    held["by"] = by
    if held.get("markers") == reading["markers"]:
        held.pop("markers")
    if held.get("markers") is None and not held["roles"] and not held.get("measure"):
        state["columns"].pop(path, None)
    else:
        state["columns"][path] = held


def correct(token, *, sheet=None, columns=None) -> None:
    """A person's own choice of the sheet's column (`{"path", "key"}`, or
    `{"off": true}`) and of a table's columns (`{path: {"markers", "roles"}}`)."""
    from plexora.server.models import dataset_scan

    record = dataset_scan.get_scan(token)
    if record is None:
        raise KeyError(token)
    state = _state(record)
    if sheet is not None:
        if not isinstance(sheet, dict):
            raise ValueError("`sheet` is an object")
        if sheet.get("off"):
            state.update(sheet=None, no_sheet=True)
        else:
            path = sheet.get("path") or next((e.path for e in sheets(record)), None)
            if path not in {e.path for e in sheets(record)}:
                raise ValueError("That sheet is not in this folder.")
            found = match_sheet(record, dataset_scan.plan_for(token), path, sheet.get("key"))
            if found is None or not found["rows"]:
                raise ValueError("No image here is named by that column.")
            state.update(sheet=found, no_sheet=False)
        state["notes"] = [n for n in state["notes"] if n["about"] != "sheet"]
    for path, wanted in (columns or {}).items():
        correct_columns(record, path, wanted or {})


# -- what the page draws, and what is made --------------------------------------------------------


def _count(k, word) -> str:
    return f"{k:,} {word}{'' if k == 1 else 's'}"


def _lines(record, plan, state) -> list:
    """The reasons under the table: the AI's own, then what the rules and the cells say."""
    notes = [dict(n) for n in state["notes"]]
    entry = lambda path: getattr(_entry(record, path), "name", path)  # noqa: E731
    checks = [state["checks"][p["image"]["path"]] for p in plan["projects"] if p["image"]["path"] in state["checks"]]
    by_cells = sum(1 for p in plan["projects"] if p.get("mask") and
                   (state["placed"].get(p["mask"].get("path")) or {}).get("by") == "cells")
    if by_cells and not any(n["about"] == "masks" and n["by"] == "ai" for n in notes):
        notes.append({"about": "masks", "by": "cells",
                      "say": "Masks: matched by where the cells sit." if by_cells == len(checks)
                      else f"Masks: {by_cells} matched by where the cells sit."})
    if checks:
        on = sum(1 for c in checks if c["sits"])
        said = ("Cells sit on their mask in all " + str(on) + "." if on == len(checks) > 1 else
                "The cells sit on the mask." if on == len(checks) else
                f"Cells sit on their mask in {on} of {len(checks)}.")
        notes.append({"about": "masks", "by": "cells", "say": said})
    for project in plan["projects"]:
        check = state["checks"].get(project["image"]["path"])
        if check and not check["sits"]:
            notes.append({"about": "masks", "by": "cells", "warning": True, "project": project["id"],
                          "say": f"{project['name']}: only {round(100 * check['share'])}% of the cells looked at sit on "
                                 "the mask."})
    used = state["sheet"]
    if used and used["by"] != "ai" and not any(n["about"] == "sheet" for n in notes):
        notes.append({"about": "sheet", "by": "rule",
                      "say": f"Sample details: from {entry(used['path'])}, by its column {used['key']}."})
    if used and len(used["rows"]) < len(plan["projects"]):
        without = [p["name"] for p in plan["projects"] if p["image"]["path"] not in used["rows"]]
        notes.append({"about": "sheet", "by": "rule", "say": f"Not in {entry(used['path'])}: {_some(without)}."})
    bare = [p["name"] for p in plan["projects"] if not p.get("mask")]
    if bare and len(bare) < len(plan["projects"]):
        notes.append({"about": "masks", "by": "rule",
                      "say": f"{_some(bare)} {'has' if len(bare) == 1 else 'have'} no mask. "
                             f"{'It' if len(bare) == 1 else 'They'} can go in without one."})
    return notes


def _some(names, most=3) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _cells(state, project):
    table = project.get("table")
    reading = state["tables"].get((table or {}).get("path"))
    if not reading:
        return None
    value = (table.get("subset") or {}).get("value")
    return reading["images"].get(value if value is None else str(value).strip())


def _reading(record, path, reading, plan, state) -> dict:
    """One table's columns as the page shows them."""
    fixed = state["columns"].get(path) or {}
    using = [p for p in plan["projects"] if (p.get("table") or {}).get("path") == path]
    checks = [state["checks"][p["image"]["path"]] for p in using if p["image"]["path"] in state["checks"]]
    roles = {**reading["roles"], **(fixed.get("roles") or {})}
    markers = fixed.get("markers") or reading["markers"]
    on, agree = sum(c["share"] >= ON_MASK for c in checks), sum(c["ids"] for c in checks)
    if roles.get("cell_id") and (not reading["tool"] or (agree and agree == len(checks))):
        ids = "table"
    elif on:
        ids = "mask"
    else:
        ids = "table" if roles.get("cell_id") and reading["tool"] and not checks else "row"
    return {"path": path, "name": getattr(_entry(record, path), "name", path), "tool": reading["tool"],
            "format": reading["format"], "measure": reading["measure"], "measures": reading["measures"], "markers": markers[:500],
            "n_markers": len(markers), "read_as": reading["markers"][:500],
            "columns": [c for c in reading["columns"] if c not in reading["markers"]][:500]
            if not reading["tool"] else [],
            "details": reading["details"], "roles": roles, "unit": reading["unit"],
            "cells": sum(reading["images"].values()) or None,
            "cell_id": {"from": ids, "column": roles.get("cell_id"), "on_mask": on, "checked": len(checks)},
            "by": fixed.get("by"), "unknown": unknown_markers({**reading, "markers": markers})[:20]}


def dress(record, plan) -> dict:
    """The plan with `arrange` beside it: what this module decided, for the page."""
    state = _state(record)
    out = dict(plan)
    found = [e for e in record.inventory.ordered() if e.modality in ("sheet", "workbook")]
    aside = {e.path for e in found}
    if aside:
        out["unrecognised"] = [u for u in plan["unrecognised"] if u["path"] not in aside]
    by_id = {}
    projects = []
    for project in plan["projects"]:
        project = dict(project)
        for slot in SLOTS:
            held = project.get(slot)
            mark = state["placed"].get((held or {}).get("path"))
            if held and mark and held.get("user") and mark["project"] == project["id"]:
                project[slot] = {**held, "by": mark["by"], "reasons": [
                    "its cells sit on it" if mark["by"] == "cells" else "matched by BioCognia Intelligence"]}
        by_id[project["id"]] = {"cells": _cells(state, project),
                                "on_mask": (state["checks"].get(project["image"]["path"]) or {}).get("share")}
        projects.append(project)
    out["projects"] = projects
    placed = {p["table"]["path"] for p in projects if p.get("table") and p["table"].get("path")}
    used = state["sheet"]
    out["arrange"] = {
        **status(record.token), "read": state["read"], "asked": state["asked"], "problem": state["problem"],
        "reply": state["reply"], "name": state["name"],
        "needs": needs(record, plan) if state["read"] else [],
        "sheets": [{"path": e.path, "name": e.name, "detail": e.detail, "columns": list(e.columns),
                    "used": bool(used and used["path"] == e.path)} for e in found if e.modality == "sheet"],
        "sheet": {k: used[k] for k in ("path", "key", "by")} | {"matched": len(used["rows"])} if used else None,
        "samples": samples(record, plan),
        "tables": [_reading(record, path, reading, plan, state) for path, reading in state["tables"].items()
                   if path in placed and reading.get("roles")],
        "projects": by_id, "notes": _lines(record, plan, state) if state["read"] else [],
    }
    return out


def into_specs(record, plan) -> dict:
    """`{project id: spec keys}`: each table's corrected columns, as `create_project` takes them."""
    state = _state(record)
    out = {}
    for project in plan["projects"]:
        fixed = state["columns"].get((project.get("table") or {}).get("path"))
        if fixed and not project.get("existing"):
            extra = {**(fixed.get("roles") or {})}
            for key in ("markers", "measure"):
                if fixed.get(key):
                    extra[key] = list(fixed[key])
            out[project["id"]] = extra
    return out


def for_build(token, plan) -> dict:
    """What a build adds to the plan: `{"specs", "samples", "placed"}`."""
    from plexora.server.models import dataset_scan

    record = dataset_scan.get_scan(token)
    if record is None:
        raise KeyError(token)
    state = _state(record)
    ai = [path for path, mark in state["placed"].items() if mark["by"] == "ai"]
    return {"specs": into_specs(record, plan), "samples": samples(record, plan), "by_ai": ai,
            "sheet": (state["sheet"] or {}).get("path")}


#: What the page says where the notebook's words are about its conversation.
_SAYS = {"out": "No AI credits remaining. Choose what is missing below, or add credits.",
         "never": "No AI credits yet. Choose what is missing below, or add credits.",
         "offline": "BioCognia Intelligence could not be reached. Choose what is missing below.",
         "failed": "BioCognia Intelligence did not answer. Try again, or choose below."}


def ai_state(*, refresh=False) -> dict:
    """`{available, state, can_send, message, credits, share, ...}`: whether a
    folder can be arranged by BioCognia Intelligence here. Without a licence
    that carries it nothing is shown and the rules arrange alone."""
    from plexora import _work
    from plexora.ai import credits

    if _work.mode() == "cooperative" or not credits.entitled():
        return {"available": False}
    said = credits.state(refresh=refresh)
    return {"available": True, **said, "message": _SAYS.get(said["state"], said["message"])}


# -- as a background task ------------------------------------------------------------------------------


def start(token, *, note=None, ask=True, gateway=None) -> None:
    from plexora.server.models import dataset_scan, layer_jobs

    record = dataset_scan.get_scan(token)
    if record is None:
        raise KeyError(token)
    if dataset_scan.status(token)["pending"]:
        raise RuntimeError("The folder is still being read.")
    state = _state(record)
    with record.lock:
        if status(token)["status"] == "pending":
            raise RuntimeError("This folder is being arranged.")
        state["seq"] += 1
        task = f"{token}/{state['seq']}"

    def work(stage, report, cancel):
        run(token, note=note, ask=ask, gateway=gateway, stage=stage, report=report, cancel=cancel)

    layer_jobs.start_task(TASK_OWNER, task, work, stages=STAGES, cancel=threading.Event())


def status(token) -> dict:
    from plexora.server.models import dataset_scan, layer_jobs

    record = dataset_scan.get_scan(token)
    if record is None:
        raise KeyError(token)
    seq = _state(record)["seq"]
    held = layer_jobs.tasks(TASK_OWNER, prefix=f"{token}/").get(f"{token}/{seq}") or {}
    return {"status": held.get("status", "idle") if seq else "idle", "stage_label": held.get("stage_label"),
            "error": held.get("error")}
