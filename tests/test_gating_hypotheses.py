"""The candidates engine (`SessionOptions.engine = "candidates"`).

- the evidence: per-interval own-stain shares made monotone, candidates
  scored by the cells they would get wrong, a leader decisive only when the
  pooled cells between it and a rival say so;
- the controller: a survey first, then looks between the leader and an
  unbeaten rival, never a cell twice, and review with a reason when the
  looks run out, the sentinels fail or the cells cannot be read;
- the panel: cells from the planned intervals, sentinels below every
  candidate, shuffled and numbered, and nothing in the packet that says
  where any gate is;
- a session: every marker that needs a look is decided by panels, written,
  and with a truthful reader lands on the truth's side of the candidates.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from plexora.agent import AgentSession, invoke, jobs, registry
from plexora.plugins.gating.server.autogate.hypotheses import controller, evidence
from tests.autogate_fixtures import FakeData, make_gating_project

IDENTITY = float


def _obs(values, labels, valid=True):
    return {"valid": valid, "cells": [{"value": v, "label": lab}
                                      for v, lab in zip(values, labels)]}


# -- evidence ------------------------------------------------------------------------------


def test_the_wilson_interval_narrows_with_cells_and_stays_in_bounds():
    lo, hi = evidence.wilson(6, 10)
    assert 0.0 <= lo < 0.6 < hi <= 1.0
    lo2, hi2 = evidence.wilson(60, 100)
    assert hi2 - lo2 < hi - lo
    assert evidence.wilson(0, 0) == (0.0, 1.0)


def test_shares_are_made_non_decreasing_by_value():
    fitted = evidence.monotone([0.2, 0.6, 0.4, 0.9], [5, 5, 5, 5])
    assert fitted == sorted(fitted)
    assert fitted[1] == fitted[2] == pytest.approx(0.5)
    assert evidence.monotone([0.3, 0.0, 0.8], [4, 0, 4])[1] is None


def test_the_leader_is_the_candidate_with_fewest_cells_wrong():
    bounds = [1.0, 2.0, 3.0, 4.0]          # intervals (1,2], (2,3], (3,4]
    n_cells = [100, 100, 100]
    values = [1.5] * 10 + [2.5] * 10 + [3.5] * 10
    labels = (["not_own_stain"] * 10 + ["not_own_stain"] * 9 + ["own_stain"]
              + ["own_stain"] * 10)
    s = evidence.support(bounds, n_cells, [_obs(values, labels)], prior=0,
                         to_fit=IDENTITY, tolerance=0.2)
    assert s["low"] == 3.0
    beaten = {r["low"]: r["decisive"] for r in s["rivals"]}
    assert beaten[1.0] and beaten[2.0] and beaten[4.0]
    assert s["resolved"]


def test_a_rival_is_not_beaten_on_a_handful_of_cells():
    bounds = [1.0, 2.0, 3.0]
    s = evidence.support(bounds, [100, 100], [_obs([1.5, 1.5, 2.5, 2.5],
                                                   ["not_own_stain", "own_stain",
                                                    "own_stain", "own_stain"])],
                         prior=1, to_fit=IDENTITY, tolerance=0.2)
    assert not s["resolved"] and s["undecided"]


def test_a_rival_within_the_tolerance_need_not_be_beaten():
    bounds = [1.0, 1.1, 3.0]
    values = [1.05] * 3 + [2.0] * 20
    labels = ["own_stain", "not_own_stain", "own_stain"] + ["own_stain"] * 20
    s = evidence.support(bounds, [50, 500], [_obs(values, labels)], prior=0,
                         to_fit=IDENTITY, tolerance=0.2)
    assert s["low"] in (1.0, 1.1)
    assert all(r["low"] == 3.0 for r in s["rivals"]) and s["resolved"]


def test_unread_intervals_favour_no_candidate_and_ties_go_to_the_start():
    bounds = [1.0, 2.0, 3.0]
    s = evidence.support(bounds, [100, 100], [_obs([], [])], prior=2,
                         to_fit=IDENTITY, tolerance=0.2)
    assert s["low"] == 3.0 and s["labelled"] == 0


def test_a_close_rival_may_stay_undecided_but_a_far_one_must_be_beaten():
    bounds = [1.0, 1.25, 2.0]
    values = [1.1] * 4 + [1.5] * 12
    labels = ["own_stain", "not_own_stain", "own_stain", "not_own_stain"] + ["own_stain"] * 12
    s = evidence.support(bounds, [100, 300], [_obs(values, labels)], prior=0,
                         to_fit=IDENTITY, tolerance=0.2, resolve_within=0.3)
    assert s["low"] == 1.0
    near = [r for r in s["rivals"] if r["low"] == 1.25][0]
    assert not near["decisive"] and s["resolved"] and not s["blocking"]


def test_candidates_a_few_hundredths_apart_are_merged_keeping_the_estimate():
    from plexora.plugins.gating.server.autogate.hypotheses import candidates

    points = [{"low": 1.0, "sources": ["edge:low"]}, {"low": 1.03, "sources": ["kde"]},
              {"low": 1.05, "sources": ["up:0.5sd"]}, {"low": 1.4, "sources": ["gmm"]}]
    kept = candidates.thin(points, IDENTITY, 0.1)
    assert [p["low"] for p in kept] == [1.03, 1.4]


# -- controller ----------------------------------------------------------------------------


def _state(lows=(1.0, 2.0, 3.0, 4.0, 5.0), n_positive=(1000, 800, 600, 400, 200),
           window=(1, 3), prior=2):
    return {"points": [{"low": lo, "n_positive": n, "id": f"p{i}", "sources": ["gmm"]}
                       for i, (lo, n) in enumerate(zip(lows, n_positive))],
            "window": list(window), "prior": prior, "observations": []}


PARAMS = {"panel_cells": 20, "sentinels": 4, "sentinel_misses": 2, "looks_max": 3,
          "invalid_looks": 2, "tolerance": 0.2, "resolve_within": 0.2, "min_gap": 0.0,
          "min_labelled": 10, "max_other_share": 0.5}


def test_the_first_look_surveys_every_disputed_interval():
    state = _state()
    plan = controller.next_action(state, IDENTITY, PARAMS)
    assert plan["kind"] == "survey"
    assert [iv["interval"] for iv in plan["intervals"]] == [0, 1]
    assert sum(iv["n"] for iv in plan["intervals"]) == PARAMS["panel_cells"]


def test_the_survey_gives_every_interval_an_equal_share():
    # Neither the crowded background nor a long bright tail takes the look.
    state = _state(lows=(1.0, 1.1, 2.1, 9.0), n_positive=(10_000, 500, 100, 10),
                   window=(0, 3), prior=1)
    plan = controller.next_action(state, IDENTITY, PARAMS)
    n = [iv["n"] for iv in plan["intervals"]]
    assert len(n) == 3 and max(n) - min(n) <= 1


def test_a_leader_at_the_edge_of_the_range_is_not_resolved_while_points_lie_beyond():
    state = _state(window=(1, 3))
    state["observations"].append(_obs([2.5] * 10 + [3.5] * 10, ["not_own_stain"] * 20))
    status, s = controller.decide(state, IDENTITY, PARAMS)
    assert s["resolved"] and status is None
    assert controller.next_action(state, IDENTITY, PARAMS) == {"kind": "extend", "side": "up"}


def test_a_rival_that_changes_almost_no_cell_never_blocks():
    bounds = [1.0, 1.5, 2.0]
    s = evidence.support(bounds, [5, 300], [_obs([1.8] * 12, ["own_stain"] * 12)], prior=0,
                         to_fit=IDENTITY, tolerance=0.2, resolve_within=0.3, min_between=20)
    rival = [r for r in s["rivals"] if r["low"] == 1.5][0]
    assert rival["n_between"] == 5 and not rival["decisive"] and s["resolved"]


def test_allocation_never_asks_for_more_cells_than_an_interval_has():
    picks = controller.allocate([1000, 4, 0], [1000, 4, 0], 20)
    assert picks[1] <= 4 and picks[2] == 0 and sum(picks) == 20


def test_a_leader_at_the_edge_of_the_range_widens_it_by_a_lattice_point():
    state = _state()
    state["observations"].append(_obs([2.5] * 10 + [3.5] * 10, ["own_stain"] * 20))
    plan = controller.next_action(state, IDENTITY, PARAMS)
    assert plan == {"kind": "extend", "side": "down"}
    controller.extend(state, "down")
    assert state["window"] == [0, 3]


def test_the_next_look_is_between_the_leader_and_an_unbeaten_rival():
    state = _state(window=(0, 4), prior=2)
    values = [1.5, 1.5, 2.5, 2.5, 3.5, 3.5, 4.5, 4.5]
    labels = ["not_own_stain", "not_own_stain", "not_own_stain", "own_stain",
              "own_stain", "own_stain", "own_stain", "own_stain"]
    state["observations"].append(_obs(values, labels))
    plan = controller.next_action(state, IDENTITY, PARAMS)
    assert plan["kind"] == "refine"
    leader = controller.support(state, IDENTITY, PARAMS)["low"]
    for iv in plan["intervals"]:
        assert min(leader, plan["rival"]) <= iv["from"] < iv["to"] <= max(leader, plan["rival"])


def test_no_cell_is_shown_twice_and_a_spent_dispute_ends_the_looks():
    state = _state(lows=(1.0, 2.0, 3.0), n_positive=(30, 20, 10), window=(0, 2), prior=1)
    cells = [{"value": 1.5, "label": "own_stain"}] * 10 + \
        [{"value": 2.5, "label": "own_stain"}] * 10
    state["observations"].append({"valid": True, "cells": cells})
    # The leader is the lowest candidate; every cell of the range was shown,
    # so no novel look can test the rivals again.
    assert controller.shown(state) == [10, 10]
    status, _s = controller.decide(state, IDENTITY, PARAMS)
    if status is None:
        assert controller.next_action(state, IDENTITY, PARAMS) is None


def test_running_out_of_looks_is_review_never_resolved():
    state = _state(window=(0, 4))
    for _ in range(3):
        state["observations"].append(_obs([2.5, 2.5, 3.5], ["own_stain", "not_own_stain",
                                                            "own_stain"]))
    status, s = controller.decide(state, IDENTITY, PARAMS)
    assert status == "budget_exhausted" and not s["resolved"]
    assert controller.decide(state, IDENTITY, PARAMS, continuous=True)[0] == \
        "no_identifiable_boundary"


def test_a_member_the_reads_resolve_on_leads_before_the_one_nearest_the_start():
    from plexora.plugins.gating.server.autogate import hypotheses

    # LSP23402 CD45: P 0.80 on 7.35, 0.11 on 6.92 nearer the start (7.06);
    # led at 6.92, it ran out of looks there and closed for review.
    p = [0.0025, 0.0075, 0.0025, 0.0225, 0.1125, 0.01, 0.0175, 0.795, 0.0225, 0.0075, 0.0]
    fits = [6.27, 6.4, 6.52, 6.73, 6.92, 7.06, 7.17, 7.35, 7.74, 7.96, 8.45]
    same = np.array([[1.0 if abs(a - b) <= 0.2 + 1e-9 else 0.0 for b in fits] for a in fits])
    nearest, _ = evidence.plateau_leader(p, fits, 5, None, 0.1)
    resolving, plateau = evidence.plateau_leader(p, fits, 5, None, 0.1, same=same, rho=0.8)
    assert set(plateau) == {4, 7} and fits[nearest] == 6.92 and fits[resolving] == 7.35
    assert hypotheses.PARAMS["leader"] == "resolving"
    assert hypotheses.V5_RULES["leader"] == "prior"


def test_a_reader_that_calls_clear_negatives_stained_twice_is_not_trusted():
    state = _state()
    state["observations"] += [_obs([2.5], ["own_stain"], valid=False)] * 2
    assert controller.decide(state, IDENTITY, PARAMS)[0] == "readers_unreliable"


def test_cells_nobody_could_read_close_the_marker_as_unreadable():
    state = _state()
    state["observations"].append(_obs([2.5] * 12, ["uncertain"] * 9 + ["own_stain"] * 3))
    assert controller.decide(state, IDENTITY, PARAMS)[0] == "unreadable"


# -- the panel's cells -------------------------------------------------------------------


def test_a_panel_draws_unshown_cells_from_its_intervals_and_sentinels_below():
    from plexora.plugins.gating.server.autogate.hypotheses import panel

    rng = np.random.default_rng(0)
    values = np.expm1(np.concatenate([rng.normal(1.0, 0.2, 4000), rng.normal(3.0, 0.3, 1000)]))
    ds = FakeData({"M": values})
    lows = [float(np.expm1(1.6)), float(np.expm1(2.2)), float(np.expm1(2.8))]
    intervals = [{"from": lows[0], "to": lows[1], "n": 6}, {"from": lows[1], "to": lows[2],
                                                            "n": 6}]
    first = panel.panel_cells(ds, "M", intervals, n_sentinels=4, sentinel_below=lows[0],
                              seed=1)
    assert len(first["cells"]) == 12 and len(first["sentinels"]) == 4
    for cell in first["cells"]:
        iv = intervals[cell["interval"]]
        assert iv["from"] < cell["value"] <= iv["to"] + 1e-3
    below = sorted(v for v in values if v <= lows[0])
    assert all(s["value"] <= below[len(below) // 2] + 1e-3 for s in first["sentinels"])
    shown = [c["cell_id"] for c in first["cells"]]
    again = panel.panel_cells(ds, "M", intervals, exclude=shown, n_sentinels=0, seed=2)
    assert not set(shown) & {c["cell_id"] for c in again["cells"]}
    arranged = panel.arrange(first["cells"], first["sentinels"], seed=3)
    assert [c["caption"] for c in arranged] == [str(i + 1) for i in range(16)]
    assert [c["cell_id"] for c in arranged] != [c["cell_id"] for c in
                                               first["cells"] + first["sentinels"]]


# -- a session ------------------------------------------------------------------------------


HARD = ("CD3", "CD8", "CD20", "CD4", "FOXP3")


def _no_numbers_about_gates(packet):
    text = json.dumps({k: packet.get(k) for k in ("question", "evidence", "allowed")})
    for word in ("candidate", "current", "\"value\"", "gate\"", "\"low\"", "leader"):
        assert word not in text, word


def test_v2_is_the_default_engine_and_the_first_names_still_work(tmp_path):
    """v2 (first called candidates) is the default; classic and candidates
    name v1 and v2 wherever an engine is given; a stored session keeps its
    engine, and one stored before the engine option ran v1."""
    from types import SimpleNamespace

    from plexora.agent.sessions.store import SessionStore
    from plexora.plugins.gating.capabilities_session import SessionOptions
    from plexora.plugins.gating.server.autogate import schemas
    from plexora.plugins.gating.server.autogate.engine import Engine

    assert SessionOptions().engine == "v6" == schemas.DEFAULT_ENGINE    # v5 plus the panel screen
    assert SessionOptions(engine="classic").engine == "v1"
    assert SessionOptions(engine="candidates").engine == "v3"
    assert SessionOptions(engine="v2").engine == "v3"
    assert SessionOptions(scope="dataset", dataset="d").engine == "v6"
    assert SessionOptions(engine="v1").model_dump(mode="json")["engine"] == "v1"
    assert SessionOptions(engine="v5").engine == "v5"
    with pytest.raises(Exception):
        SessionOptions(engine="v7")
    st = SessionStore("gating", root=tmp_path)
    for sid, options, expected in (("s_old", {}, "v1"), ("s_classic", {"engine": "classic"}, "v1"),
                                   ("s_cand", {"engine": "candidates"}, "v3"),
                                   ("s_v2", {"engine": "v2"}, "v3")):
        st.create({"session_id": sid, "options": options, "units": {}})
        engine = Engine(SimpleNamespace(), sid, st=st)
        assert engine.options["engine"] == expected, sid


def test_each_engine_has_the_contrast_check_and_reader_it_was_measured_with(tmp_path):
    """Left out, the contrast check is off with v2 (its campaign ran so) and
    vision with v1; a check that is named stands; a session stored before
    the option completes as v1 did. v2's cell panels are read by the task
    that chooses between thresholds, and its first worker is that task's."""
    from types import SimpleNamespace

    from plexora.agent.sessions.store import SessionStore
    from plexora.ai import tasks
    from plexora.plugins.gating.capabilities_session import SessionOptions, option_defaults
    from plexora.plugins.gating.server.autogate.engine import Engine

    assert SessionOptions().display_check == "off"
    assert SessionOptions(engine="candidates").display_check == "off"
    assert SessionOptions(engine="v1").display_check == "vision"
    assert SessionOptions(engine="classic").display_check == "vision"
    assert SessionOptions(engine="v3", display_check="vision").display_check == "vision"
    assert SessionOptions(scope="dataset", dataset="d").display_check == "off"
    assert SessionOptions(engine="v1", display_check="rule").display_check == "rule"
    assert option_defaults()["display_check"] == "off"
    st = SessionStore("gating", root=tmp_path)
    st.create({"session_id": "s_old", "options": {}, "units": {}})
    assert Engine(SimpleNamespace(), "s_old", st=st).options["display_check"] == "vision"

    assert tasks.task_for("gating", "cell_panel") == "gating.threshold_evaluation"
    assert tasks.task_for("gating", "t4_candidates") == "gating.threshold_evaluation"
    assert tasks.task_for("gating", "t2_confirm") == "gating.image_inspection"
    # Basic QC on an image with no QC: on with v2, off with v1, as named when named.
    assert SessionOptions().basic_qc is True and SessionOptions(engine="v1").basic_qc is False
    assert SessionOptions(engine="v3", basic_qc=False).basic_qc is False
    assert SessionOptions(engine="v4").basic_qc is True
    assert Engine(SimpleNamespace(), "s_old", st=st).options["basic_qc"] is False


