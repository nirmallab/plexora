"""Where to click next (static/scimapCue.js): one shimmer, in a pause, through the words of the one thing that comes next."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"
SOURCE = (STATIC / "scimapCue.js").read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# A place on the page is its selector here: `has` lists the selectors a root answers.
SETUP = """
const window = { setInterval: () => 0 };
const root = (...has) => ({ querySelector: (s) => { const hit = has.find((x) => s.includes(x)); return hit ? { hit, dataset: { needs: "genes" }, querySelector: () => null } : null; } });
const step = (id, done, node, after, failed) => ({ id, done, failed: !!failed, node, after: after || root() });
"""


def _run(expression):
    code = SETUP + SOURCE + "\nconst C = window.ScimapCue; const kinds = (at) => C.find(at).map((t) => t.kind);"
    code += "\nprocess.stdout.write(JSON.stringify(" + expression + "));"
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_it_waits_for_a_pause_and_stops_after_two():
    def due(**kw):
        return _run("C.due(" + json.dumps({"now": 100_000, "moved": 98_000, "shown": 0, "last": 0, "known": 0, **kw}) + ")")

    assert due() is True
    assert due(moved=99_500) is False                    # still doing something
    assert due(wait=5000) is False                       # a result is read first
    assert due(shown=1, last=95_000) is False            # not again at once
    assert due(shown=1, last=80_000) is True
    assert due(shown=2, last=10_000) is False            # left on purpose, left alone
    assert due(known=8) is False                         # known: a longer pause
    assert due(known=8, moved=90_000) is True
    assert due(known=8, moved=90_000, shown=1, last=10_000) is False


def test_the_notebook_shows_the_missing_setting_then_run_then_the_next_step():
    assert _run('kinds({ steps: [step("a", false, root("[data-needs]", "field:genes", "[data-run]:not"))] })') == ["field", "run"]
    assert _run('kinds({ steps: [step("a", false, root("[data-run]:not"))] })') == ["run"]
    assert _run('kinds({ steps: [step("a", true, root(), root(".sm-next-step"))] })') == ["next"]
    # A result with steps after it has its next step already; a failed step is not pushed to fail again.
    assert _run('kinds({ steps: [step("a", true, root(), root(".sm-next-step")), step("b", false, root("[data-run]:not"), null, true)] })') == []
    # The step chosen comes first.
    order = _run('C.find({ selected: "b", steps: [step("a", false, root("[data-run]:not")), step("b", false, root("[data-opens]:not"))] }).map((t) => t.kind)')
    assert order == ["open", "run"]
    assert _run('kinds({ root: root(".sm-suggest"), steps: [] })') == ["start"]


def test_a_dialog_has_none_and_a_sheet_its_own():
    assert _run('kinds({ dialog: true, steps: [step("a", false, root("[data-run]:not"))] })') == []
    assert _run('kinds({ sheet: root("[data-cue=image]", ".sm-rg-drop"), steps: [] })') == ["roi-image", "roi-drop"]
    assert _run('kinds({ sheet: root(".sm-rg-save"), steps: [step("a", false, root("[data-run]:not"))] })') == ["roi-save"]
    assert _run('kinds({ sheet: root(".sb-use.is-primary"), steps: [] })') == ["subset-use"]


def test_a_subset_is_led_from_its_first_condition_to_its_use():
    def panel(*has):
        inner = "root(" + ", ".join(json.dumps(x) for x in has) + ")"
        return _run("kinds({ steps: [], sheet: { querySelector: (s) => (s.includes('.sbb:not') ? " + inner + " : null) } })")

    done = ".sbb-foot .sbb-btn.is-primary:not"
    assert panel("[data-cue=first]", done) == ["subset-choose"]                 # never Done before there is a condition
    assert panel(".sbb-kinds", ".sbb-steprow", done) == ["subset-pick"]
    assert panel(".is-primary:disabled", "[data-cue=value]") == ["subset-value"]
    assert panel(done) == ["subset-condition"]


def test_an_outline_is_named_before_anything_else_and_a_rule_is_entered():
    assert _run('kinds({ over: root(".sm-rg-namer"), sheet: root(".sm-rg-save"), steps: [] })') == ["roi-name"]
    assert _run('kinds({ sheet: root("#ctb-chooser", "#ctb-cGo"), steps: [] })')[:1] != ["types-enter"]
    assert _run('kinds({ sheet: root("#ctb-cGo:not(.idle)", "#ctb-pp"), steps: [] })') == ["types-enter", "types-fix"]
    assert _run('kinds({ sheet: root("#ctb-composer"), steps: [] })') == ["types-write"]
    # Done only once something was changed.
    assert _run('kinds({ sheet: root("#ctb-bClose"), steps: [] })') == []
    assert _run('kinds({ sheet: root("#ctb-bClose", "#ctb-bUndo"), steps: [] })') == ["types-done"]
    assert _run('kinds({ over: root("#ctb-goRun"), steps: [step("a", false, root("[data-run]:not"))] })') == ["types-run"]


def test_nothing_moves_and_the_names_it_looks_for_are_on_the_page():
    shimmer = SOURCE[SOURCE.index("function shimmer(el)"):SOURCE.index("class Cue")]
    assert "transform" not in shimmer and "scale" not in shimmer and "prefers-reduced-motion" in shimmer
    assert "boxShadow" not in shimmer   # the button itself stays as it is
    assert _run('["rgb(43, 50, 75)", "rgb(255, 255, 255)"].map(C.isLight)') == [False, True]
    page = "".join((STATIC / f).read_text(encoding="utf-8") for f in
                   ("scimapCells.js", "scimapRegionSheet.js", "scimapSubsetSheet.js", "scimapSubsetBrowser.js", "scimapSetup.js",
                    "scimapWorkspace.js", "scimapWorkflow.js", "scimapBuilder.js", "scimapStart.js", "scimapSubsetFilter.js"))
    for name in ("sm-rg-files", "sm-rg-drop", "sm-rg-save", "is-waiting", "sm-rg-empty", "sm-rg-foot", "sbb-foot", "sb-add-first", "sb-use",
                 "ctb-chCust", "ctb-cGo", "ctb-pp", "ctb-bUndo", "ctb-bClose", "ctb-goRun", "sm-rg-namer", "sm-rg-state", "sbb-kinds", "sbb-list",
                 "sbb-value", 'data-cue="ask"', '"data-cue": "value"', 'items.length ? null : "first"', "sb-done", "setup.run", "setup.next", "setup.drop", "data-run", "data-opens", "dataset.needs", "sm-next-step",
                 "sm-wf-stepfoot", "sm-suggest", '"data-cue": f.image ? null : "image"'):
        assert name in page, name
