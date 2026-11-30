"""The exported script and the History call, from stored runs alone (A9a). No
SCIMAP Pro run here; `test_export_roundtrip` runs the script for real."""

from __future__ import annotations

import base64
import zlib

import numpy as np

from plexora.plugins.scimap.server import export, notebooks


def test_power_user_10_the_history_call_shows_the_calls_before_and_after():
    effective = {"key": "pp.neighbors", "kwargs": {"nNeighbors": 30, "randomState": 0, "recompute": True},
                 "before": [{"key": "pp.scale", "kwargs": {"layer": "log", "maxValue": 10.0}},
                            {"key": "pp.pca", "kwargs": {"nComps": 12, "useHighlyVariable": False}}],
                 "after": [{"key": "tl.labelCells", "kwargs": {"value": "x", "label": "y", "peer": "p"}}]}
    lines = notebooks._call_text(effective).split("\n")  # noqa: SLF001
    assert lines == ["sm.pp.scale(adata, layer='log', maxValue=10.0)",
                     "sm.pp.pca(adata, nComps=12, useHighlyVariable=False)",
                     "sm.pp.neighbors(adata, nNeighbors=30, randomState=0, recompute=True)",
                     "sm.tl.labelCells(adata, value='x', label='y')"]
    assert notebooks._call_text({"key": None}) == ""  # noqa: SLF001


def test_power_user_02_prepare_casts_to_the_stored_dtype_after_reading():
    run = {"working": {"calls": [{"function": "io.readIntensityTable", "file": "cells.csv", "kwargs": {}}],
                       "dtype": "float32"}}
    lines = export._call_lines({"tool": "prepare"}, run, {})  # noqa: SLF001
    at = lines.index("adata.X = adata.X.astype('float32')")
    assert lines[0].startswith("adata = sm.io.readIntensityTable(") and at > 0
    assert "    adata.layers[_layer] = adata.layers[_layer].astype('float32')" in lines
    assert "    _raw.X = _raw.X.astype('float32')" in lines
    # A file read as it is (io.init) is already the stored type.
    lines = export._call_lines({"tool": "prepare"}, {"working": {"file": "w.h5ad"}}, {})  # noqa: SLF001
    assert not any("astype('float32')" in line for line in lines)


def test_power_user_11_sample_details_are_the_tl_add_metadata_call_that_wrote_them():
    legacy = {"key": "tl.addMetadata", "kwargs": {"metadata": {"columns": ["patient"], "rows": {"a": {"patient": "P1"}}},
                                                  "on": "imageid", "columns": ["patient"], "overwrite": True}}
    document = {"context": {"kind": "project", "id": "a"}, "working": {"image_column": "imageid"},
                "pseudo": [{"id": "c_x", "tool": "sample_details", "key": None, "run": {"effective": legacy}}]}
    from plexora.plugins.scimap.server import pseudo

    document["pseudo"][0]["id"] = pseudo.step_id("sample_details")
    lines = export._sample_lines(document, {}, {})  # noqa: SLF001
    assert lines[1] == "samples = pd.DataFrame([['a', 'P1']], columns=['imageid', 'patient'])"
    assert lines[2] == ("sm.tl.addMetadata(adata, metadata=samples, on='imageid', columns=['patient'], "
                        "overwrite=True, minMatched=0.0, label='plexora_samples', recompute=True)")
    assert export._sample_lines({**document, "pseudo": []}, {}, {}) == []  # noqa: SLF001


