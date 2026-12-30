"""The assistant's calls read as they were meant (naming.py, panelcheck.py, agentsteps.py): a marker, a cell type, a column
or a value written another way than the data has it, a refusal that says the assistant's own way on, and answers that hold
the numbers asked for. Every one was a plain request that failed on 2026-12-30."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, naming, notebooks, registry, results, samples, store, viewertools  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_handson import _done, _images, hands  # noqa: E402,F401

PANEL = ["CD3e", "CD8a", "PD-L1", "PD-1", "Pan-CK", "Ki67", "SMA"]


@pytest.mark.parametrize("said, held", [("PDL1", "PD-L1"), ("cd8", "CD8a"), ("CD3", "CD3e"), ("Ki-67", "Ki67"), ("Keratin", "Pan-CK"),
                                        ("PD-1", "PD-1"), ("CD20", None)])
def test_a_marker_is_known_by_its_other_names(said, held):
    assert naming.marker(said, PANEL) == held


def test_a_name_that_could_be_two_is_not_guessed():
    assert naming.one_of("t cell", ["T-cell", "T_cell"]) is None
    assert naming.one_of("CD8 T cells", ["CD4 T cell", "CD8 T cell"]) == "CD8 T cell"
    assert naming.key("CD4-") != naming.key("CD4"), "a sign is not punctuation"


def test_settings_are_read_as_this_data_names_them(hands):  # noqa: F811
    read = naming.Reader(hands.world.id)
    assert read.settings("expression", {"markers": ["cd3", "Keratin"], "source": "Phenotype"}) == {
        "markers": ["CD3", "PanCK"], "source": "phenotype"}
    assert read.read["Keratin"] == "PanCK"
    # The structure given where its column goes.
    if "from" in {f["name"] for f in __import__("plexora.plugins.scimap.server.tools", fromlist=["TOOLS"]).TOOLS["gradients"]["fields"]}:
        out = naming.Reader(hands.world.id).settings("gradients", {"source": "tumour cells"})
        assert out["source"] == "phenotype" and "Tumor" in str(out)
    assert naming.Reader(hands.world.id).only({"cell type": ["macrophages"]}) == {"phenotype": ["Macrophage"]}
    for wrong in ({"markers": ["CD999"]}, {"source": "no such column"}):
        with pytest.raises(Exception, match="CD999|no such column"):
            naming.Reader(hands.world.id).settings("expression", wrong)


def test_an_analysis_runs_on_what_was_meant_and_says_so(hands):  # noqa: F811
    said = _done(hands("scimap_analyze", tool="expression", params={"markers": ["cd8", "Keratin"], "source": "phenotype"}))
    assert said["status"] == "done" and said["read_as"]["Keratin"] == "PanCK"
    # Its own table counts the groups; the numbers asked for are in its plot, of the markers chosen and no other.
    table = said["plot_numbers"][0]["table"]
    assert {m for r in [table["columns"], *table["rows"]] for m in r if m in ("CD8", "PanCK", "CD3")} == {"CD8", "PanCK"}


def test_a_refusal_names_the_assistants_own_way(hands):  # noqa: F811
    said = hands("scimap_analyze", tool="survival", params={})
    assert not said["ok"] and "scimap_edit_data" in said["error"]["message"]
    said = hands("scimap_analyze", tool="compare", params={"by": "colour"})
    assert not said["ok"] and "colour" in said["error"]["message"] and "arm" in said["error"]["message"]


def test_the_outline_tells_what_the_page_shows_around_the_steps(hands):  # noqa: F811
    seen = agentsteps.outline(hands.world.id)
    assert "lengths" in seen["data"] and "_confidence" not in str(seen["data"].get("groupings"))


def test_the_rois_drawn_are_brought_in_once(hands):  # noqa: F811
    from plexora.plugins.roi.server import service

    said = hands("scimap_analyze", tool="regions")
    assert not said["ok"] and "ROIs" in said["error"]["message"]
    entry = _images(hands.world.id)[0]
    service.save_regions(entry["project"], create=[{"category": "Bed", "name": "B1", "geometry": {
        "type": "Polygon", "coordinates": [[[0, 0], [900, 0], [900, 900], [0, 900], [0, 0]]]}}])
    try:
        first = _done(hands("scimap_analyze", tool="regions"))
        assert first["status"] == "done" and first["table"]["rows"][0][1] == "Bed" and first["table"]["rows"][0][2] > 0
        assert _done(hands("scimap_analyze", tool="regions"))["cell_id"] == first["cell_id"]
    finally:
        service.save_regions(entry["project"], delete=[f["id"] for f in service.outlines(entry["project"])["features"]])


# -- a value that is not there ------------------------------------------------------------------------------------------


def test_a_column_with_an_empty_cell_is_text_that_sorts(tmp_path):
    """pandas 3 leaves a missing value a float among the strings: one empty field of a sample sheet broke every step."""
    import anndata as ad

    obs = pd.DataFrame({"arm": pd.Categorical(["R", None, "NR"]), "n": pd.array([1, None, 3], dtype="Int64"),
                        "imageid": pd.Categorical(["a", "b", "c"])}, index=list("123"))
    path = tmp_path / "x.h5ad"
    ad.AnnData(np.zeros((3, 1), "float32"), obs=obs).write_h5ad(path)
    assert sorted(results.obs_column(path, "arm").tolist()) == ["NR", "R", "nan"]
    assert np.isnan(results.obs_column(path, "n")[1])
    assert results.image_values(path, {"image_column": "imageid"}, "arm") == {"a": "R", "c": "NR"}


def test_cells_without_a_value_are_no_cell_type():
    counts = pd.DataFrame({"PD-1+": [3, 1], "PD-1-": [1, 1], "nan": [96, 98]}, index=["a", "b"])
    table, shares, left = results._with_value(counts, None)
    assert list(table.columns) == ["PD-1+", "PD-1-"] and left == 194 and shares.loc["a", "PD-1+"] == .75


def test_a_sample_nobody_filled_in_stops_no_step(hands):  # noqa: F811
    context = store.load(hands.world.id)["context"]
    names, was = [i["name"] for i in _images(hands.world.id)], samples.get(context)
    try:
        _done(hands("scimap_edit_data", samples=[{"column": "outcome", "values": {n: "yes" if k % 2 else "no" for k, n in enumerate(names[:-1])}}]))
        said = _done(hands("scimap_analyze", tool="composition", params={"source": "phenotype"}))
        assert said["status"] == "done" and "nan" not in str(said)
    finally:
        notebooks.save_samples(hands.world.id, was)


# -- the viewer ----------------------------------------------------------------------------------------------------------


def test_what_the_viewer_can_do_is_found_and_run_with_its_own_permission(hands):  # noqa: F811
    found = _done(hands("scimap_use_viewer", find="gallery of single cells"))["found"]
    assert found[0]["tool"] == "render_cell_gallery" and "marker" in found[0]["arguments"]
    ask = hands.backend.permission
    assert ask("scimap_use_viewer", {"find": "roi"}) == "read"
    assert ask("scimap_use_viewer", {"tool": "count_cells_in_roi"}) == "read"
    assert ask("scimap_use_viewer", {"tool": "delete_roi"}) == "destructive"
    said = hands("scimap_use_viewer", tool="set_gate", arguments={})
    assert not said["ok"], "gates go through the step that shows them"
    tool, given = viewertools.meant(hands.world.id, {"tool": "list_rois", "arguments": {"image": _images(hands.world.id)[0]["name"]}})
    assert tool == "list_rois" and given["project"] == _images(hands.world.id)[0]["project"]
    assert "in_the_viewer" in _done(hands("scimap_find_tool", query="cell gallery"))


def test_nothing_of_a_session_or_the_persons_files_is_offered():
    caps = viewertools.capabilities()
    assert len(caps) > 40
    assert not [n for n, c in caps.items() if c.permission == "source_file_write" or c.viewer_required or "session" in n]


def test_cells_are_colored_in_the_viewer_and_the_chat_leads_there(hands):  # noqa: F811
    cell = _done(hands("scimap_analyze", tool="composition", params={"source": "phenotype"}))["cell_id"]
    said = _done(hands("scimap_change_step", cell_id=cell, action="viewer", groups=["b cells"]))
    assert "B cell" in str(said)
    events = hands.world.events(hands.conversation)["events"]
    assert [e for e in events if e["event"] == "viewer"][-1]["cell_id"] == cell


# -- looking for an analysis -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("asked, one_of", [
    ("cell density per mm2", ("composition", "tl.cellDensity")), ("remove large cells", ("subset",)),
    ("diversity of cell types", ("composition",)), ("get rid of doublets", ("pp.detectDoublets",)),
    ("where do macrophages accumulate", ("hotspots", "aggregates")), ("follow-up time and death", ("survival",))])
def test_everyday_words_find_the_analysis(asked, one_of):
    found = [e.get("function") or e["tool"] for e in registry.search(asked, 3)]
    assert set(found) & set(one_of), found