@pytest.mark.pro
def test_v2_runs_basic_qc_on_an_image_without_qc_and_v1_warns_instead(tmp_path):
    """No model call: QC's model-free checks run in the bulk pass, before the
    image is calibrated, and what they are sure of is left out of every fit,
    window and panel; v1 keeps its warning."""
    from plexora.agent import jobs
    from plexora.ai.qc_scenes import cyclic_scene
    from plexora.plugins.gating.server.autogate import engine as engines
    from tests.qc_fixtures import make_qc_project
    from tests.test_gating_session import ok

    registry.discover(["gating", "qc", "roi"])
    for name in ("cyc", "cyc1"):
        make_qc_project(tmp_path, name, scene=cyclic_scene, grid=48,
                        artifacts=("cycle_debris",))
    session = AgentSession()
    started = ok(invoke(session, "gating_session_start", {
        "scope": "project", "project": "cyc", "markers": ["M2a"], "mode": "propose"}))
    assert "basic_qc" in started and "qc_warning" not in started
    assert "nobody reviews it" in started["basic_qc"]["message"]
    jobs.drain(600)
    record = engines.store().load(started["session_id"])
    done = record["basic_qc"]["cyc"]
    assert done["status"] == "done" and done["regions"]["fold"] == 1, done
    assert record["qc_exclusion"]["cyc"]["origin"] == "basic"
    assert record["qc_exclusion"]["cyc"]["n_left_out"] > 0 and not record["qc_missing"]

    v1 = ok(invoke(session, "gating_session_start", {
        "scope": "project", "project": "cyc1", "markers": ["M2a"], "mode": "propose",
        "engine": "v1"}))
    assert "qc_warning" in v1 and "basic_qc" not in v1
    jobs.drain(600)
    assert not engines.store().load(v1["session_id"]).get("basic_qc")


@pytest.mark.pro
def test_the_candidates_engine_decides_markers_by_blind_panels(tmp_path):
    from plexora.plugins.gating.server.autogate import engine as engines
    from tests.test_gating_session import Oracle, ok

    registry.discover(["gating"])
    info = make_gating_project(tmp_path, grid=32, size=1280, markers=HARD)
    session = AgentSession()
    started = ok(invoke(session, "gating_session_start", {
        "scope": "project", "project": "gsynth", "markers": list(HARD),
        "engine": "v2"}))
    jobs.drain(120)
    sid = started["session_id"]
    oracle = Oracle(info)
    index = {c["id"]: i for i, c in enumerate(info["cells"])}
    panels = []
    result = ok(invoke(session, "gating_next", {"session_id": sid, "wait_s": 20}))
    for _ in range(120):
        if result["state"] != "decision":
            break
        packet = result["packet"]
        if packet["kind"] == "cell_panel":
            panels.append(packet)
            _no_numbers_about_gates(packet)
            assert packet["allowed"]["cells"] == [str(i + 1) for i in
                                                  range(len(packet["allowed"]["cells"]))]
            stored, _ = engines.store().read_packet(sid, packet["packet_id"])
            marker = packet["units"][0]["marker"]
            truth = oracle.truth[marker]
            reply = {"kind": "cell_panel", "cells": {
                c["number"]: ("own_stain" if truth[index[c["cell_id"]]] else "not_own_stain")
                for c in stored["_panel"]["cells"]}}
        else:
            assert packet["kind"] not in ("t2_confirm", "t3_biological", "t4_candidates"), \
                packet["kind"]
            reply = oracle.answer(packet)
        answered = ok(invoke(session, "gating_answer", {
            "session_id": sid, "packet_id": packet["packet_id"], "answer": reply}))
        if packet["kind"] == "cell_panel" and answered["outcome"]["state"] == "awaiting_panel":
            # Still looking: the reader is told nothing about where a gate is.
            assert set(answered["outcome"]) == {"unit", "state", "look"}
        result = answered["next"]
    assert result["state"] in ("decided", "done"), result
    assert panels, "no marker was decided by a panel"
    status = ok(invoke(session, "gating_session_status", {"detail": "full", "session_id": sid}))
    record = engines.store().load(sid)
    for unit in record["units"].values():
        assert unit["state"] in ("accepted", "accepted_low_confidence",
                                 "manual_review_recommended", "not_binary",
                                 "no_positive_population", "technically_failed",
                                 "insufficient_information"), unit["state"]
        assert unit.get("final") is not None or unit["state"] in (
            "no_positive_population", "technically_failed")
        hyp = unit.get("hypotheses")
        if not hyp or hyp.get("status") in (None, "no_candidates"):
            continue
        assert len(hyp["observations"]) <= hyp["params"]["looks_max"]
        if hyp["status"] == "resolved":
            # A truthful reader: the chosen candidate gets few more cells
            # wrong than the best any single threshold could.
            n = len(oracle.values[unit["marker"]])
            assert oracle.excess(unit["marker"], unit["final"]) <= 0.05 * n, unit["marker"]
    assert {u["marker"] for u in status["units"]} == set(HARD)


