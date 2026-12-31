"""Words, the availability row, messages and forms (proposal C1, C2, C8, C9; WP14).

One state table and one name for each thing (C1); a blocked tool names the
step that unlocks it, in its tooltip, and tools the data is not for fold at
the foot (C2);
refusals stay where they happened, dialogs keep focus, a delete's Undo lasts
(C8); seeds and method choices under More settings, automatic values say
their source, a long run says so first (C9). Each test names the finding it
covers.
"""

from __future__ import annotations

from pathlib import Path
import re

import pytest

from plexora.plugins.scimap.server import graph, install, lexicon, notebooks, runner, store, tools

PLUGIN = Path(__file__).resolve().parents[1]
STATIC = PLUGIN / "static"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


# -- C1: words -------------------------------------------------------------------------


def test_ux_03_one_state_table_on_the_server_and_the_page():
    kit = _js("scimapKit.js")
    block = kit[kit.index("const STATES = {"):kit.index("};", kit.index("const STATES = {"))]
    page = dict(re.findall(r"(\w+): \{ word: \"([^\"]+)\"", block))
    assert page == {state: said["word"] for state, said in lexicon.STATES.items()}
    assert lexicon.STATES["outdated"]["word"] == "Out of date"
    assert lexicon.STATES["needs_fixing"]["word"] == "Needs fixing"
    # The step, the plot sidebar, the guided list and history read the table.
    for name in ("scimapCells.js", "scimapInspector.js", "scimapWorkflow.js", "scimapHistory.js"):
        text = _js(name)
        for old in ('"Completed"', '"Input changed"', '"Inputs changed"', '"Did not finish"', '"Data changed"'):
            assert old not in text, (name, old)
        assert re.search(r"(ScimapKit|Kit)\.(STATES|stateOf|stateWord)", text), name


def test_ux_03_an_input_gone_reads_needs_fixing_with_its_cause():
    assert lexicon.state_word("outdated", {"derived": "needs_fixing", "reason": "x"}) == "Needs fixing"
    assert lexicon.state_word("outdated", {"derived": "outdated"}) == "Out of date"
    assert lexicon.state_word("done") == "Done"
    assert lexicon.state_word("nonsense") == "Not run"
    # The page shows the cause as the pill's tooltip.
    cells = _js("scimapCells.js")
    assert 'cause ? { "data-tooltip": cause }' in cells


def test_ux_14_every_jump_to_the_tissue_is_view_in_tissue():
    for path in STATIC.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        for old in ('"View in viewer"', '"Open in viewer"', '"View in the image viewer"', '"Open in the viewer"'):
            assert old not in text, (path.name, old)
    assert _js("scimapCells.js").count('"View in tissue"') >= 3
    assert '"View in tissue"' in _js("scimapEmbed.js")
    # The Gate step's jump opens gating on the image, its first action (owner, 2026-12-05).
    assert 'button("Gate on the image"' in _js("scimapGate.js")
    assert '"gate.viewer"' in _js("scimapGate.js") and '[data-guide="gate.viewer"]' in _js("scimapGuide.js")
    assert lexicon.VIEW_IN_TISSUE == "View in tissue"


def test_ux_29_one_spelling_of_the_brand_and_of_neighbor():
    # Identifiers (SCIMAP Pro's `neighbourGraph` too), and a page's address on the SCIMAP Pro site
    # (/tutorials/neighbourhoods/), are not words.
    identifiers = re.compile(r"neighbour_phenotype|NeighbourPhenotype|neighbourGraph|neighbour\(|/neighbourhoods/")
    for top in ("static", "server", "guides", "tutorials", "templates"):
        for path in (PLUGIN / top).rglob("*"):
            if path.suffix not in (".js", ".py", ".yaml", ".html", ".css") or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            assert "Scimap Pro" not in text, path
            for line in text.splitlines():
                if "eighbour" in line:
                    assert identifiers.search(line), (path.name, line)
    assert tools.TOOLS["pca"]["name"] == "PCA & neighbors"


