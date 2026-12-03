"""Engine v6's panel screen (`autogate.screen`, GATING_ENGINE_V6_PLAN.md): every
gate judged against the panel's other gates, and the suspects flagged for review."""

from __future__ import annotations

import numpy as np
import pytest

from plexora.agent import AgentSession, invoke, jobs, registry
from tests.autogate_fixtures import make_gating_project

HARD = ("CD3", "CD8", "CD20", "CD4", "FOXP3")
#: The scene's gates in log1p units, between each marker's painted levels (`MARKER_LEVELS`).
TRUE_LOG = {"CD3": 5.5, "CD8": 5.7, "CD20": 5.6, "CD4": 4.5, "FOXP3": 5.2}


def _gates(**moved):
    """{marker: {low, high}} in the table's (raw) units: the true gates, `moved` ones at the log1p given."""
    return {m: {"low": float(np.expm1(moved.get(m, g))), "high": None} for m, g in TRUE_LOG.items()}


def test_a_gate_deep_in_its_background_is_suspected_too_low_and_the_true_gates_are_not(tmp_path):
    from plexora.plugins.gating.server.autogate import context, screen

    registry.discover(["gating"])
    make_gating_project(tmp_path, "gscreen", grid=32, size=1280, markers=HARD)
    ds = AgentSession().data("gscreen")
    panel = context.for_project(ds)
    backgrounds = {m: screen.background_of(ds, m) for m in HARD}

    at_truth = screen.screen(ds, panel, _gates(), backgrounds=backgrounds)
    assert at_truth["ranked"] == [], at_truth["suspects"]

    # CD20 at log1p 3.9 calls most T cells positive: its exclusive partners say so. Its positives are then
    # everywhere, so no T cell lies away from them -- the partners' cells are read as they are (VERSION 3).
    low = screen.screen(ds, panel, _gates(CD20=3.9), backgrounds=backgrounds)
    assert low["suspects"] == {"CD20": "low"}, low["suspects"]
    partners = {e.get("partner") for e in low["markers"]["CD20"]["evidence"] if e["kind"] == "exclusive"}
    assert {"CD3", "CD8"} <= partners, partners
    # A partner the bad gate blames has one source only: never a suspect.
    assert low["markers"]["CD3"]["direction"] is None


def _drive_v6(tmp_path, monkeypatch, name):
    """A v6 session read by a truthful reader, the screen made to suspect CD8's gate of being too low (CD20's
    and CD4's cells carrying it). Returns (every packet kind issued, the session record, the status brief,
    {marker: (state, final, confidence)} as the screen found them)."""
    from plexora.plugins.gating.server.autogate import engine as engines
    from plexora.plugins.gating.server.autogate import screen
    from tests.test_gating_session import Oracle, ok

    before = {}

    def suspect_cd8(ds, panel, gates, **_kw):
        assert "CD8" in gates, sorted(gates)
        evidence = [{"kind": "exclusive", "direction": "low", "strength": 1.0, "partner": "CD20", "share": 0.6},
                    {"kind": "exclusive", "direction": "low", "strength": 0.7, "partner": "CD4", "share": 0.4}]
        markers = {m: {"direction": None, "score": 0.0, "sums": {}, "evidence": [], "fraction": 0.2}
                   for m in gates}
        markers["CD8"] = {"direction": "low", "score": 1.7, "sums": {"low": 1.7}, "evidence": evidence,
                          "fraction": 0.6}
        return {"version": screen.VERSION, "markers": markers, "ranked": ["CD8"], "suspects": {"CD8": "low"},
                "excluded_references": []}

    real_start = screen.start

    def start(engine):
        # Kept until the call that runs the screen: the units as it found them.
        if (engine.record.get("screen") or {}).get("status") != "done":
            before.clear()
            before.update({u["marker"]: (u["state"], u.get("final"), u.get("confidence"))
                           for u in engine.record["units"].values()})
        return real_start(engine)

    monkeypatch.setattr(screen, "screen", suspect_cd8)
    monkeypatch.setattr(screen, "start", start)
    registry.discover(["gating"])
    info = make_gating_project(tmp_path, name, grid=32, size=1280, markers=HARD)
    session = AgentSession()
    started = ok(invoke(session, "gating_session_start", {
        "scope": "project", "project": name, "markers": list(HARD), "engine": "v6",
        "panel_rereads": "off", "check_rereads": "all"}))
    jobs.drain(120)
    sid = started["session_id"]
    oracle = Oracle(info)
    index = {c["id"]: i for i, c in enumerate(info["cells"])}
    kinds = []
    result = ok(invoke(session, "gating_next", {"session_id": sid, "wait_s": 20}))
    for _ in range(400):
        if result["state"] != "decision":
            break
        packet = result["packet"]
        kinds.append(packet["kind"])
        if packet["kind"] == "cell_panel":
            stored, _ = engines.store().read_packet(sid, packet["packet_id"])
            truth = oracle.truth[packet["units"][0]["marker"]]
            reply = {"kind": "cell_panel", "cells": {
                c["number"]: "own_stain" if truth[index[c["cell_id"]]] else "not_own_stain"
                for c in stored["_panel"]["cells"]}}
        else:
            reply = oracle.answer(packet)
        result = ok(invoke(session, "gating_answer", {
            "session_id": sid, "packet_id": packet["packet_id"], "answer": reply}))["next"]
    assert result["state"] in ("decided", "done"), result
    status = ok(invoke(session, "gating_session_status", {"session_id": sid}))
    return kinds, engines.store().load(sid), status, before


