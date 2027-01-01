"""Lessons from being corrected: read from the record by code, kept once, shared beyond a study only when two studies
show them or a person says so, and read back at most three to a card. Never evidence."""

from __future__ import annotations

import pytest

from plexora.intelligence import lessons
from plexora.intelligence.context import cards
from plexora.intelligence.profile import infer
from plexora.intelligence.profile import store as profiles
from plexora.intelligence.record import actions, study
from plexora.intelligence.record.actions import _edge
from plexora.intelligence.record.store import InquiryStore


@pytest.fixture
def store(tmp_path):
    held = InquiryStore(tmp_path / "study.sqlite")
    yield held
    held.close()


@pytest.fixture
def pool(tmp_path):
    return lessons.Pool(tmp_path / "pool" / "lessons.json")


def _claim(store, text="B cells sit near T cells in responders"):
    return store.transact(f"c:{text}", lambda tx: actions.addClaim(tx, text, by="user"))[0]["id"]


def _doubt(store, claim, text="The tissue edge holds the extra cells", kind=None, props=None):
    def work(tx):
        aid = f"a_{abs(hash(text)) % 10**8}"
        tx.emit("assumption.created", {"id": aid, "type": "assumption", "title": text, "text": text, "kind": kind,
                                       "state": "open", "props": props or {}})
        _edge(tx, claim, aid, "confounded_by")
        return aid
    return store.transact(f"a:{text}", work)[0]


def _profile():
    made = infer.infer({"modality": "imaging", "sample_ids": ["a"], "markers": ["CD3"]}, {})
    return {**made, "tissue": infer.field("skin", "person"), "disease": infer.field("melanoma", "person")}


def test_a_hypothesis_a_person_rejects_becomes_a_lesson_once(store):
    claim = _claim(store)
    actions.decide(store, claim, "reject", by="user")
    kept = lessons.harvest(store, profile=_profile())
    assert [k["signal"] for k in kept] == ["claim_rejected"]
    node, = store.nodes("lesson")
    assert "rejected the hypothesis" in node["text"] and node["props"]["scope"] == "study"
    assert node["kind"] == "corrected" and node["props"]["signal"] == "claim_rejected"
    assert [e["dst"] for e in store.edgesFrom(node["id"], "learned_from")] == [claim]
    # Read again: nothing new, and the mark it leaves is not a signal.
    assert lessons.harvest(store) == [] and lessons.harvest(store) == []
    assert len(store.nodes("lesson")) == 1


def test_only_a_persons_acts_teach(store):
    claim = _claim(store)
    store.transact("model-reject", lambda tx: tx.emit("node.updated", {"id": claim, "fields": {"state": "rejected"}}),
                   actor={"kind": "model", "name": "assistant"})
    assert lessons.harvest(store) == [] and store.nodes("lesson") == []


def test_a_doubt_settled_by_a_person_teaches_where_it_applies(store):
    claim = _claim(store)
    doubt = _doubt(store, claim)
    actions.addressAssumption(store, doubt, how="not_applicable", by="user")
    kept = lessons.harvest(store, profile=_profile())
    node = store.node(kept[0]["id"])
    assert kept[0]["signal"] == "doubt_settled" and "did not apply here" in node["text"]
    # About these samples: another study's are not theirs.
    assert node["props"]["scope"] == "study" and node["props"]["applies"] == "multiplexed imaging; skin; melanoma"


def test_a_corrected_profile_teaches_what_was_misread(store):
    profiles.keep(store, {"tissue": infer.field("colon", "inferred", "from the objective")})
    profiles.set_field(store, "tissue", "skin", by="person", why="these are skin biopsies")
    kept = lessons.harvest(store, profile=_profile())
    node = store.node(kept[0]["id"])
    assert kept[0]["signal"] == "profile_corrected"
    assert "tissue was read as colon, and a person said skin" in node["text"]
    # The same correction made again is not a second lesson.
    profiles.set_field(store, "disease", "melanoma", by="person")
    lessons.harvest(store, profile=_profile())
    texts = [n["text"] for n in store.nodes("lesson")]
    assert sum("tissue was read as colon" in t for t in texts) == 1 and any("disease" in t for t in texts)


def test_a_field_corrected_again_keeps_only_what_was_said_last(store):
    """Live run: the tissue was said to be colorectal cancer, then normal colon, and both were told as lessons."""
    profiles.set_field(store, "tissue", "colorectal cancer", by="person")
    lessons.harvest(store, profile=_profile())
    profiles.set_field(store, "disease", "melanoma", by="person")
    profiles.set_field(store, "tissue", "normal colon", by="person")
    lessons.harvest(store, profile=_profile())
    tissue = [n["text"] for n in store.nodes("lesson") if "its tissue" in n["text"]]
    assert len(tissue) == 1 and "normal colon" in tissue[0]
    profiles.set_field(store, "tissue", "colorectal cancer", by="person")
    lessons.harvest(store, profile=_profile())
    tissue, = [n["text"] for n in store.nodes("lesson") if "its tissue" in n["text"]]
    assert "colorectal cancer" in tissue and any("disease" in n["text"] for n in store.nodes("lesson"))


