"""The guided rail tells the truth (WP27).

Progress counts done, out of date and skipped, never blocked or locked, so it
reads 1 of 8 after Prepare and never falls (UX-R5-01). A Cell types stage
nobody chose says what the data holds and is never Done before a run
(UX-R5-02, BEGINNER-R5-03, POWER-USER-R5-07). The Next block is on screen when
a step finishes and follows Check quality's leave-out Subset (UX-R5-07,
UX-R5-12). Custom start cards follow the data kind (UX-11). The last card
reads Computed, Could mean and Look next (BIOLOGIST-12), and its Compare
button says why it cannot run (BEGINNER-R5-05). Check quality has its own
reading (UX-R5-16). Each test names the finding it covers.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import gates, modes, reading, store, workflow

STATIC = Path(__file__).resolve().parents[1] / "static"

WORK = {"exists": True, "images": ["a"], "n_cells": 100, "markers": ["CD3", "CD8"], "columns": [],
        "data_mode": "imaging"}
LABELS_OFF = {"enabled": False, "reason": "Requires cell labels", "link": "celltypes"}
SPATIAL = ("composition", "distance", "interaction", "neighborhoods")


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _cell(cid, tool, state="done", label=None, **extra):
    run = {"status": state, "run_id": f"r_{cid}"} if state in ("done", "failed") else None
    if run is not None and label:
        run["effective"] = {"label": label}
    return {"id": cid, "tool": tool, "params": {}, "run": run, "state": state, "created_at": 1, **extra}


def _doc(cells, **wf):
    base = {"mode": "guided", "guide": "imaging-first-analysis", "status": "active", "choices": {},
            "skipped": [], "reached": 0, "started_at": 1}
    return {"id": "nb", "context": {"kind": "project", "id": "a", "name": "a", "projects": ["a"]},
            "working": {"path": "/tmp/x.h5ad"}, "cells": cells, "workflow": {**base, **wf}}


def _bits(doc, availability=None, roles=None):
    return {"availability": availability or {}, "roles": roles or {}, "data_type": {"mode": "imaging"},
            "cells": doc["cells"], "images_missing": []}


@pytest.fixture
def gated(monkeypatch):
    """Every marker gated in the viewer (13 of 13), as on tonsil_LSP3."""
    monkeypatch.setattr(gates, "state", lambda document: {f"M{i}": ["a"] for i in range(13)})
    monkeypatch.setattr(gates, "progress", lambda document, work=None, status=None: {
        "gated": 13, "total": 13, "done": True, "missing": [], "text": "13 of 13 markers gated"})
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: None)


def _stage(view, sid):
    return next(s for s in view["stages"] if s["id"] == sid)


# -- UX-R5-01: progress ------------------------------------------------------------------------------


def test_ux_r5_01_progress_is_1_of_8_after_prepare_and_never_falls(gated):
    cells = [_cell("p", "prepare")]
    doc = _doc(cells)
    # The spatial stages cannot run until cell labels exist (the review's tonsil_LSP3 state).
    seen = []
    view = workflow.view(doc, WORK, _bits(doc, {t: LABELS_OFF for t in SPATIAL}))
    assert view["progress"]["done"] == 1 and view["progress"]["total"] == 8
    seen.append(view["progress"]["done"])
    # Check quality, then the route, then Cell types: one more each time.
    cells.append(_cell("q", "quality", label="qc"))
    view = workflow.view(doc, WORK, _bits(doc, {t: LABELS_OFF for t in SPATIAL}, {"qc": "flags"}))
    assert _stage(view, "quality")["status"] == "done"
    seen.append(view["progress"]["done"])
    workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "gating"}, WORK, _bits(doc))
    view = workflow.view(doc, WORK, _bits(doc, {t: LABELS_OFF for t in SPATIAL}, {"qc": "flags"}))
    seen.append(view["progress"]["done"])
    cells.append(_cell("c", "celltypes"))
    view = workflow.view(doc, WORK, _bits(doc, {"distance": {"enabled": False, "reason": "Needs 2 types"}},
                                          {"qc": "flags", "phenotype": "celltypes"}))
    # A stage the data cannot serve is still to do: never counted.
    assert _stage(view, "distance")["status"] == "blocked" and view["progress"]["blocked"] == 1
    seen.append(view["progress"]["done"])
    # A rerun of a done step keeps its place.
    cells[-1] = {**_cell("c", "celltypes"), "state": "running"}  # its last result is still shown
    view = workflow.view(doc, WORK, _bits(doc, {}, {"qc": "flags", "phenotype": "celltypes"}))
    seen.append(view["progress"]["done"])
    assert seen == [1, 2, 3, 4, 4], seen


def test_ux_r5_01_outdated_counts_as_done_and_is_said(gated):
    doc = _doc([_cell("p", "prepare"), _cell("q", "quality", label="qc")], skipped=["identity"])
    listed = [{"id": "prepare", "optional": False, "status": "done"},
              {"id": "quality", "optional": False, "status": "outdated"},
              {"id": "identity", "optional": False, "status": "skipped"},
              {"id": "celltypes", "optional": False, "status": "blocked"},
              {"id": "composition", "optional": False, "status": "locked"},
              {"id": "umap", "optional": True, "status": "done"}]
    assert workflow.progress_of(listed) == {"done": 3, "total": 5, "outdated": 1, "blocked": 1}
    assert workflow.view(doc, WORK, _bits(doc, roles={"qc": "flags"}))["progress"]["done"] == 3
    flow = _js("scimapWorkflow.js")
    assert '" out of date"' in flow and '" not possible here"' in flow


# -- UX-R5-02, BEGINNER-R5-03, POWER-USER-R5-07: the Cell types stage ---------------------------------------


def test_ux_r5_02_gates_in_the_data_are_said_and_the_stage_is_not_done(gated):
    doc = _doc([_cell("p", "prepare")], skipped=["quality"])
    view = workflow.view(doc, WORK, _bits(doc))
    identity = _stage(view, "identity")
    assert identity["status"] == "current" and identity["choose"]["chosen"] is None
    assert identity["found"]["text"] == "Gates set · 13 of 13 markers"
    assert identity["found"]["note"] == "You already set gates in the viewer: 13 of 13 markers."
    # The route cards are shown once, with the gates' own card suggested.
    shown = {o["id"]: o["recommended"] for o in identity["choose"]["options"]}
    assert shown == {"gating": False, "viewer": True, "clustering": False}
    assert view["current"] == "identity"
    flow = _js("scimapWorkflow.js")
    assert "st.found.text" in flow and "sm-wf-route-found" in flow and "st.found.note" in flow


def test_power_user_r5_07_name_the_cell_types_is_never_done_after_prepare_only(gated):
    doc = _doc([_cell("p", "prepare")])
    view = workflow.view(doc, WORK, _bits(doc))
    assert _stage(view, "identity")["status"] != "done"
    assert view["progress"]["done"] == 1


def test_beginner_r5_03_a_chosen_route_reads_chosen_not_done(gated):
    doc = _doc([_cell("p", "prepare")], skipped=["quality"])
    workflow.apply(doc, {"op": "choose", "stage": "identity", "option": "viewer"}, WORK, _bits(doc))
    identity = _stage(workflow.view(doc, WORK, _bits(doc)), "identity")
    assert identity["status"] == "done" and identity["choose"]["chosen"] == "viewer" and "found" not in identity
    flow = _js("scimapWorkflow.js")
    assert '"Chosen: " + chosen.title' in flow


def test_ux_r5_02_clusters_in_the_data_are_said_and_a_run_resolves_the_route(monkeypatch):
    monkeypatch.setattr(gates, "state", lambda document: {})
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: None)
    doc = _doc([_cell("p", "prepare")], skipped=["quality"])
    identity = _stage(workflow.view(doc, WORK, _bits(doc, roles={"leiden": "clusters"})), "identity")
    assert identity["status"] == "current" and identity["found"]["text"] == "Clusters in the data"
    # A Clustering step that ran is the route, chosen or not.
    doc["cells"].append(_cell("k", "cluster"))
    identity = _stage(workflow.view(doc, WORK, _bits(doc, roles={"leiden": "clusters"})), "identity")
    assert identity["status"] == "done" and identity["choose"]["chosen"] == "clustering"


def test_power_user_r5_07_a_later_step_that_ran_on_the_gates_resolves_the_route(gated):
    doc = _doc([_cell("p", "prepare"), _cell("c", "celltypes")], skipped=["quality"])
    identity = _stage(workflow.view(doc, WORK, _bits(doc, roles={"phenotype": "celltypes"})), "identity")
    assert identity["status"] == "done" and identity["choose"]["chosen"] == "viewer"


# -- UX-R5-12, UX-R5-07: the Next block ----------------------------------------------------------------------


def test_ux_r5_12_the_leave_out_subset_belongs_to_check_quality(monkeypatch, gated):
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: {"flagged": 30, "n_cells": 100}
                        if run_id == "r_q" else None)
    leave = _cell("s", "subset")
    leave["params"] = {"where": {"qc": ["keep"]}, "name": "Passed quality"}
    other = _cell("o", "subset")
    other["params"] = {"where": {"leiden": ["3"]}}
    doc = _doc([_cell("p", "prepare"), _cell("q", "quality", label="qc"), leave, other])
    quality = _stage(workflow.view(doc, WORK, _bits(doc, roles={"qc": "flags"})), "quality")
    assert quality["cells"] == ["q", "s"] and quality["status"] == "done"
    # The check line is still Check quality's own.
    assert quality["check"]["text"].startswith("Check this first: 30.0% of cells are flagged")


def _flow_harness(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    harness = """
const fs = require("fs");
const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k != null && k !== false) });
const text = (n) => n == null ? "" : typeof n === "string" ? n : (n.kids || []).map(text).join("");
const find = (n, cls) => !n || typeof n === "string" ? null : n.tag.includes(cls) ? n : (n.kids || []).map((k) => find(k, cls)).find(Boolean) || null;
global.window = { ScimapDom: { h, icon: () => null, button: (label) => h("button.sm-btn", null, label), iconButton: () => null },
    ScimapKit: { STATES: { done: { word: "Done" }, outdated: { word: "Out of date" }, running: { word: "Running" }, failed: { word: "Needs fixing" } } } };
