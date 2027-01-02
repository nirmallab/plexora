"""The QC review end to end on the notebook: decisions saved as a draft on the Check quality step, Apply making one
"Passed quality" Subset step from them (and editing that step when applied again), a rerun carrying the decisions
over, the step's status, and an older notebook's leave-out still found."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import notebooks, qcfindings, qcledger, qcreview, store, subsetstep, workflow
from plexora.plugins.scimap.server.adapter import RunError

sm = pytest.importorskip("scimappro")
from plexora.plugins.scimap.tests.test_qc_ledger import L, WORK, _eff, cells  # noqa: E402


@pytest.fixture
def nb(tmp_path, monkeypatch):
    path, obs = cells(tmp_path)
    work = {**WORK, "path": str(path), "n_cells": len(obs), "mtime": 1.0, "columns": [
        {"name": c, "kind": "category" if str(obs[c].dtype) == "category" else "number"} for c in obs.columns]}
    quality = {"id": "q", "tool": "quality", "params": {},
               "run": {"status": "done", "run_id": "rq", "version": 1, "effective": _eff()}}
    later = {"id": "c", "tool": "cluster", "params": {}}
    doc = {"id": "nb_r", "working": {"path": str(path), "n_cells": len(obs)}, "context": {"projects": ["a"]},
           "cells": [{"id": "p", "tool": "prepare", "params": {}}, quality, later], "revision": 1}
    results, ran = {}, []
    monkeypatch.setattr(store, "load", lambda notebook_id: doc)
    monkeypatch.setattr(store, "mutate", lambda notebook_id, change, *a: change(doc))
    monkeypatch.setattr(store, "notebook_dir", lambda notebook_id: tmp_path)
    monkeypatch.setattr(store, "get_result", lambda notebook_id, key: results.get(key))
    monkeypatch.setattr(store, "put_result", lambda notebook_id, key, body: results.__setitem__(key, body))
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell: work)
    monkeypatch.setattr(notebooks, "view", lambda notebook_id, **k: {"view": True})
    monkeypatch.setattr(notebooks, "summary", lambda notebook_id, cell_id, refresh=False: {})
    monkeypatch.setattr(notebooks, "run_cell", lambda notebook_id, cell_id, **k: ran.append(cell_id))
    monkeypatch.setattr(subsetstep, "with_leave_out", lambda document, w, where: where)
    monkeypatch.setattr(subsetstep, "target", lambda document, cell_id, name: str(tmp_path / "subset.h5ad"))
    real = sm.tl.subset
    monkeypatch.setattr(sm.tl, "subset", lambda *a, **k: real(*a, **{**k, "streamData": False}))
    return {"doc": doc, "quality": quality, "later": later, "obs": obs, "ran": ran, "work": work}


def test_the_review_opens_with_every_finding_undecided(nb):
    state = qcreview.state("nb_r", "q")
    assert state["decisions"] == {} and state["applied"] is None and state["subset"] is None
    ids = [f["id"] for f in state["ledger"]["findings"]]
    assert "small" in ids and "crowded" in ids and qcfindings.CYCLES in ids
    assert [g["key"] for g in state["groups"]] == ["image", "images", "cells", "position"]
    assert sum(r[3] for r in state["ledger"]["rows"]) == len(nb["obs"])
    assert notebooks.review_status(nb["doc"], nb["quality"])["state"] == "open"


def test_decisions_are_a_draft_kept_on_the_step(nb):
    notebooks._apply(nb["doc"], {"op": "set_review", "id": "q", "run_id": "rq",
                                 "decisions": {"small": {"choice": "exclude"}, "isolated": {"choice": "keep"},
                                               "nonsense": {"choice": "maybe"}}})
    assert nb["quality"]["review"]["decisions"]["small"] == {"choice": "exclude"}
    state = qcreview.state("nb_r", "q")
    assert state["decisions"] == {"small": {"choice": "exclude"}, "isolated": {"choice": "keep"}}
    status = notebooks.review_status(nb["doc"], nb["quality"])
    assert {k: v for k, v in status.items() if k != "checks"} == {"state": "draft", "reviewed": 2, "flagged": 0}
    # The card lists each check the run made, read from the kept ledger, in the stepper's order.
    assert [c["key"] for c in status["checks"]] == [c["key"] for c in state["checks"]]
    with pytest.raises(RunError):
        notebooks._apply(nb["doc"], {"op": "set_review", "id": "q", "run_id": "old", "decisions": {}})
    with pytest.raises(RunError):
        notebooks._apply(nb["doc"], {"op": "set_review", "id": "c", "decisions": {}})


def test_apply_needs_every_finding_decided_or_the_suggestions(nb):
    with pytest.raises(RunError, match="not reviewed"):
        qcreview.apply("nb_r", "q", {"small": {"choice": "exclude"}})
    made = qcreview.apply("nb_r", "q", {"small": {"choice": "exclude"}}, use_suggestions=True)
    decisions = nb["quality"]["review"]["applied"]["decisions"]
    assert decisions["small"] == {"choice": "exclude"}
    assert decisions["isolated"] == {"choice": "keep", "by": "suggestion"}
    step = next(c for c in nb["doc"]["cells"] if c["id"] == made["subset"])
    assert step["tool"] == "subset" and step["params"]["name"] == "Passed quality"
    assert step["params"]["review"]["cell"] == "q" and nb["ran"] == [made["subset"]]
    # Right after Check quality, on its data.
    assert [c["id"] for c in nb["doc"]["cells"]].index(made["subset"]) == 2


def test_apply_makes_one_step_and_a_second_apply_edits_it(nb):
    ledger = qcreview.state("nb_r", "q")["ledger"]
    keep_all = {f["id"]: {"choice": "keep"} for f in ledger["findings"]}
    first = qcreview.apply("nb_r", "q", {**keep_all, "small": {"choice": "exclude"}})
    n_cells = len(nb["doc"]["cells"])
    second = qcreview.apply("nb_r", "q", {**keep_all, "small": {"choice": "exclude"}, "dna": {"choice": "exclude"}})
    assert first["subset"] == second["subset"] and len(nb["doc"]["cells"]) == n_cells
    step = next(c for c in nb["doc"]["cells"] if c["id"] == first["subset"])
    plan = subsetstep.plan(nb["doc"], nb["work"], step["params"], step["id"])
    assert plan["kwargs"]["where"] == step["params"]["where"]
    gone = dict(r[:2] for r in nb["quality"]["review"]["applied"]["reasons"])
    assert plan["conditions"] == [f"QC review: left out Too small ({gone['Too small']:,} cells), Faint nucleus "
                                  f"({gone['Faint nucleus']:,} cells); 8 findings kept"]
    assert set(plan["inputs"].values()) == {f"{L}_small", f"{L}_dna"}
    kept = sm.tl.subset(nb["work"]["path"], where=step["params"]["where"], countOnly=True, streamData=False,
                        verbose=False)
    assert kept == second["impact"]["kept"] == nb["quality"]["review"]["applied"]["kept"]
    status = notebooks.review_status(nb["doc"], nb["quality"])
    assert status["state"] == "applied" and status["out"] == 2 and status["subset"] == first["subset"]
    # The step's check line says what the review did.
    line = workflow.check_line("quality", {"n_cells": 900, "flagged": 100}, nb["doc"], nb["quality"])
    assert line["text"].startswith(f"Reviewed: {status['excluded']:,} of {status['n']:,} cells left out (")
    # What is left out is counted by reason and by image, where the card, the line before the next step and the
    # assistant's reply read it (a check once read "4.8% flagged" over 79% of the cells left out, 2027-01-01).
    applied = nb["quality"]["review"]["applied"]
    assert [r[0] for r in applied["reasons"]] and {r[0] for r in applied["reasons"]} == {"Too small", "Faint nucleus"}
    assert all(0 < n <= applied["excluded"] for _title, n, _rule in applied["reasons"])
    assert sum(n for _title, n, _rule in applied["reasons"]) >= applied["excluded"], "a cell two findings leave out counts under both"
    assert 0 < applied["images_kept"] <= applied["images"] and status["reasons"] == [r[:2] for r in applied["reasons"]]
    assert qcreview.said(applied) in line["text"] and f"{applied['kept']:,} cells" in line["text"] and "go on" in line["text"]
    # The steps after no longer say they include flagged cells: the leave-out exists.
    assert notebooks._flagged_note(nb["doc"], nb["later"], "main", 3) is None


def test_keeping_everything_makes_no_subset(nb):
    ledger = qcreview.state("nb_r", "q")["ledger"]
    made = qcreview.apply("nb_r", "q", {f["id"]: {"choice": "keep"} for f in ledger["findings"]})
    assert made["subset"] is None and not any(c["tool"] == "subset" for c in nb["doc"]["cells"])
    assert notebooks.flags_ignored(nb["doc"], nb["quality"]) is True
    line = workflow.check_line("quality", {"n_cells": 900, "flagged": 100}, nb["doc"], nb["quality"])
    assert line["text"].startswith("Reviewed: every finding kept.")


def test_a_count_that_disagrees_refuses_to_apply(nb, monkeypatch):
    monkeypatch.setattr(qcreview, "_count", lambda document, work, where: 1)
    ledger = qcreview.state("nb_r", "q")["ledger"]
    with pytest.raises(RunError, match="SCIMAP Pro counts"):
        qcreview.apply("nb_r", "q", {f["id"]: {"choice": "exclude"} for f in ledger["findings"]})
    assert not any(c["tool"] == "subset" for c in nb["doc"]["cells"])


def test_a_rerun_carries_the_decisions_over_and_asks_again_where_the_flags_moved(nb):
    ledger = qcreview.state("nb_r", "q")["ledger"]
    decisions = {f["id"]: {"choice": "keep"} for f in ledger["findings"]}
    decisions["small"] = {"choice": "exclude"}
    qcreview.apply("nb_r", "q", decisions)
    seen = dict(nb["quality"]["review"]["seen"])
    nb["quality"]["review"]["seen"] = {**seen, "dna": seen["dna"] + 5}  # the new run flags a different number
    nb["quality"]["run"] = {**nb["quality"]["run"], "run_id": "rq2", "version": 2}
    state = qcreview.state("nb_r", "q")
    assert state["decisions"]["small"] == {"choice": "exclude"}
    assert state["changed"] == ["dna"] and "choice" not in state["decisions"].get("dna", {})
    assert state["applied"]["stale"] is True
    assert notebooks.review_status(nb["doc"], nb["quality"])["state"] == "stale"


def test_an_older_notebooks_leave_out_is_still_found_and_reused(nb):
    old = {"id": "s", "tool": "subset", "params": {"where": {L: ["keep", "isolated"]}, "name": "Passed quality"}}
    nb["doc"]["cells"].insert(2, old)
    assert notebooks._leave_out_step(nb["doc"], L, "q") is old
    ledger = qcreview.state("nb_r", "q")["ledger"]
    made = qcreview.apply("nb_r", "q", {f["id"]: {"choice": "exclude"} for f in ledger["findings"]})
    assert made["subset"] == "s" and old["params"]["review"]["cell"] == "q"
    assert workflow._leave_outs(nb["doc"]["cells"], [nb["quality"]]) == [old]


def test_the_scope_note_opens_the_review(nb, monkeypatch):
    monkeypatch.setattr(notebooks, "_flagged_count", lambda document, run: 120)
    note = notebooks._flagged_note(nb["doc"], nb["later"], "main", 2)
    assert note["review"] == "q" and note["text"] == "Includes 120 flagged cells." and "leave_out" not in note


def test_the_evidence_reads(nb):
    dist = qcreview.distribution("nb_r", "q", "small", "a")
    assert dist["image"] == "a" and dist["n"] == 300 and len(dist["edges"]) == qcreview.BINS + 1
    # Isolated's cut-off is one number for every image: pooled in its own units, and it moves (fewest neighbors).
    pooled = qcreview.distribution("nb_r", "q", "isolated")
    assert pooled["relative"] is False and pooled["n_flagged"] == int((nb["obs"][f"{L}_qc_neighbors"] < 1).sum())
    assert pooled["move"]["kind"] == "neighbors" and pooled["move"]["value"] == 1 and pooled["low"] == 1
    png = qcreview.map_png("nb_r", "q", "small", "b", size=200)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    gone = qcreview.excluded_cells(*qcreview.ledger_for("nb_r", nb["doc"], nb["quality"], nb["quality"]["run"],
                                                         nb["work"], arrays=True), {"small": {"choice": "exclude"}})
    assert int(gone.sum()) == int((nb["obs"][f"{L}_small"].astype(str) == "fail").sum())
    assert qcledger.impact(qcreview.state("nb_r", "q")["ledger"], {"small": {"choice": "exclude"}})["excluded"] \
        == int(gone.sum())


def test_the_cycles_map_follows_the_draft(nb):
    """The cycles finding's map is drawn at the cycle the page has, not only the suggestion."""
    early = qcreview.map_png("nb_r", "q", "cycles", "a", size=120, decisions={"cycles": {"through": 1}})
    late = qcreview.map_png("nb_r", "q", "cycles", "a", size=120, decisions={"cycles": {"through": 3}})
    assert early[:8] == late[:8] == b"\x89PNG\r\n\x1a\n" and early != late


