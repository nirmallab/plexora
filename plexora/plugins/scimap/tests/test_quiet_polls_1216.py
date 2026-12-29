"""Owner 2026-12-16: while a step runs, the page polls every second. The sidebar and the side panel are drawn again
only when what they show changed, so their scrollbars never flash. A plot's quick switch is as wide as its longest
choice ("Mean score | Share toward" never cut) and says what it is on hover."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"


def _read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_an_identical_sidebar_is_left_alone():
    ws = _read("scimapWorkspace.js")
    paint = ws[ws.index("        paintSidebar() {"):ws.index("        buildSidebar(side) {")]
    assert "this.buildSidebar(next)" in paint and "next.innerHTML === side.innerHTML" in paint
    assert "requestAnimationFrame" not in paint, "the scroll is restored before the browser paints"


def test_an_identical_side_panel_is_left_alone():
    insp = _read("scimapInspector.js")
    frame = insp[insp.index("        frame(titles, body, foot) {"):insp.index("// The notebook at a glance")]
    assert "said === this.framed" in frame and "this.body = this.frameBody" in frame


def test_the_quick_switch_fits_its_choices_and_says_what_it_is():
    css = _read("scimap.css")
    rule = css[css.index(".sm-ui-seg.sm-view-quick {"):]
    rule = rule[:rule.index("}")]
    assert "width: max-content" in rule and "min-width: 100px" in rule and "grid-auto-columns: 1fr" in rule
    views = _read("scimapViews.js")
    assert 'seg.node.setAttribute("data-tooltip", c.label + (c.note ? ": " + c.note : ""))' in views


def test_the_polarization_notes_name_the_cell_types_never_tested():
    """In the step's notes, never over the plot (owner 2026-12-16): a few named, many counted."""
    from plexora.plugins.scimap.server import figures, headlines

    assert not hasattr(figures, "_polar_untested_note")
    said = headlines.polar_untested_types(["neutrophils", "Unknown"])
    assert said["kind"] == "caveat"
    assert said["text"].startswith("Not tested toward neutrophils and Unknown: in every image fewer than 30")
    assert said["text"].endswith("Lowering Fewest cells (More settings) may test them.")
    many = headlines.polar_untested_types([f"type {i}" for i in range(20)], min_cells=50)["text"]
    assert many.startswith("Not tested toward 20 cell types (type 0, type 1, type 2 and 17 more): ")
    assert "fewer than 50" in many
    assert headlines.polar_untested_types([]) is None

def test_chips_never_narrower_than_the_quick_switch():
    css = _read("scimap.css")
    rule = css[css.index(".sm-view-chips {"):]
    assert "min-width: min-content" in rule[:rule.index("}")]


def test_the_polarization_headline_leads_with_a_pair_most_images_tested():
    """Ly6G toward ly6g-cells, tested in 1 of 4 images on 35 cells, led "mean score +0.035 over 4 images" over GL7
    away from ly6g-cells, tested in all 4 (owner's notebook 2026-12-16)."""
    from plexora.plugins.scimap.server import headlines

    rows = [{"marker": "Ly6G", "toward": "ly6g-cells", "group": "all", "effect": 0.0351, "padj": None, "cells": 35,
             "images": 1, "passed": 0},
            {"marker": "GL7", "toward": "ly6g-cells", "group": "all", "effect": -0.0345, "padj": None,
             "cells": 1729, "images": 4, "passed": 2}]
    made = headlines.polarization(rows, images=4, toward_column="celltypes")
    assert made["headline"]["strong"].startswith("GL7 points away from")
    assert "over 4 images; adjusted p below 0.05 in 2 of them" in made["headline"]["rest"]
    alone = headlines.polarization(rows[:1], images=4, toward_column="celltypes")
    # A pair that passes in no image is never the bold line; it is named after, as the largest.
    assert alone["headline"]["strong"] == "No marker points toward or away from another beyond chance"
    assert "Largest: Ly6G points toward ly6g-cells (mean score +0.035 in 1 of 4 images)" in alone["headline"]["rest"]