global.requestAnimationFrame = () => 0;
eval(fs.readFileSync(process.argv[1], "utf8"));
const F = window.ScimapWorkflow;
""" + script
    done = subprocess.run([node, "-e", harness, str(STATIC / "scimapWorkflow.js")], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


WS = """
const stages = [
  { id: "prepare", index: 1, title: "Prepare the data", status: "done", cells: ["p"], requires: [] },
  { id: "quality", index: 2, title: "Check quality", status: "done", cells: ["q", "s"], tool: "quality", requires: ["prepare"] },
  { id: "identity", index: 3, title: "Name the cell types", status: "current", cells: [], requires: ["prepare"],
    choose: { chosen: null, options: [{ id: "viewer", title: "From gates", tool: "gating", route: { order: 0 } }] } },
];
const ws = { view: { workflow: { mode: "guided", status: "active", stages }, notebook: { cells: [{ id: "p" }, { id: "q", tool: "quality" }, { id: "s", tool: "subset" }] } } };
"""


def test_ux_r5_12_the_next_block_follows_the_leave_out_subset():
    out = _flow_harness(WS + """
const q = F.stepFoot(ws, { id: "q", tool: "quality" });
const s = F.stepFoot(ws, { id: "s", tool: "subset" });
process.stdout.write(JSON.stringify([q, Boolean(find(s, "sm-wf-nextblock")), text(find(s, "sm-wf-nextblock-ttl"))]));
""")
    assert out == [None, True, "Name the cell types"]


def test_ux_r5_07_a_compact_next_line_sits_under_the_headline():
    out = _flow_harness(WS + """
