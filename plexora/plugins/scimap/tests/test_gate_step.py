"""Gate cells: the save is SCIMAP Pro's calls, and only unsaved changes live
in the step.

Unit tests over the plan (what Save calls, with what), the drafts a save
clears, and the values the step refuses to save from. The calls themselves
run against the viewer in test_scimap_flow's notebooks when the installed
SCIMAP Pro has hl.syncToViewer.
"""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import adapter, gatestep, notebooks

WORK = {"markers": ["CD3", "CD8A", "CD20"], "layers": ["raw", "X"], "images": ["imgA", "imgB"],
        "image_column": "imageid", "x_logged": True}
DOCUMENT = {"context": {"kind": "dataset", "projects": ["imgA", "imgB"]}}


@pytest.fixture(autouse=True)
def _images(monkeypatch):
    monkeypatch.setattr(gatestep, "_images", lambda document, work: [
        {"name": "imgA", "project": "imgA"}, {"name": "imgB", "project": "imgB"}])


def test_save_writes_the_drafts_then_reads_them_back_then_counts():
    p = {"layer": "raw", "log": True, "marker": "CD3", "markerB": "CD8A",
         "drafts": {"CD3": {"imgA": {"value": 6.4, "base": 6.1}, "imgB": {"value": 6.4, "base": None}},
                    "CD8A": {"imgA": {"value": 5.1, "base": 5.35}}},
         "revisions": {"imgA": "r1", "imgB": "r2", "elsewhere": "x"}}
    made = gatestep.plan(DOCUMENT, WORK, p, "imageid")

    keys = [step["key"] for step in made["before"]]
    assert keys == ["hl.syncToViewer", "hl.syncFromViewer"] * 2, "per project: write, then read back"
    write = made["before"][0]
    assert write["receipts"] is True
    kw = write["kwargs"]
    assert kw["layer"] == "raw" and kw["log"] is True and kw["peer"] == "inprocess"
    assert kw["project"] == "imgA" and kw["subset"] == ["imgA"]
    assert kw["expectedRevision"] == {"imgA": "r1", "imgB": "r2"}
    table = adapter.as_frame(kw["gates"])
    assert list(table.index) == ["CD3", "CD8A"] and list(table.columns) == ["imgA", "imgB"]
    assert table.loc["CD3", "imgB"] == 6.4 and table.loc["CD8A", "imgA"] == 5.1
    assert table.isna().loc["CD8A", "imgB"], "a marker not moved on an image is left alone there"

    # Save and view leaves for the viewer after the last write, not the summary.
    assert [bool(step.get("viewer_done")) for step in made["before"]] == [False, False, True, False]

    back = made["before"][1]["kwargs"]
    assert back["layer"] == "raw" and back["log"] is True and back["what"] == ["gates"]

    assert made["key"] == "tl.gateSummary"
    assert "gates" not in made["kwargs"], "uns['gates'], as hl.syncFromViewer just left it"
    assert made["kwargs"]["pairs"] == [["CD3", "CD8A"]] and made["kwargs"]["strict"] is True
    assert made["kwargs"]["markers"] == ["CD3", "CD8A"]


def test_save_can_write_only_the_marker_being_gated():
    p = {"layer": "raw", "log": True, "marker": "CD3", "markerB": "CD8A", "only": ["CD3"],
         "drafts": {"CD3": {"imgA": {"value": 6.4}}, "CD8A": {"imgA": {"value": 5.1}}}}
    made = gatestep.plan(DOCUMENT, WORK, p, "imageid")
    table = adapter.as_frame(made["before"][0]["kwargs"]["gates"])
    assert list(table.index) == ["CD3"] and made["kwargs"]["markers"] == ["CD3"]
    with pytest.raises(ValueError, match="nothing to save"):
        gatestep.plan(DOCUMENT, WORK, {**p, "only": ["CD20"]}, "imageid")


def test_X_is_passed_as_the_matrix_itself():
    made = gatestep.plan(DOCUMENT, WORK, {"layer": "X", "log": False,
                                          "drafts": {"CD3": {"imgA": {"value": 2.0}}}}, "imageid")
    assert made["before"][0]["kwargs"]["layer"] is None
    assert "layer" in made["kwargs"] and made["kwargs"]["layer"] is None


