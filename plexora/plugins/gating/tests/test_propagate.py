"""Propagate gates (server/propagate.py): the dataset's latest gate for a marker carried to its images.

The owner's walk (2026-12-14): gate on image 1, image 2 opens on image 1's gate and is fine-tuned there; back
on image 1 its own gate stands; image 4 opens on image 2's, the latest set.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

import plexora
from plexora import api
from plexora.plugins.gating.server import model, propagate
from tests import dataset_fixtures as fx
from tests.helpers import use_data_root

MARKERS = ["CD3", "CD8"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "root")
    (tmp_path / "root" / "config.json").write_text("{}", encoding="utf-8")
    return plexora.app.test_client()


def _table(path, seed, top=1000.0):
    rng = np.random.default_rng(seed)
    n = 200
    lines = ["CellID,X_centroid,Y_centroid," + ",".join(MARKERS)]
    for i in range(n):
        values = [rng.uniform(1, top) for _ in MARKERS]
        if i == 0:
            values = [top] * len(MARKERS)           # each column reaches `top`
        lines.append(f"{i + 1},{10 + i % 50},{20 + i // 50}," + ",".join(f"{v:.3f}" for v in values))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _cohort(tmp_path, names=("one", "two", "three", "four"), tops=None):
    specs = []
    for k, name in enumerate(names):
        image = fx.image(tmp_path / "images" / f"{name}.ome.tiff")
        table = _table(tmp_path / "tables" / f"{name}.csv", k, (tops or {}).get(name, 1000.0))
        specs.append({"image": str(image), "data": str(table), "name": name})
    plexora.create_dataset("Cohort", projects=specs)
    for name in names:
        api.update_project(name, roles={"cell_id": "CellID", "x": "X_centroid", "y": "Y_centroid"},
                           markers=MARKERS, single_image=True)
    return list(names)


def _save(client, name, marker, low, high):
    """The panel's save: its whole list, `marker` at (low, high), the rest as stored or at full range."""
    ds = api.project_data(name)
    ranges = model.default_ranges(ds)
    stored = {r["channel"]: (r["gate_start"], r["gate_end"]) for r in model.gate_rows(ds)}
    channels = {m: list(stored.get(m, ranges[m])) for m in ranges}
    channels[marker] = [low, high]
    response = client.post("/plugins/gating/save_gating_list", data=json.dumps(
        {"datasource": name, "filter": {}, "channels": channels}))
    assert response.status_code == 200


def _open(client, name):
    """What the panel does as it opens: propagate, then read its gates."""
    return client.post("/plugins/gating/propagate", data=json.dumps({"datasource": name})).get_json()


def _gate(name, marker):
    return model.active_gates(api.project_data(name)).get(marker)


def test_the_latest_gate_is_carried_and_an_images_own_gate_stands(client, tmp_path):
    _cohort(tmp_path)
    _save(client, "one", "CD3", 300.0, 900.0)

    assert _open(client, "two")["applied"] == {"CD3": "one"}
    assert _gate("two", "CD3") == pytest.approx((300.0, 900.0))
    _save(client, "two", "CD3", 350.0, 900.0)                   # fine-tuned on image 2

    assert _open(client, "one")["applied"] == {}                 # image 1 keeps what was set there
    assert _gate("one", "CD3") == pytest.approx((300.0, 900.0))

    assert _open(client, "four")["applied"] == {"CD3": "two"}   # the latest set: image 2's
    assert _gate("four", "CD3") == pytest.approx((350.0, 900.0))


def test_a_carried_gate_nobody_touched_takes_a_newer_one(client, tmp_path):
    _cohort(tmp_path)
    _save(client, "one", "CD3", 300.0, 900.0)
    _open(client, "three")
    _save(client, "two", "CD3", 400.0, 900.0)
    assert _open(client, "three")["applied"] == {"CD3": "two"}
    assert _gate("three", "CD3") == pytest.approx((400.0, 900.0))


def test_a_gate_open_at_the_top_stays_open_at_the_top(client, tmp_path):
    _cohort(tmp_path, tops={"two": 5000.0})
    top = model.default_ranges(api.project_data("one"))["CD3"][1]
    _save(client, "one", "CD3", 300.0, top)
    _open(client, "two")
    low, high = _gate("two", "CD3")
    assert low == pytest.approx(300.0)
    assert high == pytest.approx(model.default_ranges(api.project_data("two"))["CD3"][1])


def test_an_agents_gate_and_a_gate_cleared_by_hand_are_left_alone(client, tmp_path):
    from plexora.plugins.gating.server import provenance

    _cohort(tmp_path)
    provenance.record("two", "CD3", method="auto", status="proposed")
    _save(client, "three", "CD3", 200.0, 900.0)
    response = client.post("/plugins/gating/clear_gates", data=json.dumps({"datasource": "three",
                                                                           "markers": ["CD3"]}))
    assert response.status_code == 200
    _save(client, "one", "CD3", 300.0, 900.0)

    assert _open(client, "two")["applied"] == {}
    assert _open(client, "three")["applied"] == {}
    assert _gate("three", "CD3") is None


