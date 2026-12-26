"""Cell polarization over many images (2026-12-26).

- The headline leads with a pair that passes the step's test across images, and says how many do.
- A marker that points one way whatever the neighbor is named as that, not as a partner.
- The shared-direction note counts the images of each marker; one line per marker and image ran to a paragraph.
- By image has the images as columns, standing group by group.
"""
import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import headlines, install, reading, results, views

IMAGES = [f"s{i:03d}" for i in range(200)]


def _across(rows, n=33, reach=True):
    return {"n": n, "unit": "patient", "min_p": 2e-10 if reach else 0.25, "can_reach_alpha": reach,
            "n_tested": len(rows),
            "rows": {k: {"p_adjusted": p, "n": n, "effect": e} for k, (e, p) in rows.items()}}


def _lead(rows, across):
    lead = [{"marker": m, "toward": t, "group": g, "effect": e, "cells": 900, "blocks": 90, "images": 43,
             "passed": 1, "p_adjusted": p, "n_replicates": 33} for (m, t, g), (e, p) in rows.items() if g == "all"]
    return headlines.polarization(lead, images=43, tested=9000, across=across)


def test_the_headline_leads_with_a_pair_that_passes_across_patients():
    rows = {("A", "B", "all"): (0.09, 0.4), ("CD163", "CD45", "all"): (-0.02, 0.0013),
            ("E", "F", "Tumor"): (0.05, 0.01)}
    made = _lead(rows, _across(rows))
    said = made["headline"]["strong"] + made["headline"]["rest"]
    assert said.startswith("CD163 points away from the cells carrying CD45 (mean score -0.020 over 43 images; "
                           "adjusted p 0.0013 across 33 patients).")
    assert "2 of 3 tested pairs pass" in said
    assert made["contract"]["p_read"] is True and made["contract"]["marker"] == "CD163"
    assert "not across" not in made["notes"][0]["text"] and "33 patients" in made["notes"][0]["text"]


def test_no_pass_too_few_and_no_test_are_said_apart():
    none = {("A", "B", "all"): (0.09, 0.4)}
    assert "none of 1 tested pairs passes" in _lead(none, _across(none))["headline"]["rest"]
    inside = {("A", "B", "all"): (0.09, 0.4), ("E", "F", "Tumor"): (0.05, 0.01)}
    assert "1 within one cell type does" in _lead(inside, _across(inside))["headline"]["rest"]
    few = _lead(none, _across(none, n=3, reach=False))
    assert "cannot reach p < 0.05" in few["headline"]["rest"] and few["contract"]["p_read"] is False
    without = _lead(none, None)
    assert "open One image for its p-values" in without["headline"]["rest"]
    assert without["notes"][0]["text"] == headlines.POLAR_UNIT


def test_a_marker_that_points_one_way_at_everything_is_named_as_that():
    edge = {("Pan-CK", f"M{i}", "Epithelial"): (0.04, 0.001 if i < 5 else 0.3) for i in range(8)}
    one = {("PD-1", f"M{i}", "all"): (0.03 if i == 0 else (-1) ** i * 0.002, 0.01 if i == 0 else 0.9)
           for i in range(8)}
    note = headlines.polar_alike(_across({**edge, **one}), group_column="celltypes")
    assert note["kind"] == "warning" and "8 of the 8" in note["text"] and "PD-1" not in note["text"]
    assert headlines.polar_alike(_across(one)) is None and headlines.polar_alike(None) is None
    # Passing pairs that disagree are partners told apart, not an edge.
    mixed = {("X", f"M{i}", "all"): (0.04 * (-1) ** i, 0.001) for i in range(8)}
    assert headlines.polar_alike(_across(mixed)) is None


def test_the_shared_direction_note_counts_images(monkeypatch):
    markers = [f"M{i}" for i in range(9)]
    record = {i: {"markers": np.array(markers), "sharedDirection": np.where(np.arange(9) <= n % 9, 0.3, 0.01)}
              for n, i in enumerate(IMAGES)}
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"images": record})
    shared = results._polar_shared("x", "v")
    assert shared[0] == "M0 in 200 images" and shared[-1] == "5 more markers" and len(shared) == 5
    few = {i: record[i] for i in IMAGES[:2]}
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"images": few})
    assert results._polar_shared("x", "v")[0] == "M0 in s000 (0.30)"


def test_the_across_table_is_read_and_the_views_open_on_its_pair(monkeypatch):
    frame = pd.DataFrame([{"image": i, "marker": m, "toward": t, "group": "all", "nCells": 60, "effect": e,
                           "pval_adj": 0.5} for i in IMAGES
                          for m, t, e in (("A", "B", 0.3), ("C", "D", 0.05))])
    across = pd.DataFrame({"n": [200, 200, 2], "mean": [0.3, 0.05, 1.0], "test": ["wilcoxon"] * 2 + ["insufficient"],
                           "pval_adj": [0.6, 0.001, np.nan]}, index=["A::B::all", "C::D::all", "E::F::all"])
    monkeypatch.setattr(results, "_uns_frame", lambda path, key: across if key.endswith("_across") else frame)
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"nReplicates": 200, "canReachAlpha": True,
                                                                 "unitOfReplication": "imageid", "minP": 1e-9})
    got = results._polar_across("x", "p")
    assert got["n_tested"] == 2 and got["unit"] == "image" and got["rows"][("C", "D", "all")]["n"] == 200
    assert results.polarization_top("x", "p") == ("C", "D")