def test_nothing_to_save_and_unsavable_values_are_refused():
    with pytest.raises(ValueError, match="nothing to save"):
        gatestep.plan(DOCUMENT, WORK, {"drafts": {}}, "imageid")
    with pytest.raises(ValueError, match="nothing to save"):
        gatestep.plan(DOCUMENT, WORK, {"drafts": {"NOPE": {"imgA": {"value": 1}}}}, "imageid")
    work = {**WORK, "layers": ["raw", "X", "gated"]}
    with pytest.raises(ValueError, match="cannot be turned back"):
        gatestep.plan(DOCUMENT, work, {"layer": "gated", "drafts": {"CD3": {"imgA": {"value": 0.5}}}}, "imageid")


def test_done_on_an_outdated_step_with_nothing_new_counts_the_applied_gates_again():
    # Prepare or Check quality made the data again after the gates were applied: the step is outdated and holds no
    # draft. Done reads the viewer's gates back onto the data as it is and counts every gated marker, writing
    # nothing to the viewer (before this, Done was disabled and Keep as is kept the old counts).
    p = {"drafts": {}, "refresh": True, "layer": "raw", "log": True, "marker": "CD3", "markerB": "CD8A",
         "images": ["imgB"]}
    made = gatestep.plan(DOCUMENT, WORK, p, "imageid")
    assert [step["key"] for step in made["before"]] == ["hl.syncFromViewer", "hl.syncFromViewer"]
    assert [step["kwargs"]["project"] for step in made["before"]] == ["imgA", "imgB"]
    assert all(step["kwargs"]["what"] == ["gates"] and step["empty_ok"] for step in made["before"])
    assert made["key"] == "tl.gateSummary" and "markers" not in made["kwargs"]
    # Every image, whatever the page is looking at: the data made again may have lost any image's gates.
    assert made["kwargs"]["subset"] == ["imgA", "imgB"] and made["kwargs"]["pairs"] == [["CD3", "CD8A"]]
    # Drafts win over a refresh, and an unsavable layer is refused either way.
    drafts = {**p, "drafts": {"CD3": {"imgA": {"value": 6.4}}}}
    assert [s["key"] for s in gatestep.plan(DOCUMENT, WORK, drafts, "imageid")["before"]][0] == "hl.syncToViewer"
    work = {**WORK, "layers": ["raw", "X", "gated"]}
    with pytest.raises(ValueError, match="cannot be turned back"):
        gatestep.plan(DOCUMENT, work, {**p, "layer": "gated"}, "imageid")


def test_a_save_clears_only_the_gates_the_viewer_took():
    cell = {"tool": "gate", "params": {"marker": "CD3", "drafts": {
        "CD3": {"imgA": {"value": 6.4}, "imgB": {"value": 6.4}},
        "FOXP3": {"imgA": {"value": 3.0}}}}}
    run = {"receipts": [
        {"marker": "CD3", "image": "imgA", "status": "written"},
        {"marker": "CD3", "image": "imgB", "status": "unchanged"},
        {"marker": "FOXP3", "image": "imgA", "status": "locked", "reason": "locked in the viewer"}]}
    notebooks._drop_saved_drafts(cell, run)
    assert cell["params"]["drafts"] == {"FOXP3": {"imgA": {"value": 3.0}}}
    assert cell["params"]["marker"] == "CD3"


def test_defaults_are_the_viewers_values():
    assert gatestep.defaults(WORK) == ("raw", True)
    assert gatestep.defaults({"layers": ["X"], "x_logged": True}) == ("X", False)
    assert gatestep.defaults({"layers": ["X"], "x_logged": False}) == ("X", True)
    assert gatestep.scale_label("raw", True) == "log(raw + 1)"


