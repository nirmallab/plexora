"""Clustering's clusters work (owner, 2026-12-10): a Stable column in the Suggested names table, the Related
clusters view (a tree of the clusters' mean expression, cut on the page) and the groups to merge under it, merged by
naming them in Name the clusters (a Name groups step); the short cell counts both show."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, related, results, views

STATIC = Path(__file__).resolve().parents[1] / "static"


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


# -- 1. the Stable column ------------------------------------------------------------------------------------------


FOUND = {"text": "Reproducible.", "verdict": "separated", "seed_ari": 0.81, "separation": 2.4,
         "clusters": [{"name": "0", "stability": 0.91, "between": 0.04}, {"name": "1", "stability": 0.68, "between": 0.21},
                      {"name": "2", "stability": 0.71, "between": 0.56}, {"name": "3", "stability": 0.48, "between": 0.6}],
         "held": ["0"], "between": ["2", "3"], "loose": ["3"]}
NAMES = [{"cluster": c, "name": n} for c, n in (("0", "Tumor"), ("1", "T CD4"), ("2", "T CD8"), ("3", "Tumor"), ("4", "B"))]


def test_each_cluster_gets_the_neighborhood_tables_call():
    calls = results.stability_calls(FOUND)
    # Loose wins over between (not re-found), one in no list is "partly", as the neighborhoods table says.
    assert calls == {"0": "held", "1": "partly", "2": "between", "3": "loose"}
    rows, checked = results.cluster_stable(NAMES, FOUND)
    assert checked
    by = {r["cluster"]: r["stable"] for r in rows}
    assert by["0"] == {"call": "held", "stability": 0.91, "between": 0.04}
    assert by["3"]["call"] == "loose" and by["2"]["call"] == "between" and by["1"]["call"] == "partly"
    # A cluster the check's sample did not reach has no call.
    assert by["4"] is None


def test_no_stability_check_no_column():
    for found in (None, {}, {"text": "The stability check could not recluster a sample of these cells."}):
        rows, checked = results.cluster_stable(NAMES, found)
        assert not checked and rows == NAMES
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    # The header and the cell are drawn only when the summary says a check named the clusters.
    assert 'const checked = Boolean(body.stable_checked);' in cells
    assert 'checked ? h("th"' in cells and "checked ? clusterStable(r.stable) : null" in cells
    # One table of words for both: the neighborhoods' words, said of a cluster.
    assert cells.count("Holds together\", \"A reseeded run") == 1
    assert 'replace(/neighborhood/g, noun)' in cells


def test_niche_calls_still_read_the_same():
    niches = {"rows": [{"id": "0", "n_images": 3, "present": 3, "types": []},
                       {"id": "9", "n_images": 3, "present": 3, "types": []}], "testable": False}
    out = results.niche_calls(niches, FOUND)
    assert [r["stability"] for r in out["rows"]] == ["held", None] and out["checked"] and out["ran"]
    assert results.niche_calls(niches, None)["rows"][0]["stability"] is None


# -- 2. means, default markers and the tree -----------------------------------------------------------------------


@pytest.fixture()
def clustered(tmp_path):
    import anndata as ad

    rng = np.random.default_rng(1)
    n = 3000
    markers = [f"M{i}" for i in range(24)] + ["PD1"]
    km = rng.choice([str(i) for i in range(8)], n)
    raw = rng.lognormal(2, 0.3, (n, len(markers))).astype("float32")
    for g in range(8):
        raw[km == str(g), g] *= 8          # each cluster's own marker
        raw[km == str(g), (g + 1) % 8] *= 3  # and a second one
    raw[np.isin(km, ["0", "5"]), markers.index("PD1")] *= 1.6  # a state two far-apart clusters share, never a lead
    obs = pd.DataFrame({"imageid": pd.Categorical(rng.choice(["a", "b"], n)), "km": pd.Categorical(km)},
                       index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(X=np.log1p(raw), obs=obs, var=pd.DataFrame(index=markers))
    adata.layers["raw"] = raw
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    return path, markers, adata


def test_means_are_scimap_pros_group_means_and_default_markers_are_few(clustered):
    path, markers, adata = clustered
    means, share = related.cluster_means(path, "km", markers, layer="raw", log=True)
    expect = pd.DataFrame(np.log1p(adata.layers["raw"]), columns=markers).groupby(adata.obs["km"].values).mean()
    np.testing.assert_allclose(means.loc["3", "M3"], expect.loc["3", "M3"], rtol=1e-4)
    default = related.default_markers(means, share, logged=True)
    assert 2 <= len(default) <= related.MOST_DEFAULT and len(default) < len(markers)
    # Each cluster's own marker leads it.
    assert {f"M{g}" for g in range(8)} <= set(default)


def test_the_tree_is_correlation_and_average_linkage(clustered):
    from scipy.cluster.hierarchy import linkage
    from scipy.spatial.distance import pdist

    path, markers, _ = clustered
    means, share = related.cluster_means(path, "km", markers, layer="raw", log=True)
    default = related.default_markers(means, share, logged=True)
    built = related.tree(means, default)
    values = means[default].to_numpy(float)
    z = (values - values.mean(axis=0)) / values.std(axis=0)
    expect = linkage(pdist(z, metric="correlation"), method="average")
    np.testing.assert_allclose(np.asarray(built["linkage"])[:, 2], expect[:, 2], atol=1e-5)
    assert [r[:2] for r in built["linkage"]] == expect[:, :2].astype(int).tolist()
    assert sorted(built["order"]) == list(range(8))


def test_adding_markers_moves_the_tree_only_under_markers_shown(clustered):
    path, markers, _ = clustered
    counts = related.counts_of(path, "km")
    # Show: Differing, the few that set the clusters apart (All, the default since 2026-12-22, has every marker).
    kw = dict(layer="raw", log=True, logged=True, counts=counts, pick="differing")
    first = related.payload(path, "km", markers, **kw)
    assert first["shown"] == first["default"] and first["tree_from"] == "default"
    assert sum(first["cells"]) == 3000
    more = first["default"] + ["PD1"]
    assert "PD1" not in first["default"]
    kept = related.payload(path, "km", markers, shown=more, tree_from="default", **kw)
    assert kept["shown"] == more and kept["tree"] == first["tree"]
    moved = related.payload(path, "km", markers, shown=more, tree_from="shown", **kw)
    assert moved["tree_from"] == "shown" and moved["tree"]["markers"] == more
    assert moved["tree"]["linkage"] != first["tree"]["linkage"]
    # Every marker's mean goes to the page for a panel this size, with its z-score.
    assert kept["markers"] == markers and len(kept["z"][0]) == len(markers)


def test_a_big_panel_sends_only_the_markers_the_page_needs():
    means = pd.DataFrame(np.random.default_rng(0).random((5, related.SEND_ALL + 50)),
                         index=[str(i) for i in range(5)], columns=[f"G{i}" for i in range(related.SEND_ALL + 50)])
    original = related.cluster_means
    try:
        related.cluster_means = lambda *a, **k: (means, None)
        out = related.payload("x", "km", list(means.columns), logged=False)
    finally:
        related.cluster_means = original
    assert set(out["default"]) <= set(out["markers"]) and len(out["markers"]) < related.SEND_ALL


def _work(path, markers):
    return {"exists": True, "path": str(path), "images": ["a", "b"], "image_column": "imageid", "markers": markers,
            "layers": ["raw", "X"], "raw": True, "x_logged": True, "data_mode": "imaging",
            "columns": [{"name": "km", "kind": "category", "categories": [str(i) for i in range(8)], "n": 8},
                        {"name": "imageid", "kind": "category", "categories": ["a", "b"], "n": 2}]}


def test_the_view_is_offered_on_a_clustering_and_drawn_from_the_file(clustered):
    path, markers, _ = clustered
    work = _work(path, markers)
    eff = {"label": "km", "inputs": {}}
    c = views.context("cluster", eff, work)
    assert any(v.id == "related" for v in views.offered("cluster", c))
    assert not any(v.id == "related" for v in views.offered("name_groups", views.context("name_groups", eff, work)))
    cat = views.catalogue("cluster", c)
    view = next(v for v in cat["views"] if v["id"] == "related")
    assert view["kind"] == "related" and view["controls"] == ["related_markers", "related_pick", "tree_from"]
    # Markers and Show are drawn beside Cut the tree into, not in the sidebar (owner, 2026-12-22).
    assert view["on_plot"] == ["related_markers", "related_pick"]
    assert cat["controls"]["tree_from"]["choices"][0] == {"value": "default", "label": "Default markers"}
    assert cat["controls"]["related_markers"]["defaulted"] is True
    entry = figures.draw("cluster", eff, str(path), work, "related", {"tree_from": "shown", "cut": 30.0})
    assert "error" not in entry, entry.get("error")
    body = entry["related"]
    assert body["clusters"] == [str(i) for i in range(8)] and body["tree"]["linkage"]
    # The heatmap's reading: the log layer when there is one, else X (logged here).
    assert body["logged"] and "dotplot" in entry["call"]


def test_the_views_own_settings_are_kept():
    kept = views.clean_opts({"cut": 62, "apart": ["3"], "joined": {"5": "2"}, "group_names": {"2|5": "T CD8"},
                             "prior": {"5": "Treg", "2": ""}, "related_markers": ["CD3", "CD8"], "tree_from": "shown",
                             "other": {"x": 1}})
    assert kept == {"cut": 62.0, "apart": ["3"], "joined": {"5": "2"}, "group_names": {"2|5": "T CD8"},
                    "prior": {"5": "Treg", "2": ""}, "related_markers": ["CD3", "CD8"], "tree_from": "shown"}
    # A dict under any other key is never stored.
    assert views.clean_opts({"markers": {"a": "b"}}) == {}


# -- the short count ---------------------------------------------------------------------------------------------

_SHORT = r"""
global.window = {};
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const f = window.ScimapFormat.short;
process.stdout.write(JSON.stringify([0, 999, 1000, 1499, 9949, 9950, 9999, 12345, 212480, 999499, 999600, 1234567,
    9960000, 12345678].map(f)));
