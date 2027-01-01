"""Names and words after the 12-06 audit.

- A rerun never overwrites an earlier column (owner): the column a step reads takes part in its result name when
  it is not the step's first choice, or when another step wrote that name from another column.
- Clustering and UMAP that ran before Batch correction existed are pinned to the marker values when the notebook
  opens, so a rerun of another setting never moves them onto a correction.
- Text says columns in words ("cluster 7", "the Harmony-corrected values", "quality flags"), never their keys.
- Headlines are one or two sentences; the method and the caveats are notes.
"""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import headlines, notebooks, reading, results, tools


def _work(*columns):
    return {"exists": True, "images": ["a", "b"], "markers": ["CD3", "CD8"], "image_column": "imageid", "uns": [],
            "columns": [{"name": c, "kind": "category", "categories": ["1", "2", "A", "B"], "n": 4}
                        for c in ("leiden_r0p6", "leiden_r1", *columns)]}


def _effective(tool_id, params, work, document, cell_id, monkeypatch):
    monkeypatch.setattr(tools, "column_roles",
                        lambda document, work: {c["name"]: "labels" for c in work.get("columns") or []})
    return tools.effective(tool_id, params, work, document, cell_id)


def _run(cell, params, work, document, monkeypatch):
    """One run of `cell` with `params`, recorded as the page records it (`notebooks.record_names`)."""
    cell["params"] = dict(params)
    eff = _effective(cell["tool"], params, work, document, cell["id"], monkeypatch)
    run = {"status": "done", "run_id": f"r{len(cell.get('names') or {})}_{eff['label']}", "params": dict(params),
           "effective": eff}
    notebooks.record_names(cell, run)
    cell["run"] = run
    if eff["label"] not in work["uns"]:
        work["uns"].append(eff["label"])
    return eff["label"]


# -- a rerun never overwrites an earlier column ---------------------------------------------------------------


def test_two_reruns_on_different_label_columns_never_overwrite_each_other(monkeypatch):
    """Hotspots v2 on leiden_r1 and v3 on leiden_r0p6 both wrote hotspots_r42_a0p1: v3 overwrote v2."""
    work = _work()
    step = {"id": "h1", "tool": "hotspots", "params": {}, "stale": None, "run": None}
    document = {"cells": [step]}
    first = _run(step, {"source": "leiden_r0p6", "radius": 42}, work, document, monkeypatch)
    second = _run(step, {"source": "leiden_r1", "radius": 42, "alpha": 0.1}, work, document, monkeypatch)
    third = _run(step, {"source": "leiden_r0p6", "radius": 42, "alpha": 0.1}, work, document, monkeypatch)
    assert first == "hotspots_r42"
    # Not the step's first choice: the column it read is in the name.
    assert second == "hotspots_leiden_r1_r42_a0p1"
    assert third == "hotspots_r42_a0p1"
    assert len({first, second, third}) == 3
    assert set(step["names"].values()) == {first, second, third}
    # The same settings on the same column again: its own column, never a copy.
    assert _run(step, {"source": "leiden_r1", "radius": 42, "alpha": 0.1}, work, document, monkeypatch) == second
    assert _run(step, {"source": "leiden_r0p6", "radius": 42}, work, document, monkeypatch) == first
    # The form shows what the next run writes.
    step["params"] = {"source": "leiden_r1", "radius": 42}
    assert tools.preview_label(document, work, step, "leiden_r1") == "hotspots_leiden_r1_r42"


def test_every_step_that_reads_labels_says_a_column_other_than_its_first(monkeypatch):
    for tool_id in ("distance", "interaction", "neighborhoods", "aggregates", "proximity", "fold_change"):
        work = _work()
        step = {"id": "s1", "tool": tool_id, "params": {}, "stale": None, "run": None}
        document = {"cells": [step]}
        extra = {"types": ["1", "2"]} if tool_id == "proximity" else {"from": ["a"], "by": "imageid"} \
            if tool_id == "fold_change" else {}
        one = _run(step, {"source": "leiden_r0p6", **extra}, work, document, monkeypatch)
        two = _run(step, {"source": "leiden_r1", **extra}, work, document, monkeypatch)
        assert one != two and "leiden_r1" in two and "leiden_r1" not in one, (tool_id, one, two)


def test_a_name_another_step_wrote_from_another_column_says_the_column(monkeypatch):
    work = _work()
    a = {"id": "a", "tool": "aggregates", "params": {}, "stale": None, "run": None}
    b = {"id": "b", "tool": "aggregates", "params": {}, "stale": None, "run": None}
    document = {"cells": [a, b]}
    assert _run(a, {"source": "leiden_r0p6"}, work, document, monkeypatch) == "aggregates_p60_r30"
    assert _run(b, {"source": "leiden_r1"}, work, document, monkeypatch) == "aggregates_leiden_r1_p60_r30"
    # From the same column: a number, as before.
    c = {"id": "c", "tool": "aggregates", "params": {}, "stale": None, "run": None}
    document["cells"].append(c)
    assert _run(c, {"source": "leiden_r0p6"}, work, document, monkeypatch) == "aggregates_p60_r30_2"