def test_rc_6_a_label_cells_run_replays_its_cells_and_says_when_they_are_gone(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import store

    monkeypatch.setattr(store, "notebook_dir", lambda _nb: tmp_path)
    step = {"id": "c_1", "folder": "pseudo/label_cells-hand"}
    (tmp_path / "pseudo" / "label_cells-hand" / "v1").mkdir(parents=True)
    np.savez_compressed(tmp_path / "pseudo" / "label_cells-hand" / "v1" / "cells.npz",
                        rows=np.array([1, 4, 9]), n=np.int64(12))
    runs = [{"version": 1, "effective": {"kwargs": {"cells": "cells.npz", "value": "T", "label": "hand",
                                                    "overwrite": False}}},
            {"version": 2, "effective": {"kwargs": {"cells": "cells.npz", "value": "S", "label": "hand"}}}]
    lines = export._label_lines({"id": "nb"}, "hand", step, runs)  # noqa: SLF001
    assert lines[0] == "# Label cells v1: drawn by hand in Plexora, 3 cells."
    packed = lines[1].split("_cells('")[1].split("'")[0]
    bits = np.unpackbits(np.frombuffer(zlib.decompress(base64.b64decode(packed)), np.uint8), bitorder="little")[:12]
    assert np.flatnonzero(bits).tolist() == [1, 4, 9]
    assert lines[1].endswith(", 12), value='T', label='hand', overwrite=False)")
    assert "its cells were not kept" in lines[2] and lines[3].startswith("# sm.tl.labelCells(")
    # The helper the script defines turns it back into the same mask.
    scope = {}
    exec(export._CELLS_HELPER, scope)  # noqa: S102, SLF001
    assert np.flatnonzero(scope["_cells"](packed, 12)).tolist() == [1, 4, 9]


def test_rc_6_an_undone_label_and_its_undo_are_left_out(monkeypatch):
    runs = [{"run_id": "r1", "status": "done", "version": 1}, {"run_id": "r2", "status": "done", "version": 2},
            {"run_id": "r3", "status": "done", "version": 3, "undoes": "r2"}]
    monkeypatch.setattr(notebooks, "_versions", lambda _nb, _cid: runs)
    document = {"id": "nb", "pseudo": [{"id": "c_1", "tool": "label_cells", "key": "hand"},
                                        {"id": "c_2", "tool": "sample_details", "key": None}]}
    [(column, _step, kept)] = export._label_runs(document)  # noqa: SLF001
    assert column == "hand" and [r["run_id"] for r in kept] == ["r1"]


def test_adv_qa_r4_11_the_scimap_file_holds_no_data_or_lineage_paths():
    document = {"working": {"path": "/x/w.h5ad"}, "label_undo": {"column": "hand"},
                "data": [{"id": "d_c_1", "path": "/x/sub.h5ad"}],
                "cells": [{"id": "c_1", "run": {"effective": {"data": {"id": "d_c_1", "path": "/x/sub.h5ad"},
                                                              "kwargs": {"outputDir": "/x/sub.h5ad"}},
                                                "lineage": {"file": "/x/w.h5ad", "reads": []},
                                                "previous": {"lineage": {"file": "/x/w.h5ad"}}}}]}
    clean = export._public_document(document)  # noqa: SLF001
    assert "/x/" not in str(clean) and "label_undo" not in clean


def test_adv_qa_r4_11_import_remaps_every_reference_to_a_step_id():
    document = {"cells": [{"id": "c_0000000a", "tool": "subset"},
                          {"id": "c_0000000b", "tool": "distance", "data_id": "d_c_0000000a",
                           "run": {"effective": {"label": "spatialDistance__c_0000000b"}}}],
                "data": [{"id": "d_c_0000000a"}], "data_current": "d_c_0000000a",
                "pseudo": [{"id": "c_0000000f", "tool": "label_cells"}]}
    out = export._remap_ids(document)  # noqa: SLF001
    a, b = (c["id"] for c in out["cells"])
    assert {a, b}.isdisjoint({"c_0000000a", "c_0000000b"})
    assert out["cells"][1]["data_id"] == f"d_{a}" and out["data"][0]["id"] == f"d_{a}"
    assert out["data_current"] == f"d_{a}"
    assert out["cells"][1]["run"]["effective"]["label"] == f"spatialDistance__{b}"
    assert [c["imported_id"] for c in out["cells"]] == ["c_0000000a", "c_0000000b"]
    assert out["pseudo"][0]["id"] == "c_0000000f"  # pseudo ids come from tool and key