@pytest.mark.pro
def test_a_panel_gates_review_names_the_partners_its_looks_drew(tmp_path):
    from plexora.plugins.gating.server import provenance
    from plexora.plugins.gating.server.autogate import engine as engines
    from tests.test_gating_session import Oracle, ok

    registry.discover(["gating"])
    markers = ("CD3", "CD8", "CD4")
    info = make_gating_project(tmp_path, grid=24, size=960, markers=markers)
    session = AgentSession()
    started = ok(invoke(session, "gating_session_start", {
        "scope": "project", "project": "gsynth", "markers": list(markers),
        "engine": "v2", "tiles": True}))
    jobs.drain(120)
    sid = started["session_id"]
    oracle = Oracle(info)
    index = {c["id"]: i for i, c in enumerate(info["cells"])}
    result = ok(invoke(session, "gating_next", {"session_id": sid, "wait_s": 20}))
    for _ in range(120):
        if result["state"] != "decision":
            break
        packet = result["packet"]
        if packet["kind"] == "cell_panel":
            stored, _ = engines.store().read_packet(sid, packet["packet_id"])
            truth = oracle.truth[packet["units"][0]["marker"]]
            reply = {"kind": "cell_panel", "cells": {
                c["number"]: ("own_stain" if truth[index[c["cell_id"]]] else "not_own_stain")
                for c in stored["_panel"]["cells"]}}
        else:
            reply = oracle.answer(packet)
        result = ok(invoke(session, "gating_answer", {
            "session_id": sid, "packet_id": packet["packet_id"], "answer": reply}))["next"]
    assert result["state"] in ("decided", "done"), result
    record = engines.store().load(sid)
    rows = provenance.read("gsynth")
    panelled = 0
    for unit in record["units"].values():
        hyp = unit.get("hypotheses") or {}
        if not hyp.get("observations"):
            continue
        panelled += 1
        drawn = [e for e in unit.get("partners_drawn") or [] if e["kind"] == "cell_panel"]
        assert len(drawn) >= len(hyp["observations"]), unit["marker"]
        review = ((rows.get(unit["marker"]) or {}).get("detail") or {}).get("review")
        assert review and review["version"] == 1, unit["marker"]
        tiled = {t["marker"] for e in drawn for t in e["tiles"]} \
            | {(e.get("plot") or {}).get("marker") for e in drawn}
        for s in review["supporting"]:
            if {"tile_expected", "tile_not_expected", "plot"} & set(s["roles"]):
                assert s["marker"] in tiled
        # A resolved gate that fails its own checks is written for review, and
        # its notes say so first (Engine.finalize, explain._notes).
        if hyp.get("status") == "resolved" and not review["needs_review"]:
            assert review["notes"].startswith("Decided by"), review["notes"]
        if review["needs_review"]:
            assert review["notes"].startswith("Written for review"), review["notes"]
        if unit["state"] == "manual_review_recommended":
            assert review["needs_review"] and review["uncertainty"]
    assert panelled


# -- calibration ------------------------------------------------------------------------------


def test_a_calibration_fits_and_predicts_within_zero_and_one():
    from plexora.plugins.gating.server.autogate.hypotheses import calibration

    rng = np.random.default_rng(0)
    rows, outcomes = [], []
    for _ in range(200):
        margin = float(rng.uniform(-0.3, 0.5))
        rows.append({"margin": margin, "spread": float(rng.uniform(0, 1)),
                     "labelled": float(rng.integers(10, 60)),
                     "other_share": float(rng.uniform(0, 0.4)), "looks": float(rng.integers(1, 4))})
        outcomes.append(int(rng.random() < 0.2 + 0.7 * (margin > 0.1)))
    table = calibration.fit(rows, outcomes,
                            features=("margin", "spread", "labelled", "other_share", "looks"))
    assert table["features"][0] == "margin"
    clear = calibration.predict(table, {**rows[0], "margin": 0.45})
    blocked = calibration.predict(table, {**rows[0], "margin": -0.25})
    assert 0.0 < blocked < clear < 1.0
    bins = calibration.reliability(table, rows, outcomes)
    assert sum(b["n"] for b in bins) == len(rows)
    assert calibration.level(0.85) == "high" and calibration.level(0.1) == "low"


def test_without_a_table_confidence_is_the_uncalibrated_rule(monkeypatch, tmp_path):
    from plexora.plugins.gating.server.autogate import hypotheses
    from plexora.plugins.gating.server.autogate.hypotheses import calibration

    monkeypatch.setattr(calibration, "TABLE_PATH", tmp_path / "none.json")
    unit = {"hypotheses": {"status": "resolved", "spread": 0.1, "params": dict(PARAMS),
                           "support": {"rivals": [{"ci": [0.7, 0.95], "low": 3.0,
                                                   "distance": 1.0}]}}}
    assert hypotheses.confidence(unit) == "high"
    assert hypotheses.provenance(unit)["confidence"] == "uncalibrated"


# -- the classifier as a two-way check -----------------------------------------------------


def _check_engine(ds, mode="check"):
    from types import SimpleNamespace

    return SimpleNamespace(options={"classifier": mode, "purpose": "gating", "seed": 0},
                           id="gs_test", call=SimpleNamespace(
                               session=SimpleNamespace(data=lambda _p: ds)),
                           log=lambda **_k: None)


def test_a_classifier_check_shows_both_sides_and_at_most_half_the_panel(monkeypatch):
    from plexora.plugins.gating.server.autogate.hypotheses import classifier_check
    from plexora.plugins.gating.server.classifier import features, runs

    rng = np.random.default_rng(1)
    values = np.expm1(rng.uniform(1.0, 3.0, 6000))
    ds = FakeData({"M": values})
    log_v = np.log1p(values)
    leader = float(np.expm1(2.0))
    # The classifier disagrees with the leader on most cells of the outer
    # intervals, both ways, and agrees beside the leader: its picks fall
    # outside the two intervals the blind cells come from.
    raw = np.where(log_v > 2.0, 1, 0)
    outer = ((log_v > 1.2) & (log_v <= 1.6)) | ((log_v > 2.4) & (log_v <= 2.8))
    flip = outer & (rng.random(values.size) < 0.8)
    raw = np.where(flip, 1 - raw, raw)
    monkeypatch.setattr(features, "pixels_ready", lambda _ds, _m: (True, None))
    monkeypatch.setattr(runs, "session_run", lambda *_a, **_k: {
        "record": {"status": "ready", "snr": {"grade": "ok"}},
        "arrays": {"gate_calls": np.zeros(values.size, dtype=np.int8), "raw_calls": raw}})
    bounds = [float(np.expm1(x)) for x in (1.2, 1.6, 2.0, 2.4, 2.8)]
    n_pos = [int((values > b).sum()) for b in bounds]
    state = {"points": [{"low": b, "n_positive": n, "id": f"p{i}", "sources": ["gmm"]}
                        for i, (b, n) in enumerate(zip(bounds, n_pos))],
             "window": [0, 4], "leader": leader, "params": dict(PARAMS), "observations": []}
    unit = {"project": "fake", "marker": "M", "high": None}
    # Without a label-set score on record the check is exploratory: counted,
    # kept, no look.
    monkeypatch.setattr(classifier_check, "trust_records", lambda *_a: [])
    assert classifier_check.plan(_check_engine(ds), unit, dict(state), []) is None
    explored = dict(state)
    classifier_check.plan(_check_engine(ds), unit, explored, [])
    assert explored["classifier"]["status"] == "exploratory"
    assert explored["classifier"]["counts"]["below"]["flagged"] > 0
    monkeypatch.setattr(classifier_check, "trust_records", lambda *_a: [
        {"project": "another", "marker": "m", "n": 80, "classifier": 0.80, "gate": 0.70}])
    plan = classifier_check.plan(_check_engine(ds), unit, state, [])
    assert plan is not None and state["classifier"]["trusted_on"]["project"] == "another"
    # Its additions below the leader are flagged for the note, nothing more.
    assert state["classifier"]["low_trust"]["side"] == "below"
    assert state["classifier"]["low_trust"]["picked"] >= 1
    chosen = np.isin(np.arange(1, values.size + 1), plan["ids"])
    assert (log_v[chosen] <= 2.0).any() and (log_v[chosen] > 2.0).any()
    picked = int((chosen & outer).sum())
    blind = int((chosen & ~outer).sum())
    assert picked <= PARAMS["panel_cells"] * classifier_check.FLAGGED_SHARE + 1
    assert blind >= PARAMS["panel_cells"] * (1 - classifier_check.FLAGGED_SHARE) - 1
    assert plan["intervals"] == [] and len(plan["ids"]) <= PARAMS["panel_cells"]
    # Every chosen cell carries the classifier's call, and every interval of
    # the range its cells by call, for the post-stratified evidence.
    assert set(state["classifier"]["calls"]) >= {str(i) for i in plan["ids"]}
    assert len(state["classifier"]["strata"]) == len(bounds) - 1
    # Once per marker, and never without `check`.
    assert classifier_check.plan(_check_engine(ds), unit, state, []) is None
    assert classifier_check.plan(_check_engine(ds, "layer"), unit,
                                 {**state, "classifier": None}, []) is None


def test_a_record_from_the_same_image_or_a_narrow_win_does_not_trust_the_classifier():
    from plexora.plugins.gating.server.autogate.hypotheses import classifier_check

    same = [{"project": "img", "marker": "CD3e", "n": 200, "classifier": 0.9, "gate": 0.6}]
    narrow = [{"project": "other", "marker": "CD3e", "n": 200, "classifier": 0.71,
               "gate": 0.70}]
    few = [{"project": "other", "marker": "CD3e", "n": 20, "classifier": 0.9, "gate": 0.6}]
    good = [{"project": "other", "marker": "cd3e", "n": 200, "classifier": 0.8, "gate": 0.7}]
    for records in (same, narrow, few):
        assert classifier_check.trusted("CD3e", "img", records) is None
    assert classifier_check.trusted("CD3e", "img", good) is good[0]


