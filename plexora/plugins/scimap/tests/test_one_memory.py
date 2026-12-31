"""One memory (plan M2): the study's record is the only place a notebook's questions, hypotheses, objections and ideas
are kept, and the only source of a hypothesis's word. The page, the critic, the record's own views and the exported
script all read it from there, so they cannot disagree."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence.belief import shown  # noqa: E402
from plexora.intelligence.record import views  # noqa: E402
from plexora.plugins.scimap.server import (  # noqa: E402
    critic, door, ideas, jobs, lineage, notebooks, questions, record, reproduce, store, study, summaries)
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import BETWEEN, _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

IDEA = {"id": ideas.idea_id("B cells help"), "text": "B cells help", "question": "Do B cells help?",
        "kind": "prediction", "why": "They sit together", "basis": [], "sources": [], "tool": "composition",
        "shows": "Their share", "params": {}, "declared": None, "needs": None, "by": "assistant"}
OTHER = {**IDEA, "id": ideas.idea_id("Tregs hinder"), "text": "Tregs hinder", "tool": None, "shows": None,
         "needs": "A Treg stain"}


def _rows(nb) -> dict:
    return {h["id"]: h for q in questions.ledger(nb)["questions"] for h in q["hypotheses"]}


def _two(nb):
    """A hypothesis that holds and one that does not, both tested."""
    q, right = _asked(nb)
    wrong = questions.record(nb, "hypothesis", question=q, text="Macrophages are commoner in responders", test={
        "tool": "composition", "params": {}, "between": BETWEEN, "row": ["Macrophage"], "expect": "higher",
        "group": "responder"})["hypothesis"]
    questions.test(nb, right)
    questions.test(nb, wrong)
    door.sync(nb)
    return q, right, wrong


def _stale(nb, steps, back=False):
    def change(document):
        for one in steps:
            cell = notebooks._find(document, one)  # noqa: SLF001
            cell.pop("stale", None) if back else lineage.mark(cell, "Gates changed.")

    store.mutate(nb, change)


class Ask:
    def __init__(self):
        self.packets = []

    def __call__(self, notebook_id, packet):
        self.packets.append(packet)
        return {"objections": []}, "scripted", 0


def _critic_on(nb, value):
    jobs._change(jobs._study(nb), lambda kept: kept["jobs"].update(critic=value))  # noqa: SLF001


def test_the_page_the_record_its_views_the_critic_and_the_script_say_one_word(world):  # noqa: F811
    nb = world.id
    _, right, wrong = _two(nb)
    rows = _rows(nb)
    held = record._held(nb)  # noqa: SLF001
    entries = {e["id"]: e for e in reproduce.verdicts(nb)[0]}
    for hid in (right, wrong):
        word = rows[hid]["shown"]
        assert word == shown.word(held, hid) == views.nodeCard(held, hid)["word"]
        verdict = held.node(hid)["props"]["verdict"]
        # The script reproduces the verdict the record keeps; the word is made from it, by one rule.
        assert entries[hid]["word"] == verdict["status"] == rows[hid]["status"]
        assert word == shown.of(verdict, held.assessment(hid), held=shown.held(held, hid), trend=verdict["trend"])
    assert rows[right]["shown"] in ("one_cohort", "supported") and rows[wrong]["shown"] == "against"
    question = views.ledgerRow(held, held.node(right)["props"]["question"])
    assert {c["id"]: c["word"] for c in question["claims"]} == {right: rows[right]["shown"], wrong: rows[wrong]["shown"]}
    # The count of what was tried reads the same words: the one that held passed, the other went against.
    tried = questions.ledger(nb)["tried"]
    assert (tried["passed"], tried["against"]) == (1, 1)

    # An objection a person raises holds the word down everywhere at once.
    questions.record(nb, "critique", hypothesis=right, text="The responders were biopsied later")
    rows = _rows(nb)
    assert rows[right]["shown"] == "weak" == shown.word(held, right) == views.nodeCard(held, right)["word"]
    # A person's decision is the record's too: rejected reads the same on every reader.
    record.decide(nb, wrong, "reject")
    assert _rows(nb)[wrong]["shown"] == "rejected" == shown.word(held, wrong) == views.nodeCard(held, wrong)["word"]


def test_the_critic_argues_only_where_the_word_lets_it(world):  # noqa: F811
    nb = world.id
    _, right = _asked(nb)
    questions.test(nb, right)
    door.sync(nb)
    _stale(nb, [s["cell_id"] for s in _rows(nb)[right]["steps"]])
    assert _rows(nb)[right]["shown"] == "outdated"
    _critic_on(nb, True)
    try:
        ask = Ask()
        assert critic.argue(nb, right, ask=ask) is None and not ask.packets, "not while its word says out of date"
    finally:
        _critic_on(nb, False)


def test_a_changed_gate_marks_every_statement_and_summary_that_rests_on_it(world):  # noqa: F811
    """Defect 1 (`test_gates_out_of_date`) showed the step goes out of date; what rests on that step follows it."""
    nb = world.id
    _, right, wrong = _two(nb)
    rows = _rows(nb)
    steps = [s["cell_id"] for s in rows[right]["steps"]]
    step = steps[-1]
    assert step in {s["cell_id"] for s in rows[wrong]["steps"]}
    told = {"id": "s_1", "text": "Macrophages are rarer [step 1].", "cites": {"1": step}}
    cells = lambda: notebooks.view(nb)["notebook"]["cells"]  # noqa: E731
    assert summaries.look_again(told, cells()) == {}
    before = {hid: rows[hid]["shown"] for hid in (right, wrong)}

    # What a gate change does to the steps reading the cell types (`notebooks._upstream`, down the chain).
    _stale(nb, steps)
    rows, held = _rows(nb), record._held(nb)  # noqa: SLF001
    for hid in (right, wrong):
        assert rows[hid]["shown"] == "outdated" == shown.word(held, hid) == views.nodeCard(held, hid)["word"]
    number = next(i for i, c in enumerate(cells(), 1) if c["id"] == step)
    assert summaries.look_again(told, cells()) == {"look_again": f"Step {number} is out of date: Gates changed."}

    _stale(nb, steps, back=True)
    rows = _rows(nb)
    assert {hid: rows[hid]["shown"] for hid in (right, wrong)} == before
    assert summaries.look_again(told, cells()) == {}


def test_the_record_replays_to_what_it_is_with_every_kind_of_memory(world):  # noqa: F811
    nb = world.id
    q, right, wrong = _two(nb)
    questions.record(nb, "critique", hypothesis=right, text="Two slides were stained later")
    ideas._change(nb, lambda book: book.update(ideas=[IDEA, OTHER]))  # noqa: SLF001
    ideas.act(nb, OTHER["id"], "dismiss")
    ideas.act(nb, IDEA["id"], "test")
    # A book carried from elsewhere (a .scimap file, a copy), merged by id beside what is here.
    carried = questions.carried(nb)
    other = world.post("/duplicate").json["notebook_id"]
    try:
        extra = json.loads(json.dumps(carried))
        extra["questions"][0]["text"] = "Are macrophages rarer in the responders, carried?"
        assert questions.put_carried(other, extra)
        assert questions.put_carried(other, carried)
        assert questions.load(other)["questions"][0]["text"] == carried["questions"][0]["text"]
        assert len(questions.load(other)["questions"]) == len(carried["questions"])
    finally:
        notebooks.delete_notebooks([other])
    questions.ledger(nb)
    held = door.sync(nb)
    assert held.node(right)["props"]["verdict"] and len(held.nodes("opportunity")) >= 2
    before = held.snapshot()
    held.replay()
    assert held.snapshot() == before
    assert questions.load(nb)["questions"][0]["id"] == q and ideas.load(nb)["dismissed"] == [OTHER["id"]]


def test_ideas_are_read_from_the_record_only(world):  # noqa: F811
    nb = world.id
    ideas._change(nb, lambda book: book.update(ideas=[], dismissed=[], started={}, past={}))  # noqa: SLF001
    ideas._change(nb, lambda book: book.update(ideas=[IDEA, OTHER], auto=False))  # noqa: SLF001
    kept = store.get_meta(nb, ideas.META_KEY)
    assert kept["auto"] is False and not set(record.IDEA_MEMORY) & set(kept), "the meta keeps no memory"
    assert [i["id"] for i in ideas.load(nb)["ideas"]] == [IDEA["id"], OTHER["id"]]
    assert ideas.load(nb)["ideas"][0] == IDEA, "an idea comes back whole"
    # What the record says is what the notebook reads.
    record.keep_ideas(nb, {"ideas": [OTHER], "dismissed": [], "started": {}, "past": {}})
    assert [i["id"] for i in ideas.load(nb)["ideas"]] == [OTHER["id"]]
    held = study.store_of(study.of(nb))
    assert {n["text"] for n in held.nodes("opportunity")} == {"Tregs hinder"}
    ideas.act(nb, OTHER["id"], "dismiss")
    ideas.act(nb, "nothing", "restore")
    assert ideas.load(nb)["dismissed"] == [] and ideas.load(nb)["past"] == {}


def test_ideas_an_old_notebook_file_kept_are_taken_in_once(world):  # noqa: F811
    nb = world.id
    ideas._change(nb, lambda book: book.update(ideas=[], dismissed=[], started={}, past={}))  # noqa: SLF001
    store.put_meta(nb, ideas.META_KEY, {"ideas": [IDEA], "dismissed": [OTHER["id"]], "started": {},
                                        "past": {OTHER["id"]: OTHER["text"]}, "auto": False, "queries": ["b cells"]})
    book = ideas.load(nb)
    assert [i["id"] for i in book["ideas"]] == [IDEA["id"]] and book["dismissed"] == [OTHER["id"]]
    assert book["past"] == {OTHER["id"]: OTHER["text"]} and book["auto"] is False and book["queries"] == ["b cells"]
    kept = store.get_meta(nb, ideas.META_KEY)
    assert not set(record.IDEA_MEMORY) & set(kept) and kept["queries"] == ["b cells"]
    held = study.store_of(study.of(nb))
    assert {n["text"]: n["state"] for n in held.nodes("opportunity")} == {"B cells help": "open",
                                                                          "Tregs hinder": "dismissed"}
    at = held.revision()
    assert ideas.load(nb) == book and held.revision() == at, "taken in once"


def test_every_field_the_questions_write_is_one_the_record_keeps(world):  # noqa: F811
    nb = world.id
    _, right, wrong = _two(nb)
    questions.record(nb, "critique", hypothesis=right, text="Two slides were stained later")
    book = questions.load(nb)
    for part, kind in [*((q, "question") for q in book["questions"]), *((h, "claim") for h in book["hypotheses"].values()),
                       *((c, "assumption") for c in book["critiques"])]:
        assert set(part) <= {"id", "text", "hypotheses", *record.FIELDS[kind]}
    held = record._held(nb)  # noqa: SLF001
    assert "book" not in (held.node(right)["props"] or {}), "no copy of the book on the node"
    with pytest.raises(ValueError, match="record.FIELDS"):
        record.change(nb, lambda b: b["hypotheses"][right].update(unheard_of=1))
    assert "unheard_of" not in questions.load(nb)["hypotheses"][right]
