"""One place against another, under three patients: the step describes the difference and says no test ran. With three
or more, SCIMAP Pro is told the house minimum and leaves out what has fewer."""
import pytest

from plexora.plugins.scimap.server import errors, headlines, questions, results, tools
from plexora.plugins.scimap.tests.test_regions_compared import _cohort, _run, _work

ROLES = {"ct": "labels", "ROI": "regions", "arm": "samples", "patient": "samples"}
EXPRESSED = {"source": "ROI", "target": "Tumor", "reference": "Stroma", "by_type": False}


def _made(tmp_path, monkeypatch, patients):
    path = tmp_path / "few.h5ad"
    obs = _cohort(path, patients=patients)
    monkeypatch.setattr(tools, "column_roles", lambda *_a, **_k: dict(ROLES))
    monkeypatch.setattr(tools, "replicate_for", lambda *_a, **_k: "imageid")
    return str(path), _work(path, obs)


def test_the_house_minimum_is_passed_with_enough_images(tmp_path, monkeypatch):
    path, work = _made(tmp_path, monkeypatch, 6)
    for tool_id, params in (("expression", EXPRESSED),
                            ("region_expression", {"roi": "ROI", "target": "Tumor", "reference": "Stroma", "by_type": False})):
        eff = tools.effective(tool_id, dict(params), work, {"cells": []}, "c1")
        assert eff["key"] == "sp.roiPseudobulkDE" and eff["kwargs"]["minReplicates"] == tools.MIN_SAMPLES


@pytest.mark.parametrize("tool_id, params", [
    ("expression", EXPRESSED),
    ("region_expression", {"roi": "ROI", "target": "Tumor", "reference": "Stroma", "by_type": False})])
def test_two_images_are_described_and_not_tested(tmp_path, monkeypatch, tool_id, params):
    path, work = _made(tmp_path, monkeypatch, 1)       # the first patient has two images; the second holds a tumor only
    obs = _cohort(path, patients=3)
    keep = ["i001a", "i002a"]
    import anndata as ad

    data = ad.read_h5ad(path)
    data = data[data.obs["imageid"].isin(keep)].copy()
    data.obs["imageid"] = data.obs["imageid"].astype(str).astype("category")
    data.write_h5ad(path)
    work = _work(path, data.obs.assign(**{c: data.obs[c].astype(str).astype("category") for c in ("ct", "ROI", "arm", "patient")}))
    eff = tools.effective(tool_id, dict(params), work, {"cells": []}, "c1")
    _run(path, eff)
    body = results.summarize(tool_id, eff, path, work)
    rest = body["headline"]["rest"]
    assert "Not tested: 2 images, and a test across them needs 3." in rest and "adjusted p" not in rest
    assert body["contract"]["p_read"] is False and body["contract"]["describes"] is True
    assert not {"pval", "pval_adj"} & {c["key"] for c in body["table"]["columns"]}
    assert "Log difference" in [c["label"] for c in body["table"]["columns"]]
    assert questions.tested_rows(tool_id, body) == []
    assert not body["unit"].get("tested")


def test_a_p_over_two_units_is_never_read_whatever_the_call_passed():
    rows = [{"feature": "m1", "logFC": 0.7, "pval": 0.001, "pval_adj": 0.004}, {"feature": "m2", "logFC": 0.1, "pval_adj": 0.9}]
    made = headlines.region_expression(rows, "Tumor", "Stroma", {"aggregate": "mean", "canReachAlpha": True,
                                                                "nReplicates": 2, "unitOfReplication": "patient"})
    assert made["headline"]["strong"].startswith("m1: ")
    assert made["headline"]["rest"] == ". Not tested: 2 patients, and a test across them needs 3."
    assert made["contract"]["p_read"] is False and "passing" not in made["contract"]
    three = headlines.region_expression(rows, "Tumor", "Stroma", {"aggregate": "mean", "canReachAlpha": True, "nReplicates": 3})
    assert "adjusted p < 0.05" in three["headline"]["rest"] and three["contract"]["p_read"] is True


def test_too_few_with_both_places_says_how_many_are_needed():
    said = errors.translate(ValueError("No comparison had at least 3 imageids holding both regions. Check `roiColumn`."), log=False)
    assert said.message.startswith("Fewer than 3 images have 10 cells")


def test_every_cell_type_at_once_is_tested_at_the_house_minimum(monkeypatch):
    from plexora.plugins.scimap.server import acrosstypes, agentsteps, notebooks

    monkeypatch.setattr(agentsteps, "_document", lambda _id: {"cells": []})
    monkeypatch.setattr(notebooks, "work_of", lambda *_a, **_k: {})
    monkeypatch.setattr(tools, "replicate_for", lambda *_a, **_k: "imageid")
    monkeypatch.setattr(tools, "column_roles", lambda *_a, **_k: {})
    _tool, params = acrosstypes.step("n", {"by": "arm", "groups": ["a", "b"], "reference": "a"}, "ct")
    assert params["arguments"]["minReplicates"] == tools.MIN_SAMPLES == 3
