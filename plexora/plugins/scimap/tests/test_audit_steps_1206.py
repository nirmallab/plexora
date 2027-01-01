"""Audit of every analysis step on the 4-image cohort (2026-12-06, after fdcff8d0).

Each test names what the walk found: a colour that read backwards, a sentence that claimed more than the
numbers, a column a rerun kept that the page called imported, a Run all that stopped at a test 4 images can
never pass, and the page details that went stale or blue.
"""

from __future__ import annotations

from pathlib import Path
import re

import pandas as pd
import pytest

from plexora.plugins.scimap.server import dataview, datacard, headlines, notebooks, palette, reading, runner, \
    store, views
from plexora.plugins.scimap.server.adapter import RunError

STATIC = Path(__file__).resolve().parents[1] / "static"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _texts(said):
    return [s["text"] for s in said]


# -- colours that carry a meaning ------------------------------------------------------------------------------


def test_hot_is_warm_and_cold_is_cool_whatever_the_order():
    """Hotspots' calls came out hot blue, cold orange (SCIMAP Pro's palette in category order)."""
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    out = palette.assign(pd.Series(pd.Categorical(["hot", "none"], categories=["hot", "cold", "none"])))
    assert out == {"hot": palette.SEMANTIC["hot"], "cold": palette.SEMANTIC["cold"], "none": palette.SEMANTIC["none"]}
    # A column of other values keeps SCIMAP Pro's colours.
    plain = palette.assign(pd.Series(pd.Categorical(["a", "b"])))
    assert set(plain) == {"a", "b"} and palette.SEMANTIC["hot"] not in plain.values()


def test_cells_quality_keeps_are_grey_under_the_coloured_flags():
    """Check quality's bars were mostly pink: "keep" took a palette colour."""
    out = palette.assign(pd.Series(pd.Categorical(["keep", "edge", "isolated", "crowded"])))
    assert out["keep"] == palette.KEEP_COLOR
    assert len({out["edge"], out["isolated"], out["crowded"]} - {palette.KEEP_COLOR}) == 3


# -- sentences that said more than the numbers -----------------------------------------------------------------


def _correlation(z):
    names = ["CD3", "CD8", "SMA"]
    return {"figure": {"data": [{"type": "heatmap", "x": names, "y": names, "z": z}]}}


def test_no_pair_is_named_when_every_correlation_is_weak():
    """"SMA and CD8 rise and fall together the most (correlation 0.01)" read as a finding."""
    said = reading.in_result("expression", "correlation", {"unit": {"text": "4 images"}},
                             entry=_correlation([[1, 0.01, -0.03], [0.01, 1, 0.0], [-0.03, 0.0, 1]]), mode="imaging")
    texts = _texts(said)
    assert "No two markers rise and fall together: every correlation is between -0.03 and 0.01." in texts
    assert not any("the most" in t or "may mark the same" in t for t in texts)
    strong = reading.in_result("expression", "correlation", {"unit": {"text": "4 images"}},
                               entry=_correlation([[1, 0.7, 0.0], [0.7, 1, 0.1], [0.0, 0.1, 1]]), mode="imaging")
    assert any(t.endswith("rise and fall together the most (correlation 0.70).") for t in _texts(strong))


def test_a_neighborhood_is_mostly_a_kind_only_when_most_of_it_is():
    """"domain_2 is mostly group 4: 19% of its cells"."""
    body = {"column": "neighborhoods_r42_n3",
            "groups": [{"id": "0", "count": 600, "pct": 60.0}, {"id": "1", "count": 400, "pct": 40.0}],
            "composition": {"kinds": ["B cell", "T cell", "Tumor"], "fractions": [[0.19, 0.4, 0.41], [0.8, 0.1, 0.1]]},
            "near_duplicates": [], "unit": {"text": "4 images"}}
    texts = _texts(reading.in_result("neighborhoods", "holds", body, mode="imaging"))
    assert any("largest share is Tumor: 41% of its cells." in t for t in texts)
    assert any("is mostly B cell: 80% of its cells." in t for t in texts)
    assert not any("mostly Tumor" in t for t in texts)


def test_a_number_label_is_named_by_its_column_without_the_settings_part():
    """"leiden_r0p6 7: 0.81x the share in B vs A" (Fold change, Compare groups, Association, Survival)."""
    assert headlines.feature_name("7", "leiden_r0p6") == "cluster 7"
    assert headlines.feature_name("3", "neighborhoods_r42_n6") == "neighborhood 3"
    assert headlines.feature_name("3", "neighborhoods") == "neighborhood 3"
    assert headlines.feature_name("2", "aggregates_p60_r42") == "aggregate 2"
    assert headlines.feature_name("1", "my_groups") == "my_groups 1"
    assert headlines.feature_name("B cell", "leiden_r0p6") == "B cell"


