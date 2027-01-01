"""What the third live AI test found in the steps themselves (2027-01-01): a quality check that left most cells out
under a line that said quality looked good, with no call that brought them back; a failed script whose printed lines
read as a result; a script's output missing from its step; a measure of every cell type refused; and step wording."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import agentsteps, cellsets, narration, notebooks, pystep, qcreview, store
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: F401


def _cells(notebook, tool):
    return [c for c in store.load(notebook)["cells"] if c["tool"] == tool]


# -- the quality check says what it leaves out, and one call brings it back ---------------------------------------


def test_an_applied_review_is_said_in_counts_by_reason_and_by_image():
    applied = {"excluded": 1621, "kept": 443, "n": 2064, "reasons": [["Tissue fragments", 1621, "A part under 200 cells."]],
               "images_kept": 2, "images": 11, "per_image": [167, 224]}
    assert qcreview.said(applied) == "1,621 of 2,064 cells left out (Tissue fragments 1,621); 443 cells in 2 of 11 images go on"
    assert qcreview.said({"excluded": 0, "kept": 10, "n": 10}) == ""
    told = agentsteps._left_out_said(applied)  # noqa: SLF001
    assert told["by_reason"] == {"Tissue fragments": 1621} and told["go_on"] == "443 cells in 2 of 11 images"
    assert told["rules"] == {"Tissue fragments": "A part under 200 cells."}
    assert told["images_left_out_whole"] == "9 of 11; an image here holds 167 to 224 cells"
    assert "skip_quality" in told["to_keep_them"]
    assert agentsteps._left_out_said({"excluded": 0}) == {}  # noqa: SLF001


def test_the_line_before_the_next_step_counts_what_is_left_out_and_never_says_good():
    quality = {"id": "q", "tool": "quality", "review": {"applied": {
        "excluded": 1621, "kept": 443, "n": 2064, "reasons": [["Tissue fragments", 1621, ""]], "images_kept": 2, "images": 11}}}
    passed = {"id": "s", "tool": "subset", "params": {"review": {"cell": "q"}, "where": {"all": []}}}
    document = {"cells": [quality, passed]}
    line = narration._next(passed, first=False, document=document)  # noqa: SLF001
    assert line == "1,621 of 2,064 cells left out (Tissue fragments 1,621); 443 cells in 2 of 11 images go on."
    assert "good" not in line and "clear failures" not in line


def test_skip_quality_runs_on_all_cells_again_and_a_removed_subset_is_left(hands):
    """The model saw 79% of the cells gone and could not get them back in three calls: a subset of the flag column was cut
    from the cells that passed, and removing the step left new steps on its data."""
    notebook = hands.world.id
    checked = _done(hands("scimap_analyze", notebook_id=notebook, tool="quality"))
    quality = _cells(notebook, "quality")[0]
    passed = checked.get("passed_quality") or {}
    if not passed.get("cell_id"):
        # Nothing to leave out in this data: the suggestions kept every cell. Leave one finding out by hand, as the
        # assistant's own pass would have.
        ledger = qcreview.state(notebook, quality["id"])["ledger"]
        worst = max(ledger["findings"], key=lambda f: qcreview.qcledger.impact(ledger, {f["id"]: {"choice": "exclude"}})["excluded"])
        keep = {f["id"]: {"choice": "keep"} for f in ledger["findings"]}
        done = qcreview.apply(notebook, quality["id"], {**keep, worst["id"]: {"choice": "exclude"}}, run=False, by={"kind": "assistant"})
        assert done["subset"], "the demo data has a finding that flags a cell"
        agentsteps._run(notebook, done["subset"], confirm=True, by="assistant")  # noqa: SLF001
        agentsteps._start_on(notebook, f"d_{done['subset']}")  # noqa: SLF001
        passed = {"cell_id": done["subset"]}
    else:
        assert passed["by_reason"] and passed["go_on"] and "skip_quality" in passed["to_keep_them"]
        assert "note" not in passed and "kept" not in passed
    document = store.load(notebook)
    everything = notebooks.data_object(document, notebooks.MAIN)["n_cells"]
    assert document["data_current"] == f"d_{passed['cell_id']}"
    applied = quality and notebooks._find(document, quality["id"])["review"]["applied"]  # noqa: SLF001
    assert sum(n for _t, n, _r in applied["reasons"]) >= applied["excluded"] > 0 and applied["images"] >= applied["images_kept"]
    # One call: the step, and those after it, on all cells.
    ran = _done(hands("scimap_analyze", notebook_id=notebook, tool="umap", skip_quality=True))
    assert ran["new_steps_on"] == "all cells" and f"{everything:,} cells" in ran["over"]
    assert (store.load(notebook).get("data_current") or notebooks.MAIN) == notebooks.MAIN
    # The other way: new steps on the cells that passed again, then the step that kept them removed.
    agentsteps.change(notebook, None, "data", data="Passed quality")
    said = agentsteps.change(notebook, None, "remove", cell_ids=[passed["cell_id"]])
    assert said["new_steps_on"] == "all cells"
    assert (store.load(notebook).get("data_current") or notebooks.MAIN) == notebooks.MAIN
    # The same from the page: its delete left new steps on the removed step's cells (live, 2027-01-01).
    notebooks.apply_ops(notebook, [{"op": "restore_deleted", "id": passed["cell_id"]}])
    agentsteps._start_on(notebook, f"d_{passed['cell_id']}")  # noqa: SLF001
    assert store.load(notebook)["data_current"] == f"d_{passed['cell_id']}"
    notebooks.apply_ops(notebook, [{"op": "remove_cell", "id": passed["cell_id"]}])
    assert (store.load(notebook).get("data_current") or notebooks.MAIN) == notebooks.MAIN


@pytest.mark.parametrize("by, moved", [("assistant", "all cells"), ("person", None)])
def test_skip_quality_leaves_a_review_a_person_made(monkeypatch, by, moved):
    passed = {"id": "s", "tool": "subset", "params": {"review": {"cell": "q"}, "where": {"all": []}}, "by": {"kind": by}}
    document = {"id": "nb", "cells": [{"id": "q", "tool": "quality"}, passed, {"id": "k", "tool": "subset", "params": {}}],
                "working": {"n_cells": 10}, "data_current": "d_k",
                "data": [{"id": "d_s", "name": "Passed quality", "source": "main", "cell_id": "s", "n_cells": 4},
                         {"id": "d_k", "name": "keep", "source": "d_s", "cell_id": "k", "n_cells": 3}]}
    monkeypatch.setattr(store, "mutate", lambda notebook_id, change, *a: change(document))
    monkeypatch.setattr(store, "load", lambda notebook_id: document)
    monkeypatch.setattr(agentsteps, "_document", lambda notebook_id: document)
    assert agentsteps.past_quality("nb") == moved
    assert document["data_current"] == ("main" if moved else "d_k"), "cells cut from those that passed go back with them"


_HEAD = r"""
load(process.argv[1]); load(process.argv[2]);
const ctx = { ws: { id: "ws" }, local: () => ({}) };
const head = (status) => text(window.ScimapQc.card({ id: "q", tool: "quality", state: "done", run: { run_id: "rq" }, review_status: status },
    ctx, { flagged: 100, n_cells: 2064 }, () => null).querySelector("p.sm-qr-card-count"));
