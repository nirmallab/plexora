"""What does not fit in the gates and cell types a result rests on is told with that result (server/secondlook.py): a
person would see it. Until 2026-12-30 only averages over the images were shown, and two swapped cell types or a gate
that caught four cells in five went into every answer unsaid."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

import plexora  # noqa: E402
from plexora.plugins.scimap.server import agentsteps, install, notebooks, notes, secondlook, store  # noqa: E402
from plexora.plugins.scimap.server.errors import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402

AI = {"kind": "assistant"}


def _planted(path, **kw):
    """The cohort with its cell types wrong in three ways, and right in `truth`."""
    import anndata as ad

    data = ad.read_h5ad(demo_cohort_write(path, **kw))
    kinds, image = data.obs["phenotype"].astype(str).to_numpy(), data.obs["imageid"].astype(str).to_numpy()
    data.obs["truth"] = pd.Categorical(kinds)
    new = kinds.copy()
    four, nine = image == "image_04", image == "image_09"
    new[four & (kinds == "B cell")], new[four & (kinds == "Macrophage")] = "Macrophage", "B cell"
    new[nine & (kinds == "Treg")] = "CD4 T cell"
    tumor = np.flatnonzero(kinds == "Tumor")
    new[tumor[::7]] = "Stroma"
    data.obs["phenotype"] = pd.Categorical(new)
    data.write_h5ad(path)
    return path


demo_cohort_write = demo_cohort.write


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("second")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root / "library")
        patch.setenv("PLEXORA_TELEMETRY", "off")
        patch.setattr(demo_cohort, "write", _planted)
        with plexora.app.app_context():
            made = demo_cohort.notebook(root)
    return made, root / "library"


@pytest.fixture
def cohort(built, monkeypatch):
    use_data_root(monkeypatch, built[1])
    with plexora.app.app_context():
        yield built[0]


needs_labels = pytest.mark.skipif(not install.has_function("tl.checkLabels"), reason="this SCIMAP Pro has no tl.checkLabels")


@needs_labels
def test_planted_mistakes_are_found_and_right_labels_are_left_alone(cohort):
    document = store.load(cohort)
    work = notebooks.work_of(document, document.get("data_current"))
    said = " ".join(d["seen"] for d in secondlook._labels(work, "phenotype", document))
    assert "image_04: B cells and Macrophage cells look swapped" in said or "image_04: Macrophage cells and B cells look swapped" in said
    assert "image_09 has no Treg" in said
    assert "Stroma cells look like Tumor cells" in said and "In every image" in said
    assert secondlook._labels(work, "truth", document) == []


@needs_labels
def test_it_comes_first_with_whatever_rests_on_it_until_it_is_settled(cohort):
    before = agentsteps.outline(cohort)["noticed"]
    assert any("swapped" in d["seen"] for d in before)
    ran = agentsteps.analyze(cohort, "distance", {"source": "phenotype"}, between={"by": "arm"}, by=AI)
    assert next(iter(ran)) == "noticed" and "noticed" not in ran["comparison"]
    assert {d["id"] for d in ran["noticed"]} == {d["id"] for d in before}
    again = agentsteps.read(cohort, ran["cell_id"])
    assert again["noticed"] == ran["noticed"]

    page = secondlook.everywhere(cohort)
    assert set(page["steps"][ran["cell_id"]]) == {d["id"] for d in before} and all(d["short"] for d in page["doubts"])
    prepare = next(c["id"] for c in store.load(cohort)["cells"] if c["tool"] == "prepare")
    assert set(page["steps"][prepare]) == {d["id"] for d in before}    # the labels came with the data

    one = next(d for d in before if "swapped" in d["seen"])
    with pytest.raises(RunError):
        notes.say(cohort, "settle", id="nothing", text="fine", by=AI)
    notes.say(cohort, "settle", id=one["id"], text="The names are swapped; the person keeps them.", by=AI)
    now = agentsteps.outline(cohort)
    assert one["id"] not in {d["id"] for d in now["noticed"]} and "The names are swapped" in now["looked_at"][0]
    notebooks.apply_ops(cohort, [{"op": "settle_doubt", "id": one["id"]}])    # and open again
    assert one["id"] in {d["id"] for d in agentsteps.outline(cohort)["noticed"]}


def test_a_step_without_labels_or_gates_has_nothing_to_say(cohort):
    prepare = next(c["id"] for c in store.load(cohort)["cells"] if c["tool"] == "prepare")
    assert secondlook.of(cohort, prepare) == []


def test_without_the_function_the_result_stands_alone(cohort, monkeypatch):
    monkeypatch.setattr(install, "has_function", lambda name: False)
    assert "noticed" not in agentsteps.outline(cohort)


def _gated(path, gate=None, images=6, cells=1500):
    """T cells carry CD3 and CD8 or FOXP3, epithelium PanCK; one image is nearly all epithelium. Gates at 5 of 10."""
    import anndata as ad

    rng = np.random.default_rng(1)
    markers, values, where = ["CD3", "CD8", "FOXP3", "CD20", "PanCK"], [], []
    for i in range(images):
        kinds = rng.choice(4, size=cells, p=[.02, .02, .02, .94] if i == 2 else [.25, .1, .15, .5])
        on = np.array([[1, 1, 0, 0, 0], [1, 0, 1, 0, 0], [0, 0, 0, 1, 0], [0, 0, 0, 0, 1]])[kinds]
        values.append(np.where(on == 1, rng.normal(7, .7, on.shape), rng.normal(3, .7, on.shape)))
        where += [f"img{i}"] * cells
    frame = pd.DataFrame(5.0, index=markers, columns=[f"img{i}" for i in range(images)])
    for (marker, image), at in (gate or {}).items():
        frame.at[marker, image] = at
    data = ad.AnnData(np.vstack(values).astype("float32"), obs=pd.DataFrame({"imageid": pd.Categorical(where)}, index=[str(i) for i in range(len(where))]),
                      var=pd.DataFrame(index=markers), uns={"gates": frame})
    data.write_h5ad(path)
    return str(path)


def test_an_image_that_is_nearly_all_tumor_has_no_wrong_gate(tmp_path):
    assert secondlook._gates_read(_gated(tmp_path / "a.h5ad"), "", "a", "imageid") == ()


def test_an_image_whose_positive_cells_are_other_cells_is_told_in_numbers_and_never_explained(tmp_path):
    """The cause is not the code's to name: such an image may have a gate that is off, or tissue of another kind."""
    import re

    path = _gated(tmp_path / "b.h5ad", {("CD20", "img1"): 2.5, ("CD3", "img4"): 9.5})
    found = {d["marker"]: d for d in secondlook._gates_read(path, "", "b", "imageid")}
    assert set(found) == {"CD20", "CD3"}
    low, high = found["CD20"]["seen"], found["CD3"]["seen"]
    assert low.startswith("img1: ") and "of cells are CD20+, against a median of" in low and "Its gate is 2.5 there, 5 in" in low
    assert high.startswith("img4: ") and "FOXP3+ cells (" in high and "Its gate is 9.5 there, 5 in" in high
    for d in found.values():
        assert not re.search(r"too (low|high)|stain|background|fail|wrong|should", d["seen"] + d["short"], re.I)
        assert re.search(r"\d+%", d["short"]) and "may be" not in d["short"]


