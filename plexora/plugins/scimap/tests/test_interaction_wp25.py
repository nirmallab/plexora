"""WP25: Cell-cell interaction -- avoidance, rare kinds, order, unit (P0).

- Two kinds kept apart are named and tested, never dropped: the floor is on
  the expected count only (COMPUTATIONAL-R5-01).
- The headline names pairs only among kinds above a size floor, with both
  counts, and says when the extremes come from smaller kinds
  (INTERPRETATION-R5-01, BIOLOGIST-R5-07).
- Rows with "(n=...)" sort as their labels do, 0..21 (INTERPRETATION-R5-04).
- One replicate resolver: 2 images x 3 patients is n = 3 (COMPUTATIONAL-R5-03).
- The run's unit is the cross-image test's, the edges descriptive (POWER-USER-R5-01).
- One aggregate word on subtitle and colour bar (INTERPRETATION-R5-11, POWER-USER-R5-02).
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import export, figures, headlines, notebooks, results, tools, views

ROWS = {f"i{k}": {"patient": f"P{k // 2}", "condition": "ctrl" if k < 4 else "trt"} for k in range(6)}


@pytest.fixture
def roles(monkeypatch):
    now = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    return now


@pytest.fixture(scope="module")
def apart(tmp_path_factory):
    """R5 c02: A left, B right with a 100-unit gap, C mixed; 6 images from 3 patients
    (2 each), and a rare kind R of about 10 cells per image."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(1)
    frames = []
    for k in range(6):
        n = 2000
        x, y = rng.uniform(0, 1000, n), rng.uniform(0, 1000, n)
        kind = np.where(rng.random(n) < 0.3, "C", np.where(x < 450, "A", np.where(x > 550, "B", "C")))
        kind[rng.choice(n, 10, replace=False)] = "R"
        frames.append(pd.DataFrame({"X_centroid": x, "Y_centroid": y, "imageid": f"i{k}",
                                    "patient": f"P{k // 2}", "ct": kind}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "patient", "ct"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("apart") / "apart.h5ad"
    ad.AnnData(X=rng.random((len(obs), 2)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["m1", "m2"])).write_h5ad(path)
    adapter.execute(str(path), "sp.spatialCooccurrence",
                    {"phenotype": "ct", "graphMethod": "radius", "radius": 30.0, "nPerms": 100, "randomState": 0,
                     "imageId": "imageid", "label": "co"}, label="co")
    adapter.execute(str(path), "tl.summarizeSamples",
                    {"values": "co", "nullValue": 0.0, "replicateBy": "patient", "label": "co_across",
                     "recompute": True}, label="co_across")
    work = {"images": [f"i{k}" for k in range(6)], "n_cells": len(obs), "data_mode": "imaging",
            "image_column": "imageid"}
    return str(path), work


def _summary(apart, floor=None):
    path, work = apart
    eff = {"label": "co", "inputs": {"source": "ct", "replicate": "patient"}, "kwargs": {"phenotype": "ct"},
           "display": {"headline_floor": floor} if floor else {}}
    return results.summarize("interaction", eff, path, work)


# -- COMPUTATIONAL-R5-01: avoidance is named and tested ------------------------------------------


def test_computational_r5_01_c02_cooc_exclusion_names_a_and_b_and_tests_them(apart):
    body = _summary(apart)
    said = headlines.text(body["headline"])
    assert re.search(r"A \([\d,]+ cells\) and B \([\d,]+ cells\) are never neighbors in 6 of 6 images; "
                     r"about [\d,]+ expected", said), said
    ab = next(p for p in body["pairs"] if {p["from"], p["to"]} == {"A", "B"})
    assert ab["observed"] == 0 and ab["absent"] == 6 and not ab["floored"]
    assert ab["expected"] > 500
    # Kept in the cross-image test: it carries the test's p like every other pair.
    assert ab.get("p") is not None and ab.get("n_replicates") == 3
    assert ["A", "B"] in body["contract"]["never_seen"]


def test_computational_r5_01_the_floor_is_on_the_expected_count_only():
    assert headlines._floored({"expected": 2500.0, "observed": 0.0}) is False
    assert headlines._floored({"expected": 2500.0, "observed": 1.0}) is False
    assert headlines._floored({"expected": 2.0, "observed": 100.0}) is True
    made = headlines.region_enrichment([{"feature": "T", "roi": "Tumour", "log2Ratio": -8.0, "observed": 0.0,
                                         "expected": 400.0}], "regions")
    assert made["contract"]["floored"] == 0
    assert "Most under-represented: T in Tumour" in made["headline"]["strong"]


def test_computational_r5_01_a_never_seen_pair_with_no_enrichment_leads():
    pairs = [{"from": "A", "to": "B", "log_ratio": -11.3, "observed": 0.0, "expected": 2477.7, "n_images": 6,
              "above": 0, "absent": 6, "floored": False}]
    said = headlines.text(headlines.interaction(pairs, n_images=6, symmetric=True)["headline"])
    assert said.startswith("A and B are never neighbors in 6 of 6 images; about 2,500 expected.")
    one = headlines.interaction([{**pairs[0], "n_images": 1, "absent": 1}], n_images=1, symmetric=True)
    assert headlines.text(one["headline"]).startswith("A and B are never neighbors; about 2,500 expected.")


# -- INTERPRETATION-R5-01: the headline's kinds --------------------------------------------------


def _pair(a, b, ratio, e=40.0):
    return {"from": a, "to": b, "log_ratio": ratio, "observed": 2 ** ratio * e, "expected": e, "n_images": 1,
            "above": int(ratio > 0), "absent": 0, "floored": False}


def test_interpretation_r5_01_the_headline_skips_kinds_under_the_floor_and_says_so():
    kinds = {"6": {"cells": 12107, "large": True}, "9": {"cells": 3884, "large": True},
             "21": {"cells": 25, "large": False}}
    pairs = [_pair("6", "21", 3.9), _pair("6", "9", 1.0), _pair("9", "9", -0.5)]
    made = headlines.interaction(pairs, n_images=1, symmetric=True, kinds=kinds)
    said = headlines.text(made["headline"])
    assert said.startswith("6 (12,107 cells) next to 9 (3,884 cells): 2x chance; least: 9 cells next to each other (3,884 cells), "
                           "0.71x.")
    assert "The most extreme pairs involve kinds under 50 cells; see the matrix." in \
        " ".join(n["text"] for n in made["notes"])
    assert made["contract"]["kind_floor"] == {"cells": 50, "share": 0.5, "below": ["21"]}
    # Every kind large: no such line.
    big = {k: {**v, "large": True} for k, v in kinds.items()}
    assert "see the matrix" not in " ".join(n["text"] for n in headlines.interaction(
        pairs, n_images=1, symmetric=True, kinds=big)["notes"])


def test_interpretation_r5_01_kind_sizes_follow_the_setting(apart):
    body = _summary(apart)
    assert body["kinds"]["R"] == {"cells": 60, "large": False}
    assert body["kinds"]["A"]["large"] and body["kinds"]["A"]["cells"] > 1000
    assert "R" not in headlines.text(body["headline"]).split(". The most extreme")[0]
    # The setting: 5 cells and 0.1% of an image let R into the headline pool.
    low = _summary(apart, floor={"cells": 5, "share": 0.1})
    assert low["kinds"]["R"]["large"] and low["kind_floor"] == {"cells": 5, "share": 0.1}


def test_interpretation_r5_01_the_floor_is_a_step_setting_stored_with_the_run(roles):
    roles.update({"ct": "labels"})
    work = {"images": ["a"], "image_column": "imageid", "columns": [{"name": "ct", "n": 3}], "uns": []}
    fields = {f["name"]: f for f in tools.TOOLS["interaction"]["fields"]}
    assert fields["min_cells"]["default"] == 50 and fields["min_share"]["default"] == 0.5
    eff = tools.effective("interaction", {"source": "ct", "min_cells": 20}, work, {"cells": []}, "c1")
    assert eff["display"]["headline_floor"] == {"cells": 20.0, "share": 0.5}


# -- INTERPRETATION-R5-04: natural order with the n note ------------------------------------------


def test_interpretation_r5_04_labels_0_to_21_in_natural_order_on_page_and_export(tmp_path):
    sm = pytest.importorskip("scimappro")
    import anndata as ad

    rng = np.random.default_rng(2)
    n = 3000
    obs = pd.DataFrame({"X_centroid": rng.uniform(0, 800, n), "Y_centroid": rng.uniform(0, 800, n),
                        "imageid": "i1", "leiden": rng.integers(0, 22, n).astype(str)},
                       index=[f"c{i}" for i in range(n)])
    data = ad.AnnData(X=np.zeros((n, 1), dtype="float32"), obs=obs)
    sm.sp.spatialCooccurrence(data, phenotype="leiden", radius=40.0, nPerms=20, label="co", verbose=False)
    natural = [str(i) for i in range(22)]
    assert results.natural([f"{i} (n={i * 100:,})" for i in (10, 2, 21, 0, 1)]) == [
        "0 (n=0)", "1 (n=100)", "2 (n=200)", "10 (n=1,000)", "21 (n=2,100)"]
    assert results.natural(["CD10", "CD8", "CD4"]) == ["CD4", "CD8", "CD10"]
    # The page: SCIMAP Pro's interactive matrix after Plexora's axis order.
    figure = sm.pl.spatialCooccurrence(data, label="co", interactive=True, returnFig=True, show=False,
                                       verbose=False)
    figure = (figure[0] if isinstance(figure, tuple) else figure).to_plotly_json()
    data_, layout = figure["data"], figure["layout"]
    figures._natural_axes(data_, layout, {"fn": "spatialCooccurrence", "kwargs": {}})
    rows = [str(y).split(" (n=")[0] for y in layout["yaxis"]["categoryarray"]]
    assert rows == natural and [str(x) for x in layout["xaxis"]["categoryarray"]] == natural
    # The same half matrix: the cell below the diagonal is empty, above it drawn.
    heat = [t for t in data_ if t.get("type") == "heatmap" and t.get("customdata") is not None][-1]
    z = np.asarray(figures._decode(heat["z"]), dtype=float)
    ys = [str(y).split(" (n=")[0] for y in heat["y"]]
    xs = [str(x) for x in heat["x"]]
    i, j = ys.index("10"), xs.index("2")
    assert np.isnan(z[i, j]) and np.isfinite(z[ys.index("2"), xs.index("10")])
    # The download: SCIMAP Pro's printed figure, same order, upper triangle.
    drawn = sm.pl.spatialCooccurrence(data, label="co", returnData=True, show=False, verbose=False)
    drawn = drawn[-1] if isinstance(drawn, tuple) else drawn
    assert [str(r) for r in drawn.index] == natural and [str(c) for c in drawn.columns] == natural


# -- COMPUTATIONAL-R5-03: one replicate resolver --------------------------------------------------


def test_computational_r5_03_two_images_by_three_patients_is_n_3(monkeypatch, roles):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    monkeypatch.setattr(tools, "_sample_rows", lambda document: ROWS)
    roles.update({"patient": "samples", "condition": "samples", "ct": "labels"})
    work = {"images": sorted(ROWS), "image_column": "imageid", "uns": [],
            "columns": [{"name": "patient", "n": 3}, {"name": "condition", "n": 2}, {"name": "ct", "n": 3}]}
    assert tools.replicate_for({}, work, roles) == "patient"
    assert tools.compare_prefill({}, work, roles)["replicate"] == "patient"
    eff = tools.effective("interaction", {"source": "ct"}, work, {"cells": []}, "c1")
    across = next(a for a in eff["after"] if a["key"] == "tl.summarizeSamples")
    assert across["kwargs"]["replicateBy"] == "patient" and across["unit"] is True
    assert eff["across"] == {"replicate": "patient", "n": 3}
    # Shown in the chip, and pinned into the settings after the run like Compare's.
    assert "Across 3 patients" in tools.chips("interaction", eff, work)
    assert tools.pins("interaction", {"source": "ct"}, eff)["replicate"] == "patient"
    assert tools.ran_on({"tool": "interaction", "run": {"status": "done", "effective": eff}})["replicate"] == "patient"
    # A choice in the settings wins.
    chosen = tools.effective("interaction", {"source": "ct", "replicate": "condition"}, work, {"cells": []}, "c1")
    assert chosen["across"] == {"replicate": "condition", "n": 2}


def test_computational_r5_03_a_patient_column_is_the_unit_whichever_groups_its_images_are_in(monkeypatch, roles):
    roles.update({"patient": "samples"})
    work = {"images": sorted(ROWS), "image_column": "imageid", "columns": [{"name": "patient", "n": 3}]}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {k: {"patient": v["patient"]}
                                                                 for k, v in ROWS.items()})
    assert tools.replicate_for({}, work, roles) == "patient"
    # Paired: every patient in both arms. A test against chance still counts each patient once (2027-01-01: the image
    # became the unit without a word, and the same design between groups was false 27.8% of the time).
    crossed = {f"i{k}": {"patient": f"P{k % 3}", "condition": "ctrl" if k < 3 else "trt"} for k in range(6)}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: crossed)
    roles.update({"condition": "samples"})
    work["columns"].append({"name": "condition", "n": 2})
    assert tools.replicate_for({}, work, roles) == "patient"