def test_a_name_written_under_other_settings_is_never_overwritten(monkeypatch):
    """The general guard: the computed name exists and this step wrote it from something else."""
    work = _work("hotspots_r30")
    step = {"id": "h1", "tool": "hotspots", "params": {}, "stale": None, "named_on": {"source": "leiden_r0p6"},
            "names": {"hotspots_r30|source=leiden_r1": "hotspots_r30"},
            "run": {"status": "done", "run_id": "r1", "params": {"source": "leiden_r1"},
                    "effective": {"key": "sp.spatialHotspots", "label": "hotspots_r30",
                                  "inputs": {"source": "leiden_r1"}}}}
    document = {"cells": [step]}
    eff = _effective("hotspots", {"source": "leiden_r0p6"}, work, document, "h1", monkeypatch)
    assert eff["label"] != "hotspots_r30" and eff["label"] == "hotspots_r30_2"


def test_an_unchanged_step_keeps_its_column_in_an_older_notebook(monkeypatch):
    """Names recorded before inputs took part: the same settings on the same column write the same column."""
    work = _work("hotspots_r42_a0p1", "hotspots_r42")
    step = {"id": "h1", "tool": "hotspots", "params": {"source": "leiden_r0p6", "radius": 42, "alpha": 0.1},
            "stale": None, "names": {"hotspots_r42": "hotspots_r42", "hotspots_r42_a0p1": "hotspots_r42_a0p1"},
            "run": {"status": "done", "run_id": "r3", "params": {"source": "leiden_r0p6", "radius": 42, "alpha": 0.1},
                    "effective": {"key": "sp.spatialHotspots", "label": "hotspots_r42_a0p1", "named": "hotspots_r42_a0p1",
                                  "inputs": {"source": "leiden_r0p6"}}}}
    document = {"cells": [step]}
    same = _effective("hotspots", step["params"], work, document, "h1", monkeypatch)
    assert same["label"] == "hotspots_r42_a0p1" and same["named"] == "hotspots_r42_a0p1"
    assert _effective("hotspots", {"source": "leiden_r0p6", "radius": 42}, work, document, "h1",
                      monkeypatch)["label"] == "hotspots_r42"
    # Another column: a new one beside them.
    other = _effective("hotspots", {"source": "leiden_r1", "radius": 42, "alpha": 0.1}, work, document, "h1",
                       monkeypatch)
    assert other["label"] == "hotspots_leiden_r1_r42_a0p1"
    run = {"status": "done", "effective": other}
    notebooks.record_names(step, run)
    assert step["named_on"] == {"source": "leiden_r0p6"}
    assert step["names"]["hotspots_r42_a0p1|source=leiden_r1"] == "hotspots_leiden_r1_r42_a0p1"


def test_name_groups_keeps_its_column_for_new_names_but_not_for_another_column(monkeypatch):
    """A rerun with other names keeps its column (the readers stay); read from another column, it names other
    groups and writes a column of its own."""
    work = _work("leiden_r0p6_named")
    step = {"id": "g1", "tool": "name_groups", "params": {}, "stale": None,
            "run": {"status": "done", "run_id": "rg", "effective": {"key": "tl.rename", "label": "leiden_r0p6_named",
                                                                    "inputs": {"source": "leiden_r0p6"}}}}
    document = {"cells": [step]}
    same = _effective("name_groups", {"source": "leiden_r0p6", "names": {"1": "T"}}, work, document, "g1",
                      monkeypatch)
    assert same["label"] == "leiden_r0p6_named"
    other = _effective("name_groups", {"source": "leiden_r1", "names": {"1": "T"}}, work, document, "g1",
                       monkeypatch)
    assert other["label"] == "leiden_r1_named"


# -- Use pinned for steps that ran before Batch correction ------------------------------------------------------


def _ran_cluster(params=None, inputs=None):
    return {"id": "k1", "tool": "cluster", "params": dict(params or {}), "stale": None,
            "run": {"status": "done", "run_id": "rk", "params": dict(params or {}),
                    "effective": {"key": "tl.cluster", "label": "leiden_r0p6", "inputs": dict(inputs or {}),
                                  "kwargs": {"method": "leiden"}}}}