# -- a rerun's earlier column is the step's own ------------------------------------------------------------------


def _doc_after_rerun():
    run = {"run_id": "r2", "status": "done", "outputs": ["obs:leiden_r1"],
           "effective": {"label": "leiden_r1", "inputs": {}}}
    batch = {"run_id": "r3", "status": "done", "outputs": ["obsm:integrate_harmony_imageid"],
             "effective": {"label": "integrate_harmony_imageid", "inputs": {}}}
    return {"cells": [{"id": "c1", "tool": "cluster", "run": run,
                       "names": {"leiden_r0p6": "leiden_r0p6", "leiden_r1": "leiden_r1"}},
                      {"id": "c2", "tool": "batch", "run": batch,
                       "names": {"integrate_harmony_imageid": "integrate_harmony_imageid"}}]}


def test_view_data_names_the_step_behind_an_earlier_settings_column():
    """View data said "with the data" for leiden_r0p6 once Clustering v2 wrote leiden_r1."""
    made = dataview._made_by(_doc_after_rerun())  # noqa: SLF001
    assert made["obs:leiden_r0p6"] == made["obs:leiden_r1"] == "Clustering"
    assert made["obsm:integrate_harmony_imageid"] == "Batch correction"
    assert "obs:integrate_harmony_imageid" not in made
    # Columns a step writes beside its result (`<label>_<name>`) are its own too; the longest name wins.
    made["obs:leiden_r1_named"] = "Name groups"
    assert dataview._made_by_prefix(made, "obs", "leiden_r0p6_7") == "Clustering"  # noqa: SLF001
    assert dataview._made_by_prefix(made, "obs", "leiden_r1_named_x") == "Name groups"  # noqa: SLF001
    assert dataview._made_by_prefix(made, "obs", "batch") is None  # noqa: SLF001


def test_prepare_never_offers_an_earlier_settings_column_as_already_in_the_file():
    """Prepare's card offered leiden_r0p6 as "Already in the file: clusters · Use these"."""
    assert {"leiden_r0p6", "leiden_r1"} <= datacard._made_by_steps(_doc_after_rerun())  # noqa: SLF001


# -- Run all on 4 images ------------------------------------------------------------------------------------------


def test_run_all_goes_past_a_statistics_step_that_cannot_test(monkeypatch):
    """With 2 images per group Compare groups refuses, and Run all stopped there: nothing after it ran."""
    cells = [{"id": "c_a", "tool": "composition", "params": {}, "run": None, "stale": None, "job_id": None},
             {"id": "c_b", "tool": "compare", "params": {"by": "condition", "confirmed": True}, "run": None,
              "stale": None, "job_id": None},
             {"id": "c_c", "tool": "hotspots", "params": {}, "run": None, "stale": None, "job_id": None},
             {"id": "c_d", "tool": "distance", "params": {}, "run": None, "stale": None, "job_id": None},
             {"id": "c_e", "tool": "interaction", "params": {}, "run": None, "stale": None, "job_id": None}]
    made = store.create({"title": "Run all", "cells": cells, "context": {}})
    submitted = []

    def fake(notebook_id, cell_id, **_k):
        if cell_id in ("c_b", "c_d"):
            raise RunError("too_few_samples" if cell_id == "c_b" else "invalid_input", "no")
        submitted.append(cell_id)
        return {"job_id": "j_" + cell_id}

    monkeypatch.setattr(notebooks, "run_cell", fake)
    answer = notebooks.run_all(made["id"])
    # The refused test is said on its step, and the steps after it still queue...
    assert submitted == ["c_a", "c_c"]
    assert [q.get("cell_id") for q in answer if q.get("error")] == ["c_b", "c_d"]
    # ...until a step others may read refuses: that one still stops the chain.
    assert "c_e" not in submitted and not runner.active(made["id"])
    workspace = _js("scimapWorkspace.js")
    run_all = workspace[workspace.index("async runAll("):workspace.index("async cancel(")]
    assert '"Some steps did not run"' in run_all and '"Run all stopped"' in run_all


# -- the page -------------------------------------------------------------------------------------------------------


def test_confirming_a_comparison_redraws_the_step():
    """The step's signature includes `confirm`, so a comparison agreed to elsewhere (the assistant) redraws it. Run is
    the yes: no separate Confirm stands before it (2026-12-29)."""
    workspace = _js("scimapWorkspace.js")
    signature = workspace[workspace.index("        signature(cell) {"):workspace.index("        workflowKey() {")]
    assert "cell.confirm" in signature
    cells = _js("scimapCells.js")
    assert "confirmed: true" in workspace and "Confirm the comparison first" not in cells