def _setup(monkeypatch, work, stored, layer=None, log=None):
    """`gatestep.setup` with the viewer answering `stored(layer, log) -> (gates, reason)`."""
    import contextlib

    monkeypatch.setattr(notebooks, "_embedding_work", lambda nb, *_a: (DOCUMENT, {"path": "unused.h5ad", **work}))
    monkeypatch.setattr(notebooks, "_reading", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(gatestep, "_viewer_state", lambda project: {"status": {}, "revision": "r1"})
    monkeypatch.setattr(gatestep, "_copy", lambda path, *a: None)
    monkeypatch.setattr(gatestep, "pairs", lambda document, markers: {})
    monkeypatch.setattr(gatestep, "_stored", lambda adata, images, at, lg, col, scale=None: stored(at, lg))
    return gatestep.setup("nb", layer=layer, log=log)


def test_an_empty_viewer_is_not_a_reason_the_values_cannot_be_saved(monkeypatch):
    """Owner, 2026-12-05: "Can't save on these values" showed on a dataset with no gates yet."""
    class Fake:
        class hl:  # noqa: N801
            @staticmethod
            def syncFromViewer(*a, **k):
                raise ValueError("The viewer had nothing to bring back for gates.")

    monkeypatch.setattr(adapter, "scimappro", lambda: Fake)

    class Data:  # only uns is touched
        uns = {}

    images = [{"name": "imgA", "project": "imgA"}]
    assert gatestep._stored(Data(), images, "raw", True, "imageid") == ({}, "")
    assert gatestep._empty_answer("The viewer had nothing to bring back for gates.")
    assert not gatestep._empty_answer("The viewer had nothing to bring back for gates: gates for 'imgA': no scale.")

    setup = _setup(monkeypatch, WORK, lambda at, lg: ({}, ""))
    assert (setup["layer"], setup["log"], setup["savable"], setup["switch"]) == ("raw", True, True, None)


def test_the_step_opens_on_values_it_can_save(monkeypatch):
    """No layer chosen: raw when the viewer can take gates on it, else X; a chosen layer is kept."""
    def viewer(at, lg):
        return ({}, "raw intensities are not on the viewer's scale") if at == "raw" else ({}, "")

    opened = _setup(monkeypatch, WORK, viewer)
    assert (opened["layer"], opened["log"], opened["savable"]) == ("X", False, True)

    kept = _setup(monkeypatch, WORK, viewer, layer="raw", log=True)
    assert kept["layer"] == "raw" and kept["savable"] is False
    assert kept["switch"] == {"layer": "X", "log": False}

    work = {**WORK, "layers": ["raw", "X", "log"]}
    chosen = _setup(monkeypatch, work, lambda at, lg: ({}, ""), layer="log", log=False)
    assert chosen["layer"] == "log" and chosen["savable"] is False, "explore only, as chosen"
    assert chosen["switch"] == {"layer": "raw", "log": True}
    assert [row["savable"] for row in chosen["layers"]] == [True, True, False]


def test_a_returned_table_is_kept_as_rows():
    import numpy as np
    import pandas as pd

    rows = adapter._returned_table(pd.DataFrame({"marker": ["CD3"], "thresholdViewer": [np.nan], "n": [np.int64(3)]}))
    assert rows == [{"marker": "CD3", "thresholdViewer": None, "n": 3}]
    assert adapter._returned_table(None) is None


class _Job:
    cancel_requested = False

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def _effective_for_two_images():
    p = {"layer": "raw", "log": True, "marker": "CD3",
         "drafts": {"CD3": {"imgA": {"value": 6.4}, "imgB": {"value": 6.4}}}}
    return gatestep.plan(DOCUMENT, WORK, p, "imageid")


def test_a_refused_image_is_read_back_as_empty_and_the_run_goes_on(monkeypatch):
    """The viewer took imgA and refused imgB (its receipt says why): reading imgB
    back finds no gates, which is an empty answer, and the summary still runs."""
    effective = _effective_for_two_images()
    assert [bool(s.get("empty_ok")) for s in effective["before"]] == [False, True, False, True]
    calls = []

    def execute(path, key, kwargs, **_k):
        calls.append((key, kwargs.get("project")))
        if key == "hl.syncToViewer":
            ok = kwargs["project"] == "imgA"
            return {"returned": [{"marker": "CD3", "image": kwargs["project"],
                                  "status": "written" if ok else "not convertible", "reason": "no matrix matches"}]}
        if key == "hl.syncFromViewer" and kwargs["project"] == "imgB":
            raise ValueError("The viewer had nothing to bring back for gates.")
        return {"outputs": []}

    monkeypatch.setattr(adapter, "execute", execute)
    made = []
    outcome, receipts = notebooks._calls({"path": "w.h5ad"}, effective, {}, "run_1", _Job(), made)
    assert calls[-1] == ("tl.gateSummary", None), "the summary ran"
    assert [r["status"] for r in receipts] == ["written", "not convertible"]
    assert outcome["receipts"] == receipts
    assert ("hl.syncFromViewer", "imgB") not in [(s["key"], s["kwargs"].get("project")) for s, _r in made]


def test_a_read_back_refusal_with_a_reason_still_fails(monkeypatch):
    effective = _effective_for_two_images()

    def execute(path, key, kwargs, **_k):
        if key == "hl.syncToViewer":
            return {"returned": [{"marker": "CD3", "image": kwargs["project"], "status": "written"}]}
        if key == "hl.syncFromViewer":
            raise ValueError("The viewer had nothing to bring back for gates: gates for 'imgA': no scale.")
        return {"outputs": []}

    monkeypatch.setattr(adapter, "execute", execute)
    with pytest.raises(ValueError, match="no scale"):
        notebooks._calls({"path": "w.h5ad"}, effective, {}, "run_1", _Job(), [])


def test_every_write_refused_stops_with_the_viewers_reason(monkeypatch):
    effective = _effective_for_two_images()

    def execute(path, key, kwargs, **_k):
        if key == "hl.syncToViewer":
            return {"returned": [{"marker": "CD3", "image": kwargs["project"], "status": "locked",
                                  "reason": "locked in the viewer"}]}
        if key == "hl.syncFromViewer":
            raise ValueError("The viewer had nothing to bring back for gates.")
        raise AssertionError("the summary must not run on nothing")

    monkeypatch.setattr(adapter, "execute", execute)
    with pytest.raises(adapter.RunError) as caught:
        notebooks._calls({"path": "w.h5ad"}, effective, {}, "run_1", _Job(), [])
    assert caught.value.message == ("imgA: locked in the viewer, so CD3 can't be shared with the viewer. "
                                    "imgB: locked in the viewer, so CD3 can't be shared with the viewer.")
    assert caught.value.title == "Not saved to the viewer"
    assert caught.value.detail["raised"] == "CD3 (imgA): locked in the viewer\nCD3 (imgB): locked in the viewer"
    notebooks.refused_all([])  # nothing asked of the viewer: nothing to say
    notebooks.refused_all([{"status": "written"}, {"status": "locked"}])


# SCIMAP Pro's reasons (hl._gateScale, hl.syncToViewer), as the page says them.
REASONS = [
    ({"status": "not convertible", "reason": "the viewer's X (its per-marker p1/p50, before any log1p) matches no "
      "matrix of this dataset: raw off by 11% over 3 marker(s)"}, "the viewer's values don't match this dataset's"),
    ({"status": "not convertible", "reason": "norm was rescaled to 0-1 around per-image gates by pp.rescale, so one "
      "threshold on it has no single value on the raw intensities"}, "these values were rescaled per image"),
    ({"status": "not convertible", "reason": "no raw intensities to check X against, so it converts only to another "
      "scale read from X"}, "there are no raw intensities to check these values against"),
    ({"status": "not convertible", "reason": "X is not the raw intensities, their log1p or an arcsinh of them (...)"},
     "these values are normalised, not intensities"),
    ({"status": "not convertible", "reason": "layers['gated'] holds 0/1 calls, not intensities"},
     "these values are 0/1 calls, not intensities"),
    ({"status": "not convertible", "reason": "X and raw are different matrices with no raw intensities to relate them"},
     "the viewer reads a different matrix"),
    ({"status": "not convertible", "reason": "the converted gate is not a number"}, "the converted gate is not a number"),
    ({"status": "not convertible", "reason": "something new"}, "these values don't convert to the viewer's"),
    ({"status": "locked", "reason": "'CD3' is approved in the viewer; only its owner can move it"}, "locked in the viewer"),
    ({"status": "conflict", "reason": "revision 4 is not 3"}, "changed in the viewer since this step read it"),
    ({"status": "skipped", "reason": "'CD3' is not a marker of the viewer project"}, "the viewer's image has no such marker"),
    ({"status": "skipped", "reason": "the viewer already has a gate (overwrite=False)"}, "the viewer already has a gate"),
    # A reason with no plain wording is said as given, never a bare "refused" (2026-12-11).
    ({"status": "refused", "reason": "bridge said no"}, "the viewer refused it (bridge said no)"),
    ({"status": "refused"}, "the viewer refused it"),
    ({"status": "varies", "reason": "images a_s1, a_s2 share viewer project 'a', which keeps one gate per marker, "
                                    "and their thresholds differ"},
     "it shares one image in the viewer with other images, which take one gate, and theirs differ"),
]


@pytest.mark.parametrize(("receipt", "plain"), REASONS)
def test_each_viewer_refusal_reads_as_one_plain_clause(receipt, plain):
    assert gatestep.plain_reason(receipt) == plain


def test_refusals_are_one_sentence_per_image_and_reason():
    why = "the viewer's values don't match this dataset's"
    lines = gatestep.refusal_lines([
        {"marker": "CD3", "image": "b", "why": why}, {"marker": "PANCK", "image": "b", "why": why},
        {"marker": "FOXP3", "image": "b", "why": why}, {"marker": "CD3", "image": "a", "status": "locked"}])
    assert lines == ["b: the viewer's values don't match this dataset's, so CD3, PANCK and FOXP3 can't be shared "
                     "with the viewer.", "a: locked in the viewer, so CD3 can't be shared with the viewer."]


def test_a_refused_receipt_carries_its_plain_reason(monkeypatch):
    effective = _effective_for_two_images()

    def execute(path, key, kwargs, **_k):
        if key == "hl.syncToViewer":
            ok = kwargs["project"] == "imgA"
            return {"returned": [{"marker": "CD3", "image": kwargs["project"], "status": "written" if ok else "locked",
                                  "reason": "'CD3' is locked in the viewer"}]}
        if key == "hl.syncFromViewer" and kwargs["project"] == "imgB":
            raise ValueError("The viewer had nothing to bring back for gates.")
        return {"outputs": []}

    monkeypatch.setattr(adapter, "execute", execute)
    _outcome, receipts = notebooks._calls({"path": "w.h5ad"}, effective, {}, "run_1", _Job(), [])
    assert "why" not in receipts[0] and receipts[1]["why"] == "locked in the viewer"


def test_log_scaled_layers_are_named():
    assert gatestep.logged({"x_logged": True}, "X") and not gatestep.logged({"x_logged": False}, "X")
    assert gatestep.logged({}, "log") and gatestep.logged({}, "logcounts")
    assert not gatestep.logged({}, "raw") and not gatestep.logged({}, "norm")


def test_a_project_never_marked_one_image_says_where_to_answer():
    said = gatestep.plain_reason({"status": "refused",
                                  "reason": "'LSP1 5' is missing what gating.get_all needs"})
    assert said == "the table isn't marked as one image (Prepare data, Columns: Image ID, One image)"


def test_on_a_subset_the_viewer_scale_is_matched_on_the_full_working_file(tmp_path, monkeypatch):
    # The viewer's per-marker numbers cover all its cells; a QC subset holds fewer, so SCIMAP Pro is pointed
    # at the full working file to find the viewer's matrix (scaleData), and only where it takes that argument.
    from plexora.plugins.scimap.server import gatestep, install

    main = tmp_path / "main.h5ad"
    main.write_bytes(b"")
    sub = tmp_path / "passed.h5ad"
    document = {"working": {"path": str(main)}}
    monkeypatch.setattr(install, "has_param", lambda key, name: name == "scaleData")
    assert gatestep.scale_data(document, {"data_id": "d_x", "path": str(sub)}) == str(main)
    assert gatestep.scale_data(document, {"data_id": "main", "path": str(main)}) is None
    assert gatestep.scale_data(document, {"path": str(main)}) is None
    monkeypatch.setattr(install, "has_param", lambda key, name: False)
    assert gatestep.scale_data(document, {"data_id": "d_x", "path": str(sub)}) is None


# -- the unit of a gate is the viewer project (2026-12-11) ----------------------------------------------------
#
# Several image values can sit on one viewer project: the pieces of an image split into separate samples
# (`a_s1`, `a_s2`), or images that share one cell table. The viewer keeps one gate per marker for a project, and
# its numbers cover all its cells, so the step fits, reads back and saves them together.

PIECES = [{"name": "a_s1", "project": "a"}, {"name": "a_s2", "project": "a"}, {"name": "b", "project": "b"}]


def test_images_are_grouped_by_their_viewer_project():
    assert gatestep.viewer_groups(PIECES) == {"a": ["a_s1", "a_s2"], "b": ["b"]}
    assert gatestep.fit_groups(PIECES) == {"a_s1": "pieces of a", "a_s2": "pieces of a", "b": "b"}


def test_gates_are_read_back_once_per_viewer_project_with_all_its_images(monkeypatch):
    import pandas as pd

    calls = []

    class Fake:
        class hl:  # noqa: N801
            @staticmethod
            def syncFromViewer(adata, **k):
                calls.append((k["project"], list(k["subset"])))
                adata.uns["gates"] = pd.DataFrame({name: {"CD3": 5.0} for name in k["subset"]})

    monkeypatch.setattr(adapter, "scimappro", lambda: Fake)

    class Data:
        uns = {}

    got, reason = gatestep._stored(Data(), PIECES, "raw", True, "imageid")
    assert calls == [("a", ["a_s1", "a_s2"]), ("b", ["b"])]
    assert got == {"CD3": {"a_s1": 5.0, "a_s2": 5.0, "b": 5.0}} and reason == ""


def test_gmm_fits_the_images_of_one_viewer_project_as_one(monkeypatch):
    import contextlib

    import pandas as pd

    seen = {}

    class Data:
        def __init__(self):
            self.obs = pd.DataFrame({"imageid": ["a_s1", "a_s1", "a_s2", "b"]})
            self.uns = {}

    data = Data()

    class Fake:
        class tl:  # noqa: N801
            @staticmethod
            def gmmGate(adata, **k):
                seen["column"] = adata.obs[k["imageId"]].tolist()
                seen["subset"] = k["subset"]
                adata.uns["gmmGate"] = pd.DataFrame({key: {"CD3": 1.0 + i} for i, key in enumerate(k["subset"])})

    monkeypatch.setattr(adapter, "scimappro", lambda: Fake)
    monkeypatch.setattr(gatestep, "_images", lambda document, work: PIECES)
    monkeypatch.setattr(notebooks, "_embedding_work", lambda nb, *_a: (DOCUMENT, {"path": "unused.h5ad", **WORK}))
    monkeypatch.setattr(notebooks, "_reading", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(gatestep, "_copy", lambda path, *a: data)
    got = gatestep.gmm("nb", ["CD3"])
    assert seen["column"] == ["pieces of a", "pieces of a", "pieces of a", "b"]
    assert seen["subset"] == ["b", "pieces of a"]
    assert got == {"CD3": {"a_s1": 2.0, "a_s2": 2.0, "b": 1.0}}
    assert list(data.obs.columns) == ["imageid"]     # the shared copy is left as it was read


def test_a_failed_steps_message_is_dismissed_back_to_its_last_good_run():
    """Owner 2026-12-11: "after the error appears there is no way to remove it"."""
    good = {"run_id": "r1", "status": "done"}
    document = {"cells": [{"id": "c1", "tool": "gate", "run": {"run_id": "r2", "status": "failed",
                                                                "error": {"message": "refused"}, "previous": good}},
                          {"id": "c2", "tool": "gate", "run": {"run_id": "r3", "status": "failed", "error": {}}},
                          {"id": "c3", "tool": "gate", "run": dict(good)}]}
    for cid in ("c1", "c2", "c3"):
        notebooks._apply(document, {"op": "dismiss_failure", "id": cid})
    cells = {c["id"]: c for c in document["cells"]}
    assert cells["c1"]["run"] == good           # its last good result, on show again
    assert "run" not in cells["c2"]             # never ran well: not run
    assert cells["c3"]["run"] == good           # nothing failed: nothing changes


def test_the_page_reads_the_data_the_step_works_on(monkeypatch):
    """A Gate step on a subset (Passed quality) offered, fitted and drew All cells' images: a piece none of whose
    cells passed was GMM-gated, dropped by the save, and stayed "35 not applied yet" (owner, 2026-12-11). Every
    read of the page names the step, and the server reads that step's data."""
    asked = []
    monkeypatch.setattr(notebooks, "_embedding_work",
                        lambda nb, cell_id=None, *_a: asked.append(cell_id) or (DOCUMENT, {"path": "unused.h5ad", **WORK}))
    import types

    sm = types.SimpleNamespace(tl=types.SimpleNamespace(gmmGate=lambda *a, **k: None))
    monkeypatch.setattr(adapter, "scimappro", lambda: sm)
    monkeypatch.setattr(gatestep, "_images", lambda document, work: PIECES)
    monkeypatch.setattr(notebooks, "_reading", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(gatestep, "_copy", lambda path, *a: None)
    try:
        gatestep.gmm("nb", ["CD3"], cell_id="c_gate")
    except Exception:  # noqa: BLE001 -- only the data it asked for is checked here
        pass
    assert asked and asked[0] == "c_gate"
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "static" / "scimapGate.js").read_text(encoding="utf-8")
    for read in ('"/gate/values?marker="', '"/embedding/identity?cell="', "cell: cellOf(g.stamp)",
                 "new URLSearchParams({ cell: view.cell.id })"):
        assert read in js


def test_a_change_for_an_image_the_step_data_lacks_is_dropped_after_the_save():
    run = {"receipts": [{"marker": "CD3", "image": "A", "status": "written"},
                        {"marker": "CD3", "image": "B", "status": "locked"}],
           "effective": {"gate": {"images": ["A", "B"], "held": ["A", "B"]}}}
    cell = {"params": {"drafts": {"CD3": {"A": {"value": 1}, "B": {"value": 2}, "GONE": {"value": 3}},
                                  "CD8": {"B": {"value": 4}}}}}
    notebooks._drop_saved_drafts(cell, run)  # noqa: SLF001
    # Written: gone. Refused by the viewer: kept with its reason. Not in the step's data: gone. Another
    # marker's change on an image the data holds: kept for its own save.
    assert cell["params"]["drafts"] == {"CD3": {"B": {"value": 2}}, "CD8": {"B": {"value": 4}}}


@pytest.mark.parametrize("mode, only, folded", [("guided", None, True), ("guided", ["CD3"], False),
                                                ("custom", None, False)])
def test_done_folds_the_gate_step_in_guided_analysis(monkeypatch, mode, only, folded):
    """After Done applied the gates the step stayed open; in guided analysis it folds, so Open next step is the
    way on (owner, 2026-12-11). Applying one marker to view it keeps the step open; Custom is untouched."""
    document = {"workflow": {"mode": mode},
                "cells": [{"id": "c_g", "tool": "gate", "collapsed": False, "params": {"drafts": {}}}]}
    monkeypatch.setattr(notebooks.store, "load", lambda _id: document)
    monkeypatch.setattr(notebooks.store, "put_run", lambda *a: None)
    monkeypatch.setattr(notebooks.store, "mutate", lambda _id, change: change(document) or document)
    monkeypatch.setattr(notebooks, "record_names", lambda *a: None)
    run = {"run_id": "r1", "status": "done", "receipts": [], "params": {"only": only}, "effective": {}}
    try:
        notebooks._finish("nb", "c_g", run)  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- what follows the change (views, notices) is not under test
        pass
    assert document["cells"][0]["collapsed"] is folded


def test_the_step_says_which_gates_no_person_set(monkeypatch):
    """The Gate step colours each gate by who set it: a GMM fit is automatic, the assistant's is AI, and one the
    store says nothing of is the person's (2026-12-24). A GMM fit written through the agent tool before
    2026-12-22 is known by the step's own drafts."""
    from types import SimpleNamespace

    from plexora import api
    from plexora.plugins.gating.server import provenance

    rows = {"p": {"CD3": {"method": "gmm"}, "CD8": {"method": "ai_refined"}, "CD4": {"method": "agent_set"},
                  "CD20": {"method": "agent_set"}, "SMA": {"method": "manual"}, "KI67": {"method": "gmm"}}}
    monkeypatch.setattr(api, "project_data", lambda name: SimpleNamespace(name=name))
    monkeypatch.setattr(provenance, "read", lambda name: rows[name])
    images = [{"name": "p_s1", "project": "p"}, {"name": "p_s2", "project": "p"}, {"name": "gone", "project": "q"}]
    gates = {"p_s1": 1.0, "p_s2": 1.0}
    stored = {m: dict(gates) for m in ("CD3", "CD8", "CD4", "CD20", "SMA", "DAPI")}
    document = {"cells": [{"tool": "gate", "params": {"drafts": {"CD4": {"p_s1": {"value": 1.0, "gmm": True}}}}}]}
    assert gatestep.set_by(document, images, stored) == {
        "CD3": {"p_s1": "auto", "p_s2": "auto"}, "CD8": {"p_s1": "ai", "p_s2": "ai"},
        "CD4": {"p_s1": "auto", "p_s2": "auto"}, "CD20": {"p_s1": "ai", "p_s2": "ai"}}
