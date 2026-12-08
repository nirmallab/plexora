"""Owner, 2026-12-06: the network view zooms with the scroll wheel; other plots keep the page scrolling."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"


def test_the_network_view_zooms_on_the_wheel_and_nothing_else_does():
    views = (STATIC / "scimapViews.js").read_text(encoding="utf-8")
    figures = (STATIC / "scimapFigures.js").read_text(encoding="utf-8")
    assert 'p.view === "network" ? { config: { scrollZoom: true } }' in views
    assert "ScimapFigures.mount(host, withNames(s, entry), k, config)" in views
    # The default stays off, so a long notebook scrolls past every other plot.
    assert "scrollZoom: false" in figures
    assert "Object.assign({}, CONFIG, opts.config || {})" in figures
