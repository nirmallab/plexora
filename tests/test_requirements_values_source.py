"""The "Expression values" row says which data it reads and what those values look like.

The requirements modal asks "Apply log normalisation" of a matrix it never named, so a user could
not tell whether the values were already logged (2026-12-22). The payload now carries
`featureValues`: for each matrix the row offers (`featureOptions`' values; `X` for a flat table),
`features.stored_values` -- the file (and the matrix inside it), the `values_kind` word and one line
on the stored values -- and the modal shows the current matrix's under the row, following the select.

Sampling reads the file, so it is done only when the form asks the features question.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
import tifffile

import plexora
from plexora.api import features
from plexora.server.models import data_model

from tests.helpers import entry, use_data_root

MODAL = (Path(__file__).resolve().parents[1] / "plexora" / "client" / "src" / "js" / "views"
         / "requirementsModal.js")


@pytest.fixture
def client(tmp_path, monkeypatch):
    """An image-only project, as in test_requirements_routes."""
    use_data_root(monkeypatch, tmp_path)
    for name in ("ball_tree", "source", "config", "seg", "zarray", "channels",
                 "metadata", "_loaded_source", "datasource"):
        if hasattr(data_model, name):
            monkeypatch.setattr(data_model, name, None)
    image = tmp_path / "image.ome.tif"
    tifffile.imwrite(image, np.zeros((2, 256, 256), dtype=np.uint8))
    (tmp_path / "config.json").write_text(
        json.dumps({"proj": entry("proj", dataset=None, src=str(image))}), encoding="utf-8")
    return plexora.app.test_client()


def _raw_csv(tmp_path, name="L712_cells_s1.csv"):
    """Raw intensities, as a quantification CSV holds them: right-skewed, a few hundred to a
    few thousand."""
    rng = np.random.default_rng(7)
    n = 300
    frame = {"CellID": np.arange(n, dtype=np.uint32),
             "X_centroid": rng.random(n) * 200, "Y_centroid": rng.random(n) * 200}
    for marker in ("CD3", "CD8", "PanCK", "DNA"):
        frame[marker] = rng.lognormal(6.6, 0.6, n) + 0.25
    path = tmp_path / name
    pl.DataFrame(frame).write_csv(path)
    return path


def _layered_h5ad(tmp_path, name="layered.h5ad"):
    """Raw counts in X, their log1p in a layer."""
    import anndata
    import pandas as pd

    rng = np.random.default_rng(3)
    n = 300
    counts = np.rint(rng.lognormal(6.0, 0.7, (n, 4))).astype(np.float32)
    adata = anndata.AnnData(X=counts, obs=pd.DataFrame(index=[f"c{i}" for i in range(n)]),
                            var=pd.DataFrame(index=["CD3", "CD8", "PanCK", "DNA"]),
                            layers={"log1p": np.log1p(counts)})
    adata.obsm["spatial"] = rng.random((n, 2)).astype(np.float32) * 100
    path = tmp_path / name
    adata.write_h5ad(path)
    return path


def _needs(client, tool="gating"):
    return client.get(f"/proj/tools/{tool}/requirements").get_json()


# --------------------------------------------------------------------------
# The payload
# --------------------------------------------------------------------------

def test_a_csv_names_its_file_and_says_its_values_look_raw(client, tmp_path):
    client.post("/proj/requirements", json={"data": str(_raw_csv(tmp_path))})
    needs = _needs(client)

    assert any(r["key"] == "features" for r in needs["confirm"])
    assert list(needs["featureValues"]) == ["X"]
    described = needs["featureValues"]["X"]
    assert described["source"] == "L712_cells_s1.csv"
    assert described["kind"] == "raw"
    assert described["says"].startswith("Values as stored look raw: median ")
    assert 300 < described["p50"] < 2000
    assert ", up to " in described["says"]


def test_an_anndata_names_each_matrix_and_tells_raw_from_logged(client, tmp_path):
    client.post("/proj/requirements", json={"data": str(_layered_h5ad(tmp_path))})
    needs = _needs(client)

    values = needs["featureValues"]
    assert list(values) == [o["value"] for o in needs["featureOptions"]] == ["X", "layer:log1p"]
    assert values["X"]["source"] == "layered.h5ad · X"
    assert values["X"]["kind"] == "raw"
    assert values["layer:log1p"]["source"] == 'layered.h5ad · layers["log1p"]'
    assert values["layer:log1p"]["kind"] == "logged"
    assert values["layer:log1p"]["says"].startswith("Values as stored look already logged: ")


def test_a_log_layer_is_suggested_until_the_question_is_answered(client, tmp_path):
    client.post("/proj/requirements", json={"data": str(_layered_h5ad(tmp_path))})
    needs = _needs(client)
    assert needs["featureSource"] == "X"
    assert needs["featureSuggested"] == "layer:log1p"

    client.post("/proj/requirements", json={"tool": "gating", "features_layer": "X",
                                            "features_log": True, "confirm": ["features"]})
    assert _needs(client)["featureSuggested"] is None


def test_a_flat_table_has_no_layer_to_suggest(client, tmp_path):
    client.post("/proj/requirements", json={"data": str(_raw_csv(tmp_path))})
    assert _needs(client)["featureSuggested"] is None


@pytest.mark.parametrize("source, kinds, wanted", [
    ("X", {"X": "raw", "layer:log": "logged"}, "layer:log"),
    ("X", {"X": "raw", "layer:counts": "raw", "layer:norm": "logged"}, "layer:norm"),
    # Two logged layers: the one named as a log, else nobody can tell.
    ("X", {"X": "raw", "layer:norm": "logged", "layer:log1p": "logged"}, "layer:log1p"),
    ("X", {"X": "raw", "layer:a": "logged", "layer:b": "logged"}, None),
    # A name the values contradict, and one they could not be read for.
    ("X", {"X": "raw", "layer:log": "raw"}, None),
    ("X", {"X": None, "layer:log": None}, "layer:log"),
    # X is logged already: only a layer named as a log replaces it.
    ("X", {"X": "logged", "layer:norm": "logged"}, None),
    ("X", {"X": "logged", "layer:log": "logged"}, "layer:log"),
    # A layer somebody picked at import stays.
    ("layer:norm", {"X": "raw", "layer:norm": "logged", "layer:log": "logged"}, None),
    ("X", {"X": "raw"}, None),
])
def test_which_layer_is_suggested(monkeypatch, source, kinds, wanted):
    monkeypatch.setattr(features, "options", lambda project: [{"value": v, "label": v} for v in kinds])
    record = SimpleNamespace(feature_source=source)
    assert features.suggested_layer(record, {v: {"kind": k} for v, k in kinds.items()}) == wanted


def test_nothing_is_sampled_when_the_form_does_not_ask_about_values(client, monkeypatch):
    """An image-only project's form asks for the table, not the values."""
    monkeypatch.setattr(features, "stored_values",
                        lambda *a, **k: pytest.fail("sampled a matrix nobody asked about"))
    needs = _needs(client)

    assert not any(r["kind"] == "features" for r in needs["missing"] + needs["confirm"])
    assert needs["featureValues"] == {}


