"""The plot sidebar, How to read this and the project switcher (proposal C6, C7, C10; WP16).

The sidebar is open by default, its view cards replace the plot they control,
and it follows the step the user chose, naming it even before it has plots
(D2, BEGINNER-R4-14). How to read this is a sidebar section beside the plot,
never a dialog over it (PR-7, BEGINNER-R4-13), from `guides/reading/<family>.yaml`
seeded from the biologist's drafts, with Observed and Hypothesis labels and one
interpretation line on the step. The project chip is a switcher (BEGINNER-05).
Each test names the finding it covers.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from plexora.plugins.scimap.server import lexicon, notebooks, reading, views

PLUGIN = Path(__file__).resolve().parents[1]
STATIC = PLUGIN / "static"
DRAFTS = PLUGIN / "audit" / "review" / "r1" / "biologist.yaml"

WORK = {"exists": True, "images": ["a"], "n_cells": 100, "markers": ["CD3", "CD8"], "columns": [],
        "data_mode": "imaging"}


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _between(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


# -- C7: the reading files ----------------------------------------------------------------------------


def test_beginner_r4_13_every_view_of_every_family_has_reading_help():
    # One file per view family, each view of the catalogue covered, no unknown view,
    # every pattern with what you see and what it may mean, and a "Could mean" line.
    assert reading.check() == []
    assert set(reading.families()) == set(views.FAMILY.values())


#: Views whose first pattern no longer reads as the draft did, and why.
REWRITTEN = {
    # UX-R5-16 (WP27): the flag map has its own reading, not the generic tissue-map draft.
    ("quality", "tissue"): "flags",
    # Text audit 2026-12-06: these maps color every cell by a number (a distance, a gene), not by a label.
    ("distance", "tissue"): "distance map", ("svg", "tissue"): "gene map",
    # These tables hold counts, shares or ranks, with no p: the draft read every table as a test table.
    ("composition", "table"): "counts", ("markers", "table"): "ranks", ("quality", "table"): "flags",
    # Red is high on the dot plot's diverging scale; "dark" is either end.
    ("groups", "dotplot"): "red", ("expression", "dotplot"): "red", ("markers", "dotplot"): "red",
    # One word for a neighborhood: "domain" is SCIMAP Pro's.
    ("neighborhoods", "holds"): "neighborhood",
    # Normalize is for counts: one panel a gene, no valley for a gate (2026-12-27).
    ("normalized", "histograms"): "counts",
}
#: Views with options (owner, 2026-12-06: Similarity compares images or kinds): the draft is the option it was
#: written for; shown together, each pattern is led by its option's title.
DRAFTED_OPTION = {("composition", "similarity"): "samples"}


def test_beginner_r4_13_reading_is_seeded_from_the_biologist_drafts():
    if not DRAFTS.is_file():
        pytest.skip("the review drafts are not in this checkout")
    drafts = yaml.safe_load(DRAFTS.read_text(encoding="utf-8"))["reading_drafts"]
    assert len(drafts) == 33
    # The tags are gone, and the spelling is the app's (UX-29: neighbor, color).
    strip = lambda t: (re.sub(r"\s*\[(obs|hyp)\]\s*", " ", t).strip()  # noqa: E731
                       .replace("neighbour", "neighbor").replace("colour", "color").replace("Colour", "Color"))
    seen = 0
    qualified = {m.groups() for m in (re.match(r"^(\w+)\s*\((\w+)\)$", d["view"]) for d in drafts) if m}
    for d in drafts:
        m = re.match(r"^(\w+)\s*\((\w+)\)$", d["view"])
        view, family = (m.group(1), m.group(2)) if m else (d["view"], None)
        # A family's own draft of a view ("table (svg)") wins over the shared one.
        families = [family] if family else [f for f in d["families"] if "(" not in f and (d["view"], f) not in qualified]
        for fam in families:
            if (fam, view) in views.RETIRED:
                continue  # a view since retired (interaction "More or less only", owner 2026-12-06)
            entry = reading.for_view(fam, view, "imaging", option=DRAFTED_OPTION.get((fam, view)))
            assert entry, (fam, view)
            if (fam, view) in REWRITTEN:
                continue
            first = strip(d["patterns"][0]["looks_like"]) if d.get("patterns") else None
            if first and "marker" not in first and "sampled" not in first:
                assert entry["patterns"][0]["see"] == first, (fam, view)
                seen += 1
    assert seen >= 30


def test_beginner_r4_13_observed_and_hypothesis_are_labelled_by_field():
    # The draft tags are gone from the text; the fields carry the label instead.
    for fam in reading.families():
        text = (reading.READING_DIR / f"{fam}.yaml").read_text(encoding="utf-8")
        assert "[obs]" not in text and "[hyp]" not in text, fam
    assert reading.OBSERVED == ("question", "see", "cannot_conclude", "mistakes", "next")
    assert reading.HYPOTHESIS == ("may_mean", "or")
    js = _js("scimapReading.js")
    assert 'said("observed", p.see)' in js and 'said("hypothesis", p.may_mean)' in js
    assert '"Observed"' in js and '"Hypothesis"' in js


def test_beginner_r4_13_reading_words_follow_the_data_mode():
    imaging = reading.for_view("expression", "dotplot", "imaging")
    st = reading.for_view("expression", "dotplot", "st-cell")
    assert "marker" in imaging["question"] and "gene" in st["question"]
    # Every brace is a lexicon word: nothing is left unfilled in any mode.
    for fam in reading.families():
        for mode in lexicon.WORDS:
            for view_id in (reading.load(fam).get("views") or {}):
                assert "{" not in yaml.safe_dump(reading.for_view(fam, view_id, mode)), (fam, view_id, mode)


def test_d8_interaction_reading_says_proximity_is_not_signalling():
    matrix = reading.for_view("interaction", "matrix")
    assert "not proof that the cells signal" in matrix["cannot_conclude"]
    said = reading.line("interaction", {})
    assert said == {"kind": "hypothesis", "text": said["text"]} and "not proof that they signal" in said["text"]


def test_beginner_r4_13_catalogue_carries_each_views_reading_without_touching_the_cache():
    c = views.context("cluster", {"label": "kmeans"}, WORK)
    catalogue = views.catalogue("cluster", c)
    body = {"run_id": "r1", "catalogue": catalogue, "figures": []}
    out = notebooks._with_reading(body, {"tool": "cluster"}, WORK)
    assert out["catalogue"]["family"] == "groups"
    assert all(v.get("how_to_read") for v in out["catalogue"]["views"])
    assert out["catalogue"]["views"][0]["how_to_read"]["question"]
    # The cached body is not changed, so its key and cache stay as they were.
    assert "how_to_read" not in catalogue["views"][0] and "family" not in catalogue
    # An imported result's empty catalogue passes through.
    assert notebooks._with_reading({"catalogue": []}, {"tool": "cluster"}, WORK) == {"catalogue": []}


def test_beginner_r4_13_one_interpretation_line_from_the_result():
    two = {"groups": [{"id": "1", "pct": 60}, {"id": "2", "pct": 40}]}
    said = reading.line("cluster", two, "imaging")
    assert said["kind"] == "hypothesis"
    assert said["text"].startswith("Could mean: each of the 2 groups is a different cell type")
    # A line that counts groups needs the result's groups.
    assert reading.line("cluster", {"groups": [{"id": "1"}]}) is None
    assert reading.line("prepare", two) is None
    assert "gene" in reading.line("markers", {}, "st-cell")["text"]


def test_beginner_r4_13_summary_carries_the_interpretation(monkeypatch):
    doc = {"id": "nb", "cells": [{"id": "c1", "tool": "cluster"}]}
    monkeypatch.setattr(notebooks, "_summary", lambda *a, **k: {"groups": [{"id": "a", "pct": 50}, {"id": "b", "pct": 50}]})
    monkeypatch.setattr(notebooks.store, "load", lambda nb: doc)
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell: WORK)
    body = notebooks.summary("nb", "c1")
    assert body["interpretation"]["kind"] == "hypothesis"
    assert "2 groups" in body["interpretation"]["text"]
    assert body["check"]["tone"] == "ok"  # the check line is still there


def test_beginner_r4_13_how_to_read_opens_beside_the_plot_never_over_it():
    reading_js = _js("scimapReading.js")
    # No dialog, modal or scrim: it is drawn in the sidebar.
    assert not re.search(r"dialog|modal|scrim|overlay", reading_js, re.I)
    insp = _js("scimapInspector.js")
    assert 'this.section("read", "How to read this"' in insp
    # Last in the list for every kind of plot, and folded until asked for (owner, 2026-12-28).
    for part in (_between(insp, "plotSections(cur) {", "readSection(cur) {"), _between(insp, "embeddingSections(cur) {", "countText(embed) {")):
        assert re.search(r"this\.exportSection\(cur\),\s*this\.readSection\(cur\),?\s*\];", part)
    assert 'folded: "read"' in insp and "this.acc.fold()" in insp
    # The step's line opens the sidebar on that section; a plot's own bar has no button for it (owner, 2026-12-31).
    assert "How to read this" not in _js("scimapViews.js")
    cells = _js("scimapCells.js")
    assert "ScimapReading.line(body.interpretation, () => ctx.readHelp(cell.id))" in cells
    work = _js("scimapWorkspace.js")
    assert "readHelp: (id) => this.readHelp(id)" in work
    read_help = _between(work, "readHelp(cellId) {", "paintInspectorButton()")
    assert 'this.openInspector("read")' in read_help
    # Under 1180 px the sidebar is a sheet over the steps: the help folds open
    # under the step's line instead.
    assert "window.innerWidth < 1180" in read_help and 'line.after(h("div.sm-read-inline"' in read_help
    plugin = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    assert plugin.index('"scimapReading.js"') < plugin.index('"scimapInspector.js"')


# -- C6: the sidebar ------------------------------------------------------------------------------------


def test_d2_sidebar_is_open_by_default_and_cards_replace_the_plot():
    work = _js("scimapWorkspace.js")
    # Open unless the person closed it, from 1180 px (a sheet below that would cover the steps).
    assert 'inspector: store(INSPECTOR_KEY) !== "closed" && window.innerWidth >= 1180' in work
    assert "const kept = this.keptOpen();" in work and "this.inspectorOpen = kept.inspector;" in work
    insp = _js("scimapInspector.js")
    assert "Closed by default" not in insp and "Open by default (owner D2)" in insp
    # A card switches the view of the plot it controls; it never adds a panel.
    cards = _between(insp, "paintCards(cur) {", "markCards(cur) {")
    assert "V().setView(s.cell.id, p.id, v.id)" in cards and "V().add(" not in cards


def test_beginner_r4_14_sidebar_names_the_step_in_view_before_it_has_plots():
    insp = _js("scimapInspector.js")
    empty = _between(insp, "paintEmpty() {", "frame(titles, body, foot) {")
    # The step in view (scimapFollow.js) is named in the head and described, with its settings in short
    # and its one action.
    assert "this.paintStep(step)" in empty
    step = _between(insp, "paintStep(cell) {", "stepAction(cell) {")
    assert '"Step " + String(this.ctx.index(cell.id)).padStart(2, "0")' in step and "this.stepAction(cell)" in step
    card = _between(insp, "stepCard(cell) {", "closeButton() {")
    assert "tool.summary" in card and "Its views show here once it has run." in card
    assert "window.ScimapFollow.settings(" in card
    # Once the step has plots (it ran), the sidebar shows them.
    assert "V().select(step.id, first)" in empty
    grid = _between(_js("scimapViews.js"), "function grid(cell, ctx, run, figs, hooks) {", "function paintGrid(")
    assert "if (!selected) notify();" in grid


# -- C10: the project switcher ---------------------------------------------------------------------------


def test_beginner_05_project_chip_is_a_switcher():
    work = _js("scimapWorkspace.js")
    picker = _between(work, "async projectPicker(anchor) {", "createDataset() {")
    for label in ('"Open project…"', '"Open dataset…"', '"Create dataset"'):
        assert label in picker
    assert 'this.pickPlace(anchor, "project")' in picker and 'this.pickPlace(anchor, "dataset")' in picker
    # A project's chip opens it too (it did nothing before), and setting up is in it.
    assert '"Set up the data"' in picker
    head = _between(work, "notebookHeader(o) {", "this.savedNode =")
    assert "onclick: (e) => this.projectPicker(e.currentTarget)" in head and "is-static" not in head
    assert '"aria-haspopup": "menu"' in head
    other = _between(work, "        header(kind, options) {", "// Whether the notebook is saved")
    assert "onclick: (e) => this.projectPicker(e.currentTarget)" in other and "is-static" not in other
