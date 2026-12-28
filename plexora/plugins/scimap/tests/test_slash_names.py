"""Cell types with a slash in their name (`CD8/T`) in the four spatial steps and the tests on them (user, 2026-12-28):
Proximity score stopped with "Forward slashes are not allowed in keys", and so did Spatial distance, Cell-cell
interaction and Neighborhood detection."""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

import scimappro._samples as _samples

from plexora.plugins.scimap.server import figures, results, tools, views
from plexora.plugins.scimap.tests.test_proximity_chance import _document, _run, _work

needs = pytest.mark.skipif(not hasattr(_samples, "storedColumns"), reason="this SCIMAP Pro refuses a slash")
TYPES = ["B cell", "CD8/T", "Mono/Mac", "Tumor"]
IMAGES = [f"im{k:02d}" for k in range(12)]
STEPS = {"proximity": {"types": ["CD8/T", "Mono/Mac"], "radius": 40}, "distance": {"shuffles": 5},
         "interaction": {"radius": 40, "permutations": 20}, "neighborhoods": {"radius": 40, "n": 3}}


@pytest.fixture
def path(tmp_path, monkeypatch):
    rng = np.random.default_rng(3)
    n = 300 * len(IMAGES)
    obs = pd.DataFrame({"X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n),
                        "imageid": np.repeat(IMAGES, 300), "ct": rng.choice(TYPES, n)},
                       index=[f"c{i}" for i in range(n)])
    obs["arm"] = np.where(obs["imageid"].str[2:].astype(int) % 2, "yes", "no")
    for c in ("imageid", "ct", "arm"):
        obs[c] = obs[c].astype("category")
    rows = {i: {"arm": "yes" if int(i[2:]) % 2 else "no"} for i in IMAGES}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["arm"])
    monkeypatch.setattr(tools, "replicate_for", lambda document, work, roles=None: "imageid")
    out = tmp_path / "t.h5ad"
    ad.AnnData(rng.random((n, 2)).astype("float32"), obs=obs, var=pd.DataFrame(index=["CD3", "CD68"])).write_h5ad(out)
    return str(out)


@needs
@pytest.mark.parametrize("tool", list(STEPS))
def test_the_step_runs_and_every_view_names_the_types(path, tool):
    eff = _run(path, tools.effective(tool, {"source": "ct", "label": "r", **STEPS[tool]}, _work(path), {"cells": []}, "c1"))
    work = _work(path)
    body = results.summarize(tool, eff, path, work)
    assert "CD8/T" in json.dumps(body, default=str) and "CD8|T" not in json.dumps(body, default=str)
    shown = ""
    for view in views.offered(tool, views.context(tool, eff, work)):
        if view.id == "table":
            continue
        drawn = figures.draw(tool, eff, path, work, view.id)
        assert not drawn.get("error"), (view.id, drawn.get("error"))
        shown += json.dumps(drawn, default=str)
    assert "CD8|T" not in shown and "Mono|Mac" not in shown


@needs
@pytest.mark.parametrize("tool", ["proximity", "distance", "interaction"])
def test_groups_are_compared_on_it(path, tool):
    eff = _run(path, tools.effective(tool, {"source": "ct", "label": "r", **STEPS[tool]}, _work(path), {"cells": []}, "c1"))
    result = {"proximity": "r_overlap"}.get(tool, "r")
    document = {"cells": [{**_document(eff)["cells"][0], "tool": tool}]}
    made = _run(path, tools.effective("compare", {"by": "arm", "what": "result", "result": result, "reference": "no",
                                                  "replicate": "imageid"}, _work(path), document, "c2"))
    work = _work(path)
    body = results.summarize("compare", made, path, work)
    said = json.dumps(body, default=str)
    assert "CD8/T" in said or "All 2 together" in said
    assert "CD8|T" not in said and "Mono|Mac" not in said
    rows = [dict(zip([c["key"] for c in body["table"]["columns"]], r)) for r in body["table"]["rows"]]
    assert rows and all(r.get("p") is not None for r in rows), rows
    for view in views.offered("compare", views.context("compare", made, work)):
        if view.id != "table":
            drawn = figures.draw("compare", made, path, work, view.id, {})
            assert not drawn.get("error"), (view.id, drawn.get("error"))
            assert "CD8|T" not in json.dumps(drawn, default=str)


@needs
def test_the_test_across_images_reaches_the_page(path):
    """Its p-values are looked up by the pair's name."""
    for tool, key in (("distance", "null"), ("interaction", "pairs")):
        eff = _run(path, tools.effective(tool, {"source": "ct", "label": "r", **STEPS[tool]}, _work(path), {"cells": []}, "c1"))
        body = results.summarize(tool, eff, path, _work(path))
        with_slash = [p for p in body[key] if "CD8/T" in (p["from"], p["to"])]
        assert with_slash and all(p.get("p_adjusted") is not None or p.get("n") for p in with_slash), with_slash[:2]


def test_a_real_bar_is_kept(tmp_path):
    adata = ad.AnnData(np.zeros((2, 1), "float32"), obs=pd.DataFrame({"ct": pd.Categorical(["A/B", "C|D"])}, index=["a", "b"]),
                       var=pd.DataFrame(index=["m"]))
    adata.uns["t"] = pd.DataFrame([[1.0, 2.0]], columns=["A|B", "C|D"])
    adata.write_h5ad(tmp_path / "t.h5ad")
    assert list(results._uns_frame(str(tmp_path / "t.h5ad"), "t").columns) == ["A/B", "C|D"]  # noqa: SLF001
