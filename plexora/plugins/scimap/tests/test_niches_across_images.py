"""Neighborhood detection, each neighborhood across images (owner, 2026-12-04).

(a) How to name each neighborhood: SCIMAP Pro's suggested names, and "Use these names" (a Name groups step
pre-filled with them). (b) Which neighborhoods are real: reseed stability (the stability check), the images a
neighborhood is present in, and whether its defining types come back image after image -- side by side, with
a verdict word only where they agree. (c) "Compare by" a sample column: a Compare groups step on the
neighborhoods' shares, each sample counted once.

The statistics are SCIMAP Pro's (`sp.domainEnrichment(imageId=, minCells=)`); Plexora only reads them. The
image is the unit; no cell-level test of a type in a neighborhood is read, and fewer than six images give no p.
A SCIMAP Pro without `imageId` keeps the old view.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import headlines, install, notebooks, reading, results, tools

STATIC = Path(__file__).resolve().parents[1] / "static"
KINDS = np.array(["T", "B", "M", "Tumour"])


@pytest.fixture
def roles(monkeypatch):
    now = {"ct": "labels"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    return now


def _work(path=None, images=("i0", "i1"), **extra):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["m1", "m2", "m3"], "data_mode": "imaging",
            "columns": [{"name": "ct", "kind": "category", "n": 4, "categories": list(KINDS)},
                        {"name": "condition", "kind": "category", "n": 2, "categories": ["a", "b"]}],
            **extra}


def _newer():
    return install.has_param("sp.domainEnrichment", "imageId")


def _build(tmp_path_factory, n_images, name):
    """`n_images` images, four quadrants each: a T/B/M mix (twice), a tumour quadrant, a B quadrant. The
    neighborhoods step's own calls run on it (sp.spatialDomains, then sp.domainEnrichment)."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(0)
    mixes = [([0.6, 0.3, 0.1, 0.0], (0, 0)), ([0.6, 0.3, 0.1, 0.0], (600, 0)),
             ([0.05, 0.05, 0.1, 0.8], (0, 600)), ([0.1, 0.8, 0.1, 0.0], (600, 600))]
    images = [f"i{k}" for k in range(n_images)]
    rows = []
    for image in images:
        for mix, (x0, y0) in mixes:
            for kind in rng.choice(KINDS, 250, p=mix):
                rows.append({"X_centroid": x0 + rng.uniform(0, 500), "Y_centroid": y0 + rng.uniform(0, 500),
                             "imageid": image, "ct": kind})
    obs = pd.DataFrame(rows)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for column in ("imageid", "ct"):
        obs[column] = obs[column].astype("category")
    path = tmp_path_factory.mktemp(name) / f"{name}.h5ad"
    ad.AnnData(X=rng.random((len(obs), 3)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["m1", "m2", "m3"])).write_h5ad(path)
    work = _work(str(path), images=images, n_cells=len(obs))
    eff = tools.effective("neighborhoods", {"source": "ct", "n": 4, "radius": 60, "graph": "radius",
                                            "label": "nbh"}, work, {"cells": []}, "c1")
    adapter.execute(str(path), eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff["after"]:
        adapter.execute(str(path), step["key"], step["kwargs"], label=step.get("label"))
    return str(path), eff, work


@pytest.fixture(scope="module")
def six(tmp_path_factory):
    return _build(tmp_path_factory, 6, "six")


@pytest.fixture(scope="module")
def three(tmp_path_factory):
    return _build(tmp_path_factory, 3, "three")


# -- the call ----------------------------------------------------------------------------------------------


def test_the_enrichment_counts_each_image_once_on_a_newer_scimappro(roles):
    if not _newer():
        pytest.skip("SCIMAP Pro without sp.domainEnrichment(imageId=)")
    eff = tools.effective("neighborhoods", {"source": "ct", "label": "nbh"}, _work(), {"cells": []}, "c1")
    step = next(s for s in eff["after"] if s["key"] == "sp.domainEnrichment")
    assert step["kwargs"]["imageId"] == "imageid" and step["kwargs"]["minCells"] == tools.NICHE_MIN_CELLS == 20
    assert {"uns:nbh_enrichment_images", "uns:nbh_enrichment_reproducible",
            "uns:nbh_enrichment_domains"} <= set(step["writes"])


def test_an_older_scimappro_runs_the_call_as_before(roles, monkeypatch):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    real = install.has_param
    monkeypatch.setattr(install, "has_param",
                        lambda key, name: (key, name) != ("sp.domainEnrichment", "imageId") and real(key, name))
    eff = tools.effective("neighborhoods", {"source": "ct", "label": "nbh"}, _work(), {"cells": []}, "c1")
    step = next(s for s in eff["after"] if s["key"] == "sp.domainEnrichment")
    assert "imageId" not in step["kwargs"] and "minCells" not in step["kwargs"]
    assert step["writes"] == [f"uns:nbh_enrichment{p}" for p in ("", "_shares", "_counts", "_pairs", "_params")]


def test_a_result_without_the_image_tables_keeps_the_old_view(six, monkeypatch):
    path, eff, work = six
    real = results._uns_frame  # noqa: SLF001

    def older(p, key):
        if key.endswith(("_domains", "_reproducible", "_images")):
            raise KeyError(key)
        return real(p, key)

    monkeypatch.setattr(results, "_uns_frame", older)
    body = results.summarize("neighborhoods", eff, path, work)
    assert "niches" not in body and body["near_duplicates"]


# -- the payload ---------------------------------------------------------------------------------------------


def test_each_neighborhood_has_a_name_its_defining_types_across_images_and_its_presence(six):
    if not _newer():
        pytest.skip("SCIMAP Pro without sp.domainEnrichment(imageId=)")
    path, eff, work = six
    body = results.summarize("neighborhoods", eff, path, work)
    niches = body["niches"]
    assert niches["n_images"] == 6 and niches["testable"] and niches["no_test"] is None
    assert niches["min_cells"] == 20 and niches["unit"] == "imageid"
    assert [r["id"] for r in niches["rows"]] == [g["id"] for g in body["groups"]]
    tumour = [r for r in niches["rows"] if r["types"] and r["types"][0]["kind"] == "Tumour"]
    assert len(tumour) == 1
    row = tumour[0]
    assert row["name"].startswith("Tumour") and row["present"] == 6 and row["n_images"] == 6
    top = row["types"][0]
    assert top["k"] == 6 and top["n"] == 6 and top["fold"] > 2 and top["share"] > 0.5
    # Six images all above 0: the exact two-sided signed-rank floor, BH-adjusted over the pairs tested.
    assert top["p"] == pytest.approx(2 / 2 ** 6, abs=1e-4) and top["p_adj"] is not None
    # The two quadrants with one mix are near duplicates, each numbered rather than given one name.
    near = [r for r in niches["rows"] if r["near"]]
    assert len(near) == 2 and near[0]["name"] != near[1]["name"]


def test_fewer_than_six_images_show_no_p_and_say_why(three):
    if not _newer():
        pytest.skip("SCIMAP Pro without sp.domainEnrichment(imageId=)")
    path, eff, work = three
    niches = results.summarize("neighborhoods", eff, path, work)["niches"]
    assert not niches["testable"] and niches["no_test"] == (
        "No p-values: 3 images, and a test across images needs 6 or more.")
    assert all(t["p_adj"] is None for r in niches["rows"] for t in r["types"])


# -- the verdicts --------------------------------------------------------------------------------------------


def _niches(testable=True, n_images=8):
    def row(gid, present, p_adj=0.01, log2=1.5):
        return {"id": gid, "name": f"name {gid}", "cells": 100, "present": present, "counted": present,
                "n_images": n_images, "near": [],
                "types": [{"kind": "Tumour", "log2": log2, "fold": 2 ** log2, "share": 0.5, "k": present,
                           "n": present, "p_adj": p_adj if testable else None, "pooled": False}]}
    return {"rows": [row("domain_0", 8), row("domain_1", 8), row("domain_2", 3), row("domain_3", 8, p_adj=0.4),
                     row("domain_4", 7)],
            "n_images": n_images, "testable": testable}


STABLE = {"verdict": "unstable", "text": "Not reproducible.", "clusters": [{"name": f"domain_{i}"} for i in range(5)],
          "held": ["domain_0", "domain_2", "domain_3"], "loose": ["domain_1"], "between": []}


def test_holds_up_only_when_stable_in_most_images_and_its_top_type_reproduces():
    rows = {r["id"]: r for r in results.niche_calls(_niches(), STABLE)["rows"]}
    assert rows["domain_0"]["verdict"] == "Holds up" and rows["domain_0"]["stability"] == "held"
    assert rows["domain_1"]["verdict"] == "Doubtful" and rows["domain_1"]["stability"] == "loose"
    # Stable, but in 3 of 8 images.
    assert rows["domain_2"]["verdict"] == "Doubtful" and rows["domain_2"]["few_images"]
    # Stable and in every image, but its top type does not come back image after image: no verdict.
    assert rows["domain_3"]["verdict"] is None
    # Between the stability cut-offs: neither word.
    assert rows["domain_4"]["stability"] == "partly" and rows["domain_4"]["verdict"] is None


def test_without_a_test_the_top_type_is_not_required_and_without_the_check_nothing_holds_up():
    rows = {r["id"]: r for r in results.niche_calls(_niches(testable=False, n_images=4), STABLE)["rows"]}
    assert rows["domain_3"]["verdict"] == "Holds up"
    unchecked = results.niche_calls(_niches(), None)
    assert not unchecked["checked"] and not unchecked["ran"]
    assert {r["verdict"] for r in unchecked["rows"]} == {None, "Doubtful"}
    assert all(r["stability"] is None for r in unchecked["rows"])
    # A failed check is kept: not offered again, and nothing is called from it.
    failed = results.niche_calls(_niches(), {"verdict": "failed", "text": "Could not regroup.", "n": 0})
    assert failed["ran"] and not failed["checked"] and all(r["stability"] is None for r in failed["rows"])


def test_the_headline_and_hypothesis_name_which_hold_up_and_which_are_doubtful():
    niches = results.niche_calls(_niches(), STABLE)
    line = headlines.niche_sentence(niches)
    assert line == "domain_0 (name domain_0) holds up; domain_1 (name domain_1) and 2 (name domain_2) are doubtful."
    said = headlines.niche_hypothesis(niches)
    assert said.startswith("domain_0 (name domain_0) may be a compartment the tissue forms")
    assert "Check domain_1 (name domain_1) and 2 (name domain_2) before naming them" in said
    assert "p" not in said.replace("compartment", "").split()  # never "real because p"
    assert headlines.niche_sentence(results.niche_calls(_niches(), {"clusters": []})) is not None  # few images
    assert headlines.niche_sentence({"rows": [{"id": "x", "verdict": None}]}) is None


def test_in_your_result_says_when_a_neighborhood_is_in_few_images():
    body = {"column": "nbh", "groups": [{"id": "domain_2", "count": 100}],
            "niches": {"rows": [{"id": "domain_2", "present": 2, "n_images": 8}], "presence": 0.01}}
    said = reading.in_result("neighborhoods", "sizes", body)
    assert any("only 2 of 8 images" in s["text"] for s in said)


# -- the offers ----------------------------------------------------------------------------------------------


def _summary_body(niches, run_id="r1"):
    return {"run_id": run_id, "column": "nbh", "niches": niches,
            "headline": {"strong": "5 neighborhoods", "rest": " across 500 cells."}}


def test_use_these_names_adds_a_name_groups_step_with_the_suggested_names(monkeypatch):
    monkeypatch.setattr(notebooks.store, "get_result", lambda nid, key: STABLE)
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell: _work())
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels", "condition": "samples"})
    body, said = notebooks._niches_read("nb", "c1", {"cells": []}, _summary_body(_niches()))  # noqa: SLF001
    offer = body["niches"]["name_offer"]
    assert offer["tool"] == "name_groups" and offer["label"] == "Use these names"
    assert offer["params"] == {"source": "nbh", "names": {f"domain_{i}": f"name domain_{i}" for i in range(5)}}
    assert "the original column is kept" in offer["text"] and "nbh" not in offer["text"]
    compare = body["niches"]["compare"]
    assert compare["offers"] == [{"label": "condition", "tool": "compare",
                                  "params": {"what": "composition", "source": "nbh", "by": "condition"}}]
    assert "each sample counted once" in compare["text"]
    # The check's calls, the headline and the hypothesis.
    assert body["stability"] is STABLE and body["niches"]["checked"]
    assert body["headline"]["rest"].endswith("are doubtful.")
    assert said.startswith("domain_0")  # a label as written, never re-cased


