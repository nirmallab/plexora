"""The Regions sheet's page side: the polygon maths run in Node, and the wiring.

`scimapRegionGeom.js` decides what the sheet shows before anything is saved -- how many cells a drawn region
holds, whether a click is inside a region, which image a dropped file is of -- so it must answer as the server
does: a cell is in a region when its centre is (shapely's contains, holes left out), and a file is matched to
an image by `regionfiles.match_image`'s rule."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from plexora.plugins import scimap
from plexora.plugins.scimap.server import regionfiles

STATIC = Path(__file__).resolve().parents[1] / "static"


def node(script: str):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    source = (STATIC / "scimapRegionGeom.js").read_text(encoding="utf-8")
    program = "const window = {};\n" + source + "\nconst G = window.ScimapRegionGeom;\n" + script
    done = subprocess.run(["node", "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_counts_follow_the_centre_rule_with_holes_as_shapely_does():
    shapely = pytest.importorskip("shapely")
    rng = np.random.default_rng(7)
    xy = rng.uniform(0, 100, (5000, 2)).astype(np.float32)
    ring = [[10, 10], [90, 12], [70, 80], [20, 60], [10, 10]]
    hole = [[30, 30], [50, 30], [50, 50], [30, 50], [30, 30]]
    geometry = {"type": "Polygon", "coordinates": [ring, hole]}
    got = node(f"""
        const xy = new Float32Array({json.dumps(xy.ravel().tolist())});
        const g = {json.dumps(geometry)};
        const m = G.mask(xy, g);
        console.log(JSON.stringify({{count: G.countInside(xy, g), inside: Array.from(m), area: G.area(g),
            bounds: G.bounds(g)}}));
    """)
    poly = shapely.Polygon(ring, [hole])
    expected = shapely.contains_xy(poly, xy[:, 0].astype(float), xy[:, 1].astype(float))
    assert got["count"] == int(expected.sum())
    assert got["inside"] == expected.astype(int).tolist()
    assert got["area"] == pytest.approx(poly.area)
    assert got["bounds"] == [10, 10, 90, 80]


def test_a_drawn_path_becomes_a_closed_thinned_polygon():
    got = node("""
        const path = [];
        for (let i = 0; i < 200; i += 1) { const t = i / 200 * Math.PI * 2; path.push([50 + 30 * Math.cos(t), 50 + 30 * Math.sin(t)]); }
        const g = G.polygon(path, 0.5);
        const tiny = G.polygon([[0, 0], [1, 0], [2, 0]], 0.5);
        console.log(JSON.stringify({ n: g.coordinates[0].length, first: g.coordinates[0][0], last: g.coordinates[0].slice(-1)[0],
            area: G.area(g), tiny }));
    """)
    assert got["first"] == got["last"], "closed"
    assert 8 < got["n"] < 200, "thinned"
    assert got["area"] == pytest.approx(np.pi * 30 ** 2, rel=0.02)
    assert got["tiny"] is None, "a line is not a region"


def test_a_transform_moves_file_outlines_onto_the_cells():
    got = node("""
        const g = { type: "Polygon", coordinates: [[[0, 0], [10, 0], [10, 10], [0, 0]]] };
        console.log(JSON.stringify(G.transform(g, [[2, 0, 5], [0, 2, -1]]).coordinates[0][1]));
    """)
    assert got == [25, -1]


@pytest.mark.parametrize("filename, names", [
    ("LSP002-extra annotations.geojson", ["LSP001_core", "LSP002", "LSP002_extra"]),
    ("lsp001 core.geojson", ["LSP001_core", "LSP002", "LSP002_extra"]),
    ("unrelated.geojson", ["a", "b"]),
    ("anything.json", ["only"]),
])
def test_files_are_matched_to_images_as_the_server_does(filename, names):
    got = node(f"console.log(JSON.stringify(G.matchImage({json.dumps(filename)}, {json.dumps(names)})));")
    assert got == regionfiles.match_image(filename, names)


def test_the_sheet_loads_with_the_notebook():
    scripts = list(scimap.PLUGIN.scripts)
    for name in ("scimapRegionGeom.js", "scimapRegionSheet.js"):
        assert name in scripts and (STATIC / name).exists()
    # After the sheet it is drawn on, before the workspace that opens it.
    assert scripts.index("scimapSheet.js") < scripts.index("scimapRegionSheet.js") < scripts.index("scimapWorkspace.js")
    assert "scimapRegions.css" in scimap.PLUGIN.styles and (STATIC / "scimapRegions.css").exists()


def test_the_regions_css_stays_inside_the_notebook():
    css = (STATIC / "scimapRegions.css").read_text(encoding="utf-8")
    import re

    for selector in re.findall(r"(?m)^([^\s@/{}][^{]*)\{", css):
        for part in selector.split(","):
            first = part.strip().split()[0]
            assert first.startswith(".sm-"), part


def test_one_save_saves_and_labels_and_no_review_stands_between():
    """2026-12-28 (owner): "Review and use" was not obvious. One Save, at the top right of the sheet, saves the ROIs
    and labels the cells; the drawing bar has none of its own."""
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    assert 'head: [title, waiting, h("span.sm-spacer"), state, saveBtn, shut]' in js
    assert "onDone:" not in js and "paintReview" not in js and "Both names" not in js
    assert "Object.assign(body(), { check: true })" in js


def _work(script):
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    body = js[js.index("const kept = new Map();"):js.index("if (window.navigation &&")]
    blank = js[js.index("    function blank() {"):]
    blank = blank[:blank.index("\n    }\n") + 7]
    return node("""
        const heard = {}, store = new Map();
        window.addEventListener = (t, fn) => { heard[t] = fn; };
        let room = Infinity;
        window.sessionStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), removeItem: (k) => store.delete(k),
            setItem: (k, v) => { if (v.length > room) throw new Error("full"); store.set(k, v); } };
        const face = window.ScimapRegionSheet = {};
        const leave = () => { let asked = false; heard.beforeunload({ preventDefault: () => { asked = true; } }); return asked; };
    """ + blank + body + script)


def test_unsaved_rois_survive_a_reload_and_only_closing_the_tab_asks():
    """2026-12-28 (owner): ROIs drawn and not saved were lost with the page, without a word."""
    got = _work("""
        const W = workOf("nb"), out = [leave()];
        W.drafts.set("new:1", { name: "Tumor 1", geometry: { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] } });
        W.skip = new Map([["p", new Set(["a"])]]);
        W.undo.push({ undo() {} });
        W.files.set("reading:1", { reading: true, ticked: new Set() });
        W.files.set("f", { ticked: new Set(["r1"]) });
        W.unsaved = true;
        keepWork("nb");
        out.push(leave());
        stay();
        out.push(leave());
        kept.clear();
        const B = workOf("nb");
        out.push(B !== W, [...B.drafts.keys()], [...B.skip.get("p")], B.undo.length, [...B.files.keys()], B.files.get("f").ticked.has("r1"));
        Object.assign(B, blank());
        keepWork("nb");
        flushWork();
        out.push(store.size, leave());
        console.log(JSON.stringify(out));
    """)
    assert got == [False, True, False, True, ["new:1"], ["a"], 0, ["f"], True, 0, False]


def test_work_the_tab_cannot_keep_always_asks():
    got = _work("""
        room = 10;
        workOf("nb").unsaved = true;
        keepWork("nb");
        flushWork();
        stay();
        console.log(JSON.stringify([store.size, leave()]));
    """)
    assert got == [0, True]


def test_a_new_column_never_takes_a_name_the_data_or_the_sheet_has():
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    body = js[js.index("const mainColumn = () =>"):js.index("function saveIn(category, column)")]
    got = node(f"""
        const W = {{ label: null, columns: new Map() }};
        const S = {{ setup: {{ label: "ROI", columns: {{ Necrosis: "Death" }}, taken: ["ROI_TLS_name", "leiden"],
            categories: [{{ label: "Tumor" }}, {{ label: "TLS" }}, {{ label: "Necrosis" }}, {{ label: "Blur", qc: true }}] }} }};
        const rows = () => [];
        {body}
        const out = [columnsUsed(), freeColumn("TLS"), freeColumn("Tumor bed/rim"), columnProblem("leiden"), columnProblem("ROI_qc"),
            columnProblem("Death_name"), columnProblem("Fresh"), knownCategory(" tumor ")];
        putColumn("TLS", "ROI_TLS_2");
        out.push(columnOf("TLS"), [...W.columns]);
        putColumn("TLS", "ROI");
        out.push([...W.columns]);
        putColumn("Necrosis", "ROI");
        out.push(columnOf("Necrosis"), [...W.columns]);
        console.log(JSON.stringify(out));
    """)
    assert got == [["ROI", "Death"], "ROI_TLS_2", "ROI_Tumor_bed_rim", "The data already has a column named leiden.",
                   "ROI_qc is already in use here.", "Death_name is already in use here.", None, "Tumor",
                   "ROI_TLS_2", [["TLS", "ROI_TLS_2"]], [], "ROI", [["Necrosis", ""]]]


def test_the_magic_strips_category_is_styled_on_the_notebook_page():
    """2026-12-27: the category at the head of Magic select's strip was dark text on dark glass, with no dot: its rules
    are viewer.css's, which is not on the notebook page."""
    css = (STATIC / "scimapRegions.css").read_text(encoding="utf-8")
    for part in ("plx-magic-head {", "plx-magic-head-dot {", "plx-magic-head-text {"):
        assert ".sm-rg-canvas ." + part in css


