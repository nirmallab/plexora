"""What the sixth live AI test found at run time (2027-01-01): one refused call that left a notebook nobody could open,
a composition grouped by a column nobody asked for, and words on cards and failed steps that did not say what happened."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import agentsteps, notebooks, store
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: F401


def _tools(notebook):
    return [c["tool"] for c in store.load(notebook)["cells"]]


# -- a refused call leaves nothing behind, and a notebook always opens ------------------------------------------------


def test_a_list_where_one_column_goes_is_refused_before_a_step_is_stored(world):
    before = _tools(world.id)
    with pytest.raises(agentsteps.RunError) as refused:
        agentsteps.analyze(world.id, "mixed_model", {"by": "arm", "patient": ["imageid", "arm"]}, by={"kind": "assistant"})
    assert "patient takes one value (a column name), not a list of 2" in refused.value.message
    assert _tools(world.id) == before
    notebooks.view(world.id)


def test_a_list_of_one_is_read_as_its_value():
    from plexora.plugins.scimap.server import registry

    assert registry.one_value("mixed_model", {"patient": ["subject"], "by": "arm"}) == {"patient": "subject", "by": "arm"}
    assert registry.one_value("compare", {"adjust": ["age"]}) == {"adjust": ["age"]}
    assert registry.check("mixed_model", {"patient": "subject"}) == []
    assert registry.check("mixed_model", {"by": {"column": "arm"}}) == ["by takes one value (a column name), not a set of settings"]


def test_a_call_that_breaks_after_its_step_is_stored_takes_the_step_back(world, monkeypatch):
    before = _tools(world.id)
    real = notebooks.view

    def broken(notebook_id, *a, **kw):
        if len(store.load(notebook_id)["cells"]) > len(before):
            raise TypeError("unhashable type: 'list'")
        return real(notebook_id, *a, **kw)

    monkeypatch.setattr(notebooks, "view", broken)
    with pytest.raises(agentsteps.RunError) as refused:
        agentsteps.telling(world.id, lambda: agentsteps.analyze(world.id, "composition", {}, by={"kind": "assistant"}), "composition")
    monkeypatch.undo()
    assert refused.value.code == "invalid_input"
    assert "did not run" in refused.value.message and "No step was added." in refused.value.message
    assert "TypeError: unhashable type: 'list'" in refused.value.message
    document = store.load(world.id)
    assert [c["tool"] for c in document["cells"]] == before
    assert not [d for d in document.get("deleted") or [] if d["cell"]["tool"] == "composition"], "nothing to restore"


def test_a_failure_nobody_wrote_a_refusal_for_takes_every_draft_of_the_call_out(world):
    before = _tools(world.id)

    def work():
        notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "umap", "params": {}, "by": {"kind": "assistant"}}])
        raise KeyError("boom")

    with pytest.raises(agentsteps.RunError):
        agentsteps.telling(world.id, work, "umap")
    assert _tools(world.id) == before


def test_a_notebook_opens_with_a_step_whose_stored_value_has_the_wrong_shape(world):
    """The bricked notebook of the live test: a draft mixed model with a list where one column goes."""
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "composition", "params": {}}])

    def bad(document):
        document["cells"].append({"id": "c_bad", "tool": "mixed_model", "params": {"by": "arm", "patient": ["imageid", "arm"]}})

    store.mutate(world.id, bad)
    cells = {c["id"]: c for c in notebooks.view(world.id)["notebook"]["cells"]}
    assert cells["c_bad"]["invalid"] == [{"field": "patient", "value": "['imageid', 'arm']", "reason": "Patient takes one value."}]
    assert len(cells) == 3


def test_a_step_nothing_can_read_shows_as_failed_and_the_rest_opens(world, monkeypatch):
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "composition", "params": {}}])
    real = notebooks._cell_view  # noqa: SLF001

    def view(cell, *rest):
        if cell["tool"] == "composition":
            raise TypeError("unhashable type: 'list'")
        return real(cell, *rest)

    monkeypatch.setattr(notebooks, "_cell_view", view)
    cells = notebooks.view(world.id)["notebook"]["cells"]
    assert [c["state"] for c in cells if c["tool"] == "composition"] == ["failed"]
    shown = next(c for c in cells if c["tool"] == "composition")
    assert shown["run"]["error"]["title"] == "This step cannot be read" and "unhashable" in shown["run"]["error"]["message"]
    assert any(c["tool"] == "prepare" and c["state"] == "done" for c in cells)
    assert world.get("").status_code == 200


def test_no_stored_shape_keeps_a_notebook_from_opening(world):
    """Every setting that holds one value, stored as a list and as a mapping, on every tool."""
    from plexora.plugins.scimap.server import registry, tools

    made = []

    def bad(document):
        for tool in registry.offered():
            for shape in (["a", "b"], {"a": 1}):
                params = {f["name"]: shape for f in tools.TOOLS[tool]["fields"] if f["kind"] in registry.ONE_VALUE}
                if params and tool != "prepare":
                    made.append(f"c_bad{len(made)}")
                    document["cells"].append({"id": made[-1], "tool": tool, "params": params})

    store.mutate(world.id, bad)
    cells = {c["id"]: c for c in notebooks.view(world.id)["notebook"]["cells"]}
    assert set(made) <= set(cells)
    assert all(c["state"] == "failed" for c in cells.values() if c.get("unreadable"))
    assert cells[next(c["id"] for c in cells.values() if c["tool"] == "prepare")]["state"] == "done"
    assert world.get("").status_code == 200


# -- a composition made for a comparison is grouped by the comparison's column ---------------------------------------


def test_a_composition_made_for_a_comparison_stands_its_images_by_that_column(hands):
    from plexora.plugins.scimap.server import regions, samples

    notebook = hands.world.id
    document = store.load(notebook)
    names = [i["name"] for i in regions.images_of(document, notebooks.work_of(document))]
    was = samples.get(document["context"])
    try:
        _done(hands("scimap_edit_data", samples=[
            {"column": "treatment", "values": {n: "treated" if k < 4 else "untreated" for k, n in enumerate(names)}}]))
        work = notebooks.work_of(store.load(notebook))
        from plexora.plugins.scimap.server import tools

        assert tools.compare_prefill(store.load(notebook), work, tools.column_roles(store.load(notebook), work))["by"] == "arm"
        said = _done(hands("scimap_analyze", tool="composition", between={"by": "treatment", "replicate": "patient"}))
        cell = notebooks._find(store.load(notebook), said["cell_id"])  # noqa: SLF001
        assert cell["run"]["effective"]["inputs"]["by"] == "treatment"
        assert said["comparison"]["status"] == "done"
        compared = notebooks._find(store.load(notebook), said["comparison"]["cell_id"])  # noqa: SLF001
        assert compared["params"]["by"] == "treatment"
        shown = next(c for c in hands.world.cells() if c["id"] == said["cell_id"])
        assert "responder" not in str(shown.get("headline") or shown.get("summary") or "")
        # The same by the column the step would pick itself: a step of its own, not the one grouped by treatment.
        other = _done(hands("scimap_analyze", tool="composition", between={"by": "arm", "replicate": "patient"}))
        assert other["cell_id"] != said["cell_id"]
        assert notebooks._find(store.load(notebook), other["cell_id"])["run"]["effective"]["inputs"]["by"] == "arm"  # noqa: SLF001
        # Asked again, each is the step that is there.
        again = _done(hands("scimap_analyze", tool="composition", between={"by": "treatment", "replicate": "patient"}))
        assert again["cell_id"] == said["cell_id"]
    finally:
        notebooks.save_samples(notebook, was)


def test_a_column_the_images_cannot_be_grouped_by_groups_nothing(world):
    """One image per value: no grouping, never the column the step would have picked."""
    from plexora.plugins.scimap.server import tools

    document = store.load(world.id)
    work = notebooks.work_of(document)
    assert tools.effective("composition", {}, work, document, None)["inputs"]["by"] == "arm"
    assert "by" not in tools.effective("composition", {"by": "patient"}, work, document, None)["inputs"]
    assert "by" not in tools.effective("composition", {"by": "no such column"}, work, document, None)["inputs"]


# -- a stopped call's charge is read from the gateway afterwards -----------------------------------------------------


class _Asked:
    """A gateway that knows what it charged each request, and counts what it is asked."""

    def __init__(self, charges):
        self.charges, self.asked = charges, []

    def open(self, method, path, body=None, headers=None, timeout=60):
        import io
        import json

        self.asked.append((method, path))
        told = self.charges.get(path.rsplit("/", 1)[-1])
        if told is None:
            raise RuntimeError("not_found")
        return io.BytesIO(json.dumps(told).encode())


@pytest.fixture
def stopped(world, monkeypatch):
    """Three calls a stop cut, unsettled in the ledger: the gateway charged two, and has not finished the third."""
    import time

    from plexora.plugins.scimap.server import assistant, spending

    began = time.time()
    cid = world.ask("what is in here?")
    world.settled(cid)
    ledger = spending._ledger(world.id)  # noqa: SLF001
    for number, request in enumerate(("req_a", "req_b", "req_c")):
        ledger.call(cid, seq=90 + number, kind="chat", verdict="cut", gateway_request_id=request, charged_micro=None,
                    price_micro=None, problem=spending.UNSETTLED)
    gateway = _Asked({"req_a": {"id": "req_a", "charged_micro": 44_000, "price_micro": 44_000, "finished_at_ms": 5},
                      "req_b": {"id": "req_b", "charged_micro": 17_000, "price_micro": 17_000, "finished_at_ms": 6},
                      "req_c": {"id": "req_c", "charged_micro": None, "finished_at_ms": None}})
    monkeypatch.setattr(assistant, "_GATEWAY", lambda: gateway)
    monkeypatch.setattr(spending, "_asked_at", {})
    own = spending.charged(world.id, conversation=cid)
    yield gateway, began, cid, own
    import sqlite3

    with sqlite3.connect(spending._trace_file(world.id)) as db:  # noqa: SLF001
        db.execute("DELETE FROM model_calls WHERE gateway_request_id IN ('req_a', 'req_b', 'req_c')")


def test_a_stopped_call_is_settled_from_the_gateway_when_the_usage_page_is_read(world, stopped):
    from plexora.ai.credits import CREDIT_MICRO
    from plexora.plugins.scimap.server import learning, spending

    gateway, began, cid, own = stopped
    assert spending.unknown(world.id) == 3 and spending.charged(world.id, conversation=cid) == own
    before = learning.spend(world.id, since=began + 10**6)["calls"]
    assert before == 0
    page = learning.spend(world.id, since=began)
    assert [path for _m, path in gateway.asked] == [f"/v1/ai/requests/req_{k}" for k in "abc"]
    assert spending.charged(world.id, conversation=cid) == own + 61_000
    assert page["credits"] == pytest.approx((own + 61_000) / CREDIT_MICRO, abs=0.11)
    # The one the gateway has not finished is a line of its own with no number, never 0 credits.
    assert page["charge_not_yet_known"] == 1 and spending.unknown(world.id, conversation=cid) == 1
    assert page["rows"][-1] == {"role": "stopped", "word": "Stopped, charge not yet known", "calls": 1, "credits": None,
                                "failed": 0, "does": "The gateway charges a stopped call afterwards"}
    # Not asked again at once; later, only about what is still open.
    learning.spend(world.id, since=began)
    assert len(gateway.asked) == 3
    gateway.charges["req_c"] = {"charged_micro": 15_000, "price_micro": 15_000, "finished_at_ms": 9}
    assert spending.settle(world.id, now=spending.time.time() + spending.ASK_AGAIN_S + 1) == 1
    assert gateway.asked[3:] == [("GET", "/v1/ai/requests/req_c")]
    page = learning.spend(world.id, since=began)
    assert "charge_not_yet_known" not in page and all(r["role"] != "stopped" for r in page["rows"])
    # A call the person stopped is not a failure: it is counted as stopped (live, 2027-01-01: "1 tool failed").
    assert page["stopped"] == 3 and page["failed"] == learning.spend(world.id, since=began + 10**6)["failed"] == 0
    assert all(r["failed"] == 0 for r in page["rows"])
    assert spending.charged(world.id, conversation=cid) == own + 76_000


def test_a_gateway_that_cannot_be_reached_leaves_the_charge_unknown_and_says_so(world, stopped):
    from plexora.plugins.scimap.server import assistant, learning, spending

    gateway, began, cid, own = stopped
    gateway.charges.clear()
    page = learning.spend(world.id, since=began)
    assert page["charge_not_yet_known"] == 3 and page["rows"][-1]["credits"] is None and page["rows"][-1]["calls"] == 3
    assert spending.charged(world.id, conversation=cid) == own
    told = assistant.service(world.id).spent(cid)
    assert told["charge_not_yet_known"] == "3 stopped calls"


def test_nothing_is_asked_of_the_gateway_where_no_call_was_stopped(world, monkeypatch):
    from plexora.plugins.scimap.server import assistant, learning, spending

    gateway = _Asked({})
    monkeypatch.setattr(assistant, "_GATEWAY", lambda: gateway)
    monkeypatch.setattr(spending, "_asked_at", {})
    page = learning.spend(world.id)
    assert gateway.asked == [] and "charge_not_yet_known" not in page


def test_the_usage_page_writes_no_number_for_a_charge_it_does_not_know():
    from pathlib import Path

    page = (Path(__file__).parents[1] / "static" / "scimapStudy.js").read_text()
    assert 'r.credits == null ? "–" : n1(r.credits)' in page


# -- an approval card names what is being approved -------------------------------------------------------------------


def test_a_card_names_the_action_and_what_it_acts_on(world):
    from plexora.plugins.scimap.server import asking

    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": tool, "params": {}, "by": {"kind": "assistant"}}
                                   for tool in ("composition", "umap", "cluster")])
    cells = {c["tool"]: c["id"] for c in store.load(world.id)["cells"]}
    every = asking.words(world.id, "scimap_change_step", {"action": "remove", "made_by": "assistant"})
    assert every == {"title": "Remove 3 steps?", "done": "Removed 3 steps.", "skipped": "Not run: remove 3 steps."}
    one = asking.words(world.id, "scimap_change_step", {"action": "remove", "cell_id": cells["umap"]})
    assert one["title"] == "Remove UMAP?" and one["skipped"] == "Not run: remove UMAP."
    notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": cells["umap"]}])
    back = asking.words(world.id, "scimap_change_step", {"action": "restore", "cell_id": cells["umap"]})
    assert back == {"title": "Restore UMAP?", "done": "Restored UMAP.", "skipped": "Not run: restore UMAP."}
    assert asking.words(world.id, "scimap_change_step", {"action": "title", "title": "Lung"})["title"] == "Rename the notebook to Lung?"
    assert asking.words(world.id, "scimap_change_step", {"action": "data", "data": "All cells"})["done"] == "New steps start on All cells."
    assert asking.words(world.id, "scimap_analyze", {"cell_id": cells["cluster"]})["title"] == "Run Clustering again?"
    assert asking.words(world.id, "scimap_edit_data", {"samples": [{"column": "a"}]})["title"] == "Change the sample details?"
    # The page's own words: a new analysis named by its tool, and gating.
    assert asking.words(world.id, "scimap_analyze", {"tool": "cluster"}) is None
    assert asking.words(world.id, "scimap_gate", {"markers": ["CD3"]}) is None


def test_every_change_a_step_takes_has_a_card_of_its_own(world):
    from plexora.plugins.scimap.server import asking

    step = next(c["id"] for c in store.load(world.id)["cells"])
    for action in agentsteps.CHANGES:
        said = asking.words(world.id, "scimap_change_step", {"action": action, "cell_id": step, "title": "T", "data": "All cells"})
        assert said["title"].endswith("?") and said["title"][0].isupper() and "changed a step" not in said["title"], action
        assert said["done"].endswith(".") and said["skipped"].startswith("Not run: ") and said["skipped"][9].islower(), action


def test_the_card_of_the_page_says_what_the_server_worded():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "static"
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    asks = {"title": "Remove 4 steps?", "done": "Removed 4 steps.", "skipped": "Not run: remove 4 steps."}
    script = ("global.window={};require(process.argv[1]);const T=window.ScimapTalk;"
              "const E=[{event:'anchor',after:'a',turn:1},{event:'user_message',text:'q'},{event:'tool_call',tool:'scimap_change_step',tool_use_id:'x',arguments:{}},"
              "{event:'approval_requested',approval_id:'a1',tool:'scimap_change_step',arguments:{action:'remove'},asks:" + json.dumps(asks) + "}]"
              ".map((e,i)=>({seq:i+1,...e}));const S=T.reduce(T.blank(),E);"
              "console.log(JSON.stringify(S.turns[0].items.find(i=>i.kind==='approval').asks))")
    done = subprocess.run([node, "-e", script, str(static / "scimapTalk.js")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == asks
    card = (static / "scimapAssistant.js").read_text()
    assert "asks ? asks.title" in card and "asks.done : asks.skipped" in card
    assert '"Run " + name + "?"' in card, "an analysis named by its tool is still asked as Run <name>?"


def test_an_approval_asked_in_a_turn_carries_its_words(world):
    from plexora.plugins.scimap.server import assistant

    chat = assistant.service(world.id)
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "umap", "params": {}, "by": {"kind": "assistant"}}])
    step = store.load(world.id)["cells"][-1]["id"]
    cid = world.ask("what is in here?")
    world.settled(cid)
    event = chat.store.append_event(cid, {"event": "approval_requested", "approval_id": "a_test", "tool": "scimap_change_step",
                                          "arguments": {"action": "remove", "cell_id": step}})
    assert event["asks"]["title"] == "Remove UMAP?"


# -- a script that failed says where, and keeps error, columns and printed lines apart -------------------------------


def test_a_failed_script_is_titled_by_its_line_with_the_error_alone(hands):
    code = "print(cells.groupby('arm').size())\nprint(cells.groupby('arm')['oxygen_score'].mean())\n"
    said = hands("scimap_analyze", notebook_id=hands.world.id, tool="python", params={"title": "Per arm", "code": code})["result"]
    assert said["status"] == "failed"
    assert said["error"] == "The script failed at line 2. Column not found: oxygen_score."
    assert "responder" in said["printed_before_it_failed"] and "oxygen" not in said["printed_before_it_failed"]
    assert "plexora_" not in said["cells_holds"] and "phenotype" in said["cells_holds"]
    shown = next(c for c in hands.world.cells() if c["id"] == said["cell_id"])
    error = shown["run"]["error"]
    assert shown["state"] == "failed" and error["title"] == "The script failed at line 2"
    # The error alone: no list of columns, nothing the script printed.
    assert error["message"] == "Column not found: oxygen_score."
    assert error["detail"]["line"] == 2 and "responder" in error["detail"]["printed"]
    assert not [c for c in error["detail"]["holds"] if c.startswith("plexora_")]


def test_the_columns_told_with_a_missing_name_are_capped_and_the_datas_own():
    from plexora.plugins.scimap.server import plotworker, pystep

    names = ["CellID", "plexora_prepare_piece", "plexora_prepare_part", *[f"c{i}" for i in range(40)]]
    assert plotworker.public(names)[:2] == ["CellID", "c0"]
    assert "plexora_" not in plotworker.words(KeyError("x"), names)
    assert plotworker.missing(KeyError("Column not found: oxygen_score")) == "Column not found: oxygen_score"
    assert plotworker.missing(KeyError("x")) == "there is no 'x'"
    problem = pystep.Failed("there is no 'x'", line=3, holds=plotworker.public(names))
    refusal = pystep._refuse(problem)  # noqa: SLF001
    assert refusal.title == "The script failed at line 3" and refusal.message == "There is no 'x'."
    assert len(refusal.detail["holds"]) == pystep.HOLDS and refusal.detail["holds_more"] == 41 - pystep.HOLDS
    told = pystep.failed(refusal.message, refusal.detail)
    assert told["cells_holds"].endswith(f"and {41 - pystep.HOLDS} more") and "printed_before_it_failed" not in told
    # One that never ran (its code was refused) is still said not to have run; one stopped for time is said so.
    assert pystep._refuse(ValueError("Line 1: bad")).title == "The script did not run"  # noqa: SLF001
    assert pystep._refuse(pystep.Failed("It ran long.", title="The script was stopped")).title == "The script was stopped"  # noqa: SLF001


def test_the_page_puts_what_a_failed_script_printed_in_the_printed_block():
    from pathlib import Path

    page = (Path(__file__).parents[1] / "static" / "scimapCells.js").read_text()
    assert 'h("div.sm-printed-label", null, "Printed before the error")' in page
    assert 'h("pre.sm-details.sm-printed", { "aria-label": "Printed before the error"' in page


# -- restored steps go back where they were; a step an analysis reads is not a check ---------------------------------


def test_steps_removed_in_any_order_come_back_where_they_were(world):
    import itertools

    tools_made = ("composition", "cluster", "umap", "expression", "interaction")
    for gone_first in ("umap", "composition"):
        for back in itertools.islice(itertools.permutations(tools_made), 0, 120, 7):
            world.clear()
            store.mutate(world.id, lambda d: d.update(deleted=[]))
            notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": t, "params": {}, "by": {"kind": "assistant"}} for t in tools_made])
            was = [c["id"] for c in store.load(world.id)["cells"]]
            ids = dict(zip(tools_made, was[1:]))
            # One removed by itself, then every other, last first (as "delete everything you made" does).
            notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": ids[gone_first]}])
            for tool in reversed([t for t in tools_made if t != gone_first]):
                notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": ids[tool]}])
            assert len(store.load(world.id)["cells"]) == 1
            for tool in back:
                notebooks.apply_ops(world.id, [{"op": "restore_deleted", "id": ids[tool]}])
            assert [c["id"] for c in store.load(world.id)["cells"]] == was, (gone_first, back)


def test_a_step_restored_beside_new_ones_stands_after_what_was_before_it(world):
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": t, "params": {}} for t in ("composition", "cluster", "umap")])
    p, a, b, c = [x["id"] for x in store.load(world.id)["cells"]]
    notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": b}])
    notebooks.apply_ops(world.id, [{"op": "add_cell", "tool": "expression", "params": {}}])
    new = store.load(world.id)["cells"][-1]["id"]
    notebooks.apply_ops(world.id, [{"op": "restore_deleted", "id": b}])
    assert [x["id"] for x in store.load(world.id)["cells"]] == [p, a, b, c, new]
    # One removed before the order was kept goes back by its index, as before.
    notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": c}])
    store.mutate(world.id, lambda d: [g.pop("before") for g in d["deleted"]])
    notebooks.apply_ops(world.id, [{"op": "restore_deleted", "id": c}])
    assert [x["id"] for x in store.load(world.id)["cells"]] == [p, a, b, c, new]


def test_a_measure_a_comparison_reads_is_a_step_of_its_own_not_a_check(hands):
    import json
    import shutil
    import subprocess
    from pathlib import Path

    said = _done(hands("scimap_analyze", tool="compare", params={"measure": "share of Tumor"},
                       between={"by": "arm", "replicate": "patient"}))
    cells = store.load(hands.world.id)["cells"]
    measure = next(c for c in cells if c["tool"] == "python")
    assert said["status"] == "done" and measure["by"]["role"] == "check" and measure["by"]["input"] is True
    compared = next(c for c in cells if c["tool"] == "compare")
    assert "input" not in compared["by"]
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    talk = Path(__file__).resolve().parents[1] / "static" / "scimapTalk.js"
    steps = [{"id": "m", "by": measure["by"]}, {"id": "c", "by": {"kind": "assistant", "role": "check"}},
             {"id": "d", "by": {"kind": "assistant", "role": "check"}}, {"id": "r", "by": compared["by"]}]
    done = subprocess.run([node, "-e", "global.window={};require(process.argv[1]);"
                           "console.log(JSON.stringify(window.ScimapTalk.checks(" + json.dumps(steps) + ")))", str(talk)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [{"key": "c", "cells": ["c", "d"]}]


# -- numbers: the interval's columns are named by the level reached, and a difference has two digits -----------------


def test_a_compare_tables_interval_columns_are_named_by_the_level_reached(hands):
    said = _done(hands("scimap_analyze", tool="composition", between={"by": "arm", "replicate": "patient"}))
    body = notebooks.summary(hands.world.id, said["comparison"]["cell_id"])
    labels = [c["label"] for c in body["table"]["columns"]]
    low = next(label for label in labels if label.endswith(" low"))
    reached = low.split("%")[0]
    assert reached.isdigit() and reached != "95", "6 against 6 patients do not reach 95% exactly"
    assert f"{reached}% high" in labels
    assert f"{reached}% interval" in str(body["headline"]), body["headline"]


def test_a_measured_difference_is_said_in_two_digits():
    from plexora.plugins.scimap.server import headlines

    assert headlines.lower_higher(-0.0797) == "0.08 lower" and headlines.lower_higher(0.123) == "0.12 higher"
    assert headlines.lower_higher(1.234) == "1.23 higher" and headlines.lower_higher(-163.4) == "163 lower"