def test_compare_by_says_why_not_with_one_image_or_no_sample_column(monkeypatch):
    monkeypatch.setattr(notebooks.store, "get_result", lambda nid, key: None)
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell: _work())
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels"})
    body, _ = notebooks._niches_read("nb", "c1", {"cells": []}, _summary_body(_niches()))  # noqa: SLF001
    assert body["niches"]["compare"] == {"offers": [], "reason": "No sample column (such as condition) to compare "
                                                                  "by; add one in Prepare data."}
    one = _niches(n_images=1)
    body, _ = notebooks._niches_read("nb", "c1", {"cells": []}, _summary_body(one))  # noqa: SLF001
    assert body["niches"]["compare"]["reason"].startswith("One image")
    assert "stability" not in body


def test_the_summary_carries_the_table_and_the_hypothesis(monkeypatch):
    monkeypatch.setattr(notebooks, "_summary", lambda nid, cid, refresh=False: _summary_body(_niches()))
    monkeypatch.setattr(notebooks.store, "load", lambda nid: {"cells": [{"id": "c1", "tool": "neighborhoods"}],
                                                              "working": {"data_mode": "imaging"}})
    monkeypatch.setattr(notebooks.store, "get_result", lambda nid, key: STABLE)
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell: _work())
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels"})
    out = notebooks.summary("nb", "c1")
    assert out["niches"]["rows"][0]["verdict"] == "Holds up"
    assert out["interpretation"]["kind"] == "hypothesis"
    assert "may be a compartment the tissue forms" in out["interpretation"]["text"]