"""


def test_a_short_count_has_three_digits_at_most():
    got = _node(_SHORT, str(STATIC / "scimapFormat.js"))
    assert got == ["0", "999", "1K", "1.5K", "9.9K", "10K", "10K", "12K", "212K", "999K", "1M", "1.2M", "10M", "12M"]
    assert all(len([ch for ch in g if ch.isdigit()]) <= 3 for g in got)


# -- 3. the groups to merge, and merging by naming ---------------------------------------------------------------

_MODEL = r"""
global.window = { ScimapDom: { h() { return {}; }, icon() {} } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const M = window.ScimapRelated.model;
// 0+1 close, 2+3 close, the two pairs far apart.
const root = M.tree([[0, 1, 0.2, 2], [2, 3, 0.3, 2], [4, 5, 1.0, 4]], 4);
const ids = ["0", "1", "2", "3"];
const at = (cut, s) => M.proposal(ids, root, Object.assign({ cut }, s || {})).groups;
const edits = { apart: ["1"], joined: { "3": "0" } };
const out = {
  order: root.leaves,
  plain: [at(0), at(40), at(100)],
  edited: [at(0, edits), at(40, edits), at(100, edits)],
  taken: [["0", { joined: { "3": "0" } }], ["0", { apart: ["1"], joined: { "2": "0", "3": "0" } }]].map(([id, s]) => {
    const left = M.detached(ids, root, Object.assign({ cut: 40 }, s), id);
    return at(40, { joined: left.joined, apart: left.apart.concat([id]) });
  }),
  merged: at(100, { merged: ["2", "3"] }),
  changes: M.changes(edits, (id) => ({ name: { "1": "T CD4", "3": "Tumor" }[id] })).map((c) => c.text),
  already: M.mergedGroups({ "0": "T", "1": "T", "2": "B", "9": "B" }, ids),
};
const first = M.mergeNames({ "1": "Treg", "2": "B" }, {}, [{ name: "T CD4", members: ["0", "1"] }]);
const again = M.undoNames(first.names, first.prior, ["0", "1"]);
out.merge = first;
out.undo = again;
process.stdout.write(JSON.stringify(out));
"""


def test_the_cut_proposes_groups_and_the_changes_stay_when_it_moves():
    got = _node(_MODEL, str(STATIC / "scimapRelated.js"))
    assert got["order"] == [0, 1, 2, 3]
    assert got["plain"] == [[], [["0", "1"], ["2", "3"]], [["0", "1", "2", "3"]]]
    # Kept apart and added to another cluster's group, by cluster: the same at every cut.
    assert got["edited"] == [[["0", "3"]], [["0", "3"]], [["0", "2", "3"]]]
    assert got["merged"] == [["0", "1"]]
    # 3 was dropped on 0's group: taking 0 out leaves 3 with 1; two that followed 0 alone stay together.
    assert got["taken"] == [[["1", "3"]], [["2", "3"]]]
    assert got["changes"] == ["1 (T CD4) kept apart", "3 (Tumor) added to the group of 0"]
    assert got["already"] == [{"name": "T", "members": ["0", "1"]}]


def test_a_merge_is_names_and_undo_puts_the_old_ones_back():
    got = _node(_MODEL, str(STATIC / "scimapRelated.js"))
    assert got["merge"] == {"names": {"0": "T CD4", "1": "T CD4", "2": "B"}, "prior": {"0": "", "1": "Treg"}}
    assert got["undo"] == {"names": {"1": "Treg", "2": "B"}, "prior": {}}


_PAGE = r"""
const el = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false),
  setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(k, f) { this.attrs["on" + k] = f; },
  replaceChildren(...k) { this.kids = k.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false); },
  append(...k) { this.kids.push(...k); } });