def test_a_subset_values_long_name_ends_in_an_ellipsis():
    """2026-12-23: in a subset's value list (Cell type or cluster), "Macrophage" showed as "Macropha": the name was
    bare text in a flex row, which cannot end in an ellipsis. It sits in its own span now, the whole name on hover,
    and the share bar and count are narrow so more of the name shows."""
    js = (STATIC / "scimapSubsetBrowser.js").read_text(encoding="utf-8")
    assert 'h("span.sbb-rname", { title: v }, colors[v] ? h("i.sbb-swatch", { style: { background: colors[v] } }) : null, h("span.sbb-rtext", null, word(v)))' in js
    css = (STATIC / "scimapSubsets.css").read_text(encoding="utf-8")
    assert ".sm-workspace .sbb-valrow .sbb-rtext { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }" in css
    assert "grid-template-columns: 14px minmax(0, 1fr) 40px 48px !important;" in css


def test_the_map_and_its_colors_are_of_the_data_the_rois_label():
    """2026-12-27: every read of the sheet names the data its setup names, or Color by lacks that data's columns."""
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    assert '"/embedding" + onData("?")' in js
    assert 'encodeURIComponent(S.colorBy) + onData("&")' in js
    assert '"&image=" + encodeURIComponent(image)) + onData("&")' in js
    assert js.count("tissueFrame(nbId, S.image, null, dataId())") == js.count("tissueFrame(") == 2
    assert 'ScimapEmbed.Data(window.ScimapApi.url(""), nbId, null, dataId())' in js


