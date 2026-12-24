"""The QC review's ledger: every flag of every cell, recounted for any set of decisions with overlap counted once,
checked against a brute-force count over the cells themselves, and against SCIMAP Pro's own count of the
condition Apply hands to `tl.subset`."""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import qcfindings, qcledger, qcreview

sm = pytest.importorskip("scimappro")
anndata = pytest.importorskip("anndata")

L = "quality_r30"
WORK = {"markers": ["CD3", "CD8", "DNA1", "DNA2"], "image_column": "imageid", "images": ["a", "b", "c"],
        "columns": [{"name": "Area", "kind": "number"}], "exists": True}


def _eff(cycles=True):
    checks = {"image": ["b", "c"], "images": f"{L}_images", "size": "Area", "size_split": True, "dna": "DNA1",
              "dna_source": "marker", "mads": 5.0, "image_mads": 3.5, "per_image": True,
              "position": {"metrics": f"{L}_qc", "crowded": f"{L}_crowded", "min_neighbors": 1, "mads": 5.0,
                           "edge": False}}
    if cycles:
        checks["cycles"] = {"column": f"{L}_cycles", "said": "the channel names"}
    return {"label": L, "key": "sp.filterSpatialOutliers", "checks": checks,
            "kwargs": {"metrics": f"{L}_qc", "imageId": "imageid", "dropEdge": False}}