def test_with_no_image_linked_the_cells_say_so_and_offer_the_link(nb, monkeypatch):
    from plexora.plugins.scimap.server import context, qcexamples, tissue

    # A table-only project: said from the record, with the link to its project.
    monkeypatch.setattr(context, "has_image", lambda name: False)
    said = qcexamples.examples("nb_r", "q", "small", image="b")
    assert said["image"] == "b" and said["tiles"] == [] and said["link"] is True and said["project"] == "a"
    assert said["none"] == tissue.no_picture("a")
    assert qcreview.state("nb_r", "q")["linked"] is False
    monkeypatch.setattr(context, "has_image", lambda name: True)
    assert qcreview.state("nb_r", "q")["linked"] is True
    # Cells from a file, not a project: nothing to link an image to.
    nb["doc"].setdefault("context", {})["projects"] = []
    said = qcexamples.examples("nb_r", "q", "small", image="b")
    assert said["tiles"] == [] and not said.get("link") and said["none"] == tissue.NO_PROJECT
    # No image named: the one with the most flagged cells.
    worst = qcexamples.examples("nb_r", "q", "small")
    small = nb["obs"][f"{L}_small"].astype(str) == "fail"
    assert worst["image"] == nb["obs"].loc[small, "imageid"].astype(str).value_counts().idxmax()