def test_a_new_roi_is_named_for_its_category_and_the_next_number():
    """2026-12-27: an ROI left unnamed was "ROI 3" in the list and "Lumen" on the map."""
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    body = js[js.index("function freeName(category)"):]
    body = body[:body.index("\n        }\n") + 11]
    got = node(f"""
        let names = [];
        const here = () => names.map((name) => ({{ name }}));
        {body}
        const out = [freeName("Lumen")];
        names = ["Lumen 1", "lumen 2", "", null, "Lumen 4"];
        out.push(freeName("Lumen"), freeName("Tumor bed"));
        console.log(JSON.stringify(out));
    """)
    assert got == ["Lumen 1", "Lumen 3", "Tumor bed 1"]


def test_a_repainted_list_keeps_the_sheets_keys_alive():
    """2026-12-27: after a click on a fold or a row the focus was nowhere, so F and P did nothing."""
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    body = js[js.index("function paintSide()"):js.index("function importRow()")]
    assert "else if (at) keepFocus();" in body
    assert "search.setSelectionRange(caret[0], caret[1])" in body


def test_the_legend_counts_the_image_or_the_roi_picked():
    """2026-12-27: the legend beside one image's map counted every image's cells. It counts the cells on the map, and
    with an ROI picked the cells in it."""
    got = node("""
        const xy = new Float32Array([1, 1, 2, 2, 9, 9, NaN, NaN]);
        const values = new Uint16Array([0, 1, 65535, 1]);
        const g = { type: "Polygon", coordinates: [[[0, 0], [5, 0], [5, 5], [0, 5], [0, 0]]] };
        const say = (c) => [Array.from(c.counts), c.total];
        console.log(JSON.stringify([say(G.countCodes(xy, values, 2)), say(G.countCodes(xy, values, 2, g))]));
    """)
    assert got == [[[1, 1, 1], 3], [[1, 1, 0], 2]]
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    assert "here: keyHere(cats.length)" in js
    # Colored by a column, the picked ROI's cells keep that color (they were all gold).
    assert "flags[i] = by ? 1 : 2" in js


