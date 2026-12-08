"""WP00: the lineage seam (proposal A0) with today's behaviour, the schema
migration hook, and the guided auto-advance taken out (OWNER-02).

No SCIMAP Pro run here: documents are built by hand."""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from plexora.plugins.scimap.server import lineage, notebooks, store, tools

PLUGIN = Path(__file__).resolve().parents[1]


def _cell(cid, tool, label=None, inputs=None, color=None, status="done", **extra):
    effective = {"label": label, "inputs": inputs or {}, "display": {"color": color} if color else {}}
    return {"id": cid, "tool": tool, "params": {}, "stale": None,
            "run": {"run_id": f"r_{cid}", "status": status, "effective": effective, "finished_at": time.time()},
            **extra}


def _doc():
    return {"id": "nb_000000000000", "cells": [
        _cell("p", "prepare"),
        _cell("k", "cluster", label="kmeans"),
        _cell("c", "composition", inputs={"source": "kmeans"}),
        _cell("u", "umap", label="umap", color="kmeans"),
        _cell("x", "composition", inputs={"source": "ROI"}),
        _cell("q", "composition", inputs={"source": "kmeans"}, status="failed"),
        _cell("s", "compare", inputs={"group": "condition"}),
    ]}


def _marked(doc):
    return {c["id"]: (c.get("stale") or {}).get("reason") for c in doc["cells"] if c.get("stale")}


# -- OWNER-02: no auto-advance -----------------------------------------------------