def test_an_enriched_pick_is_read_per_classifier_call_not_as_the_interval():
    # 1000 cells: 100 the classifier calls positive, 900 negative. Its picks
    # (positive calls, all stained) and blind picks (negative, unstained):
    # pooled they say one half; weighted by the strata, one tenth.
    cells = ([{"cell_id": i, "value": 1.5, "label": "own_stain"} for i in range(10)]
             + [{"cell_id": 100 + i, "value": 1.5, "label": "not_own_stain"} for i in range(10)])
    calls = {**{str(i): 1 for i in range(10)}, **{str(100 + i): 0 for i in range(10)}}
    table = evidence.counts([1.0, 2.0], [{"cells": cells}], calls)
    plain, _n = evidence.estimate(table[0])
    share, n_eff = evidence.estimate(table[0], {"1": 100, "0": 900})
    assert plain == pytest.approx(0.5) and share == pytest.approx(0.1)
    assert 0 < n_eff < 20


def test_a_classifier_with_a_low_signal_grade_is_not_consulted(monkeypatch):
    from plexora.plugins.gating.server.autogate.hypotheses import classifier_check
    from plexora.plugins.gating.server.classifier import features, runs

    ds = FakeData({"M": np.expm1(np.linspace(1, 3, 500))})
    monkeypatch.setattr(features, "pixels_ready", lambda _ds, _m: (True, None))
    monkeypatch.setattr(runs, "session_run", lambda *_a, **_k: {
        "record": {"status": "ready", "snr": {"grade": "low"}}, "arrays": {}})
    state = {"points": [], "window": [0, 0], "leader": 1.0, "params": dict(PARAMS),
             "observations": []}
    assert classifier_check.plan(_check_engine(ds), {"project": "f", "marker": "M"},
                                 state, []) is None
    assert state["classifier"] == {"status": "untrusted", "grade": "low"}


# -- the evidence weighted by the cells each interval holds ---------------------------------


def test_the_cells_between_two_candidates_are_weighed_by_interval_not_by_reads():
    # A survey reads 20 cells from each interval: pooled as read, a sliver of
    # 40 stained cells would outvote 1000 mostly unstained ones.
    obs = _obs([1.5] * 20 + [2.5] * 20, ["own_stain"] * 9 + ["not_own_stain"] * 11
               + ["own_stain"] * 20)
    table = evidence.counts([1.0, 2.0, 3.0], [obs])
    share, n_eff = evidence.between(table, [1000, 40], 0, 2)
    assert share == pytest.approx((1000 * 0.45 + 40 * 1.0) / 1040)
    assert n_eff < 40
    low, _high = evidence.wilson(share * n_eff, n_eff)
    assert low < 0.5
    pooled_low, _ = evidence.wilson(29, 40)
    assert pooled_low > 0.5


def test_a_rival_that_would_remove_a_rare_population_blocks():
    # 15 positives above the leader's interval: fewer than `min_between`, but
    # all of the population whose existence the rival disputes.
    bounds = [1.0, 2.0, 3.0]
    obs = _obs([1.5] * 10, ["not_own_stain"] * 10)
    plain = evidence.support(bounds, [500, 12], [obs], prior=1, to_fit=IDENTITY,
                             tolerance=0.2, resolve_within=0.3, min_between=20, n_above=3)
    rare = evidence.support(bounds, [500, 12], [obs], prior=1, to_fit=IDENTITY,
                            tolerance=0.2, resolve_within=0.3, min_between=20,
                            min_between_share=0.25, n_above=3)
    assert plain["leader"] == rare["leader"] == 1
    assert plain["resolved"] and not rare["resolved"]
    assert [r["low"] for r in rare["blocking"]] == [3.0]


# -- rare markers --------------------------------------------------------------------------


def _rare_state():
    state = _state(lows=(1.0, 2.0, 3.0), n_positive=(2000, 40, 10), window=(0, 2), prior=1)
    state.update(rare={"fraction_at_start": 0.004, "class": "long_tail"}, top=5.0)
    return state


def test_a_rare_marker_reads_its_own_cells_before_its_gate_resolves():
    state = _rare_state()
    params = dict(PARAMS, min_between=20, min_between_share=0.25, resolve_within=0.3)
    # The survey reads everything below 3 unstained: the leader is the top
    # candidate, whose 10 positives lie above the range and were never shown.
    state["observations"].append(_obs([1.5] * 10 + [2.5] * 10, ["not_own_stain"] * 20))
    status, s = controller.decide(state, IDENTITY, params)
    assert s["leader"] == 2 and s["resolved"] and status is None
    plan = controller.next_action(state, IDENTITY, params)
    assert plan["kind"] == "tail"
    assert plan["intervals"] == [{"interval": None, "from": 3.0, "to": 5.0, "n": 10}]
    stained = dict(state, observations=state["observations"]
                   + [_obs([3.5] * 10, ["own_stain"] * 10)])
    assert controller.decide(stained, IDENTITY, params)[0] == "resolved"
    unstained = dict(state, observations=state["observations"]
                     + [_obs([3.5] * 10, ["not_own_stain"] * 10)])
    assert controller.decide(unstained, IDENTITY, params)[0] == "positives_not_confirmed"
    # Not rare: the same evidence resolves at once.
    assert controller.decide(dict(state, rare=None), IDENTITY, params)[0] == "resolved"


def test_a_marker_that_is_not_rare_resolves_without_a_tail_look():
    state = _rare_state()
    state["rare"] = None
    params = dict(PARAMS, min_between=20, min_between_share=0.25, resolve_within=0.3)
    state["observations"].append(_obs([1.5] * 10 + [2.5] * 10, ["not_own_stain"] * 10
                                      + ["own_stain"] * 10))
    assert controller.decide(state, IDENTITY, params)[0] == "resolved"


# -- a lattice with one point --------------------------------------------------------------


def test_a_single_candidate_gets_steps_either_side_on_the_grid(monkeypatch):
    from plexora.plugins.gating.server import model
    from plexora.plugins.gating.server.autogate import hypotheses
    from plexora.plugins.gating.server.autogate import profile as profmod

    values = np.expm1(np.random.default_rng(3).normal(2.0, 0.4, 4000).clip(0.1))
    ds = FakeData({"M": values})
    monkeypatch.setattr(model, "_description", lambda _ds: {})
    col = profmod.column(ds, "M")
    only = [{"id": "gmm", "low": float(np.expm1(2.2)), "sources": ["gmm"],
             "n_positive": int((values > np.expm1(2.2)).sum())}]
    top = float(values.max())
    added = hypotheses._steps(ds, "M", col, only, None, top)
    fits = sorted(round(float(col.to_fit(p["low"])) - 2.2, 6) for p in added)
    assert fits == pytest.approx(sorted(s * k for s in hypotheses.SINGLE_STEPS
                                        for k in (-1, 1)), abs=1e-6)
    assert all(p["n_positive"] == int(col.n_positive(p["low"], top)) for p in added)


# -- the range grows where the evidence points ----------------------------------------------


GROW = dict(PARAMS, min_between=20, min_between_share=0.25, resolve_within=0.3,
            edge_step=0.25, edge_steps=2, split_width=0.4, split_share=[0.2, 0.8],
            split_reads=6, split_parts=4, unreadable_looks=2, split_order_min=2,
            split_order_p=0.05)


def test_one_look_of_uncertain_cells_does_not_close_a_marker():
    state = _state()
    crowded = _obs([2.5] * 6 + [3.5] * 14, ["not_own_stain"] * 6 + ["uncertain"] * 14)
    state["observations"].append(crowded)
    assert controller.decide(state, IDENTITY, GROW)[0] is None
    state["observations"].append(_obs([2.6] * 6 + [3.6] * 14,
                                      ["not_own_stain"] * 6 + ["uncertain"] * 14))
    assert controller.decide(state, IDENTITY, GROW)[0] == "unreadable"


def test_a_leader_on_the_lattices_top_point_steps_beyond_it():
    # Every cell shown below the top point read unstained: the gate is there
    # or above it, and the cells above were never shown.
    state = _state(lows=(1.0, 2.0, 3.0), n_positive=(1000, 600, 300), window=(0, 2), prior=1)
    state.update(n_finite=1500, grown={"up": 0, "down": 0})
    state["observations"].append(_obs([1.5] * 10 + [2.5] * 10, ["not_own_stain"] * 20))
    status, s = controller.decide(state, IDENTITY, GROW)
    assert s["leader"] == 2 and s["resolved"] and status is None
    assert controller.next_action(state, IDENTITY, GROW) == {"kind": "step", "side": "up"}
    # Once the steps are spent (or found no cells), it stands.
    state["grown"]["up"] = GROW["edge_steps"]
    assert controller.decide(state, IDENTITY, GROW)[0] == "resolved"
    # Without the new parameters the engine behaves as before.
    assert controller.decide(dict(state, grown={}), IDENTITY, PARAMS)[0] == "resolved"


def test_a_leader_on_the_top_point_with_a_rival_still_blocking_is_refined_first():
    # The cells just below the top point read partly stained: the dispute is
    # there, and a look above the lattice could not settle it. (The interval
    # is narrower than `split_width`: a wide one would be split first.)
    state = _state(lows=(1.0, 2.0, 2.35), n_positive=(1000, 600, 300), window=(0, 2), prior=1)
    state.update(n_finite=1500, grown={"up": 0, "down": 0})
    state["observations"].append(_obs([1.5] * 10 + [2.2] * 10,
                                      ["not_own_stain"] * 10 + ["own_stain"] * 4
                                      + ["not_own_stain"] * 6))
    status, s = controller.decide(state, IDENTITY, GROW)
    assert s["leader"] == 2 and not s["resolved"] and status is None
    assert controller.next_action(state, IDENTITY, GROW)["kind"] == "refine"


FLAT = dict(GROW, flat_reads={"min_looks": 2, "min_reads": 16, "floor": 0.15, "rise": 0.15})


def test_own_stain_read_alike_at_every_value_closes_at_the_start():
    # ImageLSP23362 PD-1 (2026-11-02): a quarter to a third of the cells read
    # own stain in every interval, so the fewest cells wrong was always the
    # highest candidate and the looks climbed until they ran out.
    state = _state(window=(0, 4), prior=2)
    state.update(n_finite=5000, grown={"up": 0, "down": 0})
    flat = ["own_stain", "not_own_stain", "not_own_stain"] * 2
    state["observations"].append(_obs([1.5] * 6 + [2.5] * 6 + [3.5] * 6 + [4.5] * 6,
                                      flat * 4))
    assert controller.decide(state, IDENTITY, FLAT)[0] != "flat_reads"     # one look is not
    state["observations"].append(_obs([1.6] * 6 + [2.6] * 6 + [3.6] * 6 + [4.6] * 6,
                                      flat * 4))
    status, s = controller.decide(state, IDENTITY, FLAT)
    assert status == "flat_reads" and max(f for f in s["fractions"] if f is not None) < 0.5
    # A session started without the rule decides as it did.
    assert controller.decide(state, IDENTITY, GROW)[0] != "flat_reads"
    # Reads that rise with the value are a boundary, however low they start.
    rising = ["own_stain"] + ["not_own_stain"] * 4 + ["own_stain"] * 2 + ["not_own_stain"] * 3 \
        + ["own_stain"] * 4 + ["not_own_stain"] + ["own_stain"] * 5
    state["observations"] = [_obs([1.5] * 5 + [2.5] * 5 + [3.5] * 5 + [4.5] * 5, rising),
                             _obs([1.6] * 5 + [2.6] * 5 + [3.6] * 5 + [4.6] * 5, rising)]
    assert controller.decide(state, IDENTITY, FLAT)[0] != "flat_reads"


