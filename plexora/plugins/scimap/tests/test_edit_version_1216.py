"""A step's edited version, "v1-edit" (owner 2026-12-16): groups merged in Related neighborhoods (or Related
clusters) are names shared in the Name groups step on that column; once it has run, the Neighborhoods or
Clustering step shows the merged column in every table and plot but Related, and its chip says v1-edit. History
switches back to the step's own version."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import edits, install, notebooks, results, tools

STATIC = Path(__file__).resolve().parents[1] / "static"
KINDS = np.array(["T", "B", "M", "Tumour"])


def _work(path, images, n):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["m1", "m2", "m3"], "data_mode": "imaging", "n_cells": n,
            "columns": [{"name": "ct", "kind": "category", "n": 4, "categories": list(KINDS)}]}


def _done(cell_id, tool, eff, params=None):
    return {"id": cell_id, "tool": tool, "params": params or {}, "run": {"run_id": f"run_{cell_id}", "status": "done",
                                                                         "effective": eff, "version": 1}}


@pytest.fixture(scope="module")
def merged(tmp_path_factory):
    pytest.importorskip("scimappro")
    if not install.has_param("sp.domainEnrichment", "imageId"):
        pytest.skip("an older SCIMAP Pro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    patch = pytest.MonkeyPatch()
    patch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels", "nbh": "neighborhoods"})
    patch.setattr(tools, "_sample_rows", lambda document: {})
    rng = np.random.default_rng(0)
    mixes = [([0.6, 0.3, 0.1, 0.0], (0, 0)), ([0.6, 0.3, 0.1, 0.0], (600, 0)),
             ([0.05, 0.05, 0.1, 0.8], (0, 600)), ([0.1, 0.8, 0.1, 0.0], (600, 600))]
    images = ["i0", "i1", "i2"]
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
    path = str(tmp_path_factory.mktemp("edit") / "edit.h5ad")
    ad.AnnData(X=rng.random((len(obs), 3)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["m1", "m2", "m3"])).write_h5ad(path)
    work = _work(path, images, len(obs))
    nb = tools.effective("neighborhoods", {"source": "ct", "n": 4, "radius": 60, "graph": "radius", "label": "nbh"},
                         work, {"cells": []}, "n1")
    adapter.execute(path, nb["key"], nb["kwargs"], label=nb["label"])
    for step in nb["after"]:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    ids = sorted(str(v) for v in ad.read_h5ad(path).obs["nbh"].astype(str).unique())
    document = {"cells": [_done("n1", "neighborhoods", nb)]}
    names = {ids[0]: "Merged", ids[1]: "Merged"}
    ng = tools.effective("name_groups", {"source": "nbh", "names": names, "label": "nbh_named"}, work, document, "g1")
    adapter.execute(path, ng["key"], ng["kwargs"], label=ng["label"])
    for step in ng.get("after") or ():
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    document["cells"].append(_done("g1", "name_groups", ng, {"source": "nbh", "names": names}))
    work["columns"] += [{"name": "nbh", "kind": "category"}, {"name": "nbh_named", "kind": "category"}]
    patch.undo()
    return path, work, document, nb, ng, ids


def test_naming_neighborhoods_works_out_their_tables_on_the_named_column(merged):
    _, _, _, _, ng, _ = merged
    [enrich] = ng["after"]
    assert enrich["key"] == "sp.domainEnrichment" and enrich["kwargs"]["domains"] == "nbh_named"
    assert enrich["label"] == "nbh_named_enrichment" and "uns:nbh_named_enrichment_domains" in enrich["writes"]


def test_the_neighborhoods_step_shows_the_merged_groups_as_v1_edit(merged):
    path, work, document, nb, _, ids = merged
    cell = document["cells"][0]
    edit = edits.edit_of(document, cell, work)
    assert edit["column"] == "nbh_named" and edit["from"] == "nbh" and edit["by"] == "g1"
    assert edit["merged"] == [{"name": "Merged", "members": [ids[0], ids[1]]}]
    said = edits.public(edit, 1)
    assert said["chip"] == "v1-edit" and said["shown"] and "1 merge from" in said["said"]
    body = results.summarize("neighborhoods", edits.effective(nb, edit), path, work)
    shown = [g["id"] for g in body["groups"]]
    assert "Merged" in shown and ids[0] not in shown and ids[1] not in shown
    assert "Merged" in [r["id"] for r in body["niches"]["rows"]]
    # Related reads the step's own groups: it is where merges are made and undone.
    assert edits.effective(nb, edit, view="related")["label"] == "nbh"


def test_history_switches_back_and_a_rename_alone_is_no_edit(merged):
    _, work, document, nb, ng, ids = merged
    cell = dict(document["cells"][0], edit_off=True)
    edit = edits.edit_of(document, cell, work)
    assert edit["off"] and not edits.shown(edit) and edits.effective(nb, edit)["label"] == "nbh"
    assert edits.key(edit) == "" and edits.public(edit, 1)["chip"] is None
    renamed = {**ng, "kwargs": {**ng["kwargs"], "rename": {"A": [ids[0]], "B": [ids[1]]}}}
    alone = {"cells": [document["cells"][0], {**document["cells"][1], "run": {**document["cells"][1]["run"],
                                                                                "effective": renamed}}]}
    assert edits.edit_of(alone, document["cells"][0], work) is None
    stale = {"cells": [document["cells"][0], {**document["cells"][1], "stale": {"reason": "rerun"}}]}
    assert edits.edit_of(stale, document["cells"][0], work) is None


def test_the_op_and_the_page():
    document = {"cells": [{"id": "n1", "tool": "neighborhoods"}]}
    assert "show_edit" in notebooks._LAYOUT_OPS  # noqa: SLF001
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert "edited ? cell.edit.chip" in cells
    history = (STATIC / "scimapHistory.js").read_text(encoding="utf-8")
    assert 'op: "show_edit"' in history
    work = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert 'runId + ":" + this.editKey(cellId)' in work and "this.forgetResults(cell.id)" in work
    assert document


def test_an_older_name_groups_run_says_to_run_it_again(monkeypatch):
    body = {"run_id": "r", "groups": [{"id": "A"}], "edited": {"column": "x_named", "from": "x", "by": "g1"}}
    monkeypatch.setattr(notebooks, "_summary", lambda *a, **k: dict(body))
    monkeypatch.setattr(notebooks.store, "load", lambda nb: {"cells": [{"id": "n1", "tool": "neighborhoods"},
                                                                       {"id": "g1", "tool": "name_groups"}]})
    out = notebooks.summary("nb", "n1")
    [note] = [n for n in out["notes"] if n["kind"] == "edit_pending"]
    assert "run Name the neighborhoods again" in note["text"]


def test_without_the_merged_tables_the_enrichment_views_are_left_out(merged):
    _, work, document, nb, _, _ = merged
    edit = edits.edit_of(document, document["cells"][0], work)
    has = edits.effective(nb, edit, work={**work, "uns": ["nbh_named_enrichment"]})
    assert any(s["key"] == "sp.domainEnrichment" for s in has["after"])
    older = edits.effective(nb, edit, work={**work, "uns": []})
    assert not any(s["key"] == "sp.domainEnrichment" for s in older.get("after") or ())
    from plexora.plugins.scimap.server import views

    assert not views.context("neighborhoods", older, work).enriched
