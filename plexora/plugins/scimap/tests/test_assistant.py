"""The notebook's assistant end to end, without a model: scripted answers (demo_assistant.py) work a real notebook
through the real tools. What is under test is the product's side: the steps it makes are the notebook's own, a
person's work and its work build on each other, credits running out loses nothing, and people without credits keep
everything but new answers."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, assistant, credits, notebooks, questions, runner, store  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant, demo_cohort  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402

BETWEEN = {"by": "arm", "replicate": "patient"}


class World:
    """One notebook with its page's routes and a scripted gateway whose balance the test sets."""

    def __init__(self, client, notebook, gateway):
        self.client, self.id, self.gateway = client, notebook, gateway
        self.base = f"/plugins/scimap/api/notebooks/{notebook}"

    def get(self, path, **kw):
        return self.client.get(self.base + path, **kw)

    def post(self, path, **body):
        return self.client.post(self.base + path, json=body)

    def cells(self):
        return notebooks.view(self.id)["notebook"]["cells"]

    def balance(self, given):
        self.gateway.credits = int(given * credits.CREDIT_MICRO)
        credits.forget()

    def ask(self, text, **body):
        sent = self.post("/assistant/messages", text=text, **body)
        assert sent.status_code == 200, sent.json
        return sent.json["conversation"]

    def events(self, conversation, after=0):
        return self.get(f"/assistant/events?conversation={conversation}&after={after}").json

    def settled(self, conversation, seconds=90):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            said = self.events(conversation)
            # An approval is on record a moment before it is announced; the page draws it from the announcement.
            if not said["running"] or (said["pending"] and "approval_requested" in kinds(said)):
                return said
            time.sleep(0.05)
        raise AssertionError("the turn did not end")

    def clear(self):
        """Back to Prepare alone, with no conversation and no question."""
        while runner.active():
            time.sleep(0.05)
        for q in questions.load(self.id)["questions"]:
            questions.record(self.id, "remove", question=q["id"])
        gone = [c["id"] for c in self.cells() if c["tool"] != "prepare"]
        if gone:
            notebooks.apply_ops(self.id, [{"op": "remove_cell", "id": c} for c in reversed(gone)])
        self.client.patch(self.base + "/assistant", json={"mode": "cowork", "limits": assistant.LIMITS})
        self.post("/assistant/choose", conversation=None)
        self.gateway.fail_with.clear()
        self.balance(1240)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    from spatialagents.testing import FakeGateway, client

    import plexora

    root = tmp_path_factory.mktemp("assistant")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        patch.setenv("PLEXORA_TELEMETRY", "off")
        app = plexora.app  # the one app of this process: a plugin's routes are registered once
        with app.app_context():
            notebook = demo_cohort.notebook(root, cells=200)
        brain = demo_assistant.Brain()
        holder = {}

        def answer(packet, body):
            return brain(packet, body) if holder["gateway"].credits > 0 else (402, "insufficient_credits")

        with FakeGateway(answer, credits_micro=1240 * credits.CREDIT_MICRO) as gateway:
            holder["gateway"] = gateway
            assistant.set_gateway(lambda: client(gateway))
            yield World(app.test_client(), notebook, gateway), root
            assistant.set_gateway(None)
            assistant.forget_all()
            credits.forget()


@pytest.fixture
def world(made, monkeypatch):
    world, root = made
    use_data_root(monkeypatch, root)
    monkeypatch.delenv("BIOCOGNIA_OFFLINE", raising=False)  # the scripted gateway answers on this machine
    world.clear()
    return world


def kinds(said):
    return [e["event"] for e in said["events"]]


# -- what it makes is the notebook's own ----------------------------------------------------------


def test_an_answer_is_steps_of_the_notebook_and_words_that_cite_them(world):
    said = world.settled(world.ask("Which cells sit next to each other?"))
    assert "error" not in kinds(said)
    cells = [c for c in world.cells() if c["tool"] != "prepare"]
    assert [c["tool"] for c in cells] == ["interaction", "compare"]
    assert all(c["state"] == "done" and c["by"]["kind"] == "assistant" for c in cells)
    # The comparison reads the step's result with the unit that was named, not one row per cell.
    assert cells[1]["params"]["by"] == "arm" and cells[1]["params"]["replicate"] == "patient"
    cites = next(e for e in said["events"] if e["event"] == "cites")["steps"]
    assert set(cites.values()) == {c["id"] for c in cells}
    # Who ran it is kept with the run, for whoever reads the notebook later.
    assert {(c["run"] or {}).get("initiated_by") for c in cells} == {"assistant"}


def test_a_persons_step_is_used_not_made_again_and_never_discarded(world):
    mine, job = demo_cohort.step(world.id, "interaction")
    assert job["status"] == "done"
    said = world.settled(world.ask("Which cells sit next to each other?"))
    steps = [(e["cell_id"], e["stage"]) for e in said["events"] if e["event"] == "step"]
    assert steps[0] == (mine, "reused")
    assert [c["tool"] for c in world.cells()] == ["prepare", "interaction", "compare"]
    assert next(c for c in world.cells() if c["id"] == mine).get("by") is None
    world.post("/assistant/turns", conversation=said["conversation"], turn=1, keep=False)
    assert [c["id"] for c in world.cells() if c["tool"] != "prepare"] == [mine]


