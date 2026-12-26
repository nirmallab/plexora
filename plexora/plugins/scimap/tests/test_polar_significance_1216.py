"""Owner 2026-12-16: Cell polarization's heatmaps show significance as Cell-cell interaction's do. A square that
does not pass the cut is grey (its score and p still on the hover); with several images the step tests each pair
across them (`tl.summarizeSamples`, each replicate counted once) and Significant only greys by that test."""
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import install, views

SERVER = Path(__file__).resolve().parents[1] / "server"


def _ctx(significance=None):
    c = views.Ctx(tool="polarization", label="p", source="celltypes", image="imageid", images=["a", "b", "c", "d"],
                  markers=["CD11C", "GL7"], columns={}, layer=None, log=None, x="X_centroid", y="Y_centroid")
    c.tested, c.features, c.towards = True, ["CD11C", "GL7"], ["CD11C", "MHCII"]
    c.polar_images, c.top, c.top_toward = ["a", "b", "c", "d"], "CD11C", "MHCII"
    c.significance = significance
    return c


def _view(view_id):
    return next(v for v in views.CATALOGUE["polarization"] if v.id == view_id)


@pytest.fixture
def new_scimappro(monkeypatch):
    real = install.has_param
    monkeypatch.setattr(install, "has_param",
                        lambda key, name: True if (key, name) == ("pl.spatialPolarization", "significance")
                        else real(key, name))


def test_one_image_greys_by_its_own_test_on_by_default(new_scimappro):
    """One image and By image: each square is one image's test, always there, so Significant only is offered and
    on at 0.05; off, every tested square keeps its colour (pVal None)."""
    c = _ctx()
    for view_id in ("byimage", "images"):
        view = _view(view_id)
        assert set(views.POLAR_SIGNIFICANCE) <= set(view.controls)
        opened = views.defaults(view, c)
        assert opened["polar_significant"] is True and opened["polar_pval"] == 0.05
    kw = _view("byimage").kw(c, {"polar_image": "a", "polar_significant": True, "polar_pval": 0.01})
    assert kw["pVal"] == 0.01 and "significance" not in kw
    assert _view("byimage").kw(c, {"polar_image": "a", "polar_significant": False})["pVal"] is None


def test_the_average_greys_by_the_test_across_images(new_scimappro):
    """Heatmap and By cell type average images: Significant only greys by the step's test across them, named
    by its uns key; without that test it is not offered and nothing is greyed (an average is not a test)."""
    test = {"key": "p_across", "n": 4, "unit": "image", "min_p": 0.125, "can_reach": False}
    c = _ctx(test)
    for view_id in ("matrix", "groups"):
        assert set(views.SIGNIFICANCE) <= set(_view(view_id).controls)
    kw = _view("matrix").kw(c, {"significant": True, "pval": 0.2})
    assert kw["significance"] == "p_across" and kw["pVal"] == 0.2
    off = _view("matrix").kw(c, {"significant": False})
    assert off["pVal"] is None and off["significance"] == "p_across"  # its p still on the hover
    # Four images cannot reach 0.05 (signed-rank): off by default, as on Cell-cell interaction.
    assert views.defaults(_view("matrix"), c)["significant"] is False
    plain = _ctx()
    assert _view("matrix").kw(plain, {"significant": True})["pVal"] is None
    sidebar = {v["id"]: v["controls"] for v in views.catalogue("polarization", plain)["views"]}
    assert "significant" not in sidebar["matrix"] and "polar_significant" in sidebar["byimage"]
    with_test = {v["id"]: v["controls"] for v in views.catalogue("polarization", c)["views"]}
    assert "significant" in with_test["matrix"] and "pval" in with_test["matrix"]


def test_an_older_scimappro_is_called_as_before(monkeypatch):
    """A SCIMAP Pro without `significance` still hatches by `pVal` and takes no None: nothing is passed."""
    monkeypatch.setattr(install, "has_param", lambda key, name: False)
    kw = _view("byimage").kw(_ctx(), {"polar_image": "a", "polar_significant": False})
    assert "pVal" not in kw and "significance" not in kw


def test_the_step_tests_each_pair_across_three_images_or_more():
    """As Cell-cell interaction: `tl.summarizeSamples` on the step's per-image mean scores, against 0, each
    replicate counted once; not with ROIs, whose regions it would pool."""
    src = (SERVER / "tools.py").read_text(encoding="utf-8")
    block = src[src.index('        kwargs, made, display, call = _polarization('):]
    block = block[:block.index("    elif tool_id == \"normalize\":")]
    assert 'call == "sp.spatialPolarization" and not display.get("roi")' in block
    assert ">= ACROSS_MIN" in block and '"key": "tl.summarizeSamples"' in block
    assert '"values": label, "nullValue": 0.0, "replicateBy": replicate' in block
    assert "if tool_id in (\"interaction\",)" not in src  # the context reads polarization's test in its own block
    ctx_src = (SERVER / "views.py").read_text(encoding="utf-8")
    assert 'install.has_param("pl.spatialPolarization", "significance")' in ctx_src
    assert "c.significance = across_test(eff, work)" in ctx_src


def test_the_eye_beside_the_grey_key_lifts_it_and_the_download_follows(new_scimappro):
    """A subtle eye before the "not significant" key (owner 2026-12-16) hides the grey's legend group, to see
    the trend under it; the download, told the group is hidden, is drawn without the cut."""
    from plexora.plugins.scimap.server import figures

    spec = {"fn": "spatialPolarization", "kwargs": {"kind": "heatmap", "pVal": 0.05}}
    assert figures.ungreyed(spec, ["not significant (adj. p ≥ 0.05)"])["kwargs"]["pVal"] is None
    assert figures.ungreyed(spec, ["not significant across the 4 images (adj. p ≥ 0.2)"])["kwargs"]["pVal"] is None
    assert figures.ungreyed(spec, [])["kwargs"]["pVal"] == 0.05
    assert figures.ungreyed({**spec, "fn": "spatialCooccurrence"}, ["not significant"])["kwargs"]["pVal"] == 0.05
    js = (SERVER.parent / "static" / "scimapViews.js").read_text(encoding="utf-8")
    assert 'const GREYED = "greyed";' in js and 'div.on("plotly_afterplot", () => greyEye(div));' in js
    assert 'window.Plotly.restyle(div, { visible: lifted ? true : "legendonly" }, indices);' in js
    css = (SERVER.parent / "static" / "scimap.css").read_text(encoding="utf-8")
    assert ".sm-grey-eye {" in css
    # The grey with no gap over its gapped colour: no colour fringe around it.
    src = (SERVER / "figures.py").read_text(encoding="utf-8")
    assert 'gap = 0 if trace.get("legendgroup") == "greyed" else 1' in src


def test_each_polarization_view_has_its_own_picture_and_the_data_chip_is_short():
    """Owner 2026-12-16: the cards were nearly all the same grid; each view now draws its own (and every icon
    named is one the page can draw). The data chip reads "QC'd · 338K cells", the full words on its tip."""
    icons = [v.icon for v in views.CATALOGUE["polarization"] if v.id not in ("table", "tissue", "overlay")]
    assert len(icons) == len(set(icons)), icons
    ui = (SERVER.parent / "static" / "scimapUi.js").read_text(encoding="utf-8")
    assert all(f"        {name}(" in ui for name in icons), icons
    cells = (SERVER.parent / "static" / "scimapCells.js").read_text(encoding="utf-8")
    assert "const CHIP_NAMES = { \"Passed quality\": \"QC'd\" };" in cells
    assert 'notation: "compact"' in cells and '": " + name,' in cells