# -- C2: the availability row --------------------------------------------------------------


COLUMNS = [{"name": "condition", "n": 2}, {"name": "leiden_r1", "n": 4}]
IMAGING = {"exists": True, "markers": ["CD3", "CD8"], "images": ["a", "b", "c", "d", "e", "f"],
           "layers": ["raw", "X"], "obsm": [], "columns": COLUMNS, "uns": []}
COUNTS = {**IMAGING, "data_mode": "st-cell"}
OK = {"installed": True, "compatible": True}


@pytest.fixture
def world(monkeypatch):
    """The install and the column roles, as the test sets them."""
    from plexora.plugins.scimap.server import gates, validate

    roles = {}
    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: "")
    monkeypatch.setattr(gates, "any_set", lambda document: True)
    monkeypatch.setattr(tools, "too_few_samples", lambda document, columns: "")
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(roles))
    return roles


def _rows(document, work, hidden=()):
    rows = {tid: ({"enabled": False, "reason": "", "link": None, "hidden": True} if tid in hidden
                  else tools.availability(tid, document, work, OK)) for tid in tools.TOOLS}
    notebooks._offer_fixes(document, work, OK, rows)
    return rows


def test_ux_10_a_blocked_compare_offers_sample_details_never_a_second_prepare(world):
    world.update({"leiden_r1": "clusters"})
    document = {"cells": [{"id": "c_p", "tool": "prepare", "params": {}}], "context": {}}
    rows = _rows(document, IMAGING)
    assert rows["compare"]["enabled"] is False
    assert rows["compare"]["fix"] == {"label": "Add sample details", "action": "samples", "cell": "c_p"}
    # With no Prepare step yet, the one way in is to add it.
    rows = _rows({"cells": [], "context": {}}, IMAGING)
    assert rows["compare"]["fix"]["action"] == "add" and rows["compare"]["fix"]["tool"] == "prepare"


def test_ux_10_the_link_names_the_step_it_adds_or_goes_to(world):
    # Counts without a log layer: Clustering needs Normalize first, by name.
    rows = _rows({"cells": [], "context": {}}, COUNTS)
    assert rows["cluster"]["reason"] == "Requires normalized counts"
    assert rows["cluster"]["fix"] == {"label": "Add Normalize", "action": "add", "tool": "normalize"}
    # Normalize already in the notebook (not run yet): go to it, never add a second.
    document = {"cells": [{"id": "c_n", "tool": "normalize", "params": {}}], "context": {}}
    rows = _rows(document, COUNTS)
    assert rows["cluster"]["fix"] == {"label": "Go to Normalize", "action": "go", "tool": "normalize", "cell": "c_n"}
    # Logged counts with no PCA: the step to add is PCA & neighbors.
    rows = _rows({"cells": [], "context": {}}, {**COUNTS, "layers": ["raw", "X", "log"]})
    assert rows["cluster"]["fix"]["label"] == "Add PCA & neighbors"
    # The page names the step, never "Add it": in the row's tooltip, and a click takes it.
    workspace = _js("scimapWorkspace.js")
    assert '"Add it"' not in workspace and "a.fix.label" in workspace


def test_a_row_is_its_name_only(world):
    """Owner, 2026-12-05: no reasons under the rows. The reason and the fix are the tooltip
    (`rowTitle`); the shared-reason line above a group is gone."""
    rows = _rows({"cells": [], "context": {}}, COUNTS)
    assert rows["cluster"]["reason"]  # the server still says why: the tooltip reads it
    workspace = _js("scimapWorkspace.js")
    assert "rowTitle(t, a)" in workspace
    for gone in ("sm-tool-reason", "sm-tools-need", "sm-tool-link"):
        assert gone not in workspace and gone not in (STATIC / "scimap.css").read_text(encoding="utf-8")