process.stdout.write(JSON.stringify({
    open: head({ state: "open", reviewed: 0 }),
    applied: head({ state: "applied", excluded: 1621, kept: 443, n: 2064, subset: "s", out: 1, kept_findings: 3,
        reasons: [["Tissue fragments", 1621]], images_kept: 2, images: 11 }),
    older: head({ state: "applied", excluded: 50, kept: 2014, n: 2064, subset: "s", out: 1, kept_findings: 3 }),
    all: head({ state: "applied", excluded: 0, kept: 2064, n: 2064, subset: null, out: 0, kept_findings: 4 }),
}));
"""


def test_the_cards_head_counts_what_the_review_left_out():
    from plexora.plugins.scimap.tests.test_names_accept_qc_ignore import _DOM, STATIC, _node

    got = _node(_DOM + _HEAD, str(STATIC / "scimapApi.js"), str(STATIC / "scimapQc.js"))
    assert got["open"] == "100 of 2,064 cells flagged · 4.8% · nothing deleted"
    assert got["applied"] == ("1,621 of 2,064 cells left out · Tissue fragments 1,621 · 443 cells in 2 of 11 images go on"
                              " · nothing deleted")
    assert got["older"] == "50 of 2,064 cells left out · 2,014 cells go on · nothing deleted", "a review applied before the counts were kept"
    assert got["all"] == "100 of 2,064 cells flagged · 4.8% · nothing deleted"


# -- a script: what failed is said as failed, what it printed is on its step -----------------------------------------


def test_a_failed_script_says_so_and_marks_what_it_printed_as_partial(hands):
    code = "print('T cells', 12)\nx = cells['not_a_column'] + 1\nprint('never')\n"
    said = hands("scimap_analyze", notebook_id=hands.world.id, tool="python", params={"title": "Count", "code": code})["result"]
    assert said["status"] == "failed" and said["error"].startswith("The script failed at line 2. ")
    assert said["printed_before_it_failed"] == "T cells 12" and "Printed before" not in said["error"]
    assert "did not finish" in said["partial"] and "marked failed" in said["partial"]
    assert "result" not in said and "printed" not in said, "nothing of it reads as a result"


def test_a_failed_script_with_nothing_printed_has_no_partial_lines():
    assert pystep.failed("There is no 'x'.", {"line": 4}) == {"error": "The script failed at line 4. There is no 'x'."}
    assert pystep.failed("It ended without a result.") == {"error": "The script failed. It ended without a result."}


def test_what_a_script_printed_is_in_its_steps_result_and_its_head_says_so(hands):
    code = "print('T cells', 12)\nprint('B cells', 7)\n"
    said = _done(hands("scimap_analyze", notebook_id=hands.world.id, tool="python", params={"title": "Count", "code": code}))
    assert said["result"] == "The script printed 2 lines." and said["printed"] == "T cells 12\nB cells 7"
    body = notebooks.summary(hands.world.id, said["cell_id"])
    assert body["printed"] == "T cells 12\nB cells 7", "the page draws it (scimapCells.js resultBody)"


def test_the_page_draws_what_a_script_printed():
    from pathlib import Path

    page = (Path(notebooks.__file__).parent.parent / "static" / "scimapCells.js").read_text(encoding="utf-8")
    assert "body.printed" in page and "pre.sm-details.sm-printed" in page
    card = (Path(notebooks.__file__).parent.parent / "static" / "scimapQc.js").read_text(encoding="utf-8")
    assert "cells left out" in card and "go on" in card


# -- a measure of every cell type is the composition ------------------------------------------------------------------


@pytest.mark.parametrize("phrase, tool, what", [
    ("share of each cell type", "compare", "composition"), ("Percentage of every cell type", "compare", "composition"),
    ("proportion of all cell types per patient", "compare", "composition"), ("density of each cell type", "compare", "density"),
    ("share of each cell type", "composition", None)])
def test_every_cell_type_in_a_measure_is_the_composition(hands, phrase, tool, what):
    params, read = cellsets._every_type(hands.world.id, tool, {"measure": phrase, "by": "arm"})  # noqa: SLF001
    assert "measure" not in params or params["measure"] == "density"
    assert params.get("what") == what and params["by"] == "arm"
    assert list(read) == [phrase] and "every cell type" in read[phrase]


def test_a_measure_of_one_type_or_of_no_labels_is_left_as_it_was(hands):
    for phrase in ("share of Tumor", "share of all cells", "mean CD3 in each patient", "share of each patient"):
        assert cellsets._every_type(hands.world.id, "compare", {"measure": phrase}) == ({"measure": phrase}, {})  # noqa: SLF001
    assert cellsets._every_type(hands.world.id, "distance", {"measure": "share of each cell type"})[1] == {}  # noqa: SLF001


def test_a_comparison_of_every_cell_types_share_runs_and_says_what_it_read(hands):
    said = hands("scimap_analyze", notebook_id=hands.world.id, tool="compare", params={"measure": "share of each cell type"},
                 between={"by": "arm", "replicate": "patient"})
    assert said["ok"], said
    assert "share of each cell type" in said["result"]["read_as"] and said["result"]["tool"] == "compare"


# -- wording ----------------------------------------------------------------------------------------------------------


def test_what_comes_next_names_its_real_subject():
    said = lambda tool, params: narration._next({"tool": tool, "params": params}, first=False)  # noqa: E731, SLF001
    assert said("python", {"title": "Tumor share per patient"}) == "Next, I'll run a script: Tumor share per patient."
    assert said("python", {}) == "Next, I'll run a script."
    assert said("subset", {"where": {"quality_r60": ["keep"]}}) == "I'll set apart the cells where quality_r60 is keep."
    assert said("subset", {"where": {"Area": {"min": 50}}}) == "I'll set apart the cells where Area at least 50."


def test_the_opening_facts_say_what_the_data_has(hands):
    data = agentsteps.outline(hands.world.id)["data"]
    assert data["measured"], "what was measured, in the page's own line"
    shown = notebooks.view(hands.world.id, guide=False)
    assert ("pictures" in data) == bool(shown.get("images_missing"))
    if shown.get("images_missing") and len(shown["images_missing"]) >= data["images"]:
        assert data["pictures"].startswith("none")
    assert data["gated"], "the markers with gates, or that none has one"