# -- the page ------------------------------------------------------------------------------------------------


def test_the_page_draws_the_table_and_wires_both_offers():
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert 'tool === "neighborhoods" && body.niches' in cells and "function nicheTable(" in cells
    table = cells[cells.index("function nicheTable("):cells.index("// Every cell of the embedding")]
    assert "niches.name_offer" in table and "ctx.addTool(offer.tool, offer.params || {}, cell.id, { offer: true })" in table
    assert 'button("Compare by…"' in table and "ctx.menu(e.currentTarget, compare.offers" in table
    assert "compare.reason" in table and "ctx.refreshResult(cell.id)" in table
    # No jargon in what is on screen: "log2" only inside tooltips.
    visible = [line for line in table.splitlines() if "log2" in line]
    assert all("tip" in line for line in visible), visible
    work = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert "refreshResult: (id) =>" in work
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    start = css.index("/* Neighborhood detection: each neighborhood across images")
    end = css.find("\n/* ", start + 1)
    block = css[start:end if end > 0 else len(css)]
    selectors = [line.split("{")[0].strip() for line in block.splitlines() if "{" in line]
    assert selectors and all(s.startswith(".sm-") for part in selectors for s in part.split(","))


def test_the_plugin_version_moved_with_the_page():
    from plexora.plugins import scimap

    # Dated slugs sort by day: any later bump still passes.
    assert scimap.VERSION >= "20261205_"