@pytest.mark.pro
def test_a_screen_suspect_is_flagged_for_review_and_nothing_about_it_changes(tmp_path, monkeypatch):
    """v6 without a look (GATING_V6_ATTRIBUTION_PLAN.md 10.15): the suspect heads the review list with the
    screen's evidence, its review note says so, and its gate, state and confidence stay as they closed."""
    from plexora.plugins.gating.server.autogate import provenance

    kinds, record, status, before = _drive_v6(tmp_path, monkeypatch, "gscreen6")
    assert before, "the screen never ran"
    assert "screen_check" not in kinds, kinds                   # nothing reopened, no look asked for
    project = next(iter(record["images"]))
    unit = record["units"][f"{project}::CD8"]
    assert (unit["state"], unit.get("final"), unit.get("confidence")) == before["CD8"]
    assert unit["screen"]["direction"] == "low"
    assert unit["screen"]["suspected"] == "the gate is likely too low"
    assert "60% of CD20's clear positives" in unit["screen"]["why"]
    assert record["screen"]["status"] == "done"
    assert record["screen"]["projects"][project]["ranked"] == ["CD8"]
    for marker, (state, final, confidence) in before.items():
        other = record["units"][f"{project}::{marker}"]
        assert (other["state"], other.get("final"), other.get("confidence")) == (state, final, confidence)

    order = status["screen"]["review_order"]
    assert order[0]["marker"] == "CD8" and order[0]["suspected"] == "the gate is likely too low", order
    assert all(row["screen"] is None for row in order[1:]), order

    # Where the viewer reads the gate's review: the flag, and the review's first uncertain line.
    detail = provenance.read(project)["CD8"]["detail"]
    assert detail["screen"]["direction"] == "low"
    assert detail["review"]["uncertainty"][0].startswith("panel screen: the gate is likely too low (")


def test_a_flag_reads_as_one_line():
    from plexora.plugins.gating.server.autogate import screen

    assert screen.note({}) is None
    assert screen.note({"screen": {"direction": None}}) is None
    flag = {"direction": "failed", "suspected": screen.SUSPECTED["failed"],
            "why": "8% of its positives on the image's edge"}
    assert screen.note({"screen": flag}) == ("panel screen: the stain itself may have failed "
                                             "(8% of its positives on the image's edge)")
