"""A sheet of sample details: one row per image, patient or core, never per cell.

`samples.csv` or an Excel sheet beside a study's images says which patient each
is from and how they responded. This reads one, tells it from a cell table, and
finds the column that names the images when a rule can be sure of it. When the
sheet names them another way ("Core 1" is `MEL_core01`, a patient has three
cores), `arrange` asks, or the user chooses the column.
"""

from __future__ import annotations

import re
from pathlib import Path

#: More rows than this is no list of samples.
MAX_ROWS = 5_000
#: A sheet this short may name its rows by a column of any name.
SHORT_ROWS = 500
#: A sheet larger than this is not opened.
MAX_BYTES = 5_000_000
#: The most details kept.
MAX_COLUMNS = 40
EXCEL_SUFFIXES = (".xlsx", ".xlsm")
_NAME = re.compile(r"[^A-Za-z0-9_ .-]+")


def is_excel(path) -> bool:
    return str(path).lower().endswith(EXCEL_SUFFIXES)


def looks_like_one(columns, rows) -> bool:
    """Whether a table lists samples rather than cells: a short one whose
    header names no position, no cell and no tool."""
    from spatialbridge.tables import recognize

    from plexora.server.models.adapters.classify import guess_roles

    names = [str(c) for c in columns if str(c).strip()]
    if len(names) < 2 or not 0 < rows <= MAX_ROWS or "id" in names:
        return False
    roles = guess_roles(names)
    if roles.get("cell_id") or (roles.get("x") and roles.get("y")):
        return False
    layout = recognize(names, numeric=[])
    return layout is None or not layout.markers


def read(path) -> dict | None:
    """`{"columns": [...], "rows": [[text, ...], ...]}`, or None for a file
    that is not a small sheet with a header. Values are the text as written."""
    from plexora.server.utils import channel_file

    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        grid = channel_file.read_grid(path=path)
    except (OSError, channel_file.ChannelFileError):
        return None
    grid = [[str(cell or "").strip() for cell in row] for row in grid]
    grid = [row for row in grid if any(row)]
    if len(grid) < 2 or len(grid) - 1 > MAX_ROWS:
        return None
    columns, seen = [], set()
    for name in grid[0]:
        said, n = name, 2
        while said and said in seen:
            said, n = f"{name}_{n}", n + 1
        seen.add(said)
        columns.append(said)
    held = [i for i, name in enumerate(columns) if name]
    return {"columns": [columns[i] for i in held],
            "rows": [[row[i] if i < len(row) else "" for i in held] for row in grid[1:]]}


def detail_name(name) -> str:
    """A sheet's column as a column of the data: letters, digits, spaces, `_`, `.` and `-`."""
    said = re.sub(r"[\s_]+$|^[\s_]+", "", re.sub(r"\s+", " ", _NAME.sub(" ", str(name)))) or "detail"
    return (said if re.match(r"[A-Za-z_]", said) else f"_{said}")[:64]


#: Words of a column that names the people or animals the images are from.
_WHO = {"patient", "case", "subject", "donor", "participant", "mouse", "animal", "block", "file", "filename"}


def names_samples(sheet) -> bool:
    """Whether a column of images, samples or patients is there with a value
    of its own on every row: what a cell table with an image column never has.

    A patient with several rows is named by another column in a short sheet
    (`Position, Patient, Time`: A-1, A-2 of P01), when that one says a word of
    its own on every row."""
    from spatialbridge.grouping.match import is_likely_image_identifier_name

    who, own = False, False
    for i, name in enumerate(sheet["columns"]):
        values = [row[i] for row in sheet["rows"] if row[i]]
        each = bool(values) and len(set(values)) == len(values)
        if is_likely_image_identifier_name(name) or _WHO & set(re.findall(r"[a-z]+", name.lower())):
            if each:
                return True
            who = True
        elif each and len(values) == len(sheet["rows"]) and all(re.search(r"[A-Za-z]", v) for v in values):
            own = True
    return who and own and len(sheet["rows"]) <= SHORT_ROWS


def sheet_at(path) -> dict | None:
    """`read`, for a file that is a sheet of samples; None for any other."""
    found = read(path)
    if found is None or not looks_like_one(found["columns"], len(found["rows"])):
        return None
    return found if names_samples(found) else None


# -- which row is which image ---------------------------------------------------------


def _tokens(name):
    from spatialbridge.grouping.names import id_tokens
    from spatialbridge.tables.names import image_label

    return list(id_tokens(image_label(name)))


def _own_words(names: dict) -> dict:
    """What is left of each image's name without the words all of them share:
    `TMA7_core01` and `TMA7_core02` differ by 1 and 2."""
    tokens = {key: _tokens(found[0]) for key, found in names.items() if found}
    lengths = {len(t) for t in tokens.values()}
    if len(tokens) < 2 or len(lengths) != 1:
        return {}
    varying = [i for i in range(lengths.pop()) if len({t[i] for t in tokens.values()}) > 1]
    return {key: [t[i] for i in varying] for key, t in tokens.items()}


def match_column(sheet, column, names) -> dict:
    """`{image: row}` for the images whose name one value of `column` says.

    `names` is `{image: [what it is called, ...]}`. Values are compared as
    names are everywhere (`subset_match`), and a bare number only against what
    tells the images apart, under a column named for what the number counts.
    A value on two rows says nothing about which is meant.
    """
    from spatialbridge.grouping.match import is_likely_image_identifier_name, subset_match

    at = sheet["columns"].index(column)
    values = [row[at] for row in sheet["rows"]]
    once = {v: i for i, v in enumerate(values) if v and values.count(v) == 1}
    if not once:
        return {}
    found = {}
    if all(re.fullmatch(r"\d+", v) for v in once):
        own = _own_words(names)
        words = {t for found_names in names.values() for t in _tokens(found_names[0]) if isinstance(t, str)}
        if not own or not is_likely_image_identifier_name(column) or not words & set(_tokens(column)):
            return {}
        by_number = {int(v): i for v, i in once.items()}
        for key, left in own.items():
            if len(left) == 1 and left[0] in by_number:
                found[key] = by_number[left[0]]
        return found
    for key, called in names.items():
        value = subset_match(list(once), called)
        if value is not None:
            found[key] = once[value]
    return found


def match(sheet, names) -> dict | None:
    """`{"key": column, "rows": {image: row}}` by the column that names the
    most images, or None when no column names at least half of them."""
    best = None
    for column in sheet["columns"]:
        rows = match_column(sheet, column, names)
        if rows and (best is None or len(rows) > len(best["rows"])):
            best = {"key": column, "rows": rows}
    return best if best is not None and 2 * len(best["rows"]) >= len(names) else None