def test_long_category_names_never_overlap_or_leave_the_legend():
    """2026-12-27: with long names the namer's category lines lay on each other (a column flexbox shrank them to one
    line), and the picked ROI's name ran the legend off the screen."""
    css = (STATIC / "scimapRegions.css").read_text(encoding="utf-8")
    cat = css[css.index("\n.sm-rg-cat {"):css.index(".sm-rg-cat:hover")]
    assert "flex: none;" in cat and "overflow-wrap: anywhere;" in cat
    # The long list scrolls; what makes a new one stays under it, in reach.
    assert "overflow: auto;" in css[css.index(".sm-rg-menu-list {"):css.index(".sm-rg-menu-foot {")]
    embed = (STATIC / "scimapEmbed.css").read_text(encoding="utf-8")
    named = embed[embed.index(".sm-emb-legend-sel strong {"):embed.index(".sm-emb-legend.is-scale.has-sel")]
    assert "text-overflow: ellipsis;" in named and "white-space: pre;" in named


def test_a_first_opening_lands_on_an_image_that_has_an_roi():
    """2026-12-27: the sheet opened on the first image of the dataset, empty, while the ROIs drawn in the viewer were on
    another: only an image the notebook was really on goes before the first one with an ROI."""
    menu = (STATIC / "scimapRegions.js").read_text(encoding="utf-8")
    assert "(context.projects || [])[0]" not in menu
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    pick = js[js.index("function O_image()"):js.index("function subline()")]
    assert pick.index("o.image &&") < pick.index("o.project &&") < pick.index("images.find((i) => i.regions)")


def test_the_new_roi_box_stays_put_says_what_it_saves_and_offers_a_new_category():
    """2026-12-28 (owner): the box read flat and glowed; then its lists made it grow and jump at the foot of the page,
    "Save to" did not say what or where, and with a category chosen nothing showed how to make another."""
    css = (STATIC / "scimapRegions.css").read_text(encoding="utf-8")
    box = css[css.index("/* A new ROI, beside its shape"):css.index("\n.sm-rg-cat {")]
    assert "--sm-focus-ring" not in box and "--sm-ui-ring" not in box and "--sm-tint" not in box
    menu = box[box.index(".sm-rg-menu {"):box.index(".sm-rg-menu.is-up")]
    assert "position: absolute;" in menu, "a menu lies over the box, and never makes it taller"
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    assert "at: beside" in js and "if (placed && placed.size === size) return placed;" in js
    assert '"Save labels to data column"' in js
    assert js.count('"New category"') >= 3 and '"Choose existing"' in js
    ui = (STATIC / "scimapUi.js").read_text(encoding="utf-8")
    assert "if (o.at) {" in ui and "if (o.onEscape && o.onEscape()) return;" in ui


def test_a_column_of_the_data_can_be_chosen_and_the_save_says_so():
    js = (STATIC / "scimapRegionSheet.js").read_text(encoding="utf-8")
    assert 'group: "Already in your data"' in js
    assert "step.added = [...new Set(Object.values(step.columns))].filter(isData);" in js
    # A name typed that is the data's own is the same choice, and the box says what happens to the other cells.
    assert js.count("|| isData(name) ? null : columnProblem(name)") == 2
    assert "Cells outside your ROIs keep their label." in js