def test_computational_r5_03_expression_between_regions_uses_the_same_resolver(monkeypatch, roles):
    monkeypatch.setattr(tools, "_sample_rows", lambda document: ROWS)
    roles.update({"patient": "samples", "condition": "samples", "roi": "regions"})
    work = {"images": sorted(ROWS), "image_column": "imageid", "uns": [], "layers": ["raw"], "markers": ["m1"],
            "columns": [{"name": "patient", "n": 3}, {"name": "condition", "n": 2}, {"name": "roi", "n": 2}]}
    eff = tools.effective("region_expression", {"roi": "roi", "target": "T", "reference": "S", "by_type": False},
                          work, {"cells": []}, "c1")
    assert eff["kwargs"]["replicateBy"] == "patient"


# -- POWER-USER-R5-01: the run's unit ------------------------------------------------------------


def test_power_user_r5_01_the_run_records_the_test_unit_and_keeps_the_edges_descriptive(monkeypatch):
    from plexora.plugins.scimap.server import adapter

    units = {"co": {"unit": "edge", "nReplicates": 1419728}, "co_across": {"unit": "patient", "nReplicates": 3}}
    monkeypatch.setattr(adapter, "execute", lambda path, key, kwargs, label=None, **_: {
        "outputs": [], "experimental_unit": units[label]})
    effective = {"key": "sp.spatialCooccurrence", "kwargs": {}, "label": "co", "before": [],
                 "after": [{"key": "tl.summarizeSamples", "label": "co_across", "unit": True, "kwargs": {}}]}
    job = SimpleNamespace(cancel_requested=False, say=lambda *a, **k: None)
    outcome, _ = notebooks._calls({"path": "x"}, effective, {}, "r1", job, [])
    record = outcome["experimental_unit"]
    assert record == {"unit": "patient", "nReplicates": 3,
                      "descriptive": {"unit": "edge", "nReplicates": 1419728}}
    line = headlines.unit_line(record, {"images": [f"i{k}" for k in range(6)]})
    assert line["text"] == ("3 patients, each counted once in the test across images (6 images, 1,419,728 "
                            "neighbor pairs).")
    assert line["unit"] == "patient" and line["n"] == 3


