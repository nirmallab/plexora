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


_PAGE = f"""
const fs = require("fs"), vm = require("vm");
const box = {{ console, setTimeout, clearTimeout, document: {{ addEventListener() {{}}, createElement: () => ({{ style: {{}} }}) }} }};
box.window = box; box.addEventListener = () => {{}};
box.ScimapDom = {{ h: () => ({{}}), icon: () => ({{}}), button: () => ({{}}) }};
vm.createContext(box);
for (const f of ["scimapFunction.js", "scimapCells.js", "scimapFollow.js"]) vm.runInContext(fs.readFileSync("{STATIC}/" + f, "utf8"), box);
const work = {json.dumps(WORK)};
"""


def _node(script):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    out = subprocess.run(["node", "-e", _PAGE + script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_step_says_what_it_waits_for():
    script = f"""
const tools = {json.dumps({"proximity": {"fields": tools.TOOLS["proximity"]["fields"]}})};
const say = (types, categories) => {{
    const cell = {{ tool: "proximity", params: {{ source: "ct", types }}, choices: {{ source: ["ct"] }} }};
    const w = Object.assign({{}}, work, categories ? {{ columns: categories }} : {{}});
    return [box.ScimapCells.needs(cell, {{ tools, work: w }}),
            (box.ScimapFollow.settings(tools.proximity, cell.params, w, cell).find((r) => r[0] === "Cell types") || [])[1]];
}};
console.log(JSON.stringify([say(null), say(["Tumor"]), say(["Tumor", "gone"]), say(["Tumor", "CD8/T"]), say(null, [])]));
"""
    wait = "Choose two or more cell types"
    assert _node(script) == [[wait, "None chosen"], [wait, "Tumor"], [wait, "Tumor, gone"],
                                      ["", "Tumor, CD8/T"], ["", "None chosen"]]


def _needs(tool, cases, fields=None):
    """What each cell of `cases` waits for, and its row in the side panel."""
    held = json.dumps({tool: {"fields": fields or tools.TOOLS[tool]["fields"]}})
    return _node(f"""
const tools = {held};
console.log(JSON.stringify({json.dumps(cases)}.map((c) => {{
    const cell = Object.assign({{ tool: "{tool}" }}, c), own = box.ScimapFunction.toolOf(cell, tools);
    const p = c.function ? c.params.arguments || {{}} : c.params;
    const none = box.ScimapFollow.settings(own, p, work, cell).filter((r) => /^(None chosen|Not set)$/.test(r[1])).map((r) => r[0]);
    return [box.ScimapCells.needs(cell, {{ tools, work }}), none];
}})));
""")


def test_gradients_and_hotspots_wait_for_their_choice():
    source = {"choices": {"source": ["ct"]}}
    assert _needs("gradients", [{"params": {"source": "ct"}, **source},
                                {"params": {"source": "ct", "reference": ["Tumor"]}, **source}]) == [
        ["Choose the structure", ["Structure"]], ["", []]]
    assert _needs("hotspots", [{"params": {"source": "ct"}, **source},
                               {"params": {"what": "marker"}, **source},
                               {"params": {"what": "marker", "marker": ["CD3"]}, **source}]) == [
        ["", []], ["Choose the markers to map", ["Markers"]], ["", []]]


def test_genes_are_asked_for_on_counts_and_not_on_an_image():
    from plexora.plugins.scimap.server import modes

    def fields(mode):
        tool = {"id": "gradients", **tools.TOOLS["gradients"]}
        return modes._for_mode(modes._worded(tool, mode, {}), mode)["fields"]  # noqa: SLF001

    case = [{"params": {"source": "ct", "reference": ["Tumor"]}, "choices": {"source": ["ct"]}}]
    assert _needs("gradients", case, fields("imaging")) == [["", []]]
    assert _needs("gradients", case, fields("st-cell")) == [["Choose the genes to measure", ["Genes"]]]
    genes = next(f for f in fields("st-cell") if f["name"] == "markers")
    assert "need_only" not in genes and "Leave empty" not in genes["help"]


def test_every_function_step_waits_for_what_it_requires():
    from plexora.plugins.scimap.server import functionstep

    own = tools.TOOLS["function"]["fields"]
    assert _needs("function", [{"params": {}}], own)[0][0] == "Choose a function"
    seen = 0
    for key in sorted(functionstep.offered()):
        fields = [{**f, **({"choices": ["ct"]} if f["kind"] in ("column", "columns") else {})}
                  for f in functionstep.fields(key)]
        asked = [f for f in fields if f["required"]]
        assert all(f["need"] == 1 and f["need_text"] and f["placeholder"] for f in asked), key
        given = {f["name"]: ["ct"] if f["kind"] == "columns" else ["CD3"] if f["kind"] == "markers" else "ct" for f in asked}
        fn = {"key": key, "name": key, "fields": fields, "defaults": {}}
        empty, full = _needs("function", [{"params": {"function": key, "arguments": a}, "function": fn}
                                          for a in ({}, given)], own)
        assert full == ["", []], key
        if asked:
            seen += 1
            assert empty[0] == f"Set {asked[0]['label']} first", key
            # A column the notebook would choose itself is not waited for.
            columns = {f["name"]: "ct" for f in asked if f["kind"] == "column"}
            if len(columns) == len(asked):
                assert _needs("function", [{"params": {"function": key}, "function": {**fn, "defaults": columns}}],
                              own)[0][0] == ""
        else:
            assert empty[0] == "", key
    assert seen >= 15


def test_cell_types_and_their_markers_are_written_as_a_mapping():
    """Annotate cells takes each type's markers: a plain list of markers could never run it."""
    from plexora.plugins.scimap.server import functionstep

    field = next(f for f in functionstep.fields("sc.annotateCells") if f["name"] == "markers")
    assert field["kind"] == "literal"
    assert functionstep._coerce(field, field["placeholder"]) == {"T cell": ["CD3D"]}  # noqa: SLF001
    assert functionstep._coerce(field, "~/sets.gmt") == "~/sets.gmt"  # noqa: SLF001
    assert next(f for f in functionstep.fields("sc.markerScore") if f["name"] == "features")["kind"] == "markers"