def test_the_last_card_says_which_neighborhoods_hold_up(monkeypatch):
    from plexora.plugins.scimap.server import store, workflow

    kept = {"r_n": {"headline": {"strong": "5 neighborhoods", "rest": " across 500 cells."}, "niches": _niches()},
            "r_n:stability:1": STABLE}
    monkeypatch.setattr(store, "get_result", lambda nb, key: kept.get(key))
    cell = {"id": "n", "tool": "neighborhoods", "params": {}, "run": {"status": "done", "run_id": "r_n"},
            "state": "done", "created_at": 1}
    doc = {"id": "nb", "context": {"kind": "project", "id": "a", "name": "a", "projects": ["a"]},
           "working": {"path": "/tmp/x.h5ad"}, "cells": [cell],
           "workflow": {"mode": "guided", "guide": "imaging-first-analysis", "status": "active", "choices": {},
                        "skipped": [], "reached": 0, "started_at": 1}}
    work = {"exists": True, "images": ["a", "b"], "n_cells": 500, "markers": ["CD3"], "columns": [],
            "data_mode": "imaging"}
    card = workflow.final_summary(doc, work, [{"id": "neighborhoods", "status": "done", "cells": ["n"]}])
    texts = [item["text"] for section in card.get("sections") or [] if section.get("id") == "could_mean"
             for item in section.get("items") or []]
    assert any("may be a compartment the tissue forms" in t for t in texts), card