def test_reads_unstained_below_the_top_still_step_up_under_the_flat_rule():
    # lsp11385_2 CD68 (2026-10-21): the gate lay above every cell shown.
    state = _state(lows=(1.0, 2.0, 3.0), n_positive=(1000, 600, 300), window=(0, 2), prior=1)
    state.update(n_finite=1500, grown={"up": 0, "down": 0})
    for _ in range(2):
        state["observations"].append(_obs([1.5] * 10 + [2.5] * 10, ["not_own_stain"] * 20))
    status, s = controller.decide(state, IDENTITY, FLAT)
    assert status is None and s["resolved"]
    assert controller.next_action(state, IDENTITY, FLAT) == {"kind": "step", "side": "up"}


def test_flat_reads_close_for_review_at_the_start_not_the_leader():
    from plexora.plugins.gating.server.autogate import hypotheses

    closed = {}

    class Engine:
        def close(self, unit, state, reason, proposed=None):
            closed.update(state=state, reason=reason, proposed=proposed)

    unit = {"hypotheses": {"leader": 7.47, "start": 6.88, "support": {}}}
    hypotheses.finish(Engine(), unit, "flat_reads")
    assert closed["proposed"] == 6.88 and closed["state"] == "manual_review_recommended"
    assert "does not separate" in closed["reason"]
    hypotheses.finish(Engine(), unit, "budget_exhausted")
    assert closed["proposed"] == 7.47
    assert hypotheses.PARAMS["flat_reads"] and hypotheses.V5_RULES["flat_reads"] is None


def test_a_haze_across_the_field_is_an_artifact_in_the_guide_and_the_answer():
    from plexora.plugins.gating.server.autogate import answers, packets

    assert "a haze or streaks lighting the field alike" in packets.READING_GUIDE["panel"]
    assert "a haze or streaks lighting the field alike" in \
        answers.CellPanelAnswer.model_fields["cells"].description


def test_a_wide_mixed_interval_beside_the_leader_is_split_once():
    state = _state(lows=(1.0, 2.0, 3.0, 4.0), n_positive=(1000, 800, 200, 100), window=(0, 3),
                   prior=1)
    state.update(n_finite=1200, grown={"up": 0, "down": 0}, split=[])
    # Unstained below 2, stained above 3, half and half in the 600 cells
    # between: the boundary is inside (2, 3].
    state["observations"].append(_obs([1.5] * 8 + [2.5] * 10 + [3.5] * 8,
                                      ["not_own_stain"] * 8 + ["own_stain", "not_own_stain"] * 5
                                      + ["own_stain"] * 8))
    status, s = controller.decide(state, IDENTITY, GROW)
    assert status is None
    plan = controller.next_action(state, IDENTITY, GROW)
    assert plan == {"kind": "split", "interval": 1, "from": 2.0, "to": 3.0}
    state["split"].append([2.0, 3.0])
    assert (controller.next_action(state, IDENTITY, GROW) or {}).get("kind") != "split"


def test_a_homogeneous_wide_interval_is_not_split():
    state = _state(lows=(1.0, 2.0, 3.0, 4.0), n_positive=(1000, 800, 200, 100), window=(0, 3),
                   prior=1)
    state.update(n_finite=1200, grown={"up": 0, "down": 0}, split=[])
    state["observations"].append(_obs([1.5] * 8 + [2.5] * 10 + [3.5] * 8,
                                      ["not_own_stain"] * 18 + ["own_stain"] * 8))
    s = controller.support(state, IDENTITY, GROW)
    assert not any(controller.splittable(state, s, k, IDENTITY, GROW) for k in range(3))


def test_points_joined_to_the_range_keep_its_ends_and_its_prior():
    from plexora.plugins.gating.server.autogate import hypotheses

    state = _state(lows=(1.0, 2.0, 3.0, 4.0), n_positive=(1000, 800, 200, 100), window=(1, 3),
                   prior=2)
    hypotheses._insert(state, [{"id": "split:2.5", "low": 2.5, "n_positive": 500,
                                "sources": ["split:2.5"]}])
    assert [p["low"] for p in state["points"]] == [1.0, 2.0, 2.5, 3.0, 4.0]
    assert state["window"] == [1, 4] and state["points"][state["prior"]]["low"] == 3.0
    hypotheses._insert(state, [{"id": "step:5", "low": 5.0, "n_positive": 40,
                                "sources": ["step:5"]}], side="up")
    assert state["window"] == [1, 5] and state["added_points"] == ["split:2.5", "step:5"]


def test_a_step_and_a_split_are_lattice_like_points_on_the_column(monkeypatch):
    from plexora.plugins.gating.server import model
    from plexora.plugins.gating.server.autogate import hypotheses
    from plexora.plugins.gating.server.autogate import profile as profmod

    values = np.expm1(np.random.default_rng(5).normal(2.0, 0.5, 5000).clip(0.1))
    ds = FakeData({"M": values})
    monkeypatch.setattr(model, "_description", lambda _ds: {})
    col = profmod.column(ds, "M")
    top = float(values.max())
    lows = [float(np.expm1(x)) for x in (1.6, 2.0, 2.4)]
    state = {"points": [{"id": f"p{i}", "low": lo, "sources": ["gmm"],
                         "n_positive": int(col.n_positive(lo, top))} for i, lo in enumerate(lows)],
             "window": [0, 2], "prior": 1, "top": top, "n_finite": int(col.n_finite),
             "grown": {"up": 0, "down": 0}, "split": [], "observations": [],
             "params": dict(GROW, tolerance=0.2, min_gap=0.1)}
    step = hypotheses._step(ds, "M", col, state, "up")
    assert len(step) == 1 and float(col.to_fit(step[0]["low"])) == pytest.approx(2.65, abs=1e-6)
    assert state["window"] == [0, 3] and state["grown"]["up"] == 1
    added = hypotheses._split(ds, "M", col, state, lows[0], lows[1])
    assert [round(float(col.to_fit(p["low"])), 6) for p in added] == [1.8]
    assert state["split"] == [[round(lows[0], 6), round(lows[1], 6)]]
    assert all(p["n_positive"] == int(col.n_positive(p["low"], top)) for p in step + added)


# -- an edge inside an interval shows in the order of its reads ------------------------------


def _wide(own, not_own):
    """A window whose upper interval (2, 4] is wide; reads unstained below 2,
    and `own` / `not_own` values read inside (2, 4]."""
    state = _state(lows=(1.0, 2.0, 4.0), n_positive=(1000, 800, 100), window=(0, 2), prior=1)
    state.update(n_finite=1200, grown={"up": 0, "down": 0}, split=[])
    state["observations"].append(_obs([1.5] * 8 + list(own) + list(not_own),
                                      ["not_own_stain"] * 8 + ["own_stain"] * len(own)
                                      + ["not_own_stain"] * len(not_own)))
    return state


def test_an_interval_whose_stained_reads_lie_at_its_top_is_split_though_few_are_stained():
    # 4 of 21 stained, under the mixed band, but all four above every
    # unstained read: the edge is inside the interval.
    state = _wide(own=(3.6, 3.7, 3.8, 3.9), not_own=[2.05 + 0.08 * i for i in range(17)])
    s = controller.support(state, IDENTITY, GROW)
    assert evidence.estimate(s["table"][1])[0] < GROW["split_share"][0]
    assert controller.splittable(state, s, 1, IDENTITY, GROW, mixed=False)
    assert controller.split_plan(state, s, IDENTITY, GROW, mixed=False)["interval"] == 1


def test_reads_whose_words_follow_no_order_do_not_split_an_interval():
    # The same counts, the stained reads among the unstained: a reader's
    # slips, not an edge.
    state = _wide(own=(2.3, 2.9, 3.3, 3.85), not_own=[2.05 + 0.11 * i for i in range(17)])
    s = controller.support(state, IDENTITY, GROW)
    assert not controller.splittable(state, s, 1, IDENTITY, GROW)
    own, not_own = controller.reads_in(state, 1)
    assert len(own) == 4 and len(not_own) == 17


def test_a_marker_out_of_looks_splits_on_ordered_reads_and_still_closes_at_the_finer_leader(
        monkeypatch):
    from plexora.plugins.gating.server import model
    from plexora.plugins.gating.server.autogate import hypotheses
    from plexora.plugins.gating.server.autogate import profile as profmod

    values = np.expm1(np.random.default_rng(7).normal(2.0, 0.5, 5000).clip(0.1))
    ds = FakeData({"M": values})
    monkeypatch.setattr(model, "_description", lambda _ds: {})
    col = profmod.column(ds, "M")
    top = float(values.max())
    lows = [float(np.expm1(x)) for x in (1.6, 2.0, 2.8)]
    params = dict(GROW, tolerance=0.2, min_gap=0.1)

    def state_with(own, not_own):
        fits = [1.7] * 8 + list(own) + list(not_own)
        labels = ["not_own_stain"] * 8 + ["own_stain"] * len(own) \
            + ["not_own_stain"] * len(not_own)
        return {"points": [{"id": f"p{i}", "low": lo, "sources": ["gmm"],
                            "n_positive": int(col.n_positive(lo, top))}
                           for i, lo in enumerate(lows)],
                "window": [0, 2], "prior": 1, "top": top, "n_finite": int(col.n_finite),
                "grown": {"up": 0, "down": 0}, "split": [], "params": params,
                "observations": [_obs([float(np.expm1(f)) for f in fits], labels)]}

    # Unstained to 2.58, stained from 2.62: the leader at 2.8 comes down to
    # the split point 2.6 on these reads, without another look.
    state = state_with(own=(2.62, 2.67, 2.72, 2.77),
                       not_own=[2.02 + 0.035 * i for i in range(17)])
    s = controller.support(state, col.to_fit, params)
    assert float(col.to_fit(s["low"])) == pytest.approx(2.8, abs=1e-6)
    after = hypotheses._split_at_close(ds, "M", col, state, s)
    assert float(col.to_fit(after["low"])) == pytest.approx(2.6, abs=1e-6)
    assert len(state["observations"]) == 1
    assert state["split_at_close"]["leader_before"] == s["low"]
    # A mixed share whose reads follow no order is not split at the close:
    # with no look to come, it may be the reader's slips.
    state = state_with(own=(2.1, 2.3, 2.5, 2.7, 2.15, 2.45, 2.65, 2.2),
                       not_own=(2.05, 2.25, 2.4, 2.55, 2.75, 2.35, 2.6, 2.12))
    s = controller.support(state, col.to_fit, params)
    assert hypotheses._split_at_close(ds, "M", col, state, s) is s
    assert "split_at_close" not in state and state["split"] == []


