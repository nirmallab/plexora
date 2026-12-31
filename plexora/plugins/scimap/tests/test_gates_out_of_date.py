"""What rests on cell types goes out of date with them (server/notebooks.py `_upstream`): once the gates change, Cell types
shows out of date, and until 2026-12-30 the composition and the comparisons that read its column still said Done."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

from plexora import api  # noqa: E402
from plexora.plugins.gating.server import model  # noqa: E402
from plexora.plugins.scimap.server import gates, lineage, notebooks, runner, tools  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_marker_names_and_gates import built, cohort  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_read_tokens import WORK, cell, run, sections, tok, view_of  # noqa: E402, F401

NAME = tools.TOOLS["celltypes"]["name"]
RULES = {"rules": [{"name": "T cell", "pos": ["CD3"]}]}

HELD = {**WORK, "columns": [*WORK["columns"], {"name": "celltypes"}, {"name": "phenotype"}], "uns": ["near"]}


@pytest.fixture
def page(sections, monkeypatch):  # noqa: F811
    """Cell types from gates `g1`, a composition of them, a comparison of that composition's column, a clustering and
    its own composition. `page["gates"]`: the gates as they are now."""
    now = {"gates": "g1"}
    monkeypatch.setattr(gates, "revision", lambda document: now["gates"])
    sections.update({"obs:celltypes": {"stamp": "T1"}, "obs:leiden_r1": {"stamp": "C1"}})
    typed = cell("c_t", "celltypes", run("celltypes", key="sc.phenotype", writes=[tok("obs", "celltypes", "T1")]))
    typed["run"]["effective"]["gates"] = "g1"

    def reads(cid, tool, column, stamp, maker, **inputs):
        return cell(cid, tool, run(f"{tool}_{cid}", reads=[tok("obs", column, stamp, maker)],
                                   inputs={"source": column, **inputs}))

    now["document"] = {"cells": [
        typed, reads("c_c", "composition", "celltypes", "T1", "c_t"),
        reads("c_g", "compare", "celltypes", "T1", "c_t", by="arm"),
        cell("c_k", "cluster", run("leiden_r1", writes=[tok("obs", "leiden_r1", "C1")])),
        reads("c_o", "composition", "leiden_r1", "C1", "c_k")]}
    now["states"] = lambda: {c["id"]: view_of(now["document"], c["id"], HELD)["state"] for c in now["document"]["cells"]}
    return now


def test_changed_gates_reach_what_reads_the_cell_types_and_nothing_else(page):
    assert set(page["states"]().values()) == {"done"}
    page["gates"] = "g2"
    assert page["states"]() == {"c_t": "outdated", "c_c": "outdated", "c_g": "outdated", "c_k": "done", "c_o": "done"}
    shown = view_of(page["document"], "c_c", HELD)
    assert shown["stale"] == {"reason": f"{NAME} is out of date, and this step reads its celltypes.",
                              "input": "celltypes"}
    assert shown["derived"]["state"] == "outdated" and shown["derived"]["cause"] == shown["stale"]["reason"]


def test_putting_the_gates_back_clears_it_and_so_does_keeping_the_cell_types(page):
    page["gates"] = "g2"
    assert page["states"]()["c_g"] == "outdated"
    page["gates"] = "g1"
    assert set(page["states"]().values()) == {"done"}, "nothing was stored"
    page["gates"] = "g2"
    page["document"]["cells"][0]["gates_kept"] = "g2"  # the person kept the cell types as they are
    assert set(page["states"]().values()) == {"done"}


def test_a_step_that_reads_a_result_of_an_outdated_step_follows_it_down_the_chain(page, sections):  # noqa: F811
    """Cell types, the neighbors counted on them, the groups compared on that count."""
    sections["uns:near"] = {"stamp": "N1"}
    page["document"]["cells"] += [
        cell("c_i", "interaction", run("near", reads=[tok("obs", "celltypes", "T1", "c_t")],
                                       writes=[tok("uns", "near", "N1")], inputs={"source": "celltypes"})),
        cell("c_n", "compare", run("near_compared", reads=[tok("uns", "near", "N1", "c_i")],
                                   inputs={"result": "near", "by": "arm"}))]
    assert set(page["states"]().values()) == {"done"}
    page["gates"] = "g2"
    states = page["states"]()
    assert states["c_i"] == states["c_n"] == "outdated"


def test_a_column_that_came_with_the_data_or_a_step_that_never_finished_marks_nothing(page):
    page["gates"] = "g2"
    page["document"]["cells"] += [
        cell("c_p", "composition", run("composition_p", inputs={"source": "phenotype"})),
        cell("c_f", "composition", run("composition_f", inputs={"source": "celltypes"}, status="failed")),
        cell("c_x", "composition", None)]
    states = page["states"]()
    assert states["c_p"] == "done" and states["c_f"] == "failed" and states["c_x"] == "idle"


def test_a_step_run_on_labels_written_over_elsewhere_read_what_is_there(page, sections):  # noqa: F811
    """The step that made them has to run again; one that has read them as they are now does not."""
    sections["obs:celltypes"] = {"stamp": "T2"}
    assert page["states"]()["c_c"] == "outdated"
    page["document"]["cells"][1]["run"] = run("composition_c_c", reads=[tok("obs", "celltypes", "T2", "c_t")],
                                              inputs={"source": "celltypes"}, finished=1_700_000_900.0)
    states = page["states"]()
    assert states["c_t"] == "outdated" and states["c_c"] == "done"
    page["gates"] = "g2"  # the gates moved as well: the labels are about to change
    assert page["states"]()["c_c"] == "outdated"


def test_two_steps_that_read_each_others_column_do_not_go_round_for_ever(page):
    one = cell("c_1", "composition", run("one", inputs={"source": "two"}))
    two = cell("c_2", "composition", run("two", inputs={"source": "one"}))
    page["document"]["cells"] += [one, two]
    assert page["states"]()["c_1"] == page["states"]()["c_2"] == "done"
    lineage.mark(one, "Prepare data changed")
    assert page["states"]()["c_2"] == "outdated"


def test_in_a_notebook_a_gate_moved_and_put_back(cohort):  # noqa: F811
    """The same with real gates, real runs, and Update all."""
    typed, job = demo_cohort.step(cohort, "celltypes", RULES)
    if job["status"] != "done":  # the gates GMM would fit are asked about first
        job = runner.wait(notebooks.run_cell(cohort, typed, confirm=True)["job_id"], 300)
    assert job["status"] == "done", job
    label = next(c for c in notebooks.view(cohort)["notebook"]["cells"] if c["id"] == typed)["run"]["effective"]["label"]
    share, job = demo_cohort.step(cohort, "composition", {"source": label})
    assert job["status"] == "done", job

    def shown():
        cells = {c["id"]: c for c in notebooks.view(cohort)["notebook"]["cells"]}
        return cells[typed]["state"], cells[share]["state"], (cells[share].get("stale") or {}).get("reason")

    assert shown() == ("done", "done", None)
    data = api.project_data("img_a")
    before = model.get_gate(data, "CD3")
    model.set_gate(data, "CD3", 2000.0, 1e9)
    assert shown() == ("outdated", "outdated", f"{NAME} is out of date, and this step reads its {label}.")
    model.set_gate(data, "CD3", before["low"], before["high"])
    assert shown() == ("done", "done", None)

    model.set_gate(data, "CD3", 2000.0, 1e9)
    queued = notebooks.run_all(cohort, outdated=True)
    assert [q.get("cell_id") for q in queued if q.get("error")] == [], queued
    while runner.active(cohort):
        runner.wait(queued[-1]["job_id"], 300)
    assert shown() == ("done", "done", None)