def test_other_settings_or_an_outdated_step_are_run_not_reused(world):
    mine, _ = demo_cohort.step(world.id, "interaction", {"radius": 25})
    again = agentsteps.analyze(world.id, "interaction", {"radius": 60})
    assert again["cell_id"] != mine and "reused" not in again
    same = agentsteps.analyze(world.id, "interaction", {"radius": 25})
    assert same["cell_id"] == mine and same["reused"] and same["result"]
    notebooks.apply_ops(world.id, [{"op": "set_params", "id": mine, "params": {"radius": 26}}])
    changed = agentsteps.analyze(world.id, "interaction", {"radius": 26})
    assert "reused" not in changed or changed["cell_id"] != mine


def test_a_person_changes_and_reruns_what_the_assistant_made(world):
    world.settled(world.ask("Show the composition"))
    made = next(c for c in world.cells() if c["tool"] == "composition")
    job = runner.wait(notebooks.run_cell(world.id, made["id"])["job_id"], 60)
    assert job["status"] == "done"
    now = next(c for c in world.cells() if c["id"] == made["id"])
    assert now["by"]["kind"] == "assistant" and now["run"]["run_id"] != made["run"]["run_id"]


def test_discarded_steps_come_back_from_the_notebooks_menu(world):
    said = world.settled(world.ask("Show the composition"))
    answer = world.post("/assistant/turns", conversation=said["conversation"], turn=1, keep=False).json
    assert len(answer["cells"]) == 2 and [c["tool"] for c in world.cells()] == ["prepare"]
    kept = {d["id"] for d in notebooks.view(world.id)["notebook"].get("deleted") or []}
    assert set(answer["cells"]) <= kept


# -- how much it does by itself --------------------------------------------------------------------


def test_manual_mode_runs_nothing_until_the_person_says_so(world):
    world.client.patch(world.base + "/assistant", json={"mode": "manual"})
    cid = world.ask("Show the composition")
    said = world.settled(cid)
    assert said["pending"] and [c["tool"] for c in world.cells()] == ["prepare"]
    approval = next(e for e in said["events"] if e["event"] == "approval_requested")
    assert approval["arguments"]["tool"] == "composition"
    world.post("/assistant/approve", conversation=cid, approval=approval["approval_id"], decision="approve")
    deadline = time.monotonic() + 60
    while "turn_finished" not in kinds(world.events(cid)) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "composition" in [c["tool"] for c in world.cells()]


def test_in_manual_mode_the_card_is_the_question(world):
    """Live, 2027-01-01: told "every call waits for the user's approval. Propose one step at a time", the model asked in
    words ("so I'm asking first"), the person said yes, and the card then asked again. It is told what the page does
    with a call, and a call that waits still reaches the card."""
    world.client.patch(world.base + "/assistant", json={"mode": "manual"})
    cid = world.ask("Show the composition")
    assert world.settled(cid)["pending"]
    sent = json.dumps(assistant.service(world.id).store.load_messages(cid))
    assert assistant.MANUAL in sent and "Propose" not in sent and "Autonomy: manual" not in sent
    low = assistant.MANUAL.casefold()
    assert "card" in low and "make the call" in low and len(assistant.MANUAL) < 330
    # The other modes are the runtime's own notes.
    from spatialagents.policy import NOTES

    world.client.patch(world.base + "/assistant", json={"mode": "auto"})
    assert assistant.mode_note(assistant.service(world.id).policy()) == NOTES["auto"]


def test_a_turn_stops_adding_steps_at_its_limit(world):
    world.client.patch(world.base + "/assistant", json={"limits": {**assistant.LIMITS, "steps": 2}})
    said = world.settled(world.ask("Investigate what separates the arms"))
    assert len([c for c in world.cells() if c["tool"] != "prepare"]) == 2
    assert any(e["event"] == "limit" and "2 steps" in str(e["reached"]) for e in said["events"])


def test_stop_ends_the_turn_and_keeps_what_was_made(world):
    cid = world.ask("Investigate what separates the arms")
    deadline = time.monotonic() + 30
    while "step" not in kinds(world.events(cid)) and time.monotonic() < deadline:
        time.sleep(0.02)
    world.post("/assistant/control", conversation=cid, action="stop")
    said = world.settled(cid)
    assert "stopped" in kinds(said)
    while runner.active():
        time.sleep(0.05)
    assert 1 <= len([c for c in world.cells() if c["tool"] != "prepare"]) < 6


# -- credits ---------------------------------------------------------------------------------------