def test_the_zoomable_map_reads_positions_and_one_findings_flags_in_the_same_order(nb):
    import numpy as np

    xy = np.frombuffer(qcreview.points("nb_r", "q", "a"), dtype="<f4")
    lit = np.frombuffer(qcreview.flags("nb_r", "q", "small", "a"), dtype=np.uint8)
    mine = nb["obs"][nb["obs"]["imageid"] == "a"]
    assert len(xy) == 2 * len(mine) and len(lit) == len(mine)
    assert int(lit.sum()) == int((mine[f"{L}_small"].astype(str) == "fail").sum())
    assert np.allclose(np.sort(xy[0::2]), np.sort(mine["X_centroid"].to_numpy(dtype="float32")))
    with pytest.raises(RunError):
        qcreview.points("nb_r", "q", "nowhere")


def test_a_pooled_distribution_places_cells_in_their_own_images_mads_so_the_cut_off_is_one_line(nb):
    """Pooled, the size finding is drawn in MADs from each image's median on pp.filterCells' own scale: the
    cut-off is +-k for every image, and the fine histogram counts what another k would flag."""
    d = qcreview.distribution("nb_r", "q", "small")
    assert d["relative"] is True and d["move"]["axis"] == "mads" and d["low"] == -5.0 and d["high"] is None
    assert d["move"]["kind"] == "mads" and d["move"]["default"] == 5.0
    assert sum(d["move"]["fine"]["counts"]) == d["n"]
    one = qcreview.distribution("nb_r", "q", "small", "a")
    assert one["move"]["axis"] == "raw" and {"median", "dev", "log"} <= set(one["move"]["center"])