def test_owner_02_a_finished_step_stays_on_its_result():
    """The guided analysis no longer opens the next stage by itself when a
    step finishes (revert of b33532f9 and the pending move of ebc5d416)."""
    workflow = (PLUGIN / "static" / "scimapWorkflow.js").read_text(encoding="utf-8")
    workspace = (PLUGIN / "static" / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert "function advance" not in workflow
    assert not re.search(r"return \{[^}]*\badvance\b", workflow), "advance is no longer exported"
    assert "_wfPendingUntil" not in workflow
    assert "ScimapWorkflow.advance" not in workspace, "apply() does not move the page on"
    assert "pollSoon" not in workspace and "pollSoon" not in workflow


# -- ARCHITECTURE-R2-05: one reader rule, in lineage ---------------------------------


def test_architecture_r2_05_only_lineage_writes_the_stale_mark():
    """Every server site that marks or clears a step's stored stale goes
    through lineage (the four copies of the reader rule are gone)."""
    offenders = []
    for path in (PLUGIN / "server").glob("*.py"):
        if path.name == "lineage.py":
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            # `out["stale"]` is the view's copy for the wire, not the stored mark.
            if re.search(r"""(?<!\bout)\[["']stale["']\]\s*=(?!=)""", line):
                offenders.append(f"{path.name}:{n}")
    assert offenders == []
    assert notebooks._readers is lineage.readers and notebooks._reads is lineage.reads
    assert notebooks.dependents is lineage.dependents and notebooks._columns_made is lineage.columns_made


def test_architecture_r2_05_readers_are_done_steps_that_read_a_column():
    doc = _doc()
    assert [c["id"] for c in lineage.readers(doc, "kmeans")] == ["c", "u"], "inputs and the plot colour; done only"
    assert [c["id"] for c in lineage.readers(doc, "kmeans", skip="c")] == ["u"]
    assert lineage.readers(doc, None) == [] and lineage.readers(doc, "") == []
    assert [c["id"] for c in lineage.readers(doc, {"kmeans", "ROI"})] == ["c", "u", "x"], "document order, once"


def test_architecture_r2_05_a_rerun_marks_each_reader_with_its_column():
    doc = _doc()
    k = doc["cells"][1]
    previous = dict(k["run"])
    run = {**previous, "run_id": "r_new", "finished_at": time.time()}
    lineage.after_run(doc, k, run, previous, "Cluster")
    stamp = time.strftime("%H:%M", time.localtime(run["finished_at"]))
    assert _marked(doc) == {"c": f"Cluster was rerun at {stamp}.", "u": f"Cluster was rerun at {stamp}."}
    assert doc["cells"][2]["stale"]["input"] == "kmeans"


def test_architecture_r2_05_a_reused_result_marks_nothing():
    doc = _doc()
    k = doc["cells"][1]
    previous = dict(k["run"])
    run = {**previous, "run_id": "r_new", "result_of": "r_k"}
    lineage.after_run(doc, k, run, previous, "Cluster")
    assert _marked(doc) == {}


def test_architecture_r2_05_prepare_again_marks_every_other_done_step():
    doc = _doc()
    p = doc["cells"][0]
    lineage.after_run(doc, p, p["run"], {}, "Prepare data")
    assert set(_marked(doc)) == {"k", "c", "u", "x", "s"}
    assert all(r == "The data was prepared again." for r in _marked(doc).values())
    assert "input" not in doc["cells"][1]["stale"]


def test_architecture_r2_05_regions_from_the_viewer_mark_their_readers():
    doc = _doc()
    regions = _cell("r", "regions", label="ROI")
    regions["run"].update(auto=True, outputs=["obs:ROI", "obs:ROI_name"])
    doc["cells"].append(regions)
    lineage.after_run(doc, regions, regions["run"], regions["run"], "Regions")
    assert _marked(doc) == {"x": "The ROIs changed in the viewer."}
    assert doc["cells"][4]["stale"]["input"] == "ROI"


def test_architecture_r2_05_make_current_marks_readers_of_the_new_and_old_label():
    doc = _doc()
    k = doc["cells"][1]
    doc["cells"].append(_cell("o", "composition", inputs={"source": "kmeans_old"}))
    previous = {**k["run"], "effective": {"label": "kmeans_old"}}
    kept = {**k["run"], "version": 2}
    k["stale"] = {"reason": "x", "at": 0}
    lineage.after_make_current(doc, k, kept, previous, "Cluster")
    assert k["stale"] is None
    assert _marked(doc) == {r: "Cluster v2 was made current." for r in ("c", "u", "o")}
    assert {doc["cells"][i]["stale"]["input"] for i in (2, 3, 7)} == {"kmeans"}


def test_architecture_r2_05_make_current_after_a_failed_run_marks_only_readers():
    """The inline copy matched a missing old label against a step with no
    plot colour (None in both sets) and marked it; the one rule does not."""
    doc = _doc()
    k = doc["cells"][1]
    failed = {"run_id": "r_f", "status": "failed", "effective": {}}
    lineage.after_make_current(doc, k, {**k["run"], "version": 1}, failed, "Cluster")
    assert set(_marked(doc)) == {"c", "u"}


def test_architecture_r2_05_sample_metadata_marks_readers_without_a_column():
    doc = _doc()
    lineage.mark_readers(doc, {"condition", "patient"}, "The sample metadata changed.", input=None)
    assert _marked(doc) == {"s": "The sample metadata changed."}
    assert "input" not in doc["cells"][6]["stale"]


def test_architecture_r2_05_dependents_follow_the_same_rule():
    doc = _doc()
    doc["cells"][2]["run"]["effective"]["label"] = "comp"
    doc["cells"].append(_cell("z", "plot", inputs={"source": "comp"}))
    deps = lineage.dependents(doc)
    assert deps["k"] == {"direct": ["c", "u"], "later": ["z"]}
    assert deps["p"]["direct"] == ["k", "c", "u", "x", "s", "z"]


def test_architecture_r2_05_identity_is_the_same_hash_as_before():
    doc = _doc()
    effective = {"key": "tl.cluster", "kwargs": {"k": 5}, "inputs": {"source": "kmeans"}, "gates": None}
    old_body = {"key": "tl.cluster", "kwargs": {"k": 5}, "inputs": {"kmeans": "r_k"}, "advanced": None,
                "before": None, "after": None, "gates": None, "regions": None, "data": "r_p"}
    expected = hashlib.sha1(json.dumps(old_body, sort_keys=True, default=str).encode()).hexdigest()
    assert lineage.identity(doc, effective, prepared=lineage.prepare_run(doc), facets={}) == expected
    assert notebooks._identity({**doc, "image_links": {}}, effective) == expected


def test_architecture_r2_05_reuse_matches_by_identity_and_holds_only_an_unmarked_current_run():
    runs = [{"run_id": "a", "status": "done", "identity": "i"}, {"run_id": "b", "status": "failed", "identity": "i"},
            {"run_id": "c", "status": "done", "identity": "j"}, {"run_id": "d", "status": "done", "identity": "i"}]
    assert [r["run_id"] for r in lineage.same_identity(runs, {"run_id": "d", "identity": "i"})] == ["a"]
    cell = {"run": {"run_id": "a", "status": "done"}, "stale": None}
    assert lineage.holds(cell, runs[0]) and not lineage.holds(cell, None)
    assert not lineage.holds({**cell, "stale": {"reason": "x"}}, runs[0])


# -- ARCHITECT-R4-03: SCHEMA_VERSION and the migrate hook -------------------------------


def test_architect_r4_03_migrate_tags_legacy_runs_once():
    assert store.SCHEMA_VERSION == 2
    doc = _doc()
    doc["cells"][1]["run"]["previous"] = {"run_id": "r_old", "status": "done"}
    tools.migrate(doc)
    assert doc["schema"] == 2
    assert doc["cells"][1]["run"]["lineage"] == lineage.LEGACY
    assert doc["cells"][1]["run"]["previous"]["lineage"] == lineage.LEGACY
    assert "lineage" not in doc["cells"][5]["run"], "an unfinished run is not tagged"
    before = json.dumps(doc, sort_keys=True)
    tools.migrate(doc)
    assert json.dumps(doc, sort_keys=True) == before, "idempotent"


def test_architect_r4_03_a_new_or_newer_document_is_left_alone():
    doc = {**_doc(), "schema": 2}
    tools.migrate(doc)
    assert all("lineage" not in c["run"] for c in doc["cells"]), "a run made under schema 2 is not legacy"
    future = {**_doc(), "schema": 99}
    tools.migrate(future)
    assert future["schema"] == 99


def test_architect_r4_03_the_state_on_the_wire_is_unchanged_after_migration():
    doc = _doc()
    doc["cells"][2]["stale"] = {"reason": "Cluster was rerun at 10:00.", "at": 0, "input": "kmeans"}
    tools.migrate(doc)
    assert [lineage.state(c) for c in doc["cells"][1:3]] == ["done", "outdated"]
    assert doc["cells"][2]["stale"]["reason"] == "Cluster was rerun at 10:00."


def test_architect_r4_03_store_load_migrates_a_schema_1_notebook(monkeypatch, tmp_path):
    from tests.helpers import use_data_root

    use_data_root(monkeypatch, tmp_path)
    made = store.create({"title": "Old", "cells": _doc()["cells"], "context": {}})
    assert made["schema"] == 2
    store.save({**store.load(made["id"]), "schema": 1, "cells": _doc()["cells"]})
    loaded = store.load(made["id"])
    assert loaded["schema"] == 2 and loaded["cells"][1]["run"]["lineage"] == lineage.LEGACY
    store.save(loaded)
    assert store.load(made["id"])["schema"] == 2
