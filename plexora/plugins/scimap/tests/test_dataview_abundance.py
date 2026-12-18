"""View data > Abundance: the cells the page counts (server/abundance.py), Quick GMM's write, and the page's tests.

`cells` runs on a small synthetic working file with the work record handed in and the viewer's gates given
(`gatestep._stored`, which brings them back through SCIMAP Pro, is replaced): what is checked is that a cell
is positive exactly where SCIMAP Pro's `sc.classify` puts it against those gates, on the values the Gate step
reads, that an image without a gate is left out, and that a column of images and a column of cells are told
apart. `gmm` is checked against a stand-in gating store. The page's statistics are run in Node against scipy.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest

from plexora.plugins.scimap.server import abundance, dataview, gatestep, gates, tools

STATIC = Path(__file__).resolve().parents[1] / "static"
N = 1200
MARKERS = ["CD3", "CD8", "PD1"]
IMAGES = ["img1", "img2", "img3"]
#: Gates on log1p(raw), per marker and image; PD1 has none on img3.
GATES = {"CD3": {"img1": 5.0, "img2": 5.5, "img3": 4.5},
         "CD8": {"img1": 6.0, "img2": 6.0, "img3": 6.0},
         "PD1": {"img1": 5.2, "img2": 5.2}}


@pytest.fixture
def work(tmp_path, monkeypatch):
    import anndata as ad
    import pandas as pd

    pytest.importorskip("scimappro")
    rng = np.random.default_rng(3)
    logged = rng.normal(5.2, 1.0, size=(N, len(MARKERS))).astype(np.float32)
    image = np.array(IMAGES)[np.arange(N) % 3]
    obs = pd.DataFrame({
        "imageid": pd.Categorical(image),
        # One value per image: a column of images. Varies within images: a column of cells.
        "condition": pd.Categorical(np.where(image == "img1", "A", "B")),
        "phenotype": pd.Categorical(np.array(["T", "B", "Mac", "Tumor"])[np.arange(N) % 4]),
    }, index=[f"c{i}" for i in range(N)])
    adata = ad.AnnData(X=logged, obs=obs, var=pd.DataFrame(index=MARKERS))
    adata.layers["raw"] = np.expm1(logged).astype(np.float32)
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    record = {
        "exists": True, "path": str(path), "n_cells": N, "markers": MARKERS, "layers": ["raw", "X"],
        "image_column": "imageid", "data_id": "main", "mtime": 1,
        "columns": [
            {"name": "imageid", "kind": "category"},
            {"name": "condition", "kind": "category"},
            {"name": "phenotype", "kind": "category"},
        ],
    }
    monkeypatch.setattr(dataview, "_work", lambda document, data_id: record)
    monkeypatch.setattr(gatestep, "_images", lambda document, w: [{"name": i, "project": "p_" + i} for i in IMAGES])
    monkeypatch.setattr(gatestep, "_stored", lambda *a, **k: ({m: dict(v) for m, v in GATES.items()}, ""))
    monkeypatch.setattr(gatestep, "scale_data", lambda document, w: None)
    monkeypatch.setattr(gates, "revision", lambda document: "r1")
    monkeypatch.setattr(tools, "replicate_for", lambda document, w, roles: "imageid")
    monkeypatch.setattr(tools, "column_roles", lambda document, w: {})
    abundance._CACHE.clear()
    gatestep._COPY.clear()
    record["_logged"] = logged
    record["_image"] = image
    return record


DOC = {"id": "nb", "cells": []}


def _unpack(data):
    assert data[:4] == b"PXB1"
    length = struct.unpack("<I", data[4:8])[0]
    meta = json.loads(data[8:8 + length])
    start = 8 + length
    arrays = {a["name"]: np.frombuffer(data, dtype=a["dtype"], count=a["length"], offset=start + a["offset"])
              for a in meta["arrays"]}
    return meta, arrays


def _bits(packed, n):
    return np.unpackbits(packed, bitorder="little")[:n].astype(bool)


def test_a_cell_is_positive_where_its_image_gate_puts_it(work):
    meta, arrays = _unpack(abundance.cells(DOC))
    _, parts = _unpack(abundance.parts(DOC, markers=MARKERS + ["not a marker"]))
    assert sorted(parts) == ["m:" + m for m in sorted(MARKERS)]
    assert arrays["image"].dtype == np.uint8          # fewer than 255 images: one byte a cell
    assert meta["n"] == N and meta["scale"] == "log(raw + 1)"
    assert [i["name"] for i in meta["images"]] == IMAGES and [i["n"] for i in meta["images"]] == [400, 400, 400]
    assert [i["project"] for i in meta["images"]] == ["p_img1", "p_img2", "p_img3"]
    names = [i["name"] for i in meta["images"]]
    image = np.array(names)[arrays["image"]]
    assert (image == work["_image"]).all()
    logged = np.log1p(np.expm1(work["_logged"]))       # the values the gates are on, as the file stores raw
    for j, marker in enumerate(MARKERS):
        row = next(m for m in meta["markers"] if m["name"] == marker)
        assert row["gated"] == sorted(GATES[marker])
        got = _bits(parts["m:" + marker], N)
        want = np.zeros(N, dtype=bool)
        for img, gate in GATES[marker].items():
            here = image == img
            want[here] = logged[here, j] >= np.float32(gate) - 1e-5
        # A value within float rounding of its gate may land either side; every other cell is exact.
        edge = np.zeros(N, dtype=bool)
        for img, gate in GATES[marker].items():
            edge |= (image == img) & (np.abs(logged[:, j] - gate) < 1e-4)
        assert (got[~edge] == want[~edge]).all(), marker
    # PD1 has no gate on img3: none of its cells is positive there, and the page leaves the image out.
    pd1 = next(m for m in meta["markers"] if m["name"] == "PD1")
    assert "img3" not in pd1["gated"]
    assert not _bits(parts["m:PD1"], N)[image == "img3"].any()


def test_columns_of_images_and_of_cells_are_told_apart(work):
    meta, arrays = _unpack(abundance.cells(DOC))
    assert set(arrays) == {"image"}                    # a column's codes come only when it is split by
    _, arrays = _unpack(abundance.parts(DOC, columns=["phenotype", "condition"]))
    assert set(arrays) == {"c:phenotype"}
    assert [s["name"] for s in meta["sample"]] == ["condition"]
    assert meta["sample"][0]["of"] == {"img1": "A", "img2": "B", "img3": "B"}
    assert [c["name"] for c in meta["cell"]] == ["phenotype"]
    groups = meta["cell"][0]["groups"]
    codes = arrays["c:phenotype"]
    assert sorted(groups) == ["B", "Mac", "T", "Tumor"] and codes.size == N
    assert [groups[c] for c in codes[:4]] == ["T", "B", "Mac", "Tumor"]
    assert meta["replicate"] is None   # the image is the unit: nothing to name


def test_each_marker_is_computed_once_until_the_gates_change(work, monkeypatch):
    calls = []
    real = abundance._positive
    monkeypatch.setattr(abundance, "_positive", lambda *a, **k: calls.append(a[-1]) or real(*a, **k))
    first = abundance.parts(DOC, markers=["CD3"])
    assert calls == ["CD3"]                            # only what was asked: never the whole panel
    assert abundance.parts(DOC, markers=["CD3"]) == first and calls == ["CD3"]
    abundance.parts(DOC, markers=["CD3", "CD8"])
    assert calls == ["CD3", "CD8"]
    monkeypatch.setattr(gates, "revision", lambda document: "r2")
    abundance.parts(DOC, markers=["CD3"])
    assert calls == ["CD3", "CD8", "CD3"]
    assert abundance.revision(DOC).endswith(":r2")


# -- Quick GMM --------------------------------------------------------------------------------------------------


class _Store:
    """The gating plugin's model, provenance and registry, for one marker on a few projects."""

    def __init__(self, fits, protected=()):
        self.fits, self.protected = fits, set(protected)
        self.invoked, self.recorded = [], []

    def install(self, monkeypatch):
        from plexora import api
        from plexora.agent import registry
        from plexora.plugins.gating.server import model, provenance

        monkeypatch.setattr(api, "project_data", lambda project: type("DS", (), {"name": project})())
        monkeypatch.setattr(api, "notify_viewers", lambda *a, **k: 0)
        monkeypatch.setattr(model, "fit_for", lambda ds, marker: self.fits.get(ds.name))
        monkeypatch.setattr(model, "get_gate", lambda ds, marker: {"low": 0.0, "high": 9.87654})
        # The marker's own range sets the precision (2 decimals: ~200 steps over 9.9); the whole table's has none.
        monkeypatch.setattr(model, "_description", lambda ds: {"PD1": {"min": 0.0, "max": 9.9}})
        monkeypatch.setattr(provenance, "status_of", lambda name, marker: "locked" if name in self.protected else None)
        monkeypatch.setattr(provenance, "record", lambda name, marker, **f: self.recorded.append((name, marker, f)))
        monkeypatch.setattr(registry, "get", lambda name: object())
        monkeypatch.setattr(registry, "invoke", lambda session, name, args, **k:
                            self.invoked.append((name, args)) or {"ok": True, "operation_id": "op" + str(len(self.invoked))})


