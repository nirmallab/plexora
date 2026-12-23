"""Related neighborhoods (owner, 2026-12-16): the Related clusters tree on a neighborhoods step, compared by each
neighborhood's cell-type make-up (default) or by its marker means, merged by naming in Name the neighborhoods."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, related, views

STATIC = Path(__file__).resolve().parents[1] / "static"
KINDS = ["B", "Macro", "T CD4", "T CD8", "Tumor"]


@pytest.fixture()
def neighborhoods(tmp_path):
    import anndata as ad

    rng = np.random.default_rng(3)
    n = 4000
    nb = rng.choice([str(i) for i in range(6)], n)
    # Pairs of neighborhoods with the same make-up: 0~1 tumour, 2~3 T cells, 4~5 B and macrophages.
    mix = {"0": [0, 0, .05, .05, .9], "1": [0, .05, 0, .05, .9], "2": [.05, .05, .45, .45, 0],
           "3": [0, .1, .45, .45, 0], "4": [.6, .4, 0, 0, 0], "5": [.55, .45, 0, 0, 0]}
    kind = np.array([rng.choice(KINDS, p=mix[g]) for g in nb])
    markers = ["CD20", "CD68", "CD4", "CD8", "ECAD"]
    raw = rng.lognormal(1, 0.3, (n, len(markers))).astype("float32")
    for j, k in enumerate(KINDS):
        raw[kind == k, j] *= 6
    obs = pd.DataFrame({"imageid": pd.Categorical(rng.choice(["a", "b"], n)), "nb": pd.Categorical(nb),
                        "phenotype": pd.Categorical(kind)}, index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(X=np.log1p(raw), obs=obs, var=pd.DataFrame(index=markers))
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    return path, markers, adata


def _work(path, markers):
    return {"exists": True, "path": str(path), "images": ["a", "b"], "image_column": "imageid", "markers": markers,
            "layers": ["X"], "raw": False, "x_logged": True, "data_mode": "imaging",
            "columns": [{"name": "nb", "kind": "category", "categories": [str(i) for i in range(6)], "n": 6},
                        {"name": "phenotype", "kind": "category", "categories": KINDS, "n": 5},
                        {"name": "imageid", "kind": "category", "categories": ["a", "b"], "n": 2}]}


def test_shares_are_scimap_pros_barplot_and_the_tree_pairs_like_neighborhoods(neighborhoods):
    path, _, adata = neighborhoods
    shares = related.kind_shares(path, "nb", "phenotype")
    expect = pd.crosstab(adata.obs["nb"].astype(str), adata.obs["phenotype"].astype(str), normalize="index")
    np.testing.assert_allclose(shares.loc["2", "T CD8"], expect.loc["2", "T CD8"], rtol=1e-6)
    body = related.kinds_payload(path, "nb", "phenotype", counts=related.counts_of(path, "nb"))
    assert body["compare"] == "kinds" and body["control"] == "related_kinds"
    assert body["words"]["group"] == "neighborhood" and body["words"]["features"] == "cell types"
    assert body["markers"] == KINDS and not body["logged"] and sum(body["cells"]) == 4000
    # The tree's first merges are the look-alike pairs.
    first = [sorted(r[:2]) for r in body["tree"]["linkage"][:3]]
    assert sorted(first) == [[0, 1], [2, 3], [4, 5]]


def test_the_view_is_offered_on_neighborhoods_and_switches_comparison(neighborhoods):
    path, markers, _ = neighborhoods
    work = _work(path, markers)
    eff = {"label": "nb", "inputs": {"source": "phenotype"}}
    c = views.context("neighborhoods", eff, work)
    assert any(v.id == "related" for v in views.offered("neighborhoods", c))
    cat = views.catalogue("neighborhoods", c)
    view = next(v for v in cat["views"] if v["id"] == "related")
    assert view["name"] == "Related neighborhoods"
    assert view["controls"] == ["compare_by", "related_kinds", "related_markers", "related_pick", "tree_from"]
    # The cell types, markers and Show are drawn beside Cut the tree into (owner, 2026-12-22).
    assert view["on_plot"] == ["related_kinds", "related_markers", "related_pick"]
    assert cat["controls"]["compare_by"]["choices"][0] == {"value": "kinds", "label": "Cell types"}
    assert cat["controls"]["related_kinds"]["choices"] == KINDS

    by_kinds = figures.draw("neighborhoods", eff, str(path), work, "related", {})
    assert "error" not in by_kinds, by_kinds.get("error")
    assert by_kinds["related"]["compare"] == "kinds" and "barplot" in by_kinds["call"]
    assert by_kinds["related"]["clusters"] == [str(i) for i in range(6)]

    by_markers = figures.draw("neighborhoods", eff, str(path), work, "related", {"compare_by": "markers"})
    assert "error" not in by_markers, by_markers.get("error")
    body = by_markers["related"]
    assert body["compare"] == "markers" and body["control"] == "related_markers"
    assert body["words"]["group"] == "neighborhood" and body["words"]["step"] == "Name the neighborhoods"
    assert "dotplot" in by_markers["call"] and "each neighborhood's mean" in by_markers["call"]


def test_the_switch_and_its_picks_are_kept():
    kept = views.clean_opts({"compare_by": "markers", "related_kinds": ["B", "Tumor"]})
    assert kept == {"compare_by": "markers", "related_kinds": ["B", "Tumor"]}


def test_clusterings_still_say_clusters(neighborhoods):
    path, markers, _ = neighborhoods
    work = _work(path, markers)
    eff = {"label": "nb", "inputs": {}}
    entry = figures.draw("cluster", eff, str(path), work, "related", {})
    assert "error" not in entry, entry.get("error")
    assert entry["related"]["words"]["group"] == "cluster" and "each cluster's mean" in entry["call"]


def test_the_page_reads_its_words_from_the_payload_and_hooks_neighborhoods():
    js = (STATIC / "scimapRelated.js").read_text(encoding="utf-8")
    assert "payload.words" in js
    for fixed in ('"Cluster and suggestion"', '"Add a cluster"', '"Mean expression, scaled per marker", h(',
                  '" in Name the clusters"', '"1 cluster stays as it is"'):
        assert fixed not in js, fixed
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert 'tool === "neighborhoods" && window.ScimapRelated' in cells
    views_js = (STATIC / "scimapViews.js").read_text(encoding="utf-8")
    assert '[entry.related.control || "related_markers"]: entry.related.default' in views_js


def test_the_page_says_neighborhoods_and_cell_types_and_merges_into_name_the_neighborhoods():
    from plexora.plugins.scimap.tests import test_related_clusters as rc

    script = rc._PAGE.replace(
        'const payload = { column: "km",',
        'const payload = { compare: "kinds", words: { group: "neighborhood", groups: "neighborhoods", feature: "cell type",'
        ' features: "cell types", step: "Name the neighborhoods", scale: "Share of the neighborhood, scaled per cell type" },'
        ' column: "km",').replace(
        'means: [[2, 1], [2.1, 1.4], [0.1, 3], [0.2, 2.2]]', 'means: [[0.6, 0.1], [0.4, 0.3], [0.05, 0.9], [0.1, 0.6]]')
    assert script != rc._PAGE
    got = rc._node(script, str(STATIC / "scimapFormat.js"), str(STATIC / "scimapRelated.js"))
    table = got["one"]["said"]["table"]
    for word in ("1 is named Treg in Name the neighborhoods", "Most different:", "points)"):
        assert word in table, (word, table)
    assert "cluster" not in table.lower()
    assert got["none"]["calls"][0][1]["tool"] == "name_groups"


def test_a_kept_figure_set_carries_todays_views(monkeypatch):
    # A step drawn before a view existed: its kept set held the old catalogue, so the new view never showed.
    from plexora.plugins.scimap.server import notebooks

    old = {"run_id": "r1", "catalogue": {"views": [{"id": "tissue"}]}, "figures": [{"name": "p1"}]}
    monkeypatch.setattr(notebooks, "_catalogue", lambda *a: ({"views": [{"id": "tissue"}, {"id": "related"}]}, []))
    out = notebooks._fresh_catalogue(old, {"tool": "neighborhoods"}, {}, {}, {})
    assert [v["id"] for v in out["catalogue"]["views"]] == ["tissue", "related"]
    assert out["figures"] == old["figures"] and old["catalogue"]["views"] == [{"id": "tissue"}]
    # An imported result's empty catalogue passes through.
    assert notebooks._fresh_catalogue({"catalogue": []}, {"tool": "x"}, {}, {}, {}) == {"catalogue": []}


_COUNT = r"""
global.window = {};
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const M = window.ScimapRelated.model;
// Six rows: pairs join at 1, 2, 3, then the pairs at 6 and 9.
const root = M.tree([[0, 1, 1, 2], [2, 3, 2, 2], [4, 5, 3, 2], [6, 7, 6, 4], [8, 9, 9, 6]], 6);
const out = [];
for (let k = 1; k <= 6; k += 1) out.push([k, M.groupsAt(root, M.cutFor(root, k))]);
process.stdout.write(JSON.stringify({ out, old: M.groupsAt(root, 45) }));
"""


def test_the_slider_says_how_many_groups_and_every_count_is_reachable():
    from plexora.plugins.scimap.tests import test_related_clusters as rc

    got = rc._node(_COUNT, str(STATIC / "scimapRelated.js"))
    assert got["out"] == [[k, k] for k in range(1, 7)]
    # A cut kept from before (a height, 0-100) still reads as a count.
    assert got["old"] == 3  # 45% of 9 is 4.05: the joins at 1, 2 and 3
    js = (STATIC / "scimapRelated.js").read_text(encoding="utf-8")
    assert 'unit: "groups"' in js and "sm-related-cut-said" not in js


def test_rows_not_in_a_group_can_be_dropped_on_a_group_or_into_a_new_one():
    from plexora.plugins.scimap.tests import test_related_clusters as rc

    head = rc._PAGE.split("async function scenario")[0]
    script = head + r"""
