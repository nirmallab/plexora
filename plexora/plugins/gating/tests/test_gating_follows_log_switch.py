"""Gates follow the log1p switch (server/rescale.py).

The claim: turning a project's log switch on or off -- from the project page
or an agent, both through `plexora.api.features` -- moves every gate with the
values, so a gate calls the same cells positive before and after, a marker
left at its full range still reads as ungated, a locked gate is not "edited"
by the move, and the kept versions move too. A new matrix is left alone, and
a value log1p cannot take leaves everything as it was.
"""

import math
import pickle

import numpy as np
import pytest

from plexora.api import features
from plexora.plugins.gating.server import model, provenance, rescale
from tests.agent_fixtures import BORDERLINE, NEGATIVE, local_handles, make_synthetic_project

#: Between the negative and the borderline cells: a gate with cells on both sides.
GATE = (NEGATIVE + BORDERLINE) / 2


@pytest.fixture
def name(tmp_path):
    return make_synthetic_project(tmp_path)["name"]


def _positive(ds, marker):
    """The cells the viewer colours: `gate_rule.passes`, low < v <= high in float32."""
    from plexora.agent import gate_rule

    low, high = model.active_gates(ds)[marker]
    return set(np.flatnonzero(gate_rule.passes(ds.table.columns([marker])[marker],
                                               low, high)).tolist())


def _rows(name):
    return {r["channel"]: r for r in pickle.loads(model._store(name).get_state())}


def test_turning_the_switch_on_and_off_keeps_every_gate_on_its_cells(name):
    ds = local_handles(name)
    top = model.get_gate(ds, "CD8")["default_high"]
    model.set_gate(ds, "CD8", GATE, top)
    provenance.record(name, "CD8", status="locked", method="agent_set",
                      written_low=GATE, written_high=top, value_low=GATE, value_high=top)
    model.save_version(ds)
    before = _positive(ds, "CD8")
    assert before and len(before) < len(np.asarray(ds.table.columns(["CD8"])["CD8"]))

    features.apply(name, "X", True)
    on = local_handles(name)
    assert on.table.log_transformed
    # The same cells, the brightest one included (the high edge was rounded up).
    assert _positive(on, "CD8") == before
    assert model.active_gates(on)["CD8"][0] == pytest.approx(math.log1p(GATE))
    # The marker left at its full range is still not a gate.
    assert set(model.active_gates(on)) == {"CD8"}
    assert model.get_gate(on, "DNA")["thresholded"] is False
    # The lock still holds the gate as it stands: nothing to put back, nothing edited.
    rows = list(_rows(name).values())
    assert provenance.merge_locked(name, rows) == (rows, [])
    prov = provenance.read(name)["CD8"]
    assert not provenance.edited_since(prov, model.get_gate(on, "CD8"))
    assert prov["value_low"] == pytest.approx(math.log1p(GATE))
    # The kept version moved too.
    (version,) = model.gate_versions(name)
    assert version["gates"]["CD8"][0] == pytest.approx(math.log1p(GATE))

    features.apply(name, "X", False)
    off = local_handles(name)
    assert _positive(off, "CD8") == before
    assert model.active_gates(off)["CD8"][0] == pytest.approx(GATE, rel=1e-6)
    assert model.get_gate(off, "DNA")["thresholded"] is False


def test_a_project_with_no_gates_has_nothing_to_move(name):
    assert rescale.convert(name, True) == {"converted": 0}
    features.apply(name, "X", True)
    assert model.active_gates(local_handles(name)) == {}


def test_a_new_matrix_leaves_the_gates_as_set(name):
    ds = local_handles(name)
    model.set_gate(ds, "CD8", GATE, model.get_gate(ds, "CD8")["default_high"])
    stored = model._store(name).get_state()
    said = rescale.on_expression_change(name, {"features_layer": "X", "features_log": False},
                                        {"features_layer": "layer:log", "features_log": True})
    assert said["converted"] == 0 and "matrix changed" in said["reason"]
    assert model._store(name).get_state() == stored


def test_a_value_log1p_cannot_take_leaves_everything_as_it_was(name):
    ds = local_handles(name)
    model.set_gate(ds, "CD8", GATE, model.get_gate(ds, "CD8")["default_high"])
    rows = pickle.loads(model._store(name).get_state())
    rows[0] = {**rows[0], "gate_start": -5.0}      # a scaled matrix's value
    model._store(name).put_state(pickle.dumps(rows, protocol=4))
    stored = model._store(name).get_state()
    done = rescale.convert(name, True)
    assert done["converted"] == 0 and "below -1" in done["reason"]
    assert model._store(name).get_state() == stored


@pytest.mark.parametrize("value", [0.0, 1e-3, 150.0, 999.0, 65535.0, 4e9])
def test_a_moved_value_comes_back_and_never_lands_below(value):
    up = rescale.move(value, True)
    assert up >= math.log1p(value) and up >= float(np.log1p(np.float32(value)))
    assert rescale.move(up, False) == pytest.approx(value, rel=1e-6, abs=1e-9)
    assert rescale.move(None, True) is None


def test_an_endpoint_a_float32_step_from_the_edge_is_the_edge():
    edge = float(np.log1p(np.float32(4000.0)))
    assert model._at_edge(math.log1p(4000.0), edge)
    assert not model._at_edge(edge * 0.999, edge)
    assert not model._at_edge(1.0, None)


def test_a_gate_on_area_stays_in_its_own_units(name):
    """log1p is applied to the markers alone: Area's gate is not moved (2026-12-14: 0-65536 read 0-11)."""
    ds = local_handles(name)
    model.set_gate(ds, "CD8", GATE, model.get_gate(ds, "CD8")["default_high"])
    state = pickle.loads(model._store(name).get_state())
    state.append({"channel": "Area", "gate_start": 0.0, "gate_end": 65536.0, "gate_active": False})
    model._store(name).put_state(pickle.dumps(state, protocol=4))

    features.apply(name, "X", True)
    rows = _rows(name)
    assert rows["Area"]["gate_start"] == 0.0 and rows["Area"]["gate_end"] == 65536.0
    assert rows["CD8"]["gate_start"] == pytest.approx(math.log1p(GATE))