def test_running_out_midway_pauses_keeps_the_steps_and_goes_on_after_a_top_up(world):
    # Enough for the first answers, not for all five: the prompt is cached by then, so each costs little.
    world.balance(1.2)
    cid = world.ask("Investigate what separates the arms")
    said = world.settled(cid)
    paused = next(e for e in said["events"] if e["event"] == "paused")
    assert paused["reason"]
    kept = [c["id"] for c in world.cells()]
    assert len(kept) > 2 and all(c["state"] == "done" for c in world.cells())
    refused = world.post("/assistant/messages", text="Go on", conversation=cid)
    assert refused.status_code == 402 and refused.json["credits"]["state"] == "out"
    # The notebook works as before without them.
    _cell, job = demo_cohort.step(world.id, "distance")
    assert job["status"] == "done"
    world.balance(500)
    assert world.ask("Continue where you stopped.", conversation=cid, origin="continue") == cid
    again = world.settled(cid)
    assert kinds(again).count("anchor") == 2 and kinds(again)[-1] in ("turn_finished", "cites")
    assert set(kept) <= {c["id"] for c in world.cells()}


@pytest.mark.parametrize("name", ["never", "out", "no_access", "cap", "offline"])
def test_every_way_of_having_no_credits_says_why_and_leaves_the_rest_open(world, monkeypatch, name):
    cid = world.settled(world.ask("What is in this data?"))["conversation"]
    monkeypatch.setattr(credits, "state", lambda *a, **k: credits._say(name))
    said = world.get("/assistant").json
    assert said["available"] and [c["id"] for c in said["conversations"]].count(cid) == 1
    state = world.get("/assistant/credits").json["credits"]
    assert state["state"] == name and state["message"].endswith(".")
    # A balance that could not be read is no reason to refuse: the gateway answers for itself.
    assert state["can_send"] == (name == "offline")
    if not state["can_send"]:
        assert world.post("/assistant/messages", text="More").status_code == 402
    # Earlier conversations open, and an analysis can be found by its words without the assistant.
    assert "user_message" in kinds(world.events(cid))
    found = world.client.get("/plugins/scimap/api/registry/search?q=which+cells+sit+next+to+each+other").json
    assert found["found"][0]["tool"] == "interaction"


def test_never_bought_and_used_up_are_told_apart(world):
    world.balance(0)
    assert credits.state(assistant._GATEWAY, refresh=True)["state"] == "never"
    assert credits.state(assistant._GATEWAY, turns=(120_000,))["state"] == "out"


def test_the_ring_follows_the_balance_without_asking_again(world):
    before = credits.state(assistant._GATEWAY, refresh=True)
    credits.spent(int((before["credits"] - 40) * credits.CREDIT_MICRO))
    after = credits.state(assistant._GATEWAY)
    assert after["credits"] == before["credits"] - 40 and after["used"] >= 40 and after["share"] < 1


# -- questions, by hand and by the assistant ---------------------------------------------------------


def _hypothesis(world, text, row, test="interaction", **more):
    made = questions.record(world.id, "question", text=f"About {text}?")
    return questions.record(world.id, "hypothesis", question=made["question"], text=text, **more, test={
        "tool": test, "params": {}, "between": BETWEEN, "row": row, "expect": "more", "group": "responder"})


def test_a_test_declared_first_supports_its_hypothesis_on_patients(world):
    h = _hypothesis(world, "B cells sit with CD4 T cells more in responders", ["B cell", "CD4 T cell"])
    said = questions.test(world.id, h["hypothesis"])
    assert said["status_of_step"] == "done"
    row = questions.ledger(world.id)["questions"][0]["hypotheses"][0]
    assert row["status"] == "supported", row
    assert row["effect"]["n"] == 12 and "patient" in row["said"]


def test_questions_travel_with_the_notebook(world):
    from plexora.plugins.scimap.server import export, store

    h = _hypothesis(world, "B cells sit with CD4 T cells more in responders", ["B cell", "CD4 T cell"])
    questions.test(world.id, h["hypothesis"])
    # The report opens on the questions, with the verdict and where it comes from.
    page = export.build(world.id, "html")[2]
    # One notebook's patients are one cohort: the solid word needs another (words.PAGE).
    assert "Hint</span> B cells sit with CD4 T cells more in responders" in page and "Solid</span>" not in page
    assert "From 02 " in page
    # A copy keeps them, on its own steps.
    copied = world.post("/duplicate").json["notebook_id"]
    mine = questions.ledger(copied)["questions"][0]["hypotheses"][0]
    assert {s["cell_id"] for s in mine["steps"]} <= {c["id"] for c in store.load(copied)["cells"]} and mine["steps"]
    # A .scimap file too: nothing was run here yet, so the verdict is out of date, not carried as fact.
    made = export.import_native(export.build(world.id, "scimap")[2])
    said = questions.ledger(made["id"])["questions"][0]
    assert said["text"] and said["hypotheses"][0]["status"] == "outdated"
    # A file that says something else is not taken.
    assert not questions.put_carried(made["id"], {"questions": [{"id": "q", "text": "?", "hypotheses": ["h_x"]}],
                                                  "hypotheses": {}, "critiques": []})