def test_a_dimmed_rows_reason_is_the_fast_tooltip():
    """2026-12-23: the reason a row is dimmed is said nowhere else, and the browser's own `title` shows only
    after a second's rest, so a pointer passing over the list read nothing. A blocked row's reason, and a
    "Not for this data" row's, are `data-tooltip` (tooltip.js, at once); an open row keeps its summary as
    the plain title."""
    workspace = _js("scimapWorkspace.js")
    tip = workspace[workspace.index("rowTip(t, a) {"):workspace.index("paintToolList(list) {")]
    assert '!a.enabled && a.reason ? { "data-tooltip": text } : { title: text }' in tip
    rows = workspace[workspace.index("paintToolList(list) {"):workspace.index("/** A blocked row's way forward")]
    assert "this.rowTip(t, a)" in rows and "title: this.rowTitle(t, a)" not in rows
    assert '".sm-tool.is-not-for", Object.assign({ "data-tool": t.id, "data-tooltip": title }' in rows


def test_an_automatic_values_note_is_not_said_twice():
    """2026-12-23: Expression values showed "Automatic: log, written by Prepare" and then its help,
    "Automatic: Prepare's log layer, ...", side by side. With the automatic note shown, help that only
    explains "Automatic" is left out."""
    cells = _js("scimapCells.js")
    row = cells[cells.index("function fieldRow(f, cell, ctx, values, refresh) {"):cells.index("const control = fieldControl(")]
    assert "!(auto && /^Automatic\\b/.test(String(said)))" in row
    assert tools.LAYER_HELP.startswith("Automatic")


def test_ux_10_tools_this_data_is_not_for_fold_at_the_foot_with_the_reason(world):
    one_image = {**IMAGING, "images": ["a"]}
    rows = _rows({"cells": [], "context": {}}, one_image, hidden=("normalize",))
    assert rows["compare"]["not_for"] == {"reason": "One image cannot be compared", "instead": "composition"}
    # A tool SCIMAP Pro hides for this data keeps a reason too.
    assert rows["normalize"]["not_for"]["reason"]
    assert graph.offer("compare", graph.Context({"cells": []}, one_image, OK))["not_for"]["instead"] == "composition"
    workspace = _js("scimapWorkspace.js")
    assert '"Not for this data"' in workspace


# -- C8: messages ------------------------------------------------------------------------


def test_principles_21_run_all_refuses_every_unconfirmed_compare_at_enqueue(monkeypatch, tmp_path):
    from tests.helpers import use_data_root

    use_data_root(monkeypatch, tmp_path)
    cells = [{"id": "c_a", "tool": "composition", "params": {}, "run": None, "stale": None, "job_id": None},
             {"id": "c_b", "tool": "compare", "params": {}, "run": None, "stale": None, "job_id": None},
             {"id": "c_c", "tool": "compare", "params": {"by": "condition"}, "run": None, "stale": None,
              "job_id": None}]
    made = store.create({"title": "Run all", "cells": cells, "context": {}})
    monkeypatch.setattr(notebooks, "compare_confirm", lambda document, cell, work, roles=None:
                        {"by": "condition", "replicate": "imageid", "text": "Confirm: compare condition."})
    submitted = []
    monkeypatch.setattr(notebooks, "run_cell", lambda *a, **k: submitted.append(a) or {"job_id": "x"})
    answer = notebooks.run_all(made["id"])
    # Both refused, each on its step (not only the first); the step nothing holds up runs.
    refused = [q for q in answer if q.get("error")]
    assert [q["cell_id"] for q in refused] == ["c_b", "c_c"]
    assert all(q["error"]["code"] == "invalid_input" and q["error"]["detail"]["reason"] == "confirm" for q in refused)
    assert [a[1] for a in submitted] == ["c_a"] and not runner.active(made["id"])
    # The page marks each refused step and lists them under the title.
    workspace = _js("scimapWorkspace.js")
    run_all = workspace[workspace.index("async runAll("):workspace.index("async cancel(")]
    assert "this.local(q.cell_id).notice = q.error" in run_all and "toast(" not in run_all