def test_switched_off_nothing_is_carried(client, tmp_path):
    _cohort(tmp_path)
    _save(client, "one", "CD3", 300.0, 900.0)
    off = client.post("/plugins/gating/propagate", data=json.dumps({"datasource": "two", "enabled": False}))
    assert off.get_json() == {"in_dataset": True, "enabled": False, "applied": {}}
    assert _open(client, "three")["applied"] == {}               # the switch is the dataset's
    assert client.get("/plugins/gating/propagate?datasource=four").get_json()["enabled"] is False
    on = client.post("/plugins/gating/propagate", data=json.dumps({"datasource": "two", "enabled": True}))
    assert on.get_json()["applied"] == {"CD3": "one"}


def test_nothing_crosses_scales(client, tmp_path):
    from plexora.api import features

    _cohort(tmp_path)
    features.apply("two", features_log=True)
    _save(client, "one", "CD3", 300.0, 900.0)
    assert _open(client, "two")["applied"] == {}


def test_an_image_outside_a_dataset_has_no_switch(client, tmp_path):
    image = fx.image(tmp_path / "images" / "solo.ome.tiff")
    plexora.create_project(image=str(image), data=str(_table(tmp_path / "solo.csv", 9)), name="solo")
    assert client.get("/plugins/gating/propagate?datasource=solo").get_json() == {
        "in_dataset": False, "enabled": False}
    assert _open(client, "solo")["applied"] == {}


def test_the_panels_first_save_of_its_defaults_is_nobodys_gate(client, tmp_path):
    _cohort(tmp_path)
    ranges = model.default_ranges(api.project_data("two"))
    client.post("/plugins/gating/save_gating_list", data=json.dumps(
        {"datasource": "two", "filter": {}, "channels": {m: list(r) for m, r in ranges.items()}}))
    _save(client, "one", "CD3", 300.0, 900.0)
    assert _open(client, "two")["applied"] == {"CD3": "one"}


def test_a_gate_set_while_the_carry_runs_is_kept(client, tmp_path, monkeypatch):
    """Carrying writes one marker at a time; a gate saved on the image meanwhile is the person's."""
    _cohort(tmp_path)
    _save(client, "one", "CD3", 300.0, 900.0)
    _save(client, "one", "CD8", 400.0, 900.0)
    real = model.set_gate

    def set_gate(ds, marker, low, high, **kw):
        out = real(ds, marker, low, high, **kw)
        monkeypatch.setattr(model, "set_gate", real)
        other = next(m for m in MARKERS if m != marker)
        _save(client, "two", other, 555.0, 900.0)
        set_gate.other = other
        return out

    monkeypatch.setattr(model, "set_gate", set_gate)
    applied = _open(client, "two")["applied"]
    assert set_gate.other not in applied
    assert _gate("two", set_gate.other)[0] == pytest.approx(555.0)
    assert len(applied) == 1


def _clear(client, name, markers=None):
    body = {"datasource": name, **({"markers": markers} if markers else {})}
    assert client.post("/plugins/gating/clear_gates", data=json.dumps(body)).status_code == 200


def test_a_cleared_gate_is_not_carried_to_the_next_image(client, tmp_path):
    """Owner, 2027-01-02: cleared on image 1, the gate was still put on image 2."""
    _cohort(tmp_path)
    _save(client, "one", "CD3", 300.0, 900.0)
    _save(client, "one", "CD8", 400.0, 900.0)
    _clear(client, "one", ["CD3"])
    assert _open(client, "two")["applied"] == {"CD8": "one"}
    _clear(client, "two")                                        # Clear all, where the gate was only carried
    assert _open(client, "three")["applied"] == {}
    assert _gate("three", "CD3") is None and _gate("three", "CD8") is None
    assert _gate("one", "CD8") == pytest.approx((400.0, 900.0))  # set by hand there: it stays


def test_a_gate_already_carried_goes_with_the_one_cleared(client, tmp_path):
    _cohort(tmp_path)
    _save(client, "one", "CD3", 300.0, 900.0)
    _open(client, "two")
    _open(client, "three")
    _save(client, "three", "CD8", 200.0, 900.0)
    _open(client, "two")
    _save(client, "two", "CD8", 250.0, 900.0)                    # image 2's own
    _clear(client, "one", ["CD3"])
    _clear(client, "three", ["CD8"])
    _open(client, "two")
    assert _gate("two", "CD3") is None
    assert _gate("two", "CD8") == pytest.approx((250.0, 900.0))
    _save(client, "four", "CD3", 500.0, 900.0)                   # a new gate is carried again
    assert _open(client, "two")["applied"] == {"CD3": "four"}


def test_a_carried_gate_changed_here_stays_when_its_source_is_cleared(client, tmp_path):
    _cohort(tmp_path)
    _save(client, "one", "CD3", 300.0, 900.0)
    _open(client, "two")
    _save(client, "two", "CD3", 350.0, 900.0)
    _clear(client, "one", ["CD3"])
    _open(client, "two")
    assert _gate("two", "CD3") == pytest.approx((350.0, 900.0))
