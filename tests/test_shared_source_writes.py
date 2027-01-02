"""Several projects reading one file -- a cohort's .h5ad, each project its own
image's rows -- and saving into it: the lock they share, the Segmentation QC
summary kept per image, a notebook's to_disk writing only its rows, and a
folder of samples picked where one sample was expected."""

import json
import os

import numpy as np
import pytest

from plexora.server.utils import source_writes
from tests.helpers import use_data_root

ad = pytest.importorskip("anndata")
pd = pytest.importorskip("pandas")


# -- the lock -------------------------------------------------------------------

def test_one_file_is_one_lock_however_it_is_spelled(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "data")
    target = tmp_path / "cohort.h5ad"
    target.write_bytes(b"")
    alias = tmp_path / "alias.h5ad"
    os.symlink(target, alias)
    assert source_writes.locked(target) is source_writes.locked(str(alias))
    assert source_writes.locked(target) is not source_writes.locked(tmp_path / "other.h5ad")


def test_the_lock_is_reentrant_and_its_file_is_under_the_data_root(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "data")
    target = tmp_path / "reentrant.h5ad"
    lock = source_writes.locked(target)
    with lock:
        with source_writes.locked(target):
            assert lock._depth == 2
            assert lock._handle is not None
            assert str(tmp_path / "data") in lock._handle.name
    assert lock._depth == 0


def test_another_process_waits_for_the_lock(tmp_path, monkeypatch):
    """flock across processes: a child asking for the same file's lock gets it
    only once this process lets go."""
    import subprocess
    import sys
    import time

    data = tmp_path / "data"
    use_data_root(monkeypatch, data)
    target = tmp_path / "shared.h5ad"
    child = ("import sys, time; from plexora import paths; "
             "from plexora.server.utils import source_writes as s; "
             "lock = s.locked(sys.argv[1]); print('ready', flush=True); "
             "t = time.monotonic(); lock.acquire(); "
             "print(round(time.monotonic() - t, 2)); lock.release()")
    env = {**os.environ, "PLEXORA_DATA_PATH": str(data), "PLEXORA_TELEMETRY": "off"}
    with source_writes.locked(target):
        process = subprocess.Popen([sys.executable, "-c", child, str(target)],
                                   stdout=subprocess.PIPE, text=True, env=env)
        # Its clock starts once Python and Plexora have loaded, however long a busy machine takes.
        assert process.stdout.readline().strip() == "ready"
        time.sleep(1.5)
        assert process.poll() is None
    waited = float(process.communicate(timeout=60)[0].strip())
    assert waited >= 1.0


# -- Segmentation QC, per image ------------------------------------------------

def _seg_body(fingerprint, threshold):
    return {"version": "3", "fingerprint": fingerprint, "dna_channel": "DNA",
            "created_at": "now", "thresholds": json.dumps({"z": threshold}),
            "summary": json.dumps({"n": 1})}


def test_segmentation_qc_keeps_every_image_s_summary():
    from plexora.plugins.qc.server.source_write import _seg_uns_merged

    first = _seg_uns_merged(None, _seg_body("fa", 2.0), "A")
    second = _seg_uns_merged(first, _seg_body("fb", 3.0), "B")
    images = json.loads(second["images"])
    assert sorted(images) == ["A", "B"]
    assert images["A"]["fingerprint"] == "fa"
    assert json.loads(images["B"]["thresholds"]) == {"z": 3.0}
    # The single-image fields are the latest write's, as before.
    assert second["fingerprint"] == "fb" and second["image"] == "B"
    # Rewriting A keeps B.
    again = json.loads(_seg_uns_merged(second, _seg_body("fa2", 2.5), "A")["images"])
    assert again["A"]["fingerprint"] == "fa2" and again["B"]["fingerprint"] == "fb"


def test_segmentation_qc_of_another_version_starts_over():
    from plexora.plugins.qc.server.source_write import _seg_uns_merged

    old = {**_seg_body("old", 1.0), "version": "2",
           "images": json.dumps({"Z": {"fingerprint": "old"}})}
    merged = _seg_uns_merged(old, _seg_body("new", 2.0), "A")
    assert list(json.loads(merged["images"])) == ["A"]


# -- a notebook's to_disk ------------------------------------------------------

def _cohort():
    obs = pd.DataFrame({"imageid": ["A", "A", "B", "C"]},
                       index=[f"c{i}" for i in range(4)])
    return ad.AnnData(np.arange(8, dtype=np.float32).reshape(4, 2), obs=obs,
                      var=pd.DataFrame(index=["m0", "m1"]))


def test_to_disk_with_a_subset_writes_only_that_image_s_rows():
    from plexora.datasource import _rows_for

    cohort = _cohort()
    rows = _rows_for(cohort, "imageid", "A")
    assert list(rows.obs_names) == ["c0", "c1"]
    assert _rows_for(cohort, None, None) is cohort


def test_to_disk_refuses_a_subset_that_names_no_row():
    from plexora.datasource import _rows_for

    with pytest.raises(ValueError, match="no row"):
        _rows_for(_cohort(), "imageid", "Z")
    with pytest.raises(ValueError, match="not a column"):
        _rows_for(_cohort(), "sample", "A")


# -- a folder of samples picked where one sample was expected -------------------

def _cohort_folder(root):
    for name in ("registration", "segmentation", "quantification"):
        (root / name).mkdir(parents=True)
    return root


def test_import_sample_marks_a_local_folder_of_folders_as_a_dataset(tmp_path):
    from plexora.server.models import import_proposal

    folder = _cohort_folder(tmp_path / "cohort")
    proposal = import_proposal.inspect_paths([str(folder)])
    [entry] = proposal.unrecognised
    assert entry["dataset"] is True
    assert "New Dataset" in entry["reason"]


def test_an_empty_folder_is_still_nothing_to_read(tmp_path):
    from plexora.server.models import import_proposal

    folder = tmp_path / "empty"
    folder.mkdir()
    [entry] = import_proposal.inspect_paths([str(folder)]).unrecognised
    assert entry["dataset"] is False


def test_a_script_importing_a_cohort_folder_is_told_the_dataset_call(tmp_path, monkeypatch):
    import plexora
    from plexora.server.models import import_sample

    use_data_root(monkeypatch, tmp_path / "data")
    folder = _cohort_folder(tmp_path / "cohort")
    with pytest.raises(import_sample.FolderOfSamples, match="create_dataset_from_directory"):
        plexora.import_sample(str(folder))
