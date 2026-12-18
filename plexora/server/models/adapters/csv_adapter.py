from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl

from .base import NormalizedDatasource
from .flat_table import read_flat_table


def _mostly_numbers(column) -> bool:
    """Whether a text column is numbers but for a few values (inspection._MOSTLY_NUMERIC)."""
    from .inspection import _MOSTLY_NUMERIC

    text = column.drop_nulls().str.strip_chars()
    text = text.filter(text != "")
    return bool(text.len()) and int(text.cast(pl.Float64, strict=False).is_not_null().sum()) / text.len() >= _MOSTLY_NUMERIC


class CsvAdapter:
    """Adapter for the flat feature-table workflow: CSV and Parquet.

    Takes the project's DataSpec (server/models/project.py): `src` says where
    the file is, `type` says how it is encoded, `roles` say what its columns
    mean. A role the project never recorded is None here, which is why the
    coordinate columns are optional -- a table imported but not yet fully
    described still loads, it just has no usable coordinates until something
    asks the user for them.

    One class for both encodings because only `_read_frame` differs: a Xenium
    `cells.parquet` and the CSV somebody would have exported it to normalize
    identically, which is what `get_adapter("parquet")` returning this is
    saying out loud.
    """

    def __init__(self, spec):
        self.path = Path(spec.src)
        # Which flat encoding, and used by `_read_frame` alone. Defaulted to
        # csv for a caller that hands over a spec-shaped object without one --
        # `MemoryFrameAdapter` reads no file at all, and every DataSpec the
        # config holds has carried a type since before this line existed.
        self.data_type = getattr(spec, "type", None) or "csv"
        self.x_column = spec.roles.x
        self.y_column = spec.roles.y
        self.id_field = spec.roles.cell_id
        self.celltype_column = spec.roles.celltype
        # Every role, not only the four above: `_normalize` has to know whether
        # anything names a column of the file that the row number replaces.
        self.roles = spec.roles.to_dict()
        # The marker/metadata split the user confirmed at import. A CSV header
        # does not draw that line itself, which is the whole reason the
        # classification screen exists -- so this is the only thing that knows
        # Area and Eccentricity are measurements rather than stains.
        self.marker_columns = list(spec.columns.markers)
        # Explicit opt-in only -- no heuristic guessing at whether the values
        # "look" already transformed. Same contract as AnnDataAdapter, which is
        # where this used to be honoured and only there: a CSV kept the flag
        # and read straight past it, so a user who asked for the transform got
        # a project that said it was transformed and was not.
        self.apply_log_transform = bool(spec.is_transformed)

    def read_obs_column(self, name: str):
        """Always None: a flat table's table IS the file.

        There is no second place to look -- `load_table()` reads every column,
        so anything a caller could ask for is already in `frame()`. Returning
        None says "nothing to add here", which is what lets the caller treat a
        column that is missing from both as genuinely unknown rather than as a
        format it forgot to handle.
        """
        return None

    def _read_frame(self) -> pl.DataFrame:
        """The file, as polars read it and before anything is done to it.

        THE format-specific step, and the only one -- the same shape
        `AnnDataAdapter._open_group` has, and for the same reason: a caller
        holding the rows already (`MemoryFrameAdapter`, over a pandas DataFrame
        in a notebook kernel) overrides this and inherits the normalization
        below verbatim, rather than growing a second definition of what a flat
        table means.
        """
        return read_flat_table(self.path, self.data_type)

    def sample_features(self, n: int, seed: int = 0) -> dict:
        """{marker: float32 values} for a seeded sample of at most `n` rows,
        as stored in the file -- no log1p (see AnnDataAdapter.sample_features)."""
        frame = self._read_frame()
        total = frame.height
        take = min(int(n), total)
        rows = np.sort(np.random.default_rng(seed).choice(total, size=take, replace=False)) \
            if take else np.zeros(0, dtype=np.int64)
        out = {}
        for name in self.marker_columns:
            if name in frame.columns:
                # A marker column holding a few text values ("<LOD") reads them as missing.
                values = frame[name].cast(pl.Float32, strict=False).to_numpy()[rows].astype(np.float32, copy=False)
                out[name] = np.where(np.isneginf(values), np.float32(0.0), values)
        return out

    def load_table(self, stage=None, report=None) -> NormalizedDatasource:
        """`stage`/`report` are accepted for signature parity with the other
        adapters. A flat table is read by polars in one call with nothing to
        count inside it, so the stage is announced and the bar moves on entry
        rather than being narrated with numbers this cannot honestly
        produce."""
        if stage is not None:
            stage("preparing")
        return self._normalize(self._read_frame())

    def _normalize(self, df: pl.DataFrame) -> NormalizedDatasource:
        # Manufacture a stable positional 'id' column, mirroring pandas'
        # implicit RangeIndex usage in the code this replaced -- must happen
        # immediately after the read, before any other transform, since
        # downstream code treats 'id' as a stable per-row identity.
        df = self._without_own_id(df)
        df = df.with_row_index("id").with_columns(pl.col("id").cast(pl.Int64))
        numeric_cols = [c for c, dt in df.schema.items() if dt in (pl.Float32, pl.Float64)]
        df = df.with_columns([
            pl.when(pl.col(c) == float("-inf")).then(0).otherwise(pl.col(c)).alias(c)
            for c in numeric_cols
        ])

        feature_columns = self._feature_columns(df)
        # A marker the split filed as numbers whose column holds a few text values ("<LOD", "n.d."):
        # read as numbers, the text as missing (inspection._dtype_of calls such a column numeric).
        text = [c for c in feature_columns if df.schema[c] in (pl.Utf8, pl.String) and _mostly_numbers(df[c])]
        if text:
            df = df.with_columns([pl.col(c).str.strip_chars().cast(pl.Float64, strict=False).alias(c) for c in text])
        if self.apply_log_transform:
            # After the -inf guard above and over the markers only, matching
            # AnnDataAdapter: transforming a coordinate or a cell id would move
            # every cell on the image. Numeric ones at that -- the split is the
            # user's to correct, so a text column can end up in the marker box,
            # and log1p on it is an error rather than a bad number.
            transform = [c for c in feature_columns if df.schema[c].is_numeric()]
            df = df.with_columns([pl.col(c).log1p().alias(c) for c in transform])

        return NormalizedDatasource(
            table=df,
            id_column="id",
            x_column=self.x_column,
            y_column=self.y_column,
            feature_columns=feature_columns,
            celltype_column=self.celltype_column,
        )

    def _without_own_id(self, df: pl.DataFrame) -> pl.DataFrame:
        """The frame without a column of its own called 'id'.

        Real tables carry one -- an exported index, most often -- and polars
        refuses to add the row number under a name the frame already has, so
        the whole table failed to load over a column nobody had asked for.
        Dropped here, the row number takes its place: the same thing the
        AnnData adapter does with an obs column of that name, which is simply
        not part of the table it builds. The file itself is untouched.

        The one case that cannot be decided for the user is a role naming the
        column while its values are not the row number: the role would then
        read the row number instead, silently. That is refused, with what to do.
        """
        if "id" not in df.columns:
            return df
        named = [role for role, column in self.roles.items() if column == "id"]
        if named and not df["id"].cast(pl.Int64, strict=False).equals(
                pl.Series("id", range(df.height), dtype=pl.Int64)):
            raise ValueError(
                f"{self.path.name} has its own column called 'id', and Plexora "
                f"numbers the rows under that name, so it cannot be the "
                f"{' or '.join(role.replace('_', ' ') for role in named)} "
                f"column. Choose another column, or rename it in the file.")
        return df.drop("id")

    def _feature_columns(self, df) -> list[str]:
        """Which columns hold marker intensities.

        The recorded split when there is one, narrowed to columns this file
        actually has: the answer can outlive the file it was given for, and a
        marker naming a column that is gone would be log-transformed into a
        polars error and offered as a gate with no data behind it.

        Everything-but-the-roles is the fallback, for a project registered
        before the classification screen ran. It cannot tell a stain from a
        measurement -- that is what the screen is for -- so it is a last resort
        and not the answer.
        """
        excluded = {"id", self.x_column, self.y_column, self.id_field, self.celltype_column}
        recorded = [c for c in self.marker_columns
                    if c in df.columns and c not in excluded]
        if recorded:
            return recorded
        return [c for c in df.columns if c not in excluded]