def test_a_sorted_heatmap_hovers_each_square_with_its_own_numbers():
    """plotly moves z with a categoryarray but reads customdata and text by the square's place: the page puts
    them in the sorted order (Ly6G toward ly6g-cells hovered GL7 toward dendritic cells' "2 of 4")."""
    import base64

    import numpy as np

    from plexora.plugins.scimap.server import figures

    t = {"type": "heatmap", "y": ["b", "a"], "x": ["q", "p"], "z": [[1, 2], [3, 4]],
         "customdata": [["b-q", "b-p"], ["a-q", "a-p"]], "text": [["tb-q", "tb-p"], ["ta-q", "ta-p"]]}
    figures._hover_in_axis_order(t, "y", ["a", "b"])  # noqa: SLF001
    figures._hover_in_axis_order(t, "x", ["p", "q"])  # noqa: SLF001
    assert t["customdata"] == [["a-p", "a-q"], ["b-p", "b-q"]] and t["text"][0] == ["ta-p", "ta-q"]
    assert t["z"] == [[1, 2], [3, 4]] and t["y"] == ["b", "a"]  # plotly sorts these itself
    typed = np.arange(12, dtype="f4").reshape(2, 2, 3)
    u = {"y": ["b", "a"], "x": ["p", "q"],
         "customdata": {"dtype": "f4", "bdata": base64.b64encode(typed.tobytes()).decode(), "shape": "2, 2, 3"}}
    figures._hover_in_axis_order(u, "y", ["a", "b"])  # noqa: SLF001
    assert (figures._decode(u["customdata"]) == typed[::-1]).all()  # noqa: SLF001
    same = {"y": ["a", "b"], "customdata": [[1], [2]]}
    figures._hover_in_axis_order(same, "y", ["a", "b"])  # noqa: SLF001
    assert same["customdata"] == [[1], [2]]


def test_leaving_the_image_shows_the_cells_again():
    """Image overlay, then Tissue map: the dots hidden under the mask's outlines came back only when something
    else re-ran the rule; with Cell polarization's arrows on, never (the map showed arrows and no cells)."""
    js = (Path(__file__).resolve().parents[1] / "static" / "scimapEmbed.js").read_text()
    start = js.index("        closeImage(park) {")
    body = js[start:js.index("\n        }\n", start)]
    assert "this.placeDots();" in body


def test_a_pair_with_no_scored_cell_says_so_on_the_map():
    """CD11C toward dendritic cells: dendritic cells carry CD11C, so none is a target and the map drew what any
    pair would; Strength never changes with Toward (owner 2026-12-16: changing the pair does not change the plot)."""
    js = (Path(__file__).resolve().parents[1] / "static" / "scimapEmbed.js").read_text()
    assert '"Nothing scored toward " + (m.to || p.spec.to || "them")' in js
    assert '"The same for any Toward choice"' in js
    assert "polarNoneWhy()" in js and "is never counted (its " in js


