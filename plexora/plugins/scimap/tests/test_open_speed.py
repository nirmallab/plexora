"""The notebook opens fast: a column's colours come from its distinct values, and answer exactly what
every cell's values answered."""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import palette  # noqa: E402

# -- columns -----------------------------------------------------------------------------------------------------

N = 30_000


def _columns():
    """Label columns of every kind the working file holds, each on many cells."""
    rng = np.random.default_rng(7)
    out = {}
    cats = [f"type_{i}" for i in range(12)]
    out["categorical, unused categories, missing"] = pd.Series(pd.Categorical(
        np.where(rng.random(N) < 0.1, None, rng.choice(cats[:9], N)), categories=cats + ["never", "Z"]))
    out["categorical, numeric-looking"] = pd.Series(pd.Categorical(rng.integers(0, 40, N).astype(str)))
    out["categorical, ordered"] = pd.Series(pd.Categorical(rng.choice(["lo", "mid", "hi"], N),
                                                           categories=["lo", "mid", "hi"], ordered=True))
    out["categorical, integer categories"] = pd.Series(pd.Categorical(rng.integers(0, 12, N)))
    out["categorical, 40 groups (past every palette)"] = pd.Series(pd.Categorical(
        rng.choice([f"g{i}" for i in range(40)], N)))
    out["categorical, all missing"] = pd.Series(pd.Categorical([None] * N, categories=["a", "b"]))
    text = rng.choice(["tumour", "stroma", "10", "9", "1.0", "01", "A", "a"], N).astype(object)
    text[rng.random(N) < 0.05] = np.nan
    text[rng.random(N) < 0.02] = None
    out["object text, NaN and None"] = pd.Series(text, dtype=object)
    out["str dtype, missing"] = pd.Series(np.where(rng.random(N) < 0.1, None, rng.choice(["x", "y", "2", "10"], N)),
                                          dtype="str")
    out["string dtype, NA"] = pd.Series(pd.array(np.where(rng.random(N) < 0.1, None,
                                                          rng.choice(["p", "q"], N)), dtype="string"))
    out["bool"] = pd.Series(rng.random(N) < 0.3)
    out["nullable boolean"] = pd.Series(pd.array(np.where(rng.random(N) < 0.1, None, rng.random(N) < 0.5),
                                                 dtype="boolean"))
    mixed = rng.choice(["a", "b"], N).astype(object)
    mixed[:3] = [1, 1.0, True]
    out["object, mixed types (kept whole)"] = pd.Series(mixed, dtype=object)
    return out


@pytest.mark.parametrize("name", list(_columns()))
def test_colours_from_distinct_values_are_the_colours_from_every_cell(name):
    series = _columns()[name]
    small = palette.distinct(series)
    assert len(small) <= len(series)
    before = palette.assign(series)
    after = palette.assign(small)
    assert list(after.items()) == list(before.items())
    # A stored palette of the right length is honoured the same way.
    stored = [f"#{i:06x}" for i in range(len(before))]
    assert list(palette.assign(small, stored).items()) == list(palette.assign(series, stored).items())


@pytest.mark.parametrize("name", list(_columns()))
def test_colours_from_distinct_values_match_without_scimappro_too(name, monkeypatch):
    """The rule by hand, when SCIMAP Pro's theme cannot be imported, sees the same names."""
    monkeypatch.setitem(sys.modules, "scimappro.pl._theme", None)
    series = _columns()[name]
    assert list(palette.assign(palette.distinct(series)).items()) == list(palette.assign(series).items())


def test_only_the_mixed_object_column_is_kept_whole():
    columns = _columns()
    kept = [name for name, series in columns.items() if palette.distinct(series) is series]
    assert kept == ["object, mixed types (kept whole)"]
