"""Owner 2026-12-16, Cell polarization's settings: Fewest cells (the rule that leaves cell types out) is a
setting, Touching hides Radius, and a segmented field's help says what the choice made does."""

from pathlib import Path

from plexora.plugins.scimap.server import tools

STATIC = Path(__file__).resolve().parents[1] / "static"


def _field(tool, name):
    return next(f for f in tools.TOOLS[tool]["fields"] if f["name"] == name)


def test_every_segmented_choice_has_its_own_help():
    for tool, spec in tools.TOOLS.items():
        for f in spec.get("fields", []):
            if f["kind"] != "segmented":
                continue
            said = f.get("choice_help") or {}
            assert set(said) == {c[0] for c in f["choices"]}, (tool, f["name"])
            assert len(set(said.values())) == len(said), (tool, f["name"])  # each choice says something else


def test_the_page_shows_the_help_of_the_choice_made():
    js = (STATIC / "scimapCells.js").read_text()
    assert "const chosen = f.choice_help && f.choice_help[String(current)];" in js
    assert "|| chosen || f.help;" in js


def test_touching_hides_radius_and_fewest_cells_is_minCells():
    assert _field("polarization", "radius")["show_if"] == {"neighbors": "radius"}
    fewest = _field("polarization", "min_cells")
    assert fewest["default"] == 30 and fewest["min"] == 2 and fewest["group"] == "advanced"
    assert tools._min_cells({}) == 30  # noqa: SLF001
    assert tools._min_cells({"min_cells": "10"}) == 10  # noqa: SLF001
    assert tools._min_cells({"min_cells": 1}) == 2  # noqa: SLF001
    assert tools._min_cells({"min_cells": "x"}) == 30  # noqa: SLF001
