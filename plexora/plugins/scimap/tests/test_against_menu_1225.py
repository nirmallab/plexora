"""Compare groups' Against (2026-12-25): the groups of the column compared, as a menu; a baseline the new column does
not have is cleared; Paired by and Adjusted for say None, not Automatic, when nothing is chosen."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import tools

JS = (Path(__file__).resolve().parents[1] / "static" / "scimapCells.js").read_text(encoding="utf-8")


def _field(tool, name):
    return next(f for f in tools.TOOLS[tool]["fields"] if f["name"] == name)


def test_against_lists_the_groups_of_the_column_compared():
    for tool in ("compare", "mixed_model"):
        f = _field(tool, "reference")
        assert (f["kind"], f["of"], f["placeholder"]) == ("category", "by", "Not set")
        assert f["optional"] and f["default"] is None


def test_nothing_chosen_reads_none():
    for tool, name in (("compare", "pair"), ("compare", "strata"), ("mixed_model", "covariate")):
        assert _field(tool, name)["placeholder"] == "None"


def _between(start, end):
    i = JS.index(start)
    return JS[i:JS.index(end, i)]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_changing_the_column_clears_a_baseline_it_does_not_have():
    items = _between("function categoryItems(", "/** One label of a column")
    setter = _between("const set = (value, immediate) => {", "const value = values[field.name] ?? field.default;")
    form = [_field("compare", "by"), _field("compare", "reference")]
    script = f"""
const stainsOf = () => new Set();
{items}
const work = {{ columns: [{{ name: "MMR", categories: ["dMMR", "pMMR"] }}, {{ name: "TIL", categories: ["Absent", "Mild"] }},
  {{ name: "MMR2", categories: ["pMMR", "other"] }}] }};
const out = [];
for (const [reference, to] of [["pMMR", "TIL"], ["pMMR", "MMR2"], [null, "TIL"]]) {{
  const field = {json.dumps(form[0])}, cell = {{ id: "c", tool: "compare", choices: {{ by: ["MMR", "TIL", "MMR2"] }} }};
  const values = {{ by: "MMR", reference }}, refresh = () => {{}};
  const ctx = {{ work, tools: {{ compare: {{ fields: {json.dumps(form)} }} }}, setParams: (id, p) => out.push(p) }};
  {setter}
  set(to, true);
}}
console.log(JSON.stringify(out));
"""
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [{"by": "TIL", "reference": None}, {"by": "MMR2"}, {"by": "TIL"}]
