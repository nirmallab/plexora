"""The names of a spatial result's values are read for the page while steps run (2026-12-28): a file the page holds open
for reading makes the step's write fail with "Another program has the data file open"."""
import threading

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import results, tools, working


@pytest.fixture
def work(tmp_path):
    path = tmp_path / "t.h5ad"
    data = ad.AnnData(np.zeros((2, 1), "float32"))
    data.uns["hot_samples"] = pd.DataFrame({"T": [0.1, 0.2], "B": [0.3, 0.4]}, index=["a", "b"])
    data.write_h5ad(path)
    tools._VALUE_COLUMNS.clear()
    return {"path": str(path)}


def test_the_names_are_read_once_per_version_of_the_file(work, monkeypatch):
    assert tools._value_columns(work, "hot", False) == ["T", "B"]
    monkeypatch.setattr(results, "_samples_frame", lambda *a: pytest.fail("read again"))
    assert tools._value_columns(work, "hot", False) == ["T", "B"]


def test_a_file_a_step_is_writing_is_never_opened(work, monkeypatch):
    tools._value_columns(work, "hot", False)
    held, done = threading.Event(), threading.Event()

    def step():
        with working.writing(work["path"]):
            data = ad.read_h5ad(work["path"])
            data.uns["hot_samples"] = pd.DataFrame({"T": [0.1]}, index=["a"])
            data.write_h5ad(work["path"])
            held.set()
            done.wait(10)

    thread = threading.Thread(target=step)
    thread.start()
    held.wait(10)
    with monkeypatch.context() as m:
        m.setattr(results, "_samples_frame", lambda *a: pytest.fail("opened beside the step's write"))
        assert tools._value_columns(work, "hot", False) == ["T", "B"]  # as last read
        assert tools._value_columns(work, "never read", False) == []
    done.set()
    thread.join()
    assert tools._value_columns(work, "hot", False) == ["T"]


def test_a_result_that_is_gone_has_no_names(work):
    assert tools._value_columns(work, "gone", False) == []