# -- VERSION 6: the posterior over candidates ------------------------------------------------


V6 = dict(PARAMS, decision="posterior", plateau=0.1, resolve_p=0.8, draws=400,
          added_min_reads=5, sampling="voi", voi_cap=8, voi_floor=1, voi_batch=8,
          voi_simulations=200, voi_epsilon=0.02, strata="crowding", strata_min_reads=5,
          uncertain_state=True, min_between=20, min_between_share=0.25)


def _posterior(bounds, n_cells, obs, prior, **kw):
    opts = {"tau": 0.1, "rho": 0.8, "seed": 1, **kw.pop("opts", {})}
    return evidence.support(bounds, n_cells, obs, prior=prior, to_fit=IDENTITY, tolerance=0.2,
                            min_between=kw.pop("min_between", 20),
                            min_between_share=kw.pop("min_between_share", 0.25),
                            rule="posterior", posterior_opts=opts, **kw)


def test_the_isotonic_fit_of_every_draw_is_the_pooled_fit():
    rng = np.random.default_rng(4)
    for _ in range(100):
        k = int(rng.integers(1, 10))
        shares, weights = rng.random((3, k)), rng.integers(1, 30, k).astype(float)
        fitted = evidence.isotonic(shares, weights)
        for row, fit in zip(shares, fitted):
            assert fit == pytest.approx(evidence.monotone(list(row), list(weights)), abs=1e-12)


def test_decisive_reads_put_the_posterior_on_one_candidate_and_resolve_it():
    bounds, n_cells = [1.0, 2.0, 3.0, 4.0, 5.0], [500, 300, 300, 200]
    obs = _obs([1.5] * 10 + [2.5] * 10 + [3.5] * 10 + [4.5] * 10,
               ["not_own_stain"] * 20 + ["own_stain"] * 20)
    s = _posterior(bounds, n_cells, [obs], prior=0)
    assert s["low"] == 3.0 and s["resolved"] and not s["blocking"]
    assert s["posterior"]["within"] >= 0.8 and sum(s["posterior"]["p"]) == pytest.approx(1.0)
    # Seeded: the same reads give the same P, every time.
    assert _posterior(bounds, n_cells, [obs], prior=0)["posterior"] == s["posterior"]


def test_flat_reads_keep_the_start_and_leave_the_marker_unresolved():
    # Two candidates a whole unit apart get the same cells wrong: the reads
    # cannot choose, so the start does, and nothing is accepted.
    bounds, n_cells = [1.0, 2.0, 3.0, 4.0], [300, 300, 300]
    obs = _obs([1.5] * 8 + [2.5] * 8 + [3.5] * 8,
               ["not_own_stain"] * 8 + ["own_stain", "not_own_stain"] * 4 + ["own_stain"] * 8)
    for prior in (1, 2):
        s = _posterior(bounds, n_cells, [obs], prior=prior)
        assert s["leader"] == prior and not s["resolved"]
        assert {m["index"] for m in s["posterior"]["plateau"]} >= {1, 2}
        assert [r["index"] for r in s["blocking"]] == [3 - prior]


def test_the_plateau_leader_is_nearest_the_start_by_value_ties_to_the_lower():
    leader, plateau = evidence.plateau_leader([0.4, 0.0, 0.4], [1.0, 2.0, 3.0], 1, None, 0.1)
    assert plateau == [0, 2] and leader == 0
    leader, plateau = evidence.plateau_leader([0.05, 0.55, 0.4], [1.0, 2.0, 2.2], 0, None, 0.1)
    assert plateau == [1, 2] and leader == 1
    # The most probable candidate is always on the plateau, eligible only.
    leader, plateau = evidence.plateau_leader([0.6, 0.3, 0.1], [1.0, 2.0, 3.0], 2,
                                              [False, True, True], 0.5)
    assert plateau == [1] and leader == 1


def test_a_resolving_leader_is_not_passed_over_for_the_start():
    # FOXP3, seed 3 (2026-10-21): the start's neighbour held P 0.15 and the
    # candidate the reads favoured 0.81; `prior` writes the first.
    p, fits = [0.15, 0.81, 0.04], [5.78, 6.13, 6.42]
    same = np.eye(3, dtype=bool)
    leader, plateau = evidence.plateau_leader(p, fits, 0, None, 0.1)
    assert plateau == [0, 1] and leader == 0
    leader, _ = evidence.plateau_leader(p, fits, 0, None, 0.1, same=same, rho=0.8)
    assert leader == 1
    # Nothing resolves: the start breaks the tie as before.
    leader, _ = evidence.plateau_leader([0.35, 0.65, 0.0], fits, 0, None, 0.1, same=same,
                                        rho=0.8)
    assert leader == 0


def test_candidates_that_change_almost_no_cell_count_as_one_gate_in_the_posterior():
    bounds = [1.0, 1.5, 3.0]
    s = _posterior(bounds, [5, 300], [_obs([1.8] * 12, ["own_stain"] * 12)], prior=0)
    assert s["low"] in (1.0, 1.5)
    assert s["posterior"]["within"] >= 0.8 and s["resolved"]


def _added_state(own_above, not_below):
    state = _state(lows=(1.0, 2.0, 2.5, 3.0), n_positive=(1000, 600, 400, 200), window=(0, 3),
                   prior=1)
    state["points"][2]["id"] = "split:2.5"
    state["added_points"] = ["split:2.5"]
    state["observations"].append(_obs([1.5] * 10 + [2.2] * not_below + [2.7] * own_above,
                                      ["not_own_stain"] * (10 + not_below)
                                      + ["own_stain"] * own_above))
    return state


def test_an_added_point_leads_only_once_read_on_both_sides():
    params = dict(V6, sampling="survey_refine")
    few = _added_state(own_above=2, not_below=2)
    assert controller.eligible(few, params) == [True, True, False, True]
    s = controller.support(few, IDENTITY, params)
    assert s["low"] != 2.5 and s["posterior"]["ineligible"] == [2.5]
    # The Wilson rule (VERSION 5) took the added point on four reads.
    assert controller.support(few, IDENTITY, PARAMS)["low"] == 2.5
    read = _added_state(own_above=6, not_below=6)
    assert controller.eligible(read, params) is None or all(controller.eligible(read, params))
    assert controller.support(read, IDENTITY, params)["low"] == 2.5


def _voi_state():
    state = _state(lows=(1.0, 2.0, 3.0, 4.0, 5.0, 6.0),
                   n_positive=(5000, 4000, 3000, 2000, 1000, 500), window=(0, 5), prior=2)
    state["observations"].append(_obs(
        [1.5] * 10 + [2.5] * 10 + [3.5] * 6 + [5.5] * 10,
        ["not_own_stain"] * 20 + ["own_stain", "not_own_stain"] * 3 + ["own_stain"] * 10))
    return state


def test_a_look_goes_where_it_could_change_the_choice():
    state = _voi_state()
    v = controller.voi_plan(state, IDENTITY, V6)
    picks = v["picks"]
    assert sum(picks) <= V6["panel_cells"] and max(picks) <= V6["voi_cap"]
    # The interval never shown gets a cell at least; the mixed one the most;
    # the settled background almost none.
    assert picks[3] >= 1 and picks[2] == max(picks) and picks[0] <= 1
    assert v == controller.voi_plan(state, IDENTITY, V6)
    plan = controller.next_action(state, IDENTITY, V6)
    assert plan["kind"] == "voi"
    assert [iv["interval"] for iv in plan["intervals"]] == [k for k, n in enumerate(picks) if n]


def test_a_marker_no_look_could_settle_closes_for_review_before_its_last_look():
    # The only cells that separate 2.0 from 3.0 were all shown and read half
    # and half; the rest read plainly: a third look could not change it.
    state = _state(lows=(1.0, 2.0, 3.0, 4.0), n_positive=(1000, 600, 590, 200), window=(0, 3),
                   prior=1)
    state["observations"].append(_obs(
        [1.5] * 20 + [2.5] * 10 + [3.5] * 20,
        ["not_own_stain"] * 20 + ["own_stain", "not_own_stain"] * 5 + ["own_stain"] * 20))
    params = dict(V6, min_between=0, min_between_share=0.0)
    status, s = controller.decide(state, IDENTITY, params)
    assert status == "looks_uninformative" and s["voi"]["look_gain"] < params["voi_epsilon"]
    assert status in controller.STATUSES and status in controller.REASONS
    # Without the early stop it would look again (and find nothing new).
    assert controller.decide(state, IDENTITY, dict(params, voi_epsilon=0))[0] is None


def test_crowded_and_isolated_reads_are_weighed_by_the_cells_each_kind_holds():
    cells = ([{"value": 1.5, "label": "own_stain", "crowded": 0} for _ in range(10)]
             + [{"value": 1.5, "label": "own_stain", "crowded": 1}]
             + [{"value": 1.5, "label": "not_own_stain", "crowded": 1} for _ in range(9)])
    table = evidence.counts([1.0, 2.0], [{"cells": cells}], key="crowded")
    plain, _ = evidence.estimate(table[0])
    share, _ = evidence.estimate(table[0], {"1": 900, "0": 100}, "pooled")
    assert plain == pytest.approx(0.55) and share == pytest.approx(0.19)
    # A kind nobody read takes the share of the kind that was read.
    only = evidence.counts([1.0, 2.0], [{"cells": cells[:10]}], key="crowded")
    assert evidence.estimate(only[0], {"1": 900, "0": 100}, "pooled")[0] == pytest.approx(1.0)
    state = _state(lows=(1.0, 2.0, 3.0), n_positive=(1000, 600, 200), window=(0, 2))
    state["observations"].append({"valid": True, "cells": cells})
    state["crowding"] = {"bounds": [1.0, 2.0, 3.0], "sizes": [{"1": 900, "0": 100},
                                                               {"1": 100, "0": 300}]}
    key, strata = controller.crowding(state, V6)
    assert key == "crowded" and strata == state["crowding"]["sizes"]
    assert controller.crowding(dict(state, crowding={**state["crowding"], "bounds": [1, 2]}),
                               V6) == (None, None)
    assert controller.crowding(state, dict(V6, strata=None)) == (None, None)


def test_a_marker_whose_crowded_cells_could_not_be_read_resolves_on_its_isolated_ones():
    state = _state(lows=(1.0, 2.0, 3.0, 4.0), n_positive=(1000, 700, 400, 100), window=(0, 3),
                   prior=1)

    def look():
        # Isolated cells read plainly; crowded ones mostly cannot be read,
        # and those that can are lit by their neighbours.
        iso = [{"value": v, "label": lab, "crowded": 0} for v, lab in
               [(1.5, "not_own_stain")] * 4 + [(2.5, "not_own_stain")] * 4
               + [(3.5, "own_stain")] * 4]
        lit = [{"value": v, "label": "own_stain", "crowded": 1} for v in [1.5, 2.5] * 3]
        crowd = [{"value": v, "label": "uncertain", "crowded": 1}
                 for v in [1.5, 2.5, 3.5, 2.5] * 5]
        return {"valid": True, "cells": iso + lit + crowd}

    state["observations"] += [look(), look()]
    params = dict(V6, min_labelled=10, max_other_share=0.5, unreadable_looks=2)
    assert not controller.support(state, IDENTITY, params)["resolved"]
    status, s = controller.decide(state, IDENTITY, params)
    assert status == "resolved" and s.get("isolated_only") and s["low"] == 3.0
    assert controller.decide(state, IDENTITY, dict(params, uncertain_state=False))[0] == \
        "unreadable"