def test_power_user_r5_01_the_summary_reads_the_unit_from_the_cross_image_test(apart):
    body = _summary(apart)
    assert body["unit"]["text"].startswith("3 patients, each counted once in the test across images (6 images")
    assert body["contract"]["unit"] == "patient" and body["contract"]["n"] == 3


# -- INTERPRETATION-R5-11 / POWER-USER-R5-02: one aggregate word ----------------------------------


def test_interpretation_r5_11_power_user_r5_02_subtitle_and_colour_bar_say_median(apart):
    view = next(v for v in views.CATALOGUE["interaction"] if v.id == "matrix")
    c = SimpleNamespace(many=True, images=["a", "b", "c"])
    note = figures._pooling_note(view, c, {"kwargs": {}}, {}, "", "")
    assert note == "The median of the 3 images' log ratios, each image counted once"
    assert _summary(apart)["aggregate"] == results.INTERACTION_AGGREGATE == "median"
    sm = pytest.importorskip("scimappro")
    import anndata as ad

    figure = sm.pl.spatialCooccurrence(ad.read_h5ad(apart[0]), label="co", interactive=True, returnFig=True,
                                       show=False, verbose=False)
    figure = figure[0] if isinstance(figure, tuple) else figure
    bars = [t.colorbar.title.text for t in figure.data if getattr(t, "colorbar", None) is not None
            and t.colorbar.title and t.colorbar.title.text]
    assert any(f"({results.INTERACTION_AGGREGATE} over images)" in b for b in bars)


