"""Statistics: Compare groups, Association with outcome and Survival, a sidebar category after Spatial.

- Compare groups compares a composition (any label column), marker expression, a numeric measure or a spatial
  result; Paired by, Adjusted for and Against; an older notebook's `what: shares` opens as `composition`.
- Association with outcome (`cl.responseAssociation`) and Survival (`cl.survivalAnalysis`) test a share, the
  markers, a measure or a spatial result against a sample column, each sample (or patient) counted once.
- Too few replicates is refused before anything runs, naming each group and how many; every result names its
  unit and n per group.
- The Neighborhood detection step's "Compare by" offer adds Compare groups with
  `{what: "composition", source: <neighborhood column>, by: <sample column>}`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (adapter, comparefigs, figures, graph, headlines, install, outcomefigs, reading,
                                           results, tools, views)
from plexora.plugins.scimap.server.adapter import RunError

pytest.importorskip("scimappro")

ROLES = {"ct": "labels", "nbh": "neighborhoods", "condition": "samples", "response": "samples",
         "os_months": "samples", "dead": "samples", "site": "samples", "patient": "samples"}


def _cohort_rows():
    rows = {}
    for i in range(12):
        resp = "R" if i < 6 else "NR"
        rows[f"img{i:02d}"] = {"condition": "trt" if i % 2 else "ctrl", "response": resp,
                               "os_months": f"{10 + (30 if resp == 'R' else 0) + i * 0.7:.1f}",
                               "dead": "no" if (resp == "R" and i % 3) else "yes",
                               "site": "A" if i < 6 else "B", "patient": f"P{i:02d}"}
    return rows


ROWS = _cohort_rows()


def _columns(rows):
    def cat(name):
        values = sorted({r[name] for r in rows.values()})
        return {"name": name, "kind": "category", "n": len(values), "categories": values}

    return ([{"name": "ct", "kind": "category", "n": 3, "categories": ["B", "Mac", "T"]},
             {"name": "nbh", "kind": "category", "n": 3, "categories": ["0", "1", "2"]}]
            + [cat(c) for c in ("condition", "response", "site", "dead", "os_months", "patient")]
            + [{"name": n, "kind": "number"} for n in ("score", "X_centroid", "Y_centroid")])


def _work(path=None, rows=ROWS, **extra):
    return {"exists": True, "path": path, "images": sorted(rows), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["CD3", "CD20", "CD68"], "data_mode": "imaging",
            "columns": _columns(rows), "x_logged": False, **extra}


@pytest.fixture
def world(monkeypatch):
    now = dict(ROLES)
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: ROWS)
    return now


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    """12 images, one patient each; T cells about twice as common in responders; a score higher when treated."""
    import anndata as ad

    rng = np.random.default_rng(11)
    frames = []
    for img, row in ROWS.items():
        n = 600
        t = 0.5 if row["response"] == "R" else 0.25
        frames.append(pd.DataFrame({"imageid": img, "ct": rng.choice(["T", "B", "Mac"], n, p=[t, 0.75 - t, 0.25]),
                                    "nbh": rng.choice(["0", "1", "2"], n),
                                    "score": rng.normal(1.0 if row["condition"] == "trt" else 0.0, 1.0, n),
                                    "X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n),
                                    **row}))
    obs = pd.concat(frames).reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in obs.columns:
        if obs[c].dtype == object:
            obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("stats") / "cohort.h5ad"
    ad.AnnData(X=rng.lognormal(0, 1, (len(obs), 3)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["CD3", "CD20", "CD68"])).write_h5ad(path)
    return str(path)


def _run(path, eff):
    for step in eff.get("before") or ():
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff.get("after") or ():
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))


# -- the sidebar ------------------------------------------------------------------------------------------


def test_statistics_is_a_category_after_spatial_with_three_steps():
    cats = {c["id"]: c for c in tools.describe()}
    ids = [c["id"] for c in tools.describe()]
    assert ids.index("statistics") == ids.index("spatial") + 1
    assert cats["statistics"]["title"] == "Statistics"
    assert [t["id"] for t in cats["statistics"]["tools"]] == ["compare", "association", "survival"]
    assert tools.TOOLS["association"]["call"] == "cl.responseAssociation"
    assert tools.TOOLS["survival"]["call"] == "cl.survivalAnalysis"
    for tool_id in tools.STAT_TOOLS:
        assert "counting each sample" in tools.TOOLS[tool_id]["summary"]


def test_survival_and_association_are_off_with_a_reason_without_their_columns(monkeypatch):
    from plexora.plugins.scimap.server import install, validate

    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: "")
    roles = {"ct": "labels", "condition": "samples"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(roles))
    ok = {"installed": True, "compatible": True}
    # A condition of three values: neither an outcome of two, nor a time, nor an event.
    plain = {**_work(), "columns": [c for c in _columns(ROWS) if c["name"] == "ct"]
             + [{"name": "condition", "kind": "category", "n": 3, "categories": ["a", "b", "c"]}]}
    off = tools.availability("survival", {"cells": []}, plain, ok)
    assert off == {"enabled": False, "reason": "Requires a follow-up time per sample, such as months, in Prepare data",
                   "link": "prepare"}
    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: False if f == "pooled_arms" else real(f))
    assert tools.availability("association", {"cells": []}, plain, ok)["reason"].startswith(
        "Requires a sample column with two values")
    # A SCIMAP Pro that pools values into two groups takes the three-valued condition as an outcome.
    monkeypatch.setattr(install, "supports", lambda f: True if f == "pooled_arms" else real(f))
    assert tools.availability("association", {"cells": []}, plain, ok)["enabled"]
    roles.update(ROLES)
    for tool_id in ("survival", "association"):
        assert tools.availability(tool_id, {"cells": []}, _work(), ok)["enabled"], tool_id


def test_time_event_and_outcome_columns_are_found_by_their_values(world):
    work = _work()
    assert tools.columns_for("time", world, work) == ["os_months"]
    assert tools.columns_for("event", world, work) == ["dead"]
    # Two values each: condition, response, site, dead; never the patient (six values).
    assert set(tools.columns_for("outcome", world, work)) == {"condition", "response", "site", "dead"}
    assert tools.columns_for("numbers", world, work) == ["score"]
    assert tools.event_values(["alive", "dead"]) == {"alive": 0, "dead": 1}
    assert tools.event_values(["ctrl", "trt"]) is None
    # A follow-up time is never proposed as the unit or as the groups (two images can share a value).
    assert tools.replicate_for({"cells": []}, work, world) in ("imageid", "patient")
    assert tools.compare_prefill({"cells": []}, work, world)["by"] != "os_months"


SHEET = ["patient", "MMR", "Side", "Recurred", "Recurrence days", "Died", "Survival days", "Stage", "Age"]
SHEET_VALUES = {"patient": [f"P{i}" for i in range(8)], "MMR": ["dMMR", "pMMR"], "Side": ["Left", "Right"],
                "Recurred": ["no", "yes"], "Died": ["no", "yes"], "Stage": ["I", "II", "III"],
                "Recurrence days": ["26", "204", "397", "812", "1481"], "Survival days": ["90", "700", "1965"],
                "Age": ["41", "55", "63", "69", "72"], "batch": ["a", "b"], "ct": ["B", "T"]}


@pytest.fixture
def sheet(monkeypatch):
    """A sheet with two endpoints, its columns written to the file in another order."""
    monkeypatch.setattr(tools, "sample_columns", lambda document: [*SHEET, "batch"])
    work = {"exists": True, "image_column": "imageid", "uns": [], "images": ["a", "b"], "columns": [
        {"name": n, "kind": "category", "n": len(v), "categories": v} for n, v in sorted(SHEET_VALUES.items())]}
    return work, tools.column_roles({"cells": []}, work)


def test_the_sample_columns_keep_the_sheets_order_on_every_start(sheet):
    work, roles = sheet
    assert list(roles) == ["ct", *SHEET, "batch"]
    # A hash seed of its own is a new start of Plexora: the same first column in each.
    import json
    import subprocess
    import sys

    code = ("import json, sys; from plexora.plugins.scimap.server import tools\n"
            "work, sheet = json.loads(sys.argv[1])\ntools.sample_columns = lambda d: sheet\n"
            "print(json.dumps(list(tools.column_roles({'cells': []}, work))))")
    import os

    for seed in ("1", "2"):
        out = subprocess.run([sys.executable, "-c", code, json.dumps([work, [*SHEET, "batch"]])], check=True,
                             capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": seed}).stdout
        assert json.loads(out.strip().splitlines()[-1]) == list(roles)


def test_an_event_goes_with_its_own_follow_up_time(sheet):
    work, roles = sheet
    pair = lambda **p: tools.survival_pair(p, roles, work)  # noqa: E731
    assert pair() == ("Recurrence days", "Recurred")
    assert pair(time="Survival days") == ("Survival days", "Died")
    assert pair(event="Died") == ("Survival days", "Died")
    assert pair(time="Recurrence days") == ("Recurrence days", "Recurred")
    # What the person chose stays, whatever it is.
    assert pair(time="Survival days", event="Recurred") == ("Survival days", "Recurred")
    for time, event in (("OS_MONTHS", "OS_STATUS"), ("pfs_months", "progressed"), ("RFS time", "relapse"),
                        ("Progression-free survival", "PFS event"), ("follow_up", None), ("Survival days", "vital")):
        assert event is None or tools._endpoint(time) == tools._endpoint(event), time
        assert event or tools._endpoint(time) is None


def test_the_first_outcome_and_groups_are_the_likely_ones(sheet):
    work, roles = sheet
    assert tools.columns_for("outcome", roles, work)[:4] == ["Recurred", "Died", "MMR", "Side"]
    groups = tools.survival_groups(roles, work, ("Recurrence days", "Recurred", "patient"))
    assert groups[:3] == ["MMR", "Side", "Stage"] and {"batch", "Age", "Died"} < set(groups[3:])


def test_another_time_lets_the_kept_event_go(sheet):
    from plexora.plugins.scimap.server import notebooks

    cell = {"id": "c", "tool": "survival", "pinned": ["event", "time"],
            "params": {"time": "Recurrence days", "event": "Recurred"}}
    notebooks._apply({"cells": [cell]}, {"op": "set_params", "id": "c", "params": {"time": "Survival days"}})
    assert cell["params"] == {"time": "Survival days"} and cell["pinned"] == []
    # An event the person chose is theirs.
    cell.update(pinned=["time"], params={"time": "Recurrence days", "event": "Recurred"})
    notebooks._apply({"cells": [cell]}, {"op": "set_params", "id": "c", "params": {"time": "Survival days"}})
    assert cell["params"]["event"] == "Recurred"


def test_the_form_shows_the_columns_the_run_would_read(sheet):
    from plexora.plugins.scimap.server import notebooks

    work, roles = sheet

    def form(**params):
        cell = {"id": "c", "tool": "survival", "params": params}
        return notebooks._cell_view(cell, {"id": "n", "cells": [cell]}, work, roles)

    new = form(what="group")["choice_defaults"]
    assert (new["time"], new["event"], new["group"]) == ("Recurrence days", "Recurred", "MMR")
    later = form(what="group", time="Survival days")
    assert later["choice_defaults"]["event"] == "Died"
    assert not {"Survival days", "Died"} & set(later["choices"]["group"])
    # One chosen before stays on the form, so the run can say what is wrong with it.
    assert "Died" in form(what="group", time="Survival days", group="Died")["choices"]["group"]


# -- Compare groups: old notebooks, new fields ---------------------------------------------------------------


def test_old_compare_params_open_as_the_new_ones(world):
    doc = {"cells": [{"id": "c1", "tool": "compare", "params": {"what": "shares", "by": "condition", "source": "ct"}},
                     {"id": "c2", "tool": "compare", "params": {"what": "result", "by": "condition"}}]}
    tools.migrate(doc)
    assert doc["cells"][0]["params"] == {"what": "composition", "by": "condition", "source": "ct"}
    assert doc["cells"][1]["params"]["what"] == "result"
    work = _work()
    for params in ({"what": "shares", "by": "condition", "source": "ct"}, {"by": "condition", "source": "ct"},
                   {"what": "composition", "by": "condition", "source": "ct"}):
        k = tools.effective("compare", params, work, {"cells": []}, "c1")["kwargs"]
        assert (k["what"], k["values"], k["groupBy"], k["minReplicates"]) == ("proportion", "ct", "condition", 3)
    assert tools.stat_what("compare", {"what": "score"}) == "measure"
    assert tools.stat_what("association", {"what": "expression"}) == "expression"
    assert tools.stat_what("survival", {"what": "nonsense"}) == "composition"


def test_neighborhood_compare_offer_params_build_a_composition_of_the_neighborhoods(world):
    """The Neighborhood detection step's "Compare by" offer: `{what, source, by}` (another branch adds it)."""
    eff = tools.effective("compare", {"what": "composition", "source": "nbh", "by": "condition"}, _work(),
                          {"cells": []}, "c1")
    assert eff["kwargs"]["what"] == "proportion" and eff["kwargs"]["values"] == "nbh"
    assert eff["kwargs"]["groupBy"] == "condition" and eff["inputs"]["source"] == "nbh"