@pytest.mark.parametrize("signal", ["profile_corrected", "doubt_settled"])
def test_what_a_person_said_about_their_samples_never_reaches_another_study_by_itself(pool, signal):
    lesson = {"id": "le_1", "text": "What the study is: its tissue is colon, as a person said.", "kind": "corrected",
              "props": {"signal": signal, "scope": "data_kind"}}
    for name in ("st_a", "st_b", "st_c"):
        entry = pool.observe(name, lesson)
    assert pool.shared(besides="st_d") == [] and not pool.listing()[0]["holds"]
    pool.promote(entry["id"])
    assert len(pool.shared(besides="st_d")) == 1


def test_a_claim_that_did_not_hold_against_its_objection_teaches(store):
    claim = _claim(store)
    objection = _doubt(store, claim, "Spillover from touching cells marks them", kind="objection",
                       props={"claim": claim, "rule_out": {"tool": "spillover_check", "function": "pp.spill"}})
    store.transact("settle", lambda tx: tx.emit("node.updated", {"id": objection, "fields": {"state": "open", "props": {
        "answer": {"ref": "run_9", "says": lessons.DID_NOT_HOLD}}}}), actor={"kind": "system", "name": "scimappro"})
    kept = lessons.harvest(store, profile=_profile())
    node = store.node(kept[0]["id"])
    assert kept[0]["signal"] == "critic_overturned" and node["kind"] == "misleading"
    assert "did not hold when checked for" in node["text"] and "spillover_check" in node["text"]


def test_a_removed_step_is_a_lesson_kept_once(store):
    step = {"cell": "cell_7", "tool": "interaction", "name": "Interaction", "function": "sp.spatialCooccurrence"}
    one = lessons.removed_step(store, step, profile=_profile())
    lessons.removed_step(store, step, profile=_profile())
    node, = store.nodes("lesson")
    assert node["id"] == one["id"] and node["props"]["times"] == 1 and node["props"]["function"] == "sp.spatialCooccurrence"


def test_lessons_are_never_evidence(store):
    claim = _claim(store)
    actions.decide(store, claim, "reject", by="user")
    links, status = store.links(), store.status(claim)
    lessons.harvest(store, profile=_profile())
    assert store.links() == links and store.status(claim) == status
    assert all(e["relation"] == "learned_from" for e in store.edges() if e["src"].startswith("le"))


def test_a_lesson_from_one_study_stays_there_until_a_second_shows_it(store, pool):
    claim = _claim(store)
    actions.decide(store, claim, "reject", by="user")
    lessons.harvest(store, profile=_profile(), study_id="st_a", pool=pool)
    assert pool.shared() == [] and pool.listing()[0]["holds"] is False
    lessons.harvest(store, study_id="st_a", pool=pool)
    node, = store.nodes("lesson")
    pool.observe("st_a", node)                                      # the same study again is still one study
    assert pool.shared() == []
    pool.observe("st_b", {**node, "id": "le_other"})
    shared, = pool.shared()
    assert shared["props"]["studies"] == 2 and shared["props"]["shared"] is True
    assert pool.shared(besides="st_a")                              # st_b showed it too


def test_a_person_promotes_or_forgets_a_lesson(pool):
    entry = pool.observe("st_a", {"id": "le_1", "text": "Raw intensity is not comparable across slides", "kind":
                                  "corrected", "props": {"function": "tl.compareGroups", "signal": "doubt_settled"}})
    with pytest.raises(PermissionError):
        pool.promote(entry["id"], by={"kind": "model", "name": "assistant"})
    with pytest.raises(ValueError):
        pool.promote(entry["id"], scope="study")
    promoted = pool.promote(entry["id"], scope="everywhere")
    assert promoted["promoted"] and promoted["applies"] is None and len(pool.shared()) == 1
    assert pool.forget(entry["id"]) and pool.shared() == [] and not pool.forget(entry["id"])


def test_the_card_reads_at_most_three_lessons_shared_ones_after_the_studys_own(store):
    question = store.transact("q", lambda tx: actions.addQuestion(tx, "Do B cells gather in responders?", by="user"))[0]
    claim = _claim(store, "B cells gather in responders")
    store.transact("link", lambda tx: _edge(tx, question, claim, "motivates"))
    study.learn(store, "Clustering all markers together split the B cells by batch", applies="melanoma")
    shared = [{"id": f"lx_{i}", "text": f"Lesson number {word} from another study.", "props": {
        "applies": "multiplexed imaging; skin", "shared": True}} for i, word in enumerate(("one", "two", "three"))]
    elsewhere = {"id": "lx_9", "text": "Counts per spot are a mix of cells.", "props": {
        "applies": "spatial transcript counts per spot", "shared": True}}
    text = cards.card(store, question_id=question, profile=_profile(), shared=[elsewhere, *shared])
    block = text.split("LESSONS\n", 1)[1]
    assert block.count("\n- ") + block.startswith("- ") == 3
    assert "split the B cells by batch" in block and "Seen in other studies too." in block
    assert "Counts per spot" not in block                          # another kind of data


def test_lessons_about_two_hypotheses_are_two_even_in_the_same_words(store):
    claims = {_claim(store, t) for t in ("B cells are rarer in responders", "Tumor cells divide faster in responders")}
    assert len(claims) == 2
    for claim in claims:
        actions.decide(store, claim, "reject", by="user")
    lessons.harvest(store)
    assert len(store.nodes("lesson")) == 2
    assert study.sameLesson("Split T cells by batch.", "Split T cells by batch")
    assert not study.sameLesson("rejected \u201cB cells are rarer\u201d", "rejected \u201cNK cells are rarer\u201d")
