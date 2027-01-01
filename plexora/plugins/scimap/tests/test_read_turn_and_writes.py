"""A page's read and a step's write of one working file (2027-01-01). HDF5 lets a read open beside a writer and refuses
a writer while a read is open, so a read that began beside one write and was still open when the next one began made
that write fail with "Another program has the data file open"."""
import threading
import time

import h5py
import numpy as np
import pytest

from plexora.plugins.scimap.server import working


@pytest.fixture
def path(tmp_path):
    made = tmp_path / "t.h5ad"
    with h5py.File(made, "w") as root:
        root["a"] = np.arange(3)
    return str(made)


def test_hdf5_refuses_a_write_beside_an_open_read_and_not_a_read_beside_a_write(path):
    """What the rule rests on."""
    with h5py.File(path, "r+"), h5py.File(path, "r") as read:
        assert list(read["a"][()]) == [0, 1, 2]
    with h5py.File(path, "r"), pytest.raises(OSError, match="already open"):
        h5py.File(path, "r+")


def test_a_read_that_meets_a_short_write_waits_for_it_and_then_holds_the_file(path):
    order, started = [], threading.Event()

    def write():
        with working.writing(path):
            started.set()
            time.sleep(0.3)
            order.append("written")

    writer = threading.Thread(target=write)
    writer.start()
    started.wait(5)
    with working.read_turn(path):
        order.append("read")
        held = []
        other = threading.Thread(target=lambda: held.append(working.read_lock(path, wait=0)))
        other.start()
        other.join()
        assert held == [None], "the read holds the file's lock: no write starts beside it"
    writer.join()
    assert order == ["written", "read"]


def test_a_write_waits_for_a_read_that_began_beside_the_write_before_it(path, monkeypatch):
    monkeypatch.setattr(working, "SHORT_WRITE", 0.0)    # the write before it is a long one: the read goes on beside it
    reading, first_done, failed = threading.Event(), threading.Event(), []

    def first():
        with working.writing(path):
            reading.wait(5)
        first_done.set()

    def read():
        with working.read_turn(path), h5py.File(path, "r") as root:
            reading.set()
            first_done.wait(5)
            time.sleep(0.3)    # still open when the next write begins
            assert root["a"].shape == (3,)

    threads = [threading.Thread(target=first), threading.Thread(target=read)]
    for t in threads:
        t.start()
    first_done.wait(5)
    try:
        with working.writing(path), h5py.File(path, "r+") as root:
            root["b"] = 1
    except OSError as exc:
        failed.append(str(exc))
    for t in threads:
        t.join()
    assert failed == [], failed
    with h5py.File(path, "r") as root:
        assert "b" in root


def test_finding_the_workspace_of_a_file_opens_it_in_the_files_turn(tmp_path, monkeypatch):
    """A page's view looks for writes from outside Plexora, which can open the file: without the file's lock, the step
    that began just then could not open it for writing ("Another program has the data file open")."""
    from plexora.plugins.scimap.server import commit

    path = tmp_path / "w.h5ad"
    path.write_bytes(b"")
    held = []

    class Bridge:
        def find(self, asked):
            held.append(working._file_lock(asked)._is_owned())  # noqa: SLF001
            return None

    monkeypatch.setattr(commit, "_bridge", lambda: Bridge())
    monkeypatch.setattr(commit, "_SEEN", {})
    assert commit.workspace(str(path), create=False) is None
    assert commit.outside(str(path)) == []
    assert held == [True, True]