def test_principles_21_refusals_stay_on_the_step_or_row_not_in_a_toast():
    workspace = _js("scimapWorkspace.js")
    refusal = workspace[workspace.index("        refusal(err, where) {"):workspace.index("// Fold or unfold at once")]
    assert "toast(" not in refusal and "ScimapError.dialog" not in refusal
    assert "this.local(w.cell).notice" in refusal and "this.rowNotices" in refusal and "this.pageNotice" in refusal
    assert 'node.setAttribute("role", "alert")' in workspace
    assert "this.refusal(err, { cell: cellId });" in workspace
    cells = _js("scimapCells.js")
    assert "function stepNotice(cell, ctx)" in cells and cells.count("stepNotice(cell, ctx)") >= 3
    # Error toasts are gone from the notebook's own paths.
    for name in ("scimapWorkflow.js", "scimapHistory.js", "scimapViews.js", "scimapChecks.js"):
        assert "toast(err.message)" not in _js(name), name


def test_ux_r2_04_a_guide_refusal_leads_to_the_unlocking_step_on_its_row():
    workflow = _js("scimapWorkflow.js")
    refused = workflow[workflow.index("function refused(ws, err)"):workflow.index("return { guiding")]
    assert '"Go to step " + cur.index' in refused and 'kind: "stage"' in refused
    assert "Switch to Custom analysis" not in refused  # a quiet link on the row, not the action
    opener = workflow[workflow.index("async function open(ws, stageId"):workflow.index("const existing = (st.cells")]
    assert "toast(" not in opener and "notice(ws, st.id" in opener
    assert '"stage"' in _js("scimapError.js")


def test_ux_r2_01_dialogs_trap_focus_return_it_and_are_named():
    workspace = _js("scimapWorkspace.js")
    dialog = workspace[workspace.index("        dialog(content, options) {"):workspace.index("// Notebook-style delete")]
    assert "const opener = document.activeElement" in dialog and "opener.focus()" in dialog
    assert 'e.key === "Tab"' in dialog and "last.focus()" in dialog and "first.focus()" in dialog
    assert '"aria-labelledby"' in dialog


def test_ux_r2_03_help_under_segmented_fields_is_drawn_and_described():
    cells = _js("scimapCells.js")
    assert 'f.kind !== "segmented"' not in cells
    assert '"aria-describedby"' in cells
    assert tools.TOOLS["markers"]["fields"][1]["help"]  # Find markers' Test caveat


def test_c8_a_deleted_step_comes_back_after_a_reload(monkeypatch, tmp_path):
    from tests.helpers import use_data_root

    use_data_root(monkeypatch, tmp_path)
    cells = [{"id": "c_1", "tool": "composition", "params": {"source": "x"}, "run": None, "stale": None,
              "job_id": None},
             {"id": "c_2", "tool": "expression", "params": {}, "run": None, "stale": None, "job_id": None}]
    made = store.create({"title": "Undo", "cells": cells, "context": {}})
    monkeypatch.setattr(notebooks, "view", lambda notebook_id, guide=True: {})
    notebooks.apply_ops(made["id"], [{"op": "remove_cell", "id": "c_1"}])
    kept = store.load(made["id"])
    assert [c["id"] for c in kept["cells"]] == ["c_2"]
    assert kept["deleted"][-1]["cell"]["params"] == {"source": "x"} and kept["deleted"][-1]["index"] == 0
    # A new page (nothing in memory): the notebook's own record brings it back, in place.
    notebooks.apply_ops(made["id"], [{"op": "restore_deleted", "id": "c_1"}])
    back = store.load(made["id"])
    assert [c["id"] for c in back["cells"]] == ["c_1", "c_2"] and back["deleted"] == []
    with pytest.raises(Exception, match="no deleted step"):
        notebooks.apply_ops(made["id"], [{"op": "restore_deleted"}])
    workspace = _js("scimapWorkspace.js")
    assert '"restore_deleted"' in workspace and "Restore a deleted step" in workspace
    assert "undoStack" not in workspace