def cells(tmp_path, n=900, seed=7):
    """Cells of three images with every kind of flag, overlapping on purpose."""
    rng = np.random.default_rng(seed)
    images = np.repeat(["a", "b", "c"], n // 3)
    fail = lambda p: np.where(rng.random(n) < p, "fail", "pass")  # noqa: E731
    obs = pd.DataFrame({
        "imageid": pd.Categorical(images),
        "X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n),
        "Area": rng.gamma(9, 20, n),
        f"{L}_small": pd.Categorical(fail(0.06)), f"{L}_large": pd.Categorical(fail(0.04)),
        f"{L}_dna": pd.Categorical(fail(0.05)),
        f"{L}_images": pd.Categorical(np.where(images == "c", "fail", "pass")),
        f"{L}_qc_neighbors": rng.poisson(3, n).astype("float32"),
        f"{L}_crowded": pd.Categorical(np.where(rng.random(n) < 0.05, "crowded", "keep")),
        f"{L}_qc_isEdge": pd.Categorical(np.where(rng.random(n) < 0.08, "edge", "interior")),
        f"{L}_image": rng.random(n) > 0.07,
        f"{L}_cycles": rng.choice([1, 2, 3], n, p=[0.05, 0.1, 0.85]).astype("int16"),
    }, index=[str(i) for i in range(n)])
    reasons = np.where(rng.random(n) < 0.5, "tissue fold", "out of focus")
    obs[f"{L}_image_reason"] = pd.Categorical(np.where(obs[f"{L}_image"], "", reasons))
    # Image a had no image QC: its False cells are not flagged (the check names the images it read).
    obs[L] = pd.Categorical(np.repeat("keep", n))
    X = rng.gamma(2, 30, (n, 4)).astype("float32")
    adata = anndata.AnnData(X, obs=obs, var=pd.DataFrame(index=WORK["markers"]))
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    return path, obs


def brute(obs, decisions, through=None, out=()):
    """Which cells the decisions leave out, cell by cell."""
    flagged = {
        "small": obs[f"{L}_small"].astype(str) == "fail",
        "large": obs[f"{L}_large"].astype(str) == "fail",
        "dna": obs[f"{L}_dna"].astype(str) == "fail",
        "images": obs[f"{L}_images"].astype(str) == "fail",
        "isolated": obs[f"{L}_qc_neighbors"] < 1,
        "crowded": obs[f"{L}_crowded"].astype(str) == "crowded",
        "edge": obs[f"{L}_qc_isEdge"].astype(str) == "edge",
    }
    qc = (~obs[f"{L}_image"]) & obs["imageid"].astype(str).isin(["b", "c"])
    for reason in ("tissue fold", "out of focus"):
        flagged[f"image_qc:{reason.replace(' ', '_')}"] = qc & (obs[f"{L}_image_reason"].astype(str) == reason)
    gone = pd.Series(False, index=obs.index)
    for fid, made in decisions.items():
        if fid == qcfindings.CYCLES or made.get("choice") != "exclude":
            continue
        hit = flagged[fid]
        if made.get("except"):
            hit = hit & ~obs["imageid"].astype(str).isin(made["except"])
        gone |= hit
    made = decisions.get(qcfindings.CYCLES) or {}
    if made.get("choice") == "exclude":
        if made.get("lost") is not False:
            gone |= obs[f"{L}_cycles"] < through
        gone |= obs["imageid"].astype(str).isin(list(out))
    return gone, flagged


def test_the_findings_are_built_from_what_the_run_did(tmp_path):
    path, _ = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    ids = [f["id"] for f in ledger["findings"]]
    assert ids[:2] == ["image_qc:tissue_fold", "image_qc:out_of_focus"] or \
        ids[:2] == ["image_qc:out_of_focus", "image_qc:tissue_fold"]
    assert ids[2:] == ["cycles", "images", "small", "large", "dna", "isolated", "crowded", "edge"]
    by = {f["id"]: f for f in ledger["findings"]}
    assert by["isolated"]["suggest"] == by["crowded"]["suggest"] == "keep"
    assert by["small"]["suggest"] == "exclude" and by["cycles"]["unit"] == "cycles"
    # An older run (no crowded column, no split size) still opens, with what it has.
    old = _eff(cycles=False)
    old["checks"].pop("size_split")
    old["checks"].pop("position")
    found = [f["id"] for f in qcfindings.findings(old, WORK, qcledger.ObsTable(path))]
    assert "small" not in found and "cycles" not in found and "crowded" in found and "edge" in found


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_impact_counts_every_cell_once_as_a_brute_force_count_does(tmp_path, seed):
    path, obs = cells(tmp_path, seed=seed)
    ledger = qcledger.build(path, _eff(), WORK)
    ids = [f["id"] for f in ledger["findings"] if f["id"] != qcfindings.CYCLES]
    rng = np.random.default_rng(seed)
    for trial in range(6):
        decisions = {fid: {"choice": "exclude" if rng.random() < 0.5 else "keep"} for fid in ids}
        decisions["small"] = {"choice": "exclude", "except": ["b"]} if trial % 2 else {"choice": "exclude"}
        decisions[qcfindings.CYCLES] = {"choice": "exclude" if trial % 3 else "keep", "through": 2,
                                        "out": ["a"] if trial == 4 else []}
        if trial in (2, 4):
            decisions[qcfindings.CYCLES]["lost"] = False
        made = qcledger.impact(ledger, decisions)
        gone, flagged = brute(obs, decisions, through=2, out=["a"] if trial == 4 else [])
        assert made["excluded"] == int(gone.sum())
        assert made["n"] == len(obs)
        for row in made["images"]:
            mine = obs["imageid"].astype(str) == row["image"]
            assert row["excluded"] == int((gone & mine).sum())
        for fid in ids:
            assert made["findings"][fid]["flagged"] == int(flagged[fid].sum())
        # What excluding a finding adds is what the others do not already take.
        for fid in ids:
            others = {k: v for k, v in decisions.items() if k != fid}
            without, _ = brute(obs, {**others, fid: {"choice": "keep"}}, through=2,
                               out=["a"] if trial == 4 else [])
            with_it, _ = brute(obs, {**others, fid: {**decisions.get(fid, {}), "choice": "exclude"}}, through=2,
                               out=["a"] if trial == 4 else [])
            stat = made["findings"][fid]
            assert stat["added"] == int((with_it & ~without).sum())
        assert sum(s["n"] for s in made["sets"]) <= made["excluded"]


def test_a_small_isolated_cell_goes_when_small_is_excluded_and_isolated_kept(tmp_path):
    """The defect the review fixes: the one reason per cell stored a small, isolated cell as "isolated", so
    keeping isolated cells kept it although size was ticked."""
    path, obs = cells(tmp_path)
    both = np.flatnonzero((obs[f"{L}_small"].astype(str) == "fail").to_numpy()
                          & (obs[f"{L}_qc_neighbors"] < 1).to_numpy())
    assert len(both), "the fixture needs a cell that is both"
    ledger = qcledger.build(path, _eff(), WORK)
    decisions = {f["id"]: {"choice": "keep"} for f in ledger["findings"]}
    decisions["small"] = {"choice": "exclude"}
    where, _ = qcreview.compile_where(ledger, decisions)
    kept = sm.tl.subset(str(path), where=where, countOnly=True, streamData=False, verbose=False)
    assert kept == qcledger.impact(ledger, decisions)["kept"] == len(obs) - int(
        (obs[f"{L}_small"].astype(str) == "fail").sum())
    from scimappro.tl import _where

    stays = _where.mask(qcledger.ObsTable(path), where)
    assert not stays[both].any()


def test_scimap_pro_counts_what_the_ledger_counts(tmp_path):
    path, obs = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    ids = [f["id"] for f in ledger["findings"]]
    for picks in itertools.islice(itertools.product(["exclude", "keep"], repeat=len(ids)), 0, 4096, 397):
        decisions = {fid: {"choice": c} for fid, c in zip(ids, picks)}
        decisions[qcfindings.CYCLES] = {**decisions[qcfindings.CYCLES], "through": 3, "out": ["b"],
                                        "lost": bool(sum(p == "exclude" for p in picks) % 2)}
        decisions["dna"] = {**decisions["dna"], "except": ["a", "c"]}
        where, markers = qcreview.compile_where(ledger, decisions)
        made = qcledger.impact(ledger, decisions)
        if where is None:
            assert made["excluded"] == 0
            continue
        assert sm.tl.subset(str(path), where=where, countOnly=True, streamData=False, verbose=False) == made["kept"]


def test_cycles_drop_the_markers_of_later_cycles(tmp_path):
    path, _ = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    ledger["cycles"]["cycles"] = [{"index": 1, "stain": "DNA1", "markers": ["CD3"]},
                                  {"index": 2, "stain": "DNA2", "markers": ["CD8"]},
                                  {"index": 3, "stain": "DNA3", "markers": []}]
    decisions = {qcfindings.CYCLES: {"choice": "exclude", "through": 1}}
    where, markers = qcreview.compile_where(ledger, decisions)
    assert markers == ["CD3", "DNA1", "DNA2"]
    assert {"obs": f"{L}_cycles", "min": 1} in where["all"]
    assert qcreview.compile_where(ledger, {qcfindings.CYCLES: {"choice": "keep"}}) == (None, None)


def test_undecided_findings_are_kept_unless_the_suggestions_are_asked_for(tmp_path):
    path, obs = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    assert qcledger.impact(ledger, {})["excluded"] == 0
    suggested = qcledger.impact(ledger, {}, suggested=True)
    decisions = {f["id"]: {"choice": f["suggest"]} for f in ledger["findings"]}
    decisions[qcfindings.CYCLES]["through"] = ledger["cycles"]["suggest_through"]
    assert suggested["excluded"] == qcledger.impact(ledger, decisions)["excluded"] > 0
    assert len(qcledger.undecided(ledger, {"small": {"choice": "keep"}})) == len(ledger["findings"]) - 1


def test_a_finding_that_flags_no_cell_needs_no_decision(tmp_path):
    path, obs = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    small = next(f for f in ledger["findings"] if f["id"] == "small")
    # Clear every small flag: the finding is still listed, never asked.
    ledger["rows"] = [[img, mask & ~(1 << small["bit"]), last, n] for img, mask, last, n in ledger["rows"]]
    assert "small" in qcledger.empty(ledger)
    assert "small" not in qcledger.undecided(ledger, {})
    assert "large" in qcledger.undecided(ledger, {})


def _cycles_ledger(suggest_through, suggest_out, images=("a", "b")):
    cycles = {"column": f"{L}_cycles", "suggest_through": suggest_through, "suggest_out": list(suggest_out),
              "cycles": [{"index": 1, "stain": "DNA_1", "markers": []},
                         {"index": 2, "stain": "DNA_2", "markers": ["CD3", "CD8"]},
                         {"index": 3, "stain": "DNA_3", "markers": ["CD20", "CD68"]}],
              "panel": {"keep_share": 0.95, "options": [{"kind": "best", "through": 3}]}}
    found = [{"id": qcfindings.CYCLES, "suggest": "exclude", "suggest_why": "SCIMAP Pro's suggestion."}]
    qcledger._cycle_suggestion(found, cycles, list(images), ["CD3", "CD8", "CD20", "CD68"])  # noqa: SLF001
    return {"images": list(images), "findings": found, "cycles": cycles, "rows": [], "markers": []}, found[0]


def test_no_image_leaves_for_cell_loss_unless_someone_says_so():
    """PCA CyCIF, 2026-12-09: SCIMAP Pro named both slides, and Exclude left every cell out."""
    ledger, _ = _cycles_ledger(3, ["a"])
    assert qcledger.out_of(ledger, {qcfindings.CYCLES: {"choice": "exclude"}}) == []
    assert qcledger.out_of(ledger, {}, suggested=True) == ["a"]
    assert qcledger.out_of(ledger, {qcfindings.CYCLES: {"choice": "exclude", "out": ["b"]}}) == ["b"]


def test_a_cut_that_names_every_image_or_drops_most_markers_is_not_suggested():
    ledger, finding = _cycles_ledger(3, ["a", "b"])
    assert ledger["cycles"]["suggest_out"] == [] and finding["suggest"] == "exclude"
    assert "every image out" in finding["suggest_why"]
    _, early = _cycles_ledger(1, [])
    assert early["suggest"] == "keep" and "keeps 0 of 4 markers" in early["suggest_why"]
    # Until a cycle is picked, the finding is counted at SCIMAP Pro's "Most data" option, not at its cut.
    ledger, _ = _cycles_ledger(1, [])
    assert qcledger.through_of(ledger, {}) == 3
    _, fine = _cycles_ledger(2, [])
    assert fine["suggest"] == "exclude"


def _three_cycles(ledger):
    ledger["cycles"]["cycles"] = [{"index": 1, "stain": "DNA1", "markers": ["CD3"]},
                                  {"index": 2, "stain": "DNA2", "markers": ["CD8"]},
                                  {"index": 3, "stain": "DNA3", "markers": []}]
    return ledger


def test_lost_off_keeps_the_lost_cells_and_still_drops_the_later_markers(tmp_path):
    """The cycles page's tick: off, cells lost before the cycle kept through stay; the markers of later cycles
    still go, and SCIMAP Pro, handed the compiled condition, keeps every cell (an empty `all`)."""
    path, obs = cells(tmp_path)
    ledger = _three_cycles(qcledger.build(path, _eff(), WORK))
    decisions = {qcfindings.CYCLES: {"choice": "exclude", "through": 1, "lost": False}}
    made = qcledger.impact(ledger, decisions)
    assert made["excluded"] == 0 and made["lost"] is False
    assert sorted(made["markers"]["dropped"]) == ["CD8"]
    where, markers = qcreview.compile_where(ledger, decisions)
    assert where == {"all": []} and markers == ["CD3", "DNA1", "DNA2"]
    assert sm.tl.subset(str(path), where=where, countOnly=True, streamData=False, verbose=False) == len(obs)
    # On, the same setting removes the lost cells.
    on = qcledger.impact(ledger, {qcfindings.CYCLES: {**decisions[qcfindings.CYCLES], "lost": True}})
    assert on["excluded"] == int((obs[f"{L}_cycles"] < 1).sum()) and on["lost"] is True


def test_images_left_out_go_whether_or_not_the_lost_cells_do(tmp_path):
    path, obs = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    for lost in (True, False):
        decisions = {qcfindings.CYCLES: {"choice": "exclude", "through": 3, "out": ["b"], "lost": lost}}
        gone, _ = brute(obs, decisions, through=3, out=["b"])
        made = qcledger.impact(ledger, decisions)
        assert made["excluded"] == int(gone.sum())
        assert made["out"] == ["b"]
        where, _ = qcreview.compile_where(ledger, decisions)
        assert sm.tl.subset(str(path), where=where, countOnly=True, streamData=False, verbose=False) == made["kept"]
    assert made["excluded"] == int((obs["imageid"].astype(str) == "b").sum())


def test_a_draft_made_before_the_tick_reads_as_it_did(tmp_path):
    """A stored cycles decision with no `lost` removed the lost cells: it still does, and clean_decisions keeps
    the tick only when it is a real yes or no."""
    path, _ = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    old = {qcfindings.CYCLES: {"choice": "exclude", "through": 3}}
    assert qcledger.lost_of(old) is True
    assert qcledger.impact(ledger, old)["excluded"] == qcledger.impact(
        ledger, {qcfindings.CYCLES: {**old[qcfindings.CYCLES], "lost": True}})["excluded"] > 0
    kept = qcreview.clean_decisions(ledger, {qcfindings.CYCLES: {"choice": "exclude", "through": 3, "lost": False}})
    assert kept[qcfindings.CYCLES]["lost"] is False
    junk = qcreview.clean_decisions(ledger, {qcfindings.CYCLES: {"choice": "exclude", "through": 3, "lost": "no"}})
    assert "lost" not in junk[qcfindings.CYCLES]


def test_the_cycles_reason_survives_the_wording_refresh(tmp_path):
    """The review reads a finding's wording from the registry each time it opens. The cycles suggestion's reason is
    worked out from the run's own loss, and was replaced by the registry's general sentence (2026-12-23)."""
    path, _ = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    finding = next(f for f in ledger["findings"] if f["id"] == qcfindings.CYCLES)
    finding["suggest_why"] = "Cutting at cycle 1 keeps 17 of 35 markers."
    finding["short"] = "old words"
    qcreview._fresh_words(ledger, {"effective": _eff()}, WORK)  # noqa: SLF001
    assert finding["suggest_why"] == "Cutting at cycle 1 keeps 17 of 35 markers."
    assert finding["short"] != "old words"


def test_the_neighbor_charts_have_a_readable_axis(tmp_path):
    """The Isolated and Crowded charts named their axis by the column (quality_r48_qc_neighbors)."""
    path, _ = cells(tmp_path)
    ledger = qcledger.build(path, _eff(), WORK)
    found = {f["id"]: f for f in ledger["findings"]}
    for fid in ("isolated", "crowded"):
        assert found[fid]["measure"]["title"] == "Neighbors within the radius"