def test_a_cluster_of_two_kinds_and_every_groups_markers_are_told():
    body = {"names": [{"cluster": "0", "name": "Immune (likely)", "notes": ["Cannot separate T cell from B cell in this cluster (CD2 in 29% of cells, CD37 in 41%)"]},
                      {"cluster": "1", "name": "Epithelial", "notes": []}],
            "groups": [{"id": "0", "count": 10}, {"id": "1", "count": 30}], "top_markers": [["CD74"], ["KRT8", "EPCAM"]]}
    assert "0 (T cell and B cell)" in agentsteps._to_split(body)
    table = agentsteps._group_rows(body)
    assert table["columns"][-2:] == ["highest in it", "what its markers say"] and table["rows"][1][-2] == "KRT8, EPCAM"
    columns = [{"key": k, "label": k} for k in ("group", "marker", "pct", "pctdiff")]
    lines = agentsteps._leaders({"tops": {g: ["A"] for g in "012"}, "table": {"columns": columns, "rows": [[g, "A", 90.0, 60.0] for g in "012"]}})
    assert lines["2"] == "A 90% (30%)"


def test_naming_a_cluster_of_two_kinds_says_what_is_left_to_do(cohort, monkeypatch):
    from plexora.plugins.scimap.server import store as kept

    made = agentsteps.analyze(cohort, "cluster", {}, by={"kind": "agent"})["cell_id"]
    label = agentsteps.saved_as(cohort, made)
    groups = agentsteps.read(cohort, made)["table"]["rows"]
    named = agentsteps.analyze(cohort, "name_groups", {"source": label, "names": {str(r[0]): f"kind {i}" for i, r in enumerate(groups)}}, by=AI)
    assert "not_finished" not in named
    whole = kept.get_result

    def two(notebook_id, run_id):
        body = whole(notebook_id, run_id)
        return {**(body or {}), "names": [{"cluster": "0", "notes": ["Cannot separate T cell from B cell in this cluster (CD2 in 29%)"]}]}
    monkeypatch.setattr(kept, "get_result", two)
    assert "0 (T cell and B cell)" in agentsteps._unsplit(cohort, named["cell_id"])