const line = F.nextLine(ws, { id: "s", tool: "subset" });
const none = F.nextLine(ws, { id: "q", tool: "quality" });
process.stdout.write(JSON.stringify([line && line.attrs["data-next"], text(line), none]));
""")
    assert out[0] == "identity" and out[2] is None
    assert out[1] == "NextStep 3 · Name the cell typesChoose how"  # a route still to choose: to the cards
    cells = _js("scimapCells.js")
    head = cells[cells.index("function headline(cell, body, ctx)"):cells.index("function stabilityRow")]
    # Owner 2026-12-05: Next is not in the result; it stands under the step, outside its card.
    assert "ctx.nextLine(cell)" not in head
    assert "section.smAfter = after(cell, ctx" in cells
    assert "anchor.after(node.smAfter)" in _js("scimapWorkspace.js")


# -- UX-11: Custom start cards ----------------------------------------------------------------------------


def test_ux_11_start_cards_follow_the_data_kind():
    imaging = modes.start_cards("imaging")
    assert [c["id"] for c in imaging] == ["quality", "celltypes", "cluster"]
    assert imaging[2]["title"] == "Cluster cells" and "marker" in imaging[2]["text"]
    st = modes.start_cards("st-cell")
    assert [c["id"] for c in st] == ["normalize", "cluster", "markers"]
    assert [c["title"] for c in st] == ["Normalize", "Cluster cells", "Find markers"]
    assert "gene" in st[1]["text"] and "{" not in " ".join(c["text"] for c in st)
    assert modes.start_cards("st-spot")[1]["title"] == "Cluster spots"
    assert modes.start_cards(None) == imaging
    work = _js("scimapWorkspace.js")
    empty = work[work.index("paintEmpty(nb, anchor) {"):work.index("signature(cell) {")]
    assert "this.view.start" in empty and '"Cluster cells"' not in empty and "CD3+ is a T cell" not in empty


# -- BIOLOGIST-12, BEGINNER-R5-05: the last card -------------------------------------------------------------------


def test_biologist_12_end_card_reads_computed_could_mean_look_next(monkeypatch):
    results = {
        "r_k": {"groups": [{"id": "1", "pct": 60.0}, {"id": "2", "pct": 40.0}],
                "headline": {"strong": "2 clusters", "rest": " across 100 cells."}},
        "r_n": {"groups": [{"id": "T", "pct": 60.0}, {"id": "B", "pct": 40.0}],
                "headline": {"strong": "2 groups", "rest": " named."}},
        "r_i": {"headline": {"strong": "B cells sit next to T cells", "rest": " 1.8x more than by chance."}},
    }
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: results.get(run_id))
    doc = _doc([_cell("p", "prepare"), _cell("k", "cluster"), _cell("n", "name_groups"), _cell("i", "interaction")])
    listed = [{"id": "cluster", "status": "done", "cells": ["k"]}, {"id": "name_groups", "status": "done", "cells": ["n"]},
              {"id": "interaction", "status": "done", "cells": ["i"]}]
    card = workflow.final_summary(doc, WORK, listed)
    sections = {s["id"]: s for s in card["sections"]}
    assert [s["title"] for s in card["sections"]] == ["Computed", "Could mean", "Look next"]
    # Name groups and Clustering say the same groups: the named ones speak, once (2026-12-06 audit).
    assert [i["text"] for i in sections["computed"]["items"]] == [
        "2 groups named.", "B cells sit next to T cells 1.8x more than by chance."]
    could = [i["text"] for i in sections["could_mean"]["items"]]
    # One line per kind of result (Name groups and Clustering read alike), without its "Could mean:" lead.
    assert len(could) == 2 and could[0].startswith("Each of the 2 groups is a different cell type")
    assert could[1].startswith("Kinds that are neighbors more often than chance share a niche")
    look = [i["text"] for i in sections["look_next"]["items"]]
    assert look == [reading.look_next("name_groups", "imaging"), reading.look_next("interaction", "imaging")]
    assert all(look) and sections["computed"]["items"] == card["sentences"]
    flow = _js("scimapWorkflow.js")
    assert "f.sections" in flow and "sm-wf-final-sec-ttl" in flow
    # Every finding keeps its label (Computed, To check, Interpretation) and links to its step.
    assert 'computed: "Computed"' in flow and 'hypothesis: "Interpretation"' in flow and 'check: "To check"' in flow
    assert "sm-wf-final-step" in flow and "ws.focusCell(cell.id, true)" in flow


def test_beginner_r5_05_compare_on_the_end_card_says_why_it_cannot_run(monkeypatch):
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: None)
    doc = _doc([_cell("p", "prepare")])
    one = workflow.final_summary(doc, WORK, [])["actions"][-1]
    assert one["id"] == "compare" and one["cell"] is None
    assert one["reason"] == "Comparing groups needs at least 3 samples in each group." and "instead" not in one
    said = {"compare": {"enabled": False, "reason": "Needs 3 samples per group (condition: a 1, b 2)"}}
    three = workflow.final_summary(doc, {**WORK, "images": ["a", "b", "c"]}, [], {"availability": said})
    assert three["actions"][-1]["reason"] == said["compare"]["reason"]
    assert "Cell composition" in three["actions"][-1]["instead"]
    ready = workflow.final_summary(doc, {**WORK, "images": ["a", "b", "c"]}, [],
                                   {"availability": {"compare": {"enabled": True}}})
    assert "reason" not in ready["actions"][-1]
    doc["cells"].append(_cell("c", "compare"))
    assert "reason" not in workflow.final_summary(doc, WORK, [])["actions"][-1]
    flow = _js("scimapWorkflow.js")
    assert "why.hidden = false" in flow and 'aria-describedby", "sm-wf-final-why"' in flow


# -- UX-R5-16: Check quality's reading ------------------------------------------------------------------------


def test_ux_r5_16_check_quality_has_its_own_reading():
    tissue = reading.for_view("quality", "tissue", "imaging")
    assert "flagged cells" in tissue["question"]
    words = json.dumps(tissue)
    assert "Spatial distance" not in words and "macrophages" not in words and "tumour nests" not in words
    assert tissue["next"] == "View in tissue, then decide each finding in the QC review."
    assert [p["see"] for p in tissue["patterns"]] == ["Flagged cells fill a patch.", "Flagged cells line the tissue edge.",
                                                     "Flagged cells are scattered evenly."]
    assert reading.for_view("quality", "tissue", "st-spot")["question"].endswith("flagged spots, and for what reason?")
    # Every family has its next experiment for the last card, and the files are sound.
    assert reading.look_next("quality", "imaging") == "Review the flagged cells, finding by finding, then keep or exclude each."
    assert reading.check() == []


def test_ux_r5_02_some_gates_suggest_finishing_them_in_the_viewer_unless_there_is_no_image(monkeypatch):
    monkeypatch.setattr(gates, "state", lambda document: {f"M{i}": ["a"] for i in range(11)})
    monkeypatch.setattr(gates, "progress", lambda document, work=None, status=None: {
        "gated": 11, "total": 13, "done": False, "missing": ["M11", "M12"], "text": "11 of 13 markers gated"})
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: None)
    doc = _doc([_cell("p", "prepare")], skipped=["quality"])
    identity = _stage(workflow.view(doc, WORK, _bits(doc)), "identity")
    assert identity["status"] == "current" and identity["found"]["option"] == "viewer"
    assert identity["found"]["text"] == "Gates set · 11 of 13 markers"
    assert [o["id"] for o in identity["choose"]["options"] if o["recommended"]] == ["viewer"]
    # A table-only project: the viewer route is locked, so gating on the data -- the same gates -- is the
    # suggestion (D6; owner 2026-12-05).
    bits = {**_bits(doc), "images_missing": ["a"]}
    identity = _stage(workflow.view(doc, WORK, bits), "identity")
    assert identity["status"] != "done" and identity["found"]["text"].startswith("Gates set")
    assert [o["id"] for o in identity["choose"]["options"] if o["recommended"]] == ["gating"]
