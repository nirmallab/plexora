"""Long sample names stay tellable apart (owner, 2026-12-24).

Cut at the end, samples named after their slide, cohort and date all read "HTMA427_…". `ScimapUi.apart` finds where
each name starts to differ from the others; `nameParts` lets the shared start give way first.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_HARNESS = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} }, addEventListener() {} };
global.document = { addEventListener() {}, getElementById() { return null; }, body: {} };
eval(fs.readFileSync(process.argv[1], "utf8"));
const names = JSON.parse(process.argv[2]);
const cut = window.ScimapUi.apart(names);
process.stdout.write(JSON.stringify(names.map((n) => n.slice(cut[n]))));
"""


def _tails(*names):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapUi.js"), json.dumps(names)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_names_that_differ_at_the_end_keep_their_end():
    slide = "HTMA427_Melanoma_CohortB_2026-11-04_registered_"
    assert _tails(slide + "Sample_001", slide + "Sample_002") == ["Sample_001", "Sample_002"]


def test_each_name_is_compared_with_its_nearest():
    got = _tails("CohortA_Melanoma_InSitu_01", "CohortA_Melanoma_InSitu_02", "CohortB_Tonsil_Control_01", "CohortB_Tonsil_Control_02")
    assert got == ["InSitu_01", "InSitu_02", "Control_01", "Control_02"]


def test_what_differs_in_the_middle_is_shown_from_there():
    assert _tails("Scan_LSP11385_P07_registered_stitched", "Scan_LSP11385_P12_registered_stitched") == [
        "P07_registered_stitched", "P12_registered_stitched"]


def test_a_list_of_long_names_is_wide_enough_to_read_them():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    ask = _HARNESS.split("const names")[0] + "process.stdout.write(JSON.stringify(JSON.parse(process.argv[2]).map((n) => window.ScimapUi.widthFor(1, [n]))));"
    names = ["MMR", "proximity_CD8Tcell_Macrophage_1more_b70: the zone, against chance", "x" * 200]
    done = subprocess.run([node, "-e", ask, str(STATIC / "scimapUi.js"), json.dumps(names)], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    short, long, longest = json.loads(done.stdout)
    assert short == 280 and long > 450 and longest == 480


_FIELD = """
const fs = require("fs");
const h = (tag, attrs, ...kids) => {
    const node = { tag, kids: kids.filter((k) => k !== null && k !== undefined), hidden: false, append(...more) { this.kids.push(...more); } };
    Object.defineProperty(node, "textContent", { set(v) { node.kids = v === "" ? [] : [v]; }, get() { return node.kids.map((k) => (k.kids ? k.textContent : k)).join(""); } });
    return node;
};
global.window = { ScimapDom: { h, icon: () => null, button() {}, n() {} }, addEventListener() {} };
global.document = { addEventListener() {}, getElementById() { return null; }, body: {} };
eval(fs.readFileSync(process.argv[1], "utf8"));
const names = JSON.parse(process.argv[2]);
const cut = window.ScimapUi.apart(names);
const field = window.ScimapUi.field({ label: "Spatial step", onOpen() {} });
process.stdout.write(JSON.stringify(names.map((n) => {
    field.set(n, 0, cut[n]);
    const text = field.node.kids[0];
    return { whole: text.textContent, parts: text.kids[0].kids ? text.kids[0].kids.map((k) => k.textContent) : [text.kids[0]] };
})));
"""


def test_the_closed_field_keeps_the_end_that_tells_two_results_apart():
    """A step's zone and its zone against chance read the same once chosen: both were cut at the end."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    base = "proximity_CD8Tcell_Macrophage_1more_b70_Epi_c51f"
    names = [base, base + ": the zone, against chance", "MMR"]
    done = subprocess.run([node, "-e", _FIELD, str(STATIC / "scimapUi.js"), json.dumps(names)], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    assert [g["whole"] for g in got] == names
    assert got[0]["parts"][-1] != got[1]["parts"][-1] and got[1]["parts"][-1].endswith("against chance")
    assert got[2]["parts"] == ["MMR"]
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert "field.set(shown(value), 0, cuts[shown(value)])" in cells


def test_short_single_and_unlike_names_stay_whole():
    assert _tails("Sample_1", "Sample_2") == ["Sample_1", "Sample_2"]
    alone = "HTMA427_Melanoma_CohortB_2026-11-04"
    assert _tails(alone) == [alone]
    assert _tails(alone, alone, "Tonsil_Control_section_two") == [alone, alone, "Tonsil_Control_section_two"]


def test_a_name_that_starts_another_still_shows_something():
    base = "HTMA427_Melanoma_CohortB_scan"
    first, second = _tails(base, base + "_2")
    assert first and second and first != second


_PLOT = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} } };
global.document = { getElementById() { return null; }, querySelector() { return null; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const fig = { data: [{ type: "heatmap", colorscale: [[0, "#440154"], [1, "#fde725"]] }],
    layout: { xaxis: { title: { text: process.argv[2] } }, yaxis: { title: { text: "Ecad" } } } };
process.stdout.write(JSON.stringify(window.ScimapGate.pairs.squared(fig, { width: 300, height: 300, margin: {} }, [0, 1], [0, 1])));
"""


def test_the_two_marker_plot_has_no_numbers_for_a_name_to_run_into():
    """"Ecad" was written over the axis's own numbers (owner, 2026-12-24): the plot is a frame with two names."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    long = "Phospho-HistoneH3_Ser10_AF647_cycle12_background_subtracted_012"
    done = subprocess.run([node, "-e", _PLOT, str(STATIC / "scimapGate.js"), long], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    fig = json.loads(done.stdout)
    for axis in ("xaxis", "yaxis"):
        assert fig["layout"][axis]["showticklabels"] is False and fig["layout"][axis]["mirror"] is True
    assert fig["layout"]["yaxis"]["title"]["text"] == "Ecad"
    title = fig["layout"]["xaxis"]["title"]["text"]
    assert len(title) <= 36 and title.startswith("Phospho") and title.endswith("_012")
    assert fig["data"][0]["colorscale"][0][1] != "#440154"