def test_quick_gmm_saves_the_viewers_own_fit_as_gmm(work, monkeypatch):
    store = _Store({"p_img1": {"gate": 5.43219}, "p_img2": None, "p_img3": {"gate": 5.1}}, protected={"p_img3"})
    store.install(monkeypatch)
    out = abundance.gmm(DOC, None, {"PD1": ["img1", "img2", "img3"], "nope": ["img1"]})
    assert set(out) == {"PD1"}
    assert out["PD1"]["done"] == ["img1"]
    assert out["PD1"]["failed"] in (abundance.NO_FIT, "its gate on p_img3 is locked or approved")
    # Snapped on the marker's precision: floored low, ceiled high, never whole numbers.
    assert store.invoked == [("set_gate", {"project": "p_img1", "marker": "PD1", "low": 5.43, "high": 9.88})]
    (name, marker, fields), = store.recorded
    assert (name, marker) == ("p_img1", "PD1")
    assert fields["method"] == "gmm" and fields["status"] == "accepted" and fields["operation_id"] == "op1"
    assert fields["written_low"] == 5.43


def test_quick_gmm_never_writes_a_locked_gate(work, monkeypatch):
    store = _Store({"p_img3": {"gate": 5.1}}, protected={"p_img3"})
    store.install(monkeypatch)
    out = abundance.gmm(DOC, None, {"PD1": ["img3"]})
    assert out["PD1"] == {"done": [], "failed": "its gate on p_img3 is locked or approved"}
    assert store.invoked == [] and store.recorded == []