global.window = { ScimapDom: { h: el, icon: () => null,
  button: (label, o) => el("button", { onclick: o.onclick, disabled: o.disabled, class: o.class }, label) } };
const fs = require("fs");
require("vm").runInThisContext(fs.readFileSync(process.argv[1], "utf8"));
require("vm").runInThisContext(fs.readFileSync(process.argv[2], "utf8"));
const text = (n) => typeof n === "string" ? n : (n && n.kids ? n.kids.map(text).join("") : "");
const find = (n, pred) => { if (!n || typeof n !== "object") return null; if (pred(n)) return n;
  for (const k of n.kids || []) { const f = find(k, pred); if (f) return f; } return null; };
const payload = { column: "km", clusters: ["0", "1", "2", "3"], cells: [1200, 9950, 212480, 40],
  markers: ["CD3", "CD8"], shown: ["CD3", "CD8"], default: ["CD3", "CD8"], logged: true,
  means: [[2, 1], [2.1, 1.4], [0.1, 3], [0.2, 2.2]], z: [[1, -1], [1, 0], [-1, 1], [-1, 0.2]],
  tree: { linkage: [[0, 1, 0.2, 2], [2, 3, 0.3, 2], [4, 5, 1.0, 4]], markers: ["CD3", "CD8"] }, tree_from: "default" };
