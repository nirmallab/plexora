"""Compare groups and Association with outcome run the same test of the same two groups: the Research page shows what
they found once, from both steps, and an Association's finding reads as biology, with the doubts a Compare's has. A p
reads the same in a step's table as on its plot."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import cards, headlines, notebooks, results, sizes, story
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_association_adjusted import TAKES, _columns
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: F401
from plexora.plugins.scimap.tests.test_research_cards import _finding

NONE = {"questions": [], "order": []}
CELLS = Path(__file__).resolve().parents[1] / "static" / "scimapCells.js"
ROW = {"label": "Macrophage", "of": "responder", "against": "non-responder", "effect": -1.04, "scale": "log2", "p": 0.0022,
       "q": 0.0152, "n": 12, "unit": "patient", "test": "Mann–Whitney test", "measure": "log2ShareRatio"}
SEPARATION = {**ROW, "effect": -0.5, "scale": "separation", "measure": "separation of shares", "medians": [8.8, 18.8]}


def _found(hands):  # noqa: F811
    shown = notebooks.view(hands.world.id)
    found = story.highlights(hands.world.id, shown)
    return found, cards.build(NONE, found, {}, cards.behind(hands.world.id, shown))["findings"]


def test_two_steps_of_one_test_are_one_card_and_an_adjusted_one_is_another(hands):  # noqa: F811
    from plexora.plugins.scimap.server import tools

    _columns(hands)
    first = _done(hands("scimap_analyze", tool="compare", between={"by": "arm"}))
    second = _done(hands("scimap_analyze", tool="association", between={"by": "arm"}))
    found, shown = _found(hands)
    lead = [h for h in found if (h.get("row") or {}).get("label") == "Macrophage"]
    assert [h["tool"] for h in lead] == ["compare", "association"] and lead[0]["row"]["p"] == lead[1]["row"]["p"]
    mine = [c for c in shown if c["title"].startswith("Macrophage")]
    assert len(mine) == 1 and [s["cell_id"] for s in mine[0]["evidence"]["rows"][-1]["steps"]] == [first["cell_id"], second["cell_id"]]
    if tools.install_has(*TAKES):
        _done(hands("scimap_analyze", tool="association", between={"by": "arm", "adjust": ["Years"]}))
        mine = [c for c in _found(hands)[1] if c["title"].startswith("Macrophage")]
        assert len(mine) == 2, "held alike in a column, it is another test with another p"


def test_an_association_alone_reads_as_biology_with_its_doubts(hands):  # noqa: F811
    _columns(hands)
    _done(hands("scimap_analyze", tool="association", between={"by": "arm"}))
    alone = next(c for c in _found(hands)[1] if c["title"].startswith("Macrophage"))
    assert alone["title"] == "Macrophage cells are about half as common in responder as in non-responder."
    rows = {r["label"]: r.get("text") for r in alone["evidence"]["rows"]}
    assert "median" in rows["Result"] and "separation" in rows["Result"] and rows["Chance"].startswith("p 0.015")
    _done(hands("scimap_analyze", tool="compare", between={"by": "arm"}))
    both = next(c for c in _found(hands)[1] if c["title"].startswith("Macrophage"))
    assert alone["page"] == both["page"], "the same result carries the same word from either step"


@pytest.mark.parametrize("more", [{"p": 0.003}, {"q": 0.02}, {"n": 11}, {"test": "Linear model"}, {"effect": 0.5}, {"label": "Treg"}])
def test_only_the_same_test_is_joined(more):
    pair = [_finding(row=ROW), _finding("c4:0", cell="c4", row=SEPARATION)]
    pair[1]["tool"] = "association"
    assert len(cards.build(NONE, pair, {})["findings"]) == 1
    pair[1]["row"] = {**SEPARATION, **more}
    assert len(cards.build(NONE, pair, {})["findings"]) == 2
    pair[1]["row"], pair[1]["on"] = SEPARATION, "Immune, 900 cells: not all cells"
    assert len(cards.build(NONE, pair, {})["findings"]) == 2, "other cells are another result"
    again = [_finding(row=ROW), _finding("c5:0", cell="c5", row=ROW)]
    assert len(cards.build(NONE, again, {})["findings"]) == 2, "two Compare steps were set apart by somebody"


def test_a_separation_is_sized_by_the_two_shares_only_where_they_agree_with_it():
    assert sizes.of_row(SEPARATION, "common")["words"] == "about half as common"
    for medians in ([18.8, 8.8], [0, 18.8], [8.8, 8.8], [8.8, 0]):
        assert sizes.of_row({**SEPARATION, "medians": medians}, "common")["words"] == "less common", medians
    assert sizes.of_row({**SEPARATION, "medians": None}, "high")["words"] == "lower"


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_a_p_in_a_table_has_the_digits_its_plot_has():
    source = CELLS.read_text(encoding="utf-8")
    said = source[source.index("const said = (v, digits)"):source.index("const head = h(\"tr\", null, table.columns.map((c, i)", source.index("const said = (v, digits)"))]
    line = next(x for x in source.splitlines() if "!isP(table.columns[i])" in x).strip().rstrip(",")
    values = [results._p_cell(p) for p in (0.3748, 0.3752, 0.9451, 0.6449, 0.2, 0.0152, 0.0022, 0.05)]  # noqa: SLF001
    script = said + "const table = {columns: [{key: 'padj'}]}; const i = 0;" \
        + f"process.stdout.write(JSON.stringify({json.dumps(values)}.map((v) => {line})));"
    done = subprocess.run([shutil.which("node"), "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == [headlines.p_text(v) for v in values]
    assert headlines.p_text(0.3748) == "0.38"