def test_the_map_offers_only_the_pairs_the_step_tested():
    """CD11C was never tested toward dendritic cells (they carry it): the map's Toward list leaves them out, and
    a choice the marker or cells no longer have moves to a tested one (owner 2026-12-16)."""
    import pandas as pd

    from plexora.plugins.scimap.server import results, views

    frame = pd.DataFrame({
        "image": ["a", "b", "a", "a", "a"], "marker": ["CD11C", "CD11C", "CD11C", "GL7", "GL7"],
        "group": ["all", "all", "dendritic cells", "all", "all"],
        "toward": ["ly6g-cells", "ly6g-cells", "ly6g-cells", "dendritic cells", "ly6g-cells"],
        "effect": [0.01, 0.03, 0.02, 0.04, -0.07]})
    pairs = results._polar_pairs(frame)  # noqa: SLF001
    assert pairs == {"CD11C": {"all": ["ly6g-cells"], "dendritic cells": ["ly6g-cells"]},
                     "GL7": {"all": ["ly6g-cells", "dendritic cells"]}}
    c = views.Ctx(tool="polarization", label="p", source="celltypes", image="imageid", images=["a", "b"],
                  markers=["CD11C", "GL7"], columns={}, layer=None, log=None, x="X_centroid", y="Y_centroid")
    c.tested, c.features, c.towards = True, ["CD11C", "GL7"], ["dendritic cells", "ly6g-cells"]
    c.polar_groups, c.polar_pairs, c.top, c.top_toward = ["dendritic cells"], pairs, "GL7", "ly6g-cells"
    o = {"polar_marker": "CD11C", "polar_group": "dendritic cells", "polar_toward": "dendritic cells"}
    assert views.polar_toward(c, o) == "ly6g-cells"  # never tested toward dendritic cells
    assert views.polar_group(c, o) == "dendritic cells"
    assert views.polar_group(c, {**o, "polar_marker": "GL7"}) is None  # GL7 not tested in dendritic cells
    assert views.polar_toward(c, {**o, "polar_marker": "GL7"}) == "dendritic cells"  # tested: kept
    spec = views.polar_spec(c, o)
    assert spec["towards_ok"] == ["ly6g-cells"] and spec["groups_ok"] == ["dendritic cells"]
    js = (Path(__file__).resolve().parents[1] / "static" / "scimapViews.js").read_text()
    assert 'side === "from" ? (q.groups_ok ? ["all"].concat(q.groups_ok) : null) : q.towards_ok' in js


def test_the_polarization_chip_reads_as_a_sentence_under_it():
    """CD11C · All cells → MHCII: "Which side of each cell CD11C gathers on, toward or away from its neighbors
    carrying MHCII." on its own line under the chip (owner 2026-12-16)."""
    root = Path(__file__).resolve().parents[1] / "static"
    js = (root / "scimapEmbed.js").read_text()
    # A statement of what the map shows, not a question (owner 2026-12-16).
    assert 'let said = "The map shows where " + spec.marker + " sits " + where;' in js
    assert '"the " + spec.to + "-positive cells it touches"' in js and '"its neighboring " + spec.to' in js
    assert '", colored by whether it points toward (red) or away from (blue) "' in js
    # On the bar's second row with the help, not a row of its own (owner 2026-12-16).
    assert js.count("this.pairBreak, this.pairSentence,") == 2
    # No "How to select" or Annotate toggle on this map (owner 2026-12-16): the sentence alone on its row.
    assert "this.polarBarIcons(!node.hidden);" in js and "this.helpButton.hidden = polar;" in js
    views_js = (root / "scimapViews.js").read_text()
    assert "trailing: scatter.polar ? [] : [customizeButton(s, p)]" in views_js
    css = (root / "scimapEmbed.css").read_text()
    assert ".sm-emb-bar-break {" in css and ".sm-emb-pairsentence {" in css


def test_glass_children_keep_their_own_opacity_under_the_pointer():
    """The layer bar's divider went solid white under the pointer: `.sm-glass:hover > *` outranked its own 0.25.
    The glass's dim-and-brighten rule has no specificity now, so a child's own opacity always wins."""
    css = _read("scimapEmbed.css")
    assert ":where(.sm-glass) > * {" in css
    assert ":where(.sm-glass:hover, .sm-glass:focus-within, .sm-glass.is-active, .sm-glass.is-pinned) > * {" in css
    assert "\n.sm-glass > * {" not in css and "\n.sm-glass:hover > *," not in css


def test_the_polarization_key_stands_above_the_scale_bar():
    """Over an image the scale bar rises above the layers on a narrow map; the polarization key rises with it, as
    the heat key does, instead of covering it."""
    js = _read("scimapEmbed.js")
    assert "[this.heatKey, this.polarKey].forEach((key) => {" in js
