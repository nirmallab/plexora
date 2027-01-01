"""A notebook's steps and questions in its study's record (server/door.py, record.py, study.py): the record holds what
the steps show now, the same patients count once, and what suggested an idea does not test it."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, door, notebooks, questions, record, store, story, study  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

BETWEEN = {"by": "arm", "replicate": "patient"}


def _asked(nb, text="Are macrophages rarer in responders?", said="Macrophages are rarer in responders", **test):
    q = questions.record(nb, "question", text=text)["question"]
    declared = {"tool": "composition", "params": {}, "between": BETWEEN, "row": ["Macrophage"], "expect": "lower",
                "group": "responder", **test}
    return q, questions.record(nb, "hypothesis", question=q, text=said, test=declared)["hypothesis"]


def _reasons(held, claim_id):
    return [r.split(":")[0] for r in held.assessments(claim_id)[-1]["reasons"]]


def test_every_finished_step_is_evidence_whoever_ran_it_and_nothing_new_costs_nothing(world):  # noqa: F811
    cell, _ = demo_cohort.step(world.id, "interaction")
    agentsteps.analyze(world.id, "composition", {}, between=BETWEEN, confirm=True)
    held = door.sync(world.id)
    mine = {e["function"]: e for e in held.evidenceList(validity="valid")}
    assert set(mine) == {"sp.spatialCooccurrence", "tl.summarizeSamples", "notebook.composition", "tl.compareGroups"}
    # Each image's own result says nothing about patients; the one across samples does.
    assert not mine["sp.spatialCooccurrence"]["cohort_ready"] and mine["tl.summarizeSamples"]["cohort_ready"]
    assert mine["tl.compareGroups"]["unit"] == "patient" and mine["tl.compareGroups"]["n_replicates"] == 12
    # Different analyses of the same patients are one group of evidence.
    tested = {mine[f]["independence_group"] for f in ("sp.spatialCooccurrence", "tl.summarizeSamples", "tl.compareGroups")}
    assert len(tested) == 1
    said = [c["text"] for c in held.claims()]
    # In the page's own words, one line to a step.
    titles = [h["title"] for h in story.highlights(world.id)]
    assert len(said) == 3 and all(any(t in line for line in said) for t in titles), said
    before = held.revision()
    assert door.sync(world.id).revision() == before
    questions_page = world.get("/questions").json
    assert questions_page["ledger"]["questions"] == [] and held.revision() == before


def test_a_declared_test_moves_the_record_and_agrees_with_the_page(world):  # noqa: F811
    _, right = _asked(world.id)
    wrong = questions.record(world.id, "hypothesis", question=_, text="Macrophages are commoner in responders", test={
        "tool": "composition", "params": {}, "between": BETWEEN, "row": ["Macrophage"], "expect": "higher",
        "group": "responder"})["hypothesis"]
    held = door.sync(world.id) or study.store_of(study.of(world.id))
    assert held.status(right) == held.status(wrong) == "untested"
    assert questions.test(world.id, right)["status"] == "supported"
    assert questions.test(world.id, wrong)["status"] == "against"
    held = door.sync(world.id)
    # One cohort is one group of evidence: enough for "supported in these samples", never for more.
    assert held.status(right) == "weak" and "single_group" in _reasons(held, right)
    assert held.status(wrong) == "contradicted"
    assert "rival_standing" not in _reasons(held, right)
    # An open objection stands in the way until somebody addresses it, on the page and in the record.
    objection = questions.record(world.id, "critique", hypothesis=right, text="Batches differ between the arms")["critique"]
    assert "assumption_open" in _reasons(held, right)
    questions.record(world.id, "addressed", critique=objection, note="They do not")
    assert "assumption_open" not in _reasons(held, right)


def test_whoever_reads_the_questions_brings_the_record_up_to_date_and_keeps_the_words(world):  # noqa: F811
    """A run, a job and the assistant read the questions without the Questions page having been opened."""
    q, h = _asked(world.id)
    held = study.store_of(study.of(world.id))
    assert held.status(h) == "untested" and record.marks(world.id)[h]["words"] == []
    questions.test(world.id, h)
    row, = questions.ledger(world.id)["questions"][0]["hypotheses"]
    assert held.status(h) == "weak"
    # Read whole, though putting a result in words reads the questions in turn: who it rests on is in the record.
    kept, = [e for e in held.evidenceList(validity="valid") if e["function"] == "tl.compareGroups"]
    assert kept["unit"] == "patient" and kept["n_replicates"] == 12 and len(kept["record"]["individuals"]) == 12
    assert [w["shown"] for w in record.marks(world.id)[h]["words"]] == [row["shown"]] == ["one_cohort"]
    before = held.revision()
    questions.ledger(world.id)
    assert held.revision() == before  # nothing new: nothing written
    assert world.get("/questions").json["ledger"]["questions"][0]["id"] == q and held.revision() == before
    gone = [{"op": "remove_cell", "id": c["id"]} for c in world.cells() if c["tool"] == "compare"]
    notebooks.apply_ops(world.id, gone)
    questions.ledger(world.id)
    assert held.status(h) == "untested"


def test_steps_with_no_question_are_in_the_record_once_the_questions_page_is_opened(world):  # noqa: F811
    """They are evidence for the study's other notebooks."""
    agentsteps.analyze(world.id, "composition", {}, between=BETWEEN, confirm=True)
    assert world.get("/questions").json["ledger"]["questions"] == []
    held = study.store_of(study.of(world.id))
    assert "tl.compareGroups" in {e["function"] for e in held.evidenceList(validity="valid")}