const kept = {};
const ctx = { notebook: () => ({ cells: [] }) };
const node = window.ScimapRelated.render({ payload, opts: { cut: 25 }, cell: { id: "c1" }, ctx,
  nameOf: (id) => ({ name: sug[id] }), colorOf: () => "#000", stable: null, keep: (patch) => Object.assign(kept, patch) });
const ev = (id) => ({ preventDefault() {}, currentTarget: { classList: { add() {}, remove() {} } },
  dataTransfer: { getData: () => id } });
const all = (n, pred, out = []) => { if (n && typeof n === "object") { if (pred(n)) out.push(n); (n.kids || []).forEach((k) => all(k, pred, out)); } return out; };
const tray = () => find(node, (n) => /sm-related-tray/.test(n.tag || ""));
const loose = () => all(tray(), (n) => /is-loose/.test(n.tag || "")).map((n) => text(n).split(" ")[0]);
const cards = () => all(node, (n) => /^div\.sm-related-gcard\./.test(n.tag || ""));
const copy = (x) => JSON.parse(JSON.stringify(x || null));
const out = { before: loose() };
cards()[0].attrs.ondrop(ev("2"));
out.joined = copy(kept.joined);
out.afterJoin = loose();
tray().attrs.ondrop(ev("2"));
out.back = { joined: copy(kept.joined), apart: copy(kept.apart), loose: loose() };
// New group: an empty card at once, named "New group", waiting for rows.
find(node, (n) => n.tag === "button" && text(n) === "New group").attrs.onclick();
out.made = copy(kept.made);
const fresh = cards()[cards().length - 1];
out.empty = { tag: fresh.tag, text: text(fresh),
  name: find(fresh, (n) => /sm-related-name-input/.test(n.tag || "")).attrs.value };