def test_rank_by_labels_fit_their_equal_segments():
    """"Fold change" was cut to "Fold cha..." in the sidebar's three equal segments."""
    from plexora.plugins.scimap.server import views as v

    c = v.Ctx(tool="markers", label="m", source="leiden", image="imageid", images=["a"], markers=["CD3"],
              columns={}, layer=None, log=None, x="X_centroid", y="Y_centroid")
    labels = [choice["label"] for choice in v.controls(c)["rank"]["choices"]]
    assert labels == ["AUROC", "Score", "Log FC"] and max(len(x) for x in labels) <= 6


def test_association_has_its_own_icon_not_the_more_menu_dots():
    from plexora.plugins.scimap.server import tools

    icon = tools.TOOLS["association"]["icon"]
    assert icon != "dots" and re.search(rf"\n\s+{icon}: '", _js("scimapIcons.js"))


def test_sidebar_details_that_read_wrong():
    inspector = _js("scimapInspector.js")
    # The sidebar's Steps list (and its view counts) gave way to the rail (scimapFollow.js).
    assert "sm-insp-step-n" not in inspector
    # A finished step with no plot does not say it has not run.
    card = inspector[inspector.index("        stepCard(cell) {"):inspector.index("        closeButton() {")]
    assert 'cell.state === "done" ? doneNote(tool, cell)' in card
    # Only a tool whose result has no views says it has no plots; a folded one says where they are (2026-12-23).
    note = inspector[inspector.index("function doneNote(tool, cell)"):inspector.index("    function readWidth()")]
    assert 'return null;' in note and "Its plots show here when the step is open." in note
    # Reset view folds to its icon in the default sidebar, so Figure Builder keeps its words inside its border.
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    assert ".sm-insp-reset.is-view-reset > span:not(.sm-ic)" in css and "is-view-reset" in inspector
    # The notebook menu is as tall as the room under it, not a fixed 360 px that cut its last item.
    assert 'node.style.maxHeight = "360px"' not in _js("scimapWorkspace.js")


def test_the_notebook_and_its_data_are_behind_one_cog():
    """Save data and the notebook menu were two icons in the top bar (owner, 2026-12-30)."""
    js = _js("scimapWorkspace.js")
    bar = js[js.index("        notebookHeader(o) {"):js.index("        paintHeader() {")]
    assert bar.count("sm-nb-menu") == 1 and 'icon("cog", "sm")' in bar and "saveDataDialog" not in bar
    menu = js[js.index("        notebookMenu(anchor) {"):js.index("        dataChoice() {")]
    for said in ("Notebooks", "New notebook", "On this data", "On other data…", "Save data…", "Rename", "Duplicate", "Delete", "Import notebook",
                 "Export notebook", "Change results folder…", "Settings…", "Restore deleted steps"):
        assert f'"{said}"' in menu, said
    # The lists it opens in place are out of reach while they are closed.
    assert 'toggleAttribute("inert", !on)' in menu


def test_the_data_tools_always_carry_their_names():
    """View data, ROIs and Subsets are never icons alone, however narrow the window (owner, 2026-12-31)."""
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    for rule in re.findall(r"([^{}]*sm-tbtn-label[^{}]*)\{([^{}]*)\}", css):
        assert "display: none" not in rule[1], rule[0]


def test_no_blue_rings_on_the_notebook_page():
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    embed = (STATIC / "scimapEmbed.css").read_text(encoding="utf-8")

    def rule(text, selector):
        start = text.index(selector + " {")
        return text[start:text.index("}", start)]

    assert ".sm-view.is-picked {" not in css      # the chosen plot has no frame of its own (owner, 2026-12-31)
    for selector in (".sm-cell.is-configure", ".sm-cell.is-flash", ".sm-menu-item.is-current",
                     '.sm-format[aria-checked="true"]', ".sm-input:focus", ".sm-search:focus-within",
                     ".sm-chip-btn.is-open"):
        body = rule(css, selector)
        assert "accent-channel" not in body and "2, 132, 199" not in body, selector
    assert "2, 132, 199" not in css[css.index("    --sm-focus-ring"):css.index("\n", css.index("    --sm-focus-ring"))]
    pick = rule(embed, ".sm-pick:focus-visible,\n.sm-pick.is-open")
    assert "0284c7" not in pick and "2, 132, 199" not in pick
    assert "body:has(> .sm-workspace) :focus-visible" in css