def test_power_user_r5_01_the_export_names_the_test_unit_and_the_pairs_describe():
    note = export._unit_note({"unit": "patient", "nReplicates": 3,
                              "descriptive": {"unit": "edge", "nReplicates": 1419728}})
    assert note == ("\n\nUnit: 3 patient, each counted once in the test across images; 1419728 neighbor pairs "
                    "describe them.")
    assert export._unit_note({"unit": "edge", "nReplicates": 9}) == (
        "\n\nUnit: 9 neighbor pairs, not independent: describes, does not test.")


def test_computational_r5_03_too_few_patients_to_test_is_said_and_the_unit_is_still_the_patient():
    across = {"n": 2, "unit": "patient", "column": "patient", "min_p": None, "can_reach_alpha": False,
              "n_tested": 0}
    made = headlines.interaction([_pair("A", "B", 1.0)], n_images=3, symmetric=True, across=across)
    assert "With 2 patients there are too few to test across them: this describes the images." in \
        [n["text"] for n in made["notes"]]
    assert made["contract"]["across_images"]["tested"] is False and made["contract"]["p_read"] is False
    record = results.interaction_unit({"unitOfReplication": "edge", "nReplicates": 470370}, across)
    assert record == {"unit": "patient", "nReplicates": 2,
                      "descriptive": {"unit": "edge", "nReplicates": 470370}}
    assert results.interaction_unit({"unitOfReplication": "edge", "nReplicates": 9}, None) == {
        "unit": "edge", "nReplicates": 9}