def test_a_cluster_is_split_in_place_and_every_other_cell_keeps_its_group(cohort):
    from plexora.plugins.scimap.server import results

    made = agentsteps.analyze(cohort, "cluster", {"method": "kmeans", "k": 3}, by=AI)
    first = agentsteps.saved_as(cohort, made["cell_id"])
    path = notebooks.work_for(agentsteps._document(cohort), made["cell_id"])["path"]
    before = results.obs_column(path, first).astype(str)
    again = agentsteps.analyze(cohort, "cluster", {"method": "kmeans", "k": 2, "within": first, "parts": ["1"]}, by=AI)
    label = agentsteps.saved_as(cohort, again["cell_id"])
    after = results.obs_column(path, label).astype(str)
    assert label.startswith(f"{first}_split") and set(after) == {"0", "2", "1-0", "1-1"}
    assert (after[before != "1"] == before[before != "1"]).all()
    assert set(after[before == "1"]) == {"1-0", "1-1"}
    # The parts and the rest are named together, in one complete column.
    named = agentsteps.analyze(cohort, "name_groups", {"source": label, "names": {"1-0": "one kind", "1-1": "the other"}}, by=AI)
    assert {"one kind", "the other", "0", "2"} == set(results.obs_column(path, agentsteps.saved_as(cohort, named["cell_id"])).astype(str))
    # A group that is not there is refused with the ones that are.
    with pytest.raises(Exception, match="has no group 9.*0, 1, 2"):
        agentsteps.analyze(cohort, "cluster", {"method": "kmeans", "k": 2, "within": first, "parts": ["9"]}, by=AI)


def test_only_clusters_of_unrelated_kinds_are_worth_splitting():
    from plexora.plugins.scimap.server import headlines

    both, none = "Cannot separate {} from {} in this cluster (A in 1% of cells)", "PTPRC high, but no cell type fits the full profile"
    immune = [{"name": "Immune", "type": "immune"}]
    rows = [{"cluster": "2", "type": "myeloid", "notes": [both.format("Monocyte", "Macrophage")]},     # one family: Myeloid is its name
            {"cluster": "4", "type": "immune", "notes": [both.format("T cell", "B cell")]},
            {"cluster": "5", "type": None, "candidates": immune, "notes": ["High in IL7R", none]},
            {"cluster": "6", "type": None, "candidates": [], "notes": [none]},                         # nothing to go by
            {"cluster": "4-1", "type": "immune", "notes": [both.format("T cell", "B cell")]}]          # split already
    assert headlines.two_kinds({"names": rows}) == {"4": "T cell and B cell", "5": "immune cells of no single type"}