def test_compare_expression_measure_pair_strata_and_reference_arguments(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("compare", {"by": "condition", "what": "expression", "markers": ["CD3", "CD20"]}, work,
                          doc, "c1")
    k = eff["kwargs"]
    assert k["what"] == "expression" and k["values"] == ["CD3", "CD20"] and k["layer"] == "log"
    assert [b["key"] for b in eff["before"]] == ["pp.transform"]  # logged first, never raw intensities
    assert "2 markers" in tools.chips("compare", eff, work)
    k = tools.effective("compare", {"by": "condition", "what": "measure"}, work, doc, "c1")["kwargs"]
    assert (k["what"], k["values"]) == ("score", "score")
    eff = tools.effective("compare", {"by": "condition", "source": "ct", "pair": "site", "reference": "ctrl"},
                          work, doc, "c1")
    assert eff["kwargs"]["pairBy"] == "site" and eff["kwargs"]["reference"] == "ctrl"
    assert {"Paired by site", "Against ctrl"} <= set(tools.chips("compare", eff, work))
    eff = tools.effective("compare", {"by": "condition", "source": "ct", "strata": "site"}, work, doc, "c1")
    assert eff["kwargs"]["strataBy"] == "site"
    with pytest.raises(ValueError, match="trt is not|nope is not a group of condition"):
        tools.effective("compare", {"by": "condition", "source": "ct", "reference": "nope"}, work, doc, "c1")
    with pytest.raises(ValueError, match="Paired by needs another column than the groups compared"):
        tools.effective("compare", {"by": "condition", "source": "ct", "pair": "condition"}, work, doc, "c1")


def test_compare_refuses_too_few_replicates_naming_each_group(monkeypatch, world):
    work, doc = _work(), {"cells": []}
    # Within each site: site A holds responders only, so it is refused with the level and the counts.
    with pytest.raises(ValueError) as said:
        tools.effective("compare", {"by": "response", "source": "ct", "strata": "site"}, work, doc, "c1")
    assert str(said.value).startswith("Within each site: in A, response has R (6). Each level needs two groups "
                                      "with 3 samples each")
    # Within each condition: 3 R and 3 NR in both, so it runs.
    eff = tools.effective("compare", {"by": "response", "source": "ct", "strata": "condition"}, work, doc, "c1")
    assert eff["kwargs"]["strataBy"] == "condition" and "Within each condition" in tools.chips("compare", eff, work)
    few = {k: v for k, v in list(ROWS.items())[:5]}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: few)
    with pytest.raises(RunError) as said:
        tools.effective("compare", {"by": "condition", "what": "expression", "replicate": "imageid"},
                        _work(rows=few), doc, "c1")
    assert said.value.code == "too_few_samples"
    assert "condition has ctrl (3) and trt (2). No test was run." in said.value.message
    assert said.value.action is None  # a marker comparison has no shares to describe instead