def test_moving_a_cut_off_sets_the_steps_setting_reruns_it_and_keeps_the_decision(nb):
    qcreview.set_review(nb["doc"], {"id": "q", "run_id": "rq", "decisions": {"small": {"choice": "exclude"}},
                                    "seen": {"small": 10}})
    made = qcreview.move_cutoff("nb_r", "q", "small", 3.04)
    assert made["value"] == 3.04 and nb["quality"]["params"]["cutoffs"] == {"small": 3.04} and nb["ran"] == ["q"]
    assert nb["quality"]["review"]["moved"] == {"from": "rq", "ids": ["small"]}
    # The rerun flags another number of small cells: on purpose, so the decision stands (not asked again).
    nb["quality"]["run"] = {**nb["quality"]["run"], "run_id": "rq2", "version": 2}
    state = qcreview.state("nb_r", "q")
    assert state["decisions"]["small"] == {"choice": "exclude"} and "small" not in state["changed"]
    # The strictness's own value, or None, puts it back.
    nb["quality"]["run"] = {**nb["quality"]["run"], "run_id": "rq"}
    assert qcreview.move_cutoff("nb_r", "q", "small", 5)["value"] is None
    assert "cutoffs" not in nb["quality"]["params"]
    with pytest.raises(RunError):
        qcreview.move_cutoff("nb_r", "q", "small", 0.1)
    with pytest.raises(RunError):
        qcreview.move_cutoff("nb_r", "q", "edge", 2)