def test_a_result_seen_first_stays_an_observation(world):
    demo_cohort.step(world.id, "interaction")
    agentsteps.analyze(world.id, "interaction", {}, between=BETWEEN)
    h = _hypothesis(world, "B cells sit with CD4 T cells more in responders", ["B cell", "CD4 T cell"])
    questions.test(world.id, h["hypothesis"])
    row = questions.ledger(world.id)["questions"][0]["hypotheses"][0]
    assert row["status"] == "seen_first" and row["status"] != "supported"
    assert len([c for c in world.cells() if c["tool"] == "interaction"]) == 1  # read, not run a second time


def test_a_hypothesis_about_nothing_is_not_supported(world):
    h = _hypothesis(world, "Tregs sit with stroma more in responders", ["Treg", "Stroma"])
    questions.test(world.id, h["hypothesis"])
    assert questions.ledger(world.id)["questions"][0]["hypotheses"][0]["status"] in ("unsettled", "against")


def test_a_test_without_groups_is_refused_for_a_step_that_only_describes(world):
    made = questions.record(world.id, "question", text="Who is there?")
    with pytest.raises(Exception, match="between"):
        questions.record(world.id, "hypothesis", question=made["question"], text="More B cells", test={
            "tool": "composition", "params": {}, "row": ["B cell"], "expect": "more"})
    assert questions.load(world.id)["questions"][0]["hypotheses"] == []


def test_the_page_reads_the_questions_and_the_map(world):
    h = _hypothesis(world, "B cells sit with CD4 T cells more in responders", ["B cell", "CD4 T cell"])
    questions.test(world.id, h["hypothesis"])
    said = world.get("/questions?forms=1&map=1").json["ledger"]
    assert said["forms"] and said["map"]
    assert said["questions"][0]["hypotheses"][0]["steps"]


# -- the notebook without it ---------------------------------------------------------------------------


def test_without_the_package_the_notebook_says_so_and_works(world, monkeypatch):
    monkeypatch.setattr(assistant, "available", lambda: (False, "Not here."))
    said = world.get("/assistant").json
    assert said["available"] is False
    _cell, job = demo_cohort.step(world.id, "composition")
    assert job["status"] == "done"
    assert store.load(world.id)["cells"]


def test_a_function_without_a_step_is_one_for_the_assistant_too(world):
    said = agentsteps.analyze(world.id, "function", {"function": "tl.cellDensity",
                                                     "arguments": {"micronsPerUnit": 1.0}})
    assert said["status"] == "done", said
    cell = world.cells()[-1]
    assert cell["function"]["name"] == "Cell density" and cell["state"] == "done"