# -- C9: forms -------------------------------------------------------------------------


def _field(tool_id, name):
    return next(f for f in tools.TOOLS[tool_id]["fields"] if f["name"] == name)


def test_power_user_13_seed_and_method_choices_sit_under_more_settings():
    for tool_id in ("cluster", "interaction", "neighborhoods"):
        assert _field(tool_id, "seed").get("group") == "advanced", tool_id
    assert _field("cluster", "method").get("group") == "advanced"
    assert _field("svg", "method").get("group") == "advanced"
    # Permutations come before Seed, both folded.
    names = [f["name"] for f in tools.TOOLS["interaction"]["fields"]]
    assert names.index("permutations") < names.index("seed")
    # D10: UMAP's seed stays on the face, with its warning.
    assert _field("umap", "seed").get("group") is None and _field("umap", "seed").get("warn_empty")
    # One plain label for a step's output name.
    labels = {f["label"] for t in tools.TOOLS.values() for f in t.get("fields") or () if f["kind"] == "label"}
    assert labels == {"Result name"}


def test_ux_20_no_runs_here_hint_for_everyone():
    assert "Runs on this computer, one step at a time" not in _js("scimapCells.js")


def test_c9_automatic_values_say_what_they_resolve_to_and_where_from():
    logged = {"exists": True, "layers": ["raw", "X", "log"], "markers": ["CD3"]}
    assert notebooks.auto_values("cluster", {}, logged) == {"layer": "Automatic: log, written by Prepare"}
    assert notebooks.auto_values("cluster", {}, {**logged, "layers": ["raw", "X"]}) == {
        "layer": "Automatic: raw, logged for this step (no log layer)"}
    assert notebooks.auto_values("cluster", {"layer": "X"}, logged) == {}
    counts = {"exists": True, "layers": ["raw", "X"], "data_mode": "st-cell"}
    assert "Normalize" in notebooks.auto_values("umap", {}, counts)["layer"]
    assert notebooks.auto_values("normalize", {}, counts) == {"counts": "Automatic: raw, the counts the reader kept"}
    assert "cell.auto[f.name]" in _js("scimapCells.js")


def test_principles_25_folded_settings_away_from_their_default_show_on_the_face():
    assert notebooks.NEW_STEP_PARAMS["quality"]["edge"] is True and _field("quality", "edge")["default"] is False
    cells = _js("scimapCells.js")
    assert "sm-face-set" in cells and "values[f.name] !== f.default" in cells


def test_wp10_left_a_long_shuffled_run_says_so_before_it_starts(monkeypatch):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    from scimappro.catalog import costs as _costs

    seen = {}

    def estimate(record, n_obs, n_vars, arguments, workers):
        seen.update(key=record["key"], n=n_obs, args=arguments)
        return (300.0 if n_obs > 1_000_000 else 2.0), "model", {}
    monkeypatch.setattr(_costs, "estimate", estimate)
    big = {"exists": True, "n_cells": 2_000_000, "markers": ["CD3", "CD8"]}
    said = notebooks.run_cost("distance", {"shuffles": 20}, big)
    assert said == {"seconds": 300.0, "basis": "model", "text": "About 5 min (rough estimate)"}
    assert seen == {"key": "sp.spatialDistance", "n": 2_000_000, "args": {"nPerms": 20, "permutation": 20}}
    assert notebooks.run_cost("distance", {"shuffles": 20}, {**big, "n_cells": 4000}) is None
    assert notebooks.run_cost("cluster", {}, big) is None
    assert "cell.cost.text" in _js("scimapCells.js")
