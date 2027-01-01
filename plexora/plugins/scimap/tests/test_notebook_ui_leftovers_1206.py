"""Leftovers of the 2026-12-06 notebook audit: the final card's status and sentences, Compare groups'
too-few-samples action, step-head subtitles cut to stubs, the sample-details footer, and blue sliders."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from plexora.plugins.scimap.server import store, workflow

STATIC = Path(__file__).resolve().parents[1] / "static"
WORK = {"exists": True, "images": ["a", "b", "c", "d"], "n_cells": 100, "markers": ["CD3"], "columns": [],
        "data_mode": "imaging"}


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _cell(cid, tool):
    return {"id": cid, "tool": tool, "params": {}, "run": {"status": "done", "run_id": f"r_{cid}"},
            "state": "done", "created_at": 1}


def _doc(cells):
    return {"id": "nb", "context": {"kind": "dataset", "id": "d", "name": "d", "projects": ["a"]},
            "working": {"path": "/tmp/x.h5ad"}, "cells": cells,
            "workflow": {"mode": "guided", "guide": "imaging-first-analysis", "status": "completed"}}


RESULTS = {
    "r_q": {"n_cells": 39408, "flagged": 3294,
            "headline": {"strong": "3,294 of 39,408 cells flagged",
                         "rest": " (8.4%): 5 crowded. Nothing was deleted; the flags are in quality_r42_edge. "
                                 "Also read: no image QC in Plexora yet."}},
    "r_k": {"headline": {"strong": "11 clusters", "rest": " across 39,408 cells."}},
    "r_n": {"headline": {"strong": "11 groups", "rest": " across 39,408 cells."}},
    "r_c": {"headline": {"strong": "11 groups", "rest": " in 4 images."}},
}


def _card(monkeypatch, listed, cells):
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: RESULTS.get(run_id))
    return workflow.final_summary(_doc(cells), WORK, listed)


def test_name_groups_and_clustering_say_their_groups_once(monkeypatch):
    cells = [_cell("k", "cluster"), _cell("n", "name_groups"), _cell("c", "composition")]
    listed = [{"id": "identity", "status": "done", "cells": ["k"]},
              {"id": "name_groups", "status": "done", "cells": ["n"]},
              {"id": "composition", "status": "done", "cells": ["c"]}]
    card = _card(monkeypatch, listed, cells)
    computed = [(s["cell"], s["text"]) for s in card["sentences"] if s["kind"] == "computed"]
    assert computed == [("n", "11 groups across 39,408 cells."), ("c", "11 groups in 4 images.")]
    # Clustering alone (Name groups out of date) still speaks.
    alone = _card(monkeypatch, [listed[0], {**listed[1], "status": "outdated"}], cells)
    assert alone["sentences"][0] == {"kind": "computed", "text": "11 clusters across 39,408 cells.", "cell": "k"}


def test_check_quality_reads_as_one_short_count(monkeypatch):
    card = _card(monkeypatch, [{"id": "quality", "status": "done", "cells": ["q"]}], [_cell("q", "quality")])
    assert card["sentences"][0]["text"] == "3,294 of 39,408 cells flagged (8.4%)."
    assert "quality_r42_edge" not in json.dumps(card)


def test_steps_out_of_date_are_listed_and_the_card_says_so(monkeypatch):
    cells = [_cell("k", "cluster"), _cell("n", "name_groups"), _cell("c", "composition")]
    listed = [{"id": "identity", "status": "done", "cells": ["k"]},
              {"id": "name_groups", "title": "Name the clusters", "status": "outdated", "cells": ["n"]},
              {"id": "composition", "title": "Composition", "status": "outdated", "cells": ["c"]}]
    card = _card(monkeypatch, listed, cells)
    assert [(s["id"], s["cells"]) for s in card["outdated"]] == [("name_groups", ["n"]), ("composition", ["c"])]
    assert _card(monkeypatch, listed[:1], cells)["outdated"] == []
    flow = _js("scimapWorkflow.js")
    final = flow[flow.index("function finalCard(ws)"):flow.index("// -- D6")]
    assert '" out of date"' in final and '"Rerun"' in final and "ws.runAll()" in final
    # A step that must first choose Keep or Switch is brought into view instead.
    assert "ws.stage(waiting.id)" in final
    # The sidebar's "Complete" gives way to the count.
    assert "!p.outdated" in flow and '" out of date")' in flow
    assert "JSON.stringify(w.final" in _js("scimapWorkspace.js")


def test_too_few_samples_switches_the_composition_already_there():
    err = _js("scimapError.js")
    assert 'ws.showStepView(target, "grouped", { groupby: by })' in err and "act(e.action, o.ws, e)" in err
    ws = _js("scimapWorkspace.js")
    show = ws[ws.index("async showStepView("):ws.index("stage(cellId) {")]
    # The step there switches its view; only with none is a step added, and then run.
    assert "V.show(cell.id, viewId, opts)" in show and "this.addTool(toolId" in show and "this.run(id)" in show
    # A result made before the column existed is run again on that view.
    assert 'op: "set_views"' in show and "this.run(cell.id)" in show
    assert "function show(cellId, viewId, opts)" in _js("scimapViews.js")


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


_SETUP = r"""
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {}, tildePath() {} }, ScimapApi: {}, ScimapKit: {} };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const k = window.ScimapSetup.sheetKey;
const saved = { columns: ["condition"], rows: { a: { condition: "A" } } };
process.stdout.write(JSON.stringify({
    edited: k({ columns: ["condition"], rows: { a: { condition: "AB" } } }) !== k(saved),
    undone: k({ columns: ["condition"], rows: { a: { condition: "A " }, b: { condition: "" } } }) === k(saved),
    column: k({ columns: ["condition", "patient"], rows: saved.rows }) !== k(saved),
    empty: k(null) === k({ columns: [], rows: {} }),
}));
"""


def test_sample_details_footer_follows_the_sheet_being_typed():
    got = _node(_SETUP, str(STATIC / "scimapSetup.js"))
    assert got == {"edited": True, "undone": True, "column": True, "empty": True}
    setup = _js("scimapSetup.js")
    assert "sheetKey(this.liveSamples()) !== sheetKey(s.samples)" in setup
    assert "local.samplesStamp === this.data.stamp" in setup


def test_a_subtitle_with_no_room_for_a_meaningful_part_is_hidden():
    cells = _js("scimapCells.js")
    assert "!fitSub(el, e.contentRect.width)" in cells and "cramp.observe(sub)" in cells
    assert 'classList.toggle("is-cramped"' in cells
    # The title's tooltip keeps the full text, and the result's name.
    assert 'const told = [opts.sub, named]' in cells and 'parts[2].setAttribute("data-tooltip", told)' in cells
    css = _js("scimap.css")
    assert ".sm-cell-sub.is-cramped" in css


def test_sliders_wear_the_notebook_ink_inside_the_notebook_only():
    css = _js("scimap.css")
    rule = css[css.index(".sm-workspace .plx-slider,"):]
    rule = rule[:rule.index("}")]
    assert "--plx-slider-accent: var(--sm-ink)" in rule and ".sm-emb.is-light .plx-slider" in rule
    # Never a bare .plx-slider rule that would reach the viewer.
    for line in css.splitlines():
        if line.lstrip().startswith(".plx-slider") or line.lstrip().startswith(".plx-range"):
            raise AssertionError("unscoped core slider rule: " + line)