def test_a_step_that_ran_without_use_is_pinned_to_what_it_read():
    assert tools.unpinned_use(_ran_cluster()) == tools.MARKER_VALUES
    assert tools.unpinned_use(_ran_cluster(inputs={"use": "integrate_harmony_imageid"})) == "integrate_harmony_imageid"
    # Pinned already, or never run: nothing to do; a new step still starts on Automatic.
    assert tools.unpinned_use(_ran_cluster({"use": tools.MARKER_VALUES})) is None
    assert tools.unpinned_use({"id": "k2", "tool": "cluster", "params": {}, "run": None}) is None
    assert tools.unpinned_use({**_ran_cluster(), "tool": "umap"}) == tools.MARKER_VALUES
    assert tools.unpinned_use({**_ran_cluster(), "tool": "hotspots"}) is None
    # The first run of a new step pins the marker values it read, as it pins a correction.
    assert tools.pins("cluster", {}, {"key": "tl.cluster", "inputs": {}}) == {"use": tools.MARKER_VALUES}


def test_the_pin_is_stored_once_when_the_notebook_opens(monkeypatch):
    stored = {"cells": [_ran_cluster(), {"id": "k2", "tool": "cluster", "params": {}, "run": None}], "revision": 3}

    def mutate(notebook_id, change):
        change(stored)
        stored["revision"] += 1
        return stored

    monkeypatch.setattr(notebooks.store, "mutate", mutate)
    document = {"cells": [dict(c) for c in stored["cells"]], "revision": 3}
    notebooks._pin_use("nb", document)  # noqa: SLF001
    ran, new = stored["cells"]
    assert ran["params"]["use"] == tools.MARKER_VALUES and "use" in ran["pinned"]
    assert "use" not in new["params"]
    assert document["revision"] == 4
    # A rerun that changes only the resolution stays on the marker values, under a name without a correction.
    work = {"exists": True, "markers": ["CD3"], "images": ["a"], "obsm": ["integrate_harmony_imageid"], "columns": []}
    batch = {"id": "b", "tool": "batch", "params": {},
             "run": {"status": "done", "effective": {"key": "pp.integrate", "label": "integrate_harmony_imageid",
                                                     "display": {"rep": "integrate_harmony_imageid"}}}}
    eff = tools.effective("cluster", {**ran["params"], "resolution": 1.0}, work, {"cells": [ran, batch]}, "k1")
    assert not eff["kwargs"].get("useRep") and eff["label"] == "leiden_r1"


# -- columns in words --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("column, said", [
    ("leiden_r0p6", "clusters"), ("kmeans_k8", "clusters"), ("quality_r42_edge", "quality flags"),
    ("aggregates_p60_r42", "aggregates"), ("neighborhoods_r42_n6", "neighborhoods"),
    ("integrate_harmony_imageid", "Harmony-corrected values"), ("integrate_combat_slide", "ComBat-corrected values"),
    ("leiden_r1_named", "named clusters"), ("hotspots_leiden_r1_r42", "hotspots"), ("my_groups", "my_groups"),
])
def test_a_column_is_said_in_words(column, said):
    assert headlines.column_title(column) == said


def test_number_labels_read_from_a_name_that_says_its_input():
    assert headlines.feature_name("7", "hotspots_leiden_r1_r42") == "hotspot 7"
    assert headlines.feature_name("7", "leiden_r0p6") == "cluster 7"


def test_the_settings_line_says_the_correction_in_words():
    eff = {"kwargs": {"method": "leiden", "leidenResolution": 0.6, "useRep": "integrate_harmony_imageid",
                      "leidenNearestNeighbors": 15}}
    said = " ".join(tools.chips("cluster", eff, {"markers": ["CD3"]}))
    assert "integrate_" not in said and "Harmony-corrected values" in said


def test_quality_markers_and_boundaries_never_say_a_column_key(tmp_path):
    made = headlines.markers({"0": ["KI67"], "1": ["CD3"]}, {("0", "KI67"): 0.92, ("1", "CD3"): 0.95}, 2,
                             "leiden_r0p6", method="t-test")
    text = made["headline"]["strong"] + made["headline"]["rest"]
    assert "leiden_r0p6" not in text and text.startswith("Top markers of 2 clusters by AUROC: cluster 0: KI67")
    assert {"AUROC is the chance a cell of the group is higher than a cell of the rest (0.5 = no difference).",
            "Ranked by AUROC; the t-test only made the scores."} <= {n["text"] for n in made["notes"]}
    made = headlines.boundary([{"image": "a", "region": "non-significant", "faces": "4", "cells": 2282, "share": 0.08}],
                              {"a": (2282, 4000)}, regions="aggregates_p60_r42", labels="leiden_r0p6",
                              below="non-significant", reach=", within 42 px", foreign=0.25,
                              composition=[{"region": "non-significant", "faces": "4", "phenotype": "4", "share": 0.8}])
    text = made["headline"]["strong"] + made["headline"]["rest"]
    assert "aggregates_p60_r42" not in text and "non-significant" not in text
    assert text == ("57.0% of cells sit on an interface between aggregates; the largest: cells outside aggregates "
                    "facing cluster 4 aggregates, 2,282 cells, mostly cluster 4 (80.0%).")
    assert any("No test" in n["text"] for n in made["notes"])