def test_a_look_is_discarded_when_its_clear_cells_are_misread_on_either_side():
    from plexora.plugins.gating.server.autogate import hypotheses

    def cells(neg, pos):
        return ([{"sentinel": True, "side": "negative", "label": lab} for lab in neg]
                + [{"sentinel": True, "side": "positive", "label": lab} for lab in pos]
                + [{"interval": 0, "label": "own_stain"}])

    assert hypotheses.sentinel_check(cells(["not_own_stain"] * 2, ["own_stain"] * 2), 2)[0]
    assert not hypotheses.sentinel_check(cells(["own_stain"] * 2, ["own_stain"] * 2), 2)[0]
    assert not hypotheses.sentinel_check(cells(["not_own_stain"] * 2,
                                               ["not_own_stain"] * 2), 2)[0]
    assert hypotheses.sentinel_check(cells(["not_own_stain"] * 2,
                                           ["not_own_stain", "own_stain"]), 2)[0]
    # `artifact` is not a miss; four negatives as before VERSION 6.
    assert hypotheses.sentinel_check(cells(["not_own_stain"] * 2, ["artifact"] * 2), 2)[0]
    valid, record = hypotheses.sentinel_check(
        [{"sentinel": True, "label": "own_stain"}] * 2 + [{"sentinel": True,
                                                         "label": "not_own_stain"}] * 2, 2)
    assert not valid and record == {"n": 4, "read_stained": 2}
    state = {"observations": [{"valid": True, "cells": cells(["own_stain", "not_own_stain"],
                                                             ["not_own_stain", "own_stain"])}]}
    assert hypotheses.reader(state) == {"negatives": 2, "fpr": 0.5, "positives": 2,
                                        "fnr": 0.5, "invalid_looks": 0}


def test_positive_sentinels_come_from_the_brightest_tenth_above_every_candidate():
    from plexora.plugins.gating.server.autogate.hypotheses import panel

    rng = np.random.default_rng(2)
    values = np.expm1(np.concatenate([rng.normal(1.0, 0.2, 4000), rng.normal(3.0, 0.3, 1000)]))
    ds = FakeData({"M": values})
    above = float(np.expm1(3.2))
    out = panel.panel_cells(ds, "M", [{"from": float(np.expm1(1.5)),
                                       "to": float(np.expm1(2.5)), "n": 6}],
                            n_sentinels=2, sentinel_below=float(np.expm1(1.5)),
                            n_positive_sentinels=2, sentinel_above=above, seed=1,
                            strata_bounds=[float(np.expm1(x)) for x in (1.5, 2.5, 3.5)],
                            crowding_margin=0.2)
    sides = [s["side"] for s in out["sentinels"]]
    assert sides.count("negative") == 2 and sides.count("positive") == 2
    decile = np.quantile(values, 0.9)
    assert all(s["value"] > above and s["value"] >= decile - 1e-3
               for s in out["sentinels"] if s["side"] == "positive")
    assert all(c.get("crowded") in (0, 1) for c in out["cells"])
    assert len(out["crowding"]) == 2 and sum(out["crowding"][0].values()) > 0
    # Fewer than twenty such cells: none.
    none = panel.panel_cells(ds, "M", [], n_sentinels=0, n_positive_sentinels=2,
                             sentinel_above=float(values.max()) - 1e-6, seed=1)
    assert none["sentinels"] == []


def test_reads_out_of_order_are_recorded_never_acted_on():
    ordered = evidence.counts([1, 2, 3, 4], [_obs([1.5] * 10 + [2.5] * 10 + [3.5] * 10,
                                                  ["not_own_stain"] * 10 + ["own_stain"] * 3
                                                  + ["not_own_stain"] * 7
                                                  + ["own_stain"] * 10)])
    assert evidence.monotone_fit(ordered)["df"] == 0
    reversed_ = evidence.counts([1, 2, 3], [_obs([1.5] * 20 + [2.5] * 20,
                                                 ["own_stain"] * 18 + ["not_own_stain"] * 2
                                                 + ["not_own_stain"] * 18
                                                 + ["own_stain"] * 2)])
    assert evidence.monotone_fit(reversed_)["p"] < 0.001


def test_confidence_says_what_the_posterior_says_and_an_undecided_rival_is_never_clear(
        monkeypatch, tmp_path):
    from plexora.plugins.gating.server.autogate import hypotheses
    from plexora.plugins.gating.server.autogate.hypotheses import calibration

    monkeypatch.setattr(calibration, "TABLE_PATH", tmp_path / "none.json")
    # VERSION 5: a rival whose interval straddles one half is undecided.
    undecided = {"hypotheses": {"status": "resolved", "spread": 0.1, "leader": 2.0,
                                "params": dict(PARAMS),
                                "support": {"rivals": [{"ci": [0.35, 0.68], "low": 3.0,
                                                        "distance": 1.0}]}}}
    assert hypotheses.confidence(undecided) == "moderate"
    below = {"hypotheses": {**undecided["hypotheses"],
                            "support": {"rivals": [{"ci": [0.05, 0.3], "low": 1.0,
                                                    "distance": 1.0}]}}}
    assert hypotheses.confidence(below) == "high"
    # VERSION 6: P(within the tolerance), capped on isolated cells alone.
    state = {"status": "resolved", "spread": 0.1, "params": dict(V6),
             "support": {"posterior": {"within": 0.93, "plateau": [], "max_p": 0.9}}}
    assert hypotheses.confidence({"hypotheses": state}) == "high"
    assert hypotheses.confidence({"hypotheses": {**state, "isolated_only": True}}) == "moderate"
    assert hypotheses.confidence({"hypotheses": {**state, "status": "budget_exhausted"}}) == "low"


def test_a_review_note_names_the_gates_the_reads_still_leave():
    from plexora.plugins.gating.server.autogate import hypotheses

    state = {"support": {"posterior": {"plateau": [{"low": 7.31, "p": 0.35},
                                                   {"low": 7.69, "p": 0.55}]}}}
    assert hypotheses.plateau_note(state) == "; the reads leave 7.69 (P 0.55) and 7.31 (P 0.35)"
    assert hypotheses.plateau_note({"support": {}}) == ""


def test_calibration_features_of_a_posterior_record():
    from plexora.plugins.gating.server.autogate.hypotheses import calibration

    state = {"observations": [{}, {}], "params": dict(V6), "spread": 0.3,
             "reader": {"fpr": 0.25, "fnr": None},
             "support": {"labelled": 40, "other_share": 0.2, "rivals": [],
                         "posterior": {"within": 0.7, "max_p": 0.5,
                                       "plateau": [{"low": 5.0, "fit": 1.79, "p": 0.5},
                                                   {"low": 7.0, "fit": 2.08, "p": 0.3}]}}}
    row = calibration.features(state)
    assert row["p_within"] == 0.7 and row["plateau_width"] == pytest.approx(0.29 / 0.2)
    assert row["looks"] == 2 and row["uncertain_share"] == 0.2 and row["fpr"] == 0.25
    assert calibration.features({**state, "support": {**state["support"], "posterior": None}}) \
        is None


def test_the_bench_reader_parses_its_style_and_keeps_a_standard_per_marker():
    from plexora.ai import bench

    assert bench.reader_style("noisy:0.32") == ("noisy", 0.32, 0.0, 0.0)
    assert bench.reader_style("noisy") == ("noisy", 0.2, 0.0, 0.0)
    assert bench.reader_style("noisy:0.1:0.3:0.15") == ("noisy", 0.1, 0.3, 0.15)
    assert bench.reader_style("oracle") == ("oracle", 0.0, 0.0, 0.0)
    values = {"M": np.expm1(np.linspace(1.0, 3.0, 201))}
    truth = {"M": np.log1p(values["M"]) > 2.0}
    strict = bench.TruthAgent(values, truth, "noisy:0:0:0.5", seed=3)
    shift = strict.shift("M")
    assert shift == strict.shift("M") and shift != 0.0
    cells = [{"number": str(i), "cell_id": i, "value": float(np.expm1(f))}
             for i, f in enumerate((1.5, 2.0 + abs(shift) / 2, 2.9))]
    words = strict.panel_labels("M", {"_panel": {"cells": cells}})
    assert words["0"] == "not_own_stain" and words["2"] == "own_stain"
    assert words["1"] == ("not_own_stain" if shift > 0 else "own_stain")
    plain = bench.TruthAgent(values, truth, "noisy:0", seed=3)
    assert plain.shift("M") == 0.0


def test_a_leader_never_resolves_on_a_few_reads_beside_it():
    # One valid survey with a few reads per interval, all "not": pooled
    # monotone, the posterior puts most of its mass on the top point. The
    # cells just below it were read three times: not enough to stand on.
    state = _state(lows=(1.0, 2.0, 3.0, 4.0), n_positive=(1000, 700, 400, 100), window=(0, 3),
                   prior=3)
    state["observations"].append(_obs([1.5] * 6 + [2.5] * 6 + [3.5] * 3,
                                      ["not_own_stain"] * 15))
    params = dict(V6, sampling="survey_refine")
    bare = evidence.support(*controller.window(state), controller._valid(state), prior=3,
                            to_fit=IDENTITY, tolerance=0.2, min_between=20,
                            min_between_share=0.25, n_above=100, rule="posterior",
                            posterior_opts={"tau": 0.1, "rho": 0.8})
    assert bare["low"] == 4.0 and bare["resolved"]
    s = controller.support(state, IDENTITY, params)
    assert s["low"] == 4.0 and not s["resolved"] and s["thin"] == [2]
    # The next look reads them first, and the marker is not given up on.
    assert controller.voi_plan(state, IDENTITY, V6, s)["picks"][2] >= 2
    assert controller.decide(state, IDENTITY, dict(V6, voi_epsilon=1.0))[0] is None
    state["observations"].append(_obs([3.5] * 2, ["not_own_stain"] * 2))
    assert controller.support(state, IDENTITY, params)["resolved"]