def _ctx(n):
    c = views.Ctx(tool="polarization", label="p", source="celltypes", image="imageid", images=IMAGES[:n],
                  markers=["A", "B"], columns={}, layer=None, log=None, x="X", y="Y")
    c.tested, c.features, c.towards = True, ["A", "B"], ["A", "B"]
    c.polar_images, c.top, c.top_toward, c.image_groups = IMAGES[:n], "A", "B", ["MMR", "sex"]
    return c


def test_by_image_has_the_images_as_columns_group_by_group(monkeypatch):
    monkeypatch.setattr(install, "has_param", lambda key, name: True)
    view = next(v for v in views.CATALOGUE["polarization"] if v.id == "images")
    c = _ctx(200)
    o = views.defaults(view, c)
    assert o["image_group"] == "MMR" and o["polar_significant"] is False
    assert views.defaults(view, _ctx(4))["polar_significant"] is True
    one = next(v for v in views.CATALOGUE["polarization"] if v.id == "byimage")
    assert views.defaults(one, c)["polar_significant"] is False and views.defaults(one, _ctx(4))["polar_significant"]
    kw = view.kw(c, o)
    assert (kw["rows"], kw["columns"], kw["groupBy"], kw["marker"]) == ("toward", "image", "MMR", "A")
    assert view.title(c, o) == "A pointing toward the neighbors carrying each marker, in each image, by MMR " \
                               "(red toward, blue away)"
    monkeypatch.setattr(install, "has_param", lambda key, name: name != "groupBy")
    assert "groupBy" not in view.kw(c, o)  # an older SCIMAP Pro is called as before


def test_a_title_says_gray_only_where_squares_are_gray(monkeypatch):
    monkeypatch.setattr(install, "has_param", lambda key, name: True)
    view = next(v for v in views.CATALOGUE["polarization"] if v.id == "byimage")
    c = _ctx(4)
    assert "gray: adjusted p 0.05 or more" in view.title(c, views.defaults(view, c))
    assert "gray" not in view.title(c, {"polar_significant": False})
    monkeypatch.setattr(install, "has_param", lambda key, name: False)
    assert "hatched: adjusted p 0.05 or more" in view.title(c, {})


def test_significant_only_off_reaches_scimap_pro():
    """pVal=None was dropped with the unset arguments, so SCIMAP Pro greyed at its own 0.05."""
    from plexora.plugins.scimap.server import figures

    spec = {"fn": "spatialPolarization", "kwargs": {"kind": "heatmap", "pVal": None, "group": None, "_x": 1}}
    assert figures.call_text(spec) == "sm.pl.spatialPolarization(adata, kind='heatmap', pVal=None)"
    assert figures._given("pVal", None) and not figures._given("group", None) and not figures._given("_x", 1)


@pytest.mark.parametrize("view_id, said", [("matrix", "across 33 patients"), ("images", "Each square is one image")])
def test_in_your_result_says_the_unit_of_each_view(view_id, said):
    body = {"tested": True, "toward_column": None,
            "contract": {"n_images": 43, "marker": "A", "p_read": True, "across": {"n": 33, "unit": "patient"}},
            "pairs": [{"marker": "A", "toward": "B", "effect": 0.03, "p_adjusted": 0.002, "n_replicates": 33}]}
    assert said in str(reading._polarization("polarization", view_id, body, {}, {}, "imaging"))


def test_in_your_result_reads_what_the_view_shows():
    body = {"tested": True, "toward_column": None, "group_column": "celltypes",
            "contract": {"n_images": 43, "marker": "A", "p_read": True, "across": {"n": 33, "unit": "patient"}},
            "pairs": [{"marker": "PD-1", "toward": "PD-L1", "group": "all", "effect": 0.031, "images": 17,
                       "p_adjusted": 0.17, "n_replicates": 13}],
            "passes": [{"marker": "Pan-CK", "toward": t, "group": "Epithelial", "effect": 0.04, "p_adjusted": 0.001,
                        "n_replicates": 33} for t in ("CD45", "CD4", "CD3e", "CD68")]}

    def said(view_id, **opts):
        return str(reading._polarization("polarization", view_id, body, opts, {}, "imaging"))
    assert "Pan-CK in Epithelial points toward the cells carrying CD45, CD4, CD3e and 1 more." in \
        said("groups", polar_marker="Pan-CK")
    assert "No pair of PD-1 passes" in said("groups", polar_marker="PD-1")
    assert "No pair passes" in said("matrix")  # over all cells; the ones that pass are within a type
    rose = said("rose", polar_marker="PD-1", polar_toward="PD-L1")
    assert "(mean score +0.031 over 17 images; adjusted p 0.17 across 13 patients)" in rose and "tests nothing" in rose
    assert "this image's own score" in said("byimage")