# -- short headlines, notes under them -------------------------------------------------------------------------


ROWS = [{"feature": "7", "image": i, "hot": h, "cold": 0, "cells": 10000} for i, h in (("a", 320), ("b", 600))] + \
       [{"feature": "10", "image": "a", "hot": 380, "cold": 0, "cells": 10000},
        {"feature": "1", "image": "a", "hot": 310, "cold": 0, "cells": 10000}]


def test_the_hotspots_headline_is_two_sentences_and_says_the_cluster():
    made = headlines.hotspots(ROWS, alpha=0.1, reach=", within 42 px", column="leiden_r0p6")
    text = made["headline"]["strong"] + made["headline"]["rest"]
    assert text == ("Cluster 7: 920 hot cells (4.6%), 3.2% to 6.0% by image. Then cluster 10 (3.8%) and "
                    "cluster 1 (3.1%).")
    assert text.count(". ") <= 1
    notes = [n["text"] for n in made["notes"]]
    assert any("false discovery rate 0.1" in n and "within 42 px" in n for n in notes)
    assert any("not independent" in n for n in notes)
    # A marker's hotspots name the marker as it is.
    made = headlines.hotspots([{"feature": "CD3", "image": "a", "hot": 5, "cold": 2, "cells": 100}], marker=True)
    assert made["headline"]["strong"] == "CD3: 5 hot cells (5.0%)" and made["headline"]["rest"] == " and 2 cold."


def test_other_spatial_headlines_keep_their_caveats_as_notes():
    agg = headlines.aggregates({"a": {"4": 30, "0": 20, "non-significant": 50}}, purity=60, reach=", within 42 px",
                               column="leiden_r0p6")
    assert agg["headline"]["rest"] == ": cluster 4 (30.0%) and cluster 0 (20.0%)."
    assert any("non-significant" in n["text"] for n in agg["notes"])
    grad = headlines.gradients([{"feature": "KI67", "image": "a", "rho": -0.2, "p": 0.001, "cells": 900}], "7",
                               column="leiden_r0p6")
    assert grad["headline"]["strong"] == "Largest trend with distance from cluster 7: KI67"
    assert grad["headline"]["rest"].endswith("No test: cells of one image are not independent.")
    prox = headlines.proximity([{"image": "a", "volume": 0.1, "density": 0.2}], ["3", "7"], column="leiden_r0p6")
    assert "cluster 3 and cluster 7" in prox["headline"]["strong"] and headlines.NO_P not in prox["headline"]["rest"]
    fold = headlines.fold_change([{"sample": "B", "feature": "7", "ratio": 0.8, "share": 0.02, "reference": 0.025}],
                                 {"fromGroup": ["A"]}, column="leiden_r0p6")
    assert fold["headline"]["strong"].startswith("Cluster 7:") and "no test" not in fold["headline"]["rest"]


# -- leave-out and neighborhoods -------------------------------------------------------------------------------


def test_the_leave_out_offer_says_which_flags():
    assert notebooks.leave_out_words(631, 39408, reasons=["edge"]) == \
        "Leave out 631 edge-flagged cells? 38,777 would stay. Nothing is deleted."
    assert notebooks.flag_words(["edge", "isolated"]) == "edge- or isolated-flagged"
    assert notebooks.flag_words([]) == "flagged"


def test_neighborhood_names_and_hypothesis_read_plainly():
    assert results.niche_name("0 (1)", "leiden_r0p6") == "Cluster 0-rich (1)"
    assert results.niche_name("4", "leiden_r0p6") == "Cluster 4-rich"
    assert results.niche_name("Tumor (2)", "leiden_r0p6") == "Tumor (2)"
    assert headlines.near_duplicate_domains([["domain_0", "domain_1", "domain_2"]], 3) == \
        ["All 3 neighborhoods hold nearly the same mix: likely one compartment."]
    groups = [{"id": f"domain_{i}", "count": 100 + i} for i in range(3)]
    body = {"groups": groups, "composition": {"kinds": ["4", "5"], "fractions": [[0.6, 0.4], [0.55, 0.45],
                                                                                [0.58, 0.42]],
                                              "column": "leiden_r0p6"},
            "near_duplicates": [["domain_0", "domain_1", "domain_2"]]}
    said = reading.in_result("neighborhoods", "composition", body)
    assert not [s for s in said if s["kind"] == "hypothesis"]
    assert any(s["text"] == "All 3 neighborhoods hold nearly the same mix: likely one compartment." for s in said)
    assert any("cluster 4" in s["text"] for s in said)