# -- the page's tests, against scipy ------------------------------------------------------------------------------


def _node(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-", str(STATIC / "scimapDataAbundance.js")], input=script, capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


_LOAD = """
const fs = require("fs");
global.window = { ScimapDom: { h: () => null, icon: () => null, n: String } };
eval(fs.readFileSync(process.argv[2], "utf8"));
const T = window.ScimapDataAbundance._tests;
"""


def test_the_pages_tests_match_scipy():
    stats = pytest.importorskip("scipy.stats")
    a = [12.1, 15.3, 9.8, 20.4, 14.0]
    b = [8.2, 7.9, 11.5, 6.3]
    c = [18.0, 22.5, 19.1, 25.3, 17.7, 21.0]
    paired_x = [3.1, 4.5, 2.2, 6.0, 5.4, 3.9, 4.8]
    paired_y = [2.0, 4.9, 1.1, 4.2, 5.0, 2.5, 3.0]
    blocks = [[1.0, 2.5, 3.1], [0.8, 2.9, 2.2], [1.5, 1.4, 3.8], [0.2, 2.0, 2.9], [1.1, 3.3, 3.0]]
    got = _node(_LOAD + f"""
const a = {a}, b = {b}, c = {c}, x = {paired_x}, y = {paired_y}, blocks = {blocks};
const neg = (v) => v.map((t) => 100 - t);
process.stdout.write(JSON.stringify({{
    rankSum: T.rankSum(a, b), kruskal: T.kruskal([a, b, c]), kruskalSmall: T.kruskal([a.slice(0, 3), b.slice(0, 3), c.slice(0, 3)]), signed: T.signedRank(x, y), friedman: T.friedman(blocks),
    rankSumNeg: T.rankSum(neg(a), neg(b)), kruskalNeg: T.kruskal([neg(a), neg(b), neg(c)]),
    adjust: T.adjust([0.01, 0.04, null, 0.03]),
}}));
""")
    assert got["rankSum"]["exact"] and got["rankSum"]["p"] == pytest.approx(
        stats.mannwhitneyu(a, b, alternative="two-sided", method="exact").pvalue, abs=1e-9)
    # 630,630 assignments: past what is counted, chi-square with the tie correction, as scipy.
    assert not got["kruskal"]["exact"] and got["kruskal"]["p"] == pytest.approx(stats.kruskal(a, b, c).pvalue, abs=1e-9)
    # Three a group: every assignment counted, close to scipy's chi-square but not equal to it.
    assert got["kruskalSmall"]["exact"]
    assert got["kruskalSmall"]["p"] == pytest.approx(stats.kruskal(a[:3], b[:3], c[:3]).pvalue, abs=0.03)
    assert got["signed"]["exact"] and got["signed"]["p"] == pytest.approx(
        stats.wilcoxon(paired_x, paired_y, method="exact").pvalue, abs=1e-9)
    assert got["friedman"]["p"] == pytest.approx(stats.friedmanchisquare(*zip(*blocks)).pvalue, abs=1e-9)
    # % negative is 100 minus % positive: a rank test two-sided gives the same p, mirrored.
    assert got["rankSumNeg"]["p"] == pytest.approx(got["rankSum"]["p"], abs=1e-12)
    assert got["kruskalNeg"]["p"] == pytest.approx(got["kruskal"]["p"], abs=1e-12)
    # Benjamini-Hochberg over the p values given; a test not run stays out of the count.
    q = stats.false_discovery_control([0.01, 0.04, 0.03])
    assert got["adjust"][2] is None
    assert [got["adjust"][0], got["adjust"][1], got["adjust"][3]] == pytest.approx(list(q))


def test_quick_gmm_says_an_image_no_project_claims_rather_than_skipping_it(work, monkeypatch):
    """2026-12-18: images named apart from their projects were skipped in silence, and the list still read
    "Not gated" with no reason. A gate lives on a project, so the image is named and the way to tie it said."""
    store = _Store({"p_img1": {"gate": 5.43219}})
    store.install(monkeypatch)
    out = abundance.gmm(DOC, None, {"PD1": ["img1", "loose"]})
    assert out["PD1"]["done"] == ["img1"]
    assert out["PD1"]["failed"] == "loose " + abundance.NO_PROJECT
    out = abundance.gmm(DOC, None, {"PD1": ["loose", "lost"]})
    assert out["PD1"] == {"done": [], "failed": "2 images " + abundance.NO_PROJECT}