def test_a_site_nested_in_the_condition_is_never_the_unit(monkeypatch, roles):
    """One image per patient, and every dMMR tumor in the cecum: each site falls inside one MMR status, yet the
    unit is the image (one per patient), never the site."""
    sites = {"pMMR": ["Rectum", "Rectum", "Sigmoid", "Sigmoid"], "dMMR": ["Cecum", "Cecum"]}
    rows, k = {}, 0
    for mmr, places in sites.items():
        for site in places:
            rows[f"i{k}"] = {"patient": f"P{k}", "MMR": mmr, "site": site}
            k += 1
    roles.update({"patient": "samples", "MMR": "samples", "site": "samples"})
    work = {"images": sorted(rows), "image_column": "imageid",
            "columns": [{"name": "patient", "n": 6}, {"name": "MMR", "n": 2}, {"name": "site", "n": 3}]}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    assert tools.replicate_for({}, work, roles) == "imageid"
    assert tools.compare_prefill({}, work, roles)["replicate"] == "imageid"
    # The same without a patient column: a site is what a patient has, not the patient.
    monkeypatch.setattr(tools, "_sample_rows",
                        lambda document: {i: {c: v for c, v in r.items() if c != "patient"} for i, r in rows.items()})
    assert tools.replicate_for({}, work, roles) == "imageid"


def test_patients_numbered_one_two_three_are_still_the_unit(monkeypatch, roles):
    rows = {f"i{k}": {"patient": str(k // 2 + 1), "condition": "ctrl" if k < 6 else "trt"} for k in range(12)}
    roles.update({"patient": "samples", "condition": "samples"})
    work = {"images": sorted(rows), "image_column": "imageid",
            "columns": [{"name": "patient", "n": 6}, {"name": "condition", "n": 2}]}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    assert tools.replicate_for({}, work, roles) == "patient"
    assert tools.compare_prefill({}, work, roles)["by"] == "condition"


def test_the_distance_guide_names_the_colors_the_plot_draws():
    """Against chance draws closer in red (`views.CHANCE_CMAP`); its reading guide says the same."""
    from pathlib import Path

    from plexora.plugins.scimap.server import views

    assert views.CHANCE_CMAP == "RdBu" and "below 0, red, closer" in views.CHANCE_TITLE
    text = (Path(tools.__file__).parents[1] / "guides" / "reading" / "distance.yaml").read_text(encoding="utf-8")
    assert "red (below 0) is closer" in text and "below 0 (red)" in text and "above 0 (blue)" in text
    assert "The diagonal is red." in text and "blue (below 0)" not in text
