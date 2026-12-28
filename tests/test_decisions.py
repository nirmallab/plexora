"""The decision ledger (plexora/decisions.py): what an algorithm suggested and
what the person kept, told once and only as bands."""

import json
import time

import numpy as np
import pytest

import plexora
from plexora import decisions
from plexora.telemetry import catalogue, config

P = "ledger-demo"
MINE = ["gating.gmm", "gating.auto", "gating.session", "gating.classifier", "contrast.auto", "qc.focus",
        "qc.registration", "qc.segmentation", "qc.artifact", "qc.retention", "qc.stain", "qc.volume",
        "roi.magic", "segquant.mask", "surface.threshold"]
DIST = decisions.sketch(np.linspace(0, 100, 5001))


@pytest.fixture(autouse=True)
def _alone(monkeypatch):
    monkeypatch.setattr(decisions, "_later", lambda project, row: None)
    monkeypatch.setattr(decisions, "_tab_open", lambda project: False)


@pytest.fixture()
def told(telemetry_enabled, monkeypatch):
    t, _fake = telemetry_enabled
    monkeypatch.setenv("PLEXORA_TELEMETRY", "standard")
    t.start(plexora.app, "terminal", upload=False)

    def read():
        # Twice: a decision is worked out on the writer's thread and written
        # by its next pass.
        t.sync()
        t.sync()
        _rows, records = t.queue.snapshot(limit=100000)
        return [json.loads(r[-2]) for r in records if r[-3] == "algorithm.decision"]
    read.telemetry = t
    return read


def suggest(algorithm="gating.gmm", value=50.0, subject="CD8", **more):
    more = {"slot": "s", "marker": "CD8", "seen": True, "dist": DIST, "fraction": True, "before": 10.0, **more}
    return decisions.suggest(P, algorithm, subject, value, **more)


def later(seconds=decisions.QUIET_SECONDS + 1):
    return decisions.sweep(P, now=time.time() + seconds)


def only():
    [row] = decisions.rows(P)
    return row


# -- every algorithm, every outcome -------------------------------------------------


@pytest.mark.parametrize("algorithm", MINE)
def test_each_outcome_is_told_once(told, algorithm):
    assert algorithm in catalogue.ALGORITHMS
    steps = {
        "accepted": lambda s: None,
        "up": lambda s: decisions.keep(P, "s", s, 60.0),
        "down": lambda s: decisions.keep(P, "s", s, 47.0),
        "replaced": lambda s: decisions.keep(P, "s", s, 70.0, imported=True),
        "rejected": lambda s: decisions.drop(P, "s", s, reason="dismissed"),
        "reverted": lambda s: decisions.keep(P, "s", s, 10.0),
    }
    for subject, act in steps.items():
        suggest(algorithm, subject=subject)
        act(subject)
        decisions.settle(P, "s", [subject])
        decisions.settle(P, "s", [subject])
    said = told()
    assert [(d["algorithm"], d["outcome"]) for d in said] == [
        (algorithm, o) for o in ("accepted", "adjusted", "adjusted", "replaced", "rejected", "reverted")]
    accepted, up, down, _, rejected, reverted = said
    assert (accepted["shift"], accepted["edits"]) == ("none", "0")
    assert (up["shift"], up["direction"], up["fraction_change"]) == ("10-25", "up", "5-20")
    assert (down["shift"], down["direction"], down["fraction_change"]) == ("1-5", "down", "1-5")
    assert (rejected["reason"], reverted["reason"]) == ("dismissed", "undone")
    assert len(told()) == 6


# -- looked at, or not ---------------------------------------------------------------


def test_a_result_nobody_looked_at_is_never_told(told):
    suggest(seen=False)
    decisions.settle(P)
    later()
    assert told() == []
    assert only()["seen"] is False and only()["final_at"] is None
    assert decisions.export_rows(P)[0]["outcome"] is None


def test_approving_or_moving_it_is_looking_at_it(told):
    suggest(seen=False, subject="a")
    decisions.keep(P, "s", "a", 50.0, acted=True, reason="approved")
    suggest(seen=False, subject="b")
    decisions.keep(P, "s", "b", 80.0)
    suggest(seen=False, subject="c")
    decisions.keep(P, "s", "c", 50.0)          # saved with the rest, untouched
    decisions.settle(P)
    assert [(d["outcome"], d.get("reason")) for d in told()] == [("accepted", "approved"), ("adjusted", None)]