const sug = { "0": "T CD4", "1": "T CD4", "2": "Tumor", "3": "Stroma" };
async function scenario(cells) {
  const calls = [];
  const kept = {};
  const nb = { cells };
  const ctx = { notebook: () => nb,
    setParams: (id, params) => { calls.push(["setParams", id, JSON.parse(JSON.stringify(params))]); },
    run: async (id) => { calls.push(["run", id]); },
    op: async (op) => { calls.push(["op", op]); nb.cells.push({ id: "new1", tool: "name_groups", params: op.params });
      return { created: ["new1"] }; } };
  const node = window.ScimapRelated.render({ payload, opts: { cut: 40 }, cell: { id: "c1" }, ctx,
    nameOf: (id) => ({ name: sug[id] }), colorOf: () => "#000", stable: null,
    keep: (patch) => Object.assign(kept, patch) });
  const go = find(node, (n) => n.tag === "button" && /sm-related-merge/.test(n.attrs.class || ""));
  const said = { button: text(go), table: text(find(node, (n) => /^div\.sm-related-gcards/.test(n.tag || ""))) };
  await go.attrs.onclick();
  return { calls, kept, said, names: cells.length ? (cells.find((c) => c.tool === "name_groups") || {}).params : null };
}
(async () => {
  const one = await scenario([{ id: "n1", tool: "name_groups", params: { source: "km", names: { "1": "Treg", "9": "X" } } }]);
  const none = await scenario([]);
  process.stdout.write(JSON.stringify({ one, none }));
})();
"""


def test_merging_updates_name_the_clusters_or_adds_it_and_runs_it():
    got = _node(_PAGE, str(STATIC / "scimapFormat.js"), str(STATIC / "scimapRelated.js"))
    one, none = got["one"], got["none"]
    assert one["said"]["button"] == "Merge 2 groups"
    # The cells read short; a name the merge will replace is said before merging; the suggestions agree or not.
    table = one["said"]["table"]
    for word in ("11K", "213K", "1 is named Treg in Name the clusters", "All T CD4", "2 different: Tumor, Stroma"):
        assert word in table, (word, table)
    # An existing Name the clusters step: its mapping updated (clusters outside the merge keep their names), then run.
    names = {"0": "T CD4", "1": "T CD4", "2": "Tumor", "3": "Tumor", "9": "X"}
    assert one["calls"] == [["setParams", "n1", {"names": names}], ["run", "n1"]]
    assert one["kept"]["prior"] == {"0": "", "1": "Treg", "2": "", "3": ""}
    # None yet: one is added after the clustering, on its column, and run.
    op = none["calls"][0]
    assert op[0] == "op" and op[1]["op"] == "add_cell" and op[1]["tool"] == "name_groups" and op[1]["after"] == "c1"
    assert op[1]["params"] == {"source": "km", "names": {"0": "T CD4", "1": "T CD4", "2": "Tumor", "3": "Tumor"}}
    assert none["calls"][1] == ["run", "new1"]


def _cluster_body():
    return {"run_id": "r1", "column": "km", "label": "km", "names": [dict(r) for r in NAMES],
            "headline": {"lead": "5 clusters", "rest": ""}}


def _summary_with(monkeypatch, kept):
    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(notebooks, "_summary", lambda nid, cid, refresh=False: _cluster_body())
    monkeypatch.setattr(notebooks.store, "load", lambda nid: {"cells": [{"id": "c1", "tool": "cluster"}],
                                                              "working": {"data_mode": "imaging"}})
    monkeypatch.setattr(notebooks.store, "get_result", lambda nid, key: kept)
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell: {"data_mode": "imaging", "images": ["a"]})
    return notebooks.summary("nb", "c1")


def test_the_clusterings_summary_carries_each_clusters_call(monkeypatch):
    out = _summary_with(monkeypatch, FOUND)
    assert out["stable_checked"] and {r["cluster"]: (r["stable"] or {}).get("call") for r in out["names"]} == \
        {"0": "held", "1": "partly", "2": "between", "3": "loose", "4": None}
    bare = _summary_with(monkeypatch, None)
    assert "stable_checked" not in bare and all("stable" not in r for r in bare["names"])
