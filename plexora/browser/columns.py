"""A picked CSV's columns, parsed by the page, as the frame polars would read.

On the website a table the user picked is parsed by the page's own workers
(client src/js/node/csv.js): polars in WebAssembly has no threads, and a large
table does not parse at all. What polars would have made of it is fixed here
before the page reads a byte past the head:

- `schema_of(path)` is polars' own reading of the head -- the first 100 rows,
  which is all `pl.read_csv` infers its dtypes from -- as `[[name, dtype],
  ...]`, and `kinds(schema)` what the page parses each column as ("int",
  "num", "str");
- `frame(schema, parsed)` builds the frame from what the page hands back,
  each column cast to the dtype polars chose. A column polars would have
  refused further down (an integer column with a fraction, text in a number
  column) is read as floats and as missing values instead of failing the
  whole table, and `frame` says which in `notes`.

`from_page` asks for less than the whole table when its `spec` says so: `only`
these columns, `as_text` those as the text they were written as, and `keep`
the rows of one value of one column, which is how one image's cells come out
of a study's file without the rest ever reaching Python.

Anything the page cannot match (a dtype other than integers, floats, text and
booleans) makes `schema_of` answer None, and the file is read by polars as
anywhere else.
"""

from __future__ import annotations

import numpy as np
import polars as pl

#: How many rows `pl.read_csv` infers its schema from (its default).
INFER_ROWS = 100


def schema_of(path) -> list | None:
    """`[[name, dtype], ...]` for the CSV at `path`, as `pl.read_csv` would
    type its columns (from the same first rows it infers from); None when a
    column is of a kind the page does not parse."""
    from plexora.server.models.adapters.flat_table import read_flat_table

    head = read_flat_table(path, "csv", n_rows=INFER_ROWS)
    schema = [[name, str(dtype)] for name, dtype in head.schema.items()]
    return schema if kinds(schema) is not None else None


def _kind(dtype: str) -> str | None:
    if dtype.startswith(("Int", "UInt")):
        return "int"
    if dtype.startswith("Float"):
        return "num"
    if dtype in ("String", "Utf8", "Boolean", "Null"):
        return "str"
    return None


def kinds(schema) -> list | None:
    """What the page parses each column of `schema` as; None if one cannot
    be parsed to match."""
    found = [_kind(dtype) for _, dtype in schema]
    return None if None in found else found


def _wanted(spec, schema):
    """`(schema, keep)`: `schema` with a None for each column `spec` does not
    want, and the rows it wants as the page takes them."""
    only, as_text, keep = (getattr(spec, name, None) for name in ("only", "as_text", "keep"))
    names = [name for name, _ in schema]
    wanted = [None if only is not None and name not in only
              else [name, "String" if name in (as_text or ()) else dtype]
              for name, dtype in schema]
    return wanted, {"column": names.index(keep[0]), "value": str(keep[1]).strip()} if keep else None


def frame(schema, parsed: dict) -> tuple[pl.DataFrame, list]:
    """`(frame, notes)` from the page's columns: `parsed` is `{rows, columns:
    [{kind: "num", values, missing, bad, fractions} | {kind: "str", codes,
    dictionary}]}` in `schema`'s order (None in both for a column not asked
    for), arrays as numpy (float64 values, uint8
    missing flags or None, int32 codes with -1 for missing)."""
    from plexora.server.models.adapters.flat_table import MISSING_VALUES

    rows = int(parsed["rows"])
    series = []
    notes = []
    for (name, dtype), column in (
            (named, column) for named, column in zip(schema, parsed["columns"]) if named is not None):
        if column["kind"] == "num":
            values = np.asarray(column["values"], dtype=np.float64)[:rows]
            out = pl.Series(name, values, dtype=pl.Float64)
            missing = column.get("missing")
            if missing is not None and np.any(missing):
                out = out.scatter(np.flatnonzero(np.asarray(missing)[:rows]), None)
            if int(column.get("bad") or 0):
                notes.append(f"{name}: {column['bad']} values that are not numbers, read as missing")
            if _kind(dtype) == "int":
                if int(column.get("fractions") or 0):
                    notes.append(f"{name}: integers with fractions, read as floats")
                else:
                    out = out.cast(getattr(pl, dtype))
            elif dtype != "Float64":
                out = out.cast(getattr(pl, dtype))
        else:
            # `read_flat_table` reads R's `NA` as missing in every column; the
            # page hands it back as text.
            dictionary = [None if value in MISSING_VALUES else value
                          for value in column["dictionary"]]
            codes = np.asarray(column["codes"], dtype=np.int64)[:rows]
            # Missing (-1) points at a null past the dictionary's end.
            index = np.where(codes < 0, len(dictionary), codes)
            out = pl.Series(name, [*dictionary, None], dtype=pl.String).gather(index)
            if dtype == "Boolean":
                out = out.str.to_lowercase().replace_strict(
                    {"true": True, "false": False}, default=None, return_dtype=pl.Boolean)
        series.append(out)
    return pl.DataFrame(series), notes


def from_page(spec, ask) -> pl.DataFrame | None:
    """The frame of a picked CSV, its columns parsed by the page: `ask(path,
    kinds)` hands the page what to parse and returns its columns as `frame`
    takes them, or None; a table not split by commas, or not wanted whole, adds
    how to read it (node/csv.js `Columns`). None here -- not a CSV, a column the page cannot
    type, the page without the file -- and the caller reads the file."""
    import logging

    from plexora.server.models.adapters.flat_table import delimited_options, readable

    if getattr(spec, "type", None) != "csv" or not getattr(spec, "src", None):
        return None
    if str(readable(spec.src)) != str(spec.src):
        return None  # an Imaris export: the table is made of it here, not the file the page holds
    schema = schema_of(spec.src)
    if schema is None:
        return None
    schema, keep = _wanted(spec, schema)
    # The page splits fields on commas and reads points as the decimal mark
    # unless told: read so, any other table comes back with every value missing.
    options = delimited_options(spec.src)
    how = {"separator": options["separator"], "decimalComma": bool(options.get("decimal_comma")), "keep": keep}
    asked = [None if named is None else _kind(named[1]) for named in schema]
    plain = keep is None and options == {"separator": ","}
    parsed = ask(str(spec.src), asked) if plain else ask(str(spec.src), asked, how)
    if parsed is None:
        return None
    built, notes = frame(schema, parsed)
    log = logging.getLogger(__name__)
    log.info("%s: %d rows parsed by the page (%s parts, %s ms)", spec.src, built.height,
             parsed.get("parts"), parsed.get("ms"))
    for note in notes:
        log.warning("%s: %s", spec.src, note)
    return built