def test_an_agents_write_over_an_unseen_suggestion_says_nothing(told):
    suggest(seen=False)
    decisions.keep(P, "s", "CD8", 80.0, by="agent")
    decisions.settle(P)
    assert told() == []


# -- settled, and once ----------------------------------------------------------------


def test_nothing_is_told_before_it_is_settled(told):
    suggest()
    decisions.keep(P, "s", "CD8", 60.0)
    assert told() == []
    assert later(30) == 1
    assert told() == []
    assert later() == 0
    [said] = told()
    assert said["outcome"] == "adjusted"


def test_an_open_tab_keeps_it_unsettled(told, monkeypatch):
    suggest()
    monkeypatch.setattr(decisions, "_tab_open", lambda project: True)
    assert later() == 1
    assert told() == []


def test_opening_the_project_settles_what_an_earlier_session_left(told, monkeypatch):
    suggest()
    decisions.opened(P)
    assert told() == []
    now = time.time()
    monkeypatch.setattr(decisions.time, "time", lambda: now + 3600)
    decisions.opened(P)
    decisions.opened(P)
    assert [d["outcome"] for d in told()] == ["accepted"]


def test_after_it_is_told_only_taking_it_back_says_more(told):
    suggest()
    decisions.settle(P)
    decisions.keep(P, "s", "CD8", 60.0)
    decisions.keep(P, "s", "CD8", 50.0, acted=True)
    decisions.settle(P)
    assert [d["outcome"] for d in told()] == ["accepted"]
    decisions.keep(P, "s", "CD8", 10.0)
    decisions.keep(P, "s", "CD8", 50.0)
    decisions.drop(P, "s", "CD8")
    later()
    assert [d["outcome"] for d in told()] == ["accepted", "reverted"]


def test_approving_an_adjusted_one_keeps_the_adjustment_and_the_first_value(told):
    suggest()
    decisions.keep(P, "s", "CD8", 60.0)
    decisions.keep(P, "s", "CD8", 60.0, acted=True, reason="approved")
    decisions.settle(P)
    decisions.keep(P, "s", "CD8", 62.0, acted=True, reason="approved")
    decisions.settle(P)
    assert [d["outcome"] for d in told()] == ["adjusted"]
    assert (only()["suggested"], only()["kept"]) == (50.0, 60.0)


def test_the_same_suggestion_again_is_one_row_and_another_replaces_it(told):
    first = suggest()
    assert suggest() == first
    assert suggest("gating.session", 55.0) != first
    assert [d["outcome"] for d in told()] == ["replaced"]
    # An unseen one is dropped for the next: there was no decision about it.
    suggest(subject="b", seen=False)
    suggest(subject="b", seen=False, value=61.0)
    assert [r["suggested"] for r in decisions.rows(P) if r["subject"] == "b"] == [61.0]


# -- switches ---------------------------------------------------------------------------


@pytest.mark.parametrize("off", ["feedback", "level", "all"])
def test_nothing_is_told_with_a_switch_off_and_the_ledger_is_kept(told, monkeypatch, off):
    t = told.telemetry
    if off == "feedback":
        monkeypatch.setattr(config, "feedback_allowed", lambda mode: False)
    else:
        monkeypatch.setattr(t, "mode", "basic" if off == "level" else config.OFF)
    suggest()
    decisions.keep(P, "s", "CD8", 60.0)
    monkeypatch.undo()
    decisions.settle(P)
    assert only()["outcome"] == "adjusted"
    assert told() == []          # nor when it is on again


def test_it_works_with_telemetry_off():
    suggest()
    decisions.keep(P, "s", "CD8", 60.0)
    decisions.settle(P)
    row = only()
    assert row["outcome"] == "adjusted" and row["final_at"] and not row["reported"]


# -- what is sent, and what is not ---------------------------------------------------------