def test_a_confirmed_answer_is_not_described_again(client, tmp_path):
    client.post("/proj/requirements", json={"data": str(_raw_csv(tmp_path))})
    client.post("/proj/requirements", json={"tool": "gating", "features_layer": "X",
                                            "features_log": True, "confirm": ["features"]})

    assert _needs(client)["featureValues"] == {}


# --------------------------------------------------------------------------
# The wording
# --------------------------------------------------------------------------

def _record(src="C:/data/cells.csv", kind="csv", layer=None, table=None):
    structural = kind in ("anndata", "spatialdata")
    dataset = SimpleNamespace(src=src, table=table, type=kind,
                              features={"layer": layer} if layer else {}, columns=None)
    return SimpleNamespace(dataset=dataset, columns_are_structural=structural, source_kind=kind,
                           feature_source=f"layer:{layer}" if layer else "X")


def _stored(monkeypatch, record, samples):
    monkeypatch.setattr(features, "sample", lambda project, source, n, seed=0: samples)
    return features.stored_values(record)


def test_raw_values_are_given_as_a_median_and_a_top(monkeypatch):
    out = _stored(monkeypatch, _record(), {"CD3": np.array([100.0, 717.0, 65535.0])})
    assert out["source"] == "cells.csv"
    assert out["kind"] == "raw"
    assert out["says"] == "Values as stored look raw: median 717, up to 65,535"


def test_logged_values_are_given_as_their_range(monkeypatch):
    rng = np.random.default_rng(0)
    samples = {m: rng.normal(7.0, 1.0, 400) for m in ("a", "b", "c", "d")}
    samples["a"][:2] = (0.5, 11.0)
    out = _stored(monkeypatch, _record(r"C:\runs\s1.h5ad", "anndata", layer="log"), samples)
    assert out["source"] == 's1.h5ad · layers["log"]'
    assert out["kind"] == "logged"
    assert out["says"] == "Values as stored look already logged: 0.5–11"


def test_scaled_values_say_so(monkeypatch):
    out = _stored(monkeypatch, _record(), {"a": np.array([-2.13, 0.0, 1.5, 5.32])})
    assert out["kind"] == "scaled"
    assert out["says"] == "Values as stored look scaled (some negative): -2.1 to 5.3"


def test_a_matrix_that_cannot_be_read_here_still_names_its_file(monkeypatch):
    out = _stored(monkeypatch, _record("node://lab/data/cells.zarr/", "spatialdata", table="table"),
                  {})
    assert out["source"] == "cells.zarr · table · X"
    assert out["kind"] is None and out["says"] is None


# --------------------------------------------------------------------------
# The modal
# --------------------------------------------------------------------------