cards()[cards().length - 1].attrs.ondrop(ev("3"));
out.one = { joined: copy(kept.joined), text: text(cards()[cards().length - 1]) };
cards()[cards().length - 1].attrs.ondrop(ev("2"));
out.two = { joined: copy(kept.joined), apart: copy(kept.apart), cards: cards().length, loose: loose(),
  merge: text(find(node, (n) => n.tag === "button" && /sm-related-merge/.test(n.attrs.class || ""))) };
// Break it up: both back to the tray, the made group gone.
find(cards()[cards().length - 1], (n) => /sm-related-break/.test(n.tag || "")).attrs.onclick();
out.broken = { made: copy(kept.made), joined: copy(kept.joined), apart: copy(kept.apart), cards: cards().length, loose: loose() };
const M = window.ScimapRelated.model;
const r = M.tree(payload.tree.linkage, 4);
out.model = M.proposal(payload.clusters, r, { cut: 25, made: ["g1", "g2"], joined: { "2": "@g1", "3": "@g1" } });
process.stdout.write(JSON.stringify(out));
"""
    got = rc._node(script, str(STATIC / "scimapFormat.js"), str(STATIC / "scimapRelated.js"))
    assert got["before"] == ["2", "3"]
    assert got["joined"] == {"2": "0"} and got["afterJoin"] == ["3"]
    assert got["back"] == {"joined": {}, "apart": ["2"], "loose": ["2", "3"]}
    assert got["made"] == ["g1"]
    assert ".is-new" in got["empty"]["tag"] and got["empty"]["name"] == "New group"
    assert "Drag neighborhoods here" not in got["empty"]["text"] and "Drag clusters here" in got["empty"]["text"]
    assert got["one"]["joined"] == {"3": "@g1"} and "one more" in got["one"]["text"]
    two = got["two"]
    assert two["joined"] == {"3": "@g1", "2": "@g1"} and two["apart"] == [] and two["cards"] == 2
    assert two["loose"] == [] and two["merge"] == "Merge 2 groups"
    broken = got["broken"]
    assert broken["made"] == [] and broken["joined"] == {} and sorted(broken["apart"]) == ["2", "3"]
    assert broken["cards"] == 1 and broken["loose"] == ["2", "3"]
    model = got["model"]
    assert model["groups"] == [["0", "1"], ["2", "3"]] and model["madeOf"] == {"1": "g1"}
    assert model["pending"] == [{"made": "g2", "members": []}]


def test_the_tree_is_redrawn_when_what_it_sends_changes(monkeypatch):
    from plexora.plugins.scimap.server import notebooks

    run = {"run_id": "r1"}
    monkeypatch.setattr(notebooks.lineage, "writes_digest", lambda r: "d")
    before = notebooks._view_key(run, "related", {}, {})
    tissue = notebooks._view_key(run, "tissue", {}, {})
    monkeypatch.setattr(related, "VERSION", related.VERSION + 1)
    assert notebooks._view_key(run, "related", {}, {}) != before
    assert notebooks._view_key(run, "tissue", {}, {}) == tissue