def test_the_outline_says_how_many_patients_stand_behind_each_group(world):
    """A model asked twice whether each patient had one stage: the notebook knew (live, 2026-12-26)."""
    held = agentsteps.outline(world.id)["data"]["samples"]
    assert any(line.startswith("arm: ") and "6 patient" in line for line in held), held
    one_each = {f"i{n}": {"patient": f"p{n // 4}", "stage": "abc"[n // 4], "slide": f"s{n}"} for n in range(12)}
    assert agentsteps.design(one_each) == ["stage: a 4 images from 1 patient, b 4 images from 1 patient, "
                                           "c 4 images from 1 patient"]
    assert agentsteps.design({}) == []
    # Two columns with the same counts a group are not one split: how they cross is said.
    crossed = {f"i{n}": {"status": "ko" if n < 7 else "wt", "run": "K2" if n in (0, 1, 2, 3, 7, 8, 9) else "X7"} for n in range(13)}
    assert agentsteps.design(crossed)[-1] == "status with run, images: ko and K2 4, ko and X7 3, wt and K2 3, wt and X7 3"


def test_the_model_is_not_told_a_step_changes_the_persons_file(world):
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    backend = assistant.service(world.id)._backend_of(conversation)
    said = backend.definition("scimap_analyze")["description"]
    assert "source file" not in said and "confirm=true" not in said
    assert "edit, rerun or remove" in said


# -- what a small p does not settle (live on public data, 2026-12-26: three stages, one patient each) -------------


def _compared(rows, groups=("late", "none", "onset"), unit="image"):
    columns = ["type", "group", "effect", "lo", "hi", "points", "p", "padj", "test"][:len(rows[0])]
    return {"table": {"columns": [{"key": k} for k in columns], "rows": rows},
            "contract": {"effect": "log2ShareRatio", "reference": groups[0], "groups": list(groups),
                         "per_group": [8] * len(groups), "n": 8 * len(groups), "unit": unit}}


def test_a_type_absent_from_a_group_is_a_result_not_a_missing_row():
    beta, onset = questions.tested_rows("compare", _compared([
        ["beta", "none", None, None, None, 7.5, .0003, .001], ["alpha", "onset", 1.2, .4, 2., 3., .001, .002]]))
    assert (beta["scale"], beta["effect"], beta["of"], beta["against"]) == ("points", 7.5, "none", "late")
    assert "7.5 percentage points more in none than in late" in questions._size(beta)  # noqa: SLF001
    assert onset["of"] == "onset"  # the row's own group, not the first that is not the reference


def _verdict(monkeypatch, rows, samples, groups=("late", "none"), expect="less", group="late"):
    body = _compared(rows, groups)
    monkeypatch.setattr(questions, "_answer", lambda *a, **k: {
        "cell": {"tool": "compare"}, "body": body, "started_at": 2., "state": "done", "why": None})
    monkeypatch.setattr(questions, "_changed", lambda *a: False)
    monkeypatch.setattr(store, "load", lambda notebook: {})
    monkeypatch.setattr("plexora.plugins.scimap.server.tools._sample_rows", lambda document: samples)
    held = {"id": "h", "question": "q", "ran": {"cell": "a", "answer": "b"}, "test": {
        "tool": "composition", "params": {}, "row": ["beta"], "expect": expect, "group": group, "declared_at": 1.,
        "between": {"by": "stage", "replicate": "imageid"}}}
    v = questions._verdicts("n", {"hypotheses": {"h": held}}, {})["h"]  # noqa: SLF001
    return v["status"], questions._said(held, v)  # noqa: SLF001


def _tissue(patients, groups=("late", "none")):
    return {f"{g}{i}": {"stage": g, "patient": f"{g}{i % patients}"} for g in groups for i in range(8)}


@pytest.mark.parametrize("row", [["beta", "none", None, None, None, 7.5, .0003, .001],
                                 ["beta", "none", 3., 2., 4., 7.5, .0003, .001]])
def test_images_of_one_patient_never_support_a_claim_about_a_group(monkeypatch, row):
    status, said = _verdict(monkeypatch, [row], _tissue(1))
    assert status == "too_few" and "come from 1 patient" in said, said
    status, said = _verdict(monkeypatch, [row], _tissue(4))
    assert status == "unsettled" and "patient as the sample" in said, said
    # One image a patient: the image is the patient, and the direction asked is the direction found.
    assert _verdict(monkeypatch, [row], _tissue(8))[0] == "supported"
    assert _verdict(monkeypatch, [row], _tissue(8), group="none")[0] == "against"


def test_the_verdict_rules_hear_which_test_gave_a_row(monkeypatch):
    """`insufficient` is SCIMAP Pro's word for too few samples to test: that is said, not "nothing was found"."""
    from plexora.intelligence import _scimappro

    found = ["beta", "none", 3., 2., 4., 7.5, .0003, .001, "mannwhitneyu"]
    short = ["beta", "none", 3., None, None, 7.5, None, None, "insufficient"]
    assert [r["test"] for r in questions.tested_rows("compare", _compared([found, short]))] == [found[-1], short[-1]]
    heard, judge = [], _scimappro.verdict.judge

    def listening(*args, **kw):
        heard.append(kw["cohort"]["test"])
        return judge(*args, **kw)

    monkeypatch.setattr(_scimappro.verdict, "judge", listening)
    said = [_verdict(monkeypatch, [row], _tissue(8))[0] for row in (found, short, short[:-1])]
    assert said == ["supported", "too_few", "unsettled"] and heard == ["mannwhitneyu", "insufficient", ""]


def test_a_p_value_across_three_groups_does_not_say_which_differs(monkeypatch):
    three = ("late", "none", "onset")
    status, said = _verdict(monkeypatch, [["beta", "none", 3., 2., 4., 7.5, .0003, .001]], _tissue(8, three), three)
    assert status == "unsettled" and "all 3 groups" in said, said


def test_a_hypothesis_without_its_question_says_what_to_do(world):
    with pytest.raises(Exception, match="record the question first"):
        questions.record(world.id, "hypothesis", text="More B cells")


# -- short, plain answers and work carried through (owner, 2026-12-26) -----------------------------------------------


def test_it_works_on_its_own_and_is_told_to_answer_briefly(world):
    system = json.dumps(assistant.prefix(""))
    assert "HOW TO ANSWER" in system and "At most 80 words" in system
    # A settled question leads on to another trend, offered; one still open comes first (owner, 2026-12-28).
    assert "A turn is not finished until the answer says what was asked" in system and "may follow in one line" in system
    # Another trend is offered when one was seen, once, never ordered; no answer has to close on a question; and no
    # worked example names a tissue or a disease (owner, 2026-12-31, from live conversations).
    assert "point out one other" not in system and "ask whether to look into it" not in system
    note = assistant.BRIEFLY.casefold()
    assert "what was asked" in note and "offered again" in note and len(assistant.BRIEFLY) < 270
    assert not [w for w in ("trend", "question", "[next]", "shall") if w in note]
    assert "Shall I" not in assistant.ANSWERS and "End with a question only when you need their answer" in assistant.ANSWERS
    how = " ".join(assistant.WORK)
    assert "in proportion" in how and "no larger analysis in its place" in how and "the person's call" in how
    for word in ("beta cell", "diabetes"):
        assert word not in (assistant.ANSWERS + assistant.BRIEFLY + assistant.CLAIMS).casefold(), word
    assert "under ten samples" not in assistant.CLAIMS
    # SCIMAP Pro's guide is a template for a written report: only its rules on what a result supports are taken.
    assert "what it is about and its unit" in system and "Correlation is not cause" in system and "five" not in \
        assistant._limits_of_claims().lower()[:200]
    # A reading lower than the page's word is recorded in the turn that gives it (live test, 2027-01-01).
    assert "lower than its page word" in assistant.CLAIMS and "kind critique" in assistant.CLAIMS
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    sent = json.dumps(assistant.service(world.id).store.load_messages(conversation))
    assert "Answer what was asked, first and in full" in sent


def _backend(world):
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    chat = assistant.service(world.id)
    return chat._backend_of(conversation), chat.policy()  # noqa: SLF001


def test_a_script_runs_and_is_told_which_analyses_do_the_same(world):
    """Its own method is the assistant's to choose (owner, 2026-12-31). It hears with the result what else could do it."""
    backend, policy = _backend(world)
    asked = {"tool": "python", "params": {"title": "Patches packed with one cell type",
                                          "code": "numbers = cells.groupby('image', observed=True).size().reset_index(name='n')"}}
    said = backend.invoke("scimap_analyze", asked, policy=policy)
    assert said["ok"] and said["result"]["status"] == "done", said
    assert any(a.startswith("aggregates:") for a in said["result"]["analyses_like_this"])
    again = backend.invoke("scimap_analyze", {"cell_id": said["result"]["cell_id"], "params": {
        "code": "numbers = cells.groupby('image', observed=True).size().reset_index(name='cells')"}}, policy=policy)
    assert again["ok"] and "analyses_like_this" not in again["result"], again


def test_the_way_from_a_question_to_rois_is_in_view(world):
    from plexora.plugins.scimap.server import tools

    said = "\n".join(b["text"] for b in assistant.prefix(""))
    assert "what the person should end up with" in said and "ROIs are ROIs in the viewer" in said
    # How it works names no method, marker or way data goes wrong: those are for it to find (owner, 2026-12-31).
    how = "\n".join(assistant.WORK).casefold()
    assert not [w for w in ("batch", "cluster", "ki67", "cd3", "stain", "transcript", "confound", "p value") if w in how]
    if "outline" in tools.TOOLS:
        assert "scimap_draw_rois" in said and "\noutline: " in said


def test_what_goes_with_every_call_stays_short(world):
    """The instructions are paid for with every call (owner, 2026-12-29: "make the instructions more compact")."""
    from spatialagents.tools import one_line

    said = assistant.prefix("")
    assert sum(len(b["text"]) for b in said) < 20_500
    # A line of the catalog is shown whole: cut at a full stop or a semicolon, half of what a tool does would be lost.
    assert all(one_line(words) == words for words in assistant.IN_SHORT.values())
    from plexora.agent import registry

    known = {registry.get(name).tool_name for name in assistant.OWN}
    assert known <= set(assistant.IN_SHORT)


def test_too_few_samples_describes_the_groups_instead_of_stopping(world, monkeypatch):
    from plexora.plugins.scimap.server import tools

    monkeypatch.setattr(tools, "MIN_SAMPLES", 99)
    asked = {"by": "arm", "replicate": "patient"}
    said = agentsteps.analyze(world.id, "composition", {}, between=asked, confirm=True)
    assert said["status"] == "done"
    # The shares by group are in the first answer: nothing has to be read again or looked up in a plot.
    assert said["table"]["columns"][0] == "cell type" and "responder" in " ".join(said["table"]["columns"])
    held = said["comparison"]
    assert held["status"] == "done" and held["not_tested"].startswith("Testing needs 99 patients per group")
    assert held["table"]["rows"] and "patients per group" in held["result"]
    steps = len(world.cells())
    again = agentsteps.analyze(world.id, "composition", {}, between=asked, confirm=True)
    assert again["comparison"]["cell_id"] == held["cell_id"] and len(world.cells()) == steps
    # A result with nothing to show side by side says why, and leaves no empty step behind.
    pairs = agentsteps.analyze(world.id, "interaction", {}, between=asked, confirm=True)
    assert pairs["comparison"]["status"] == "not_tested" and len(world.cells()) == steps + 1


def test_a_declared_test_with_too_few_samples_says_what_was_seen(world, monkeypatch):
    from plexora.plugins.scimap.server import tools

    monkeypatch.setattr(tools, "MIN_SAMPLES", 99)
    h = _hypothesis(world, "B cells are more common in responders", ["B cell"], test="composition")
    said = questions.test(world.id, h["hypothesis"])
    assert said["status"] == "too_few" and "% in responder" in said["said"], said
    assert "Described only" in said["said"] and len(said["steps"]) == 2
    other = _hypothesis(world, "B cells sit with CD4 T cells more in responders", ["B cell", "CD4 T cell"])
    said = questions.test(world.id, other["hypothesis"])
    assert said["status"] == "too_few" and "Testing needs 99 patients" in said["said"], said


def test_a_refusal_reads_as_one_and_a_wrong_table_name_says_what_there_is(world):
    made = agentsteps.analyze(world.id, "composition", {}, confirm=True)
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    backend = assistant.service(world.id)._backend_of(conversation)
    policy = assistant.service(world.id).policy()
    said = backend.invoke("scimap_analyze", {"tool": "composition", "params": {"zebra_width": "arm"}}, policy=policy)
    assert said["error"]["code"] == "invalid_input" and "no setting 'zebra_width'" in said["error"]["message"]
    said = backend.invoke("scimap_read_notebook", {"cell_id": made["cell_id"], "table": "nothing"}, policy=policy)
    assert not said["ok"] and "no table 'nothing'" in said["error"]["message"]
    said = backend.invoke("scimap_read_notebook", {"cell_id": made["cell_id"], "table": "table"}, policy=policy)
    assert said["ok"] and "rows" in json.dumps(said)


def test_what_goes_wrong_is_counted_by_its_place_and_never_by_its_words(world, telemetry_enabled):
    """The assistant's failed calls, as telemetry tells them: a made-up tool, column or value is the model's words."""
    from plexora.telemetry import schema

    t, _fake = telemetry_enabled
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    t.start(None, "terminal", upload=False)
    service = assistant.service(world.id)
    backend, policy = service._backend_of(conversation), service.policy()

    def call(**arguments):
        return backend.invoke("scimap_analyze", arguments, policy=policy)

    for _ in range(3):
        assert not call(tool="composition", params={"patient_29384": "x"})["ok"]
    assert not call(tool="patient_29384")["ok"]
    assert not call(tool="subset", only={"imageid": ["patient_29384"]})["ok"]
    assert not call(tool="composition", views="patient_29384")["ok"]    # a field that does not validate
    said = service.turn(conversation)
    assert said.troubled == {"scimap.analyze": False}
    assert call(tool="composition", params={})["ok"]
    service._heard(conversation, {"event": "turn_finished"})
    assert said.troubled == {}

    t.sync()
    rows = [(r[2], json.loads(r[3]), r[5]) for r in t.queue.snapshot(limit=10000)[0] if r[1] == "agent.refusal"]
    told = [(d, n) for key, d, n in rows if key == "n"]
    assert sum(n for _d, n in told) == 6 and {d["name"] for d, _n in told} == {"scimap.analyze"}
    assert {d["tool"] for d, _n in told} == {"px.composition", "px.subset", "other"}
    assert all(d["place"] != "none" and (d["line"] > 0 or d["place"].startswith("input.")) for d, _n in told), told
    assert any(d["place"] == "input.views" for d, _n in told)
    assert [(d, n) for key, d, n in rows if key == "repeated"] == [({"name": "scimap.analyze", "code": "invalid_input"}, 2)]
    assert [(d, n) for key, d, n in rows if key == "ended"] == [({"name": "scimap.analyze", "how": "recovered"}, 1)]
    assert "29384" not in json.dumps(rows)
    for key, dims, _n in rows:
        spec = schema.EVENTS["agent.refusal"].keys[key].dims
        assert set(dims) == set(spec) and all(spec[k].type.check(v) for k, v in dims.items())


def test_a_step_that_fails_as_it_runs_is_counted_where_it_failed(world, telemetry_enabled, monkeypatch):
    from plexora.plugins.scimap.server import adapter

    t, _fake = telemetry_enabled
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    t.start(None, "terminal", upload=False)

    def broken(*a, **k):
        raise ValueError("patient_29384")

    monkeypatch.setattr(adapter, "function_for", broken)
    service = assistant.service(world.id)
    said = service._backend_of(conversation).invoke("scimap_analyze", {"tool": "cluster", "params": {}, "skip_quality": True},
                                                    policy=service.policy())
    t.sync()
    rows = [json.loads(r[3]) for r in t.queue.snapshot(limit=10000)[0] if r[1] == "agent.refusal" and r[2] == "n"]
    assert "29384" not in json.dumps(rows)
    rows = [d for d in rows if d["kind"] == "failed"]    # the queue is the folder's: the test above left its refusals
    assert [(d["kind"], d["tool"], d["name"]) for d in rows] == [("failed", "px.cluster", "scimap.analyze")], (said, rows)
    assert rows[0]["place"] != "none" and rows[0]["line"] > 0
    # The step's run is counted as any other, as an agent's.
    runs = [json.loads(r[-2]) for r in t.queue.snapshot(limit=10000)[1] if r[-3] == "feature.run"]
    assert ("agent", "refused") in [(d["driver"], d["outcome"]) for d in runs if d["feature"] == "notebook.step.run"]
    assert all(d["driver"] == "agent" for d in runs if d["feature"] == "notebook.step.run")


def test_a_plot_is_opened_as_asked_on_a_new_step_and_on_one_already_there(world):
    pair = {"view": "byimage", "settings": {"image_group": "arm", "from": "B cell", "to": ["CD4 T cell"]}}
    made = agentsteps.analyze(world.id, "interaction", {}, views=["matrix"], confirm=True)
    again = agentsteps.analyze(world.id, "interaction", {}, views=["matrix", pair], confirm=True)
    assert again["cell_id"] == made["cell_id"] and again["reused"]
    shown = {p["view"]: p.get("settings") for p in again["plots"] if p.get("open")}
    assert set(shown) == {"matrix", "byimage"}  # the one that was open stays
    from plexora.plugins.scimap.server import install

    pairs = {"from": ["B cell"], "to": ["CD4 T cell"]}
    if install.has_param("pl.spatialCooccurrence", "groupBy"):
        assert shown["byimage"] == {"image_group": "arm", **pairs}
    else:  # an older SCIMAP Pro: the answer must not say the images are grouped
        assert shown["byimage"] == pairs and any("not grouped by arm" in n for n in again["notes"])
    third = agentsteps.analyze(world.id, "interaction", {}, views=[pair], confirm=True)
    cell = next(c for c in store.load(world.id)["cells"] if c["id"] == third["cell_id"])
    assert len(cell["views"]) == 2  # asked for twice, open once
    entry = notebooks.view_for(world.id, made["cell_id"], "byimage", cell["views"][1]["opts"])
    assert not entry.get("error"), entry
    with pytest.raises(Exception, match="no setting 'colour'; it has image_group"):
        agentsteps.analyze(world.id, "interaction", {}, views=[{"view": "byimage", "settings": {"colour": 1}}])
    ran = cell["run"]["run_id"]
    more = agentsteps.analyze(world.id, cell_id=cell["id"], views=["network"], confirm=True)
    cell = next(c for c in store.load(world.id)["cells"] if c["id"] == cell["id"])
    assert more["reused"] and cell["run"]["run_id"] == ran and len(cell["views"]) == 3  # only drawn, not run again


@pytest.mark.parametrize("said, text, following", [
    ("Rarely [step 4].\n[next] Compare the groups", "Rarely [step 4].", "Compare the groups"),
    ("Rarely.\n\n**[Next]** \"Which cells are near them [step 4]?\"\n", "Rarely.", "Which cells are near them?"),
    ("Rarely.\n[next]", "Rarely.", None),
    ("Rarely.\n[next] " + "a word " * 40, "Rarely.", None),
    ("The [next] step is yours.", "The [next] step is yours.", None),
])
def test_the_suggestion_leaves_the_answer(said, text, following):
    assert assistant.parted(said) == (text, following)


def test_the_page_gets_the_suggestion_apart_from_the_answer(world):
    demo_assistant.SCRIPTS.insert(0, (r"what follows", lambda body, state: "Nothing yet.\n[next] Name the cell types"))
    try:
        said = world.settled(world.ask("what follows?"))
    finally:
        demo_assistant.SCRIPTS.pop(0)
    answer = next(e for e in said["events"] if e["event"] == "text")
    assert answer["text"] == "Nothing yet." and answer["next"] == "Name the cell types"


def test_credits_are_said_in_the_box_with_the_way_to_get_them(monkeypatch):
    """No credits: said as the notebook opens, in the place of the words, with nothing to type in. Few left: said
    beside the buttons. Get credits stands there either way (owner, 2026-12-28)."""
    for name in ("low", "out", "never"):
        assert credits._say(name)["action"]["label"] == "Get credits"
    assert credits._say("never")["short"] == "No AI credits" and credits._say("ok")["short"] is None
    page = (Path(credits.__file__).parents[1] / "static" / "scimapAssistant.js").read_text(encoding="utf-8")
    assert "this.input.hidden = locked;" in page and 'new Set(["no_access", "unavailable"])' in page
    assert 'const NAME = "BioCognia Intelligence";' in page and "this.brand.hidden = !this.usable();" in page
    # The name opens how to use it, with or without credits.
    assert "onclick: () => this.howTo()" in page


def test_a_conversation_begun_before_an_update_gets_the_tools_of_now(world):
    """A conversation keeps the catalog it began with: after an update it never heard of a new tool."""
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    chat = assistant.service(world.id)
    held = chat.store.load(conversation)
    now, old = held["catalog"], [e for e in held["catalog"] if e["tool"] != "scimap_edit_data"]
    chat.mark(conversation, catalog=old, system=[{"text": "old"}], loaded=["scimap_analyze"])
    assistant.forget_all()  # Plexora is started again
    chat = assistant.service(world.id)
    world.settled(world.ask("and now?", conversation=conversation))
    held = chat.store.load(conversation)
    assert held["catalog"] == now and "HOW TO ANSWER" in json.dumps(held["system"])
    said = json.dumps(chat.store.load_messages(conversation))
    assert said.count("Plexora was updated since this conversation began") == 1
    # Told once: the next message goes on with the same bytes.
    world.settled(world.ask("and then?", conversation=conversation))
    assert json.dumps(chat.store.load_messages(conversation)).count("Plexora was updated since") == 1