def test_a_leader_the_reads_favour_is_not_closed_unreadable_while_its_sides_are_thin():
    # Most cells unreadable, but the definite reads already favour the top
    # point (P above `resolve_p`) and only the reads beside it are short:
    # the third look reads them instead of the marker closing unreadable.
    state = _state(lows=(1.0, 2.0, 3.0, 4.0), n_positive=(1000, 700, 400, 100), window=(0, 3),
                   prior=3)
    state["observations"].append(_obs([1.5] * 6 + [2.5] * 6 + [3.5] * 3,
                                      ["not_own_stain"] * 15))
    state["observations"].append(_obs([2.5] * 10 + [3.5] * 10, ["uncertain"] * 20))
    params = dict(V6, min_labelled=10, max_other_share=0.5, unreadable_looks=2)
    status, s = controller.decide(state, IDENTITY, params)
    assert s["thin"] == [2] and s["posterior"]["within"] >= 0.8 and status is None
    # The Wilson rule (VERSION 5) closes it unreadable as before.
    assert controller.decide(state, IDENTITY, dict(params, **{"decision": "wilson",
                                                             "sampling": "survey_refine"}))[0] \
        == "unreadable"


# -- VERSION 9: a look read again by readers that never saw it -----------------------------


def test_two_readings_keep_the_labels_they_agree_on_and_nothing_firmer():
    from plexora.plugins.gating.server.autogate.hypotheses import combine_reads

    a = {"1": "own_stain", "2": "own_stain", "3": "not_own_stain", "4": "uncertain", "s": "own_stain"}
    b = {"1": "own_stain", "2": "uncertain", "3": "not_own_stain", "4": "not_own_stain",
         "s": "not_own_stain"}
    # A call against `uncertain` is not kept: the firmer of two readings is
    # the readier reader's, and would side with it every time.
    assert combine_reads([a, b], ["1", "2", "3", "4"], 3) == {
        "1": "own_stain", "2": "uncertain", "3": "not_own_stain", "4": "uncertain",
        "s": "uncertain"}
    assert combine_reads([a], ["1", "2", "3", "4"], 3) == a


def test_readings_three_own_calls_apart_take_a_third_and_two_of_three_decide():
    from plexora.plugins.gating.server.autogate.hypotheses import combine_reads

    numbers = [str(i) for i in range(1, 7)]
    ready = {n: "own_stain" for n in numbers}
    shy = {**{n: "uncertain" for n in numbers[:3]}, **{n: "own_stain" for n in numbers[3:]}}
    assert combine_reads([ready, shy], numbers, 3) is None
    # The sentinels' calls never ask for a third reading: only the evidence cells count.
    assert combine_reads([{**ready, "s": "own_stain"}, {**ready, "s": "not_own_stain"}],
                         numbers, 3) == {**ready, "s": "uncertain"}
    third = {**{n: "not_own_stain" for n in numbers[:2]}, **{n: "own_stain" for n in numbers[2:]}}
    combined = combine_reads([ready, shy, third], numbers, 3)
    # 1-2: own / uncertain / not own -- no two agree; 3: two own; 4-6: three own.
    assert combined == {"1": "uncertain", "2": "uncertain", "3": "own_stain",
                        "4": "own_stain", "5": "own_stain", "6": "own_stain"}


def _drive_rereads(tmp_path, rereads, *, shy_second=False, **options):
    """A blind-panel session read by a truthful reader; with `shy_second`
    the second reading of a look calls `uncertain` on every cell the first
    called stained. `options` go to the session's start. Returns (stored
    packets in order, the session record)."""
    from plexora.plugins.gating.server.autogate import engine as engines
    from tests.test_gating_session import Oracle, ok

    registry.discover(["gating"])
    info = make_gating_project(tmp_path, grid=32, size=1280, markers=HARD)
    session = AgentSession()
    started = ok(invoke(session, "gating_session_start", {
        "scope": "project", "project": "gsynth", "markers": list(HARD),
        "engine": "v5", "panel_rereads": rereads, **options}))
    jobs.drain(120)
    sid = started["session_id"]
    oracle = Oracle(info)
    index = {c["id"]: i for i, c in enumerate(info["cells"])}
    issued = []
    result = ok(invoke(session, "gating_next", {"session_id": sid, "wait_s": 20}))
    for _ in range(400):
        if result["state"] != "decision":
            break
        packet = result["packet"]
        if packet["kind"] == "cell_panel":
            stored, _ = engines.store().read_packet(sid, packet["packet_id"])
            issued.append((packet, stored))
            truth = oracle.truth[packet["units"][0]["marker"]]
            read = int(stored["_panel"].get("read") or 1)
            reply = {"kind": "cell_panel", "cells": {
                c["number"]: ("uncertain" if shy_second and read == 2 and not c.get("sentinel")
                              and truth[index[c["cell_id"]]] else
                              "own_stain" if truth[index[c["cell_id"]]] else "not_own_stain")
                for c in stored["_panel"]["cells"]}}
        else:
            reply = oracle.answer(packet)
        result = ok(invoke(session, "gating_answer", {
            "session_id": sid, "packet_id": packet["packet_id"], "answer": reply}))["next"]
    assert result["state"] in ("decided", "done"), result
    return issued, engines.store().load(sid)


@pytest.mark.pro
def test_every_look_is_read_again_blind_by_a_reader_of_its_own(tmp_path):
    issued, record = _drive_rereads(tmp_path, "all", shy_second=True)
    firsts = [(p, s) for p, s in issued if not s["_panel"].get("read")]
    assert firsts, "no marker was looked at"
    by_id = {s["packet_id"]: (p, s) for p, s in issued}
    looks = 0
    for unit in record["units"].values():
        hyp = unit.get("hypotheses") or {}
        assert not hyp.get("rereading"), unit["marker"]      # nothing left half read
        for obs in hyp.get("observations") or ():
            if not obs.get("valid", True):
                continue
            looks += 1
            reads = obs["reading"]["reads"]
            assert obs["reading"]["trigger"]["mode"] == "all"
            # The first reading's packet is the look's; each later reading is
            # the same cells in the same order on the same pictures, sent to
            # the task of that reading, which no other reading goes to.
            first, first_stored = by_id[reads[0]["packet_id"]]
            assert obs["packet_id"] == first["packet_id"]
            assert first["task"] == "gating.threshold_evaluation"
            for n, r in enumerate(reads[1:], start=2):
                again, again_stored = by_id[r["packet_id"]]
                assert again["task"] == f"gating.panel_reader_{n}"
                assert again["evidence"]["check"] == f"reader_{n}"
                assert again_stored["_panel"]["read"] == n
                assert [c["cell_id"] for c in again_stored["_panel"]["cells"]] == \
                    [c["cell_id"] for c in first_stored["_panel"]["cells"]]
                assert [i["artifact_id"] for i in again["images"]] == \
                    [i["artifact_id"] for i in first["images"]]
                assert again["evidence"]["look"] == first["evidence"]["look"]
            # The shy second reading moved every stained call to uncertain:
            # three or more apart asks for a third, whose truthful calls the
            # first's agree with.
            own = sum(1 for c in first_stored["_panel"]["cells"]
                      if not c.get("sentinel") and reads[0]["labels"][c["number"]] == "own_stain")
            assert len(reads) == (3 if own >= 3 else 2), (unit["marker"], own, len(reads))
            assert obs["reading"]["rule"] == ("majority" if len(reads) == 3 else "agreed")
            if len(reads) == 3:
                assert [c["label"] for c in obs["cells"]] == \
                    [reads[0]["labels"][c["number"]] for c in obs["cells"]]
        assert len(hyp.get("observations") or ()) <= (hyp.get("params") or {}).get("looks_max", 9)
    assert looks


@pytest.mark.pro
def test_a_look_read_again_is_not_another_look_against_the_markers_allowance(tmp_path):
    """LSP35766A (2026-12-01): each blind reading of a contested look was
    charged as a look of its own, so three looks read three, two and one
    times spent the default six, and the user was asked to let six markers
    go on. With an allowance of one look and `stop` at the limit, every look
    still gets all its readings, and only first readings are charged to the
    marker; the session's total counts them all."""
    issued, record = _drive_rereads(tmp_path, "all", shy_second=True,
                                    budget={"packets": 1, "images": 2}, on_limit="stop")
    assert any(s["_panel"].get("read") for _p, s in issued), "no look was read again"
    looked = 0
    for unit in record["units"].values():
        hyp = unit.get("hypotheses") or {}
        if not hyp.get("observations") and not hyp.get("rereading"):
            continue
        marker = unit["marker"]
        firsts = [p for p, s in issued
                  if p["units"][0]["marker"] == marker and not s["_panel"].get("read")]
        # No reading was held back at the limit: the look was read to the end.
        assert not hyp.get("rereading"), marker
        assert unit["used"]["packets"] == len(firsts), (marker, unit["used"], len(firsts))
        for obs in hyp["observations"]:
            if obs.get("valid", True):
                looked += 1
                assert len(obs["reading"]["reads"]) >= 2, marker
    assert looked
    assert record["used"]["packets"] >= len(issued)


@pytest.mark.pro
def test_with_rereads_off_a_look_is_one_reading_as_in_version_8(tmp_path):
    issued, record = _drive_rereads(tmp_path, "off")
    assert issued and all(not s["_panel"].get("read") for _p, s in issued)
    assert all(p["task"] == "gating.threshold_evaluation" for p, _s in issued)
    for unit in record["units"].values():
        for obs in (unit.get("hypotheses") or {}).get("observations") or ():
            assert "reading" not in obs


@pytest.mark.pro
def test_by_default_only_a_contested_look_is_read_again_and_every_look_says_so(tmp_path):
    issued, record = _drive_rereads(tmp_path, "contested")
    seen = 0
    for unit in record["units"].values():
        for obs in (unit.get("hypotheses") or {}).get("observations") or ():
            trigger = obs["reading"]["trigger"]
            assert trigger["mode"] == "contested"
            seen += 1
            # Read again exactly when the first reading left candidates
            # farther apart than the tolerance on the plateau.
            assert ("reads" in obs["reading"]) == bool(trigger["contested"] and trigger["valid"])
    assert seen and issued


def test_readability_is_judged_per_reading_not_on_the_labels_two_readings_agree_on():
    from plexora.plugins.gating.server.autogate import replan

    # Two readings of one look, each calling a different cell stained: the
    # labels they agree on hold no stained cell and two uncertain ones, but
    # each reader saw one stained cell in four.
    cells = [{"number": str(i), "value": 2.5, "label": label} for i, label in
             enumerate(["uncertain", "uncertain", "not_own_stain", "not_own_stain"], start=1)]
    reads = [{"labels": {"1": "own_stain", "2": "not_own_stain", "3": "not_own_stain",
                         "4": "not_own_stain"}},
             {"labels": {"1": "not_own_stain", "2": "own_stain", "3": "not_own_stain",
                         "4": "not_own_stain"}}]
    obs = {"cells": cells, "valid": True, "reading": {"reads": reads}}
    unit = {"hypotheses": {"observations": [obs]}}
    reads_seen = replan.reads_of(unit)
    assert (reads_seen["cells"], reads_seen["own"], reads_seen["uncertain"]) == (8, 2, 0)
    state = _state()
    state["observations"] = [obs]
    assert controller.read_other_share(state, {"other_share": 0.5}) == 0.0
    # A look read once: the support's own share, as before.
    state["observations"] = [{"cells": cells, "valid": True}]
    assert controller.read_other_share(state, {"other_share": 0.5}) == 0.5