def test_the_upload_has_no_value_name_or_path(told):
    decisions.suggest("secret-project", "gating.gmm", "MyOwnMarker", [1234.5678, 9000.25], slot="gate",
                      marker="MyOwnMarker", seen=True, dist=DIST, before=[1.0, 2.0],
                      facts={"confidence": "high", "model_version": "/Users/someone/x", "nonsense": "MyOwnMarker"})
    decisions.keep("secret-project", "gate", "MyOwnMarker", [77.125, 9000.25])
    decisions.settle("secret-project")
    suggest(marker="CD3", subject="CD3")
    decisions.settle(P)
    other, known = told()
    assert other["subject"] == "unrecognised" and other["confidence"] == "high"
    assert known["subject"] == "m:cd3"
    text = json.dumps([other, known])
    for private in ("1234", "9000", "77.1", "MyOwnMarker", "secret-project", "Users", "nonsense", "CD3"):
        assert private not in text
    assert set(other) <= set(__import__("plexora.telemetry.schema", fromlist=["x"])
                             .EVENTS["algorithm.decision"].props)


def test_export_rows_has_values_and_no_names(monkeypatch):
    suggest(subject="MyOwnMarker", marker="MyOwnMarker", session="run-77")
    decisions.keep(P, "s", "MyOwnMarker", 60.0)
    suggest(subject="CD3", marker="CD3")
    first, second = decisions.export_rows(P)
    assert (first["suggested"], first["kept"], first["outcome"]) == (50.0, 60.0, "adjusted")
    assert first["shift"] == pytest.approx(10, abs=0.01) and first["percentile"] == [pytest.approx(50, abs=0.01)]
    assert second["subject"] == "m:cd3"
    text = json.dumps([first, second])
    assert not any(name in text for name in ("MyOwnMarker", "CD3", P, "run-77"))


# -- the store ---------------------------------------------------------------------------------


def test_a_project_without_a_ledger_reads_as_empty(told):
    assert decisions.rows("never-seen") == [] == decisions.export_rows("never-seen")
    assert decisions.keep("never-seen", "s", "x", 1.0) is None
    assert decisions.drop("never-seen", "s", "x") is None
    decisions.settle("never-seen")
    decisions.opened("never-seen")
    decisions.sweep("never-seen")
    assert told() == []


def test_an_unreadable_ledger_never_raises():
    from plexora import api

    api.store(P, decisions.STORE).put_state(b"not json")
    assert decisions.rows(P) == []
    assert suggest() is not None


def test_it_is_bounded_and_lets_open_decisions_go_last(monkeypatch):
    monkeypatch.setattr(decisions, "MAX_ROWS", 20)
    suggest(subject="open")
    for i in range(40):
        suggest(subject=f"m{i}")
        decisions.settle(P, "s", [f"m{i}"])
    rows = decisions.rows(P)
    assert len(rows) == 20 and rows[0]["subject"] == "open" and rows[-1]["subject"] == "m39"


def test_a_rename_and_the_log_switch_follow_their_slot():
    suggest(slot="gate")
    suggest(slot="contrast")
    decisions.rename(P, {"CD8": "CD8a"}, ("gate",))
    gate, contrast = decisions.rows(P)
    assert (gate["subject"], gate["marker"], contrast["subject"]) == ("CD8a", "CD8a", "CD8")
    decisions.convert(P, "gate", np.log1p)
    gate, contrast = decisions.rows(P)
    assert gate["suggested"] == pytest.approx(np.log1p(50.0)) and contrast["suggested"] == 50.0
    assert decisions.keep(P, "gate", "CD8a", float(np.log1p(50.0))) and decisions.rows(P)[0]["edits"] == 0


def test_an_outline_is_small_and_takes_geojson():
    ring = [[i, 0.4] for i in range(1000)]
    assert len(decisions.outline(ring)) <= decisions.MAX_POINTS
    assert decisions.outline({"type": "Polygon", "coordinates": [[[0, 0], [9.6, 0], [9, 9], [0, 0]]]})[1] == [10, 0]
    assert decisions.outline({"type": "MultiPolygon", "coordinates": [
        [[[0, 0], [1, 0], [0, 0]]], [ring]]})[0] == [0, 0]
    assert decisions.outline(None) is None
