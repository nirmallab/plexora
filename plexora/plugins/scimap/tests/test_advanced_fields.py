"""The Advanced box and what a step cannot run without (user, 2026-12-28): `proximity=[...]` typed in the box was
refused with no way on, and a Proximity score with no cell types chosen offered Run."""
import json
import pathlib
import shutil
import subprocess

import anndata as ad
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import advanced, tools
from plexora.plugins.scimap.tests.test_proximity_chance import _work

STATIC = pathlib.Path(__file__).resolve().parents[1] / "static"
WORK = {"images": ["a", "b"], "image_column": "imageid", "markers": ["CD3", "CD8"],
        "columns": [{"name": "ct", "kind": "categorical", "categories": ["B cell", "CD8/T", "Tumor"], "n": 3},
                    {"name": "imageid", "kind": "categorical", "categories": ["a", "b"], "n": 2}]}


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    rng, n = np.random.default_rng(1), 240
    obs = pd.DataFrame({"X_centroid": rng.uniform(0, 200, n), "Y_centroid": rng.uniform(0, 200, n),
                        "imageid": pd.Categorical(np.repeat(["a", "b"], n // 2)),
                        "ct": pd.Categorical(np.tile(["B cell", "CD8/T", "Tumor"], n // 3))},
                       index=[f"c{i}" for i in range(n)])
    path = tmp_path_factory.mktemp("adv") / "t.h5ad"
    ad.AnnData(rng.random((n, 2)).astype("float32"), obs=obs, var=pd.DataFrame(index=["CD3", "CD8"])).write_h5ad(path)
    return _work(str(path))


def _check(work, tool, text, params=None):
    params = {"source": "ct", **(params or {})}

    def run(settings):
        return tools.effective(tool, settings, work, {"cells": []}, "c1")["kwargs"]

    try:
        form = run(params)
    except ValueError:
        form = {}
    key = advanced.analysis(tool, params)
    return advanced.check(tool, key, text, form, advanced.placer(tool, params, run))


def test_typed_cell_types_can_go_in_their_field(work):
    error = _check(work, "proximity", "proximity = ['Tumor', 'CD8/T']")["errors"][0]
    assert error["move"] == {"field": "types", "label": "Cell types", "value": ["Tumor", "CD8/T"]}
    assert error["message"] == "proximity is set by the Cell types field above."


def test_a_name_the_column_lacks_is_said(work):
    error = _check(work, "proximity", "proximity = ['celltypeA', 'Tumor']")["errors"][0]
    assert "move" not in error and "celltypeA is not a cell type of ct; it has B cell, CD8/T, Tumor." in error["message"]


def test_a_value_the_field_does_not_pass_as_typed_is_not_offered(work):
    chosen = {"types": ["Tumor", "CD8/T"]}
    assert _check(work, "proximity", "radius = 55", chosen)["errors"][0]["move"]["value"] == 55
    for tool, line in (("proximity", "radius = 0"), ("proximity", "radius = [1, 2]"), ("aggregates", "purity = 0.6")):
        error = _check(work, tool, line, chosen)["errors"][0]
        assert "move" not in error, line
    # A radius typed before the cell types are chosen: refused for them, so nothing is said of the radius.
    assert _check(work, "proximity", "radius = 55")["errors"][0]["message"].endswith("Change it there.")


def test_an_argument_no_field_holds_is_said_to_be_fixed(work):
    said = _check(work, "proximity", "graphMethod = 'knn'", {"types": ["Tumor", "CD8/T"]})["errors"][0]["message"]
    assert said == "graphMethod is fixed by this step (radius): it cannot be changed here."


def test_every_step_offers_only_what_it_would_pass(work):
    """Each argument a field sets, typed as the step passes it now: offered, or refused in words."""
    for tool in ("distance", "interaction", "neighborhoods", "proximity", "aggregates", "fold_change", "cluster"):
        params = {"source": "ct", "types": ["Tumor", "CD8/T"], "by": "imageid", "from": ["a"]}
        kwargs = tools.effective(tool, params, work, {"cells": []}, "c1")["kwargs"]
        for argument in set(advanced.FIELD_ARGS[tool]) & set(kwargs):
            error = _check(work, tool, f"{argument} = {kwargs[argument]!r}", params)["errors"][0]
            assert error["message"].startswith(f"{argument} is ")
            if "move" in error:
                assert error["move"]["value"] == kwargs[argument]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_a_step_says_what_it_waits_for():
    script = f"""
const fs = require("fs"), vm = require("vm");
const box = {{ console, setTimeout, clearTimeout, document: {{ addEventListener() {{}}, createElement: () => ({{ style: {{}} }}) }} }};
box.window = box; box.addEventListener = () => {{}};
box.ScimapDom = {{ h: () => ({{}}), icon: () => ({{}}), button: () => ({{}}) }};
vm.createContext(box);
for (const f of ["scimapCells.js", "scimapFollow.js"]) vm.runInContext(fs.readFileSync("{STATIC}/" + f, "utf8"), box);
const tools = {json.dumps({"proximity": {"fields": tools.TOOLS["proximity"]["fields"]}})};
const work = {json.dumps(WORK)};
const say = (types, categories) => {{
    const cell = {{ tool: "proximity", params: {{ source: "ct", types }}, choices: {{ source: ["ct"] }} }};
    const w = Object.assign({{}}, work, categories ? {{ columns: categories }} : {{}});
    return [box.ScimapCells.needs(cell, {{ tools, work: w }}),
            (box.ScimapFollow.settings(tools.proximity, cell.params, w, cell).find((r) => r[0] === "Cell types") || [])[1]];
}};
console.log(JSON.stringify([say(null), say(["Tumor"]), say(["Tumor", "gone"]), say(["Tumor", "CD8/T"]), say(null, [])]));
"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    wait = "Choose two or more cell types"
    assert json.loads(out.stdout) == [[wait, "None chosen"], [wait, "Tumor"], [wait, "Tumor, gone"],
                                      ["", "Tumor, CD8/T"], ["", "None chosen"]]
