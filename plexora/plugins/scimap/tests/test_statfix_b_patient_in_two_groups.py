"""A patient with images in two groups: the images are never counted as separate samples without saying so. The
comparison is refused with the ways forward, a test against chance counts the patient, and the design check says it."""
import pytest

from plexora.plugins.scimap.server import adapter, designcheck, questions, store, tools

KINDS = ["T", "B", "Mac"]


def _world(monkeypatch, rows, said=None):
    columns = sorted({c for r in rows.values() for c in r})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: columns)
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels", **{c: "samples" for c in columns}})
    monkeypatch.setattr(designcheck, "declared", lambda notebook: dict(said or {}))
    work = {"exists": True, "path": None, "images": list(rows), "image_column": "imageid", "data_mode": "imaging",
            "markers": ["m1"], "layers": ["X"], "uns": [], "n_cells": 1000, "x_column": "X", "y_column": "Y",
            "columns": [{"name": "ct", "kind": "category", "n": 3, "categories": KINDS},
                        *({"name": c, "kind": "category", "n": len(v), "categories": v}
                          for c in columns for v in [sorted({str(r[c]) for r in rows.values() if c in r})])]}
    return {"id": "n", "cells": []}, work


def _cohort(patient="patient", crossing=1, images=4, each=6):
    """`each` patients an arm, `images` images a patient; the first `crossing` patients have their last image in the
    other arm."""
    rows = {}
    for k in range(2 * each):
        for i in range(images):
            arm = "AB"[k // each]
            if k < crossing and i == images - 1:
                arm = "B"
            rows[f"P{k:02d}_{i}"] = {patient: f"P{k:02d}", "arm": arm}
    return rows


COMPARE = {"source": "ct", "by": "arm"}


def test_a_patient_inside_one_group_is_the_unit(monkeypatch):
    document, work = _world(monkeypatch, _cohort(crossing=0))
    assert tools.effective("compare", dict(COMPARE), work, document, "c1")["kwargs"]["replicateBy"] == "patient"


@pytest.mark.parametrize("said, column", [(None, "patient"), ({"unit": "MRN"}, "MRN"), ({"unit": "患者"}, "患者")])
def test_one_patient_in_both_groups_refuses_the_comparison_and_names_them(monkeypatch, said, column):
    document, work = _world(monkeypatch, _cohort(column), said)
    with pytest.raises(adapter.RunError) as refused:
        tools.effective("compare", dict(COMPARE), work, document, "c1")
    err = refused.value
    assert err.message == (f"P00 has images in both A and B, so images cannot be counted as separate samples, and "
                           f"{column} cannot be counted once. Leave its images of one group out, or correct arm in "
                           "Sample details.")
    assert err.detail["reason"] == "unit_in_several_groups" and err.detail["crossing"] == ["P00"]


def test_the_same_patients_in_both_groups_are_compared_with_themselves(monkeypatch):
    rows = {f"P{k}_{arm}_{i}": {"patient": f"P{k}", "arm": arm} for k in range(6) for arm in "AB" for i in range(2)}
    rows.update({f"P9_A_{i}": {"patient": "P9", "arm": "A"} for i in range(2)})
    document, work = _world(monkeypatch, rows)
    eff = tools.effective("compare", dict(COMPARE), work, document, "c1")
    k = eff["kwargs"]
    assert (k["pairBy"], k["replicateBy"]) == ("patient", "patient::arm") and "method" not in k
    assert k["includeSamples"] == [f"P{n}::{arm}" for n in range(6) for arm in "AB"]
    assert eff["display"]["groups"] == {"A": 6, "B": 6}
    assert eff["display"]["paired_by_code"] == ("Paired by patient because 6 of 7 have images in both A and B: each is "
                                               "compared with itself. Left out, in one group only: P9.")
    # Asked for by name, it is the same test.
    asked = tools.effective("compare", {**COMPARE, "pair": "patient"}, work, document, "c1")
    assert asked["kwargs"]["pairBy"] == "patient" and "paired_by_code" not in asked["display"]


def test_three_visits_of_the_same_patients_are_not_tested_as_separate_groups(monkeypatch):
    rows = {f"P{k}_{visit}": {"patient": f"P{k}", "visit": visit} for k in range(6) for visit in ("v1", "v2", "v3")}
    document, work = _world(monkeypatch, rows)
    with pytest.raises(adapter.RunError) as refused:
        tools.effective("compare", {"source": "ct", "by": "visit"}, work, document, "c1")
    assert refused.value.message == (
        "6 of 6 values of patient have images in more than one group of visit, so the groups are not separate samples, "
        "and no test here takes three or more visits of the same patients. Compare two groups at a time (Groups): each "
        "patient is then compared with itself.")
    two = tools.effective("compare", {"source": "ct", "by": "visit", "groups": ["v1", "v3"]}, work, document, "c1")
    assert two["kwargs"]["pairBy"] == "patient" and two["kwargs"]["includeSamples"][:2] == ["P0::v1", "P0::v3"]


def test_a_paired_comparison_reads_as_one():
    from plexora.plugins.scimap.server import headlines

    assert headlines.in_pairs({"pairBy": "patient", "replicateBy": "imageid"})
    assert not headlines.in_pairs({"replicateBy": "patient"})


def test_naming_the_image_as_the_sample_does_not_make_a_patient_two(monkeypatch):
    """The step's confirmation writes the image in by itself: the same patients in both groups are still paired, and
    one patient in both is still refused."""
    document, work = _world(monkeypatch, _cohort())
    with pytest.raises(adapter.RunError) as refused:
        tools.effective("compare", {**COMPARE, "replicate": "imageid"}, work, document, "c1")
    assert refused.value.detail["reason"] == "unit_in_several_groups"
    rows = {f"P{k}_{arm}": {"patient": f"P{k}", "arm": arm} for k in range(9) for arm in "AB"}
    document, work = _world(monkeypatch, rows)
    k = tools.effective("compare", {**COMPARE, "replicate": "imageid", "confirmed": True}, work, document, "c1")["kwargs"]
    assert (k["pairBy"], k["replicateBy"]) == ("patient", "patient::arm")


def test_a_column_nobody_called_the_patient_refuses_nothing(monkeypatch):
    document, work = _world(monkeypatch, _cohort("block"))
    assert tools.effective("compare", dict(COMPARE), work, document, "c1")["kwargs"]["replicateBy"] == "imageid"
    assert tools.known_unit(document, work, tools.column_roles(document, work)) is None


def test_a_test_against_chance_counts_the_patient_whatever_group_their_images_are_in(monkeypatch):
    for said, column in ((None, "patient"), ({"unit": "MRN"}, "MRN")):
        document, work = _world(monkeypatch, _cohort(column), said)
        assert tools.replicate_for(document, work, tools.column_roles(document, work)) == column
    # The patient a person named comes before a column that only looks like one.
    rows = {i: {**r, "case_no": i} for i, r in _cohort("MRN", crossing=0).items()}
    document, work = _world(monkeypatch, rows, {"unit": "MRN"})
    assert tools.replicate_for(document, work, tools.column_roles(document, work)) == "MRN"


def test_the_design_check_says_who_is_in_two_groups(monkeypatch):
    found = designcheck.warnings(_cohort())
    crossing = [w for w in found if w["id"] == "in_two_groups"]
    assert [(w["level"], w["columns"]) for w in crossing] == [("high", ["arm", "patient"])]
    assert crossing[0]["text"] == ("1 of 12 patients has images in more than one arm group: P00. Images of one patient "
                                   "are not separate samples.")
    assert not [w for w in designcheck.warnings(_cohort(crossing=0)) if w["id"] == "in_two_groups"]
    # Whatever it is called, once a person named it.
    assert [w["id"] for w in designcheck.warnings(_cohort("MRN"), {"unit": "MRN"})].count("in_two_groups") == 1
    assert designcheck.crossing(_cohort("block"), "arm") == [("block", 12, 48, ["P00"])]
    assert designcheck.crossing(_cohort("block", crossing=0), "arm") == []
    # A column every value of which is in both groups is a grouping of its own (a site, a sex), not what images share.
    sites = {f"i{k}": {"site": f"s{k % 3}", "arm": "AB"[k % 2]} for k in range(24)}
    assert designcheck.crossing(sites, "arm") == []


def test_a_verdict_on_images_says_which_value_is_in_two_groups(monkeypatch):
    from plexora.plugins.scimap.tests.test_design_facts import _verdict

    samples = {f"{g}{i}": {"stage": g, "block": f"{g}{i // 2}"} for g in ("late", "early") for i in range(8)}
    samples["late7"]["block"] = "early0"
    status, said = _verdict(monkeypatch, samples)
    assert status == "supported", "a count holds nothing down by itself"
    assert "Images were counted as separate samples: 16 images share 8 values of block, and early0 is in both" in said, said


def test_images_counted_with_no_patient_column_are_told_as_unconfirmed(monkeypatch):
    from plexora.plugins.scimap.server import agentsteps, notebooks

    rows = {f"i{k}": {"arm": "AB"[k % 2]} for k in range(12)}
    document, work = _world(monkeypatch, rows)
    body = {"headline": {"strong": "T: 2x the share in B vs A", "rest": "."}, "contract": {"tested": True},
            "unit": {"unit": "image", "n": 12, "n_images": 12, "describes": False, "text": "12 images (6 A, 6 B), each counted once."}}
    cell = {"id": "c1", "tool": "compare", "params": {}}
    monkeypatch.setattr(agentsteps, "_document", lambda _id: {**document, "cells": [cell]})
    monkeypatch.setattr(notebooks, "_find", lambda d, c: cell)
    monkeypatch.setattr(notebooks, "summary", lambda n, c: body)
    monkeypatch.setattr(notebooks, "work_of", lambda *a, **k: work)
    monkeypatch.setattr(agentsteps, "_planned", lambda n: {})
    said = agentsteps.digest("n", "c1")
    assert said["over"] == "12 images (6 A, 6 B), each counted once."
    assert said["sample"] == "Each image counted as one sample. No column says which images are one patient."
    # A column that names the patient, one image each: the images are the patients, and nothing is added.
    document, work = _world(monkeypatch, {i: {**r, "patient": i} for i, r in rows.items()})
    monkeypatch.setattr(notebooks, "work_of", lambda *a, **k: work)
    assert "sample" not in agentsteps.digest("n", "c1")