def test_with_no_image_linked_the_map_draws_the_cells_alone_and_says_why(nb):
    """The review's map asks the notebook's one tissue frame (server/tissue.py) for its image."""
    from plexora.plugins.scimap.server import tissue

    nb["doc"]["context"]["projects"] = []
    found = tissue.frame("nb_r", "a", cell_id="q")
    # Cells from a file, not a project: why, and no link (there is no project to link an image to).
    assert found == {"none": tissue.NO_PROJECT}
    with pytest.raises(RunError):
        tissue.frame("nb_r", "nowhere", cell_id="q")


def test_a_dragged_cut_off_is_recounted_from_each_cells_value_on_the_cut_offs_own_scale(nb):
    """review/values.bin: one float per cell of the image, in the order of `points`, in MADs from its image's
    median (the image's own centre and spread, as the distribution of that image reports them), so the page
    flags a cell at a dragged k when it is past -k with nothing run."""
    import numpy as np

    v = np.frombuffer(qcreview.setting_values("nb_r", "q", "small", "a"), dtype="<f4")
    mine = nb["obs"][nb["obs"]["imageid"] == "a"]
    assert len(v) == len(mine)
    c = qcreview.distribution("nb_r", "q", "small", "a")["move"]["center"]
    raw = mine["Area"].to_numpy(dtype=float)
    want = ((np.log1p(raw) if c["log"] else raw) - c["median"]) / c["dev"]
    assert np.allclose(np.sort(v), np.sort(want), atol=1e-3)
    with pytest.raises(RunError):
        qcreview.setting_values("nb_r", "q", "edge", "a")
    with pytest.raises(RunError):
        qcreview.setting_values("nb_r", "q", "small", "nowhere")