def test_the_page_offers_the_split_until_it_is_made():
    body = {"column": "leiden", "names": [{"cluster": "3", "notes": ["Cannot separate T cell from B cell in this cluster (CD2 in 29%)"]}]}
    offer = notebooks._split_offer({"cells": []}, body)
    assert offer["offer"] == {"label": "Split cluster 3", "tool": "cluster", "params": {"within": "leiden", "parts": ["3"]}}
    assert offer["text"].startswith("Cluster 3 holds more than one kind of cell by the markers (T cell and B cell).")
    assert notebooks._split_offer({"cells": [{"tool": "cluster", "params": {"within": "leiden"}}]}, body) is None
    assert notebooks._split_offer({"cells": []}, {"column": "leiden", "names": [{"cluster": "3", "notes": []}]}) is None


def test_what_to_split_is_said_as_the_call_that_does_it():
    said = agentsteps._to_split({"column": "leiden", "names": [
        {"cluster": "3", "notes": ["Cannot separate T cell from B cell in this cluster (CD2 in 29%)"]}, {"cluster": "4"}]})
    assert "3 (T cell and B cell)" in said and 'within: "leiden", parts: ["3"]' in said


def test_types_are_counted_against_clusters_for_every_label_alike():
    """No label is read as "no type" by its name, and no cutoff says a type is or is not supported: counts and shares."""
    said = agentsteps._set_against({"1": "Immune"}, ["T cell", "Unassigned", "Rare"], ["0", "1"], [[90, 10, 0], [10, 40, 0]])
    assert said == {"types": [
        {"type": "T cell", "cells": 100, "found_in": ["90% in cluster 0, where 90% of the cells are called this",
                                                      "10% in cluster 1 (Immune), where 20% of the cells are called this"]},
        {"type": "Unassigned", "cells": 50, "found_in": ["80% in cluster 1 (Immune), where 80% of the cells are called this",
                                                         "20% in cluster 0, where 10% of the cells are called this"]}]}


def test_the_test_without_some_images_is_said_in_numbers_and_never_as_holding_or_not():
    from plexora.plugins.scimap.server import asked

    less = {"p": .2, "way": -1, "same_way": False, "effect": -1.5, "effect_all": 2.0, "left": {"a": 4, "b": 5}, "out": ["i2", "i1"]}
    assert asked._less_said(less) == "Without i1 and i2: the other direction, median difference -1.5 (2 with them), p 0.2, 4 a and 5 b."
    assert asked._less_said({**less, "p": .001, "way": 1, "same_way": True}).startswith("Without i1 and i2: the same direction, ")
    assert asked._less_said({**less, "p": None, "effect": None}) == "Without i1 and i2: too few samples left to test it (4 a and 5 b)."


def test_the_cells_a_naming_step_could_not_call_are_known_by_its_own_record(monkeypatch):
    """Which labels name no kind of cell is the step's own record where it left one; their words are read only for
    labels the data came with."""
    from plexora.plugins.scimap.server import phenostep, secondlook

    monkeypatch.setattr(phenostep, "is_graph", lambda eff: eff.get("key") == "sc.phenotype")
    step = {"id": "c2", "tool": "celltypes", "run": {"effective": {"key": "sc.phenotype", "label": "phenotype", "kwargs": {"unknown": "Sin nombre"}}}}
    monkeypatch.setattr(secondlook, "_ran", lambda cell: (cell.get("run") or {}).get("effective") or {})
    document = {"cells": [{"id": "c1", "tool": "prepare"}, step]}
    assert secondlook._bare(document, "phenotype") == ("Sin nombre", "Conflict")  # noqa: SLF001
    assert secondlook._bare(document, "came_with_the_data") is None  # noqa: SLF001