def test_the_questions_are_read_even_when_the_record_cannot_be_written(world, monkeypatch):  # noqa: F811
    q, h = _asked(world.id)
    questions.test(world.id, h)

    def broken(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(door, "sync", broken)
    monkeypatch.setattr(record, "keep_words", broken)
    said, = questions.ledger(world.id)["questions"]
    assert said["id"] == q and said["hypotheses"][0]["status"] == "supported"


def test_what_was_on_the_page_when_an_idea_was_written_does_not_test_it(world):  # noqa: F811
    agentsteps.analyze(world.id, "composition", {}, between=BETWEEN, confirm=True)
    _, idea = _asked(world.id)
    held = door.sync(world.id)
    assert held.status(idea) == "untested" and held.links(claim=idea) == []


def test_a_removed_step_takes_its_evidence_with_it_and_a_version_put_back_counts_again(world):  # noqa: F811
    _, h = _asked(world.id, "Do B cells and CD4 T cells sit together?", "B cells sit with CD4 T cells",
                  tool="interaction", between=None, row=["B cell", "CD4 T cell"], expect="more", group=None)
    cell = questions.test(world.id, h)["steps"][-1]["cell_id"]
    held = door.sync(world.id)
    assert held.status(h) == "weak"
    shown = notebooks._shown_run(next(c for c in store.load(world.id)["cells"] if c["id"] == cell))  # noqa: SLF001
    first = door.ref_of(world.id, shown["run_id"])
    notebooks.apply_ops(world.id, [{"op": "set_params", "id": cell, "params": {"radius": 25}}])
    from plexora.plugins.scimap.server import runner

    runner.wait(notebooks.run_cell(world.id, cell)["job_id"], 120)
    door.sync(world.id)
    assert held.evidenceByRef(first)["validity"] == "stale"
    assert "run again" in held.evidenceByRef(first)["validity_detail"]["reasons"][0]
    notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": cell}])
    door.sync(world.id)
    assert {e["validity"] for e in held.evidenceList() if e["function"].startswith("sp.")} == {"stale"}
    assert held.status(h) == "untested"


def test_two_notebooks_on_the_same_patients_are_one_group_of_evidence(world):  # noqa: F811
    _, h = _asked(world.id)
    questions.test(world.id, h)
    copy = world.post("/duplicate").json["notebook_id"]
    try:
        shared = study.create("Responders")
        study.join(world.id, shared["id"])
        assert {n["id"] for n in study.join(copy, shared["id"])["notebooks"]} == {world.id, copy}
        held = door.sync(world.id)
        assert door.sync(copy) is held
        relation = held.relationship(door.dataset_of(world.id), door.dataset_of(copy))
        assert relation["matchedness"] in ("matched_same_specimen", "matched_patient")
        tests = {e["dataset"].split(".")[0]: e["validity"] for e in held.evidenceList()
                 if e["function"] == "tl.compareGroups"}
        # The same test of the same patients, twice: kept twice, counted once.
        assert tests == {world.id: "valid", copy: "duplicate"}
        assert held.status(h) == "weak"
        # The original's step goes: the copy still shows the result, so it still stands.
        gone = [c["id"] for c in world.cells() if c["tool"] == "compare"]
        notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": c} for c in gone])
        door.sync(world.id)
        door.sync(copy)
        assert held.status(h) == "weak"
    finally:
        notebooks.delete_notebooks([copy])
    assert not [e for e in held.evidenceList(validity="valid") if e["dataset"].startswith(copy)]
    assert study.of(world.id) == shared["id"] and study.of(copy) is None and held.status(h) == "untested"


def test_questions_kept_in_an_old_notebook_file_are_taken_in_once_and_the_copy_is_gone(world):  # noqa: F811
    q, h = _asked(world.id)
    book = questions.load(world.id)
    assert store.get_meta(world.id, record.META_KEY, "none") == "none", "the record is the one memory: no copy"
    # A notebook from before studies: its questions in the file, no study, and a field no longer kept.
    index = study._read()  # noqa: SLF001
    index["notebooks"].pop(world.id)
    study._write(index)  # noqa: SLF001
    old = {**book, "questions": [{**book["questions"][0], "shown_once": True}]}
    store.put_meta(world.id, record.META_KEY, old)
    assert questions.load(world.id) == book
    assert study.of(world.id) and store.get_meta(world.id, record.META_KEY, "none") == "none"
    questions.record(world.id, "edit", question=q, text="Do responders have fewer macrophages?")
    assert questions.load(world.id)["questions"][0]["text"].startswith("Do responders")
    # Removed is removed: nothing is read again.
    questions.record(world.id, "remove", question=q)
    assert questions.load(world.id) == record.empty()


def test_a_removed_question_put_back_and_a_copy_in_the_same_study_keep_apart(world):  # noqa: F811
    q, h = _asked(world.id)
    book = questions.load(world.id)
    questions.record(world.id, "remove", question=q)
    assert questions.put_carried(world.id, book) and questions.load(world.id) == book
    other = world.post("/duplicate").json["notebook_id"]
    try:
        study.join(other, study.of(world.id))
        theirs = questions.load(other)
        assert theirs["questions"][0]["text"] == book["questions"][0]["text"]
        assert theirs["questions"][0]["id"] != q and h not in theirs["hypotheses"]
        questions.record(other, "remove", question=theirs["questions"][0]["id"])
        assert questions.load(world.id) == book
    finally:
        notebooks.delete_notebooks([other])


def test_the_record_replays_to_what_it_is(world):  # noqa: F811
    _, h = _asked(world.id)
    questions.test(world.id, h)
    questions.record(world.id, "critique", hypothesis=h, text="Two slides were stained later")
    held = door.sync(world.id)
    before = held.snapshot()
    held.replay()
    assert held.snapshot() == before


def test_a_study_of_one_goes_with_its_notebook_and_a_named_one_stays(world):  # noqa: F811
    other = world.post("/duplicate").json["notebook_id"]
    questions.record(other, "question", text="What sits next to the tumor?")
    alone = study.of(other)
    assert study.folder(alone).is_dir()
    notebooks.delete_notebooks([other])
    assert not study.folder(alone).exists() and alone not in study._read()["studies"]  # noqa: SLF001


def test_without_scimappro_the_questions_are_still_the_records(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(study, "available", lambda: False)
    q, h = _asked(world.id)
    assert questions.test(world.id, h)["status"] == "supported"
    assert door.sync(world.id) is None and questions.load(world.id)["questions"][0]["id"] == q
    assert store.get_meta(world.id, record.META_KEY, "none") == "none"
    assert world.get("/questions").status_code == 200


def test_the_ledger_counts_what_was_tried_and_what_passed(world):  # noqa: F811
    _, right = _asked(world.id, text="Fewer macrophages, counted?", said="Macrophages are rarer, counted")
    wrong = questions.record(world.id, "hypothesis", question=_, text="Macrophages are commoner, counted", test={
        "tool": "composition", "params": {}, "between": BETWEEN, "row": ["Macrophage"], "expect": "higher",
        "group": "responder"})["hypothesis"]
    questions.test(world.id, right)
    questions.test(world.id, wrong)
    door.sync(world.id)
    ledger = questions.ledger(world.id)
    tried = ledger["tried"]
    assert tried["tried"] >= 2 and tried["passed"] >= 1 and tried["against"] >= 1
    # The two hypotheses read one row of one result: comparisons are counted, not the hypotheses read off them.
    assert tried["comparisons"] < tried["tried"]
    assert tried["text"] == f"{tried['comparisons_passed']} of {tried['comparisons']} comparison{'' if tried['comparisons'] == 1 else 's'} passed."
    rows = {h["id"]: h for q in ledger["questions"] for h in q["hypotheses"]}
    assert record.tried(world.id) == tried
    # The word decides a live test: one held down by an open objection is not counted as passed.
    questions.record(world.id, "critique", hypothesis=right, text="The responders were biopsied later")
    held_down = questions.ledger(world.id)["tried"]
    assert held_down["passed"] == tried["passed"] - 1 and held_down["null"] == tried["null"] + 1
    assert rows[right]["kind"] and rows[right]["tried"]["passed"] == rows[right]["tried"]["tried"] == 1
    assert rows[wrong]["tried"]["against"] == rows[wrong]["tried"]["tried"] == 1


def test_a_notebook_with_no_study_record_has_tried_nothing(world):  # noqa: F811
    said = record.tried("no-such-notebook")
    assert {k: said[k] for k in ("tried", "passed", "against", "null", "text")} == {
        "tried": 0, "passed": 0, "against": 0, "null": 0, "text": ""}