def test_the_review_is_one_step_per_check_and_the_card_counts_each_checks_cells_once(nb):
    """The stepper's steps: each check with its findings, in the review's order; a check's count on the step's
    card is the cells any of its findings flags, each cell once."""
    state = qcreview.state("nb_r", "q")
    ledger = state["ledger"]
    steps = state["checks"]
    keys = [c["key"] for c in qcfindings.CHECKS]
    assert [s["key"] for s in steps] == sorted((s["key"] for s in steps), key=keys.index)
    assert sorted(f for s in steps for f in s["findings"]) == sorted(f["id"] for f in ledger["findings"])
    size = next(s for s in steps if s["key"] == "size")
    assert set(size["findings"]) >= {"small", "large"}
    counts = {c["key"]: c for c in qcreview.kept_checks("nb_r", nb["doc"], nb["quality"], nb["quality"]["run"])}
    union = qcledger.impact(ledger, {fid: {"choice": "exclude"} for fid in size["findings"]})["excluded"]
    assert counts["size"]["flagged"] == union and counts["size"]["findings"] == len(size["findings"])
    one = qcledger.impact(ledger, {})["findings"]["dna"]["flagged"]
    assert counts["dna"]["flagged"] == one


def test_with_the_lost_cells_kept_the_cycles_flags_are_the_images_left_out_alone(nb):
    """The per-cell flags of the cycles finding follow its tick: off, only the images left out leave."""
    ledger, arrays = qcreview.ledger_for("nb_r", nb["doc"], nb["quality"], nb["quality"]["run"], nb["work"], arrays=True)
    finding = next(f for f in ledger["findings"] if f["id"] == qcfindings.CYCLES)
    off = {qcfindings.CYCLES: {"choice": "exclude", "through": 3, "out": ["b"], "lost": False}}
    hit = qcreview._flagged(ledger, arrays, finding, off)
    names = [ledger["images"][c] for c in arrays["codes"]]
    assert all(h == (name == "b") for h, name in zip(hit, names))
    assert int(qcreview.excluded_cells(ledger, arrays, off).sum()) == qcledger.impact(ledger, off)["excluded"]
    on = {qcfindings.CYCLES: {**off[qcfindings.CYCLES], "lost": True}}
    assert int(qcreview.excluded_cells(ledger, arrays, on).sum()) == qcledger.impact(ledger, on)["excluded"]


def test_the_steps_after_move_onto_passed_quality_when_it_is_first_made(nb):
    """2026-12-22: after the QC review's Apply the analysis stayed on every cell. The steps after Check quality on
    its data now wait for Passed quality (`switch_after`), and move once it is made (`_register_subset`)."""
    regions = {"id": "r", "tool": "regions", "params": {}}
    elsewhere = {"id": "o", "tool": "cluster", "params": {}, "data_id": "other"}
    nb["doc"]["cells"] += [regions, elsewhere]
    made = qcreview.apply("nb_r", "q", {}, use_suggestions=True)
    step = next(c for c in nb["doc"]["cells"] if c["id"] == made["subset"])
    assert step["switch_after"] == ["c"]
    assert qcreview.steps_after(nb["doc"], "q") == ["c"]
    assert qcreview.steps_after(nb["doc"], "nope") == []


def test_an_empty_switch_asks_for_the_default(nb):
    made = qcreview.apply("nb_r", "q", {}, use_suggestions=True, switch=[])
    step = next(c for c in nb["doc"]["cells"] if c["id"] == made["subset"])
    assert step["switch_after"] == ["c"]   # an empty list asks for the default


def test_a_review_applied_before_images_were_counted_still_reads():
    """Older notebooks have no image counts in the applied review (owner's server log, 2027-01-02: the workflow state
    failed on every refresh)."""
    from plexora.plugins.scimap.server import qcreview
    old = {"excluded": 1621, "kept": 443, "n": 2064, "reasons": None, "images_kept": None, "images": None}
    assert qcreview.said(old) == "1,621 of 2,064 cells left out; 443 cells go on"
    new = dict(old, reasons=[["Tissue fragments", 1621, ""]], images_kept=2, images=11)
    assert qcreview.said(new).endswith("(Tissue fragments 1,621); 443 cells in 2 of 11 images go on")
