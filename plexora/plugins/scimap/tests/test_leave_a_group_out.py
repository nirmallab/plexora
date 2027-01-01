"""Compare groups when one group is too small: it can be left out in one click, a spatial result too few samples have a
value of is refused before it runs, and a spatial result is picked by its step."""

from __future__ import annotations

import pandas as pd
import pytest

from plexora.plugins.scimap.server import comparefigs, headlines, resultpairs, results, tools
from plexora.plugins.scimap.server.errors import RunError

#: 5 dMMR, 2 pMMR without a recurrence, 6 pMMR that recurred: the groups' names hold commas.
SIZES = {"dMMR": 5, "pMMR, no recurrence": 2, "pMMR, recurred": 6}
ROWS = {f"I{g[:1]}{len(g)}_{i}": {"Group": g, "patient": f"P{g[:1]}{len(g)}_{i}"} for g, n in SIZES.items() for i in range(n)}
KEPT = ["dMMR", "pMMR, recurred"]


@pytest.fixture
def work(monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {
        "imageid": "image", "Group": "samples", "patient": "samples", "ct": "celltypes"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: ROWS)
    return {"exists": True, "path": None, "images": sorted(ROWS), "image_column": "imageid", "uns": [], "layers": ["X"],
            "raw": False, "markers": ["CD3"], "data_mode": "imaging", "x_logged": False, "columns": [
                {"name": "imageid", "n": len(ROWS), "categories": sorted(ROWS)},
                {"name": "ct", "n": 2, "categories": ["B", "T"]},
                {"name": "Group", "n": 3, "categories": list(SIZES)},
                {"name": "patient", "n": len(ROWS), "categories": sorted(r["patient"] for r in ROWS.values())}]}


def _effective(work, **params):
    return tools.effective("compare", {"by": "Group", "source": "ct", "replicate": "patient", **params}, work,
                           {"cells": []}, "c1")


def test_a_small_group_is_refused_with_the_others_one_click_away(work):
    with pytest.raises(RunError) as said:
        _effective(work)
    err = said.value
    assert "dMMR (5), pMMR, no recurrence (2) and pMMR, recurred (6)" in err.message
    assert err.action == {"label": "Compare without pMMR, no recurrence", "kind": "step_params", "target": "groups",
                          "params": {"groups": KEPT}}
    assert err.detail["enough"] == KEPT and err.detail["describe"] is True


def test_the_groups_chosen_are_the_only_samples_scimap_pro_reads(work):
    eff = _effective(work, groups=KEPT)
    assert sorted(eff["kwargs"]["includeSamples"]) == sorted(r["patient"] for r in ROWS.values() if r["Group"] in KEPT)
    assert eff["display"]["groups"] == {"dMMR": 5, "pMMR, recurred": 6}
    assert "Without pMMR, no recurrence" in tools.chips("compare", eff, work)
    assert all(isinstance(v, str) for v in eff["inputs"].values())  # column names alone: they are hashed
    with pytest.raises(ValueError, match="two groups"):
        _effective(work, groups=["dMMR"])


def test_every_group_chosen_or_a_name_gone_is_every_group(work):
    with pytest.raises(RunError):
        _effective(work, groups=list(SIZES))
    with pytest.raises(RunError):
        _effective(work, groups=["gone"])


def test_a_spatial_result_measured_in_too_few_samples_is_refused_before_it_runs(monkeypatch, work):
    held = [i for i, r in ROWS.items() if r["Group"] == "pMMR, recurred"] + [
        i for i, r in ROWS.items() if r["Group"] == "dMMR"][:2]
    frame = pd.DataFrame({"T near B": [0.5] * len(held)}, index=held)
    monkeypatch.setattr(results, "_samples_frame", lambda path, label: frame)
    document = {"cells": [{"id": "a", "tool": "prepare"},
                          {"id": "b", "tool": "gradients", "run": {"effective": {"label": "gradients_Tumor"}}}]}
    with pytest.raises(RunError) as said:
        tools._measured_enough(document, {**work, "path": "x"}, "gradients_Tumor", "Group", "patient",  # noqa: SLF001
                               {"dMMR": 5, "pMMR, recurred": 6})
    assert "02 Distance gradients has a value in 8 patients: dMMR (2) and pMMR, recurred (6)" in said.value.message


def test_a_spatial_result_is_picked_by_its_step():
    document = {"cells": [{"id": "a", "tool": "prepare"},
                          {"id": "b", "tool": "distance", "run": {"effective": {"label": "distance_s20"}}},
                          {"id": "c", "tool": "boundary", "run": {"effective": {"label": "boundary_T"}}}]}
    assert resultpairs.step_said(document, "distance_s20") == "02 Spatial distance"
    assert resultpairs.step_said(document, "boundary_T_edge") == "03 Boundaries: who stands at the edge"
    assert resultpairs.step_said(document, "someone_elses") is None


def test_a_difference_is_said_in_digits_and_a_direction():
    assert headlines.plain(-1136.2) == "-1,136" and headlines.plain(0.0912) == "+0.091" and headlines.plain(-0.0797, "") == "-0.08" and headlines.plain(1.234) == "+1.23"
    assert headlines.lower_higher(-163.4) == "163 lower" and headlines.lower_higher(0.5) == "0.5 higher"


def test_counts_that_run_from_near_zero_start_at_zero():
    assert comparefigs._from_zero([23, 350]) and not comparefigs._from_zero([5.6, 6.9])  # noqa: SLF001
    assert not comparefigs._from_zero([-1, 2])  # noqa: SLF001


def test_a_row_with_no_ratio_says_so():
    data = [{"type": "scatter", "x": [1.0, None], "y": ["T", "Fibroblast"], "marker": {}, "error_x": {"array": [1, 0]}}]
    layout = {"xaxis": {"title": {"text": "effect"}}, "yaxis": {}}
    comparefigs._forest(data, layout, {"kind": "forest", "share": True, "ends": None, "value": None, "ratio": True},  # noqa: SLF001
                        None)
    assert [(n["text"], n["y"]) for n in layout["annotations"]] == [("no ratio", 1)]