def test_compare_runs_on_markers_and_a_measure_with_n_in_the_table(world, cohort):
    work = _work(cohort)
    eff = tools.effective("compare", {"by": "condition", "what": "measure"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    body = results.summarize("compare", eff, cohort, work)
    said = headlines.text(body["headline"])
    assert said.startswith("Score: ") and " higher in " in said and "6 vs 6 images" in said and "adjusted p" in said
    labels = [c["label"] for c in body["table"]["columns"]]
    assert labels[0] == "Measure" and {"n ctrl", "n trt", "p", "Adjusted p"} <= set(labels)
    assert body["unit"]["text"] == "12 images (6 ctrl, 6 trt), each counted once."
    c = views.context("compare", eff, work)
    assert c.what == "measure" and views.primary("compare", c).id == "forest"
    assert views.spec("compare", views.find("compare", "forest", c), c, {})["title"] == "Difference in score"
    drawn = figures.draw("compare", eff, cohort, work, "forest")
    assert drawn.get("figure") and "One value per sample" in drawn.get("note", "")


def test_compare_headline_names_n_per_group_and_a_numeric_label_with_its_column():
    rows = [{"feature": "3", "effect": 1.07, "effectType": "log2ShareRatio", "pval_adj": 0.02, "ci_low": 0.49,
             "ci_high": 1.58, "ci_level": 0.95, "replicates_group": 8, "replicates_reference": 7}]
    made = headlines.compare(rows, {"groups": ["NR", "R"], "reference": "NR", "nPerGroup": [7, 8],
                                    "unitOfReplication": "patient", "canReachAlpha": True, "minP": 0.0003},
                             column="neighborhoods")
    said = headlines.text(made["headline"])
    assert said.startswith("Neighborhood 3: 2.1x the share in R vs NR")
    assert "95% interval 1.4x to 3x" in said and "8 vs 7 patients" in said and "adjusted p 0.02" in said


# -- Association with outcome ---------------------------------------------------------------------------------


def test_association_arguments_and_refusals(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("association", {"outcome": "response", "source": "ct"}, work, doc, "c1")
    k = eff["kwargs"]
    assert (k["response"], k["features"], k["minPerArm"], k["minReplicates"]) == ("response", "ct", 3, 5)
    assert k["replicateBy"] in ("imageid", "patient")
    assert tools.chips("association", eff, work)[:2] == ["Outcome response", "Share of ct"]
    k = tools.effective("association", {"outcome": "response", "what": "measure"}, work, doc, "c1")["kwargs"]
    assert k["features"] == "score"
    with pytest.raises(ValueError, match="maybe is not a value of response"):
        tools.effective("association", {"outcome": "response", "source": "ct", "responder": "maybe"}, work, doc,
                        "c1")


def test_association_refuses_two_per_outcome_naming_each(monkeypatch, world):
    few = {img: {**row, "response": "R" if i < 2 else "NR"} for i, (img, row) in enumerate(ROWS.items())}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: few)
    with pytest.raises(RunError) as said:
        tools.effective("association", {"outcome": "response", "source": "ct", "replicate": "imageid"},
                        _work(rows=few), {"cells": []}, "c1")
    assert said.value.code == "too_few_samples"
    assert "Testing needs 3 images in each outcome and 5 in all; response has NR 10, R 2. No test was run." \
        == said.value.message


def test_association_runs_and_its_headline_names_the_unit_and_n(world, cohort):
    work = _work(cohort)
    eff = tools.effective("association", {"outcome": "response", "source": "ct", "replicate": "imageid",
                                          "responder": "R"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    body = results.summarize("association", eff, cohort, work)
    said = headlines.text(body["headline"])
    assert said.startswith("Higher share of T in R (median ")
    assert "where 0.5 is chance" in said and "6 vs 6 images" in said and "adjusted p" in said
    assert body["unit"]["text"] == "12 images (6 R, 6 NR), each counted once."
    c = views.context("association", eff, work)
    assert [v.id for v in views.offered("association", c)] == ["effect", "feature", "table"]
    assert views.primary("association", c).id == "effect"
    for view_id in ("effect", "feature"):
        drawn = figures.draw("association", eff, cohort, work, view_id)
        assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
    facts = reading.in_result("association", "effect", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)
    assert any("Each sample counted once: 6 R, 6 NR." == f["text"] for f in facts)


def test_association_separation_reads_from_the_side_it_is_higher_in():
    row = {"auc": 0.1, "auc_low": 0.0, "auc_high": 0.3, "higherIn": "NR"}
    assert headlines.separation(row, "R") == pytest.approx((0.9, 0.7, 1.0))
    assert headlines.separation({**row, "higherIn": "R"}, "R") == (0.1, 0.0, 0.3)
    # SCIMAP Pro 0.1.35 stores it from that side already.
    stored = {**row, "separation": 0.88, "separation_low": 0.6, "separation_high": 0.97}
    assert headlines.separation(stored, "R") == (0.88, 0.6, 0.97)


def test_the_separation_plot_counts_from_chance_both_ways(world, cohort):
    work = _work(cohort)
    eff = tools.effective("association", {"outcome": "response", "source": "ct", "replicate": "imageid",
                                          "responder": "R"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    body = results.summarize("association", eff, cohort, work)
    figure = figures.draw("association", eff, cohort, work, "effect")["figure"]
    axis, rows = figure["layout"]["xaxis"], figure["layout"]["yaxis"]["categoryarray"]
    assert axis["title"]["text"] == "← higher in NR    Separation (0.5 is chance)    higher in R →"
    words = dict(zip(axis["tickvals"], axis["ticktext"]))
    assert words[0.1] == words[0.9] == "0.9" and words[0.5] == "0.5"
    columns = [c["label"] for c in body["table"]["columns"]]
    table = {r[0]: r[columns.index("Adjusted p")] for r in body["table"]["rows"]}
    auc = {r[0]: r[2] for r in body["table"]["rows"]}
    assert sorted(rows) == sorted(table)
    far = [abs(auc[r] - 0.5) for r in rows]
    assert far == sorted(far, reverse=True)                      # the strongest first, whichever side it is on
    dots = next(t for t in figure["data"] if t.get("error_x"))
    names = [str(v) for v in figures._decode(dots["y"])]
    passed = [n for n, color in zip(names, dots["marker"]["color"]) if color == outcomefigs.PASSED]
    assert sorted(passed) == sorted(n for n, p in table.items() if p < 0.05)
    assert all(t.startswith("Separation 0.") or t.startswith("Separation 1") for t in dots["text"])
    beside = [a["text"] for a in figure["layout"]["annotations"] if a.get("yref") == "y"]
    assert len(beside) == len(rows)
    blob, _name = figures.export("association", eff, cohort, work, "effect", "svg", view="effect")
    said = blob.decode("utf-8", "ignore")
    assert "higher in NR" in said and " NR / " not in said and "AUC" not in said


RECIST = {img: {**row, "response": ("CR", "PR", "SD", "PD")[i % 4]} for i, (img, row) in enumerate(ROWS.items())}


@pytest.fixture
def pooled(monkeypatch, world):
    from plexora.plugins.scimap.server import install

    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: True if f == "pooled_arms" else real(f))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: RECIST)
    return _work(rows=RECIST)


def test_an_outcome_of_four_values_is_pooled_into_two_groups(pooled, world, monkeypatch):
    doc = {"cells": []}
    assert "response" in tools.columns_for("outcome", world, pooled)
    with pytest.raises(ValueError, match="response has 4 values .*Name the responding ones under Responding group, "
                                         "such as CR, PD"):
        tools.effective("association", {"outcome": "response", "source": "ct", "replicate": "imageid"}, pooled, doc, "c1")
    eff = tools.effective("association", {"outcome": "response", "source": "ct", "responder": "CR, PR", "replicate": "imageid"}, pooled,
                          doc, "c1")
    assert eff["kwargs"]["responder"] == ["CR", "PR"]
    with pytest.raises(ValueError, match="Leave at least one value"):
        tools.effective("association", {"outcome": "response", "source": "ct", "responder": "CR, PR, SD, PD", "replicate": "imageid"},
                        pooled, doc, "c1")
    with pytest.raises(ValueError, match="XX is not a value of response"):
        tools.effective("association", {"outcome": "response", "source": "ct", "responder": "CR, XX", "replicate": "imageid"}, pooled,
                        doc, "c1")
    # The pooled counts are what a refusal names.
    few = {img: row for i, (img, row) in enumerate(RECIST.items()) if row["response"] != "CR" or i < 8}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: few)
    with pytest.raises(RunError) as said:
        tools.effective("association", {"outcome": "response", "source": "ct", "responder": "CR",
                                        "replicate": "imageid"}, _work(rows=few), doc, "c1")
    assert "response has CR 2, PD + PR + SD 9." in said.value.message


def test_two_values_take_one_responder(world):
    with pytest.raises(ValueError, match="response has two values: name one"):
        tools.effective("association", {"outcome": "response", "source": "ct", "responder": "R, NR", "replicate": "imageid"}, _work(),
                        {"cells": []}, "c1")


def test_association_headline_says_when_the_groups_cannot_reach_significance():
    rows = [{"feature": "T", "auc": 1.0, "auc_low": 0.5, "auc_high": 1.0, "separation": 1.0,
             "separation_low": 0.5, "separation_high": 1.0, "higherIn": "R", "pval": 0.1, "pval_adj": 0.1,
             "medianResponder": 0.5, "medianNonResponder": 0.2, "nResponder": 3, "nNonResponder": 3}]
    params = {"responder": "R", "nonResponder": "NR", "nSamples": 6, "nResponder": 3, "unitOfReplication": "patient",
              "canReachAlpha": False, "minP": 0.1, "alpha": 0.05}
    made = headlines.association(rows, params)
    said = headlines.text(made["headline"])
    assert "cannot reach p < 0.05" in said and "None of" not in said
    assert made["contract"]["can_reach_alpha"] is False and made["contract"]["describes"]
    facts = reading.in_result("association", "effect", {"contract": made["contract"], "table": {
        "columns": [{"key": k} for k in ("feature", "higher", "auc", "lo", "hi")],
        "rows": [["T", "R", 1.0, 0.5, 1.0]]}}, mode="imaging")
    assert any("no p can go below 0.05" in f["text"] for f in facts)


def test_survival_headline_reads_the_step_scimappro_fitted():
    rows = [{"feature": "T", "hazardRatio": 1.4, "ci_low": 1.1, "ci_high": 1.8, "pval": 0.01, "pval_adj": 0.02,
             "per": 0.1, "perUnit": "10 percentage points"}]
    made = headlines.survival(rows, {"nSamples": 40, "nEvents": 25}, column="ct")
    said = headlines.text(made["headline"])
    assert "hazard ratio 1.40 per 10 percentage points, 95% interval 1.10 to 1.80" in said
    assert made["contract"]["per"] == "10 percentage points"
    # Per SD, however the SCIMAP Pro wrote a share's.
    for step in ("1 SD (3.2 percentage points)", "1 SD (0.032)"):
        said = headlines.text(headlines.survival([{**rows[0], "perUnit": step}], {"nSamples": 40, "nEvents": 25},
                                                 column="ct")["headline"])
        assert "hazard ratio 1.40 per SD (3.2 points of share), 95%" in said
    assert headlines.step_words("1 SD (0.43)") == "SD (0.43)"
    # An older SCIMAP Pro: per whole share, rescaled here.
    old = headlines.text(headlines.survival([{**rows[0], "per": None, "perUnit": None, "hazardRatio": 1.4 ** 10,
                                              "ci_low": 1.1 ** 10, "ci_high": 1.8 ** 10}],
                                            {"nSamples": 40, "nEvents": 25}, column="ct")["headline"])
    assert "hazard ratio 1.40 per 10 points of share" in old


# -- Survival -----------------------------------------------------------------------------------------------


def test_survival_arguments_read_the_time_and_event_from_the_sample_table(world):
    work = _work()
    eff = tools.effective("survival", {"source": "ct", "replicate": "imageid"}, work, {"cells": []}, "c1")
    k = eff["kwargs"]
    assert (k["time"], k["event"], k["feature"], k["method"]) == (tools.CLINICAL_TIME, tools.CLINICAL_EVENT, "ct",
                                                                 "coxPH")
    frame = k["clinical"]["__frame__"]
    assert frame["columns"] == [tools.CLINICAL_TIME, tools.CLINICAL_EVENT] and len(frame["index"]) == 12
    first = dict(zip(frame["columns"], frame["rows"][0]))
    assert first == {tools.CLINICAL_TIME: 10.0 + 30, tools.CLINICAL_EVENT: 1}  # img00: R, dead "yes"
    assert eff["inputs"]["time"] == "os_months" and eff["inputs"]["event"] == "dead"
    km = eff["after"][0]
    assert km["kwargs"]["method"] == "kaplanMeier" and km["label"] == f"{eff['label']}_km"
    assert tools.chips("survival", eff, work)[:2] == ["Time os_months", "Event dead"]



def test_survival_counts_each_patient_once_when_several_images_share_one(monkeypatch, world):
    images = sorted(ROWS)
    paired = {img: {**ROWS[images[2 * (i // 2)]], "patient": f"Q{i // 2}"} for i, img in enumerate(images)}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: paired)
    eff = tools.effective("survival", {"source": "ct", "replicate": "patient"}, _work(rows=paired), {"cells": []},
                          "c1")
    frame = eff["kwargs"]["clinical"]["__frame__"]
    assert frame["index"] == [f"Q{i}" for i in range(6)] and eff["kwargs"]["replicateBy"] == "patient"


def test_survival_refuses_too_few_samples_and_a_patient_with_two_times(monkeypatch, world):
    few = {k: v for k, v in list(ROWS.items())[:4]}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: few)
    with pytest.raises(RunError) as said:
        tools.effective("survival", {"source": "ct", "replicate": "imageid"}, _work(rows=few), {"cells": []}, "c1")
    assert said.value.message == ("Testing needs 5 images with a follow-up time and an event; this data has 4. "
                                  "No test was run.")
    clash = {img: {**row, "patient": "P00"} for img, row in ROWS.items()}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: clash)
    with pytest.raises(ValueError, match="P00 has more than one value of os_months"):
        tools.effective("survival", {"source": "ct", "replicate": "patient"}, _work(rows=clash), {"cells": []},
                        "c1")


def test_survival_runs_with_hazard_ratios_curves_and_a_plain_headline(world, cohort):
    work = _work(cohort)
    eff = tools.effective("survival", {"source": "ct", "replicate": "imageid"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    body = results.summarize("survival", eff, cohort, work)
    said = headlines.text(body["headline"])
    # Nothing passes: said first, and the largest only as what it is.
    assert body["headline"]["strong"] == "No clear link with time to the event"
    assert " goes with a " in said and "risk of the event" in said
    assert "per 10 points of share" in said or ("per SD (" in said and "points of share)" in said)
    assert "12 images," in said and " events" in said
    assert body["unit"]["text"] == "12 images, each counted once."
    labels = [c["label"] for c in body["table"]["columns"]]
    from plexora.plugins.scimap.server import install

    if install.supports("hazard_per"):
        # Per SD: 10 points is nothing for a common label and more than any sample holds of a rare one.
        assert eff["kwargs"]["hazardPer"] == "sd"
        assert {"Hazard ratio (per SD)", "SD (points of share)", "n", "Events"} <= set(labels)
        assert "Per 10 points of share" not in labels
    else:
        assert "per 10 points of share" in said
        assert {"Hazard ratio (per whole share)", "Per 10 points of share", "n", "Events"} <= set(labels)
    c = views.context("survival", eff, work)
    assert [v.id for v in views.offered("survival", c)] == ["forest", "curve", "table"]
    assert views.primary("survival", c).id == "curve" and c.top in c.features
    for view_id in ("forest", "curve"):
        drawn = figures.draw("survival", eff, cohort, work, view_id)
        assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
        assert figures.export("survival", eff, cohort, work, view_id, "svg", view=view_id)[0]
    facts = reading.in_result("survival", "forest", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)


def _needs_groups():
    if not install.supports("sample_groups"):
        pytest.skip("this SCIMAP Pro takes no sample groups in Survival")


SURVIVAL = {"time": "os_months", "event": "dead", "replicate": "imageid"}


def test_survival_by_sample_groups_and_adjusted_need_a_newer_pro(world, monkeypatch):
    supports = install.supports
    monkeypatch.setattr(install, "supports", lambda feature: feature != "sample_groups" and supports(feature))
    for extra in ({"what": "group", "group": "response"}, {"source": "ct", "adjust": ["condition"]}):
        with pytest.raises(ValueError, match="needs a newer SCIMAP Pro"):
            tools.effective("survival", {**SURVIVAL, **extra}, _work(), {"cells": []}, "c1")
    # Without them the step is what it was.
    assert "covariates" not in tools.effective("survival", {**SURVIVAL, "source": "ct"}, _work(), {"cells": []},
                                               "c1")["kwargs"]


def test_survival_draws_a_curve_per_sample_group(world, cohort):
    _needs_groups()
    work = _work(cohort)
    eff = tools.effective("survival", {**SURVIVAL, "what": "group", "group": "response"}, work, {"cells": []}, "c1")
    k = eff["kwargs"]
    assert (k["feature"], k["method"]) == ("response", "kaplanMeier") and "hazardPer" not in k
    # The groups are the curves: no second run split at a median.
    assert not [s for s in eff.get("after") or () if s["key"] == "cl.survivalAnalysis"]
    assert "Groups response" in tools.chips("survival", eff, work) and "source" not in eff["inputs"]
    _run(cohort, eff)
    body = results.summarize("survival", eff, cohort, work)
    said = headlines.text(body["headline"])
    assert "by response" in said and "log-rank p " in said and "4 of 6 in" not in said
    dead = {g: sum(1 for r in ROWS.values() if r["response"] == g and r["dead"] == "yes") for g in ("NR", "R")}
    assert [r[:3] for r in body["table"]["rows"]] == [["NR", 6, dead["NR"]], ["R", 6, dead["R"]]]
    assert f"{dead['NR']} of 6 in NR, {dead['R']} of 6 in R" in said
    c = views.context("survival", eff, work)
    assert [v.id for v in views.offered("survival", c)] == ["groups", "table"]
    assert views.primary("survival", c).id == "groups"
    drawn = figures.draw("survival", eff, cohort, work, "groups")
    assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
    assert drawn["title"] == "Time without the event, by response"
    layout = drawn["figure"]["layout"]
    notes = [a["text"] for a in layout["annotations"]]
    # One test: its own p, corrected for nothing.
    assert any("(log-rank)" in t and "adj" not in t for t in notes) and "Still followed" in notes
    # Room at the left for the longest group name, up to the 16 characters it is cut to.
    curves = [([0.0, 5.0, 10.0], name) for name in ("non-responder", "responder")]
    long = {"margin": {"l": 40}}
    outcomefigs._curves([{"type": "scatter", "name": name, "x": x, "y": [1.0, 0.5, 0.2], "customdata": [6, 3, 1],  # noqa: SLF001
                          "line": {"color": "#000"}} for x, name in curves], long, {"one_test": True})
    assert long["margin"]["l"] >= 6 * len("non-responder")
    assert layout["yaxis"]["tickformat"] == ".0%"
    assert figures.export("survival", eff, cohort, work, "groups", "svg", view="groups")[0]
    facts = reading.in_result("survival", "groups", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)


def test_survival_adjusts_for_words_and_numbers(world, cohort, monkeypatch):
    _needs_groups()
    rows = {img: {**row, "age": str(50 + 3 * (i % 5)), "stage": "II" if i % 3 else "III"}
            for i, (img, row) in enumerate(ROWS.items())}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    world.update(age="samples", stage="samples")
    work = _work(cohort, rows=rows)
    work["columns"] += [{"name": n, "kind": "category", "n": len(v), "categories": v} for n, v in
                        (("age", sorted({r["age"] for r in rows.values()})), ("stage", ["II", "III"]))]
    eff = tools.effective("survival", {**SURVIVAL, "source": "ct", "adjust": ["stage", "age"]}, work, {"cells": []},
                          "c1")
    k = eff["kwargs"]
    assert k["covariates"] == [tools.CLINICAL_ADJUST + c for c in ("stage", "age")]
    frame = k["clinical"]["__frame__"]
    first = dict(zip(frame["columns"], frame["rows"][0]))
    assert first[tools.CLINICAL_ADJUST + "stage"] == "III" and first[tools.CLINICAL_ADJUST + "age"] == 50.0
    assert {"stage", "age"} <= set(eff["inputs"].values())
    # The curves of the curves view are not adjusted, and do not say they are.
    assert "covariates" not in next(s for s in eff["after"] if s["key"] == "cl.survivalAnalysis")["kwargs"]
    assert "Adjusted for stage, age" in tools.chips("survival", eff, work)
    _run(cohort, eff)
    body = results.summarize("survival", eff, cohort, work)
    said = headlines.text(body["headline"]) + " ".join(n["text"] for n in body.get("notes") or [])
    assert "adjusted for stage and age" in said and "terms in the model" in said and tools.CLINICAL_ADJUST not in said
    drawn = figures.draw("survival", eff, cohort, work, "forest")
    assert drawn["title"].endswith("per SD, adjusted for stage, age")
    assert views.primary("survival", views.context("survival", eff, work)).id == "forest"
    assert figures.draw("survival", eff, cohort, work, "curve")["title"].endswith("its median, not adjusted")


def test_survival_refuses_an_adjustment_it_cannot_make(world, monkeypatch):
    _needs_groups()
    one = {img: {**row, "site": "A"} for img, row in ROWS.items()}
    many = {img: {**row, "site": img} for img, row in ROWS.items()}
    for rows, column, said in ((one, "site", "one value across the 12 images"), (many, "site", "too many groups for"),
                               (ROWS, "dead", "needs another column than dead")):
        monkeypatch.setattr(tools, "_sample_rows", lambda document, rows=rows: rows)
        monkeypatch.setattr(tools, "columns_for", lambda role, roles, work=None, real=tools.columns_for:
                            [*real(role, roles, work), *(["site", "dead"] if role == "samples" else [])])
        with pytest.raises(ValueError, match=said):
            tools.effective("survival", {**SURVIVAL, "source": "ct", "adjust": [column]}, _work(), {"cells": []}, "c1")


def test_a_choice_of_several_opens_with_what_is_chosen_not_with_everything():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "static" / "scimapCells.js").read_text(encoding="utf-8")
    for noun in ('noun: field.noun || "choices"', 'noun: "channels"'):
        assert f"{noun}, multiple: true, allowEmpty: true" in js
    # Never the step's own outcome, time, event, groups or patient column.
    assert '["outcome", "time", "event", "group", "replicate", "by", "pair", "patient"].map' in js


def test_the_curves_say_who_left_without_the_event():
    # Ten followed: two with the event at 5, one lost at 5; one lost at 8; six at the end, one of them with the event.
    times, at_risk = [0, 5, 8, 12], [10, 10, 7, 6]
    share = [1.0, 0.8, 0.8, 0.8 * 5 / 6]
    assert [t for t, _ in outcomefigs.ended_without(times, share, at_risk)] == [5, 8, 12]
    assert [outcomefigs.followed(t, times, at_risk) for t in (0, 5, 6, 12, 13)] == [10, 10, 7, 6, 0]
    assert outcomefigs.time_ticks(3500)[-1] <= 3500 and len(outcomefigs.time_ticks(3500)) <= 6
    assert outcomefigs.ratio_ticks(0.2, 3.1) == [0.25, 0.5, 1, 2]


# -- markers and spatial results against an outcome ---------------------------------------------------------------


def _needs_new_pro():
    if not install.supports("outcome_inputs"):
        pytest.skip("this SCIMAP Pro takes no markers against an outcome")


OUTCOMES = {"association": {"outcome": "response", "responder": "R", "replicate": "imageid"},
            "survival": {"time": "os_months", "event": "dead", "replicate": "imageid"}}


@pytest.mark.parametrize("tool", ["association", "survival"])
@pytest.mark.parametrize("what", ["expression", "result"])
def test_an_older_pro_says_it_cannot_test_them(world, monkeypatch, tool, what):
    supports = install.supports
    monkeypatch.setattr(install, "supports", lambda feature: feature != "outcome_inputs" and supports(feature))
    with pytest.raises(ValueError, match="needs a newer SCIMAP Pro"):
        tools.effective(tool, {**OUTCOMES[tool], "what": what}, _work(), {"cells": []}, "c1")


@pytest.mark.parametrize("tool", ["association", "survival"])
def test_each_markers_mean_is_tested_on_logged_values(world, cohort, tool):
    _needs_new_pro()
    work = _work(cohort)
    eff = tools.effective(tool, {**OUTCOMES[tool], "what": "expression"}, work, {"cells": []}, "c1")
    k = eff["kwargs"]
    assert (k["features"] if tool == "association" else k["feature"]) == work["markers"] and k["layer"] == "log"
    assert [b["key"] for b in eff["before"]] == ["pp.transform"] and "source" not in eff["inputs"]
    assert "3 markers" in tools.chips(tool, eff, work)
    if tool == "survival":
        assert k["hazardPer"] == "sd"
    _run(cohort, eff)
    body = results.summarize(tool, eff, cohort, work)
    assert body["table"]["columns"][0]["label"] == "Marker"
    assert {r[0] for r in body["table"]["rows"]} == set(work["markers"])
    said = headlines.text(body["headline"])
    assert "of 3 markers" in said and "share" not in said and ("per SD (" in said) == (tool == "survival")
    c = views.context(tool, eff, work)
    assert c.features == [r[0] for r in body["table"]["rows"]]
    for view in [v for v in views.offered(tool, c) if v.id != "table"]:
        drawn = figures.draw(tool, eff, cohort, work, view.id)
        assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
        assert "share" not in drawn["title"].lower()
        assert figures.export(tool, eff, cohort, work, view.id, "svg", view=view.id)[0]
    one = tools.effective(tool, {**OUTCOMES[tool], "what": "expression", "markers": ["CD3"]}, work, {"cells": []}, "c1")
    assert "1 marker" in tools.chips(tool, one, work)


@pytest.fixture(scope="module")
def distances(cohort, tmp_path_factory):
    """The cohort with a Spatial distance result, and the notebook that holds it."""
    import shutil

    path = str(tmp_path_factory.mktemp("distances") / "cohort.h5ad")
    shutil.copy(cohort, path)
    adapter.execute(path, "sp.spatialDistance", {"phenotype": "ct", "imageId": "imageid", "nPerms": 20,
                                                       "randomState": 0, "label": "distance_a"},
                    label="distance_a")
    return path, {"cells": [{"id": "c_d", "tool": "distance", "run": {"status": "done", "effective": {
        "label": "distance_a", "kwargs": {}, "inputs": {"source": "ct"}}}}]}


@pytest.mark.parametrize("tool", ["association", "survival"])
def test_a_distance_result_is_tested_pair_by_pair(world, distances, tool):
    _needs_new_pro()
    path, doc = distances
    world["distance_a"] = "result"
    work = _work(path, uns=["distance_a", "distance_a_chance_samples"])
    eff = tools.effective(tool, {**OUTCOMES[tool], "what": "result", "measured": "distance"}, work, doc, "c1")
    assert (eff["kwargs"].get("features") or eff["kwargs"].get("feature")) == "distance_a"
    assert eff["inputs"]["result"] == "distance_a" and "source" not in eff["inputs"]
    assert "From distance_a" in tools.chips(tool, eff, work)
    _run(path, eff)
    body = results.summarize(tool, eff, path, work)
    assert body["table"]["columns"][0]["label"] == "Pair" and len(body["table"]["rows"]) == 9
    assert all(" to " in r[0] and "::" not in r[0] for r in body["table"]["rows"])
    said = headlines.text(body["headline"])
    assert "of 9 pairs" in said and ("farther apart" in said or "closer" in said) and "::" not in said
    c = views.context(tool, eff, work)
    picked = views.spec(tool, views.find(tool, "feature" if tool == "association" else "curve", c), c, {})
    assert "::" in str(picked["kwargs"]["feature"]) and "::" not in picked["title"]


def test_the_samples_behind_an_association_carry_its_adjusted_p(world, cohort):
    work = _work(cohort)
    eff = tools.effective("association", {**OUTCOMES["association"], "source": "ct"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    body = results.summarize("association", eff, cohort, work)
    column = [c["label"] for c in body["table"]["columns"]].index("Adjusted p")
    wanted = body["table"]["rows"][0][column]
    drawn = figures.draw("association", eff, cohort, work, "feature")
    assert "AUC " in drawn["note"] and " p = " not in drawn["note"]     # one p, the adjusted one, on the plot
    drawn = drawn["figure"]["layout"]
    notes = [a["text"] for a in drawn["annotations"] if "adj" in a["text"]]
    assert notes == [comparefigs.p_label(wanted)]
    assert drawn["yaxis"]["title"]["text"] == "Share of cells" and drawn["yaxis"]["tickformat"].endswith("%")
    blob, _name = figures.export("association", eff, cohort, work, "feature", "svg", view="feature")
    assert "AUC" not in blob.decode("utf-8", "ignore")      # the uncorrected p stood in that line


def test_a_survival_band_has_no_dots_at_its_corners(world, cohort):
    work = _work(cohort)
    eff = tools.effective("survival", {**OUTCOMES["survival"], "source": "ct"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    data = figures.draw("survival", eff, cohort, work, "curve")["figure"]["data"]
    bands = [t for t in data if t.get("fill") == "toself"]
    assert bands and all(t["mode"] == "lines" for t in bands)


def test_a_headlines_p_is_never_rounded_onto_the_line():
    assert [headlines.p_text(p) for p in (0.046, 0.0523, 0.0499, 0.0501, 0.05, 0.2, 0.0123)] == \
        ["0.046", "0.052", "0.0499", "0.0501", "0.05", "0.2", "0.012"]   # 0.0501 read "0.05" beside "none passes" (2027-01-01)


# -- registered everywhere -------------------------------------------------------------------------------------


def test_views_readings_guides_and_graph_hold_the_new_steps():
    graph.load.cache_clear()
    assert graph.validate() == []
    assert reading.check() == []
    for tool_id in ("compare", "association", "survival"):
        assert views.FAMILY[tool_id] == tool_id and views.DEFAULTS[tool_id]
        assert reading.load(tool_id).get("line", "").startswith("Could mean")
    from plexora.plugins.scimap.server import guide

    modules = guide.load().modules
    assert {"association", "survival", "compare"} <= set(modules)
    assert "volcano" in {v.id for v in views.offered("compare")}