_RENDER = r"""
const fs = require("fs");
const vm = require("vm");
const setup = JSON.parse(process.argv[2]);

class Elem {
    constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {};
        this.hidden = false; this.disabled = false; this.className = ""; this._text = ""; this.title = "";
        const cls = new Set(); this.classList = { add: (...c) => c.forEach((x) => cls.add(x)) }; this._q = {}; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    appendChild(c) { this.children.push(c); return c; }
    append(...cs) { cs.forEach((c) => this.appendChild(typeof c === "string" ? Object.assign(new Elem("#text"), { _text: c }) : c)); }
    replaceChildren(...cs) { this.children = []; this.append(...cs); }
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
    fire(t) { (this.listeners[t] || []).forEach((f) => f({})); }
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
    set textContent(v) { this._text = String(v); this.children = []; }
    set innerHTML(v) {}
    // The dialog's fixed parts, one stand-in per selector.
    querySelector(sel) { return this._q[sel] || (this._q[sel] = new Elem("div")); }
    showModal() {} close() {} remove() {}
}
class Option extends Elem {
    constructor(text, value) { super("option"); this._text = text; this.value = value; }
}
const walk = (n, f) => { const out = []; const go = (x) => { if (f(x)) out.push(x); x.children.forEach(go); }; go(n); return out; };
const window = { addEventListener() {}, dispatchEvent() {} };
const body = new Elem("body");
const sandbox = { window, document: { createElement: (t) => new Elem(t), body }, Option, console,
    CustomEvent: class { constructor(t, d) { this.type = t; this.detail = d; } },
    fetch: async () => ({ ok: true, json: async () => ({}) }), plexoraUrl: (p) => "/" + p };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox, { filename: process.argv[1] });

window.PlexoraRequirements.collect("proj", setup.needs);
const dialog = body.children[0];
const root = dialog.querySelector(".requirements-body");
const line = walk(root, (n) => n.className === "requirement-values field-hint")[0];
const part = (cls) => walk(line, (n) => n.className === cls)[0];
const snap = () => ({ hidden: line.hidden, source: part("requirement-values-source").textContent,
    title: part("requirement-values-source").title, says: part("requirement-values-says").textContent,
    saysHidden: part("requirement-values-says").hidden });
const out = [snap()];
const select = walk(root, (n) => n.tagName === "SELECT")[0];
if (select && setup.pick) { select.value = setup.pick; select.fire("change"); out.push(snap()); }
if (setup.controls) out.push({ matrix: select.value, log: walk(root, (n) => n.type === "checkbox")[0].checked });
process.stdout.write(JSON.stringify(out));
"""


def _render(needs, pick=None, controls=False):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", _RENDER, str(MODAL), json.dumps({"needs": needs, "pick": pick,
                                                                        "controls": controls})],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def _form(**extra):
    return {"tool": "gating", "label": "Thresholding", "missing": [], "optional": [],
            "confirm": [{"key": "features", "kind": "features", "label": "Expression values",
                         "optional": False, "role": None}],
            "featureLog": True, **extra}


def test_the_modal_shows_the_file_and_the_values_under_the_switch():
    raw = "Values as stored look raw: median 717, up to 65,535"
    first = _render(_form(featureOptions=[], featureSource="X", featureValues={
        "X": {"source": "L712_s1.csv", "kind": "raw", "says": raw}}))[0]
    assert first == {"hidden": False, "source": "L712_s1.csv", "title": "L712_s1.csv",
                     "says": raw, "saysHidden": False}


def test_the_line_follows_the_matrix_select():
    logged = "Values as stored look already logged: 4.7–10"
    steps = _render(_form(
        featureOptions=[{"value": "X", "label": "X"}, {"value": "layer:log", "label": 'layers["log"]'}],
        featureSource="X", featureValues={
            "X": {"source": "a.h5ad · X", "kind": "raw", "says": "Values as stored look raw: median 9"},
            "layer:log": {"source": 'a.h5ad · layers["log"]', "kind": "logged", "says": logged}}),
        pick="layer:log")
    assert steps[0]["source"] == "a.h5ad · X"
    assert steps[1]["source"] == 'a.h5ad · layers["log"]' and steps[1]["says"] == logged


def test_the_form_opens_on_the_suggested_log_layer_with_the_switch_off():
    form = _form(featureOptions=[{"value": "X", "label": "X"},
                                 {"value": "layer:log", "label": 'layers["log"]'}],
                 featureSource="X", featureValues={
                     "X": {"source": "a.h5ad · X", "kind": "raw", "says": "raw"},
                     "layer:log": {"source": 'a.h5ad · layers["log"]', "kind": "logged", "says": "logged"}})
    line, controls = _render({**form, "featureSuggested": "layer:log"}, controls=True)
    assert line["source"] == 'a.h5ad · layers["log"]'
    assert controls == {"matrix": "layer:log", "log": False}
    assert _render(form, controls=True)[1] == {"matrix": "X", "log": True}


def test_an_unreadable_matrix_shows_only_its_file_and_an_older_server_nothing():
    only_file = _render(_form(featureOptions=[], featureSource="X", featureValues={
        "X": {"source": "cells.zarr · X", "kind": None, "says": None}}))[0]
    assert only_file["hidden"] is False and only_file["source"] == "cells.zarr · X"
    assert only_file["saysHidden"] is True

    older = _render(_form(featureOptions=[], featureSource="X"))[0]
    assert older["hidden"] is True
